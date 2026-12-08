from dataclasses import FrozenInstanceError
from threading import Event
from time import monotonic

import pytest

from postcardscene.persistence import Database
from postcardscene.power import Kind, PowerResult, Reason, State, Status, Transmission
from postcardscene.runtime import panel
from postcardscene.runtime.panel import Outcome, PanelCoordinator
from postcardscene.schema import upgrade_database
from postcardscene.settings import set_display_power_settings


class Backend:
    def __init__(self, kind, state=State.ON):
        self.kind, self.state = kind, state
        self.calls = []
        self.failure = None
        self.hook = None
        self.route_established = False

    def run(self, method, cancelled):
        self.calls.append(method)
        if self.hook:
            self.hook(method, cancelled)
        if self.failure:
            return PowerResult(
                self.kind,
                self.failure,
                Reason.UNAVAILABLE,
                cleanup_failed=self.failure == Status.CLEANUP_FAILED,
            )
        self.route_established = True
        if method in {"on", "off"}:
            self.state = State.ON if method == "on" else State.OFF
        signal = self.kind == Kind.SIGNAL
        return PowerResult(
            self.kind,
            Status.SIGNAL_ONLY if signal else Status.PHYSICAL,
            Reason.SIGNAL_ONLY if signal else Reason.CONFIRMED,
            physical=State.UNKNOWN if signal else self.state,
            signal=self.state if signal else State.UNKNOWN,
            transmission=Transmission.SENT
            if self.kind == Kind.CEC and method == "on"
            else None,
        )

    def probe(self, cancelled):
        return self.run("probe", cancelled)

    def observe(self, cancelled):
        return self.run("observe", cancelled)

    def request_on(self, cancelled):
        return self.run("on", cancelled)

    def request_off(self, cancelled):
        return self.run("off", cancelled)


@pytest.fixture
def rig(tmp_path, request):
    db = Database(tmp_path / "panel.sqlite3")
    upgrade_database(db.path)
    set_display_power_settings(db, "auto", 0, 1800)
    backends = [Backend(kind) for kind in Kind]
    worker = PanelCoordinator(
        db,
        Event(),
        cec=backends[0],
        ddc=backends[1],
        signal=backends[2],
        wait_for_operating=getattr(request, "param", False),
    )
    yield worker, backends, db
    if worker.thread.ident is not None:
        worker.stop_event.set()
        worker.thread.join(2)
    db.engine.dispose()


def test_startup_idempotence_and_real_event_wakeup(rig):
    worker, (cec, ddc, signal), _ = rig
    worker.start()
    assert worker.apply_operating(True).result(2) == Outcome.READY
    assert worker.apply_operating(False).result(2) == Outcome.READY
    assert worker.apply_operating(False).result(2) == Outcome.READY
    assert worker.apply_operating(True).result(2) == Outcome.READY
    assert [c for c in cec.calls if c in {"on", "off"}] == ["off", "on"]
    assert not ddc.calls and not signal.calls
    with pytest.raises(FrozenInstanceError):
        worker.status.physical = State.OFF
    started = monotonic()
    worker.join()
    assert monotonic() - started < 5
    assert worker.status.state == "stopped"


@pytest.mark.parametrize("choice,selected", [("cec", Kind.CEC), ("auto", Kind.DDC)])
def test_strict_selection_and_auto_priority(rig, choice, selected):
    worker, (cec, ddc, signal), db = rig
    set_display_power_settings(db, choice, 0, 1800)
    cec.failure = Status.UNAVAILABLE
    worker._tick()
    assert worker.status.active_backend == selected
    assert not signal.calls
    assert bool(ddc.calls) == (choice == "auto")
    assert worker.status.state == ("ready" if choice == "auto" else "degraded")


