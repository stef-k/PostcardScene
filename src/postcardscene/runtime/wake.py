"""One physical input observation while the schedule holds playback asleep."""

import os
import secrets
import select
import socket
from time import monotonic, monotonic_ns

from postcardscene.wake_input import REQUEST, SECOND, session_id

PATH = "/run/postcardscene-wake/request.sock"


class WakeInput:
    peer = None
    state = "unchecked"

    def close(self):
        if self.peer:
            self.peer.close()
            self.peer = None
        self.state = "unchecked"

    def arm(self):
        if self.peer:
            return
        try:
            self.seat = session_id(os.getuid())
            self.nonce = secrets.token_bytes(32)
            self.peer = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            self.peer.settimeout(0.2)
            self.peer.connect(PATH)
            self.armed = monotonic_ns()
            self.peer.sendall(self.nonce + self.seat.encode())
        except (OSError, ValueError, KeyError):
            self.close()
            self.state = "unavailable"

    def wait(self, worker, seconds):
        end = monotonic() + seconds
        while not worker.stop_event.is_set() and (left := end - monotonic()) > 0:
            if worker.changed.is_set():
                worker.changed.clear()
                break
            if not self.peer:
                worker.changed.wait(min(left, 0.2))
                continue
            try:
                if not select.select([self.peer], [], [], min(left, 0.2))[0]:
                    continue
                packet = self.peer.recv(REQUEST.size + 1)
                if packet in (b"armed", b"missing"):
                    if self.state != "failed" or packet != b"armed":
                        self.state = packet.decode()
                    worker._publish(wake_input=self.state)
                    continue
                if len(packet) == REQUEST.size:
                    nonce, stamp = REQUEST.unpack(packet)
                    if (
                        nonce == self.nonce
                        and self.armed <= stamp
                        and 0 <= monotonic_ns() - stamp < 2 * SECOND
                        and self.seat == session_id(os.getuid())
                    ):
                        self.close()
                        return True
            except (OSError, ValueError, KeyError):
                pass
            self.close()
            self.state = "unavailable"
            worker._publish(wake_input=self.state)
        return False
