"""Bound video admission separately from serial photo work."""

import socket
from multiprocessing import get_context
from select import select
from threading import Thread
from time import monotonic

from postcardscene.preview_reader import BLOCK, PULL, read_video


class PreviewWorkers:
    def __init__(self, owner):
        self.owner = owner
        self.jobs = []

    def submit(self, client, packet):
        self.jobs = [job for job in self.jobs if job.is_alive()]
        if len(self.jobs) >= 2:
            client.sendall(b'{"error":"busy"}')
            return
        duplicate = client.dup()
        thread = Thread(target=self._run, args=(duplicate, packet), daemon=True)
        try:
            thread.start()
        except RuntimeError:
            duplicate.close()
            raise
        self.jobs.append(thread)

    def join(self):
        for thread in self.jobs:
            thread.join(1)
            if thread.is_alive():
                raise RuntimeError("Video helper could not stop.")

    def _wait(self, peers, timeout):
        deadline = monotonic() + timeout
        while not self.owner._closed.is_set() and not self.owner.stop_event.is_set():
            ready, _, _ = select(peers, [], [], 0.1)
            if monotonic() >= deadline:
                raise TimeoutError
            if ready:
                return ready
        raise ConnectionAbortedError

    def _relay(self, client, parent):
        # One outstanding read. EOF (or pipelining) cancels even a stuck open.
        while True:
            if client in self._wait([parent, client], 4):
                return
            reply = parent.recv(BLOCK + 1)
            if not reply:
                return
            client.sendall(reply)
            if parent in self._wait([client, parent], 15):
                return
            command = client.recv(PULL.size + 1)
            if not command:
                return
            parent.sendall(command)

    def _run(self, client, packet):
        with client:
            try:
                parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
                with parent, child:
                    parent.settimeout(0.25)
                    process = get_context("spawn").Process(
                        target=read_video,
                        args=(child, self.owner.policy, packet),
                        daemon=True,
                    )
                    process.start()
                    child.close()
                    try:
                        self._relay(client, parent)
                    finally:
                        parent.close()
                        process.join(0.05)
                        if process.is_alive():
                            process.kill()
                            # Keep this slot charged until the kernel reaps the reader.
                            process.join()
            except TimeoutError:
                try:
                    client.sendall(b'{"error":"timeout"}')
                except OSError:
                    pass
            except (OSError, RuntimeError):
                pass