def test_signal_truth_and_sleeping_backend_change(rig):
    worker, (cec, ddc, signal), db = rig
    worker.apply_operating(False)
    worker._tick()
    set_display_power_settings(db, "signal", 0, 1800)
    worker._tick()
    assert not signal.calls
    worker.apply_operating(True)
    worker._tick()
    assert cec.state == State.ON and not signal.calls
    worker._tick()
    assert worker.status.active_backend == Kind.SIGNAL
    assert worker.status.physical == State.UNKNOWN
    assert worker.status.signal == State.ON
    assert worker.status.evidence == "signal_only"
    assert not ddc.calls


def test_unknown_owner_retries_without_fallback_and_fatal_cleanup(rig):
    worker, (cec, ddc, signal), db = rig
    cec.failure = Status.DEGRADED
    worker._tick()
    worker._tick()
    assert worker.status.state == "degraded"
    assert not ddc.calls and not signal.calls
    cec.failure = None
    worker._tick()
    assert worker.status.state == "ready"
    assert worker.status.physical == State.ON
    set_display_power_settings(db, "cec", 0, 1800)
    cec.failure = Status.UNAVAILABLE
    worker._tick()
    assert worker.status.active_backend == Kind.CEC
    assert worker.status.state == "degraded"
    assert worker.status.physical == State.UNKNOWN and worker.status.evidence == "none"
    cec.failure = None
    worker._tick()
    assert worker.status.state == "ready" and worker.status.physical == State.ON
    set_display_power_settings(db, "ddc", 0, 1800)
    ddc.failure = Status.CLEANUP_FAILED
    worker._tick()
    assert worker.stop_event.is_set()
    assert worker.status.active_backend == Kind.CEC
    assert worker.status.state == "error"
    assert worker.status.reason == Reason.CLEANUP_FAILED
    assert worker.status.physical == State.UNKNOWN and worker.status.evidence == "none"
    assert ddc.calls == ["probe"] and not signal.calls


def test_wake_handshake_restarts_after_operating_sleep_during_delay(rig):
    worker, (cec, _, _), db = rig
    now = [0.0]
    worker._clock = lambda: now[0]
    set_display_power_settings(db, "cec", 10, 1800)
    worker._tick()  # Already on: no delay.
    assert worker.status.state == "ready"
    worker.apply_operating(False)
    worker._tick()
    cec.state = State.ON  # Some TVs report On after a standby request.
    result = worker.apply_operating(True)
    worker._tick()
    assert not result.done() and worker.status.reason == "wake_delay"
    assert cec.calls[-1] == "on"
    now[0] = 5
    worker.apply_operating(False)
    worker._tick()
    assert result.result() == Outcome.SUPERSEDED
    assert worker.status.physical == State.OFF
    result = worker.apply_operating(True)
    worker._tick()
    now[0] = 14
    worker._tick()
    assert not result.done()
    now[0] = 15
    worker._tick()
    assert result.result() == Outcome.READY
    assert cec.calls.count("on") == 2


def test_settings_failure_holds_last_state_and_redacts(rig, monkeypatch):
    worker, (cec, _, _), _ = rig
    worker._tick()
    calls = list(cec.calls)
    pending = worker.apply_operating(False)
    original = panel.get_display_power_settings
    before_read = worker.status
    assert before_read.operating_active is False and before_read.state == "starting"
    assert before_read.physical == State.ON

    def fail(_):
        raise RuntimeError("secret /device/path")

    monkeypatch.setattr(panel, "get_display_power_settings", fail)
    worker._tick()
    assert pending.result() == Outcome.DEGRADED
    assert cec.calls == calls
    assert (
        worker.status.operating_active is False and worker.status.physical == State.ON
    )
    assert worker.status.reason == "settings_unavailable"
    assert "secret" not in repr(worker.status)
    monkeypatch.setattr(panel, "get_display_power_settings", original)
    worker._tick()
    assert worker.status.physical == State.OFF


def test_poll_budget_and_shutdown_during_handshake(rig):
    worker, (cec, _, _), db = rig
    deadlines = []
    worker._clock = lambda: 100

    def wait(deadline):
        deadlines.append(deadline)
        worker.stop_event.set()

    worker._wait = wait
    worker.start()
    worker.thread.join(2)
    worker.join()
    assert deadlines == [115]
    assert worker.status.state == "stopped"
    assert cec.calls == ["probe"]


