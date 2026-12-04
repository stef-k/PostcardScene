from concurrent.futures import Future
from dataclasses import replace
from threading import Event

import pytest

from postcardscene.runtime import operating_target
from postcardscene.runtime.operating_target import (
    PlaybackSuppression,
    ScheduleOperatingTarget,
)
from postcardscene.runtime.panel import Outcome as PanelOutcome
from postcardscene.runtime.panel import PanelStatus
from postcardscene.runtime.presentation import Outcome as PlaybackOutcome
from postcardscene.runtime.schedule import OperatingResult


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
    return calls, stop, playback, panel, gate, target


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

    assert gate.set_schedule(True) == OperatingResult.APPLIED
    assert gate.set_protection(False) == OperatingResult.APPLIED
    assert len(calls) == 3
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert calls[-1] == ("panel", True) and len(calls) == 4
    panel.status = replace(panel.status, protection_sleep=False)
    panel.outcome = PanelOutcome.READY
    assert target(True, stop.is_set) == OperatingResult.APPLIED
    assert calls[-2:] == [("panel", True), ("playback", False)]


def test_wake_timeout_keeps_one_generation_and_stop_blocks_release(owners, monkeypatch):
    calls, stop, _, panel, _, target = owners
    assert target(False, stop.is_set) == OperatingResult.APPLIED
    monkeypatch.setattr(operating_target, "PANEL_WAIT_SECONDS", 0)
    panel.outcome = None
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    wake = panel.pending
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert panel.pending is wake
    stop.set()
    wake.set_result(PanelOutcome.READY)
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert target(False, stop.is_set) == OperatingResult.UNAVAILABLE
    assert calls == [("playback", True), ("panel", False), ("panel", True)]


def test_diagnostic_sleep_readiness_does_not_authorize_schedule_wake(owners):
    calls, stop, _, panel, _, target = owners
    assert target(False, stop.is_set) == OperatingResult.APPLIED
    panel.status = replace(panel.status, diagnostic_active=False)
    assert target(True, stop.is_set) == OperatingResult.UNAVAILABLE
    assert calls == [("playback", True), ("panel", False), ("panel", True)]


@pytest.mark.parametrize("running", [False, True])
def test_late_playback_command_is_cancelled_or_fatal(owners, running, monkeypatch):
    calls, stop, playback, _, gate, target = owners
    monkeypatch.setattr(operating_target, "PLAYBACK_WAIT_SECONDS", 0)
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
