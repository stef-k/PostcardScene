"""Bounded read-only requests to the runtime's private photo listener."""

import json
import socket
from contextlib import closing, nullcontext
from contextvars import ContextVar
from itertools import batched
from time import monotonic

from postcardscene.photo_picks import CHECK_BATCH

# Only the first packet of each connection carries a request binding.
LOCAL_MEDIA = b"local:"
media_request = ContextVar("media_request", default=None)
SOCKET_PATH = "/run/postcardscene/photos.sock"
REQUEST_LIMIT = 32 * 1024
REPLY_LIMIT = 128 * 1024
MAX_CHECK_REQUESTS = 128


def photos(
    action,
    path,
    recursive=False,
    candidates=None,
    *,
    kind="local_directory",
    deadline=None,
    client=None,
):
    """Share one client deadline across all batches of a saved selection."""
    if deadline is None:
        deadline = monotonic() + 5
    with closing(PhotoClient()) if client is None else nullcontext(client) as client:
        if action != "check_picks":
            return _request(client, action, kind, path, recursive, candidates, deadline)
        if not candidates or len(candidates) > MAX_CHECK_REQUESTS * CHECK_BATCH:
            return {"error": "invalid"}
        unsupported = False
        for batch in batched(candidates, CHECK_BATCH):
            reply = _request(client, action, kind, path, recursive, batch, deadline)
            if reply.get("error") != "no_picks":
                return reply
            unsupported |= bool(reply.get("unsupported"))
        return {"error": "unsupported" if unsupported else "no_picks"}


def _remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


class PhotoClient:
    """One lazy connection per operation, closed even on partial confirmation."""

    def __init__(self, *, disconnected=None):
        self.visit = media_request.get()
        self.disconnected = disconnected
        self.connection = None

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def exchange(self, packet, deadline):
        if self.visit:
            self.visit.check_media()
            if self.connection is None:
                packet = LOCAL_MEDIA + self.visit.media + packet
        if self.disconnected and self.disconnected():
            raise ConnectionAbortedError
        if self.connection is None:
            self.connection = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            self.connection.settimeout(_remaining(deadline))
            self.connection.connect(SOCKET_PATH)
        self.connection.settimeout(_remaining(deadline))
        self.connection.sendall(packet)
        # A stalled reader sends nothing. Check cancellation between bounded
        # waits without resending the packet or extending its deadline.
        while True:
            remaining = _remaining(deadline)
            self.connection.settimeout(
                min(remaining, 0.05) if self.disconnected or self.visit else remaining
            )
            try:
                reply = self.connection.recv(REPLY_LIMIT + 1)
                if self.visit:
                    self.visit.check_media()
                return reply
            except TimeoutError:
                if self.visit:
                    self.visit.check_media()
                elif not self.disconnected:
                    raise
                if self.disconnected and self.disconnected():
                    raise ConnectionAbortedError


def _request(client, action, kind, path, recursive, candidates, deadline):
    request = dict(
        action=action, kind=kind, path=path, recursive=recursive, candidates=candidates
    )
    packet = json.dumps(request, ensure_ascii=False).encode()
    if len(packet) > REQUEST_LIMIT:
        return {"error": "limit"}
    try:
        data = client.exchange(packet, deadline)
        _remaining(deadline)
        if len(data) <= REPLY_LIMIT:
            reply = json.loads(data)
            _remaining(deadline)
            return reply
    except TimeoutError:
        return {"error": "timeout"}
    except (OSError, ValueError, RecursionError):
        pass
    return {"error": "runtime"}
