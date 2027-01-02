"""One synchronous Chromium controller, independent of content/runtime/Flask.

The runtime owner serializes calls. Cancellation predicates may observe its
existing shutdown Event; no controller thread, worker or retry loop is started.
"""

import json
import os
from collections.abc import Callable
from contextlib import contextmanager
from math import isfinite
from time import monotonic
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
from ._publication import publication_expression
from ._utility import UTILITY_PAGE, timezone_expression
from ._video import VideoCommand, video_expression

__all__ = [
    "BrowserContext",
    "ChromiumController",
    "ChromiumError",
    "ChromiumLaunchSpec",
    "Failure",
    "LaunchPending",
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


class LaunchPending(Exception):
    """Retry on the serialized playback owner after maintenance yields."""

    def __init__(self, browser):
        self.browser = browser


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
        if spec.hdmi_card is not None and context != BrowserContext.TRUSTED_IMAGE:
            raise ChromiumError(Failure.INVALID_SPEC)
        self.session = session
        self.context = context
        self.spec = spec
        self._profile = Profile(spec.profile_root, context)
        self._process = None
        self._control = None
        self._temp = None
        self.retirements = 0
        self._starting = False
        self._cleaning = False
        self._pending = False

    @contextmanager
    def launch_priority(self):
        """Announce launch before checking the single maintenance borrower."""
        if self._starting:
            yield
            return
        self._starting = True
        try:
            self._pending = self._cleaning
            if self._pending:
                raise LaunchPending(self)
            yield
        finally:
            self._starting = False

    @property
    def cleanup_active(self):
        return self._cleaning

    def cancel_pending(self):
        self._pending = False

    @property
    def cache_busy(self):
        return (
            self._pending
            or self._starting
            or self._process is not None
            or self._temp is not None
        )

    @contextmanager
    def inactive_cache(self):
        """Borrow only the marker. Never clear CDP or Chrome singleton state."""
        if not self.spec.managed_cache or self.cache_busy:
            raise ChromiumError(Failure.INVALID_SPEC)
        self._cleaning = True
        try:
            if self.cache_busy:
                raise ChromiumError(Failure.INVALID_SPEC)
            with self._inactive_marker():
                yield
        finally:
            self._cleaning = False

    @contextmanager
    def _inactive_marker(self):
        fd = self._profile.lock_marker()
        try:
            if self.cache_busy:
                raise ChromiumError(Failure.INVALID_SPEC)
            paths = [
                self._profile.path / name
                for name in ("SingletonLock", "SingletonCookie", "SingletonSocket")
            ]
            self._profile.check_inactive_metadata()
            for path in paths:
                try:
                    path.lstat()
                except FileNotFoundError:
                    continue
                raise ChromiumError(Failure.INVALID_SPEC)
            yield
        finally:
            os.close(fd)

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
        with self.launch_priority():
            self._start_browser(deadline)

    def _start_browser(self, deadline: Deadline):
        deadline.check(Failure.CDP_STARTUP)
        if not self.session.inspect().available:
            raise ChromiumError(Failure.SESSION_UNAVAILABLE)
        if self._process is not None:
            if self._process.exited():
                raise ChromiumError(Failure.BROWSER_EXITED)
            if self._control is not None:
                self._control.check(deadline)
                return
            # A prior cleanup failure still owns this process group. A new
            # launch must never overwrite that remaining cleanup authority.
            raise ChromiumError(Failure.CLEANUP_FAILED)
        if self._temp is not None:
            raise ChromiumError(Failure.CLEANUP_FAILED)
        try:
            environment = self.session.client_environment()
        except (OSError, ValueError):
            raise ChromiumError(Failure.SESSION_UNAVAILABLE) from None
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
        self._temp = LaunchDirectory()
        if self.spec.hdmi_card is not None:
            # An explicit absent server forces the native ALSA backend without
            # changing host audio or letting a sound server move this stream.
            environment["PULSE_SERVER"] = f"unix:{self._temp.path}/absent-pulse"
        self._process = OwnedProcess(
            launch_arguments(self.spec, self._profile),
            {**environment, **self._temp.environment()},
        )
        connection = _cdp.connect_browser(self._profile, self._process, deadline)
        self._control = _cdp.PageControl(connection, self._process)
        self._control.attach(deadline)
        self._control.navigate(BLACK_PAGE, deadline)

    def navigate(
        self,
        url: str,
        *,
        cancelled: Callable[[], bool] | None = None,
        timeout_seconds: float = 15,
        authorize: Callable[[], None] | None = None,
    ):
        _validate_url(url, self.context)  # Invalid caller input never reaches Chromium.
        self._navigate(url, Deadline(timeout_seconds, cancelled), authorize=authorize)

    def blank(
        self, *, cancelled: Callable[[], bool] | None = None, timeout_seconds: float = 5
    ):
        self._navigate(BLACK_PAGE, Deadline(timeout_seconds, cancelled))

    def navigate_frame(
        self, url, *, cancelled=None, timeout_seconds=10, authorize=None
    ):
        """Load the trusted frame document, independently of image transfers."""
        self._validate_frame_url(url)
        self._navigate(
            url, Deadline(timeout_seconds, cancelled), frame=True, authorize=authorize
        )

    def check_frame(self, url, *, cancelled=None, timeout_seconds=10):
        """Check the existing frame target without launching or navigating."""
        self._validate_frame_url(url)
        if self._control is None:
            raise ChromiumError(Failure.BROWSER_EXITED)
        self._control.check_frame(url, Deadline(timeout_seconds, cancelled))

    def control_video(
        self,
        url,
        command,
        value=None,
        *,
        cancelled=None,
        timeout_seconds=1,
        authorize=None,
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
            authorize=authorize,
        )

    def scene_state(self, url, action, *, cancelled, timeout_seconds=1):
        """Read or settle the pinned document using only trusted fixed operations."""
        self._validate_frame_url(url)
        if (
            action not in ("status", "settle", "detach", "pause")
            or self._control is None
        ):
            raise ChromiumError(Failure.INVALID_SPEC)
        return self._control.video(
            url,
            f'window.postcardScene?.("{action}")',
            Deadline(timeout_seconds, cancelled),
            user_gesture=False,
        )

    def weather(self, url, packets, started, *, cancelled):
        """Apply local observations to the exact trusted loader, deducting IPC time."""
        if url is not None:
            self._validate_frame_url(url)
        else:
            url = UTILITY_PAGE
        if self.context != BrowserContext.TRUSTED_IMAGE or not self._control:
            raise ChromiumError(Failure.INVALID_SPEC)
        deadline = Deadline(1, cancelled)
        evaluate = self._control.evaluate_frame
        failure = Failure.CDP_FAILED
        if callable(packets):
            sample = evaluate(
                url, "window.postcardPublicationSample?.()", deadline, failure
            )
            received = monotonic()
            if (
                not isinstance(sample, list)
                or len(sample) != 2
                or not isinstance(sample[0], str)
                or type(sample[1]) not in (int, float)
                or not isfinite(sample[1])
            ):
                raise ChromiumError(failure)
            nonce, clock = sample

            def expression():
                began = monotonic()
                view = packets()
                base = clock + 1000 * (began - received) - 1
                data = json.dumps(view, allow_nan=False)
                if len(data) > 65536 or monotonic() >= deadline.end:
                    raise ChromiumError(failure)
                return f"window.postcardPublicationSample?.()[0]==={json.dumps(nonce)} && window.postcardWeather?.({data},{base})"
        else:
            # Immich transfer leases keep their own start and retirement clocks.
            sample = evaluate(url, "performance.now()", deadline, failure)
            if type(sample) not in (int, float) or not isfinite(sample):
                raise ChromiumError(failure)
            base = sample - 1000 * (monotonic() - started) - 1
            data = json.dumps(packets, allow_nan=False)
            if len(data) > 65536:
                raise ChromiumError(failure)
            expression = f"window.postcardWeather?.({data},{base})"
        if evaluate(url, expression, deadline, failure) is not True:
            raise ChromiumError(failure)

    def publish_frame(self, url, publication, *, cancelled):
        """Enable paint only in the prepared document, on its own monotonic clock."""
        self._validate_frame_url(url)
        control = self._control
        if control is None:
            raise ChromiumError(Failure.BROWSER_EXITED)
        # One budget covers the clock exchange, final validation, and reply.
        # The serialized surface owner pins this control's process, session
        # and loader. The nonce also checks the loader in the reveal itself.
        deadline = Deadline(1, cancelled)
        failure = Failure.CDP_FAILED
        sample = control.evaluate_frame(
            url, publication_expression(url), deadline, failure
        )
        if (
            not isinstance(sample, list)
            or len(sample) != 2
            or not isinstance(sample[0], str)
            or type(sample[1]) not in (int, float)
            or not isfinite(sample[1])
        ):
            raise ChromiumError(failure)
        nonce, browser_now = sample
        # Sample the worker clock after the browser round trip. Transport
        # delay only shortens the allowance. Leave room for JS timer rounding.
        remaining = min(
            publication.end - publication.clock(),
            deadline.end - monotonic(),
        )
        cutoff = browser_now + 1000 * remaining - 1
        if not isfinite(cutoff):
            raise ChromiumError(failure)
        reveal = publication_expression(url, nonce, cutoff)
        publication.authorize(deadline.end)
        # No authorization or mailbox is involved in sending or receiving.
        # On failure the enclosing surface operation retires the exact owner.
        if (
            control.evaluate_frame(
                url, reveal, deadline, failure, authorize=publication.authorize_resume
            )
            is not True
        ):
            raise ChromiumError(failure)

    def show_utility(self, timezone, *, cancelled, authorize=None):
        if self.context != BrowserContext.TRUSTED_IMAGE:
            raise ChromiumError(Failure.INVALID_SPEC)
        self._navigate(
            UTILITY_PAGE, Deadline(5, cancelled), frame=True, authorize=authorize
        )
        self.update_utility(timezone, cancelled=cancelled, authorize=authorize)

    def update_utility(self, timezone, *, cancelled, authorize=None):
        if self.context != BrowserContext.TRUSTED_IMAGE or self._control is None:
            raise ChromiumError(Failure.INVALID_SPEC)
        ready = self._control.evaluate_frame(
            UTILITY_PAGE,
            timezone_expression(timezone),
            Deadline(1, cancelled),
            Failure.CDP_FAILED,
            authorize=authorize,
        )
        if ready is not True:
            raise ChromiumError(Failure.CDP_FAILED)

    def owns_process(self, pid) -> bool:
        return self._process is not None and self._process.owns_process(pid)

    def _validate_frame_url(self, url):
        if self.context != BrowserContext.TRUSTED_IMAGE:
            raise ChromiumError(Failure.INVALID_SPEC)
        _validate_url(url, self.context)

    def _navigate(self, url, deadline, *, frame=False, authorize=None):
        try:
            self._start(deadline)
            if authorize is not None:
                authorize()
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

    def browser_exited(self) -> bool:
        """Check the owned leader without reaping, launching or calling CDP."""
        return self._process is None or self._process.exited()

    def stop(self):
        """Close CDP and TERM/KILL the pinned group, retaining failed authority."""
        self.cancel_pending()
        failed = False
        if self._control is not None:
            try:
                self._control.close()
            except ChromiumError:
                failed = True
            self._control = None
        retiring = self._process is not None
        if retiring:
            self._process.stop()
        self._process = None
        if self._temp is not None:
            self._temp.retire()
            self._temp = None
        # CDP metadata belongs to the profile, not to retirement. Check and
        # clear it under the profile lock before ever starting a replacement.
        self._profile.release()
        if retiring:
            self.retirements += 1
        if failed:
            raise ChromiumError(Failure.CLEANUP_FAILED)

    def _retire(self, error: ChromiumError):
        try:
            self.stop()
        except ChromiumError:
            error.cleanup_failed = True
        raise error from None
