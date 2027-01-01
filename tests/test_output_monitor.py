"""Runtime lifecycle and controlled signal/output mutation interleavings."""

import json
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from threading import Event, Thread
from types import SimpleNamespace

import pytest
from test_graphics_output import connector
from test_graphics_output import display as display
from test_graphics_output import output as display_output
from test_runtime_playback import _web_scenes, wait_for
from test_runtime_playback import configured as configured
from test_runtime_playback import endpoints as endpoints
from test_runtime_playback import managed_configuration as managed_configuration

from postcardscene.graphics import WaylandSession, output_probe
from postcardscene.graphics import output as output_policy
from postcardscene.graphics.chromium import BrowserContext
from postcardscene.graphics.mutation import DisplayMutationGuard
from postcardscene.graphics.output import DisplayStatus
from postcardscene.operating_schedule import (
    replace_operating_schedule,
    set_temporary_override,
)
from postcardscene.power import Kind, PowerResult, Reason, SignalBackend, State, Status
from postcardscene.power._types import PowerError
from postcardscene.runtime import Lifecycle, RuntimeHost, operating_target, output
from postcardscene.runtime.panel import Outcome as PanelOutcome
from postcardscene.settings import set_display_power_settings


def test_configured_host_shares_one_session_guard_and_selector(catalog):
    host = RuntimeHost(
        catalog[0],
        catalog[3],
        {
            "PANEL_POWER_RUNTIME_ENABLED": True,
            "DISPLAY_CONNECTOR": "HDMI-A-2",
        },
    )
    monitor = host.output_monitor
    signal = host.panel_coordinator._backends[2]
    assert isinstance(monitor.session, WaylandSession)
    assert signal._session is monitor.session
    assert signal.mutation_guard is monitor.mutation_guard
    assert signal._connector_override == monitor.connector_override == "HDMI-A-2"
    assert monitor.stop_event is host.stop_event
    assert monitor.panel_coordinator is host.panel_coordinator
    assert all(
        not hasattr(b, "mutation_guard") for b in host.panel_coordinator._backends[:2]
    )
    assert RuntimeHost().output_monitor is None
    assert RuntimeHost().display_status is None


@pytest.fixture
def signal_output(display, monkeypatch):
    root, _, _ = display
    connector(root)
    enabled, failed_reads, commands = [False], [0], []

    def wlopm(args, environment, cancelled):
        if args:
            commands.append(("wlopm", args[0]))
            enabled[0] = args[0] == "--on"
        elif failed_reads[0]:
            failed_reads[0] -= 1
            raise PowerError(Reason.TIMEOUT)
        state = "on" if enabled[0] else "off"
        return (
            f"HDMI-A-1 {state}\n"
            '[1.000] wl_output@7.name("HDMI-A-1")\n'
            "[1.000] -> zwlr_output_power_manager_v1@8.get_output_power("
            "new id zwlr_output_power_v1@9, wl_output@7)\n"
            f"[1.000] zwlr_output_power_v1@9.mode({int(enabled[0])})\n"
        ).encode()

    def wlr_randr(args, environment, stop_event=None):
        if args == ["--json"]:
            return json.dumps([dict(display_output(), enabled=enabled[0])]).encode()
        commands.append(("wlr-randr", "--on"))
        enabled[0] = True

    monkeypatch.setattr(output_probe, "run_command", wlr_randr)
    monkeypatch.setattr(output_policy, "run_command", wlr_randr)
    monkeypatch.setattr(output, "reconcile_display", output_policy.reconcile_display)
    return wlopm, enabled, failed_reads, commands


