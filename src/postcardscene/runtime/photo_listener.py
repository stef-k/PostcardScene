"""Read-only photo setup. No panel messages or playback resources."""

import json
import socket
from multiprocessing import get_context
from time import monotonic

from postcardscene.photo_client import REPLY_LIMIT, REQUEST_LIMIT, SOCKET_PATH
from postcardscene.runtime.private_listener import PrivateListener


def _worker(connection, policy, packet):
    import resource

    from postcardscene.photo_sample import inspect_folder

    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    with connection:
        reply = json.dumps(inspect_folder(policy, packet), ensure_ascii=False).encode()
        connection.sendall(reply if len(reply) <= REPLY_LIMIT else b'{"error":"limit"}')


class PhotoListener(PrivateListener):
    def __init__(self, policy, stop_event, panel=None):
        path = panel.path.with_name("photos.sock") if panel else SOCKET_PATH
        super().__init__(stop_event, path, name="photo-setup", directory_owner=panel)
        self.policy = policy
        self.child = None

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
            packet = client.recv(REQUEST_LIMIT + 1)
            if not packet or len(packet) > REQUEST_LIMIT:
                return
            parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
            with parent, child:
                client.sendall(self._sample(parent, child, packet))
        except (OSError, RuntimeError):
            return

    def _sample(self, parent, child, packet):
        if self.child is not None and self.child.is_alive():
            return b'{"error":"runtime"}'
        process = get_context("spawn").Process(
            target=_worker, args=(child, self.policy, packet), daemon=True
        )
        process.start()
        self.child = process
        child.close()
        deadline = monotonic() + 4
        try:
            parent.settimeout(0.1)
            while not self.stop_event.is_set() and not self._closed.is_set():
                if monotonic() >= deadline:
                    return b'{"error":"timeout"}'
                try:
                    return parent.recv(REPLY_LIMIT) or b'{"error":"runtime"}'
                except TimeoutError:
                    continue
            return b'{"error":"runtime"}'
        finally:
            process.join(0.1)
            if process.is_alive():
                process.kill()
                process.join(0.4)

    def join(self):
        self.stop()
        if self.child is not None and self.child.is_alive():
            raise RuntimeError("Photo helper could not stop.")
