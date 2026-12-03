"""Private, bounded compositor-command channel for fixed playback actions."""

import errno
import fcntl
import os
import socket
import stat
from pathlib import Path
from xml.etree import ElementTree

from . import WaylandSession
from ._capability import CapabilityError, CapabilityStatus, Deadline
from .control_protocol import Action

EVENTS = frozenset(action.value.encode("ascii") for action in Action)
SOCKET_NAME = "postcardscene-input.sock"


class InputChannel:
    def __init__(self, session):
        self.session = session
        self.path = session.control_directory / SOCKET_NAME
        self._socket = None
        self._directory = None
        self._identity = None
        self.status = CapabilityStatus(False, "stopped")

    def start(self):
        if self._socket is not None and self.status.available:
            return
        if self._directory is not None:
            raise CapabilityError("cleanup_failed")
        try:
            self.session.validate_control_directory()
            self._directory = os.open(
                self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            )
            directory = os.fstat(self._directory)
            if (
                directory.st_uid != os.geteuid()
                or stat.S_IMODE(directory.st_mode) != 0o700
            ):
                raise ValueError
            fcntl.flock(self._directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._reclaim_socket()
            self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self._socket.bind(self._address())
            info = self._endpoint()
            self._identity = (info.st_dev, info.st_ino)
            os.chmod(SOCKET_NAME, 0o600, dir_fd=self._directory)
            self._socket.setblocking(False)
            self.status = CapabilityStatus(True, "ready")
        except (OSError, ValueError):
            error = CapabilityError("input_unavailable")
            try:
                self.stop()
            except (CapabilityError, OSError):
                error.cleanup_failed = True
            self.status = CapabilityStatus(False, "input_unavailable")
            raise error from None

    def _endpoint(self):
        return os.stat(SOCKET_NAME, dir_fd=self._directory, follow_symlinks=False)

    def _address(self):
        return f"/proc/self/fd/{self._directory}/{SOCKET_NAME}"

    def _reclaim_socket(self):
        try:
            previous = self._endpoint()
        except FileNotFoundError:
            return
        if not stat.S_ISSOCK(previous.st_mode) or previous.st_uid != os.geteuid():
            raise ValueError
        # A nonblocking datagram connect sends no input. Only ECONNREFUSED
        # proves there is no receiver behind this exact socket inode.
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
            probe.setblocking(False)
            try:
                probe.connect(self._address())
            except OSError as error:
                if error.errno != errno.ECONNREFUSED:
                    raise
            else:
                raise ValueError
        current = self._endpoint()
        if (previous.st_dev, previous.st_ino) != (current.st_dev, current.st_ino):
            raise ValueError
        os.unlink(SOCKET_NAME, dir_fd=self._directory)

    def receive(self, *, timeout_seconds=0.1, cancelled=None):
        import select

        deadline = Deadline(timeout_seconds, cancelled)
        if self._socket is None:
            raise CapabilityError("input_unavailable")
        try:
            while True:
                if select.select([self._socket], [], [], deadline.check())[0]:
                    data = self._socket.recv(33)
                    if data not in EVENTS:
                        raise CapabilityError("protocol_failed")
                    return data.decode("ascii")
        except CapabilityError as error:
            if error.reason == "timeout":
                return None
            raise
        except OSError:
            self.status = CapabilityStatus(False, "input_unavailable")
            raise CapabilityError("input_unavailable") from None

    def _remove_owned_path(self):
        if self._identity is not None:
            try:
                info = self._endpoint()
                if (info.st_dev, info.st_ino) == self._identity:
                    os.unlink(SOCKET_NAME, dir_fd=self._directory)
            except FileNotFoundError:
                pass
            self._identity = None

    def stop(self):
        self.status = CapabilityStatus(False, "stopped")
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        try:
            self._remove_owned_path()
        except OSError:
            raise CapabilityError("cleanup_failed") from None
        if self._directory is not None:
            os.close(self._directory)
            self._directory = None


def emit(session, event):
    """Fixed emitter destination under validated application runtime authority."""
    if not isinstance(event, str) or event not in {action.value for action in Action}:
        raise CapabilityError("invalid_event")
    try:
        session.validate_control_directory()
        path = session.control_directory / SOCKET_NAME
        info = path.lstat()
        if (
            not stat.S_ISSOCK(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise ValueError
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as connection:
            connection.settimeout(0.1)
            connection.sendto(event.encode("ascii"), str(path))
    except (OSError, ValueError):
        raise CapabilityError("input_unavailable") from None


def probe_keybinding(emitter: Path):
    """Test-only XML fragment; deliberately not installed in production rc.xml.

    A provisioned console script is the single executable. No shell metacharacters,
    expansion, arbitrary arguments, configured keys or runtime paths enter XML.
    """
    import re

    if (
        not isinstance(emitter, Path)
        or not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(emitter))
        or ".." in emitter.parts
    ):
        raise CapabilityError("invalid_spec")
    binding = ElementTree.Element("keybind", key="W-F12")
    action = ElementTree.SubElement(binding, "action", name="Execute")
    ElementTree.SubElement(action, "command").text = f"{emitter} activity"
    return ElementTree.tostring(binding, encoding="unicode")


def main():
    import sys

    if len(sys.argv) != 2:
        return 1
    try:
        emit(WaylandSession.managed(), sys.argv[1])
    except CapabilityError:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
