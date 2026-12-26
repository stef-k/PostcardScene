"""Private, bounded compositor-command channel for fixed playback actions."""

import errno
import fcntl
import os
import select
import socket
import stat
import struct
from pathlib import Path
from xml.etree import ElementTree

from . import WaylandSession
from ._capability import CapabilityError, CapabilityStatus, Deadline
from .control_protocol import Action

EMITTER = Path("/opt/postcardscene/venv/bin/postcardscene-input-emitter")
REVEAL = "reveal"
EVENTS = frozenset(action.value.encode("ascii") for action in Action) | {
    REVEAL.encode()
}
SOCKET_NAME = "postcardscene-input.sock"

# Linux sock_diag UAPI, querying only the peer of one pinned datagram socket.
_NETLINK_SOCK_DIAG = 4
_SOCK_DIAG_BY_FAMILY = 20
_NLM_F_REQUEST = 1
_UDIAG_SHOW_PEER = 4
_UNIX_DIAG_PEER = 2
_NL_HEADER = struct.Struct("=IHHII")
_DIAG_MESSAGE = struct.Struct("=BBBBIII")
_NL_ATTRIBUTE = struct.Struct("=HH")


def _peer_inode(probe):
    inode = os.fstat(probe.fileno()).st_ino
    no_filter = 0xFFFFFFFF  # Any state and no cookie filter for this live FD.
    request = struct.pack(
        "=BBHIIIII",
        socket.AF_UNIX,
        0,
        0,
        no_filter,
        inode,
        _UDIAG_SHOW_PEER,
        no_filter,
        no_filter,
    )
    header = _NL_HEADER.pack(
        _NL_HEADER.size + len(request), _SOCK_DIAG_BY_FAMILY, _NLM_F_REQUEST, 1, 0
    )
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, _NETLINK_SOCK_DIAG) as diag:
        diag.settimeout(0.1)
        diag.sendto(header + request, (0, 0))
        data, sender = diag.recvfrom(256)
    if sender != (0, 0) or len(data) < _NL_HEADER.size + _DIAG_MESSAGE.size:
        raise ValueError
    size, kind, _, sequence, _ = _NL_HEADER.unpack_from(data)
    family, sock_type, _, _, reported, *_ = _DIAG_MESSAGE.unpack_from(
        data, _NL_HEADER.size
    )
    if (size, kind, sequence) != (len(data), _SOCK_DIAG_BY_FAMILY, 1) or (
        family,
        sock_type,
        reported,
    ) != (socket.AF_UNIX, socket.SOCK_DGRAM, inode):
        raise ValueError
    offset = _NL_HEADER.size + _DIAG_MESSAGE.size
    peer = None
    while offset + _NL_ATTRIBUTE.size <= size:
        length, attribute = _NL_ATTRIBUTE.unpack_from(data, offset)
        if not _NL_ATTRIBUTE.size <= length <= size - offset:
            raise ValueError
        if attribute == _UNIX_DIAG_PEER:
            if length != 8 or peer is not None:
                raise ValueError
            (peer,) = struct.unpack_from("=I", data, offset + _NL_ATTRIBUTE.size)
        offset += (length + 3) & ~3
    if offset != size or peer is None:
        raise ValueError
    return peer