@pytest.mark.parametrize("sleep_origin", ["observed", "commanded", "unverified"])
def test_monitor_yields_signal_wake_until_panel_readiness(
    catalog, signal_output, monkeypatch, sleep_origin
):
    db, _, _, policy = catalog
    set_display_power_settings(db, "signal", 30, 1800)
    host = RuntimeHost(db, policy, {"PANEL_POWER_RUNTIME_ENABLED": True})
    panel, monitor = host.panel_coordinator, host.output_monitor
    wlopm, enabled, failed_reads, commands = signal_output
    enabled[0], now = sleep_origin == "commanded", [0.0]
    panel._clock = lambda: now[0]
    monkeypatch.setattr(panel._backends[2]._command, "run", wlopm)
    failed_reads[0] = int(sleep_origin == "unverified")
    sleep = panel.apply_operating(False)
    panel._tick()
    if sleep_origin == "unverified":
        assert sleep.result(0) == PanelOutcome.DEGRADED
        enabled[0] = True  # Even external ON must earn readiness after uncertainty.
    else:
        assert sleep.result(0) == PanelOutcome.READY and not enabled[0]

    wake = panel.apply_operating(True)
    # Give #63 the first mutation slot after the operating intent changes.
    early = monitor.reconcile()
    panel._tick()
    assert early is None and not wake.done()
    assert panel.status.reason == "wake_delay"
    now[0] = 15
    panel._tick()
    assert monitor.reconcile() is None and not wake.done()
    now[0] = 30
    panel._tick()
    assert wake.result(0) == PanelOutcome.READY
    assert monitor.reconcile().state == "ready"
    expected = {
        "observed": [("wlopm", "--on")],
        "commanded": [("wlopm", "--off"), ("wlopm", "--on")],
        "unverified": [],
    }
    assert commands == expected[sleep_origin]
    enabled[0] = False  # A later output change outside the panel-owned transition.
    assert monitor.reconcile().state == "ready"
    assert commands[-1] == ("wlr-randr", "--on")


@pytest.fixture
def joined_signal(
    catalog, managed_configuration, endpoints, signal_output, monkeypatch
):
    db, _, _, policy = catalog
    _, ready = managed_configuration
    ready.set()
    _web_scenes(db, 1)
    set_display_power_settings(db, "signal", 30, 1800)
    replace_operating_schedule(db, True, ())
    host = RuntimeHost(
        db, policy, {"PLAYBACK_LAUNCH": "managed", "PANEL_POWER_RUNTIME_ENABLED": True}
    )
    panel = host.panel_coordinator
    worker, playback = host.schedule_worker, host.playback_worker
    wlopm, *_ = signal_output
    monkeypatch.setattr(panel._backends[2]._command, "run", wlopm)
    now, wall = [0.0], datetime(2026, 9, 7, tzinfo=UTC)
    panel._clock, worker._clock = lambda: now[0], lambda: wall
    reserve = panel.reserve_operating

    def reconcile_intent(active):
        result, notify = reserve(active)

        def dispatch():
            notify()
            panel._tick()

        return result, dispatch

    monkeypatch.setattr(panel, "reserve_operating", reconcile_intent)
    monkeypatch.setattr(operating_target, "PANEL_WAIT_SECONDS", 0)
    from postcardscene.runtime.output import OutputMonitorStatus

    host.output_monitor.status = OutputMonitorStatus(
        "running", "running", DisplayStatus(True, "ready", "ready")
    )
    playback.start(initially_suppressed=True)
    yield host, db, now, wall, signal_output
    playback.join()


