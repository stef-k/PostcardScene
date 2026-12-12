"""Display forms and closed panel transport at the HTTP/socket boundaries."""

import json
import re
import socket
from dataclasses import asdict
from threading import Thread

import pytest

from postcardscene import panel_client
from postcardscene.operating_schedule import get_operating_schedule
from postcardscene.runtime.panel import PanelStatus
from postcardscene.settings import DisplayPowerSettings, get_display_power_settings


@pytest.fixture
def panel_peer(tmp_path, monkeypatch):
    path = str(tmp_path / "panel.sock")
    monkeypatch.setattr(panel_client, "SOCKET_PATH", path)
    requests = []
    response = {
        "version": 3,
        "outcome": "accepted",
        "status": {
            "configured": True,
            **asdict(PanelStatus()),
            "desired_active": True,
            "intentional_signal_sleep": False,
        },
    }

    def exchange(callback, payload=None):
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
            server.bind(path)
            server.listen(1)
            server.settimeout(2)

            def serve():
                with server.accept()[0] as peer:
                    peer.settimeout(1)
                    requests.append(json.loads(peer.recv(1024)))
                    peer.sendall(
                        json.dumps(response).encode() if payload is None else payload
                    )

            thread = Thread(target=serve)
            thread.start()
            try:
                return callback()
            finally:
                thread.join(3)
                assert not thread.is_alive()
                from pathlib import Path

                Path(path).unlink()

    return response, requests, exchange


@pytest.fixture
def display_ui(sources_ui, monkeypatch, tmp_path):
    app, client, db, _, _ = sources_ui
    monkeypatch.setattr(panel_client, "SOCKET_PATH", str(tmp_path / "absent.sock"))
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', client.get("/display").text
    )[1]

    def post(path="/display", **data):
        return client.post(path, data={"csrf_token": token, **data})

    return app, client, db, post


def test_policy_roundtrip_unavailable_and_atomic_validation(display_ui, monkeypatch):
    _, client, db, post = display_ui

    def forbidden(*args, **kwargs):
        pytest.fail("Display request started hardware, network or background work")

    monkeypatch.setattr("subprocess.Popen", forbidden)
    monkeypatch.setattr("socket.getaddrinfo", forbidden)
    monkeypatch.setattr("threading.Thread.start", forbidden)
    assert "Runtime panel status unavailable" in client.get("/display").text
    for backend, wake, dwell in (
        ("cec", 0, 300),
        ("ddc", 30, 14400),
        ("signal", 5, 1800),
        ("signal_cec", 10, 900),
        ("auto", 7, 600),
    ):
        data = dict(
            display_power_backend=backend,
            display_wake_delay_seconds=wake,
            maximum_static_dwell_seconds=dwell,
        )
        # A successful save does not even read live status before redirecting.
        with monkeypatch.context() as patch:
            patch.setattr(panel_client, "read_status", forbidden)
            assert post(**data).status_code == 302
        assert get_display_power_settings(db) == DisplayPowerSettings(
            backend, wake, dwell
        )
        page = client.get("/display").text
        assert f'value="{backend}"' in page and f'value="{wake}"' in page
        assert f"Configured maximum static dwell: {dwell} seconds" in page
    assert page.count('type="radio"') == 5
    assert 'aria-live="polite"' in page and "#troubleshoot-panel-status" in page
    assert 'data-mode="signal_cec"' in page and "managed CEC" in page
    before = get_display_power_settings(db)
    for changes in (
        {"display_power_backend": "disabled"},
        {"display_wake_delay_seconds": "31"},
        {"display_wake_delay_seconds": "-1"},
        {"display_wake_delay_seconds": "1.5"},
        {"maximum_static_dwell_seconds": "299"},
        {"maximum_static_dwell_seconds": "14401"},
        {"maximum_static_dwell_seconds": ""},
    ):
        assert 'aria-invalid="true"' in post(**{**data, **changes}).text
        assert get_display_power_settings(db) == before
    for explanation in (
        "strict",
        "HDMI-CEC → DDC/CI → signal",
        "actual wake transition",
        "cannot be disabled",
        "Playback uses it to limit unchanged",
        "It does not request panel standby.",
    ):
        assert explanation in page


