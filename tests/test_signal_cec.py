"""One Signal owner and the managed CEC command boundary on a scheduled edge."""

from threading import Event

import pytest
from test_panel_coordinator import Backend
from test_power_backends import CEC_ACK, CEC_INFO, cec_reply

from postcardscene.persistence import Database
from postcardscene.power import CecBackend, Kind, State, Status
from postcardscene.runtime.panel import Outcome, PanelCoordinator
from postcardscene.schema import upgrade_database
from postcardscene.settings import set_display_power_settings


@pytest.fixture
def rig(tmp_path, monkeypatch):
    db = Database(tmp_path / "panel.db")
    upgrade_database(db.path)
    set_display_power_settings(db, "signal_cec", 2, 1800)
    signal = Backend(Kind.SIGNAL)
    calls = []
    replies = {
        "wake": CEC_ACK,
        "status": cec_reply(0),
        "info": b"route cec7:5:56:12288:4\n" + CEC_INFO,
    }
    now = [0]

    def run(args, env, cancelled, *, program):
        action = args[2]
        if action in {"claim", "check"}:
            return b"managed-cec ready\n"
        calls.append(action)
        assert signal.state == State.ON
        return replies[action]

    def start():
        cec = CecBackend(managed_connector="HDMI-A-2")
        monkeypatch.setattr(cec._command, "run", run)
        return PanelCoordinator(
            db,
            Event(),
            cec=cec,
            ddc=None,
            signal=signal,
            wait_for_operating=True,
            clock=lambda: now[0],
        )

    yield start, signal, calls, replies, now
    db.engine.dispose()


def apply(worker, active):
    future = worker.apply_operating(active)
    worker._tick()
    return future


def test_recovery_delay_and_current_evidence(rig):
    start, signal, calls, replies, now = rig
    worker = start()
    assert apply(worker, False).result() == Outcome.READY
    assert signal.state == State.OFF and not calls
    set_display_power_settings(worker.database, "ddc", 2, 1800)
    signal.failure = Status.UNAVAILABLE
    worker._tick()  # Loss after verified Sleep, before the schedule reverses.
    signal.failure = None
    info = replies["info"]
    replies["info"] = b"managed-cec pending\n"
    assert apply(worker, True).result() == Outcome.DEGRADED
    assert signal.state == State.ON and calls == ["info"]
    assert worker.intentional_signal_sleep
    replies.update(info=info, status=b"")
    worker._tick()
    assert calls == ["info", "info", "wake", "status"]
    assert worker.status.state == "degraded"
    replies["status"] = cec_reply(0)
    pending = apply(worker, True)
    assert worker.status.reason == "wake_delay"
    now[0] = 2
    signal.failure = Status.UNAVAILABLE
    worker._tick()
    assert pending.result() == Outcome.DEGRADED
    signal.failure = None
    current = apply(worker, True)
    assert not current.done()
    now[0] = 4
    worker._tick()
    assert current.result() == Outcome.READY and not worker.intentional_signal_sleep
    assert worker.status.active_backend == "signal_cec"
    assert not worker.release_if_ready(pending, lambda: pytest.fail("stale"))
    assert worker.release_if_ready(current, lambda: None)
    assert calls.count("wake") == 1


def test_ambiguous_dispatch_restart_and_new_transition(rig):
    start, signal, calls, replies, now = rig
    worker = start()
    assert apply(worker, True).result() == Outcome.DEGRADED
    assert not calls
    apply(worker, False)
    replies["wake"] = b""
    apply(worker, True)
    replies["wake"] = CEC_ACK
    now[0] = 30
    assert apply(worker, True).result() == Outcome.DEGRADED
    assert worker.status.physical == State.ON
    worker = start()
    assert apply(worker, True).result() == Outcome.DEGRADED
    assert calls.count("wake") == 1
    apply(worker, False)
    current = apply(worker, True)
    now[0] += 2
    worker._tick()
    assert current.result() == Outcome.READY
    replies["status"] = cec_reply(1)
    worker._tick()
    assert not worker.release_if_ready(current, lambda: pytest.fail("lost readiness"))
    assert calls.count("wake") == 2


def test_superseded_signal_restore_cannot_dispatch(rig):
    start, signal, calls, _, _ = rig
    worker = start()
    apply(worker, False)
    signal.hook = lambda method, _: (
        worker.apply_operating(False) if method == "on" else None
    )
    assert apply(worker, True).result() == Outcome.SUPERSEDED
    worker._tick()
    assert signal.state == State.OFF and not calls


def test_cancel_after_dispatch_and_lose_route_during_handshake(rig, monkeypatch):
    start, signal, calls, replies, now = rig
    worker = start()
    apply(worker, False)
    cec = worker._provisioning
    send = cec.request_on
    retry = []

    def supersede(cancelled):
        result = send(cancelled)
        retry.append(worker.apply_operating(True))
        return result

    monkeypatch.setattr(cec, "request_on", supersede)
    assert apply(worker, True).result() == Outcome.SUPERSEDED
    worker._tick()
    assert worker.status.reason == "wake_delay"
    now[0] = 2
    info = replies.pop("info")
    replies["info"] = b"managed-cec unavailable\n"
    worker._tick()
    assert retry[0].result() == Outcome.DEGRADED
    assert worker.status.physical == State.UNKNOWN
    replies["info"] = info
    current = apply(worker, True)
    assert not current.done()
    now[0] = 4
    worker._tick()
    assert current.result() == Outcome.READY
    assert calls.count("wake") == 1