def test_shutdown_cancels_hardware_and_pending_generation(rig):
    worker, (cec, _, _), _ = rig
    entered = Event()

    def block(method, cancelled):
        entered.set()
        while not cancelled():
            Event().wait(0.005)

    cec.hook = block
    pending = worker.apply_operating(False)
    worker.start()
    assert entered.wait(2)
    worker.join()
    assert pending.result() == Outcome.STOPPED
    assert cec.calls == ["probe"]


def test_new_intent_cancels_inflight_generation(rig):
    worker, (cec, _, _), _ = rig
    first = worker.apply_operating(True)

    def change(method, cancelled):
        cec.hook = None
        worker.apply_operating(False)
        assert cancelled()

    cec.hook = change
    worker._tick()
    assert first.result() == Outcome.SUPERSEDED
    assert cec.calls == ["probe"]
    worker._tick()
    assert worker.status.physical == State.OFF


def test_ready_future_completing_after_supersession_has_no_authority(rig, monkeypatch):
    worker, _, _ = rig
    wake = worker.apply_operating(True)
    complete = wake.set_result

    def finish_after_sleep(outcome):
        worker.apply_operating(False)
        complete(outcome)

    monkeypatch.setattr(wake, "set_result", finish_after_sleep)
    worker._tick()
    assert wake.result(0) == Outcome.READY
    assert worker.status.state == "starting" and worker.status.operating_active is False
    worker._tick()
    assert worker.status.state == "ready" and worker.status.physical == State.OFF
    assert worker.status_for_intent(wake) is None


def test_lost_sleep_readback_retains_authority_and_can_wake(rig):
    worker, (cec, ddc, signal), db = rig
    worker._tick()

    def lose_readback(method, cancelled):
        if method == "off":
            cec.failure = Status.DEGRADED

    cec.hook = lose_readback
    worker.apply_operating(False)
    worker._tick()
    set_display_power_settings(db, "signal", 0, 1800)
    cec.failure = Status.UNAVAILABLE

    def recover(method, cancelled):
        if method == "on":
            cec.failure = None

    cec.hook = recover
    before_wake = len(cec.calls)
    worker.apply_operating(True)
    worker._tick()
    assert worker.status.physical == State.ON
    assert cec.calls[before_wake:] == ["on"]
    assert not ddc.calls and not signal.calls


def test_fatal_join_and_precancelled_start(rig, monkeypatch):
    worker, (cec, _, _), _ = rig
    entered, release = Event(), Event()

    def block(method, cancelled):
        entered.set()
        release.wait(2)

    cec.hook = block
    monkeypatch.setattr(panel, "JOIN_SECONDS", 0.01)
    worker.start()
    try:
        assert entered.wait(2)
        with pytest.raises(RuntimeError, match="shutdown_timeout"):
            worker.join()
        assert worker.stop_event.is_set()
    finally:
        release.set()
        worker.thread.join(2)
    assert worker.status.state == "error"


def test_shutdown_interrupts_wake_delay(rig):
    worker, (cec, _, _), db = rig
    set_display_power_settings(db, "cec", 30, 1800)
    cec.state = State.OFF
    pending = worker.apply_operating(True)
    awake = Event()

    def notify(method, cancelled):
        if method == "on":
            awake.set()

    cec.hook = notify
    worker.start()
    assert awake.wait(2)
    worker.join()
    assert pending.result() == Outcome.STOPPED
    assert cec.calls.count("on") == 1


def test_unavailable_uncommanded_backend_can_be_explicitly_replaced(rig):
    worker, (cec, _, signal), db = rig
    set_display_power_settings(db, "cec", 0, 1800)
    cec.failure = Status.UNAVAILABLE
    worker._tick()
    set_display_power_settings(db, "signal", 0, 1800)
    worker._tick()
    assert worker.status.active_backend == Kind.SIGNAL
    assert signal.calls == ["probe"]