@pytest.mark.parametrize("replacement", [None, "cec", "ddc"])
def test_joined_signal_wake_retains_handoff_after_failed_sleep_and_wake_reads(
    joined_signal, monkeypatch, replacement
):
    host, db, now, wall, (_, enabled, failed_reads, commands) = joined_signal
    panel, monitor = host.panel_coordinator, host.output_monitor
    worker, playback = host.schedule_worker, host.playback_worker
    if replacement:
        backend = panel._backends[0 if replacement == "cec" else 1]
        physical_on = PowerResult(
            Kind(replacement), Status.PHYSICAL, Reason.CONFIRMED, physical=State.ON
        )
        monkeypatch.setattr(backend, "probe", lambda _: physical_on)
        monkeypatch.setattr(backend, "observe", lambda _: physical_on)
    failed_reads[0] = 2
    worker._tick(lambda: 15)
    assert panel.status.signal == State.UNKNOWN and monitor.reconcile() is None
    if replacement:
        set_display_power_settings(db, replacement, 30, 1800)
    set_temporary_override(db, True, 2, now=wall)
    worker._tick(lambda: 15)
    assert failed_reads[0] == 0 and not commands and not enabled[0]
    assert panel.status.active_backend == Kind.SIGNAL
    assert panel.status.state == "degraded" and playback.status.output_suppressed
    assert monitor.reconcile() is None

    worker._tick(lambda: 15)
    assert (panel.status.reason, commands, playback.status.output_suppressed) == (
        "wake_delay",
        [("wlopm", "--on")],
        True,
    )
    now[0] = 15
    failed_reads[0] = 2  # Lose both the observation and the retry's readback.
    panel._tick()
    assert panel.status.signal == State.UNKNOWN and monitor.reconcile() is None
    worker._tick(lambda: 15)  # Consume degraded result.
    worker._tick(lambda: 15)  # Reconfirm ON and restart the full delay.
    now[0] = 30
    panel._tick()
    worker._tick(lambda: 15)
    assert playback.status.output_suppressed and monitor.reconcile() is None
    now[0] = 45
    panel._tick()
    worker._tick(lambda: 15)
    wait_for(lambda: playback.status.state == "playing")
    assert monitor.reconcile().state == "ready"
    assert commands == [("wlopm", "--on")] * 2
    if replacement:
        panel._tick()
        assert panel.status.active_backend == Kind(replacement)
        assert panel.status.physical == State.ON
        enabled[0] = False
        set_display_power_settings(db, "signal", 30, 1800)
        panel._tick()
        assert panel.status.active_backend == Kind.SIGNAL
        assert panel.status.reason == "wake_delay"
        assert monitor.reconcile() is None
        now[0] = 75
        panel._tick()
        assert panel.status.state == "ready"
        assert monitor.reconcile().state == "ready"


def test_operating_supersession_does_not_inherit_lost_wake_interval(
    joined_signal, monkeypatch
):
    host, db, now, wall, (wlopm, _, _, commands) = joined_signal
    panel, monitor = host.panel_coordinator, host.output_monitor
    worker, playback = host.schedule_worker, host.playback_worker
    worker._tick(lambda: 15)
    set_temporary_override(db, True, 2, now=wall)
    worker._tick(lambda: 15)
    assert panel.status.reason == "wake_delay"
    superseding = []

    def interrupt(args, env, cancelled):
        if not args and not superseding:
            result, notify = type(panel).reserve_operating(panel, True)
            notify()
            superseding.append(result)
            assert cancelled()
            raise PowerError(Reason.TIMEOUT)
        return wlopm(args, env, cancelled)

    monkeypatch.setattr(panel._backends[2]._command, "run", interrupt)
    now[0] = 14
    panel._tick()
    assert not superseding[0].done()
    assert playback.status.output_suppressed and monitor.reconcile() is None
    now[0] = 15
    panel._tick()
    worker._tick(lambda: 15)  # Consume the superseded operating generation.
    worker._tick(lambda: 15)  # Submit operating Active again for this pass.
    assert superseding[0].result(0) == PanelOutcome.SUPERSEDED
    for now[0] in (30, 44.99):
        panel._tick()
        worker._tick(lambda: 15)
        assert panel.status.reason == "wake_delay"
        assert playback.status.output_suppressed and monitor.reconcile() is None
    now[0] = 45
    panel._tick()
    worker._tick(lambda: 15)
    wait_for(lambda: playback.status.state == "playing")
    assert monitor.reconcile().state == "ready"
    assert commands == [("wlopm", "--on")]


