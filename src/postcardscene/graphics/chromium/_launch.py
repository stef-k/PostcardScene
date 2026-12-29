"""Trusted launcher/profile authority and a pinned Linux process group."""

import fcntl
import hashlib
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from .._capability import group_running
from ..hdmi_audio import HDMI_CARDS
from ._errors import ChromiumError, Deadline, Failure

BLACK_PAGE = "data:text/html,%3Chtml%20style=%22background:black%22%3E%3C/html%3E"
CACHE_ROOT = Path("/var/cache/postcardscene")
CANVAS_PROFILE = "SceneCanvas"
ENVIRONMENT_KEYS = frozenset({"PATH", "LANG", "LC_ALL"})


class BrowserContext(StrEnum):
    TRUSTED_IMAGE = "trusted_image"
    UNTRUSTED_WEB = "untrusted_web"


@dataclass(frozen=True, repr=False)
class ChromiumLaunchSpec:
    """Host-only package invocation; never construct from content configuration.

    Prefix arguments are package invocation words, not Chromium options. The
    executable must remain in the owned group (exec or wait, never daemonize).
    Environment values are non-secret provisioning data, not inherited state.
    """

    command: tuple[str, ...]
    profile_root: Path
    environment: Mapping[str, str] = field(default_factory=dict)
    home: Path | None = None
    hdmi_card: str | None = None
    managed_cache: bool = False

    def __post_init__(self):
        try:
            command = tuple(self.command)
            root = Path(self.profile_root)
            home = root if self.home is None else Path(self.home)
            overlay = dict(self.environment)
            valid = (
                not isinstance(self.command, str)
                and 1 <= len(command) <= 16
                and all(
                    isinstance(arg, str) and 0 < len(arg) <= 4096 and "\0" not in arg
                    for arg in command
                )
                and Path(command[0]).is_absolute()
                and all(not arg.startswith("-") for arg in command[1:])
                and type(self.managed_cache) is bool
                and root.is_absolute()
                and ".." not in root.parts
                and "\0" not in str(root)
                and home.is_absolute()
                and ".." not in home.parts
                and "\0" not in str(home)
                and overlay.keys() <= ENVIRONMENT_KEYS
                and (self.hdmi_card is None or self.hdmi_card in HDMI_CARDS.values())
                and all(
                    isinstance(value, str) and len(value) <= 4096 and "\0" not in value
                    for value in overlay.values()
                )
            )
        except (TypeError, ValueError):
            valid = False
        if not valid:
            raise ChromiumError(Failure.INVALID_SPEC)
        object.__setattr__(self, "command", command)
        object.__setattr__(self, "profile_root", root)
        object.__setattr__(self, "home", home)
        object.__setattr__(self, "environment", MappingProxyType(overlay))


def private_directory(path: Path) -> None:
    info = path.lstat()
    if (
        os.geteuid() == 0
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o700
        or path.resolve() != path
    ):
        raise ChromiumError(Failure.INVALID_SPEC)


