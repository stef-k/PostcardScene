"""One generation, one private origin. File opens stay in a disposable process."""

import json
import mimetypes
import multiprocessing
import os
import secrets
from contextlib import ExitStack
from http.server import HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from threading import BoundedSemaphore, Lock, Thread
from time import monotonic

from PIL import Image

from postcardscene.filesystem_source import SourceUnavailable, open_image_item
from postcardscene.graphics.chromium._publication import GATE
from postcardscene.immich.delivery import Movie, PhotoRoute, Seeks
from postcardscene.mounted_source import _check_open_mount, _cleanup_worker
from postcardscene.video_delivery import _MIME, VideoDelivery, VideoError, VideoFailure
from postcardscene.video_file import _open_selected
from postcardscene.video_frame_page import VIDEO_CONTROLLER, _hash
from postcardscene.video_frame_server import VideoRequest

STYLE = """
html,body,main { margin:0; width:100%; height:100%; overflow:hidden; background:black }
body[data-prepared] main,body>video {opacity:0}
"""
ROOT = Path(__file__).parent


def page(layers, fade, end):
    geometry = (ROOT / "web/static/weather-card.js").read_text() + (
        ROOT / "web/static/scene-layout.js"
    ).read_text()
    controller = (ROOT / "runtime/rich-frame.js").read_text()
    data = json.dumps(
        dict(layers=layers, fade=fade, ms=max(0, (end - monotonic()) * 1000))
    ).replace("<", "\\u003c")
    script = (
        geometry
        + ";\n"
        + VIDEO_CONTROLLER
        + f"const plan={data};\n"
        + controller
        + GATE
        + "})();"
    )
    html = (
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<style>{STYLE}</style><body data-prepared><main></main><video muted playsinline disablepictureinpicture></video><script>{script}</script>"
    )
    csp = (
        "default-src 'none'; media-src 'self'; img-src 'self'; "
        f"style-src 'sha256-{_hash(STYLE)}'; script-src 'sha256-{_hash(script)}'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return html.encode(), csp


class Request(VideoRequest):
    def do_GET(self):
        server = self.server
        if not self._valid_request():
            self._headers(404)
            return
        if self.path == server.page_path:
            self._headers(200, len(server.page), "text/html; charset=utf-8")
            self.wfile.write(server.page)
        elif self.path == server.page_path + "media" and server.video:
            if isinstance(server.video, Movie):
                server.video.serve(self)
            else:
                with server.video_lock:
                    self._video()
        elif self.path in server.assets and monotonic() < server.end:
            with server.stills:
                asset = server.assets.pop(self.path, None)
                if asset:
                    self._still(*asset)
                else:
                    self._headers(404)
        else:
            self._headers(404)

    def do_HEAD(self):
        if (
            self._valid_request()
            and self.path == self.server.page_path + "media"
            and isinstance(self.server.video, Movie)
        ):
            self.server.video.serve(self)
        else:
            self._headers(404)

    def _video(self):
        server = self.server
        if server.descriptor is None:
            selected, source = server.video
            with _open_selected(
                selected, source, server.policy, lambda: None
            ) as stream:
                server.descriptor = os.dup(stream.fileno())
            server.size = selected.size_bytes
            server.mime = _MIME.get(
                Path(selected.relative_path).suffix.lower(), "application/octet-stream"
            )
        self._media()

    def _still(self, image, channel):
        with channel:
            channel.send_bytes(b"read")
            mime = (
                image.mime
                if isinstance(image, PhotoRoute)
                else mimetypes.types_map.get(
                    Path(image.relative_path).suffix.lower(), "application/octet-stream"
                )
            )
            remaining = image.size_bytes
            while remaining and monotonic() < self.server.end:
                data = channel.recv_bytes(min(remaining, 65536))
                if not data:
                    return
                if remaining == image.size_bytes:
                    self._headers(200, image.size_bytes, mime)
                self.wfile.write(data)
                remaining -= len(data)


def _read_still(channel, image, source, policy, end):
    # The HTTP owner admits two requests. Each cell has a one-shot pipe so a
    # failed transfer cannot leave bytes for another request.
    with channel:
        try:
            with open_image_item(
                source.kind,
                source.configuration,
                policy,
                image.relative_path,
                image.size_bytes,
                image.mtime_ns,
            ) as stream:
                if source.kind == "mounted_directory":
                    _check_open_mount(stream)
                with Image.open(stream) as header:
                    w, h = header.size
                    if Image.Image.getexif(header).get(274) in (5, 6, 7, 8):
                        w, h = h, w
                if (w, h) != (image.display_width, image.display_height):
                    return
                # Pin the validated file while remote admission is still pending.
                channel.send_bytes(b"ready")
                if channel.recv_bytes(4) != b"read":
                    return
                end = min(end, monotonic() + 3)
                stream.seek(0)
                remaining = image.size_bytes
                while remaining and monotonic() < end:
                    data = stream.read(min(remaining, 65536))
                    if not data:
                        return
                    channel.send_bytes(data)
                    remaining -= len(data)
        except Exception:
            # Decoders may raise format-specific exceptions. Closing this pipe
            # fails just this cell without logging any part of a media path.
            return


def read_stills(readers, policy, end):
    threads = [
        Thread(target=_read_still, args=(*entry, policy, end)) for entry in readers
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(1)
        return connection, address

    def handle_error(self, request, address):
        # A failed transfer is an unavailable cell. Never log the private URL.
        request.close()


def serve(channel, token, policy, layers, assets, video, fade, end):
    with Server(("127.0.0.1", 0), Request) as server:
        server.page_path = f"/{token}/"
        server.policy = policy
        server.assets = {server.page_path + key: value for key, value in assets.items()}
        server.stills = BoundedSemaphore(2)
        server.video_lock = Lock()
        server.seeks = Seeks()
        server.video = video
        server.descriptor = None
        server.end = end
        server.page, server.csp = page(layers, fade, end)
        channel.send_bytes(str(server.server_port).encode())
        server.serve_forever()


class RichDelivery(VideoDelivery):
    def __init__(self):
        super().__init__()
        self._reader = None
        self._pipes = ExitStack()
        self._routes = {}

    def prepare_local(self, policy, assets, deadline):
        ctx = multiprocessing.get_context("spawn")
        self._routes = self._stills(self._pipes, ctx, policy, assets, deadline.end - 2)

    def _stills(self, stack, ctx, policy, assets, end):
        routes = {}
        readers = []
        for path, (image, source) in assets.items():
            if isinstance(image, PhotoRoute):
                routes[path] = (image, source)
                continue
            channel, peer = ctx.Pipe()
            routes[path] = (image, stack.enter_context(channel))
            readers.append((stack.enter_context(peer), image, source))
        if readers:
            self._reader = ctx.Process(target=read_stills, args=(readers, policy, end))
            self._reader.start()
            # EOF signals a failed open/header. Only the child may own this end.
            for peer, _, _ in readers:
                peer.close()
        return routes

    def header_ready(self, path, deadline, cutoff):
        """Consume the pinned reader's verdict before passing its pipe to HTTP."""
        _, channel = self._routes[path]
        try:
            while not channel.poll(0):
                left = cutoff - monotonic()
                if left <= 0:
                    return False
                channel.poll(min(deadline.check(), left))
            return channel.recv_bytes(5) == b"ready"
        except (EOFError, OSError):
            return False

    def finish_stills(self):
        """Reap even a blocked mount read before publishing a surviving video."""
        if self._reader is None:
            return
        try:
            _cleanup_worker(self._reader)
            self._reader = None
        except (SourceUnavailable, OSError, ValueError):
            raise VideoError(VideoFailure.CLEANUP_FAILED) from None

    def close(self):
        try:
            super().close()
        finally:
            self._pipes.close()
            self.finish_stills()

    def launch(self, policy, layers, assets, video, fade, deadline):
        self._token = secrets.token_urlsafe(32)
        ctx = multiprocessing.get_context("spawn")
        self._channel, sender = ctx.Pipe(duplex=False)
        try:
            with sender, self._pipes:
                routes = {
                    path: asset
                    if isinstance(asset[0], PhotoRoute)
                    else self._routes[path]
                    for path, asset in assets.items()
                }
                self._process = ctx.Process(
                    target=serve,
                    args=(
                        sender,
                        self._token,
                        policy,
                        layers,
                        routes,
                        video,
                        fade,
                        deadline.end - 2,
                    ),
                )
                self._process.start()
            self._wait_listening(deadline)
        except (OSError, ValueError, RuntimeError, EOFError):
            raise VideoError(VideoFailure.DELIVERY) from None

    def _message(self, wait):
        try:
            if self._channel.poll(wait):
                return self._channel.recv_bytes(64)
        except (EOFError, OSError):
            raise VideoError(VideoFailure.DELIVERY) from None
