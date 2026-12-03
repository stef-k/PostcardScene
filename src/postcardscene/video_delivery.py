"""Own one private video URL and its disposable pinned-descriptor reader."""

import multiprocessing
import re
import secrets
import select
import socket
from enum import StrEnum
from pathlib import PurePosixPath
from time import monotonic

from postcardscene.filesystem_source import SourceUnavailable
from postcardscene.graphics._capability import CapabilityError, Deadline
from postcardscene.mounted_source import _cleanup_worker
from postcardscene.video_file import VideoFileError, VideoFileFailure, open_video_item
from postcardscene.video_file_worker import send_video_fd
from postcardscene.video_frame_server import video_delivery_worker

_MIME = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
}


class VideoFailure(StrEnum):
    CANCELLED = "cancelled"
    TIMEOUT = "video_timeout"
    SOURCE = "video_source_unavailable"
    DELIVERY = "video_delivery_failed"
    UNSUPPORTED = "video_unsupported"
    DECODE = "video_decode_failed"
    BROWSER = "video_browser_unavailable"
    CLEANUP_FAILED = "cleanup_failed"


class VideoError(CapabilityError):
    """Fixed video failure, carrying secondary retirement uncertainty."""


class VideoDelivery:
    def __init__(self):
        self._channel = None
        self._process = None
        self._pending_pin = None
        self.url = None
        self.port = None

    def start(self, selected, source, policy, deadline: Deadline, *, port=0):
        """Pin outside the transaction and hand off only the read-only FD."""
        deadline.check()
        try:
            with open_video_item(
                selected,
                source,
                policy,
                cancelled=lambda: (
                    (deadline.cancelled and deadline.cancelled())
                    or monotonic() >= deadline.end
                ),
                timeout_seconds=deadline.end - monotonic(),
                isolate=True,
            ) as descriptor:
                self._launch(selected, descriptor, port)
        except VideoFileError as error:
            self._pending_pin = error.pending_cleanup
            result = VideoError(self._pin_failure(error, deadline))
            result.cleanup_failed = self._pending_pin is not None
            raise result from None
        except OSError:
            raise VideoError(VideoFailure.DELIVERY) from None
        self._wait_listening(deadline)

    @staticmethod
    def _pin_failure(error, deadline):
        if error.reason == VideoFileFailure.CANCELLED:
            if deadline.cancelled and deadline.cancelled():
                return VideoFailure.CANCELLED
            return VideoFailure.TIMEOUT
        if error.reason == VideoFileFailure.TIMEOUT:
            return VideoFailure.TIMEOUT
        if error.reason == VideoFileFailure.HELPER:
            return VideoFailure.DELIVERY
        return VideoFailure.SOURCE

    def _launch(self, selected, descriptor, port):
        self._token = secrets.token_urlsafe(32)
        mime = _MIME.get(
            PurePosixPath(selected.relative_path).suffix.lower(),
            "application/octet-stream",
        )
        self._channel, sender = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            with sender:
                self._process = multiprocessing.get_context("spawn").Process(
                    target=video_delivery_worker,
                    args=(sender, self._token, selected.size_bytes, mime, port),
                )
                self._process.start()
                self._channel.settimeout(0.1)
                send_video_fd(self._channel, descriptor)
        except (OSError, RuntimeError, ValueError):
            raise VideoError(VideoFailure.DELIVERY) from None

    def _wait_listening(self, deadline):
        while True:
            message = self._message(deadline.check())
            if message is not None:
                if re.fullmatch(rb"[0-9]{1,5}", message) and 0 < int(message) <= 65535:
                    self.port = int(message)
                    self.url = f"http://127.0.0.1:{self.port}/{self._token}/"
                    return
                self._failed(message)

    def check(self):
        message = self._message(0)
        if message is not None:
            self._failed(message)

    def _message(self, wait):
        try:
            if select.select([self._channel], [], [], wait)[0]:
                return self._channel.recv(64)
        except (OSError, ValueError):
            raise VideoError(VideoFailure.DELIVERY) from None
        return None

    @staticmethod
    def _failed(message):
        raise VideoError(
            VideoFailure.SOURCE
            if message == b"video_source_unavailable"
            else VideoFailure.DELIVERY
        )

    def close(self):
        """Reap the reader even if it is blocked in a mounted pread."""
        self.url = None
        self.port = None
        try:
            if self._channel is not None:
                self._channel.close()
                self._channel = None
            if self._process is not None:
                if self._process.pid is None:
                    self._process.close()
                else:
                    _cleanup_worker(self._process)
                self._process = None
            if self._pending_pin is not None:
                self._pending_pin()
                self._pending_pin = None
        except (SourceUnavailable, OSError, ValueError):
            raise VideoError(VideoFailure.CLEANUP_FAILED) from None
