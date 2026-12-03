"""A transient snap tracking scope, pinned by kernel cgroup identity."""

import os
import time
from pathlib import Path

from ._errors import ChromiumError, Failure

_CGROUP = Path("/sys/fs/cgroup")
_GATE = 'IFS= read -r gate && [ "$gate" = launch ] && exec "$@"'


def identity(info):
    return info.st_dev, info.st_ino


class SnapScope:
    def __init__(self, generation):
        # snapd's refresh/device tracking also parses the canonical UUID suffix.
        self.unit = f"snap.chromium.chromium-{generation}.scope"
        uid = os.geteuid()
        self.group = (
            f"/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/{self.unit}"
        )
        self.path = _CGROUP / self.group[1:]

    def command(self, argv):
        return [
            "/usr/bin/systemd-run",
            "--user",
            "--scope",
            "--quiet",
            "--expand-environment=no",
            "--slice=app.slice",
            f"--unit={self.unit}",
            "/bin/sh",
            "-c",
            _GATE,
            "postcardscene-chromium",
            *argv,
        ]

    def capture(self, process, deadline):
        """The exec gate stays shut until the kernel confirms scope membership."""
        try:
            while not process.exited():
                pause = deadline.check(Failure.STARTUP_FAILED)
                if self.contains(process):
                    scope = os.open(self.path, os.O_DIRECTORY | os.O_NOFOLLOW)
                    try:
                        # Require authority to retire the whole scope before exec.
                        os.close(self._kill_fd(scope))
                        return identity(os.fstat(scope))
                    finally:
                        os.close(scope)
                time.sleep(min(pause, 0.01))
        except OSError:
            pass
        raise ChromiumError(Failure.STARTUP_FAILED)

    def contains(self, process):
        return Path(f"/proc/{process.pid}/cgroup").read_bytes() == (
            f"0::{self.group}\n".encode("ascii")
        )

    @staticmethod
    def _kill_fd(scope):
        return os.open("cgroup.kill", os.O_WRONLY | os.O_NOFOLLOW, dir_fd=scope)

    def retire(self, expected):
        if (
            _CGROUP.stat().st_dev != expected[0]
            or not (_CGROUP / "cgroup.controllers").is_file()
        ):
            raise ChromiumError(Failure.CLEANUP_FAILED)
        try:
            scope = os.open(self.path, os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            # systemd/kernel remove the unique scope only after it is empty.
            return
        try:
            if identity(os.fstat(scope)) != expected:
                raise ChromiumError(Failure.CLEANUP_FAILED)
            if not self._populated(scope):
                return
            try:
                with os.fdopen(self._kill_fd(scope), "wb") as kill:
                    kill.write(b"1")
            except FileNotFoundError:
                # systemd may be removing the already-empty cgroup. Wait for
                # positive proof below instead of treating a missing file as exit.
                pass
            deadline = time.monotonic() + 0.75
            while self._populated(scope):
                if time.monotonic() >= deadline:
                    raise ChromiumError(Failure.CLEANUP_FAILED)
                time.sleep(0.01)
        finally:
            os.close(scope)

    def _populated(self, scope):
        try:
            fd = os.open("cgroup.events", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=scope)
            with os.fdopen(fd, "rb") as events:
                state = events.read(128).splitlines()
        except FileNotFoundError:
            try:
                current = self.path.lstat()
            except FileNotFoundError:
                return False
            if identity(current) != identity(os.fstat(scope)):
                raise ChromiumError(Failure.CLEANUP_FAILED) from None
            return True
        if b"populated 0" in state:
            return False
        if b"populated 1" not in state:
            raise ChromiumError(Failure.CLEANUP_FAILED)
        return True
