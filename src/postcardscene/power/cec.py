"""Linux CEC adapter authority and TV-only power messages."""

import re
from dataclasses import replace

from ._backend import Backend
from ._cec_managed import MESSAGES, ManagedCec, tv_args
from ._command import Cancelled
from ._types import Kind, PowerError, PowerResult, Reason, State, Transmission

DEVICE = re.compile(r"/dev/cec(?:0|[1-9][0-9]{0,3})\Z")
CEC_CAP_TRANSMIT = 0x04  # linux/cec.h, not CEC_CAP_PASSTHROUGH (0x08).
_TX_ATTEMPT_ERRORS = (b"Arbitration Lost", b"Not Acknowledged", b"Low Drive", b"Error")
_TX_TERMINAL_FAILURES = (b"Aborted", b"Timeout", b"Max Retries")
_TX_FLAGS = (b"OK", *_TX_ATTEMPT_ERRORS, *_TX_TERMINAL_FAILURES)
_TX_COMPLETION = re.compile(
    rb"\tSequence: ([1-9][0-9]{0,9}) Tx Timestamp: "
    rb"(?P<timestamp>[0-9]+\.[0-9]{6})s\n"
    rb"\tTx, (?P<status>[^\n]+)\n"
)


class CecBackend(Backend):
    def __init__(self, device: str | None = None, *, managed_connector=None):
        super().__init__(Kind.CEC)
        if device is not None and (
            not isinstance(device, str) or not DEVICE.fullmatch(device)
        ):
            raise ValueError("Invalid trusted CEC selector.")
        self._device = device
        self._managed = (
            ManagedCec(self._command, managed_connector, device)
            if managed_connector is not None
            else None
        )
        self._route_established = False

    @property
    def provisioning_enabled(self) -> bool:
        return self._managed is not None

    def reconcile_claim(self, cancelled: Cancelled) -> PowerResult:
        """One due provisioning pass. A claim is never a power observation."""
        try:
            self._check(cancelled)
            if self._managed is not None:
                self._managed.maintain(cancelled)
        except PowerError as error:
            return self._failed(None, error)
        return self._observed(None, State.UNKNOWN)

    @property
    def route_established(self) -> bool:
        """Whether the configured route has been validated, even without TV readback."""
        return self._route_established

    def request_on(self, cancelled: Cancelled) -> PowerResult:
        transmission = Transmission.NOT_SENT
        try:
            self._check(cancelled)
            args, address, name = self._route(cancelled)
            transmission = Transmission.UNCERTAIN
            raw = self._message("wake", args, cancelled)
            transmission = _wake_transmission(raw, address, name)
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
        args, address, _ = self._route(cancelled)
        if requested == State.OFF:
            self._message("sleep", args, cancelled)
        return self._readback(args, address, cancelled)

    def _route(self, cancelled):
        if self._managed is not None:
            route, info = self._managed.route(cancelled)
        else:
            if self._device is None:
                raise PowerError(Reason.NOT_CONFIGURED)
            route = ["--device", self._device]
            info = self._command.run(route, {}, cancelled)
        # cec-ctl opens exactly the configured adapter and reports kernel caps.
        caps = re.findall(rb"(?m)^\s*Capabilities\s*: 0x([0-9a-fA-F]{8})\s*$", info)
        addresses = re.findall(
            rb"(?m)^\s*Logical Address\s*: ([0-9]{1,2}) \(([^\r\n]+)\)\s*$", info
        )
        if (
            len(caps) != 1
            or not int(caps[0], 16) & CEC_CAP_TRANSMIT
            or len(addresses) != 1
        ):
            raise PowerError(Reason.UNAVAILABLE)
        number, name = addresses[0]
        address = int(number)
        if not 1 <= address <= 14:
            raise PowerError(Reason.UNAVAILABLE)
        if self._managed is not None and not route.endswith(f":{address}"):
            raise PowerError(Reason.UNAVAILABLE)
        # Remember prior authority to attempt wake, but revalidate before every
        # message. A standby TV may stop answering without losing the adapter.
        self._route_established = True
        if self._managed is None:
            route += tv_args(address)
        return route, address, name

    def _message(self, action, route, cancelled):
        if self._managed is not None:
            return self._managed.message(action, route, cancelled)
        return self._command.run([*route, *MESSAGES[action]], {}, cancelled)

    def _readback(self, args, address, cancelled):
        raw = self._message("status", args, cancelled)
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


def _wake_transmission(raw: bytes, address: int, name: bytes) -> Transmission:
    # --skip-info prints one directed echo followed by the kernel's completion.
    # The echo and zero exit alone are possible even if CEC_TRANSMIT fails.
    header_byte = address << 4
    ascii_preview = header_byte if 32 <= header_byte <= 127 else 32
    echo = (
        b"\nTransmit from %s to TV (%d to 0):\n" % (name, address)
        + b"IMAGE_VIEW_ON (0x04)\n"
        + b"\tRaw: 0x%02x 0x04 (%c )\n" % (header_byte, ascii_preview)
    )
    if not raw.startswith(echo):
        return Transmission.UNCERTAIN
    completion = _TX_COMPLETION.fullmatch(raw, len(echo))
    if completion is None or int(completion[1]) > 0xFFFFFFFF:
        return Transmission.UNCERTAIN

    fields = completion["status"].split(b", ")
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
    # OK allows earlier attempt errors, not an unset timestamp or terminal failure.
    if (
        completion["timestamp"].lstrip(b"0") == b".000000"
        or fields[-1] in _TX_TERMINAL_FAILURES
    ):
        return Transmission.UNCERTAIN
    return Transmission.SENT
