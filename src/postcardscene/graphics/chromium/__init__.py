"""One synchronous Chromium controller, independent of content/runtime/Flask.

The runtime owner serializes calls. Cancellation predicates may observe its
existing shutdown Event; no controller thread, worker or retry loop is started.
"""

from collections.abc import Callable
from urllib.parse import urlsplit

from postcardscene.graphics import WaylandSession

from . import _cdp
from ._errors import ChromiumError, Deadline, Failure
from ._launch import (
    BLACK_PAGE,
    BrowserContext,
    ChromiumLaunchSpec,
    LaunchDirectory,
    OwnedProcess,
    Profile,
    launch_arguments,
)
from ._snap_scope import SNAP_LAUNCHER, SnapScope
from ._video import VideoCommand, video_expression

__all__ = [
    "BrowserContext",
    "ChromiumController",
    "ChromiumError",
    "ChromiumLaunchSpec",
    "Failure",
    "VideoCommand",
]


def _validate_url(url: str, context: BrowserContext):
    try:
        if not isinstance(url, str) or not 0 < len(url) <= 8192:
            raise ValueError
        if any(ord(char) <= 32 or ord(char) == 127 for char in url) or "\\" in url:
            raise ValueError
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError
        if parsed.port is not None and parsed.port == 0:
            raise ValueError
        if context == BrowserContext.TRUSTED_IMAGE and (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or parsed.port is None
            or not parsed.path.startswith("/")
            or parsed.fragment
            or "#" in url
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise ChromiumError(Failure.INVALID_URL) from None


class ChromiumController:
    @classmethod
    def managed(cls, context: BrowserContext):
        """Use only the installed package, profiles and pinned compositor."""
        from ._managed import managed_spec

        return cls(WaylandSession.managed(), context, managed_spec(context))

    def __init__(
        self, session: WaylandSession, context: BrowserContext, spec: ChromiumLaunchSpec
    ):
        if not isinstance(context, BrowserContext) or not isinstance(
            spec, ChromiumLaunchSpec
        ):
            raise ChromiumError(Failure.INVALID_SPEC)
        self.session = session
        self.context = context
        self.spec = spec
        self._profile = Profile(spec.profile_root, context)
        self._process = None
        self._control = None
        self._temp = None
        self._scope = None

    def ensure_started(
        self,
        *,
        cancelled: Callable[[], bool] | None = None,
        timeout_seconds: float = 10,
    ):
        """Browser/control readiness only; no physical display or image decoding."""
        deadline = Deadline(timeout_seconds, cancelled)
        try:
            self._start(deadline)
        except ChromiumError as error:
            self._retire(error)

    def _start(self, deadline: Deadline):
        deadline.check(Failure.CDP_STARTUP)
        if not self.session.inspect().available:
            raise ChromiumError(Failure.SESSION_UNAVAILABLE)
        if self._process is not None:
            if self._process.exited():
                raise ChromiumError(Failure.BROWSER_EXITED)
            if self._control is not None:
                self._check_scope_membership()
                self._control.check(deadline)
                return
            # A prior cleanup failure still owns this process group. A new
            # launch must never overwrite that remaining cleanup authority.
            raise ChromiumError(Failure.CLEANUP_FAILED)
        if self._temp is not None or self._scope is not None:
            raise ChromiumError(Failure.CLEANUP_FAILED)
        try:
            environment = self.session.client_environment()
        except (OSError, ValueError):
            raise ChromiumError(Failure.SESSION_UNAVAILABLE) from None
        if self.spec.command == (SNAP_LAUNCHER,):
            self._reserve_snap_scope()
        self._profile.acquire()
        environment = {
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            **self.spec.environment,
            "HOME": str(self.spec.home),
            "XDG_CONFIG_HOME": str(self.spec.profile_root / "config"),
            "XDG_CACHE_HOME": str(self.spec.profile_root / "cache"),
            **environment,
        }
        self._launch(environment, deadline)
        connection = _cdp.connect_browser(self._profile, self._process, deadline)
        self._control = _cdp.PageControl(connection, self._process)
        self._check_scope_membership()
        self._control.attach(deadline)
        self._control.navigate(BLACK_PAGE, deadline)

    def _launch(self, environment, deadline):
        argv = launch_arguments(self.spec, self._profile)
        if self._scope is None:
            self._temp = LaunchDirectory()
            self._process = OwnedProcess(
                argv, {**environment, **self._temp.environment()}
            )
            return
        deadline.check(Failure.STARTUP_FAILED)
        self._process = OwnedProcess(self._scope.command(argv), environment, gated=True)
        self._scope.authorize(self._process, deadline)

    def _reserve_snap_scope(self):
        scope = SnapScope()
        try:
            scope.acquire()
        except OSError:
            raise ChromiumError(Failure.STARTUP_FAILED) from None
        self._scope = scope
        scope.retire()
        # A previous development hook or arbitrary shell code is not part of
        # the stock installed path. Leave any such entry untouched.
        try:
            (self.spec.home / ".chromium-browser.init").lstat()
        except FileNotFoundError:
            return
        except OSError:
            raise ChromiumError(Failure.INVALID_SPEC) from None
        raise ChromiumError(Failure.INVALID_SPEC)

    def _check_scope_membership(self):
        if self._scope is not None:
            self._scope.check_membership(self._process)

    def navigate(
        self,
        url: str,
        *,
        cancelled: Callable[[], bool] | None = None,
        timeout_seconds: float = 15,
    ):
        _validate_url(url, self.context)  # Invalid caller input never reaches Chromium.
        self._navigate(url, Deadline(timeout_seconds, cancelled))

    def blank(
        self, *, cancelled: Callable[[], bool] | None = None, timeout_seconds: float = 5
    ):
        self._navigate(BLACK_PAGE, Deadline(timeout_seconds, cancelled))

    def navigate_frame(self, url, *, cancelled=None, timeout_seconds=10):
        """Load the trusted frame document, independently of image transfers."""
        self._validate_frame_url(url)
        self._navigate(url, Deadline(timeout_seconds, cancelled), frame=True)

    def check_frame(self, url, *, cancelled=None, timeout_seconds=10):
        """Check the existing frame target without launching or navigating."""
        self._validate_frame_url(url)
        if self._control is None:
            raise ChromiumError(Failure.BROWSER_EXITED)
        self._control.check_frame(url, Deadline(timeout_seconds, cancelled))

    def control_video(
        self, url, command, value=None, *, cancelled=None, timeout_seconds=1
    ):
        """Issue only fixed media commands to the exact trusted document."""
        self._validate_frame_url(url)
        expression = video_expression(url, command, value)
        if self._control is None:
            raise ChromiumError(Failure.BROWSER_EXITED)
        return self._control.video(
            url,
            expression,
            Deadline(timeout_seconds, cancelled),
            user_gesture=command == VideoCommand.PLAY,
        )

    def _validate_frame_url(self, url):
        if self.context != BrowserContext.TRUSTED_IMAGE:
            raise ChromiumError(Failure.INVALID_SPEC)
        _validate_url(url, self.context)

    def _navigate(self, url, deadline, *, frame=False):
        try:
            self._start(deadline)
            if frame:
                # The fixed frame HTML has no load-blocking subresources.
                # Its images can outlive this document navigation deadline.
                final_url = self._control.navigate(
                    url, deadline, milestone="DOMContentLoaded"
                )
                if final_url != url:
                    raise ChromiumError(Failure.NAVIGATION_FAILED)
                return
            final_url = self._control.navigate(url, deadline)
            if url != BLACK_PAGE:
                try:
                    _validate_url(final_url, self.context)
                except ChromiumError:
                    raise ChromiumError(Failure.NAVIGATION_FAILED) from None
        except ChromiumError as error:
            # Failed/hung/cancelled content cannot remain visible as safe state.
            # Retire the whole browser, exposing labwc's black background.
            self._retire(error)

    def restart(
        self,
        *,
        cancelled: Callable[[], bool] | None = None,
        timeout_seconds: float = 10,
    ):
        self.stop()
        self.ensure_started(cancelled=cancelled, timeout_seconds=timeout_seconds)

    def stop(self):
        """Close CDP and TERM/KILL the pinned group, retaining failed authority."""
        failed = False
        if self._control is not None:
            try:
                self._control.close()
            except ChromiumError:
                failed = True
            self._control = None
        try:
            if self._scope is not None:
                self._scope.stop(self._process)
                self._scope.release()
                self._scope = None
            elif self._process is not None:
                self._process.stop()
        except ChromiumError:
            raise ChromiumError(Failure.CLEANUP_FAILED) from None
        self._process = None
        if self._temp is not None:
            self._temp.retire()
            self._temp = None
        try:
            # Managed metadata is checked before the next launch. A damaged
            # profile does not make confirmed scope retirement uncertain.
            if (
                self.spec.command != (SNAP_LAUNCHER,)
                and self._profile._lock is not None
            ):
                self._profile.clear_metadata()
        except (OSError, ChromiumError):
            failed = True
        finally:
            self._profile.release()
        if failed:
            raise ChromiumError(Failure.CLEANUP_FAILED)

    def _retire(self, error: ChromiumError):
        try:
            self.stop()
        except ChromiumError:
            error.cleanup_failed = True
        raise error from None
