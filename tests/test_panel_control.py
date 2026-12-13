import json
import os
import re
import socket
from threading import Event
from time import monotonic

import pytest
from test_graphics_output import display as display
from test_output_monitor import signal_output as signal_output
from test_panel_coordinator import Backend
from test_panel_coordinator import rig as rig
from test_power_backends import CEC_ACK, CEC_INFO, cec_reply
from test_runtime_playback import configured as configured
from test_runtime_playback import managed_configuration as managed_configuration
from test_runtime_playback import wait_for

from postcardscene import panel_client
from postcardscene.power import (
    CecBackend,
    DdcBackend,
    Kind,
    PowerResult,
    Reason,
    State,
    Status,
)
from postcardscene.power._types import PowerError
from postcardscene.runtime import RuntimeHost
from postcardscene.runtime.panel import Outcome, PanelCoordinator
from postcardscene.runtime.panel_control import PanelControl
from postcardscene.settings import set_display_power_settings


class UnavailableBackend:
    kind = Kind.SIGNAL

    def probe(self, cancelled):
        return PowerResult(self.kind, Status.UNAVAILABLE, Reason.UNAVAILABLE)


@pytest.fixture
def control(tmp_path):
    tmp_path.chmod(0o700)
    backend = Backend(Kind.SIGNAL)
    owner = PanelCoordinator(None, Event(), cec=backend, ddc=backend, signal=backend)
    server = PanelControl(owner, owner.stop_event, tmp_path / "panel.sock")
    server.start()
    yield server, owner, backend
    server.stop()


