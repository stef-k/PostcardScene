"""One authenticated export, held until Waitress disposes of its backing buffer."""

import mmap
import threading
from pathlib import Path
from time import monotonic

from flask import Response, current_app, request
from sqlalchemy.exc import SQLAlchemyError
from waitress.buffers import ReadOnlyFileBasedBuffer

from postcardscene import configuration, video_ipc
from postcardscene.persistence import DatabaseError
from postcardscene.settings import video_policy
from postcardscene.video_policy import MIB, PACKET

_slot = threading.Lock()
_next_start = 0
SYSTEM = Path("/sys/fs/cgroup/system.slice")


class Sample(mmap.mmap):
    """Release the body on wrapper disposal, independent of allocator retention."""

    def read(self, size=-1):
        # Waitress can request the full socket send buffer on each flush.
        return super().read(min(size, PACKET) if size >= 0 else size)

    def close(self):
        if not self.closed:
            super().close()
            _slot.release()


def approved():
    return configuration.video_approved(current_app.extensions.get("video_transport"))


def editor_policy(database):
    if approved():
        try:
            return video_policy(database).browser
        except (DatabaseError, SQLAlchemyError):
            return None


def _capacity(path, required):
    current = int((path / "memory.current").read_text())
    if current <= 0:
        return None
    for name in ("memory.max", "memory.high"):
        limit = (path / name).read_text().strip()
        if limit != "max" and int(limit) - current < required:
            return None
    return current


def _headroom(policy):
    prefix = "0::/system.slice/"
    membership = Path("/proc/self/cgroup").read_text().strip()
    if not membership.startswith(prefix):
        return False
    group = membership.removeprefix(prefix)
    if "/" in group or not group.endswith(".service"):
        return False
    stats = dict(
        line.split() for line in (SYSTEM / "memory.stat").read_text().splitlines()
    )
    sockets = int(stats["sock"])
    if not 0 <= sockets < policy.socket_limit:
        return False
    budget = policy.mib * MIB
    services = [group, "postcardscene-runtime.service"]
    if current_app.extensions["video_transport"] == "https-caddy-v1":
        services.append("caddy.service")
    # Charge outstanding allocations in full. No baseline can prove which
    # bytes retired across service restarts or unrelated reclamation.
    scopes = [SYSTEM / service for service in services]
    scopes.append(SYSTEM.parent / "user.slice")
    charge = policy.admission_bytes + sockets
    reserve = configuration.VIDEO_PLAYBACK_RESERVE
    available = next(
        line
        for line in Path("/proc/meminfo").read_text().splitlines()
        if line.startswith("MemAvailable:")
    )
    if int(available.split()[1]) * 1024 < budget + reserve:
        return False
    for path in [SYSTEM, *scopes]:
        current = _capacity(path, budget + reserve)
        if current is None:
            return False
        if path != SYSTEM:
            swap = int((path / "memory.swap.current").read_text())
            if swap < 0:
                return False
            charge += current + swap
            if charge > budget:
                return False
    return True


def _reserve(policy):
    global _next_start
    if monotonic() < _next_start:
        raise video_ipc.Refused("busy")
    try:
        if not _headroom(policy):
            raise video_ipc.Refused("memory")
    except (OSError, ValueError, KeyError, StopIteration, IndexError):
        raise video_ipc.Refused("memory") from None
    _next_start = monotonic() + policy.spacing


def _folder(book):
    index = int(request.form["index"])
    with book.database.transaction() as session:
        draft = book.load(session, request.form["draft"], request.form["revision"])
        if index in draft.conflicts or not 0 <= index < len(draft.content.groups):
            raise ValueError
        group = draft.content.groups[index]
        if group.picks is not None:
            raise ValueError
        return group.folder


def _export(book, buffer, policy, deadline):
    folder = _folder(book)
    format, size = video_ipc.fetch(folder, policy, deadline, buffer)
    if (
        not approved()
        or _folder(book) != folder
        or video_policy(book.database) != policy
    ):
        raise video_ipc.Refused("changed")
    if monotonic() >= deadline:
        raise TimeoutError
    length = buffer.tell()
    if length != sum(n for _, n in policy.windows(format, size)):
        raise video_ipc.Refused("runtime")
    buffer.resize(length)
    buffer.seek(0)
    return Response(
        ReadOnlyFileBasedBuffer(buffer),
        content_type="application/octet-stream",
        direct_passthrough=True,
        headers={
            "Content-Disposition": "attachment",
            "Content-Length": str(length),
            "X-Preview-Format": format,
            "X-Preview-Size": str(size),
            "X-Preview-Policy": policy.identity,
        },
    )


def _valid():
    return (
        request.headers.get("Origin") == request.host_url.rstrip("/")
        and not request.query_string
        and request.mimetype == "application/x-www-form-urlencoded"
        and set(request.form) == {"csrf_token", "draft", "revision", "index"}
        and all(len(request.form.getlist(k)) == 1 for k in request.form)
        and request.form["index"].isascii()
        and request.form["index"].isdigit()
        and not any(
            k in request.headers
            for k in (
                "Range",
                "If-Range",
                "If-None-Match",
                "If-Match",
                "If-Modified-Since",
                "If-Unmodified-Since",
            )
        )
    )


def preview(book):
    if not approved():
        return {"error": "disabled"}, 403
    if not _valid():
        return {"error": "invalid"}, 400
    if request.environ.get("wsgi.file_wrapper") is not ReadOnlyFileBasedBuffer:
        return {"error": "runtime"}, 503
    if not _slot.acquire(False):
        return {"error": "busy"}, 409
    buffer = None
    transferred = False
    try:
        deadline = monotonic() + 5
        policy = video_policy(book.database)
        _reserve(policy)
        try:
            buffer = Sample(-1, policy.head + policy.tail, flags=mmap.MAP_PRIVATE)
        except OSError:
            raise MemoryError from None
        result = _export(book, buffer, policy, deadline)
        transferred = True
        return result
    except video_ipc.Refused as error:
        return {"error": str(error)}, 409
    except MemoryError:
        return {"error": "memory"}, 503
    except TimeoutError:
        return {"error": "timeout"}, 504
    except (OSError, RecursionError, DatabaseError, SQLAlchemyError):
        return {"error": "runtime"}, 503
    except ValueError:
        return {"error": "changed"}, 409
    finally:
        if buffer is None:
            _slot.release()
        elif not transferred:
            buffer.close()
