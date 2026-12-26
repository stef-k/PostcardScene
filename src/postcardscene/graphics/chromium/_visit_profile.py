"""Private per-visit Chrome storage and inherited control channel."""

import json
import os
import select
import shutil
import socket
import sys
import tempfile
from enum import StrEnum
from pathlib import Path

from .._capability import group_running
from ._cdp import MESSAGE_LIMIT
from ._errors import ChromiumError, Deadline, Failure
from ._launch import (
    ChromiumLaunchSpec,
    OwnedProcess,
    Profile,
    launch_arguments,
    owned_file,
    private_directory,
)


class _VisitContext(StrEnum):
    # Not a persistent, managed BrowserContext or a valid playback launcher.
    ADMINISTRATION = "administration"


# Exec in the new session, never run Python after fork in a threaded parent.
# Record the group before exec. A missing or malformed record on restart is
# uncertain, never authority to signal a PID or remove a directory.
_EXEC = """
import os, sys
fd = int(sys.argv[1])
os.dup2(fd, 3)
os.dup2(fd, 4)
if fd > 4:
    os.close(fd)
with open(os.path.join(os.environ['HOME'], '.group'), 'x') as record:
    record.write(str(os.getpid()))
os.execv(sys.argv[2], sys.argv[2:])
"""


class VisitPipe:
    """Chrome's NUL-delimited remote-debugging-pipe, no listening socket."""

    def __init__(self, connection):
        self.socket = connection
        self.socket.setblocking(False)
        self.buffer = bytearray()

    def send_command(self, wire, deadline, failure):
        data = wire.encode() + b"\0"
        while not select.select([], [self.socket], [], deadline.check(failure))[1]:
            pass
        if self.socket.send(data) != len(data):
            raise OSError

    def recv(self, timeout):
        if 0 not in self.buffer:
            if not select.select([self.socket], [], [], timeout)[0]:
                raise TimeoutError
            chunk = self.socket.recv(65536)
            if not chunk:
                raise OSError
            self.buffer.extend(chunk)
            if len(self.buffer) > MESSAGE_LIMIT + 65536:
                raise OSError
        if 0 not in self.buffer:
            raise TimeoutError
        data, _, self.buffer = self.buffer.partition(b"\0")
        try:
            return data.decode()
        except UnicodeError:
            raise OSError from None

    def disconnect(self):
        self.socket.close()


class VisitProfile:
    """Only the fixed private runtime subtree, never managed or backup state."""

    def __init__(self, session, command):
        self.session = session
        self.command = command
        self.parent = session.runtime_directory / "postcardscene-visits"
        self.path = self.process = self.pipe = None

    def recover(self):
        self.session.validate_directory()
        self.parent.mkdir(mode=0o700, exist_ok=True)
        private_directory(self.parent)
        for directory in self.parent.iterdir():
            self._remove(directory, restart=True)

    def _remove(self, directory, *, restart=False):
        private_directory(directory)
        marker = owned_file(directory / ".postcardscene-chromium", 32)
        if not directory.name.startswith("visit-") or marker != b"administration":
            raise ChromiumError(Failure.CLEANUP_FAILED)
        if restart:
            group = int(owned_file(directory / ".group", 16))
            deadline = Deadline(1, None)
            if not 1 < group < 2**31 or group_running(
                group, lambda: deadline.check(Failure.CLEANUP_FAILED)
            ):
                raise ChromiumError(Failure.CLEANUP_FAILED)
        elif not os.path.samestat(directory.lstat(), self.identity):
            raise ChromiumError(Failure.CLEANUP_FAILED)
        shutil.rmtree(directory)

    def launch(self):
        private_directory(self.parent)
        self.path = Path(tempfile.mkdtemp(prefix="visit-", dir=self.parent))
        self.identity = self.path.lstat()
        spec = ChromiumLaunchSpec(self.command, self.path)
        profile = Profile(self.path, _VisitContext.ADMINISTRATION)
        default = profile.path / "Default"
        default.mkdir(mode=0o700)
        (default / "Preferences").write_text(
            json.dumps(
                {
                    "session": {"restore_on_startup": 5},
                    "credentials_enable_service": False,
                    "profile": {"password_manager_enabled": False},
                }
            )
        )
        env = {
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "HOME": str(self.path),
            "TMPDIR": str(self.path),
            "XDG_CONFIG_HOME": str(self.path / "config"),
            "XDG_CACHE_HOME": str(self.path / "cache"),
            **self.session.client_environment(),
        }
        local, peer = socket.socketpair()
        with peer:
            self.pipe = VisitPipe(local)
            argv = [
                sys.executable,
                "-I",
                "-c",
                _EXEC,
                str(peer.fileno()),
                *launch_arguments(spec, profile, private_pipe=True),
            ]
            self.process = OwnedProcess(argv, env, pass_fds=(peer.fileno(),))

    def stop(self):
        if self.process is not None:
            self.process.stop(immediate=True)
            self.process = None
        if self.pipe is not None:
            self.pipe.disconnect()
            self.pipe = None
        if self.path is not None:
            self._remove(self.path)
            self.path = None