def exchange(server, request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.settimeout(1)
        client.connect(str(server.path))
        client.sendall(request)
        response = client.recv(1025)
        assert len(response) <= 1024
        return json.loads(response)


def test_reading_status_cannot_change_sleep_intent(control):
    server, owner, backend = control
    owner.apply_operating(False)
    before = owner.status
    response = exchange(server, b'{"version":3,"action":"status"}')
    assert response["version"] == 3 and response["outcome"] == "accepted"
    status = response["status"]
    assert status["configured"] is True and status["physical"] == "unknown"
    assert status["operating_active"] is status["desired_active"] is False
    assert "protection_sleep" not in status and "diagnostic_active" not in status
    assert owner.status is before
    assert not backend.calls


def test_v3_status_round_trips_signal_handoff_states(rig, tmp_path, monkeypatch):
    _, (cec, ddc, signal), db = rig
    set_display_power_settings(db, "signal", 30, 1800)
    now = [0.0]
    owner = PanelCoordinator(
        db,
        Event(),
        cec=cec,
        ddc=ddc,
        signal=signal,
        wait_for_operating=True,
        clock=lambda: now[0],
    )
    tmp_path.chmod(0o700)
    server = PanelControl(owner, owner.stop_event, tmp_path / "panel.sock")
    monkeypatch.setattr(panel_client, "SOCKET_PATH", str(server.path))

    def check(state, desired, held):
        response = panel_client.read_status()
        assert response.outcome == "accepted" and response.status is not None
        assert response.status["state"] == state
        assert response.status["desired_active"] is desired
        assert response.status["intentional_signal_sleep"] is held

    server.start()
    try:
        check("starting", None, True)
        signal.failure = Status.DEGRADED
        sleep = owner.apply_operating(False)
        owner._tick()
        assert sleep.result(0) == Outcome.DEGRADED
        check("degraded", False, True)
        signal.failure = None
        wake = owner.apply_operating(True)
        owner._tick()
        assert not wake.done()
        check("starting", True, True)
        now[0] = 30
        owner._tick()
        assert wake.result(0) == Outcome.READY
        check("ready", True, False)
    finally:
        server.stop()


def test_live_status_drops_cec_evidence_before_signal_wake(
    catalog, managed_configuration, signal_output, tmp_path, monkeypatch
):
    db, _, _, policy = catalog
    _, session_ready = managed_configuration
    session_ready.set()
    set_display_power_settings(db, "cec", 30, 1800)
    host = RuntimeHost(
        db, policy, {"PLAYBACK_LAUNCH": "managed", "PANEL_POWER_RUNTIME_ENABLED": True}
    )
    owner, server = host.panel_coordinator, host.panel_control
    assert host.schedule_worker is not None
    cec, _, signal = owner._backends
    physical_on = PowerResult(
        Kind.CEC, Status.PHYSICAL, Reason.CONFIRMED, physical=State.ON
    )
    monkeypatch.setattr(cec, "probe", lambda _: physical_on)
    monkeypatch.setattr(cec, "observe", lambda _: physical_on)
    wlopm, enabled, _, _ = signal_output
    entered, finish = Event(), Event()
    now = [0.0]
    owner._clock = lambda: now[0]

    def time_out_first_wake(args, env, cancelled):
        if args and not entered.is_set():
            assert args == ["--on", "HDMI-A-1"] and not enabled[0]
            entered.set()
            assert finish.wait(4)
            raise PowerError(Reason.TIMEOUT)
        return wlopm(args, env, cancelled)

    monkeypatch.setattr(signal._command, "run", time_out_first_wake)
    tmp_path.chmod(0o700)
    server.path = tmp_path / "panel.sock"
    monkeypatch.setattr(panel_client, "SOCKET_PATH", str(server.path))

    def read_panel():
        response = panel_client.read_status()
        assert response.outcome == "accepted" and response.status is not None
        return response.status

    initial_wake = owner.apply_operating(True)
    server.start()
    owner.start()
    try:
        assert initial_wake.result(4) == Outcome.READY
        initial = read_panel()
        assert (
            initial["active_backend"],
            initial["physical"],
            initial["evidence"],
        ) == (
            "cec",
            "on",
            "physical",
        )
        set_display_power_settings(db, "signal", 30, 1800)
        now[0] = 15
        assert entered.wait(4)
        pending = read_panel()
        assert pending == initial | {
            "configured_backend": "signal",
            "active_backend": "signal",
            "state": "starting",
            "reason": "unavailable",
            "physical": "unknown",
            "evidence": "none",
            "intentional_signal_sleep": True,
        }
        finish.set()
        wait_for(lambda: owner.status.state == "degraded")
        assert read_panel() == pending | {"state": "degraded", "reason": "tool_timeout"}
    finally:
        finish.set()
        server.stop()
        owner.join()


@pytest.mark.parametrize("fallback", [True, False], ids=["auto-fallback", "same-kind"])
def test_live_status_drops_invalidated_cec_evidence(
    sources_ui, tmp_path, monkeypatch, fallback
):
    _, client, db, _, _ = sources_ui
    initial_choice = "auto" if fallback else "cec"
    set_display_power_settings(db, initial_choice, 30, 1800)
    cec, ddc = CecBackend("/dev/cec0"), DdcBackend()
    entered, finish = Event(), Event()
    now = [0.0]
    calls = []

    def cec_tool(args, env, cancelled):
        calls.append(args[-1])
        if args[-1] == "--image-view-on":
            entered.set()
            assert finish.wait(4)
            raise PowerError(Reason.TIMEOUT)
        if args[-1] == "--give-device-power-status":
            return cec_reply(int(now[0] != 0))
        if now[0] and fallback:
            raise PowerError(Reason.TOOL_MISSING)
        return CEC_INFO

    def ddc_tool(args, env, cancelled):
        calls.append(args[-1])
        entered.set()
        assert finish.wait(4)
        return b"No displays found"

    monkeypatch.setattr(cec._command, "run", cec_tool)
    monkeypatch.setattr(ddc._command, "run", ddc_tool)
    owner = PanelCoordinator(
        db, Event(), cec=cec, ddc=ddc, signal=UnavailableBackend(), clock=lambda: now[0]
    )
    tmp_path.chmod(0o700)
    server = PanelControl(owner, owner.stop_event, tmp_path / "panel.sock")
    monkeypatch.setattr(panel_client, "SOCKET_PATH", str(server.path))

    initial_wake = owner.apply_operating(True)
    server.start()
    owner.start()
    try:
        assert initial_wake.result(4) == Outcome.READY
        initial = panel_client.read_status().status
        assert initial["state"] == "ready"
        assert "CEC-reported power state: on" in client.get("/display").text

        set_display_power_settings(db, "auto", 30, 1800)
        now[0] = 15
        assert entered.wait(4)
        assert calls[-1] == ("detect" if fallback else "--image-view-on")
        # Probe, observe, re-probe, then an extra adapter check for the command.
        assert calls.count("/dev/cec0") == (3 if fallback else 4)
        pending = panel_client.read_status().status
        page = client.get("/display").text
        assert pending == initial | {
            "configured_backend": "auto",
            "state": "starting",
            "reason": "unavailable",
            "physical": "unknown",
            "evidence": "none",
        }
        assert "Unknown/degraded" in page and "CEC-reported power state" not in page

        finish.set()
        wait_for(lambda: owner.status.state == "degraded")
        assert panel_client.read_status().status == pending | {
            "active_backend": None if fallback else "cec",
            "state": "degraded",
            "reason": "unavailable" if fallback else "tool_timeout",
        }
    finally:
        finish.set()
        server.stop()
        owner.join()


def test_operating_sleep_publishes_pending_intent_in_socket_and_display(
    sources_ui, tmp_path, monkeypatch
):
    _, client, db, _, _ = sources_ui
    set_display_power_settings(db, "cec", 0, 1800)
    cec = CecBackend("/dev/cec0")
    physical = [0]  # On.
    observing, finish, sleep_requested = Event(), Event(), Event()

    def cec_tool(args, env, cancelled):
        match args[-1]:
            case "--image-view-on":
                physical[0] = 0
                return CEC_ACK
            case "--standby":
                physical[0] = 1
            case "--give-device-power-status":
                if sleep_requested.is_set() and not observing.is_set():
                    observing.set()
                    assert finish.wait(4)
                return cec_reply(physical[0])
        return CEC_INFO

    monkeypatch.setattr(cec._command, "run", cec_tool)
    owner = PanelCoordinator(db, Event(), cec=cec, ddc=None, signal=None)
    server = PanelControl(owner, owner.stop_event, tmp_path / "panel.sock")
    monkeypatch.setattr(panel_client, "SOCKET_PATH", str(server.path))
    initial_active = owner.apply_operating(True)
    server.start()
    owner.start()
    try:
        assert initial_active.result(4) == Outcome.READY
        sleep_requested.set()
        owner.apply_operating(False)
        assert observing.wait(4)
        pending = panel_client.read_status().status
        page = client.get("/display").text
        assert pending["operating_active"] is pending["desired_active"] is False
        assert re.search(r"Operating intent</dt>\s*<dd[^>]*>\s*Sleep\s*</dd>", page)
        assert (pending["state"], pending["physical"], pending["evidence"]) == (
            "starting",
            "on",
            "physical",
        )
        assert "starting / unavailable" in page and "ready / confirmed" not in page
        assert "CEC-reported power state: on" in page

        finish.set()
        wait_for(
            lambda: owner.status.state == "ready" and owner.status.physical == State.OFF
        )
        assert panel_client.read_status().status["physical"] == "off"
    finally:
        finish.set()
        server.stop()
        owner.join()


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(b'{"version":3,"action":"status"}'.ljust(1025), id="oversized"),
        b"{",
        b"[]",
        b'{"version":true,"action":"status"}',
        b'{"version":1,"action":"status"}',
        b'{"version":2,"action":"status"}',
        pytest.param('{"version":3,"action":"status"}'.encode("utf-16"), id="utf16"),
        pytest.param('{"version":3,"action":"status"}'.encode("utf-32"), id="utf32"),
        pytest.param(b'{"version":1,"version":3,"action":"status"}', id="v1-then-v3"),
        pytest.param(b'{"version":3,"version":1,"action":"status"}', id="v3-then-v1"),
        pytest.param(
            b'{"version":3,"action":"test_on","action":"status"}', id="old-then-status"
        ),
        pytest.param(
            b'{"version":3,"action":"status","action":"test_on"}', id="status-then-old"
        ),
        b'{"version":3,"action":"test_on"}',
        b'{"version":3,"action":"test_off"}',
        b'{"version":3,"action":"status","path":"secret"}',
        b'{"version":3,"action":{}}',
        pytest.param(b'{"version":3,"action":"status"}\xff', id="invalid-utf8"),
    ],
)
def test_rejected_packets_never_submit_intent_or_touch_hardware(control, raw):
    server, owner, backend = control
    before = owner.status
    response = exchange(server, raw)
    assert response["outcome"] == "rejected"
    assert owner.status is before
    assert not backend.calls
    assert "secret" not in json.dumps(response)