@pytest.mark.parametrize("invalidation", ["new-active", "sleep", "readback"])
def test_joined_wake_checks_panel_authority_in_playback_mailbox(
    joined_signal, endpoints, monkeypatch, invalidation
):
    host, db, now, wall, (_, enabled, failed_reads, commands) = joined_signal
    panel, monitor = host.panel_coordinator, host.output_monitor
    schedule, playback = host.schedule_worker, host.playback_worker
    in_mailbox, execute = Event(), Event()
    command = playback._machine.command

    def blocking_release(name, value, cancelled, **kwargs):
        if name == "set_output_suppressed" and value is False:
            in_mailbox.set()
            assert execute.wait(3)
        return command(name, value, cancelled, **kwargs)

    def evaluate():
        schedule._tick(lambda: 15)

    monkeypatch.setattr(playback._machine, "command", blocking_release)
    evaluate()
    assert schedule.status.applied_active is False and not enabled[0]
    set_temporary_override(db, True, 2, now=wall)
    evaluate()
    assert playback.status.output_suppressed and monitor.reconcile() is None
    now[0] = 30
    panel._tick()
    assert panel.status.state == "ready" and enabled[0]

    wake_pass = Thread(target=evaluate)
    wake_pass.start()
    try:
        assert in_mailbox.wait(3)
        if invalidation == "readback":
            failed_reads[0] = 1
            panel._tick()
            assert panel.status.reason == "wake_delay"
            assert monitor.reconcile() is None
        else:
            active = invalidation == "new-active"
            assert panel.apply_operating(active).result(0) == PanelOutcome.READY
            assert enabled[0] is active
            if not active:
                assert monitor.reconcile() is None
                assert commands == [("wlopm", "--on"), ("wlopm", "--off")]
    finally:
        execute.set()
        wake_pass.join(4)
    assert not wake_pass.is_alive()
    if schedule.status.applied_active is True:
        wait_for(lambda: playback.status.state == "playing")
    assert not any(
        context == BrowserContext.UNTRUSTED_WEB and str(value).startswith("https://")
        for context, value in endpoints.calls
    )
    assert schedule.status.applied_active is False
    assert playback.status.output_suppressed
    assert not host.stop_event.is_set()

    evaluate()
    if invalidation != "new-active":
        now[0] = 59.99
        panel._tick()
        evaluate()
        assert playback.status.output_suppressed and monitor.reconcile() is None
        now[0] = 60
        panel._tick()
        evaluate()
    assert schedule.status.applied_active is True
    wait_for(lambda: playback.status.state == "playing")
    assert (
        endpoints.browsers[BrowserContext.UNTRUSTED_WEB].url == "https://example.test/0"
    )
    assert monitor.reconcile().state == "ready"


def test_monitor_lifecycle_degradation_and_retained_snapshot(monkeypatch):
    host = RuntimeHost(config={"DISPLAY_CONNECTOR": "HDMI-A-2"})
    monitor = host.output_monitor
    panel = SimpleNamespace(intentional_signal_sleep=False)
    monitor.panel_coordinator = panel
    snapshot = DisplayStatus(True, "no_display", "no_display")
    calls = []

    def reconcile(session, **kwargs):
        assert session is monitor.session
        assert kwargs == {
            "connector_override": "HDMI-A-2",
            "stop_event": host.stop_event,
        }
        calls.append("reconcile")
        return snapshot

    waits = []

    def wait(timeout=None):
        # This is the actual #63 cadence. No display lock spans the wait.
        assert timeout == 1.0
        assert monitor.mutation_guard.acquire(lambda: False)
        monitor.mutation_guard.release()
        waits.append(timeout)
        if len(waits) == 1:
            assert host.display_status is snapshot
            assert not host.stop_event.is_set()
            panel.intentional_signal_sleep = True
        elif len(waits) == 2:
            assert host.output_monitor_status.state == "suspended"
            assert host.output_monitor_status.reason == "intentional_signal_sleep"
            assert host.display_status is snapshot
            panel.intentional_signal_sleep = False
        else:
            host.request_shutdown()
        return host.stop_event.is_set()

    monkeypatch.setattr(output, "reconcile_display", reconcile)
    monkeypatch.setattr(host.stop_event, "wait", wait)
    monitor.start()
    monitor.join()
    assert calls == ["reconcile", "reconcile"]
    assert monitor.status.state == "stopped"
    with pytest.raises(FrozenInstanceError):
        host.display_status.state = "ready"


