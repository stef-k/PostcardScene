"""Authenticated native media requests. No source filesystem access here."""

import json
import re
import socket
import sys
from collections import OrderedDict
from contextlib import ExitStack
from secrets import token_urlsafe
from threading import BoundedSemaphore, Event, Lock, Thread
from time import monotonic, sleep
from types import MethodType
from urllib.parse import urlsplit

from flask import Blueprint, Response, request, session, url_for
from flask_login import current_user
from sqlalchemy.exc import SQLAlchemyError
from waitress.channel import HTTPChannel

from postcardscene.draft_snapshot import TOKEN
from postcardscene.persistence import DatabaseError
from postcardscene.photo_client import REQUEST_LIMIT, PhotoClient, media_request
from postcardscene.preview_reader import BLOCK, PREFIX, PULL
from postcardscene.web.photo_editor import (
    NetworkReserved,
    approved_path,
    check_location,
)
from postcardscene.web.presentations import drafts

video_preview = Blueprint("video_preview", __name__)
_slots = BoundedSemaphore(2)
_choices = OrderedDict()
_lock = Lock()
_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".mpg": "video/mpeg",
    ".mpeg": "video/mpeg",
    ".mts": "video/mp2t",
    ".m2ts": "video/mp2t",
}


@video_preview.before_request
def authorize():
    if not current_user.is_authenticated:
        return {"error": "login_required"}, 401
    headers = request.headers
    origin = request.host_url.rstrip("/")
    if (
        headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
        or headers.get("Origin", origin) != origin
    ):
        return {"error": "forbidden"}, 403
    if "Referer" in headers:
        try:
            ref = urlsplit(headers["Referer"])
            if f"{ref.scheme}://{ref.netloc}" != origin:
                return {"error": "forbidden"}, 403
        except ValueError:
            return {"error": "forbidden"}, 403


def _range(value, size):
    if value is None:
        return 0, size
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", value, re.I)
    if not match or not any(match.groups()):
        raise ValueError
    # Clamp arbitrarily long decimal fields without large integer conversion.
    first, last = (
        int((s.lstrip("0") or "0")[:20]) if s else None for s in match.groups()
    )
    if first is None:
        return max(0, size - last), size
    if last is not None and last < first:
        raise ValueError
    return first, size if last is None else min(size, last + 1)


def _pull(client, start, end):
    count = min(BLOCK, end - start)
    data = client.exchange(PULL.pack(start, count), monotonic() + 5)
    if len(data) != count + 1 or not data.startswith(b"+"):
        if data == b'{"error":"timeout"}':
            raise TimeoutError
        raise OSError
    return data[1:]


class _Delivery:
    """One local response on the pinned Waitress channel and TCP connection."""

    def __init__(self, callback):
        if (
            not isinstance(callback, MethodType)
            or callback.__func__ is not HTTPChannel.check_client_disconnected
            or not isinstance(callback.__self__, HTTPChannel)
        ):
            raise OSError
        channel = self.channel = callback.__self__
        sock = self.socket = getattr(channel, "socket", None)
        if (
            not isinstance(sock, socket.socket)
            or sock.fileno() < 0
            or not channel.connected
            or not getattr(channel, "requests", None)
            or channel.server.active_channels.get(sock.fileno()) is not channel
        ):
            raise OSError
        if sock.getpeername() != channel.addr:
            raise OSError
        self.request = channel.requests[0]

    def current(self):
        channel = self.channel
        return (
            channel.connected
            and channel.socket is self.socket
            and channel.requests
            and channel.requests[0] is self.request
        )

    def interrupt(self):
        # Serialize with Waitress handle_close. Never resolve a saved descriptor
        # or act on a successor request on a persistent connection.
        with self.channel.outbuf_lock:
            if self.current():
                try:
                    self.socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    print("Local preview interruption failed.", file=sys.stderr)


def _watch_delivery(visit, delivery, done):
    # Waitress can block inside write_soon indefinitely. Interrupt only this
    # channel, leaving buffer disposal and request cleanup to its event loop.
    while not done.wait(0.1):
        try:
            visit.check_media()
        except (OSError, DatabaseError, SQLAlchemyError):
            if not done.is_set():
                delivery.interrupt()
            return


def _monitor(visit, delivery, resources):
    if not delivery.current():
        raise OSError
    done = Event()
    watcher = Thread(target=_watch_delivery, args=(visit, delivery, done), daemon=True)
    watcher.start()
    resources.callback(watcher.join)
    resources.callback(done.set)
    visit.streaming = True


def _body(client, first, start, end, resources, check, delivery):
    try:
        check()
        yield first
        start += len(first)
        while start < end:
            check()
            data = _pull(client, start, end)
            start += len(data)
            check()
            yield data
    except (OSError, ValueError, DatabaseError, SQLAlchemyError):
        # Drop even queued local blocks. Remote responses retain the ordinary
        # short Content-Length close.
        if delivery:
            delivery.interrupt()
    finally:
        # Even on failed interruption, keep visit EOF fenced until Waitress
        # discards or drains the last queued bytes below the high watermark.
        while delivery and delivery.current() and delivery.channel.total_outbufs_len:
            sleep(0.025)
        resources.close()


