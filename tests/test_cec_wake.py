"""Scheduled CEC convergence at the real coordinator and fake host-tool boundary."""

from threading import Event
from types import SimpleNamespace

import pytest
from test_power_backends import (
    CEC_ACK,
    CEC_INFO,
    CEC_WAKE,
    DDC_ONE,
    cec_reply,
    scripted,
)

from postcardscene.persistence import Database
from postcardscene.power import (
    CecBackend,
    DdcBackend,
    Kind,
    Reason,
    SignalBackend,
    State,
)
from postcardscene.power._types import PowerError
from postcardscene.runtime.panel import Outcome, PanelCoordinator
from postcardscene.schema import upgrade_database
from postcardscene.settings import set_display_power_settings

CEC_UNCLAIMED = CEC_INFO.replace(b"4 (Playback Device 1)", b"Not Allocated")


@pytest.fixture
def cec_panel(monkeypatch, tmp_path):
    cec = CecBackend("/dev/cec0")
    tv = SimpleNamespace(
        adapter=CEC_INFO, report=b"", tx=CEC_ACK, calls=[], interrupt=None, now=0
    )

    def run(args, environment, cancelled):
        if cancelled():
            raise PowerError(Reason.CANCELLED, not_launched=True)
        operation = args[-1]
        tv.calls.append(operation)
        if tv.interrupt is not None:
            tv.interrupt(operation, cancelled)
        return {
            "/dev/cec0": tv.adapter,
            "--image-view-on": tv.tx,
            "--standby": b"",
            "--give-device-power-status": tv.report,
        }[operation]

    monkeypatch.setattr(cec._command, "run", run)
    ddc, signal = DdcBackend(), SignalBackend(lambda: None)
    scripted(monkeypatch, ddc, [DDC_ONE, b"VCP D6 SNC x01\n", b"VCP D6 SNC x01\n"])
    scripted(monkeypatch, signal, [])
    db = Database(tmp_path / "panel.sqlite3")
    upgrade_database(db.path)
    set_display_power_settings(db, "auto", 5, 1800)
    worker = PanelCoordinator(
        db,
        Event(),
        cec=cec,
        ddc=ddc,
        signal=signal,
        wait_for_operating=True,
        clock=lambda: tv.now,
    )
    yield worker, tv, db
    db.engine.dispose()


def test_scheduled_cec_wake_recovers_lost_route_before_using_on_report(cec_panel):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.calls.clear()
    tv.adapter, tv.report = CEC_UNCLAIMED, cec_reply(0)
    unsent = worker.apply_operating(True)
    worker._tick()
    assert unsent.result(0) == Outcome.DEGRADED
    assert tv.calls == ["/dev/cec0"]
    assert worker.status.physical == State.UNKNOWN
    assert not worker.release_if_ready(unsent, lambda: pytest.fail("unsent wake"))

    tv.adapter = CEC_INFO
    retry = worker.apply_operating(True)
    worker._tick()
    assert tv.calls[1:] == [
        "/dev/cec0",
        "--image-view-on",
        "--give-device-power-status",
    ]
    assert worker.status.reason == "wake_delay" and not retry.done()
    tv.now = 5
    worker._tick()
    assert retry.result(0) == Outcome.READY
    assert tv.calls.count("--image-view-on") == 1


@pytest.mark.parametrize("keep_active", [True, False])
def test_scheduled_cec_wake_superseded_during_route_check(cec_panel, keep_active):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.calls.clear()
    first = worker.apply_operating(True)

    def supersede(operation, cancelled):
        assert operation == "/dev/cec0"
        tv.interrupt = None
        worker.apply_operating(keep_active)
        assert cancelled()

    tv.interrupt = supersede
    worker._tick()
    assert first.result(0) == Outcome.SUPERSEDED
    assert tv.calls == ["/dev/cec0"]

    tv.report = cec_reply(0 if keep_active else 1)
    worker._tick()
    assert tv.calls.count("--image-view-on") == int(keep_active)
    assert worker.status.reason == ("wake_delay" if keep_active else Reason.CONFIRMED)


