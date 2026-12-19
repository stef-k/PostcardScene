"""One disposable setup reader. Only the worker touches media."""

import hashlib
import json
import os
import stat
import struct
from contextlib import contextmanager

from postcardscene.filesystem_source import (
    InvalidSource,
    SourceUnavailable,
    _open_media_item,
    classify_media_candidate,
    validate_relative_path,
    validate_source,
)
from postcardscene.photo_sample import Folder, ReadBudget

PREFIX = b"video:"
BLOCK = 64 * 1024
PULL = struct.Struct("!QI")


def _identity(folder, name, fd):
    path = folder.root / name
    with folder.open_root() as root:
        directory = os.fstat(root)
        info = folder.info(root, name)
    pinned = os.fstat(fd)
    folder.verify(path, fd)
    folder.budget.refresh_mounts()
    if not os.path.samestat(info, pinned) or os.readlink(f"/proc/self/fd/{fd}") != str(
        path
    ):
        raise SourceUnavailable
    # Keep mount records (which can include export details) inside this process.
    fields = (
        folder.kind,
        str(path),
        folder.budget.coverage[folder.root],
        folder.budget.coverage[path],
        directory.st_dev,
        directory.st_ino,
        pinned.st_dev,
        pinned.st_ino,
        pinned.st_size,
        pinned.st_mtime_ns,
        pinned.st_ctime_ns,
    )
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


@contextmanager
def _pin(policy, kind, path, name):
    validate_relative_path(name)
    if "/" in name or classify_media_candidate(name) != "video":
        raise InvalidSource
    config = validate_source(kind, dict(path=path, recursive=False), policy)
    if config["path"] != path:
        raise InvalidSource
    folder = Folder(policy, kind, config, ReadBudget())
    with folder.open_root() as root:
        info = folder.info(root, name)
        if not stat.S_ISREG(info.st_mode):
            raise InvalidSource
        # Use the same no-follow pin as #72 inside this already isolated worker.
        with _open_media_item(
            kind, config, policy, name, info.st_size, info.st_mtime_ns
        ) as stream:
            fd = stream.fileno()
            folder.root_info = os.fstat(root)
            folder.recheck_root()
            if not os.path.samestat(info, os.fstat(fd)):
                raise SourceUnavailable
            yield folder, fd, info.st_size


def _serve(connection, policy, packet):
    kind, path, name, expected = json.loads(packet)
    with _pin(policy, kind, path, name) as (folder, fd, size):
        identity = _identity(folder, name, fd)
        if expected is not None and expected != identity:
            connection.sendall(b'{"error":"stale"}')
            return
        connection.sendall(json.dumps(dict(size=size, identity=identity)).encode())
        if expected is None:
            return
        while command := connection.recv(PULL.size + 1):
            offset, count = PULL.unpack(command)
            if not 0 < count <= BLOCK or offset + count > size:
                raise InvalidSource
            data = os.pread(fd, count, offset)
            if len(data) != count or _identity(folder, name, fd) != identity:
                raise SourceUnavailable
            connection.sendall(b"+" + data)


def read_video(connection, policy, packet):
    with connection:
        try:
            _serve(connection, policy, packet)
            return
        except (ValueError, TypeError, RecursionError, struct.error):
            error = b'{"error":"invalid"}'
        except (OSError, SourceUnavailable, RuntimeError):
            error = b'{"error":"unavailable"}'
        try:
            connection.sendall(error)
        except OSError:
            pass
