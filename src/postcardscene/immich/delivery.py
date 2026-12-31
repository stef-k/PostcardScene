"""One private Scene route per validated placement. No provider details reach HTML."""

import logging
import multiprocessing
import socket
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from threading import Lock
from time import monotonic

from requests.exceptions import SSLError

from postcardscene.connections import files
from postcardscene.connections.destination import Refused
from postcardscene.connections.records import Fault
from postcardscene.video_frame_server import _byte_range

from .api import Client, Denied, require_unchanged
from .media import photo, probe
from .schedule import SOURCE_FAILURES

# One terminal observation per route. Only the server writes this byte.
FAILURES = (
    None,
    "delivery",
    "missing",
    "changed",
    "query",
    "membership",
    "scope",
    *SOURCE_FAILURES,
)


def failure(error):
    if isinstance(error, Denied):
        return error.result["reason"]
    if isinstance(error, Fault):
        return str(error)
    if isinstance(error, Refused):
        return "destination"
    if isinstance(error, SSLError):
        return "tls"
    return "delivery"


@dataclass(frozen=True, repr=False)
class Grant:
    saved: object
    item: object
    asset_id: str
    generation: int
    expires: float
    epoch: int
    started: float = field(default_factory=monotonic, compare=False)

    @property
    def identity(self):
        return self.item.instance, self.asset_id

    def open(self, end, connected=None):
        self.saved.authorize(files.available())
        client = Client(self.saved.config, self.saved.approved, min(end, self.expires))
        client.connected = connected
        account, _ = client.verify(self.saved.secret(), self.saved.config)
        return client, client.member(self.item, self.asset_id, account)


class Seeks:
    """Only the newest valid range may start or continue a body."""

    def __init__(self):
        self.lock = Lock()
        self.current = None
        self.upstream = None

    @contextmanager
    def claim(self, request):
        with self.lock:
            if self.current:
                for sock in (self.current.connection, self.upstream):
                    if sock is not None:
                        with suppress(OSError):
                            sock.shutdown(socket.SHUT_RDWR)
            self.current = request
            self.upstream = None

        def register(sock):
            with self.lock:
                if request is not self.current:
                    sock.close()
                    raise ConnectionAbortedError
                self.upstream = sock

        try:
            with request.server.video_lock:
                if request is not self.current:
                    raise ConnectionAbortedError
                yield register
        finally:
            with self.lock:
                if self.current is request:
                    self.current = self.upstream = None


@dataclass(repr=False)
class Movie:
    grant: Grant
    receiver: object
    lease: object
    asset: object = None
    video: object = None
    outcome: object = field(default_factory=lambda: multiprocessing.RawValue("B", 0))

    def __post_init__(self):
        # The route runs in a child. Pin each range to its starting generation
        # so a late failure cannot withdraw a replacement selection.
        self.generation = multiprocessing.RawValue("Q", self.grant.generation)
        self.range_started = multiprocessing.RawValue("d", monotonic())
        self.range_generation = multiprocessing.RawValue("Q", self.grant.generation)

    @property
    def failed_grant(self):
        return replace(
            self.grant,
            generation=self.range_generation.value,
            started=self.range_started.value,
        )

    @property
    def reason(self):
        return FAILURES[self.outcome.value]

    @property
    def expires(self):
        return 0 if self.reason else self.lease.value

    def ready(self, server):
        if self.video is not None:
            return True
        with server.video_lock:
            if self.receiver.closed:
                return self.video is not None
            with self.receiver:
                if not self.receiver.poll(max(0, server.end - monotonic())):
                    return False
                result = self.receiver.recv()
                if not result or monotonic() >= server.end:
                    return False
                self.asset, self.video = result
                return True

    def serve(self, request):
        if not self.ready(request.server):
            request._headers(404)
            return
        size = self.video.total
        ranges = request.headers.get_all("Range", [])
        try:
            start, end = _byte_range(ranges, size)
        except ValueError:
            request._headers(
                416, Accept_Ranges="bytes", Content_Range=f"bytes */{size}"
            )
            return
        if monotonic() >= self.expires:
            request._headers(404)
            return
        extra = {"Content_Range": f"bytes {start}-{end}/{size}"} if ranges else {}
        if request.command == "HEAD":
            request._headers(
                206 if ranges else 200,
                end - start + 1,
                self.video.mime,
                Accept_Ranges="bytes",
                **extra,
            )
            return
        with request.server.seeks.claim(request) as register:
            if self.reason:
                request._headers(404)
                return
            self.range_started.value = monotonic()
            self.range_generation.value = self.generation.value
            request.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
            request.connection.settimeout(3)
            try:
                self.transfer(request, register, start, end, extra)
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as error:
                with request.server.seeks.lock:
                    if (
                        request.server.seeks.current is request
                        and monotonic() < self.expires
                    ):
                        reason = failure(error)
                        self.outcome.value = (
                            FAILURES.index(reason) if reason in FAILURES else 1
                        )
                raise

    def transfer(self, request, register, start, end, extra):
        grant = replace(self.grant, expires=self.expires)
        client, asset = grant.open(min(grant.expires, monotonic() + 10), register)
        require_unchanged(self.asset, asset)
        stream = self.video.stream(client, asset, start, end)
        try:
            first = next(stream)
            if monotonic() >= client.deadline:
                raise TimeoutError
            request._headers(
                206 if extra else 200,
                end - start + 1,
                self.video.mime,
                Accept_Ranges="bytes",
                **extra,
            )
            request.connection.settimeout(0.25)
            self.write_body(request.connection, first)
            for data in stream:
                if monotonic() >= self.expires:
                    raise TimeoutError
                self.write_body(request.connection, data)
        finally:
            stream.close()

    def write_body(self, connection, data):
        # Buffered or paused Chrome can stop reading for longer than the
        # upstream read timeout. Keep one chunk and recheck the live lease.
        remaining = memoryview(data)
        while remaining:
            if monotonic() >= self.expires:
                raise TimeoutError
            try:
                sent = connection.send(remaining)
            except TimeoutError:
                continue
            if not sent:
                raise BrokenPipeError
            remaining = remaining[sent:]


def prepare(channel, grant, end, verify_only, capacity=32 << 20):
    """Run in a disposable process, with playback bytes retained here until claimed."""
    logging.disable(logging.CRITICAL)
    with channel:
        try:
            client, asset = grant.open(end)
            if verify_only:
                channel.send(asset)
                return
            if asset.kind == "VIDEO":
                channel.send((asset, probe(client, asset)))
                return
            image = photo(
                client, asset, grant.saved.config["originals"], capacity=capacity
            )
            require_unchanged(
                asset,
                client.member(
                    grant.item, grant.asset_id, grant.saved.config["account"]
                ),
            )
            channel.send(
                (
                    asset,
                    image.width,
                    image.height,
                    image.mime,
                    image.rendition,
                    len(image.data),
                )
            )
            if channel.recv_bytes(4) == b"read":
                view = memoryview(image.data)
                for pos in range(0, len(view), 65536):
                    channel.send_bytes(view[pos : pos + 65536])
        except (Denied, Fault, Refused, SSLError) as error:
            channel.send(failure(error))
        except Exception:
            # Fail only this route, without carrying arbitrary provider diagnostics.
            return


@dataclass(frozen=True, repr=False)
class PhotoRoute:
    identity: tuple
    mime: str
    size_bytes: int
    display_width: int
    display_height: int