def _response(client, size, name, resources, check, delivery):
    header = (
        request.headers.get("Range")
        if request.method == "GET" and "If-Range" not in request.headers
        else None
    )
    try:
        start, end = _range(header, size)
    except ValueError:
        return {"error": "invalid_range"}, 400
    headers = {"Accept-Ranges": "bytes", "Cross-Origin-Resource-Policy": "same-origin"}
    if header is not None:
        if start >= end:
            headers["Content-Range"] = f"bytes */{size}"
            return {"error": "unsatisfiable"}, 416, headers
        headers["Content-Range"] = f"bytes {start}-{end - 1}/{size}"
    headers["Content-Length"] = str(end - start)
    body = None
    if request.method == "GET" and end > start:
        first = _pull(client, start, end)
        check()
        if delivery:
            _monitor(client.visit, delivery, resources)
        body = _body(client, first, start, end, resources, check, delivery)
    return Response(
        body,
        206 if header else 200,
        headers,
        mimetype=_TYPES["." + name.rsplit(".", 1)[-1].lower()],
    )


def _owner():
    visit = media_request.get()
    return current_user.id, session.get("csrf_token"), visit.binding if visit else None


def _open_preview(client, packet):
    # A previous response may have finished just before its reader exits.
    # Retry only refused admissions, off the serial photo listener.
    start = monotonic()
    while True:
        result = json.loads(client.exchange(packet, start + 5))
        if result.get("error") != "busy" or monotonic() >= start + 0.25:
            return result
        client.close()
        sleep(0.025)


def _request(choice, draft_id, identity=None, rich_context=None):
    book = drafts()
    kind, path, name = choice
    try:
        if not TOKEN.fullmatch(draft_id) or approved_path(book, kind, path) != path:
            raise ValueError
    except ValueError:
        return {"error": "invalid"}, 400
    draft = None

    def check():
        # Streaming outlives Flask's request context. Recheck in a short
        # snapshot, never holding SQLite across IPC or a WSGI yield.
        nonlocal draft
        if client.visit:
            client.visit.check_media()
        with book.database.transaction() as session:
            if rich_context:
                from postcardscene.web.rich import video_choice

                if video_choice(book, session, draft_id, rich_context) != choice:
                    raise ValueError
                return
            draft = book.current(session, draft_id, draft)
            check_location(session, draft, kind, path)

    packet = PREFIX + json.dumps([*choice, identity], ensure_ascii=False).encode()
    if len(packet) > REQUEST_LIMIT:
        return {"error": "invalid"}, 400
    if not _slots.acquire(False):
        return {"error": "busy"}, 503
    resources = ExitStack()
    resources.callback(_slots.release)
    client = PhotoClient(
        disconnected=request.environ.get("waitress.client_disconnected")
    )
    resources.callback(client.close)
    streaming = False

    try:
        # PhotoClient calls the callback on its very first exchange.
        delivery = None
        if client.visit and (
            request.method == "GET" or client.disconnected is not None
        ):
            delivery = _Delivery(client.disconnected)
        check()
        result = _open_preview(client, packet)
        check()
        if error := result.get("error"):
            return result, {"invalid": 400, "stale": 409, "timeout": 504}.get(
                error, 503
            )
        if identity is None:
            key = token_urlsafe(24)
            with _lock:
                _choices[key] = (
                    _owner(),
                    choice,
                    draft_id,
                    result["identity"],
                    rich_context,
                )
                if len(_choices) > 64:
                    _choices.popitem(last=False)
            return {"url": url_for("video_preview.stream", key=key)}
        response = _response(client, result["size"], name, resources, check, delivery)
        if isinstance(response, Response) and response.is_streamed:
            # WSGI may close without ever starting the body iterator.
            response.call_on_close(resources.close)
            streaming = True
        return response
    except TimeoutError:
        return {"error": "timeout"}, 504
    except NetworkReserved:
        return {"error": "network_reserved" if identity is None else "stale"}, 409
    except ValueError:
        return {"error": "stale"}, 409
    except (OSError, DatabaseError, SQLAlchemyError):
        return {"error": "unavailable"}, 503
    finally:
        if not streaming:
            resources.close()


@video_preview.post("/setup/video")
def select_video():
    return _request(
        tuple(request.form.get(field) for field in ("kind", "path", "name")),
        request.form["draft"],
    )


@video_preview.get("/setup/video/<key>")
def stream(key):
    with _lock:
        entry = _choices.get(key)
    if not entry or entry[0] != _owner():
        return {"error": "stale"}, 404
    return _request(*entry[1:])