def test_unsent_cec_wake_does_not_acquire_cross_backend_ownership(cec_panel):
    worker, tv, db = cec_panel
    tv.report = cec_reply(1)  # Already asleep. There has been no power command.
    worker.apply_operating(False)
    worker._tick()
    tv.adapter = CEC_UNCLAIMED
    worker.apply_operating(True)
    worker._tick()
    set_display_power_settings(db, "ddc", 5, 1800)
    active = worker.apply_operating(True)
    worker._tick()
    assert active.result(0) == Outcome.READY
    assert worker.status.active_backend == Kind.DDC
    assert "--image-view-on" not in tv.calls


@pytest.mark.parametrize(
    "tx",
    [b"\tTx, Not Acknowledged (1)\n", b"\tTx, Error (4), Max Retries\n", b""],
    ids=["nack", "max-retries", "missing-status"],
)
def test_cec_unsuccessful_transmission_cannot_converge_from_on_report(cec_panel, tx):
    worker, tv, db = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.tx, tv.report = CEC_WAKE + tx, cec_reply(0)
    active = worker.apply_operating(True)
    worker._tick()
    assert active.result(0) == Outcome.DEGRADED
    reason = Reason.TOOL_FAILED if tx else Reason.MALFORMED
    assert worker.status.reason == reason

    set_display_power_settings(db, "ddc", 0, 1800)
    tv.now = 15
    retry = worker.apply_operating(True)
    worker._tick()
    assert retry.result(0) == Outcome.DEGRADED
    assert worker.status.active_backend == Kind.CEC
    assert worker.status.physical == State.ON and worker.status.reason == reason
    assert not worker.release_if_ready(retry, lambda: pytest.fail("unconfirmed wake"))
    assert tv.calls.count("--image-view-on") == 1


@pytest.mark.parametrize(
    "interrupt_at", ["--image-view-on", "--give-device-power-status"]
)
def test_scheduled_cec_wake_deduplicates_interrupted_dispatched_command(
    cec_panel, interrupt_at
):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    first = worker.apply_operating(True)

    def supersede(operation, cancelled):
        if operation == interrupt_at:
            tv.interrupt = None
            worker.apply_operating(True)
            assert cancelled()
            raise PowerError(Reason.CANCELLED)

    tv.interrupt = supersede
    worker._tick()
    assert first.result(0) == Outcome.SUPERSEDED

    tv.report = cec_reply(0)
    worker._tick()
    acknowledged = interrupt_at == "--give-device-power-status"
    assert worker.status.reason == ("wake_delay" if acknowledged else Reason.CANCELLED)
    tv.now = 5
    worker._tick()
    assert worker.status.state == ("ready" if acknowledged else "degraded")
    assert tv.calls.count("--image-view-on") == 1


def test_cec_old_dispatch_cannot_consume_a_new_sleep_active_edge(cec_panel):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.report = cec_reply(0)
    old = worker.apply_operating(True)

    def supersede(operation, cancelled):
        if operation == "--image-view-on":
            tv.interrupt = None
            worker.apply_operating(False)
            worker.apply_operating(True)
            assert cancelled()
            raise PowerError(Reason.CANCELLED)

    tv.interrupt = supersede
    worker._tick()
    assert old.result(0) == Outcome.SUPERSEDED
    assert tv.calls.count("--image-view-on") == 1
    worker._tick()
    assert tv.calls.count("--image-view-on") == 2
    assert worker.status.reason == "wake_delay"


def test_completed_cec_wake_allows_status_driven_recovery_from_new_off(cec_panel):
    worker, tv, _ = cec_panel
    worker.apply_operating(False)
    worker._tick()
    tv.report = cec_reply(0)
    worker.apply_operating(True)
    worker._tick()
    tv.now = 5
    worker._tick()
    assert worker.status.state == "ready"
    worker._tick()
    assert tv.calls.count("--image-view-on") == 1

    tv.adapter = CEC_UNCLAIMED
    worker._tick()
    assert worker.status.state == "degraded"
    tv.adapter = CEC_INFO
    worker._tick()
    assert worker.status.state == "ready" and tv.calls.count("--image-view-on") == 1
    tv.report = cec_reply(1)
    worker._tick()
    assert tv.calls.count("--image-view-on") == 2
    assert worker.status.state == "degraded"
    tv.report = cec_reply(0)
    worker._tick()
    assert worker.status.reason == "wake_delay"
    tv.now = 10
    worker._tick()
    assert worker.status.state == "ready"
    assert tv.calls.count("--image-view-on") == 2
