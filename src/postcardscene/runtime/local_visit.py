"""One transient visit. Only the runtime can create or retire its authority."""

import secrets
import select
import socket
from contextlib import contextmanager
from threading import Lock
from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.persistence import DatabaseError
from postcardscene.runtime.private_listener import PrivateListener

INACTIVITY_SECONDS = 15 * 60
SHOW_TIMEOUT = 5.0


class LocalVisit(PrivateListener):
    """Each authenticated connection spans exactly one Flask request."""

    # Parallel page assets can arrive together on all Waitress threads.
    backlog = 16

    def __init__(self, stop_event, path, database, *, directory_owner=None):
        super().__init__(
            stop_event, path, name="local-visit", directory_owner=directory_owner
        )
        self.database = database
        self.proof = secrets.token_hex(32)
        self.allow_video = True
        self.cap = float("inf")
        self.deadline = monotonic() + INACTIVITY_SECONDS
        self._last_activity = None
        self.outcome = None
        self._show = None
        self._clients = set()
        self._media = {}
        self._readers = 0
        self._lock = Lock()
        self._admitting = False

    @property
    def live(self):
        with self._lock:
            return self._admitting and monotonic() < self.deadline

    def activity(self, when):
        """Only runtime-observed activity may extend a still-live visit."""
        with self._lock:
            now = monotonic()
            if (
                self._admitting
                and self.deadline - INACTIVITY_SECONDS < when <= now < self.deadline
            ):
                if self._last_activity is None or when > self._last_activity:
                    self._last_activity = when
                    self.deadline = min(self.cap, when + INACTIVITY_SECONDS)

    def release_cap(self):
        """Keep the original inactivity clock when maintenance becomes ordinary."""
        with self._lock:
            if self._admitting and monotonic() < self.deadline:
                self.cap = float("inf")
                if self._last_activity is not None:
                    self.deadline = self._last_activity + INACTIVITY_SECONDS

    def cookie(self, origin):
        """Private supervision handoff for a resolved origin, before navigation."""
        return dict(
            name="postcardscene_visit",
            value=self.proof,
            url=origin + "/local/",
            path="/local",
            httpOnly=True,
            sameSite="Lax",
            secure=origin.startswith("https://"),
        )

    @contextmanager
    def reader(self, token, *, video=False):
        """Fence queued opens and keep retirement pending through reader cleanup."""

        def authorized():
            with self._lock:
                return (
                    self._admitting
                    and (not video or self.allow_video)
                    and token in self._media.values()
                    and monotonic() < self.deadline
                )

        with self._lock:
            if not self._admitting or token not in self._media.values():
                raise ConnectionAbortedError
            self._readers += 1
        retired = True
        try:
            yield authorized
        except ChildProcessError:
            # An unkillable child still owns admission. Fail stopped.
            retired = False
            self.stop_event.set()
            raise
        finally:
            if retired:
                with self._lock:
                    self._readers -= 1

    def drained(self):
        with self._lock:
            if self._admitting and self._media:
                return False
            # SHUT_WR signals cancellation. EOF acknowledges web teardown,
            # including a Waitress writer blocked above its high watermark.
            for peer in list(self._media):
                try:
                    if peer.recv(1):
                        return False
                except BlockingIOError:
                    return False
                except OSError:
                    pass
                self._media.pop(peer)
                peer.close()
            if self._readers:
                return False
        # Also required on restart. A dead socket invalidates queued writers,
        # but an earlier final authorization can still own SQLite's writer.
        try:
            with self.database.transaction(write=True, nowait=True):
                return True
        except (DatabaseError, SQLAlchemyError):
            return False

    def start(self):
        super().start()
        if not self.drained():
            self.stop()
            raise RuntimeError("Visit writer retirement unconfirmed.")
        with self._lock:
            self._admitting = True

    def _revoke(self):
        self._admitting = False
        if self._show is not None:
            self.outcome = "unknown"
            self._show = None
        for client in self._clients:
            if client in self._media:
                try:
                    client.shutdown(socket.SHUT_WR)
                except OSError:
                    client.close()
            else:
                client.close()
        self._clients.clear()

    def retire(self):
        """Close admission first. False requires continued suppression and retry."""
        with self._lock:
            self._revoke()
        return self.drained()

    def _run(self):
        try:
            while not self._closed.is_set() and not self.stop_event.is_set():
                self._step()
        except (OSError, ValueError):
            if not self._closed.is_set():
                self.failure = "visit_failed"
        finally:
            with self._lock:
                self._revoke()

    def _step(self):
        with self._lock:
            clients = list(self._clients)
            poll = select.poll()
            for peer in [self._listener, *clients]:
                poll.register(peer, select.POLLIN)
        ready = dict(poll.poll(50))
        with self._lock:
            now = monotonic()
            if now >= self.deadline or (self._show and now >= self._show_until):
                self._revoke()
            for peer in clients:
                if peer in self._clients and peer.fileno() in ready:
                    self._message(peer)
        if self._listener.fileno() in ready:
            peer, _ = self._listener.accept()
            self._admit(peer)

    def _admit(self, peer):
        try:
            peer.settimeout(0.2)
            if self._authorized(peer) and secrets.compare_digest(
                peer.recv(65), self.proof.encode()
            ):
                with self._lock:
                    if (
                        self._admitting
                        and len(self._clients) < self.backlog
                        and monotonic() < self.deadline
                    ):
                        peer.setblocking(False)
                        peer.sendall(str(self.deadline).encode())
                        self._clients.add(peer)
                        return
        except OSError:
            pass
        peer.close()

    def _message(self, peer):
        # One outstanding guided selection. Disconnect after admission is
        # ambiguous even if a different selection is now visible in SQLite.
        try:
            packet = peer.recv(32)
            if (
                packet.startswith(b"media")
                and len(packet) == 21
                and peer not in self._media
            ):
                self._media[peer] = packet[5:]
                peer.sendall(b"ok")
                return
            if packet == b"show" and self._show is None:
                self._show = peer
                self._show_until = monotonic() + SHOW_TIMEOUT
                self.outcome = None
                peer.sendall(b"ok")
                return
            if peer is self._show and packet in (b"committed", b"rollback"):
                self._show = None
                self.outcome = packet.decode()
                peer.sendall(b"ok")
                if packet == b"committed":
                    self._revoke()
                return
        except OSError:
            pass
        if peer is self._show or self.outcome == "committed":
            self._revoke()
        else:
            self._media.pop(peer, None)
            self._clients.remove(peer)
            peer.close()
