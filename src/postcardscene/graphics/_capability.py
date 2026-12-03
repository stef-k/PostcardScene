"""Bounded process and pipe plumbing for local graphical helpers."""

import math
import os
import select
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


class CapabilityError(Exception):
    """Fixed public reason; raw helper output is never exception text."""

    def __init__(self, reason):
        self.reason = reason
        self.primary_reason = None
        self.cleanup_failed = False
        super().__init__(reason)


@dataclass(frozen=True)
class CapabilityStatus:
    available: bool
    reason: str

    def public_diagnostics(self):
        return {"available": self.available, "reason": self.reason}


def command_words(command):
    try:
        words = tuple(command)
        valid = (
            not isinstance(command, str)
            and 1 <= len(words) <= 16
            and all(
                isinstance(word, str) and 0 < len(word) <= 4096 and "\0" not in word
                for word in words
            )
            and Path(words[0]).is_absolute()
            and all(not word.startswith("-") for word in words[1:])
        )
    except TypeError:
        valid = False
    if not valid:
        raise CapabilityError("invalid_spec")
    return words


class Deadline:
    def __init__(self, seconds, cancelled=None):
        if (
            not isinstance(seconds, (float, int))
            or not math.isfinite(seconds)
            or not 0 < seconds <= 60
        ):
            raise CapabilityError("invalid_spec")
        self.end = time.monotonic() + seconds
        self.cancelled = cancelled

    def check(self):
        if self.cancelled and self.cancelled():
            raise CapabilityError("cancelled")
        remaining = self.end - time.monotonic()
        if remaining <= 0:
            raise CapabilityError("timeout")
        return min(remaining, 0.05)


def group_running(group, check=None):
    """Ignore dead members awaiting their own parent's reap."""
    with os.scandir("/proc") as entries:
        for entry in entries:
            if check is not None:
                check()
            if not entry.name.isdecimal():
                continue
            try:
                if os.getpgid(int(entry.name)) != group:
                    continue
                state, _, pgrp, *_ = (
                    (Path(entry.path) / "stat").read_bytes().rsplit(b") ", 1)[1].split()
                )
            except (FileNotFoundError, ProcessLookupError):
                continue
            if int(pgrp) == group and state not in (b"Z", b"X"):
                return True
    return False


class HelperProcess:
    """Pinned group authority plus nonblocking, capped line protocol.

    Only this object may reap the leader. Host launchers must exec/wait and keep
    descendants in this group. Systemd remains the outer owner-death boundary.
    """

    def __init__(self, argv, environment, *, trace=False):
        self.buffer = bytearray()
        self.max_line_bytes = 4096
        self.reaped = False
        self._ownership_lost = False
        try:
            self.child = subprocess.Popen(
                argv,
                env=environment,
                shell=False,
                start_new_session=True,
                close_fds=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL if trace else subprocess.PIPE,
                stderr=subprocess.PIPE if trace else subprocess.DEVNULL,
                bufsize=0,
            )
        except OSError:
            raise CapabilityError("startup_failed") from None
        self.reader = self.child.stderr if trace else self.child.stdout

    def prepare_pipes(self):
        """Only after the caller has recorded this group's retirement authority."""
        try:
            os.set_blocking(self.reader.fileno(), False)
            os.set_blocking(self.child.stdin.fileno(), False)
        except (OSError, ValueError):
            raise CapabilityError("startup_failed") from None

    def exited(self):
        if self.reaped:
            return True
        if self._ownership_lost:
            raise CapabilityError("cleanup_failed")
        try:
            return (
                os.waitid(
                    os.P_PID, self.child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT
                )
                is not None
            )
        except ChildProcessError:
            # A different reaper released our group pin. Never signal that ID.
            self._ownership_lost = True
            raise CapabilityError("cleanup_failed") from None
        except OSError:
            raise CapabilityError("cleanup_failed") from None

    def peer_lost(self):
        if self.exited():
            return True
        pipes = select.poll()
        pipes.register(self.reader, 0)
        pipes.register(self.child.stdin, 0)
        # With no requested I/O events, only hangup or pipe errors are reported.
        return bool(pipes.poll(0))

    def line(self, deadline, *, queued_only=False):
        while True:
            wait = deadline.check()
            peer_lost = queued_only or self.exited()
            if b"\n" in self.buffer:
                line, _, rest = self.buffer.partition(b"\n")
                self.buffer = bytearray(rest)
                if len(line) > self.max_line_bytes:
                    raise CapabilityError("protocol_failed")
                return bytes(line)
            if len(self.buffer) > self.max_line_bytes:
                raise CapabilityError("protocol_failed")
            # Exit does not discard queued bytes. Never wait for new output
            # after peer loss, even if a descendant still holds the pipe open.
            chunk = self._read_chunk(0 if peer_lost else wait)
            if chunk is None:
                if queued_only:
                    return None
                if not peer_lost:
                    continue
            if not chunk:
                raise CapabilityError("helper_exited")
            self.buffer.extend(chunk)

    def _read_chunk(self, wait):
        try:
            if select.select([self.reader], [], [], wait)[0]:
                return os.read(self.reader.fileno(), 4096)
        except BlockingIOError:
            return None
        except (OSError, ValueError):
            raise CapabilityError("helper_io_failed") from None
        return None

    def send(self, word, deadline):
        data = word.encode("ascii") + b"\n"
        if len(data) > self.max_line_bytes + 1:
            raise CapabilityError("protocol_failed")
        while True:
            wait = deadline.check()
            if self.exited():
                raise CapabilityError("helper_exited")
            try:
                if not select.select([], [self.child.stdin], [], wait)[1]:
                    continue
                sent = os.write(self.child.stdin.fileno(), data)
            except BlockingIOError:
                continue
            except BrokenPipeError:
                # The peer can close stdin after the liveness check.
                raise CapabilityError("helper_exited") from None
            except (OSError, ValueError):
                raise CapabilityError("helper_io_failed") from None
            if sent != len(data):
                raise CapabilityError("protocol_failed")
            return

    def retire(self):
        """Verify group exit before releasing the leader pin and keep stdout for drain."""
        if self.reaped:
            return
        try:
            self.exited()
            os.killpg(self.child.pid, signal.SIGTERM)
            time.sleep(0.25)
            os.killpg(self.child.pid, signal.SIGKILL)
            deadline = Deadline(0.5)
            while not self.exited() or group_running(self.child.pid, deadline.check):
                time.sleep(min(0.01, deadline.check()))
            self.child.wait(timeout=deadline.check())
            self.reaped = True
        except (CapabilityError, OSError, subprocess.TimeoutExpired, ValueError):
            raise CapabilityError("cleanup_failed") from None

    def close_pipes(self):
        try:
            self.reader.close()
        finally:
            self.child.stdin.close()

    def stop(self):
        self.retire()
        self.close_pipes()


def client_environment(session):
    try:
        if not session.inspect().available:
            raise ValueError
        return {
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8",
            **session.client_environment(),
        }
    except (OSError, ValueError):
        raise CapabilityError("session_unavailable") from None