@pytest.mark.parametrize("signal_first", [False, True])
def test_signal_and_monitor_serialize_and_recheck_after_acquire(
    monkeypatch, signal_first
):
    guard = DisplayMutationGuard()
    stop = Event()
    panel = SimpleNamespace(intentional_signal_sleep=False)
    monitor = output.OutputMonitor(object(), stop, guard, panel_coordinator=panel)
    backend = SignalBackend(object(), mutation_guard=guard)
    entered, release, waiting = Event(), Event(), Event()
    mutations = []

    def reconcile(*args, **kwargs):
        mutations.append("reconcile")
        entered.set()
        assert release.wait(2)
        return DisplayStatus(True, "ready", "ready")

    def signal_operation(requested, cancelled):
        if signal_first:
            entered.set()
            assert release.wait(2)
        mutations.append(requested)
        return requested

    monkeypatch.setattr(output, "reconcile_display", reconcile)
    monkeypatch.setattr(backend, "_operate_guarded", signal_operation)
    original_acquire = guard.acquire

    def acquire(cancelled):
        waiting.set()
        return original_acquire(cancelled)

    results = []
    first = Thread(
        target=(lambda: results.append(backend.request_off(stop.is_set)))
        if signal_first
        else monitor.reconcile
    )
    second = Thread(
        target=monitor.reconcile
        if signal_first
        else lambda: results.append(backend.request_off(stop.is_set))
    )
    try:
        first.start()
        assert entered.wait(2)
        monkeypatch.setattr(guard, "acquire", acquire)
        second.start()
        assert waiting.wait(2)
        # This changes AFTER the monitor began waiting when signal won.
        panel.intentional_signal_sleep = True
        release.set()
        first.join(2)
        second.join(2)
        assert not first.is_alive() and not second.is_alive()
        assert mutations == ([State.OFF] if signal_first else ["reconcile", State.OFF])
        assert results[0].signal == State.OFF
        # Wake readback alone does not authorize a waiting monitor to reconcile.
        backend.request_on(stop.is_set)
        assert monitor.reconcile() is None
        panel.intentional_signal_sleep = False
        assert monitor.reconcile().state == "ready"
    finally:
        stop.set()
        release.set()
        first.join(2)
        if second.ident is not None:
            second.join(2)


@pytest.mark.parametrize("operation", ["probe", "observe", "request_on", "request_off"])
def test_signal_guard_cancellation_issues_no_operation(monkeypatch, operation):
    guard = DisplayMutationGuard()
    backend = SignalBackend(object(), mutation_guard=guard)
    cancelled, waiting = Event(), Event()
    monkeypatch.setattr(
        backend, "_operate_guarded", lambda *a: pytest.fail("operation")
    )
    assert guard.acquire(lambda: False)
    results = []

    def predicate():
        waiting.set()
        return cancelled.is_set()

    thread = Thread(
        target=lambda: results.append(getattr(backend, operation)(predicate))
    )
    try:
        thread.start()
        assert waiting.wait(2)
        cancelled.set()
        thread.join(0.5)
        assert not thread.is_alive()
        assert results[0].status == "cancelled"
    finally:
        guard.release()
        thread.join(2)


def test_monitor_cancelled_while_waiting_does_not_reconcile(monkeypatch):
    host = RuntimeHost(config={})
    guard = host.output_monitor.mutation_guard
    monkeypatch.setattr(
        output, "reconcile_display", lambda *a, **kw: pytest.fail("reconcile")
    )
    assert guard.acquire(lambda: False)
    try:
        host.output_monitor.start()
        host.request_shutdown()
        host.output_monitor.join()
        assert host.output_monitor.status.state == "stopped"
    finally:
        guard.release()


