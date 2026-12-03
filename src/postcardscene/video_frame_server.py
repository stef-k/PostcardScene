"""Disposable HTTP reader for exactly one transferred video descriptor."""

import os
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

from postcardscene.video_file_worker import receive_video_fd_message
from postcardscene.video_frame_page import CSP, PAGE

_BYTE_RANGE = re.compile(r"bytes=([0-9]{0,20})-([0-9]{0,20})", re.IGNORECASE | re.ASCII)
_CHUNK_BYTES = 64 * 1024


def _byte_range(headers, size):
    """Return inclusive endpoints, or raise without reading the descriptor."""
    if not headers:
        return 0, size - 1
    match = _BYTE_RANGE.fullmatch(headers[0]) if len(headers) == 1 else None
    if match is None or size == 0:
        raise ValueError
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
        if start <= end:
            return start, end
    elif last and int(last) > 0:
        return max(0, size - int(last)), size - 1
    raise ValueError


class _ReadFailed(Exception):
    pass


class VideoRequest(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self._headers(404)

    def _headers(
        self, status, length=0, content_type="application/octet-stream", **extra
    ):
        self.send_response_only(status)
        self.send_header("Content-Length", str(length))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        for header, value in extra.items():
            self.send_header(header.replace("_", "-"), value)
        self.end_headers()
        self.close_connection = True

    def _valid_request(self):
        host = f"127.0.0.1:{self.server.server_port}"
        return (
            self.requestline.split()[1] == self.path
            and self.headers.get_all("Host") == [host]
            and self.headers.get_all("Origin", []) in ([], [f"http://{host}"])
            and self.headers.get_all("Sec-Fetch-Site", [])
            in ([], ["same-origin"], ["none"])
            and self.headers.get_all("Content-Length", []) in ([], ["0"])
            and "Transfer-Encoding" not in self.headers
        )

    def do_GET(self):
        if not self._valid_request():
            self._headers(404)
        elif self.path == self.server.page_path:
            self._headers(200, len(PAGE), "text/html; charset=utf-8")
            self.wfile.write(PAGE)
        elif self.path == self.server.page_path + "media":
            self._media()
        else:
            self._headers(404)

    def _media(self):
        size = self.server.size
        ranges = self.headers.get_all("Range", [])
        try:
            offset, end = _byte_range(ranges, size)
        except ValueError:
            self._headers(416, Accept_Ranges="bytes", Content_Range=f"bytes */{size}")
            return
        extra = {"Content_Range": f"bytes {offset}-{end}/{size}"} if ranges else {}
        self._headers(
            206 if ranges else 200,
            end - offset + 1,
            self.server.mime,
            Accept_Ranges="bytes",
            **extra,
        )
        while offset <= end:
            try:
                data = os.pread(
                    self.server.descriptor, min(_CHUNK_BYTES, end - offset + 1), offset
                )
            except OSError:
                raise _ReadFailed from None
            if not data:
                raise _ReadFailed
            self.wfile.write(data)
            offset += len(data)


class VideoServer(HTTPServer):
    def __init__(self, token, descriptor, size, mime, port):
        self.page_path = f"/{token}/"
        self.descriptor = descriptor
        self.size = size
        self.mime = mime
        super().__init__(("127.0.0.1", port), VideoRequest)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(1)
        return connection, address

    def handle_error(self, request, client_address):
        # Chromium may abort a range to seek or pause buffering. A client
        # disconnect is not a storage error and must not kill this endpoint.
        if not isinstance(sys.exception(), OSError):
            raise


def _listen(token, descriptor, size, mime, port):
    try:
        return VideoServer(token, descriptor, size, mime, port)
    except OSError:
        if not port:
            raise
        # Never route audio using another origin. Video can still use a private
        # ephemeral listener if the qualified origin is temporarily unavailable.
        return VideoServer(token, descriptor, size, mime, 0)


def video_delivery_worker(channel, token, size, mime, port):
    descriptor = None
    failure = b"video_delivery_failed"
    try:
        message, descriptor = receive_video_fd_message(channel)
        if message != b"ready" or descriptor is None:
            return
        with _listen(token, descriptor, size, mime, port) as server:
            channel.send(str(server.server_port).encode("ascii"))
            server.serve_forever()
    except _ReadFailed:
        failure = b"video_source_unavailable"
    except Exception:
        pass
    finally:
        try:
            channel.send(failure)
        except OSError:
            pass
        finally:
            if descriptor is not None:
                os.close(descriptor)
            channel.close()