def owned_file(path: Path, limit: int) -> bytes:
    """No symlinks, devices, blocking FIFO reads or foreign startup metadata."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        return _read_owned(fd, limit)
    finally:
        os.close(fd)


def _read_owned(fd, limit):
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o022
        or info.st_nlink != 1
        or info.st_size > limit
    ):
        raise ChromiumError(Failure.INVALID_SPEC)
    data = os.read(fd, limit + 1)
    if len(data) > limit:
        raise ChromiumError(Failure.INVALID_SPEC)
    return data


class Profile:
    """A context marker prevents reusing roots across trust classes, even later.

    flock serializes controllers across runtime processes. Ancestors are trusted
    local host directories; provisioning must not point this at network storage.
    No existing personal directory is adopted or recursively changed/deleted.
    """

    def __init__(self, root: Path, context: BrowserContext):
        self.root = root
        self.context = context
        self.path = root / "profile"
        self.metadata = self.path / "DevToolsActivePort"
        self.connected_metadata = None
        self._lock = None
        marker = root / ".postcardscene-chromium"
        try:
            private_directory(root)
            if any(
                (parent / ".postcardscene-chromium").exists() for parent in root.parents
            ):
                raise ChromiumError(Failure.INVALID_SPEC)
            if not marker.exists():
                if any(root.iterdir()):
                    raise ChromiumError(Failure.INVALID_SPEC)
                fd = os.open(
                    marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
                )
                with os.fdopen(fd, "wb") as stream:
                    stream.write(context.value.encode("ascii"))
            if owned_file(marker, 32) != context.value.encode("ascii"):
                raise ChromiumError(Failure.INVALID_SPEC)
            self.path.mkdir(mode=0o700, exist_ok=True)
            private_directory(self.path)
        except (OSError, ValueError):
            raise ChromiumError(Failure.INVALID_SPEC) from None

    def lock_marker(self):
        """Return a separate locked descriptor without changing profile state."""
        private_directory(self.root)
        private_directory(self.path)
        marker = self.root / ".postcardscene-chromium"
        fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if _read_owned(fd, 32) != self.context.value.encode(
                "ascii"
            ) or not os.path.samestat(os.fstat(fd), marker.lstat()):
                raise ChromiumError(Failure.INVALID_SPEC)
            return fd
        except BaseException:
            os.close(fd)
            raise

    def acquire(self):
        try:
            self._lock = self.lock_marker()
            self.connected_metadata = None
            self.clear_metadata()
        except (OSError, ChromiumError):
            self.release()
            raise ChromiumError(Failure.INVALID_SPEC) from None

    def read_metadata(self):
        """Bind the CDP record to the file actually read during connection."""
        fd = os.open(self.metadata, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            data = _read_owned(fd, 512)
            info = os.fstat(fd)
            return data, (
                info.st_dev,
                info.st_ino,
                info.st_ctime_ns,
                hashlib.sha256(data).digest(),
            )
        finally:
            os.close(fd)

    def check_inactive_metadata(self):
        """Only the last connected browser can leave a recognized record."""
        try:
            info = self.metadata.lstat()
        except FileNotFoundError:
            return
        known = self.connected_metadata
        if (
            known is None
            or not stat.S_ISREG(info.st_mode)
            or (info.st_dev, info.st_ino, info.st_ctime_ns) != known[:3]
            or self.read_metadata()[1] != known
        ):
            raise ChromiumError(Failure.INVALID_SPEC)

    def clear_metadata(self):
        try:
            owned_file(self.metadata, 512)
            self.metadata.unlink()
        except FileNotFoundError:
            pass

    def release(self):
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None


def _audio_arguments(spec, context):
    if context != BrowserContext.TRUSTED_IMAGE:
        return ()
    if spec.hdmi_card is None:
        return ("--mute-audio",)
    return (f"--alsa-output-device=plughw:CARD={spec.hdmi_card},DEV=0",)


def cache_profiles(context):
    """Include the old trusted cache in bounded low-space reclamation."""
    return (
        (CANVAS_PROFILE, "Default")
        if context == BrowserContext.TRUSTED_IMAGE
        else ("Default",)
    )


def _cache_arguments(spec, context):
    if not spec.managed_cache:
        return ()
    # Recheck on each launch under the profile lock. Only the installer owns
    # creation of the top-level cache authority.
    parent = CACHE_ROOT / "chromium"
    directory = parent / context.value
    paths = [parent, directory]
    for name in cache_profiles(context):
        profile = directory / name
        paths.extend((profile, profile / "Cache", profile / "Code Cache"))
    try:
        private_directory(CACHE_ROOT)
        for path in paths:
            path.mkdir(mode=0o700, exist_ok=True)
            private_directory(path)
            if not os.access(path, os.W_OK):
                raise ChromiumError(Failure.INVALID_SPEC)
    except OSError:
        raise ChromiumError(Failure.INVALID_SPEC) from None
    mib = 32 if context == BrowserContext.TRUSTED_IMAGE else 512
    return (f"--disk-cache-dir={directory}", f"--disk-cache-size={mib * 1024**2}")


def launch_arguments(
    spec: ChromiumLaunchSpec, profile: Profile, *, private_pipe=False
) -> list[str]:
    debugging = (
        (
            "--remote-debugging-pipe",
            "--incognito",
            "--disable-session-restore",
            "--disable-print-preview",
            "--disable-pinch",
            "--disable-translate",
            "--disable-default-apps",
            "--disable-component-update",
            "--disable-breakpad",
        )
        if private_pipe
        else ("--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0")
    )
    # Incognito alone still loads Default's accumulated loopback site scores.
    # Start clean and keep future per-port engagement out of the next launch.
    canvas = (
        (f"--profile-directory={CANVAS_PROFILE}", "--incognito")
        if profile.context == BrowserContext.TRUSTED_IMAGE
        else ()
    )
    return [
        *spec.command,
        *canvas,
        "--ozone-platform=wayland",
        f"--user-data-dir={profile.path}",
        *_cache_arguments(spec, profile.context),
        "--kiosk",
        "--no-first-run",
        "--no-default-browser-check",
        "--noerrdialogs",
        "--disable-session-crashed-bubble",
        "--disable-features=ChromeWhatsNewUI",
        "--disable-extensions",
        "--disable-plugins",
        "--disable-sync",
        "--disable-background-networking",
        "--disable-background-mode",
        *_audio_arguments(spec, profile.context),
        *debugging,
        BLACK_PAGE,
    ]


class LaunchDirectory:
    """Own only the private temporary directory created for this invocation."""

    def __init__(self, parent="/tmp"):
        try:
            self.path = Path(tempfile.mkdtemp(prefix="pcs-", dir=parent))
            self._identity = self._stat_identity()
        except OSError:
            raise ChromiumError(Failure.STARTUP_FAILED) from None

    def _stat_identity(self):
        info = self.path.lstat()
        return info.st_dev, info.st_ino

    def environment(self):
        return {"TMPDIR": str(self.path)}

    def retire(self):
        try:
            private_directory(self.path)
            if self._stat_identity() != self._identity:
                raise ChromiumError(Failure.CLEANUP_FAILED)
            shutil.rmtree(self.path)
        except (OSError, ChromiumError):
            raise ChromiumError(Failure.CLEANUP_FAILED) from None


class OwnedProcess:
    """Retain the unreaped leader until the last group signal to prevent PID reuse.

    Only this object may wait/reap its child. A crashed wrapper's zombie leader
    pins the group ID while cleanup terminates its still-running descendants.
    Launcher children must not escape with setsid; systemd is outer supervision.
    """

    def __init__(self, argv: list[str], environment: dict[str, str], *, pass_fds=()):
        try:
            self._child = subprocess.Popen(
                argv,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
                start_new_session=True,
                close_fds=True,
                pass_fds=pass_fds,
                umask=0o077,
            )
        except OSError:
            raise ChromiumError(Failure.STARTUP_FAILED) from None
        self.pid = self._child.pid
        self._reaped = False
        self._ownership_lost = False

    def exited(self) -> bool:
        if self._reaped:
            return True
        if self._ownership_lost:
            raise ChromiumError(Failure.CLEANUP_FAILED)
        try:
            return (
                os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                is not None
            )
        except ChildProcessError:
            # Another reaper invalidated our authority. Never signal this PID.
            self._ownership_lost = True
            raise ChromiumError(Failure.CLEANUP_FAILED) from None

    def owns_process(self, pid) -> bool:
        """Check kernel group membership before crediting an external observation."""
        try:
            return pid is not None and not self.exited() and os.getpgid(pid) == self.pid
        except ProcessLookupError:
            return False

    def stop(self, *, immediate=False):
        if self._reaped:
            return
        try:
            self.exited()  # Verify that we still own the unreaped leader.
            if not immediate:
                self._signal_group(signal.SIGTERM)
                time.sleep(0.25)
            self._signal_group(signal.SIGKILL)
            # Allow for delayed process exit, including under Pi load, without
            # extending the budget on each /proc pass or releasing the PID pin.
            deadline = Deadline(1.0, None)

            def budget():
                return deadline.check(Failure.CLEANUP_FAILED, interval=0.01)

            while not self.exited() or group_running(self.pid, budget):
                time.sleep(budget())
            self._child.wait(timeout=budget())
            self._reaped = True
        except (OSError, subprocess.TimeoutExpired):
            raise ChromiumError(Failure.CLEANUP_FAILED) from None

    def _signal_group(self, signum):
        try:
            os.killpg(self.pid, signum)
        except ProcessLookupError:
            # Exit may win the signal. Only the subsequent verification allows
            # the controller to release the profile or report safe retirement.
            pass
