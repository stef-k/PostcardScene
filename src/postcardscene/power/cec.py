"""Linux CEC adapter authority and TV-only power messages."""

import re
from dataclasses import replace

from ._backend import Backend
from ._command import Cancelled
from ._types import Kind, PowerError, PowerResult, Reason, State, Transmission

DEVICE = re.compile(r"/dev/cec(?:0|[1-9][0-9]{0,3})\Z")
CEC_CAP_TRANSMIT = 0x04  # linux/cec.h, not CEC_CAP_PASSTHROUGH (0x08).
_TX_ATTEMPT_ERRORS = (b"Arbitration Lost", b"Not Acknowledged", b"Low Drive", b"Error")
_TX_TERMINAL_FAILURES = (b"Aborted", b"Timeout", b"Max Retries")
_TX_FLAGS = (b"OK", *_TX_ATTEMPT_ERRORS, *_TX_TERMINAL_FAILURES)


class CecBackend(Backend):
    def __init__(self, device: str | None = None):
        super().__init__(Kind.CEC)
        if device is not None and (
            not isinstance(device, str) or not DEVICE.fullmatch(device)
        ):
            raise ValueError("Invalid trusted CEC selector.")
        self._device = device
        self._route_established = False

    @property
    def route_established(self) -> bool:
        """Whether the configured route has been validated, even without TV readback."""
        return self._route_established

    def request_on(self, cancelled: Cancelled) -> PowerResult:
        transmission = Transmission.NOT_SENT
        try:
            self._check(cancelled)
            args, address = self._route(cancelled)
            transmission = Transmission.UNCERTAIN
            raw = self._command.run(
                [*args, "--verbose", "--image-view-on"], {}, cancelled
            )
            transmission = _wake_transmission(raw)
            if transmission == Transmission.FAILED:
                raise PowerError(Reason.TOOL_FAILED)
            if transmission == Transmission.UNCERTAIN:
                raise PowerError(Reason.MALFORMED)
            result = self._observed(State.ON, self._readback(args, address, cancelled))
        except PowerError as error:
            if transmission == Transmission.UNCERTAIN and error.not_launched:
                transmission = Transmission.NOT_SENT
            result = self._failed(State.ON, error)
        return replace(result, transmission=transmission)

    def _operate(self, requested, cancelled):
        args, address = self._route(cancelled)
        if requested == State.OFF:
            self._command.run([*args, "--standby"], {}, cancelled)
        return self._readback(args, address, cancelled)

    def _route(self, cancelled):
        if self._device is None:
            raise PowerError(Reason.NOT_CONFIGURED)
        args = ["--device", self._device]
        info = self._command.run(args, {}, cancelled)
        # cec-ctl opens exactly the configured adapter and reports kernel caps.
        caps = re.findall(rb"(?m)^\s*Capabilities\s*: 0x([0-9a-fA-F]{8})\s*$", info)
        addresses = re.findall(
            rb"(?m)^\s*Logical Address\s*: ([0-9]{1,2}) \([^\r\n]+\)\s*$", info
        )
        if (
            len(caps) != 1
            or not int(caps[0], 16) & CEC_CAP_TRANSMIT
            or len(addresses) != 1
        ):
            raise PowerError(Reason.UNAVAILABLE)
        address = int(addresses[0])
        if not 1 <= address <= 14:
            raise PowerError(Reason.UNAVAILABLE)
        # Remember prior authority to attempt wake, but revalidate before every
        # message. A standby TV may stop answering without losing the adapter.
        self._route_established = True
        args += [
            "--skip-info",
            "--show-raw",
            "--from",
            str(address),
            "--to",
            "0",
            "--timeout",
            "1000",
        ]
        return args, address

    def _readback(self, args, address, cancelled):
        raw = self._command.run([*args, "--give-device-power-status"], {}, cancelled)
        # Require the actual three-byte TV Report Power Status reply, not a
        # echoed request, a successful exit, or another adapter's traffic.
        replies = re.findall(
            rb"Received from TV \(0\):\s*REPORT_POWER_STATUS \(0x90\):\n"
            rb"[ \t]+pwr-state: [^\r\n]{1,80}\n"
            rb"[ \t]+Raw: 0x([0-9a-f]{2}) 0x90 0x([0-9a-f]{2}) \([^\r\n]{3}\)\n",
            raw,
        )
        if (
            raw.count(b"Received from ") != 1
            or len(replies) != 1
            or int(replies[0][0], 16) != address
        ):
            return State.UNKNOWN
        return {0: State.ON, 1: State.OFF}.get(int(replies[0][1], 16), State.UNKNOWN)


def _wake_transmission(raw: bytes) -> Transmission:
    # cec-ctl may exit zero after a failed CEC_TRANSMIT. --verbose prints
    # the final kernel Tx status even when it is OK, unlike the request echo.
    statuses = re.findall(rb"(?m)^[ \t]*Tx\b[^\n]*\n?", raw)
    if len(statuses) != 1:
        return Transmission.UNCERTAIN
    prefix = b"\tTx, "
    status = statuses[0]
    if not status.startswith(prefix) or not status.endswith(b"\n"):
        return Transmission.UNCERTAIN

    fields = status[len(prefix) : -1].split(b", ")
    previous = -1
    for field in fields:
        flag, counted, count = field.partition(b" (")
        if flag not in _TX_FLAGS:
            return Transmission.UNCERTAIN
        index = _TX_FLAGS.index(flag)
        if index <= previous:
            return Transmission.UNCERTAIN
        previous = index
        if counted and (
            flag not in _TX_ATTEMPT_ERRORS
            or not re.fullmatch(rb"[1-9][0-9]{0,2}\)", count)
            or int(count[:-1]) > 255
        ):
            return Transmission.UNCERTAIN

    if fields[0] != b"OK":
        return Transmission.FAILED
    # OK can coexist with earlier attempt errors, but not a terminal failure.
    if fields[-1] in _TX_TERMINAL_FAILURES:
        return Transmission.UNCERTAIN
    return Transmission.SENT
