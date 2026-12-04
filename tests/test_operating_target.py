from concurrent.futures import Future
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from sqlite3 import connect
from threading import Event
from time import monotonic

import pytest
from test_schedule_worker import database as database

from postcardscene.operating_schedule import (
    get_operating_schedule,
    replace_operating_schedule,
    set_temporary_override,
)
from postcardscene.runtime import operating_target, schedule
from postcardscene.runtime.operating_target import (
    PlaybackSuppression,
    ScheduleOperatingTarget,
)
from postcardscene.runtime.panel import Outcome as PanelOutcome
from postcardscene.runtime.panel import PanelStatus
from postcardscene.runtime.presentation import Outcome as PlaybackOutcome
from postcardscene.runtime.schedule import OperatingResult, ScheduleWorker


class Playback:
    failure = None
    outcome = PlaybackOutcome.OK

    def __init__(self, calls):
        self.calls = calls

    def set_output_suppressed(self, value):
        self.calls.append(("playback", value))
        future = Future()
        future.set_result(self.outcome)
        return future


class Panel:
    failure = None
    outcome = PanelOutcome.READY
    status = PanelStatus(state="ready")

    def __init__(self, calls):
        self.calls = calls

    def apply_operating(self, active):
        self.calls.append(("panel", active))
        self.status = replace(
            self.status,
            operating_active=active,
            desired_active=not self.status.protection_sleep
            and (
                active
                if self.status.diagnostic_active is None
                else self.status.diagnostic_active
            ),
        )
        self.pending = Future()
        if self.outcome is not None:
            self.pending.set_result(self.outcome)
        return self.pending


@pytest.fixture
def owners():
    calls = []
    stop = Event()
    playback, panel = Playback(calls), Panel(calls)
    gate = PlaybackSuppression(playback, stop)
    target = ScheduleOperatingTarget(gate, panel)

    def apply(active, cancelled, remaining=lambda: 15):
        return target(active, cancelled, remaining)

    return calls, stop, playback, panel, gate, apply


def test_sleep_and_wake_failures_keep_suppression_until_panel_ready(owners):
    calls, stop, playback, panel, _, target = owners
    playback.outcome = PlaybackOutcome.BUSY
    assert target(False, stop.is_set) == OperatingResult.UNAVAILABLE
    assert calls == [("playback", True)]

    playback.outcome = PlaybackOutcome.OK
    panel.outcome = PanelOutcome.DEGRADED
    assert target(False, stop.is_set) == OperatingResult.UNAVAILABLE
    assert target(False, stop.is_set) == OperatingResult.UNAVAILABLE
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert calls == [
        ("playback", True),
        ("playback", True),
        ("panel", False),
        ("panel", False),
        ("panel", True),
    ]

    panel.outcome = PanelOutcome.READY
    assert target(True, stop.is_set) == OperatingResult.APPLIED
    assert calls[-2:] == [("panel", True), ("playback", False)]
    assert not stop.is_set()


def test_protection_and_schedule_can_clear_only_their_own_reasons(owners):
    calls, stop, _, panel, gate, target = owners
    assert gate.set_protection(True) == OperatingResult.APPLIED
    panel.status = replace(panel.status, protection_sleep=True)
    assert target(False, stop.is_set) == OperatingResult.APPLIED
    # Even degraded protected standby doesn't justify releasing playback.
    panel.outcome = PanelOutcome.DEGRADED
    assert target(True, stop.is_set) == OperatingResult.APPLIED
    assert calls == [("playback", True), ("panel", False), ("panel", True)]

    assert gate.set_schedule(True, lambda: 15) == OperatingResult.APPLIED
    assert gate.set_protection(False) == OperatingResult.APPLIED
    assert len(calls) == 3
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert calls[-1] == ("panel", True) and len(calls) == 4
    panel.status = replace(panel.status, protection_sleep=False)
    panel.outcome = PanelOutcome.READY
    assert target(True, stop.is_set) == OperatingResult.APPLIED
    assert calls[-2:] == [("panel", True), ("playback", False)]


