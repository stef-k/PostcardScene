"""One spawned, token-scoped frame URL with bounded progress/readiness waiting.

Call capture_image_source in a short transaction immediately before start, then
wait_ready while the renderer navigates. Always close the handle (or use with).
No renderer lifecycle, catalog mutation or runtime retry policy is owned here.
"""

import math
import multiprocessing
import secrets
import sys
import time

from postcardscene.filesystem_source import PathPolicy
from postcardscene.image_frame_context import (
    FrameFailure,
    ImageDeliveryError,
    capture_image_source,
    validate_context,
)
from postcardscene.image_frame_server import frame_worker

__all__ = [
    "capture_image_source",
    "start_image_frame",
    "ImageDeliveryError",
    "FrameFailure",
]

_NO_MESSAGE = object()


class ImageFrameHandle:
    def __init__(self, process, receiver, cancelled, timeout_seconds):
        self._process = process
        self._receiver = receiver
        self._cancelled = cancelled
        self._timeout = timeout_seconds
        self._closed = False
        self._ready = False
        self.url = None

    def _receive(self, startup, *, check=None):
        deadline = time.monotonic() + self._timeout
        next_check = time.monotonic()
        while True:
            if self._cancelled is not None and self._cancelled():
                raise ImageDeliveryError(FrameFailure.CANCELLED)
            remaining = deadline - time.monotonic()
            # A bounded browser check may overlap valid delivery or decode.
            # Inspect queued IPC before treating an expired wait as a stall.
            message = self._message(max(0, min(0.02, remaining)))
            if self._cancelled is not None and self._cancelled():
                raise ImageDeliveryError(FrameFailure.CANCELLED)
            if message is not _NO_MESSAGE:
                kind, value = self._frame_event(message, startup)
                if kind != "progress":
                    return value
                deadline = time.monotonic() + self._timeout
            elif remaining <= 0:
                raise ImageDeliveryError(FrameFailure.TIMEOUT)
            if check is not None and next_check <= time.monotonic() < deadline:
                check()
                next_check = time.monotonic() + 0.2

    @staticmethod
    def _frame_event(message, startup):
        if type(message) is not tuple or len(message) != 2:
            raise ImageDeliveryError(FrameFailure.HELPER)
        kind, value = message
        if startup and kind == "listening" and type(value) is int and 0 < value < 65536:
            return message
        if value is not None or not isinstance(kind, str):
            raise ImageDeliveryError(FrameFailure.HELPER)
        if kind == "progress" or (kind == "ready" and not startup):
            return message
        if kind in {failure.value for failure in FrameFailure}:
            raise ImageDeliveryError(FrameFailure(kind))
        raise ImageDeliveryError(FrameFailure.HELPER)

    def _message(self, timeout):
        try:
            if self._receiver.poll(timeout):
                return self._receiver.recv()
        except Exception:
            raise ImageDeliveryError(FrameFailure.HELPER) from None
        return _NO_MESSAGE

    def wait_for_decode(self, *, check=None):
        """Wait for the browser assertion, keeping cleanup with the caller."""
        if self._ready:
            return
        if self._closed:
            raise ImageDeliveryError(FrameFailure.CANCELLED)
        self._receive(startup=False, check=check)
        self._ready = True

    def pending_failure(self):
        """Check already queued delivery evidence after a navigation failure."""
        try:
            for _ in range(32):
                message = self._message(0)
                if message is _NO_MESSAGE:
                    return None
                kind, _ = self._frame_event(message, startup=False)
                if kind == "ready":
                    return None
        except ImageDeliveryError as error:
            return error.reason
        return None

    def wait_ready(self):
        """Wait for the browser assertion and reap the disposable helper."""
        try:
            self.wait_for_decode()
        finally:
            self._close_preserving_error()

    def close(self):
        """Idempotent terminate/join/kill/join; kernel D-state may resist reaping."""
        if self._closed:
            return
        try:
            self._reap()
        except (OSError, ValueError):
            raise ImageDeliveryError(FrameFailure.HELPER) from None
        self._closed = True

    def _reap(self):
        self._receiver.close()
        process = self._process
        if process is None:
            return
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(0.1)
            if process.is_alive():
                process.kill()
                process.join(0.1)
            if process.is_alive():
                raise ImageDeliveryError(FrameFailure.HELPER)
        process.close()

    def _close_preserving_error(self):
        primary = sys.exception()
        try:
            self.close()
        except ImageDeliveryError as error:
            if primary is None:
                raise
            if isinstance(primary, ImageDeliveryError):
                primary.pending_cleanup = self
            primary.add_note(str(error))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._close_preserving_error()


def start_image_frame(
    frame, source, policy, *, cancelled=None, timeout_seconds=10.0, guarded=False
):
    """Return only after loopback bind; timeout is trusted lack-of-progress policy."""
    validate_context(frame, source)
    if not isinstance(policy, PathPolicy):
        raise ImageDeliveryError(FrameFailure.INVALID)
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ImageDeliveryError(FrameFailure.INVALID)
    if cancelled is not None and cancelled():
        raise ImageDeliveryError(FrameFailure.CANCELLED)
    try:
        token = secrets.token_urlsafe(32)
        context = multiprocessing.get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
    except OSError:
        raise ImageDeliveryError(FrameFailure.HELPER) from None
    handle = ImageFrameHandle(None, receiver, cancelled, timeout_seconds)
    try:
        try:
            with sender:
                handle._process = context.Process(
                    target=frame_worker,
                    args=(sender, frame, source, policy, token, guarded),
                )
                handle._process.start()
        except Exception:
            raise ImageDeliveryError(FrameFailure.HELPER) from None
        port = handle._receive(startup=True)
        handle.url = f"http://127.0.0.1:{port}/{token}/"
        return handle
    except BaseException:
        handle._close_preserving_error()
        raise