def test_monitor_failure_propagates_and_other_workers_join(catalog, monkeypatch):
    host = RuntimeHost(catalog[0], catalog[3], {})

    def fail(*args, **kwargs):
        raise RuntimeError("private failure")

    monkeypatch.setattr(output, "reconcile_display", fail)
    with pytest.raises(RuntimeError, match="Output monitor failed"):
        host.run()
    assert host.stop_event.is_set()
    assert host.status.state == Lifecycle.ERROR
    assert host.output_monitor.status.reason == "worker_failed"
    assert not host.catalog_worker.thread.is_alive()


def test_startup_and_cleanup_order(catalog, monkeypatch):
    host = RuntimeHost(catalog[0], catalog[3], {"PANEL_POWER_RUNTIME_ENABLED": True})
    calls = []
    for name, component in [
        ("catalog", host.catalog_worker),
        ("control", host.panel_control),
        ("panel", host.panel_coordinator),
        ("output", host.output_monitor),
    ]:
        monkeypatch.setattr(component, "start", lambda name=name: calls.append(name))
        method = "stop" if name == "control" else "join"

        def cleanup(name=name):
            assert host.stop_event.is_set()
            calls.append("stop " + name)

        monkeypatch.setattr(component, method, cleanup)
    monkeypatch.setattr(host, "_wait_for_shutdown", host.request_shutdown)
    host.run()
    assert calls == [
        "catalog",
        "control",
        "panel",
        "output",
        "stop control",
        "stop output",
        "stop panel",
        "stop catalog",
    ]


def test_output_join_uncertainty_is_fatal_and_cleanup_continues(catalog, monkeypatch):
    host = RuntimeHost(catalog[0], catalog[3], {})
    monitor = host.output_monitor
    bounds = []
    monkeypatch.setattr(monitor.thread, "start", lambda: None)
    monkeypatch.setattr(monitor.thread, "join", bounds.append)
    monkeypatch.setattr(monitor.thread, "is_alive", lambda: True)
    monkeypatch.setattr(host, "_wait_for_shutdown", host.request_shutdown)
    with pytest.raises(RuntimeError, match="cleanup bound"):
        host.run()
    assert bounds == [5.0]
    assert host.status.state == Lifecycle.ERROR
    assert monitor.status.reason == "cleanup_failed"
    assert not host.catalog_worker.thread.is_alive()


@pytest.mark.parametrize("owner", ["monitor", "signal"])
def test_fatal_owner_stops_waiter_before_releasing_guard(monkeypatch, owner):
    from postcardscene.graphics.output_probe import ProbeCleanupError
    from postcardscene.power import Reason
    from postcardscene.power._types import PowerError

    stop = Event()
    guard = DisplayMutationGuard()
    monitor = output.OutputMonitor(object(), stop, guard)
    signal = SignalBackend(object(), mutation_guard=guard, stop_event=stop)
    original_release = guard.release
    releases = []

    def release():
        # At this exact handoff a competing waiter may start acquiring.
        releases.append(stop.is_set())
        original_release()

    monkeypatch.setattr(guard, "release", release)

    def fail_monitor(*args, **kwargs):
        raise ProbeCleanupError("Output tool cleanup failed.")

    def fail_signal(*args):
        raise PowerError(Reason.CLEANUP_FAILED, cleanup_failed=True)

    if owner == "monitor":
        monkeypatch.setattr(output, "reconcile_display", fail_monitor)
        with pytest.raises(ProbeCleanupError):
            monitor.reconcile()
        monkeypatch.setattr(
            signal, "_operate_guarded", lambda *a: pytest.fail("signal")
        )
        assert signal.probe(stop.is_set).status == "cancelled"
    else:
        monkeypatch.setattr(signal, "_operate_guarded", fail_signal)
        assert signal.probe(stop.is_set).cleanup_failed
        monkeypatch.setattr(
            output, "reconcile_display", lambda *a, **kw: pytest.fail("monitor")
        )
        assert monitor.reconcile() is None
    assert releases == [True]
