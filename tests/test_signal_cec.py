"""One Signal owner and the managed CEC command boundary on a scheduled edge."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import get_context
from threading import Event
from types import SimpleNamespace

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from test_panel_coordinator import Backend
from test_power_backends import CEC_ACK, CEC_INFO, cec_reply

from postcardscene.persistence import Database
from postcardscene.power import CecBackend, Kind, SignalBackend, State, Status
from postcardscene.runtime import panel
from postcardscene.runtime.panel import Outcome, PanelCoordinator
from postcardscene.schema import upgrade_database
from postcardscene.settings import (
    ApplicationSettings,
    get_display_power_settings,
    set_display_power_settings,
)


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

    def start(*, enrolled=True):
        nonlocal db
        db.engine.dispose()
        db = Database(db.path)
        cec = CecBackend(managed_connector="HDMI-A-2" if enrolled else None)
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


@pytest.mark.parametrize(
    "saved,reply", [("signal_cec", 0), ("cec", 0), ("auto", 0), ("cec", 1), ("auto", 1)]
)
def test_ambiguous_dispatch_restart_and_new_transition(rig, saved, reply):
    start, signal, calls, replies, now = rig
    worker = start()
    assert apply(worker, True).result() == Outcome.DEGRADED
    assert not calls
    apply(worker, False)
    set_display_power_settings(worker.database, saved, 2, 1800)
    replies["wake"] = b""
    apply(worker, True)
    replies["wake"] = CEC_ACK
    now[0] = 30
    assert apply(worker, True).result() == Outcome.DEGRADED
    assert worker.status.physical == State.ON
    replies["status"] = cec_reply(reply)
    worker = start()
    held = apply(worker, True)
    assert held.result(0) == Outcome.DEGRADED
    assert not worker.release_if_ready(held, lambda: pytest.fail("released on restart"))
    assert worker.status.active_backend == "signal_cec"
    assert worker.status.configured_backend == saved
    assert calls.count("wake") == 1
    replies["status"] = cec_reply(0)
    apply(worker, False)
    current = apply(worker, True)
    now[0] += 2
    worker._tick()
    assert current.result() == Outcome.READY
    assert not get_display_power_settings(worker.database).compatibility_handoff
    assert worker.release_if_ready(current, lambda: None)
    if saved == "signal_cec":
        replies["status"] = cec_reply(1)
        worker._tick()
        assert not worker.release_if_ready(
            current, lambda: pytest.fail("lost readiness")
        )
    else:
        worker._tick()
        assert worker.status.active_backend == Kind.CEC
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


def test_unenrolled_exit_requires_new_sleep_and_full_signal_delay(rig):
    start, signal, calls, _, now = rig
    worker = start(enrolled=False)
    assert apply(worker, False).result(0) == Outcome.READY
    assert apply(worker, True).result(0) == Outcome.DEGRADED
    assert worker.status.reason == "not_configured"
    set_display_power_settings(worker.database, "signal", 2, 1800)
    assert apply(worker, True).result(0) == Outcome.DEGRADED
    worker = start(enrolled=False)
    assert apply(worker, True).result(0) == Outcome.DEGRADED
    assert apply(worker, False).result(0) == Outcome.READY
    active = apply(worker, True)
    assert not active.done() and signal.state == State.ON
    assert get_display_power_settings(worker.database).compatibility_handoff
    now[0] = 2
    worker._tick()
    assert active.result(0) == Outcome.READY and not calls
    assert worker.status.active_backend == Kind.SIGNAL
    assert worker.status.physical == State.UNKNOWN
    assert not get_display_power_settings(worker.database).compatibility_handoff


def test_short_writer_during_settled_wake_and_persistent_contention(rig):
    start, signal, calls, _, now = rig
    worker = start()
    assert apply(worker, False).result() == Outcome.READY
    active = apply(worker, True)
    now[0] = 2
    worker._tick()
    assert active.result(0) == Outcome.READY
    observed = Event()

    def barrier(connection, cursor, statement, *args):
        if statement == "BEGIN IMMEDIATE":
            observed.set()

    db = worker.database
    with ThreadPoolExecutor(1) as pool:
        with db.transaction(write=True):
            event.listen(Engine, "before_cursor_execute", barrier)
            try:
                future = pool.submit(worker._tick)
                assert observed.wait(1)
                assert not future.done()
            finally:
                event.remove(Engine, "before_cursor_execute", barrier)
        future.result(2)
    assert worker.status.state == "ready"
    before = list(calls)
    with db.transaction(write=True):
        worker._tick()
        assert worker.status.reason == "acquire_busy" and calls == before
    worker._tick()
    assert worker.status.state == "ready" and calls.count("wake") == 1


def test_busy_acquisition_and_racing_display_save_at_discharge(rig):
    start, signal, calls, _, now = rig
    worker = start()
    db = worker.database
    with db.transaction(write=True):
        assert apply(worker, False).result(0) == Outcome.DEGRADED
    assert not signal.calls
    assert apply(worker, False).result(0) == Outcome.READY
    current = apply(worker, True)
    assert not current.done()
    now[0] = 2

    def save(method, _):
        signal.hook = None
        set_display_power_settings(db, "cec", 5, 600)

    signal.hook = save
    worker._tick()
    assert current.result(0) == Outcome.DEGRADED
    assert get_display_power_settings(db).compatibility_handoff
    retry = apply(worker, True)
    assert not retry.done()
    now[0] += 5
    worker._tick()
    assert retry.result(0) == Outcome.READY and calls.count("wake") == 1
    policy = get_display_power_settings(db)
    assert not policy.compatibility_handoff and policy.display_power_backend == "cec"
    assert (
        policy.display_wake_delay_seconds == 5
        and policy.maximum_static_dwell_seconds == 600
    )


@pytest.mark.parametrize("boundary", ["acquire", "delay", "clear", "lost_clear"])
def test_restart_at_commit_or_delay(rig, monkeypatch, boundary):
    start, signal, calls, _, now = rig
    worker = start()
    commit = panel.set_compatibility_handoff

    def interrupt(db, policy, pending, **kwargs):
        commit(db, policy, pending, **kwargs)
        if (boundary == "acquire" and pending) or (
            boundary == "lost_clear" and not pending
        ):
            raise OSError("commit acknowledgement lost")
        if boundary == "clear" and not pending:
            worker.apply_operating(False)

    monkeypatch.setattr(panel, "set_compatibility_handoff", interrupt)
    sleep = apply(worker, False)
    set_display_power_settings(worker.database, "cec", 2, 1800)
    if boundary == "acquire":
        assert sleep.result(0) == Outcome.DEGRADED and not signal.calls
    else:
        assert sleep.result(0) == Outcome.READY
        active = apply(worker, True)
        assert not active.done()
        if boundary != "delay":
            now[0] = 2
            worker._tick()
            expected = Outcome.SUPERSEDED if boundary == "clear" else Outcome.DEGRADED
            assert active.result(0) == expected
            assert not worker.release_if_ready(active, lambda: pytest.fail("stale"))
    worker = start()
    expected = (
        Outcome.READY if boundary in {"clear", "lost_clear"} else Outcome.DEGRADED
    )
    assert apply(worker, True).result(0) == expected
    assert calls.count("wake") == (0 if boundary == "acquire" else 1)


def _active_process(path, pipe):
    db = Database(path)
    cec = Backend(Kind.CEC)
    signal = Backend(Kind.SIGNAL, State.OFF)
    worker = PanelCoordinator(db, Event(), cec=cec, ddc=None, signal=signal)
    result = apply(worker, True)
    pipe.send(
        (
            result.result(0),
            signal.calls,
            cec.calls,
            worker.release_if_ready(result, lambda: None),
        )
    )


def reopen_active(path):
    context = get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    child = context.Process(target=_active_process, args=(path, writer))
    child.start()
    child.join(10)
    if child.is_alive():
        child.kill()
        child.join()
    assert child.exitcode == 0
    return reader.recv()


def test_busy_startup_exits_before_display_save_commits(rig):
    start, *_ = rig
    db = start().database
    with db.transaction(write=True) as session:
        session.get(ApplicationSettings, 1).display_power_backend = "cec"
        session.flush()
        busy = reopen_active(db.path)
    restarted = reopen_active(db.path)
    assert busy == (Outcome.DEGRADED, [], [], False), restarted
    assert restarted == (Outcome.READY, [], ["probe"], True)


def test_final_signal_off_after_completed_wake_survives_restart(rig):
    start, signal, calls, _, now = rig
    worker = start()
    assert apply(worker, False).result(0) == Outcome.READY
    active = apply(worker, True)
    now[0] = 2
    worker._tick()
    assert active.result(0) == Outcome.READY
    assert not get_display_power_settings(worker.database).compatibility_handoff

    calls.clear()

    def drop_after_cec(method, cancelled):
        if "status" in calls:
            signal.state = State.OFF

    signal.hook = drop_after_cec
    worker._tick()
    assert worker.status.signal == State.OFF and worker.status.physical == State.ON
    assert not worker.release_if_ready(active, lambda: pytest.fail("stale"))
    set_display_power_settings(worker.database, "cec", 2, 1800)
    assert reopen_active(worker.database.path) == (
        Outcome.DEGRADED,
        ["probe"],
        [],
        False,
    )


@pytest.mark.parametrize("race", ["writer", "save", "restart", "sleep"])
def test_unused_startup_reservation(rig, race):
    start, *_ = rig
    db = start().database
    cec, ddc = Backend(Kind.CEC), Backend(Kind.DDC)
    replacement = ddc if race == "writer" else cec
    replacement.failure = Status.UNAVAILABLE
    inspections = []

    def inspect():
        assert get_display_power_settings(db).compatibility_handoff
        if not inspections:
            if race == "writer":
                writer.execute("BEGIN IMMEDIATE")
            else:
                set_display_power_settings(db, "cec", 5, 600)
        inspections.append(True)
        return SimpleNamespace(available=False)

    worker = PanelCoordinator(
        db,
        Event(),
        cec=cec,
        ddc=ddc,
        signal=SignalBackend(SimpleNamespace(inspect=inspect)),
        wait_for_operating=True,
    )
    writer = sqlite3.connect(db.path)
    try:
        active = apply(worker, True)
        assert active.result(0) == Outcome.DEGRADED
        assert worker.status.reason == (
            "discharge_busy" if race == "writer" else "discharge_unavailable"
        )
        if race == "writer":
            worker._tick()
            worker._tick()
        assert len(inspections) == 1 and not cec.calls and not ddc.calls
        assert get_display_power_settings(db).compatibility_handoff
        assert not worker.release_if_ready(active, lambda: pytest.fail("busy"))
    finally:
        writer.close()

    if race == "restart":
        assert reopen_active(db.path) == (Outcome.DEGRADED, ["probe"], [], False)
        return
    if race == "sleep":
        worker.apply_operating(False)
        assert apply(worker, True).result(0) == Outcome.DEGRADED
        assert get_display_power_settings(db).compatibility_handoff
        assert not replacement.calls
        return
    if race == "writer":
        set_display_power_settings(db, "ddc", 5, 600)
    worker._tick()
    assert replacement.calls == ["probe"]
    assert not get_display_power_settings(db).compatibility_handoff
    assert not worker.release_if_ready(active, lambda: pytest.fail("unavailable"))
    replacement.failure = None
    worker._tick()
    assert worker.status.active_backend == replacement.kind
    assert worker.release_if_ready(active, lambda: None)


@pytest.mark.parametrize("stage", ["initial", "retry", "handshake"])
@pytest.mark.parametrize("order", ["sleep", "sleep_active", "authorized"])
def test_sleep_orders_guard_discharge_across_restart(rig, stage, order):
    start, signal, calls, _, now = rig
    worker = start()
    other = Database(worker.database.path)
    if stage == "handshake":
        assert apply(worker, False).result(0) == Outcome.READY
        active = apply(worker, True)
        now[0] = 2
    else:
        signal.failure = Status.UNAVAILABLE
        active = worker.apply_operating(True)
        if stage == "retry":
            signal.hook = lambda *_: set_display_power_settings(other, "cec", 7, 700)
            worker._tick()
            signal.hook = None
            assert worker.status.reason == "discharge_unavailable"

    paused, resume = Event(), Event()

    def barrier(connection, cursor, statement, *args):
        if paused.is_set() or not signal.calls:
            return
        if order == "authorized":
            if not statement.startswith("UPDATE application_settings"):
                return
        elif statement != "BEGIN IMMEDIATE":
            return
        paused.set()
        assert resume.wait(5)

    event.listen(Engine, "before_cursor_execute", barrier)
    try:
        with ThreadPoolExecutor(1) as pool:
            tick = pool.submit(worker._tick)
            try:
                assert paused.wait(5)
                worker.apply_operating(False)
                assert worker.intentional_signal_sleep
                if order == "sleep_active":
                    worker.apply_operating(True)
                assert get_display_power_settings(other).compatibility_handoff
            finally:
                resume.set()
            tick.result(5)
    finally:
        event.remove(Engine, "before_cursor_execute", barrier)
    assert not worker.release_if_ready(active, lambda: pytest.fail("stale"))
    assert calls.count("wake") == int(stage == "handshake")
    set_display_power_settings(other, "cec", 7, 700)
    assert get_display_power_settings(other).compatibility_handoff == (
        order != "authorized"
    )
    if order == "authorized":
        assert reopen_active(other.path) == (Outcome.READY, [], ["probe"], True)
    else:
        assert reopen_active(other.path) == (Outcome.DEGRADED, ["probe"], [], False)
