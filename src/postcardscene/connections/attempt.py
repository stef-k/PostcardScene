"""Each charged slot has an independent watchdog, including during DB contention."""

import json
import subprocess
import sys
import threading
import time


class Attempt:
    def __init__(self, saved, config, approved, token, epoch, admitted):
        self.deadline = time.monotonic() + 10
        self.saved = saved
        self.epoch = epoch
        self.admitted = admitted
        self.cancel = threading.Event()
        self.result = None
        self.receipt = None
        self.failed = False
        packet = (
            json.dumps(
                [config, approved, self.deadline], separators=(",", ":")
            ).encode()
            + b"\n"
            + token
        )
        self.thread = threading.Thread(target=self.run, args=(packet,), daemon=True)
        self.thread.start()

    def valid(self):
        return not self.cancel.is_set() and self.admitted() == self.epoch

    def run(self, packet):
        self.result = dict(reason="network")
        try:
            if not self.valid():
                return
            process = subprocess.Popen(
                [sys.executable, "-I", "-m", "postcardscene.connections.fetch"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={"PATH": "/usr/bin:/bin"},
            )
            try:
                self.receive(process, packet)
            finally:
                self.retire(process)
        except (ValueError, OSError):
            return

    def receive(self, process, packet):
        data = b""
        while self.valid():
            left = self.deadline - time.monotonic()
            if left <= 0:
                break
            try:
                data, _ = process.communicate(packet, timeout=min(left, 0.05))
            except subprocess.TimeoutExpired as error:
                data = error.output or b""
                packet = None
                continue
            now = time.monotonic()
            if now < self.deadline:
                self.receipt = now, time.time()
            break

        # An exhausted Pirate response flushes a delay before the final JSON.
        # communicate retains partial stdout on timeout and cancellation.
        first, newline, tail = data.partition(b"\n")
        self.result = dict(reason="timeout" if self.receipt is None else "network")
        if newline and not first.startswith(b"{"):
            self.result["delay"] = json.loads(first)
            data = tail
        if self.receipt is not None:
            self.result.update(json.loads(data))

    def retire(self, process):
        try:
            process.stdin.close()
            process.stdout.close()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=0.47)
        except (OSError, subprocess.TimeoutExpired):
            self.failed = True