def test_cec_route_first_available_after_sleep_does_not_force_wake(rig):
    worker, (cec, _, _), db = rig
    set_display_power_settings(db, "cec", 5, 1800)
    cec.failure = Status.UNAVAILABLE
    worker.apply_operating(False)
    worker._tick()
    cec.failure = None
    wake = worker.apply_operating(True)
    worker._tick()
    assert wake.result(timeout=0) == Outcome.READY
    assert cec.calls == ["probe", "observe"]


def test_wake_readback_cancelled_by_intent_keeps_handshake(rig):
    worker, (cec, _, _), db = rig
    set_display_power_settings(db, "cec", 5, 1800)
    now = [0.0]
    worker._clock = lambda: now[0]
    worker.apply_operating(False)
    worker._tick()
    worker.apply_operating(True)

    def interrupt(method, cancelled):
        if method == "on":
            worker.apply_operating(True)
            cec.hook = None
            assert cancelled()

    cec.hook = interrupt
    worker._tick()
    worker._tick()
    assert worker.status.reason == "wake_delay"
    now[0] = 5
    worker._tick()
    assert worker.status.state == "ready"
    assert cec.calls.count("on") == 1


def test_pass_deadline_degrades_without_switching_owners(rig):
    worker, (cec, ddc, signal), _ = rig
    now = [0.0]
    worker._clock = lambda: now[0]
    pending = worker.apply_operating(True)

    def timeout(method, cancelled):
        now[0] = 15
        assert cancelled()

    cec.hook = timeout
    worker._tick()
    assert pending.result() == Outcome.DEGRADED
    assert worker.status.reason == Reason.TIMEOUT
    assert not ddc.calls and not signal.calls


def test_precancelled_start_has_no_backend_calls(rig):
    worker, backends, _ = rig
    worker.stop_event.set()
    worker.start()
    worker.join()
    assert all(not backend.calls for backend in backends)
    assert worker.apply_operating(True).result() == Outcome.STOPPED


def test_auto_can_skip_newly_definitive_unavailability_before_any_command(rig):
    worker, (cec, ddc, signal), _ = rig
    cec.failure = Status.DEGRADED
    worker._tick()
    assert not ddc.calls
    cec.failure = Status.UNAVAILABLE
    worker._tick()
    assert worker.status.active_backend == Kind.DDC
    assert all(call in {"probe", "observe"} for call in cec.calls)
    assert not signal.calls


def test_signal_sleep_gate_survives_interrupted_off_and_uncertain_wake(rig):
    worker, (cec, ddc, signal), db = rig
    set_display_power_settings(db, "signal", 0, 1800)
    worker._tick()
    assert not worker.intentional_signal_sleep
    worker.apply_operating(False)
    assert worker.intentional_signal_sleep

    def interrupt(method, cancelled):
        if method == "off":
            worker.apply_operating(True)

    signal.hook = interrupt
    worker._tick()
    # The off call superseded its own readback. Neither the old ON nor the
    # superseded OFF can be published, and uncertain ownership still holds.
    assert worker.status.signal == State.UNKNOWN and worker.status.evidence == "none"
    assert worker.intentional_signal_sleep
    signal.failure = Status.DEGRADED
    set_display_power_settings(db, "ddc", 0, 1800)
    worker._tick()
    assert worker.intentional_signal_sleep and not ddc.calls
    signal.failure = None
    signal.hook = None
    worker._tick()
    assert not worker.intentional_signal_sleep
    assert not cec.calls and not ddc.calls
    before = list(signal.calls)
    worker.stop_event.set()
    worker._tick()
    assert signal.calls == before


