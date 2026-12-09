"""Cooperative CEC route maintenance, driven solely by the panel coordinator."""

import re
import sys
from time import monotonic

from ._types import PowerError, Reason

RECHECK = 15.0
MAX_BACKOFF = 60.0
PROGRAM = (sys.executable, "-I", "-m", "postcardscene.power._cec_host")
RESULT = re.compile(
    rb"managed-cec (ready|pending|unavailable|ambiguous|tool_missing)\n"
)
STAMP = re.compile(rb"route (cec[0-9]+:[0-9]+:[0-9]+:[0-9]+:[0-9]+)")
MESSAGES = {
    "wake": ("--verbose", "--image-view-on"),
    "sleep": ("--standby",),
    "status": ("--give-device-power-status",),
}


def tv_args(address):
    return [
        "--skip-info",
        "--show-raw",
        "--from",
        str(address),
        "--to",
        "0",
        "--timeout",
        "1000",
    ]


class ManagedCec:
    def __init__(self, command, connector, selector, *, clock=monotonic):
        self._command = command
        self._target = (connector, selector or "-")
        self._clock = clock
        self._next_check = float("-inf")
        self._claim_pending_until = float("-inf")
        self._backoff = RECHECK
        self._ready = False

    def _invoke(self, action, cancelled, stamp="-"):
        return self._command.run(
            [*self._target, action, stamp], {}, cancelled, program=PROGRAM
        )

    def maintain(self, cancelled):
        started = self._clock()
        if started < self._next_check:
            return
        # First loss after a usable route gets a read-only pass, leaving
        # the kernel a poll interval to reclaim before we request a role.
        was_ready = self._ready
        result = None
        try:
            result = RESULT.fullmatch(
                self._invoke("check" if was_ready else "claim", cancelled)
            )
        finally:
            now = self._clock()
            state = result[1] if result else None
            self._ready = state == b"ready"
            if state == b"pending":
                self._claim_pending_until = now + RECHECK
            delay = RECHECK if self._ready or was_ready else self._backoff
            self._next_check = started + delay
            self._backoff = (
                RECHECK if self._ready or was_ready else min(MAX_BACKOFF, delay * 2)
            )

    def _raise_rejection(self, raw):
        match = RESULT.fullmatch(raw)
        if match is None:
            return
        reason = {
            b"ambiguous": Reason.AMBIGUOUS,
            b"tool_missing": Reason.TOOL_MISSING,
        }.get(match[1], Reason.UNAVAILABLE)
        if match[1] == b"pending" and self._clock() < self._claim_pending_until:
            # Briefly retain Auto's first candidate for our in-flight allocation.
            reason = Reason.UNKNOWN
        raise PowerError(reason, not_launched=True)

    def route(self, cancelled):
        raw = self._invoke("info", cancelled)
        self._raise_rejection(raw)
        header, _, info = raw.partition(b"\n")
        stamp = STAMP.fullmatch(header)
        if stamp is None:
            raise PowerError(Reason.MALFORMED)
        # A regular power pass can see allocation finish before maintenance
        # does. Arm kernel recovery grace for that observed route as well.
        self._ready = True
        self._claim_pending_until = float("-inf")
        return stamp[1].decode("ascii"), info

    def message(self, action, stamp, cancelled):
        raw = self._invoke(action, cancelled, stamp)
        self._raise_rejection(raw)
        return raw
