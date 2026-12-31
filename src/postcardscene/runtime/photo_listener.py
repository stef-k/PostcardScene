"""Read-only photo setup. No panel messages or playback resources."""

import json
import socket
from contextlib import nullcontext
from multiprocessing import get_context
from time import monotonic

from postcardscene.photo_client import (
    LOCAL_MEDIA,
    REPLY_LIMIT,
    REQUEST_LIMIT,
    SOCKET_PATH,
)
from postcardscene.preview_reader import PREFIX
from postcardscene.runtime.preview_workers import PreviewWorkers
from postcardscene.runtime.private_listener import PrivateListener

# 2,048 exact names in eights plus one partial or whole batch per group.
MAX_PACKETS = 272


def _worker(connection, policy):
    import resource

    from postcardscene.photo_sample import ReadBudget, inspect_folder

    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    budget = ReadBudget()
    with connection:
        for _ in range(MAX_PACKETS):
            packet = connection.recv(REQUEST_LIMIT + 1)
            if not packet or len(packet) > REQUEST_LIMIT:
                return
            result = inspect_folder(policy, packet, budget)
            reply = json.dumps(result, ensure_ascii=False).encode()
            connection.sendall(
                reply if len(reply) <= REPLY_LIMIT else b'{"error":"limit"}'
            )


class PhotoListener(PrivateListener):
    def __init__(self, policy, stop_event, panel=None):
        path = panel.path.with_name("photos.sock") if panel else SOCKET_PATH
        super().__init__(stop_event, path, name="photo-setup", directory_owner=panel)
        self.policy = policy
        self.visit = None
        self.child = None
        self.previews = PreviewWorkers(self)

    def start(self):
        import logging

        try:
            super().start()
        except FileNotFoundError:
            # Standalone catalog workers have no installed socket directory.
            return
        except (OSError, ValueError):
            logging.getLogger(__name__).warning(
                "Photo setup unavailable. Check runtime directory."
            )

    def _serve(self, client):
        client.settimeout(0.25)
        try:
            if not self._authorized(client):
                return
            packet = client.recv(REQUEST_LIMIT + len(LOCAL_MEDIA) + 17)
            reader = nullcontext(None)
            if packet.startswith(LOCAL_MEDIA):
                visit = self.visit
                if visit is None:
                    return
                offset = len(LOCAL_MEDIA)
                reader = visit.reader(
                    packet[offset : offset + 16],
                    video=packet[offset + 16 :].startswith(PREFIX),
                )
                packet = packet[offset + 16 :]
            if not packet or len(packet) > REQUEST_LIMIT:
                return
            if packet.startswith(PREFIX):
                self.previews.submit(client, packet[len(PREFIX) :], reader)
                return
            parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
            with parent, child, reader as authorized:
                self._sample(client, parent, child, packet, authorized)
        except (OSError, RuntimeError):
            return

    def _sample(self, client, parent, child, packet, authorized):
        if self.child is not None and self.child.is_alive():
            client.sendall(b'{"error":"runtime"}')
            return
        process = get_context("spawn").Process(
            target=_worker, args=(child, self.policy), daemon=True
        )
        process.start()
        self.child = process
        child.close()
        deadline = monotonic() + 4
        try:
            parent.settimeout(0.1)
            for _ in range(MAX_PACKETS):
                if (authorized and not authorized()) or monotonic() >= deadline:
                    client.sendall(b'{"error":"timeout"}')
                    break
                parent.sendall(packet)
                reply = self._reply(parent, deadline, authorized)
                client.sendall(reply)
                if json.loads(reply).get("error") not in (None, "no_picks"):
                    break
                if self.stop_event.is_set() or self._closed.is_set():
                    break
                packet = client.recv(REQUEST_LIMIT + 1)
                if not packet or len(packet) > REQUEST_LIMIT:
                    break
        finally:
            parent.close()
            process.join(0.1)
            if process.is_alive():
                process.kill()
                process.join(0.4)
                if authorized and process.is_alive():
                    raise ChildProcessError

    def _reply(self, parent, deadline, authorized):
        while not self.stop_event.is_set() and not self._closed.is_set():
            if (authorized and not authorized()) or monotonic() >= deadline:
                return b'{"error":"timeout"}'
            try:
                reply = parent.recv(REPLY_LIMIT)
            except TimeoutError:
                continue
            if (authorized and not authorized()) or monotonic() >= deadline:
                return b'{"error":"timeout"}'
            return reply or b'{"error":"runtime"}'
        return b'{"error":"runtime"}'

    def join(self):
        self.stop()
        self.previews.join()
        if self.child is not None and self.child.is_alive():
            raise RuntimeError("Photo helper could not stop.")