class InputChannel:
    def __init__(self, session):
        self.session = session
        self.path = session.control_directory / SOCKET_NAME
        self._socket = None
        self._directory = None
        self._bound = False
        self._bound_fd = None
        self.status = CapabilityStatus(False, "stopped")

    def start(self):
        if self._socket is not None and self.status.available:
            return
        if self._directory is not None:
            error = CapabilityError("cleanup_failed")
            error.cleanup_failed = True
            raise error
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
            self._bound = True
            self._verify_bound_endpoint()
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

    def _open_endpoint(self):
        return os.open(SOCKET_NAME, os.O_PATH | os.O_NOFOLLOW, dir_fd=self._directory)

    def _matches_endpoint(self, info):
        current = self._endpoint()
        return (info.st_dev, info.st_ino) == (current.st_dev, current.st_ino)

    def _verify_bound_endpoint(self):
        fd = self._open_endpoint()
        try:
            info = os.fstat(fd)
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid():
                raise ValueError
            # The path inode and the socket FD's sockfs inode are different.
            # Connect to the pinned file and ask Linux which live socket it
            # reached. Neither the probe nor diagnostics send an input datagram.
            path = f"/proc/self/fd/{fd}"
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
                probe.setblocking(False)
                probe.connect(path)
                if _peer_inode(probe) != os.fstat(self._socket.fileno()).st_ino:
                    raise ValueError
            if not self._matches_endpoint(info):
                raise ValueError
            self._bound_fd = fd
            os.chmod(path, 0o600)
            if not self._matches_endpoint(info):
                raise ValueError
        finally:
            if self._bound_fd != fd:
                os.close(fd)

    def _reclaim_socket(self):
        try:
            fd = self._open_endpoint()
        except FileNotFoundError:
            return
        try:
            previous = os.fstat(fd)
            if not stat.S_ISSOCK(previous.st_mode) or previous.st_uid != os.geteuid():
                raise ValueError
            # Only ECONNREFUSED proves no receiver for this pinned inode.
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
                probe.setblocking(False)
                try:
                    probe.connect(f"/proc/self/fd/{fd}")
                except OSError as error:
                    if error.errno != errno.ECONNREFUSED:
                        raise
                else:
                    raise ValueError
            if not self._matches_endpoint(previous):
                raise ValueError
            os.unlink(SOCKET_NAME, dir_fd=self._directory)
        finally:
            os.close(fd)

    def receive(self, *, timeout_seconds=0.1, cancelled=None):
        deadline = Deadline(timeout_seconds, cancelled)
        if self._socket is None:
            raise CapabilityError("input_unavailable")
        try:
            while True:
                if select.select([self._socket], [], [], deadline.check())[0]:
                    return self._receive_action()
        except CapabilityError as error:
            if error.reason == "timeout":
                return None
            raise
        except OSError:
            self.status = CapabilityStatus(False, "input_unavailable")
            raise CapabilityError("input_unavailable") from None

    def _receive_action(self):
        data = self._socket.recv(33, socket.MSG_DONTWAIT)
        if data not in EVENTS:
            raise CapabilityError("protocol_failed")
        return data.decode("ascii")

    def _queued_failure(self):
        deadline = Deadline(0.1)
        try:
            while True:
                deadline.check()
                self._receive_action()
        except BlockingIOError:
            return None
        except CapabilityError as error:
            if error.reason == "protocol_failed":
                return error
        except OSError:
            pass
        return CapabilityError("protocol_unverified")

    def _remove_owned_path(self):
        if not self._bound:
            return
        if self._bound_fd is None:
            raise CapabilityError("cleanup_failed")
        try:
            if not self._matches_endpoint(os.fstat(self._bound_fd)):
                raise CapabilityError("cleanup_failed")
            os.unlink(SOCKET_NAME, dir_fd=self._directory)
        except FileNotFoundError:
            pass
        fd, self._bound_fd = self._bound_fd, None
        os.close(fd)
        self._bound = False

    def stop(self):
        self.status = CapabilityStatus(False, "stopped")
        primary = None
        try:
            try:
                bound = self._bound
                self._remove_owned_path()
                # Unlink first to stop new senders by path. Never deliver
                # retired input, but validate any datagrams still queued.
                if bound and self._socket is not None:
                    primary = self._queued_failure()
            finally:
                if self._socket is not None:
                    self._socket.close()
                    self._socket = None
            if self._directory is not None:
                directory, self._directory = self._directory, None
                os.close(directory)
        except (CapabilityError, OSError):
            primary = primary or CapabilityError("cleanup_failed")
            primary.cleanup_failed = True
        if primary is not None:
            self.status = CapabilityStatus(False, primary.reason)
            raise primary from None


def emit(session, event):
    """Fixed emitter destination under validated application runtime authority."""
    if not isinstance(event, str) or event not in (REVEAL, *Action):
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


def probe_keybinding(emitter: Path, *, trusted=False):
    """Build the probe or the fixed reveal-only appliance binding.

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
    if trusted:
        binding = ElementTree.Element("keybind", key="F12", onRelease="yes")
    action = ElementTree.SubElement(binding, "action", name="Execute")
    ElementTree.SubElement(
        action, "command"
    ).text = f"{emitter} {REVEAL if trusted else Action.ACTIVITY}"
    return ElementTree.tostring(binding, encoding="unicode")


def setup_keyboard(emitter):
    """Consume browser accelerators before Chrome while preserving editing keys."""
    keyboard = ElementTree.Element("keyboard")
    keyboard.append(ElementTree.fromstring(probe_keybinding(emitter, trusted=True)))
    # 'None' clears a mapping and passes the key to Chrome. Switching to
    # the current desktop consumes it without launching a helper or moving focus.
    for modifier, keys in (
        (
            "",
            "F1 F3 F5 F6 F7 F10 F11 Menu XF86Back XF86Forward XF86HomePage XF86Search",
        ),
        ("S-", "Escape F3 F5 F6 F10 F11 F12"),
        ("A-S-", "b i t"),
        ("A-", "Left Right Home F4 d e f space"),
        (
            "C-",
            "b d e f g h i j k l m n o p q r s t u w F4 F5 F6 F12 Tab Page_Up Page_Down 1 2 3 4 5 6 7 8 9",
        ),
        ("C-S-", "a b c d e f g h i j k l m n o p q r s t u w Delete Tab F12"),
    ):
        for key in keys.split():
            binding = ElementTree.SubElement(keyboard, "keybind", key=modifier + key)
            ElementTree.SubElement(binding, "action", name="GoToDesktop", to="current")
    return keyboard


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
