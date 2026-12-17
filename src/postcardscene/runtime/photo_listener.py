"""Read-only photo setup. No panel messages or playback resources."""

import json
import pwd
import socket
import struct
from multiprocessing import get_context
from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from postcardscene import configuration, video_ipc
from postcardscene.panel_client import decode_packet
from postcardscene.persistence import DatabaseError
from postcardscene.photo_client import REPLY_LIMIT, REQUEST_LIMIT, SOCKET_PATH
from postcardscene.runtime.private_listener import PrivateListener
from postcardscene.settings import video_policy

# 2,048 exact names in eights plus one partial or whole batch per group.
MAX_PACKETS = 272


def _worker(connection, policy, video=None):
    import resource

    from postcardscene.photo_sample import ReadBudget, inspect_folder

    resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    budget = ReadBudget()
    with connection:
        if video:
            from postcardscene.video_sample import sample_video

            connection.settimeout(0.25)
            sample_video(connection, policy, *video)
            return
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
    def __init__(
        self, policy, stop_event, panel=None, *, database=None, transport=None
    ):
        self.database = database
        self.transport = transport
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
                self._sample(client, parent, child, packet)
        except (
            OSError,
            RuntimeError,
            ValueError,
            TypeError,
            KeyError,
            SQLAlchemyError,
            DatabaseError,
            MemoryError,
        ):
            return

    def _sample(self, client, parent, child, packet):
        if self.child is not None and self.child.is_alive():
            client.sendall(b'{"error":"runtime"}')
            return
        request = decode_packet(packet)
        video = None
        deadline = monotonic() + 4
        if isinstance(request, dict) and request.get("action") == "video":
            if not self._video_allowed(client, request):
                client.sendall(b'{"error":"runtime"}')
                return
            policy = video_policy(self.database)
            if not policy.head or policy.identity != request["policy"]:
                client.sendall(b'{"error":"changed"}')
                return
            video = (request, policy)
        process = get_context("spawn").Process(
            target=_worker,
            args=(child, self.policy, video) if video else (child, self.policy),
            daemon=True,
        )
        process.start()
        self.child = process
        child.close()
        try:
            if video:
                self._relay(parent, client, deadline, policy)
                return
            parent.settimeout(0.1)
            for _ in range(MAX_PACKETS):
                if monotonic() >= deadline:
                    client.sendall(b'{"error":"timeout"}')
                    break
                parent.sendall(packet)
                reply = self._reply(parent, deadline)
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

    def _video_allowed(self, client, request):
        _, uid, _ = struct.unpack(
            "3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        return (
            set(request) == {"action", "path", "kind", "recursive", "policy"}
            and configuration.video_approved(self.transport)
            and uid == pwd.getpwnam("postcardscene-web").pw_uid
        )

    def _relay(self, parent, client, deadline, policy):
        def send(data):
            client.settimeout(min(0.1, video_ipc.photo_client._remaining(deadline)))
            client.sendall(data)

        def stopping():
            return self.stop_event.is_set() or self._closed.is_set()

        try:
            video_ipc.receive(parent, policy, deadline, send, client, stopping)
        except video_ipc.Refused as error:
            send(json.dumps({"error": str(error)}).encode())
        except MemoryError:
            send(b'{"error":"memory"}')
        except TimeoutError:
            client.setblocking(False)
            client.send(b'{"error":"timeout"}')

    def _reply(self, parent, deadline):
        while not self.stop_event.is_set() and not self._closed.is_set():
            if monotonic() >= deadline:
                return b'{"error":"timeout"}'
            try:
                reply = parent.recv(REPLY_LIMIT)
            except TimeoutError:
                continue
            if monotonic() >= deadline:
                return b'{"error":"timeout"}'
            return reply or b'{"error":"runtime"}'
        return b'{"error":"runtime"}'

    def join(self):
        self.stop()
        if self.child is not None and self.child.is_alive():
            raise RuntimeError("Photo helper could not stop.")
