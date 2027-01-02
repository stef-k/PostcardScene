"""Immich workers and one directly supervised periodic helper."""

import json
import os
import subprocess
import sys
import threading
import time
from collections import deque

from .response import MAX


class Attempt:
    def __init__(
        self, saved, config, approved, token, epoch, admitted, *, periodic=False
    ):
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
        if periodic:
            self.packet = packet
            self.output = bytearray()
            self.hold_until = 0
            self.process = None
            self.retry_at = 0
            self.terminating = None
            self.result = dict(reason="network")
            return
        self.thread = threading.Thread(target=self.run, args=(packet,), daemon=True)
        self.thread.start()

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
            process = self.spawn()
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
        if self.receipt is not None:
            self.result.update(json.loads(data[self.notices(data, offset) :]))

    @staticmethod
    def spawn():
        return subprocess.Popen(
            [sys.executable, "-I", "-m", "postcardscene.connections.fetch"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin"},
        )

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

    def start(self):
        if len(self.packet) > 16384:
            self.result = dict(reason="size")
            return
        try:
            self.process = self.spawn()
        except OSError:
            return
        for pipe in self.process.stdin, self.process.stdout:
            os.set_blocking(pipe.fileno(), False)

    def advance(self):
        """Pump bounded nonblocking pipes. True only after final drain and reap."""
        child = self.process
        if child is None:
            return True
        if not self.valid() or time.monotonic() >= self.deadline:
            self.result = dict(reason="timeout")
            return self.retire_periodic()
        if self.packet:
            try:
                self.packet = self.packet[os.write(child.stdin.fileno(), self.packet) :]
                if not self.packet:
                    child.stdin.close()
            except BlockingIOError:
                return False
            except BrokenPipeError:
                self.packet = b""
        self.drain()
        if child.poll() is None:
            return False
        self.retire_periodic()
        self.receipt = time.monotonic(), time.time()
        if self.receipt[0] >= self.deadline:
            self.result = dict(reason="timeout")
        elif child.returncode == 0:
            try:
                result = json.loads(self.output)
                if isinstance(result, dict) and isinstance(result.get("reason"), str):
                    result.pop("delay", None)
                    self.result = result
            except (ValueError, RecursionError):
                self.result = dict(reason="invalid")
        return True

    def drain(self):
        while True:
            try:
                chunk = os.read(self.process.stdout.fileno(), 32768)
            except BlockingIOError:
                return False
            if not chunk:
                return True
            self.output.extend(chunk)
            if len(self.output) > 65536:
                raise RuntimeError("Helper output overflow")
            if self.output.startswith(b"!") and b"\n" in self.output:
                header, _, self.output = self.output.partition(b"\n")
                if len(header) > 64 or self.hold_until:
                    raise RuntimeError("Invalid quota frame")
                delay = json.loads(header[1:])["delay"]
                if type(delay) not in (int, float) or not 0 < delay <= MAX:
                    raise RuntimeError("Invalid quota duration")
                self.hold_until = time.monotonic() + delay

    def retire_periodic(self):
        child = self.process
        if child is None:
            return True
        self.packet = b""
        self.failed = True
        if child.poll() is None:
            if self.terminating is None:
                self.terminating = time.monotonic()
                child.terminate()
            elapsed = time.monotonic() - self.terminating
            if elapsed >= 0.5:
                child.kill()
            try:
                child.wait(timeout=min(0.025, max(0, 0.98 - elapsed)))
            except subprocess.TimeoutExpired:
                if time.monotonic() - self.terminating < 0.98:
                    return False
                raise
        try:
            if not self.drain():
                raise RuntimeError("Incomplete final drain")
        finally:
            child.stdin.close()
            child.stdout.close()
            self.process = None
        self.failed = False
        return True
