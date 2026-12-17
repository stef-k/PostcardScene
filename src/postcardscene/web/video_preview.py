"""One authenticated export, held until Waitress disposes of its backing buffer."""

import mmap
import threading
from collections import Counter
from pathlib import Path
from time import monotonic

from flask import Response, current_app, request
from sqlalchemy.exc import SQLAlchemyError
from waitress.buffers import ReadOnlyFileBasedBuffer

from postcardscene import configuration, video_ipc
from postcardscene.persistence import DatabaseError
from postcardscene.settings import video_policy
from postcardscene.video_policy import MIB, PACKET, residual_charges

_slot = threading.Lock()
_next_start = 0
SLICE = configuration.VIDEO_SLICE
SYSTEM = SLICE.parent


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
    if not approved():
        return dict(
            video_error="Host approval and a supported installation are required."
        )
    try:
        policy = video_policy(database)
    except (DatabaseError, SQLAlchemyError):
        return dict(video_error="We cannot read the preview budget. Check Settings.")
    if not policy.head:
        return dict(
            video_error=f"{policy.mib} MiB is retired. Choose a supported video preview memory budget in Settings → Advanced."
        )
    return dict(video_policy=policy.browser)


def _capacity(path, required):
    current = int((path / "memory.current").read_text())
    if current <= 0:
        return False
    for name in ("memory.max", "memory.high"):
        limit = (path / name).read_text().strip()
        if limit != "max" and int(limit) - current < required:
            return False
    return True


def _counters(path):
    return dict(line.split() for line in path.read_text().splitlines())


def _owner_cost(path, demand, ceiling):
    stats = _counters(path / "memory.stat")
    swapped = int((path / "memory.swap.current").read_text())
    anon = int(stats["anon"])
    if swapped < 0 or anon <= 0 or anon + swapped > ceiling:
        raise ValueError
    if not _capacity(path, demand + swapped):
        raise ValueError
    return swapped, residual_charges(stats)


def _headroom(policy):
    prefix = f"0::/system.slice/{SLICE.name}/"
    membership = Path("/proc/self/cgroup").read_text().strip()
    if not membership.startswith(prefix):
        return False
    group = membership.removeprefix(prefix)
    if "/" in group or not group.endswith(".service"):
        return False
    https = current_app.extensions["video_transport"] == "https-caddy-v1"
    web, runtime, proxy = policy.demands(https)
    reserve = configuration.VIDEO_PLAYBACK_RESERVE
    # Reject owners outside the trial's residency envelope. Never deduct
    # presumed idle bytes or use another owner's reclamation as credit.
    services = [
        (group, web, 96 * MIB),
        ("postcardscene-runtime.service", runtime + reserve, 160 * MIB),
    ]
    if https:
        services.append(("caddy.service", proxy, 48 * MIB))
    pins = _counters(Path("/proc/vmstat"))
    acquired = int(pins["nr_foll_pin_acquired"])
    if acquired < 0 or acquired != int(pins["nr_foll_pin_released"]):
        return False
    swap = 0
    residual = Counter()
    try:
        for name, demand, ceiling in services:
            swapped, cost = _owner_cost(SLICE / name, demand, ceiling)
            swap += swapped
            residual.update(cost)
        # A stopped unit can leave charges in the hierarchy. Take the
        # larger reading per category, since the slice includes live units
        # and hierarchical counters may lag the service samples.
        parent = _counters(SLICE / "memory.stat")
        residual |= residual_charges(parent)
        parent_swap = int((SLICE / "memory.swap.current").read_text())
        if parent_swap < 0:
            return False
        swap = max(swap, parent_swap)
    except ValueError:
        return False
    outer = int(_counters(SYSTEM / "memory.stat")["sock"])
    if outer < 0:
        return False
    # Sockets have a separate admission limit. Count them only once.
    sockets = max(outer, residual.pop("sock", 0))
    additional = web + runtime + proxy
    required = additional + reserve + swap
    available = next(
        line
        for line in Path("/proc/meminfo").read_text().splitlines()
        if line.startswith("MemAvailable:")
    )
    _, value, unit = available.split()
    return (
        unit == "kB"
        and int(value) * 1024 >= required
        and _capacity(SYSTEM, required)
        and _capacity(SLICE, required)
        and policy.admits(
            additional,
            sockets,
            swap + residual.total(),
        )
    )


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
        if not policy.head:
            raise video_ipc.Refused("retired")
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
