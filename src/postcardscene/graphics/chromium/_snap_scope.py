"""Own one systemd-managed Snap browser slot, never browser scratch."""

import fcntl
import os
import stat
import subprocess
import time
from pathlib import Path

from .. import USER_RUNTIME_ROOT
from ._errors import ChromiumError, Deadline, Failure

SNAP_LAUNCHER = "/snap/bin/chromium"
# snapd's refresh tracking recognizes the security tag and a UUID-shaped suffix.
_UNIT = "snap.chromium.chromium-ec5393aa-b741-42cc-97f2-4c8bd470f5d0.scope"
_CGROUP = Path("/sys/fs/cgroup")
_RUNTIME = Path("/run/postcardscene")
_GATE = 'IFS= read -r gate && [ "$gate" = launch ] && exec "$@"'


class SnapScope:
    """Reserve the one active slot across both controller contexts and service hooks."""

    def __init__(self):
        uid = os.geteuid()
        self.group = (
            f"/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/{_UNIT}"
        )
        self._user_runtime = USER_RUNTIME_ROOT / str(uid)
        self._lock = None
        self._released_gate = False
        self._containment_lost = False

    def acquire(self):
        # #140 already provisions this exact local directory. Lock its inode
        # without needing a new file, a profile or the graphics runtime directory.
        fd = os.open(_RUNTIME, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if (
                info.st_uid != os.geteuid()
                or not info.st_uid
                or stat.S_IMODE(info.st_mode) != 0o750
            ):
                raise OSError("Invalid appliance runtime directory.")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            os.close(fd)
            raise
        self._lock = fd

    def release(self):
        os.close(self._lock)
        self._lock = None

    def command(self, argv):
        return [
            "/usr/bin/systemd-run",
            "--user",
            "--scope",
            "--quiet",
            "--collect",
            "--expand-environment=no",
            "--slice=app.slice",
            f"--unit={_UNIT}",
            "--property=KillMode=control-group",
            "--property=TimeoutStopSec=1s",
            "/bin/sh",
            "-c",
            _GATE,
            "postcardscene-chromium",
            *argv,
        ]

    def authorize(self, process, deadline):
        """A missing manager cannot start a browser outside this scope."""
        try:
            while not process.exited():
                pause = deadline.check(Failure.STARTUP_FAILED)
                if self._contains(process):
                    deadline.check(Failure.STARTUP_FAILED)
                    self._released_gate = True
                    process.release_gate()
                    return
                time.sleep(min(pause, 0.01))
        except OSError:
            pass
        raise ChromiumError(Failure.STARTUP_FAILED)

    def _contains(self, process):
        return Path(f"/proc/{process.pid}/cgroup").read_bytes() == (
            f"0::{self.group}\n".encode("ascii")
        )

    def check_membership(self, process):
        if process.exited():
            return
        try:
            if self._contains(process):
                return
        except FileNotFoundError:
            if process.exited():
                return
        except OSError:
            pass
        self._containment_lost = True
        raise ChromiumError(Failure.CLEANUP_FAILED)

    def stop(self, process):
        if process is not None:
            try:
                process.close_gate()
                if self._released_gate:
                    self.check_membership(process)
            except ChromiumError:
                self._containment_lost = True
        try:
            self.retire()
        finally:
            # Also fence a launcher interrupted before systemd enrolled it.
            if process is not None:
                process.stop()
        if self._containment_lost:
            raise ChromiumError(Failure.CLEANUP_FAILED)

    def retire(self):
        try:
            if not self._populated():
                return
            deadline = Deadline(3, None)
            result = subprocess.run(
                ["/usr/bin/systemctl", "--user", "--no-ask-password", "stop", _UNIT],
                env={"XDG_RUNTIME_DIR": str(self._user_runtime)},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2.75,
                check=False,
            )
            while self._populated():
                if result.returncode:
                    raise ChromiumError(Failure.CLEANUP_FAILED)
                time.sleep(deadline.check(Failure.CLEANUP_FAILED, interval=0.01))
        except (OSError, subprocess.TimeoutExpired):
            raise ChromiumError(Failure.CLEANUP_FAILED) from None

    def _populated(self):
        # Absence on the unified hierarchy is evidence, an inaccessible or
        # missing manager on its own is not.
        (_CGROUP / "cgroup.controllers").stat()
        path = _CGROUP / self.group[1:]
        try:
            events = (path / "cgroup.events").read_bytes().splitlines()
        except FileNotFoundError:
            try:
                path.stat()
            except FileNotFoundError:
                return False
            # Cgroup removal may be in progress. Do not equate loss of the
            # events file with emptiness while its directory is still present.
            return True
        if b"populated 0" in events:
            return False
        if b"populated 1" in events:
            return True
        raise ChromiumError(Failure.CLEANUP_FAILED)

    def recover(self):
        """Retire an orphan without needing a browser spec, profile or display."""
        try:
            if not self._populated():
                return
            self.acquire()
            try:
                self.retire()
            finally:
                self.release()
        except OSError:
            raise ChromiumError(Failure.CLEANUP_FAILED) from None
