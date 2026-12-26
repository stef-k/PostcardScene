"""Runtime-owned AF_UNIX endpoint lifecycle and peer authority."""

import errno
import fcntl
import os
import socket
import stat
import struct
from pathlib import Path
from threading import Event, Thread


class PrivateListener:
    """Linux seqpacket framing, owner UID or directory-group primary GID.

    Parent ownership is runtime-user authority, mode 0700 or 0750. A 0750
    directory grants its group socket access (0660); only the owner can replace
    the endpoint. Provisioning chooses group membership, never a request field.
    Only a verified abandoned socket can be reclaimed.
    Ancestors must be trusted and cannot be writable by other users.
    """

    backlog = 1

    def __init__(self, stop_event, path, *, name, directory_owner=None):
        self.directory_owner = directory_owner
        self.stop_event = stop_event
        self.path = Path(path)
        self._closed = Event()
        self._listener = None
        self._directory = None
        self._identity = None
        self._group = None
        self.failure = None
        self.thread = Thread(target=self._run, name=name, daemon=True)

    def _validate_directory(self):
        if not self.path.is_absolute() or self.path.resolve() != self.path:
            raise ValueError("Invalid runtime socket path.")
        info = self.path.parent.lstat()
        mode = stat.S_IMODE(info.st_mode)
        if (
            os.geteuid() == 0
            or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or mode not in (0o700, 0o750)
        ):
            raise ValueError("Invalid runtime directory authority.")
        for parent in self.path.parent.parents:
            ancestor = parent.stat()
            # A sticky root-owned /tmp is safe for private test directories.
            sticky_root = ancestor.st_uid == 0 and ancestor.st_mode & stat.S_ISVTX
            if ancestor.st_uid not in (0, os.geteuid()) or (
                ancestor.st_mode & 0o022 and not sticky_root
            ):
                raise ValueError("Invalid runtime ancestor authority.")
        self._group = info.st_gid if mode == 0o750 else None

    def _reclaim_abandoned(self):
        try:
            fd = os.open(self.path, os.O_PATH | os.O_NOFOLLOW)
        except FileNotFoundError:
            return
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISSOCK(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode)
                != (0o660 if self._group is not None else 0o600)
                or (self._group is not None and info.st_gid != self._group)
            ):
                raise FileExistsError("Unexpected runtime endpoint.")
            # A seqpacket connect can be refused between bind and listen.
            # Linux rejects a datagram probe with EPROTOTYPE even in that
            # window. Only ECONNREFUSED on the pinned inode proves it stale.
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
                probe.setblocking(False)
                if probe.connect_ex(f"/proc/self/fd/{fd}") != errno.ECONNREFUSED:
                    raise FileExistsError("Runtime endpoint may still be owned.")
            if not os.path.samestat(info, self.path.lstat()):
                raise FileExistsError("Runtime endpoint changed.")
            self.path.unlink()
        finally:
            os.close(fd)

    def start(self):
        self._validate_directory()
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self._listener = listener
        try:
            if self.directory_owner is None:
                self._directory = os.open(
                    self.path.parent, os.O_DIRECTORY | os.O_NOFOLLOW
                )
                fcntl.flock(self._directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                # Sibling endpoints share the host's exclusive directory lock.
                self._directory = os.dup(self.directory_owner._directory)
            self._reclaim_abandoned()
            listener.bind(str(self.path))
            info = self.path.lstat()
            self._identity = (info.st_dev, info.st_ino)
            if self._group is not None:
                os.chown(self.path, -1, self._group)
            self.path.chmod(0o660 if self._group is not None else 0o600)
            listener.listen(self.backlog)
            listener.settimeout(0.1)
            self.thread.start()
        except BaseException:
            listener.close()
            self._release_endpoint()
            raise

    def _authorized(self, client):
        _, uid, gid = struct.unpack(
            "3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        return uid == os.geteuid() or (self._group is not None and gid == self._group)

    def _run(self):
        try:
            while not self._closed.is_set() and not self.stop_event.is_set():
                try:
                    client, _ = self._listener.accept()
                except TimeoutError:
                    continue
                with client:
                    self._serve(client)
        except BaseException:
            if not self._closed.is_set():
                self.failure = "control_failed"
                self.stop_event.set()

    def _release_endpoint(self):
        try:
            self._remove_owned_path()
        finally:
            if self._directory is not None:
                os.close(self._directory)
                self._directory = None

    def _remove_owned_path(self):
        if self._identity is None:
            return
        try:
            info = self.path.lstat()
            if (info.st_dev, info.st_ino) == self._identity:
                self.path.unlink()
        except FileNotFoundError:
            pass
        self._identity = None

    def stop(self):
        self._closed.set()
        if self._listener is not None:
            self._listener.close()
        if self.thread.ident is not None:
            self.thread.join(5)
            if self.thread.is_alive():
                raise RuntimeError("Runtime control shutdown failed.")
        self._release_endpoint()
        if self.failure is not None:
            raise RuntimeError("Runtime control failed.")