def test_display_requires_auth_csrf_and_has_no_power_actions(display_ui):
    app, client, db, post = display_ui
    anonymous = app.test_client()
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', anonymous.get("/login").text
    )[1]
    assert anonymous.get("/display").location.startswith("/login")
    assert anonymous.post("/display", data={"csrf_token": token}).location.startswith(
        "/login"
    )
    before = (get_display_power_settings(db), get_operating_schedule(db))
    for csrf in (None, "bad"):
        assert client.post("/display", data={"csrf_token": csrf}).status_code == 400
    for path in ("/display/test-wake", "/display/test-sleep"):
        assert post(path).status_code == client.get(path).status_code == 404
    assert "Diagnostic test" not in client.get("/display").text
    assert (get_display_power_settings(db), get_operating_schedule(db)) == before


def test_physical_signal_and_degraded_status(display_ui, panel_peer):
    _, client, _, _ = display_ui
    response, requests, exchange = panel_peer
    status = response["status"]
    status.update(desired_active=None, operating_active=None)
    page = exchange(lambda: client.get("/display")).text
    assert "Waiting for the first schedule decision" in page
    assert "Unknown/degraded" in page and "Physical state confirmed" not in page
    status.update(
        state="ready",
        desired_active=False,
        operating_active=False,
        active_backend="cec",
        physical="off",
        evidence="physical",
        reason="confirmed",
    )
    page = exchange(lambda: client.get("/display")).text
    assert "CEC-reported power state: off" in page
    assert "Physical state confirmed" not in page
    assert "Waiting for the first schedule decision" not in page
    status.update(
        state="degraded",
        desired_active=True,
        operating_active=True,
        physical="on",
        reason="malformed_output",
    )
    page = exchange(lambda: client.get("/display")).text
    assert "CEC-reported power state: on" in page
    assert "degraded / malformed output" in page
    assert re.search(r">CEC-reported state</dt>\s*<dd[^>]*>on</dd>", page)
    assert re.search(r">Evidence</dt>\s*<dd[^>]*>CEC report</dd>", page)
    assert (
        "Observed physical state" not in page and "Physical state confirmed" not in page
    )
    assert not re.search(r">Evidence</dt>\s*<dd[^>]*>physical</dd>", page)
    status.update(state="ready", active_backend="ddc", reason="confirmed")
    page = exchange(lambda: client.get("/display")).text
    assert "Physical state confirmed: on" in page
    assert re.search(r">Observed physical state</dt>\s*<dd[^>]*>on</dd>", page)
    assert re.search(r">Evidence</dt>\s*<dd[^>]*>physical</dd>", page)
    status.update(
        active_backend="signal",
        physical="unknown",
        signal="off",
        evidence="signal_only",
        reason="signal_only",
    )
    page = exchange(lambda: client.get("/display")).text
    assert "Signal output off; physical panel unknown" in page
    assert "Physical state confirmed" not in page
    assert re.search(r">Evidence</dt>\s*<dd[^>]*>signal only</dd>", page)
    status.update(
        state="degraded", evidence="none", signal="unknown", reason="tool_missing"
    )
    assert "Unknown/degraded" in exchange(lambda: client.get("/display")).text
    status.update(
        active_backend="signal_cec",
        configured_backend="ddc",
        evidence="cec_report",
        signal="on",
        physical="off",
        reason="state_mismatch",
    )
    page = exchange(lambda: client.get("/display")).text
    assert "Saved power mode: <strong>Automatic" in page
    assert re.search(r"Last policy read by runtime</dt><dd[^>]*>DDC/CI", page)
    assert re.search(r"selected backend</dt><dd[^>]*>HDMI signal \+ CEC wake", page)
    assert "HDMI signal: on. CEC-reported power state: off." in page
    assert (
        "Physical panel state unknown" in page and "degraded / state mismatch" in page
    )
    assert requests == [{"version": 3, "action": "status"}] * 7


def test_v2_runtime_status_is_unavailable_without_blocking_settings(
    display_ui, panel_peer
):
    _, client, db, post = display_ui
    response, requests, exchange = panel_peer
    response["version"] = 2
    response["status"]["protection_sleep"] = False
    page = exchange(lambda: client.get("/display"))
    assert page.status_code == 200 and "Runtime panel status unavailable" in page.text
    assert "Physical state confirmed" not in page.text
    assert (
        post(
            display_power_backend="ddc",
            display_wake_delay_seconds=7,
            maximum_static_dwell_seconds=900,
        ).status_code
        == 302
    )
    assert get_display_power_settings(db) == DisplayPowerSettings("ddc", 7, 900)
    assert requests == [{"version": 3, "action": "status"}]


