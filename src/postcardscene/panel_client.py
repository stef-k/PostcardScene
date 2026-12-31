"""Bounded panel-only client; no runtime construction or hardware dependencies."""

import json
import socket
from dataclasses import dataclass

SOCKET_PATH = "/run/postcardscene/panel-control.sock"
VERSION = 3
LIMIT = 1024
TIMEOUT = 0.1

# Closed wire vocabulary: never pass arbitrary runtime strings to the control UI.
VOCABULARY = {
    "state": ("starting", "ready", "degraded", "stopping", "stopped", "error"),
    "configured_backend": ("auto", "cec", "ddc", "signal", "signal_cec"),
    "active_backend": (None, "cec", "ddc", "signal", "signal_cec"),
    "physical": ("on", "off", "unknown"),
    "signal": ("on", "off", "unknown"),
    "evidence": ("physical", "signal_only", "cec_report", "none"),
    "reason": (
        "confirmed",
        "signal_only",
        "not_configured",
        "unavailable",
        "ambiguous",
        "malformed_output",
        "unknown_state",
        "state_mismatch",
        "tool_missing",
        "tool_failed",
        "tool_timeout",
        "oversized_output",
        "cancelled",
        "cleanup_failed",
        "settings_unavailable",
        "settings_busy",
        "acquire_busy",
        "discharge_busy",
        "acquire_unavailable",
        "discharge_unavailable",
        "wake_delay",
        "awaiting_sleep",
    ),
}
BOOL_FIELDS = (
    "signal_sleep_owned",
    "intentional_signal_sleep",
)
INTENT_FIELDS = ("desired_active", "operating_active")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate panel JSON member.")
        result[key] = value
    return result


def decode_packet(raw: bytes) -> object:
    """Parse a UTF-8 panel packet, rejecting duplicates in every JSON object."""
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)


@dataclass(frozen=True)
class PanelResponse:
    outcome: str = "unavailable"
    status: dict | None = None


def _decode(raw: bytes) -> PanelResponse:
    response = decode_packet(raw)
    if (
        type(response) is not dict
        or set(response) != {"version", "outcome", "status"}
        or type(response["version"]) is not int
        or response["version"] != VERSION
        or response["outcome"]
        not in ("accepted", "unavailable", "rejected", "cleanup_failed")
    ):
        raise ValueError
    status = response["status"]
    if type(status) is not dict or type(status.get("configured")) is not bool:
        raise ValueError
    if not status["configured"]:
        if status != {
            "configured": False,
            "state": "unavailable",
            "reason": "not_configured",
        }:
            raise ValueError
        return PanelResponse(response["outcome"])
    if set(status) != set(VOCABULARY) | set(BOOL_FIELDS) | set(INTENT_FIELDS) | {
        "configured"
    }:
        raise ValueError
    for key, allowed in VOCABULARY.items():
        if status[key] not in allowed:
            raise ValueError
    if any(type(status[key]) is not bool for key in BOOL_FIELDS):
        raise ValueError
    active = status["operating_active"]
    if (active is not None and type(active) is not bool) or (
        status["desired_active"] is not active
    ):
        raise ValueError
    if status["evidence"] == "cec_report":
        if status["active_backend"] != "signal_cec" or status["physical"] == "unknown":
            raise ValueError
    elif status["evidence"] != "physical" and status["physical"] != "unknown":
        raise ValueError
    return PanelResponse(response["outcome"], status)


def read_status():
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.settimeout(TIMEOUT)
            client.connect(SOCKET_PATH)
            client.sendall(
                json.dumps({"version": VERSION, "action": "status"}).encode("ascii")
            )
            raw, _, flags, _ = client.recvmsg(LIMIT)
            if not raw or flags & socket.MSG_TRUNC:
                return PanelResponse()
        return _decode(raw)
    except (OSError, ValueError, TypeError, RecursionError):
        return PanelResponse()