def test_pending_wake_is_reused_or_superseded_without_playback_release(
    owners, monkeypatch
):
    calls, stop, _, panel, _, target = owners
    assert target(False, stop.is_set) == OperatingResult.APPLIED
    monkeypatch.setattr(operating_target, "PANEL_WAIT_SECONDS", 0)
    panel.outcome = None
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    wake = panel.pending
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert panel.pending is wake
    panel.outcome = PanelOutcome.READY
    assert target(False, stop.is_set) == OperatingResult.APPLIED
    wake.set_result(PanelOutcome.SUPERSEDED)
    panel.outcome = None
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert panel.pending is not wake
    stop.set()
    panel.pending.set_result(PanelOutcome.READY)
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert target(False, stop.is_set) == OperatingResult.UNAVAILABLE
    assert calls == [
        ("playback", True),
        ("panel", False),
        ("panel", True),
        ("panel", False),
        ("panel", True),
    ]


def test_diagnostic_sleep_readiness_does_not_authorize_schedule_wake(owners):
    calls, stop, _, panel, _, target = owners
    assert target(False, stop.is_set) == OperatingResult.APPLIED
    panel.status = replace(panel.status, diagnostic_active=False)
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert calls == [("playback", True), ("panel", False), ("panel", True)]


@pytest.mark.parametrize("running", [False, True])
def test_late_playback_command_is_cancelled_or_fatal(owners, running, monkeypatch):
    calls, stop, playback, _, gate, target = owners
    monkeypatch.setattr(operating_target, "PLAYBACK_QUEUE_SECONDS", 0)
    monkeypatch.setattr(operating_target, "PLAYBACK_RETIRE_SECONDS", 0)
    pending = Future()
    if running:
        pending.set_running_or_notify_cancel()
    monkeypatch.setattr(playback, "set_output_suppressed", lambda _: pending)
    assert target(False, stop.is_set) == (
        OperatingResult.CLEANUP_FAILED if running else OperatingResult.UNAVAILABLE
    )
    assert pending.cancelled() is not running
    assert stop.is_set() is running
    assert not calls
    if running:
        assert gate.set_protection(False) == OperatingResult.CLEANUP_FAILED


def test_panel_cleanup_loss_is_never_playback_release(owners):
    calls, stop, _, panel, _, target = owners
    assert target(False, stop.is_set) == OperatingResult.APPLIED
    panel.outcome = PanelOutcome.CLEANUP_FAILED
    assert target(True, stop.is_set) == OperatingResult.CLEANUP_FAILED
    assert calls == [("playback", True), ("panel", False), ("panel", True)]


def test_contended_override_cleanup_and_owner_waits_allow_current_reevaluation(
    database, owners, monkeypatch
):
    calls, stop, playback, panel, _, target = owners
    now = datetime(2026, 9, 7, tzinfo=UTC)
    replace_operating_schedule(database, True, ())
    set_temporary_override(database, True, 1, now=now - timedelta(minutes=2))
    elapsed, replaced, passes = [0.0], [], []
    writer = connect(database.path)
    monkeypatch.setattr(operating_target, "monotonic", lambda: elapsed[0])

    clear = schedule.compare_clear_override

    def contended_clear(db, observed, **kwargs):
        set_temporary_override(db, True, 5, now=now)
        replaced.append(elapsed[0])
        writer.execute("BEGIN IMMEDIATE")
        started = monotonic()
        try:
            return clear(db, observed, **kwargs)
        finally:
            elapsed[0] += monotonic() - started

    submit = playback.set_output_suppressed

    def retire(value):
        if value:
            # A late mailbox start and valid retirement leave less than a full
            # panel wait in this pass, even with no SQLite busy wait.
            elapsed[0] += 7.65
        return submit(value)

    apply = panel.apply_operating

    def panel_intent(active):
        panel.outcome = PanelOutcome.READY if active else None
        future = apply(active)
        if not active:

            def wait(timeout):
                elapsed[0] += timeout
                raise TimeoutError

            future.result = wait
        return future

    monkeypatch.setattr(schedule, "compare_clear_override", contended_clear)
    monkeypatch.setattr(playback, "set_output_suppressed", retire)
    monkeypatch.setattr(panel, "apply_operating", panel_intent)

    def between_passes(seconds):
        passes.append((elapsed[0], worker.status))
        elapsed[0] += seconds
        if len(passes) == 2:
            stop.set()

    worker = ScheduleWorker(
        database,
        target,
        stop,
        clock=lambda: now,
        elapsed=lambda: elapsed[0],
        wait=between_passes,
    )
    try:
        worker._run()
    finally:
        writer.close()

    assert worker.failure is None
    assert passes[1][0] - replaced[0] <= 15
    assert passes[1][1].applied_active is True
    assert get_operating_schedule(database).override_active is True
    assert calls == [
        ("playback", True),
        ("panel", False),
        ("panel", True),
        ("playback", False),
    ]