@pytest.mark.parametrize(
    "payload",
    [
        b"broken /private/path",
        b"[]",
        b'{"version":true,"outcome":"accepted","status":{}}',
    ],
)
def test_bad_protocol_is_unavailable(panel_peer, payload):
    _, requests, exchange = panel_peer
    assert exchange(panel_client.read_status, payload) == panel_client.PanelResponse()
    assert requests == [{"version": 3, "action": "status"}]


@pytest.mark.parametrize("encoding", ["utf-16", "utf-32"])
def test_non_utf8_status_is_unavailable(panel_peer, encoding):
    response, requests, exchange = panel_peer
    # A configured response would exceed the packet bound in UTF-32.
    response.update(
        outcome="rejected",
        status={
            "configured": False,
            "state": "unavailable",
            "reason": "not_configured",
        },
    )
    payload = json.dumps(response).encode(encoding)
    assert len(payload) <= 1024
    assert exchange(panel_client.read_status, payload) == panel_client.PanelResponse()
    assert exchange(panel_client.read_status) == panel_client.PanelResponse("rejected")
    assert requests == [{"version": 3, "action": "status"}] * 2


@pytest.mark.parametrize(
    "malform",
    [
        pytest.param(lambda raw: raw.replace(b'"version":3', b'"version":1'), id="v1"),
        pytest.param(
            lambda raw: raw.replace(b'"version":3', b'"version":1,"version":3'),
            id="v1-then-v3",
        ),
        pytest.param(
            lambda raw: raw.replace(b'"version":3', b'"version":3,"version":1'),
            id="v3-then-v1",
        ),
        pytest.param(
            lambda raw: raw.replace(
                b'"intentional_signal_sleep":false',
                b'"intentional_signal_sleep":true,"intentional_signal_sleep":false',
            ),
            id="duplicate-nested-status",
        ),
        pytest.param(
            lambda raw: raw.replace(
                b'"configured":true', b'"configured":true,"protection_sleep":false'
            ),
            id="obsolete-status-field",
        ),
        pytest.param(
            lambda raw: raw.replace(
                b'"desired_active":true', b'"desired_active":false'
            ),
            id="conflicting-intent-fields",
        ),
        pytest.param(lambda raw: raw + b"\xff", id="invalid-utf8"),
        pytest.param(lambda raw: raw.ljust(1025), id="oversized"),
    ],
)
def test_bad_framing_is_unavailable_without_changing_request(panel_peer, malform):
    response, requests, exchange = panel_peer
    valid = json.dumps(response, separators=(",", ":")).encode()
    assert (
        exchange(panel_client.read_status, malform(valid))
        == panel_client.PanelResponse()
    )
    assert exchange(panel_client.read_status, valid) == panel_client.PanelResponse(
        "accepted", response["status"]
    )
    assert requests == [{"version": 3, "action": "status"}] * 2


def test_untrusted_status_never_reaches_page(display_ui, panel_peer):
    _, client, _, _ = display_ui
    response, _, exchange = panel_peer
    response["status"]["reason"] = "/private/device raw error"
    page = exchange(lambda: client.get("/display")).text
    assert "Runtime panel status unavailable" in page
    assert "/private/device" not in page
    response["status"] = {
        "configured": False,
        "state": "unavailable",
        "reason": "not_configured",
    }
    assert (
        "Runtime panel status unavailable"
        in exchange(lambda: client.get("/display")).text
    )


def test_silent_runtime_is_bounded_and_not_retried(tmp_path, monkeypatch):
    from threading import Event
    from time import monotonic

    path = str(tmp_path / "silent.sock")
    monkeypatch.setattr(panel_client, "SOCKET_PATH", path)
    release = Event()
    requests = []
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
        server.bind(path)
        server.listen(1)
        server.settimeout(2)

        def silent_peer():
            with server.accept()[0] as peer:
                requests.append(peer.recv(1024))
                release.wait(2)

        thread = Thread(target=silent_peer)
        thread.start()
        try:
            started = monotonic()
            assert panel_client.read_status() == panel_client.PanelResponse()
            assert monotonic() - started < 1
        finally:
            release.set()
            thread.join(3)
        assert len(requests) == 1
