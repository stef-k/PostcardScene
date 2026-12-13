"""Private panel-only AF_UNIX control; one packet and one response per connection."""

import json
import socket
from dataclasses import asdict
from pathlib import Path

from postcardscene.panel_client import LIMIT, VERSION, decode_packet
from postcardscene.runtime.private_listener import PrivateListener

SOCKET_PATH = Path("/run/postcardscene/panel-control.sock")


def panel_status(coordinator):
    if coordinator is None:
        return {"configured": False, "state": "unavailable", "reason": "not_configured"}
    status = coordinator.status
    return {
        "configured": True,
        **asdict(status),
        # Both wire fields now report the sole operating intent.
        "desired_active": status.operating_active,
        "intentional_signal_sleep": coordinator.intentional_signal_sleep,
    }


class PanelControl(PrivateListener):
    def __init__(self, coordinator, stop_event, path=SOCKET_PATH):
        super().__init__(stop_event, path, name="panel-control")
        self.coordinator = coordinator

    def _response(self, outcome):
        return {
            "version": VERSION,
            "outcome": outcome,
            "status": panel_status(self.coordinator),
        }

    def _dispatch(self, raw):
        try:
            request = decode_packet(raw)
            if (
                type(request) is not dict
                or set(request) != {"version", "action"}
                or type(request["version"]) is not int
                or request["version"] != VERSION
                or request["action"] != "status"
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            return self._response("rejected")
        owner = self.coordinator
        if owner is not None and owner.failure is not None:
            return self._response("cleanup_failed")
        if owner is None or self.stop_event.is_set() or self._closed.is_set():
            return self._response("unavailable")
        return self._response("accepted")

    def _serve(self, client):
        client.settimeout(0.1)
        try:
            authorized = self._authorized(client)
            raw, _, flags, _ = client.recvmsg(LIMIT)
            if not authorized:
                response = self._response("rejected")
            else:
                response = (
                    self._response("rejected")
                    if flags & socket.MSG_TRUNC or not raw
                    else self._dispatch(raw)
                )
            encoded = json.dumps(response, separators=(",", ":")).encode("ascii")
            if len(encoded) > LIMIT:
                raise RuntimeError("Panel response exceeded protocol bound.")
            client.sendall(encoded)
        except OSError:
            # Disconnected, silent or slow clients cannot hold the worker.
            pass
