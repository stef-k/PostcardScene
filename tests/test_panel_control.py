import json
import os
import re
import socket
from threading import Event
from time import monotonic

import pytest
from test_graphics_output import display as display
from test_output_monitor import signal_output as signal_output
from test_panel_coordinator import rig as rig
from test_power_backends import CEC_INFO, cec_reply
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
    backend = UnavailableBackend()
    owner = PanelCoordinator(None, Event(), cec=backend, ddc=backend, signal=backend)
    server = PanelControl(owner, owner.stop_event, tmp_path / "panel.sock")
    server.start()
    yield server, owner
    server.stop()


def exchange(server, request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.settimeout(1)
        client.connect(str(server.path))
        client.sendall(request)
        response = client.recv(1025)
        assert len(response) <= 1024
        return json.loads(response)


def test_status_tests_and_protection_use_coordinator_only(control):
    server, owner = control
    response = exchange(server, b'{"version":1,"action":"status"}')
    assert response["status"]["physical"] == "unknown"
    assert response["status"]["configured"] is True
    assert (
        exchange(server, b'{"version":1,"action":"test_off"}')["outcome"] == "accepted"
    )
    assert owner.status.diagnostic_active is False
    owner.set_protection(True)
    assert (
        exchange(server, b'{"version":1,"action":"test_on"}')["outcome"] == "rejected"
    )
    assert owner.status.protection_sleep
    assert owner.status.diagnostic_active is False
    owner._clock = lambda: float("inf")
    owner._expire_test()
    assert owner.status.diagnostic_active is None
    assert owner.status.protection_sleep


def test_v1_status_round_trips_signal_handoff_states(rig, tmp_path, monkeypatch):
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
        assert "Physical state confirmed: on" in client.get("/display").text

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
        assert "Unknown/degraded" in page and "Physical state confirmed" not in page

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


def test_diagnostic_expiry_publishes_pending_sleep_in_socket_and_display(
    sources_ui, tmp_path, monkeypatch
):
    _, client, db, _, _ = sources_ui
    set_display_power_settings(db, "cec", 0, 1800)
    cec = CecBackend("/dev/cec0")
    now, physical = [0.0], [1]  # Standby.
    observing, finish = Event(), Event()

    def cec_tool(args, env, cancelled):
        match args[-1]:
            case "--image-view-on":
                physical[0] = 0
            case "--standby":
                physical[0] = 1
            case "--give-device-power-status":
                if now[0] == 5 and not observing.is_set():
                    observing.set()
                    assert finish.wait(4)
                return cec_reply(physical[0])
        return CEC_INFO

    monkeypatch.setattr(cec._command, "run", cec_tool)
    owner = PanelCoordinator(
        db, Event(), cec=cec, ddc=None, signal=None, clock=lambda: now[0]
    )
    server = PanelControl(owner, owner.stop_event, tmp_path / "panel.sock")
    monkeypatch.setattr(panel_client, "SOCKET_PATH", str(server.path))
    initial_sleep = owner.apply_operating(False)
    server.start()
    owner.start()
    try:
        assert initial_sleep.result(4) == Outcome.READY
        token = re.search(
            r'name="csrf_token"[^>]*value="([^"]+)"', client.get("/display").text
        )[1]
        assert (
            client.post("/display/test-wake", data={"csrf_token": token}).status_code
            == 302
        )
        wait_for(
            lambda: owner.status.state == "ready" and owner.status.physical == State.ON
        )

        now[0] = 5
        owner._changed.set()
        assert observing.wait(4)
        pending = panel_client.read_status().status
        page = client.get("/display").text
        assert (
            pending["diagnostic_active"] is None and pending["desired_active"] is False
        )
        assert re.search(r"Effective intent</dt>\s*<dd[^>]*>\s*Sleep\s*</dd>", page)
        assert (pending["state"], pending["physical"], pending["evidence"]) == (
            "starting",
            "on",
            "physical",
        )
        assert "starting / unavailable" in page and "ready / confirmed" not in page
        assert "Physical state confirmed: on" in page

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
        b"x" * 1025,
        b"{",
        b"[]",
        b'{"version":true,"action":"test_on"}',
        b'{"version":2,"action":"test_on"}',
        b'{"version":1,"action":"test_on","path":"secret"}',
        b'{"version":1,"action":"power_on"}',
        b'{"version":1,"action":{}}',
        b"\xff",
    ],
)
def test_rejected_packets_never_submit_intent(control, raw):
    server, owner = control
    response = exchange(server, raw)
    assert response["outcome"] == "rejected"
    assert owner.status.diagnostic_active is None
    assert "secret" not in json.dumps(response)


def test_unauthorized_peer_and_private_endpoint(control, monkeypatch):
    server, owner = control
    assert server.path.stat().st_mode & 0o777 == 0o600
    assert server.path.stat().st_uid == os.geteuid()
    monkeypatch.setattr(server, "_authorized", lambda client: False)
    assert (
        exchange(server, b'{"version":1,"action":"test_on"}')["outcome"] == "rejected"
    )
    assert owner.status.diagnostic_active is None


def test_silent_client_shutdown_is_bounded_and_removes_only_owned_socket(control):
    server, _ = control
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


def test_unavailable_status(tmp_path):
    tmp_path.chmod(0o700)
    server = PanelControl(None, Event(), tmp_path / "panel.sock")
    server.start()
    try:
        response = exchange(server, b'{"version":1,"action":"test_on"}')
        assert response["outcome"] == "unavailable"
        assert response["status"]["configured"] is False
    finally:
        server.stop()
