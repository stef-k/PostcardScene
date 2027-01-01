"""Each charged slot has an independent watchdog, including during DB contention."""

import json
import os
import subprocess
import sys
import threading
import time
from collections import deque

from .response import MAX

# Room for a decimal reset or a fractional HTTP-date delay, including newline.
NOTICE_BYTES = 32


def queued_notice(stdout, data):
    # A timeout snapshot can precede the helper's flush. Never wait for the
    # body or accept it as an observation during retirement.
    prefix = data[:NOTICE_BYTES]
    if not stdout.closed and len(prefix) < NOTICE_BYTES and b"\n" not in prefix:
        fd = stdout.fileno()
        os.set_blocking(fd, False)
        try:
            prefix += os.read(fd, NOTICE_BYTES - len(prefix))
        except BlockingIOError:
            pass
    return prefix


class Attempt:
    def __init__(self, saved, config, approved, token, epoch, admitted, *, notify=None):
        self.started = time.monotonic()
        self.deadline = self.started + (5 if "preview" in config else 10)
        self.saved = saved
        self.epoch = epoch
        self.admitted = admitted
        self.cancel = threading.Event()
        self.result = None
        self.receipt = None
        self.failed = False
        self.losses = deque()
        packet = (
            json.dumps(
                [config, approved, self.deadline],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
            + b"\n"
            + token
        )
        self.notify = notify
        self.thread = threading.Thread(target=self.execute, args=(packet,), daemon=True)
        self.thread.start()

    def execute(self, packet):
        try:
            self.run(packet)
        finally:
            self.report_delay()

    def report_delay(self):
        if self.notify and self.result and self.result.get("delay"):
            now = self.receipt[0] if self.receipt else time.monotonic()
            self.notify(now, self.result["delay"])
            self.notify = None

    def valid(self):
        return not self.cancel.is_set() and self.admitted() == self.epoch

    def run(self, packet):
        if len(packet) > 16384:
            self.result = dict(reason="size")
            return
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
        offset = 0
        while self.valid():
            left = self.deadline - time.monotonic()
            if left <= 0:
                break
            try:
                data, _ = process.communicate(packet, timeout=min(left, 0.05))
            except subprocess.TimeoutExpired as error:
                data = error.output or b""
                offset = self.notices(data, offset)
                packet = None
                continue
            now = time.monotonic()
            if now < self.deadline and self.valid():
                self.receipt = now, time.time()
            break

        self.result = dict(reason="timeout" if self.receipt is None else "network")
        data = data[self.notices(data, offset) :]
        if self.receipt is None:
            data = queued_notice(process.stdout, data)
        if not data.startswith(b"{"):
            first, newline, data = data.partition(b"\n")
            if not newline or len(first) >= NOTICE_BYTES:
                return
            try:
                delay = json.loads(first)
            except ValueError:
                return
            if type(delay) not in (int, float) or not 0 < delay <= MAX:
                return
            self.result["delay"] = delay
            self.report_delay()
        if self.receipt is not None:
            self.result.update(json.loads(data))

    def notices(self, data, offset):
        while data.startswith(b"!", offset):
            end = data.find(b"\n", offset)
            if end < 0:
                break
            self.losses.append(json.loads(data[offset + 1 : end]))
            offset = end + 1
        return offset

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
