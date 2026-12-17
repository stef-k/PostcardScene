"""One disposable folder walk and one pinned video read."""

import json
import os
from contextlib import closing

from postcardscene.filesystem_source import (
    SourceUnavailable,
    _open_media_item,
    classify_media_candidate,
    validate_source,
)
from postcardscene.photo_sample import Folder, ReadBudget


def _choose(folder, fd, policy):
    count = 0
    with closing(folder.files(fd)) as files:
        for relative, info in files:
            if classify_media_candidate(relative.name) != "video":
                continue
            folder.has_video = True
            count += 1
            suffix = relative.suffix.lower()
            if info.st_size > policy.ceiling:
                folder.truncated = True
            elif info.st_size and suffix in (".mp4", ".webm"):
                return relative, info, suffix[1:]
            if count == 8:
                folder.truncated = True
                break
    return None


def _check_pin(folder, relative, info, fd):
    current = os.fstat(fd)
    path = folder.root / relative
    folder.verify(path, fd)
    if (
        not os.path.samestat(info, current)
        or (info.st_size, info.st_mtime_ns) != (current.st_size, current.st_mtime_ns)
        or os.readlink(f"/proc/self/fd/{fd}") != str(path)
    ):
        raise SourceUnavailable


def _read(folder, policy, send):
    with folder.open_root() as fd:
        folder.root_info = os.fstat(fd)
        selected = _choose(folder, fd, policy)
    if not selected:
        folder.recheck_root()
        folder.budget.refresh_mounts()
        return (
            "limit"
            if folder.truncated
            else "unsupported"
            if folder.has_video
            else "absent"
        )
    relative, info, format = selected
    size = info.st_size
    with _open_media_item(
        folder.kind, folder.config, folder.policy, str(relative), size, info.st_mtime_ns
    ) as stream:
        fd = stream.fileno()
        _check_pin(folder, relative, info, fd)
        for offset, length in policy.packets(format, size):
            data = os.pread(fd, length, offset)
            if len(data) != length:
                raise SourceUnavailable
            if offset == 0:
                if not (
                    data[4:8] == b"ftyp"
                    if format == "mp4"
                    else data.startswith(b"\x1aE\xdf\xa3")
                ):
                    return "unsupported"
                send(json.dumps(dict(format=format, size=size)).encode())
            send(b"\0" + data)
        _check_pin(folder, relative, info, fd)
        folder.recheck_root()
        folder.budget.refresh_mounts()


def sample_video(connection, roots, request, policy):
    try:
        kind = request["kind"]
        config = validate_source(
            kind, dict(path=request["path"], recursive=request["recursive"]), roots
        )
        if config["path"] != request["path"]:
            raise ValueError
        folder = Folder(roots, kind, config, ReadBudget())
        folder.has_video = False
        error = _read(folder, policy, connection.sendall)
    except TimeoutError:
        error = "timeout"
    except MemoryError:
        error = "memory"
    except (OSError, ValueError, TypeError, SourceUnavailable):
        error = "storage"
    try:
        connection.sendall(json.dumps({"error": error}).encode() if error else b"done")
    except BrokenPipeError:
        # The listener already retired this request.
        return