def test_cancelled_first_signal_probe_keeps_sleep_handoff(rig):
    worker, (_, ddc, signal), db = rig
    set_display_power_settings(db, "signal", 30, 1800)
    now = [0.0]
    worker._clock = lambda: now[0]
    signal.state = State.OFF
    sleep = worker.apply_operating(False)
    wake = []

    def interrupt(method, cancelled):
        assert method == "probe"
        set_display_power_settings(db, "ddc", 30, 1800)
        wake.append(worker.apply_operating(True))
        assert cancelled()

    signal.hook, signal.failure = interrupt, Status.CANCELLED
    worker._tick()
    assert sleep.result(0) == Outcome.SUPERSEDED
    assert not wake[0].done() and worker.intentional_signal_sleep
    signal.hook = signal.failure = None
    worker._tick()
    assert signal.calls == ["probe", "observe", "on"]
    assert worker.status.reason == "wake_delay" and not ddc.calls
    now[0] = 30
    worker._tick()
    assert wake[0].result(0) == Outcome.READY
    worker._tick()
    assert worker.status.active_backend == Kind.DDC


def test_signal_off_observed_during_backend_change_requires_wake(rig):
    worker, (_, ddc, signal), db = rig
    now = [0.0]
    worker._clock = lambda: now[0]
    set_display_power_settings(db, "signal", 30, 1800)
    worker._tick()
    assert worker.status.state == "ready" and signal.calls == ["probe"]

    signal.state = State.OFF
    set_display_power_settings(db, "ddc", 30, 1800)
    worker._tick()
    assert worker.status.active_backend == Kind.SIGNAL
    assert worker.intentional_signal_sleep and worker.status.reason == "wake_delay"
    assert signal.calls == ["probe", "observe", "on"] and not ddc.calls

    now[0] = 30
    worker._tick()
    assert worker.status.state == "ready" and not ddc.calls
    worker._tick()
    assert worker.status.active_backend == Kind.DDC and ddc.calls == ["probe"]


@pytest.mark.parametrize("rig", [True], indirect=True, ids=["joined"])
@pytest.mark.parametrize("blocker", ["sleep", "superseded", "stop", "cleanup"])
def test_missing_startup_signal_does_not_replace_over_intent_or_cleanup(rig, blocker):
    worker, (_, ddc, signal), db = rig
    set_display_power_settings(db, "signal", 30, 1800)
    signal.failure = Status.UNAVAILABLE
    worker.apply_operating(True)
    worker._tick()
    assert worker.intentional_signal_sleep and signal.calls == ["probe"]
    set_display_power_settings(db, "ddc", 30, 1800)

    if blocker == "sleep":
        worker.apply_operating(False)
    elif blocker == "superseded":
        signal.hook = lambda *_: worker.apply_operating(True)
    elif blocker == "stop":
        signal.hook = lambda *_: worker.stop_event.set()
    elif blocker == "cleanup":
        signal.failure = Status.CLEANUP_FAILED

    worker._tick()
    assert signal.calls == ["probe", "observe"] and not ddc.calls
    assert (
        worker.status.active_backend == Kind.SIGNAL and worker.intentional_signal_sleep
    )
    assert worker.stop_event.is_set() == (blocker in {"stop", "cleanup"})
    assert (worker.failure == "cleanup_failed") == (blocker == "cleanup")


def test_superseded_signal_to_ddc_replacement_has_no_stale_evidence(rig):
    worker, (_, ddc, _), db = rig
    set_display_power_settings(db, "signal", 0, 1800)
    worker._tick()
    assert worker.status.state == "ready" and worker.status.signal == State.ON
    set_display_power_settings(db, "ddc", 0, 1800)
    ddc.state = State.OFF

    def interrupt(method, cancelled):
        if method == "on":
            pending = worker.status
            assert pending.active_backend == Kind.DDC and pending.state == "starting"
            assert pending.signal == pending.physical == State.UNKNOWN
            assert pending.evidence == "none"
            worker.apply_operating(False)
            assert cancelled()

    ddc.hook = interrupt
    worker._tick()
    assert worker.status.state == "starting"
    assert worker.status.evidence == "none"  # The cancelled ON result cannot publish.
    worker._tick()
    assert worker.status.active_backend == Kind.DDC and worker.status.state == "ready"
    assert worker.status.operating_active is False
    assert worker.status.physical == State.OFF and worker.status.signal == State.UNKNOWN
