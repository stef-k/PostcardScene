"""One private keyboard arm and non-renewable maintenance visit per Sleep."""

import logging
import os
import secrets
import select
import socket
from threading import Event
from time import monotonic, monotonic_ns

from postcardscene.maintenance_input import REQUEST, SECOND, session_id

PATH = "/run/postcardscene-maintenance/request.sock"


class Maintenance:
    def __init__(self, setup):
        self.setup = setup
        self.peer = None
        self.request = None
        self.until = 0
        self.pending_wake = None
        self.launch_until = 0
        self.launch = False
        self.started = False
        self.state = "unchecked"
        self.snapshot = None
        self.failure = "none"
        self.launch_failed = False
        self.withdrawn = False
        self.token = None
        self.ready_lost = Event()

    def close(self):
        if self.peer:
            self.peer.close()
            self.peer = None
        self.request = None
        self.state = "unchecked"

    def arm(self, snapshot):
        if self.peer and snapshot == self.snapshot:
            return
        self.close()
        self.snapshot = snapshot
        try:
            self.seat = session_id(os.getuid())
            self.nonce = secrets.token_bytes(32)
            self.peer = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            self.peer.settimeout(0.2)
            self.peer.connect(PATH)
            self.armed = monotonic_ns()
            self.peer.sendall(self.nonce + self.seat.encode())
            self.state = "unchecked"
        except (OSError, ValueError, KeyError):
            self.close()
            self.state = "unavailable"

    def wait(self, worker, seconds):
        if self.withdrawn:
            self.withdrawn = False
            return
        end = monotonic() + seconds
        while not worker.stop_event.is_set() and (left := end - monotonic()) > 0:
            if self.until:
                if self.started and not self.setup.held or not self.valid():
                    return
                # Completion only requests a fresh fenced pass. It never grants
                # setup or overrides cancellation on the panel thread.
                if self.pending_wake is not None and self.pending_wake.done():
                    self.pending_wake = None
                    return
                self.ready_lost.wait(min(left, 0.1))
            elif self.peer:
                if self.receive(worker, left):
                    return
            else:
                worker.stop_event.wait(left)
                return

    def receive(self, worker, left):
        try:
            if not select.select([self.peer], [], [], min(left, 0.2))[0]:
                return False
            packet = self.peer.recv(REQUEST.size + 1)
            if packet in (b"armed", b"missing"):
                self.state = packet.decode()
                worker._publish(recovery=self.state)
                return False
            if len(packet) == REQUEST.size:
                nonce, stamp = REQUEST.unpack(packet)
                if nonce == self.nonce and self.fresh(stamp):
                    self.close()
                    self.request = stamp
                    return True
        except (OSError, ValueError, KeyError):
            pass
        self.close()
        self.state = "unavailable"
        worker._publish(recovery=self.state)
        return False

    def fresh(self, stamp):
        return (
            self.armed <= stamp
            and 0 <= monotonic_ns() - stamp < 2 * SECOND
            and self.seat == session_id(os.getuid())
        )

    def valid(self):
        now = monotonic()
        return (
            not self.ready_lost.is_set()
            and now < self.until
            and (self.setup.live or now < self.launch_until)
        )

    def reserve(self, stamp):
        with self.setup.mailbox:
            if (
                self.setup.held
                or self.setup.visit
                or not self.setup.player.status.output_suppressed
            ):
                return False
            if not 0 <= monotonic_ns() - stamp < 2 * SECOND:
                return False
            now = monotonic()
            self.ready_lost = Event()
            self.token = object()
            self.launch_failed = False
            self.until = now + 900
            self.launch_until = now + 90
            self.setup.held = True
            self.started = False
            self.launch = False
            return True

    def cancel(self, reason="unchecked"):
        self.close()
        with self.setup.mailbox:
            self.withdrawn = bool(self.until)
            reserved = self.until and not self.started
            self.until = 0
            self.pending_wake = None
            self.launch = False
            self.token = None
            if reason != "unchecked":
                self.failure = reason
                logging.getLogger(__name__).warning("Maintenance withdrawn: %s", reason)
            if reserved and self.setup.visit is None:
                self.setup.held = False
            self.setup.mailbox.notify_all()

    def reconcile(self, worker, snapshot, mode):
        if self.until:
            if self.ready_lost.is_set():
                self.cancel("readiness")
            elif mode != "sleep":
                if self.setup.live and self.valid():
                    self.setup.visit.release_cap()
                self.cancel()
            elif self.started and not self.setup.held and monotonic() < self.until:
                self.cancel("launch" if self.launch_failed else "unchecked")
            elif not self.valid():
                self.cancel("timeout")
            elif not self.setup.live and snapshot != self.snapshot:
                self.cancel()
            elif (
                snapshot.override_mode == "sleep"
                and snapshot.override_revision != self.snapshot.override_revision
            ):
                self.cancel()
            else:
                return
        stamp = self.request
        if mode != "sleep" or self.snapshot != snapshot:
            self.close()
        elif stamp is not None:
            self.close()
            if self.fresh(stamp):
                worker.fence(snapshot, "sleep", lambda: self.reserve(stamp))

    def ready(self):
        with self.setup.mailbox:
            if not self.started and self.valid():
                self.launch = True
                self.setup.mailbox.notify_all()