def test_unauthorized_peer_and_private_endpoint(control, monkeypatch):
    server, owner, backend = control
    assert server.path.stat().st_mode & 0o777 == 0o600
    assert server.path.stat().st_uid == os.geteuid()
    before = owner.status
    monkeypatch.setattr(server, "_authorized", lambda client: False)
    assert exchange(server, b'{"version":3,"action":"status"}')["outcome"] == "rejected"
    assert owner.status is before
    assert not backend.calls


def test_silent_client_shutdown_is_bounded_and_removes_only_owned_socket(control):
    server, _, _ = control
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.connect(str(server.path))
        start = monotonic()
        server.stop()
        assert monotonic() - start < 1
    assert not server.path.exists()
    assert not server.thread.is_alive()


def test_directory_and_existing_endpoint_authority(tmp_path):
    path = tmp_path / "panel.sock"
    tmp_path.chmod(0o777)
    server = PanelControl(None, Event(), path)
    with pytest.raises(ValueError):
        server.start()
    tmp_path.chmod(0o700)
    path.write_text("foreign")
    with pytest.raises(OSError):
        server.start()
    server.stop()
    assert path.read_text() == "foreign"


def test_restart_reclaims_only_abandoned_panel_socket(tmp_path):
    tmp_path.chmod(0o750)
    path = tmp_path / "panel.sock"
    server = PanelControl(None, Event(), path)
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as prior:
        prior.bind(str(path))
        path.chmod(0o660)
        inode = path.stat().st_ino
        for listening in (False, True):
            if listening:
                prior.listen()
            with pytest.raises(OSError):
                PanelControl(None, Event(), path).start()
            assert path.stat().st_ino == inode
    # Abrupt exit leaves the directory entry, with no bound kernel socket.
    server.start()
    try:
        with pytest.raises(OSError):
            PanelControl(None, Event(), path).start()
        assert (
            exchange(server, b'{"version":3,"action":"status"}')["outcome"]
            == "unavailable"
        )
    finally:
        server.stop()
    assert not path.exists()


def test_unavailable_status(tmp_path):
    tmp_path.chmod(0o700)
    server = PanelControl(None, Event(), tmp_path / "panel.sock")
    server.start()
    try:
        response = exchange(server, b'{"version":3,"action":"status"}')
        assert response["outcome"] == "unavailable"
        assert response["status"]["configured"] is False
    finally:
        server.stop()
