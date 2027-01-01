"""Exercise the schedule join with the real host, playback and panel owners."""

from datetime import UTC, datetime, timedelta
from queue import Queue
from threading import Event, Thread

import pytest
from test_graphics_output import display as display
from test_output_monitor import joined_signal as joined_signal
from test_output_monitor import signal_output as signal_output
from test_panel_coordinator import Backend
from test_power_backends import CEC_ACK, CEC_INFO, cec_reply
from test_runtime_playback import _web_scenes, wait_for
from test_runtime_playback import configured as configured
from test_runtime_playback import endpoints as endpoints
from test_runtime_playback import managed_configuration as managed_configuration

from postcardscene import panel_client, playback_client
from postcardscene.graphics.chromium import BrowserContext, ChromiumError, Failure
from postcardscene.operating_schedule import (
    WeeklyWindow,
    get_operating_schedule,
    replace_operating_schedule,
    set_temporary_override,
)
from postcardscene.power import Kind, PowerResult, Reason, State, Status
from postcardscene.power._types import PowerError
from postcardscene.runtime import Lifecycle, RuntimeHost, operating_target
from postcardscene.runtime.panel_control import PanelControl
from postcardscene.runtime.presentation import Outcome, PresentationError
from postcardscene.settings import set_display_power_settings, set_timezone


@pytest.fixture
def scheduled_host(
    catalog, managed_configuration, endpoints, tmp_path, monkeypatch, request
):
    database, _, _, policy = catalog
    from postcardscene.graphics.output import DisplayStatus

    monkeypatch.setattr(
        "postcardscene.runtime.output.reconcile_display",
        lambda *a, **kw: DisplayStatus(True, "ready", "ready"),
    )
    _, ready = managed_configuration
    ready.set()
    _web_scenes(database, 1)
    signal = Backend(Kind.SIGNAL, State.OFF)
    monkeypatch.setattr("postcardscene.runtime.SignalBackend", lambda *a, **k: signal)
    monkeypatch.setattr(
        "postcardscene.runtime.PanelControl",
        lambda panel, stop: PanelControl(panel, stop, tmp_path / "panel.sock"),
    )
    mode = getattr(request, "param", "signal")
    config = {"PLAYBACK_LAUNCH": "managed", "PANEL_POWER_RUNTIME_ENABLED": True}
    if mode == "signal_cec":
        config.update(CEC_PROVISION_PLAYBACK=True, DISPLAY_CONNECTOR="HDMI-A-2")
    set_display_power_settings(database, mode, 0, 1800)
    host = RuntimeHost(
        database,
        policy,
        config,
    )
    if mode == "signal_cec":

        def run(args, env, cancelled, *, program):
            if args[2] == "wake":
                assert signal.state == State.ON
                signal.calls.append("wake")
            return {
                "claim": b"managed-cec ready\n",
                "check": b"managed-cec ready\n",
                "info": b"route cec7:5:56:12288:4\n" + CEC_INFO,
                "wake": CEC_ACK,
                "status": cec_reply(0),
            }[args[2]]

        monkeypatch.setattr(host.panel_coordinator._provisioning._command, "run", run)
    # Keep WAL open without a transaction. These tests exercise owner ordering,
    # while the schedule worker tests cover contention during connection setup.
    with database.engine.connect():
        yield host, signal


def test_unreadable_startup_schedule_holds_media_and_panel(
    scheduled_host, endpoints, monkeypatch
):
    host, signal = scheduled_host
    worker, panel = host.schedule_worker, host.panel_coordinator
    replace_operating_schedule(worker.database, False, ())  # Active once readable.
    schedule_checked, panel_checked, readable = Event(), Event(), Event()

    def read_schedule(database, **options):
        if not readable.is_set():
            raise OSError("schedule unavailable")
        return get_operating_schedule(database, **options)

    def schedule_wait(seconds):
        if schedule_checked.is_set():
            host.stop_event.wait(seconds)
        else:
            schedule_checked.set()
            wait_for(lambda: readable.is_set() or host.stop_event.is_set())

    # Observe the end of a real panel pass, not just its default status.
    panel_wait = panel._wait

    def wait_after_panel_pass(deadline):
        panel_checked.set()
        panel_wait(deadline)

    monkeypatch.setattr(
        "postcardscene.runtime.schedule.get_operating_schedule", read_schedule
    )
    monkeypatch.setattr(worker, "_wait", schedule_wait)
    monkeypatch.setattr(panel, "_wait", wait_after_panel_pass)
    owner = Thread(target=host.run)
    owner.start()
    try:
        assert schedule_checked.wait(3) and panel_checked.wait(3)
        assert (
            worker.status.state == "degraded" and worker.status.desired_active is None
        )
        assert panel.status.operating_active is None and not signal.calls
        assert host.playback_worker.status.output_suppressed
        assert host.playback_worker.submit("next").result(2) == Outcome.UNAVAILABLE
        assert all(action == "stop" for _, action in endpoints.calls)
        readable.set()
        wait_for(lambda: host.playback_worker.status.state == "playing")
        assert panel.status.operating_active is True and panel.status.state == "ready"
    finally:
        host.request_shutdown()
        owner.join(8)
    assert not owner.is_alive() and host.status.state == Lifecycle.STOPPED


@pytest.mark.parametrize("scheduled_host", ["signal", "signal_cec"], indirect=True)
def test_live_schedule_converges_through_pause_overrides_and_clock_corrections(
    scheduled_host, endpoints, monkeypatch
):
    host, signal = scheduled_host
    worker = host.schedule_worker
    panel = host.panel_coordinator
    playback = host.playback_worker
    db = worker.database
    monkeypatch.setattr(
        playback_client,
        "SOCKET_PATH",
        host.panel_control.path.with_name("playback.sock"),
    )
    overlay_states = []
    monkeypatch.setattr(
        host.controls.overlay, "update", lambda state, **_: overlay_states.append(state)
    )
    combined = panel._provisioning is not None
    set_display_power_settings(db, "signal_cec" if combined else "signal", 1, 1800)
    set_timezone(db, "UTC")
    replace_operating_schedule(db, True, (WeeklyWindow(0, 600, 660),))
    start = datetime(2026, 1, 5, 9, 59, tzinfo=UTC)
    now, panel_now = [start], [0.0]
    reevaluate = Event()
    passes = Queue()

    def schedule_wait(seconds):
        passes.put((worker.status.applied_active, seconds))
        wait_for(lambda: reevaluate.is_set() or host.stop_event.is_set())
        reevaluate.clear()

    def tick(expected, *, wake=False):
        reevaluate.set()
        if wake:
            wait_for(lambda: panel.status.reason == "wake_delay")
            assert playback.status.output_suppressed
            panel_now[0] += 1
            panel._changed.set()
        applied, seconds = passes.get(timeout=3)
        assert applied is expected and 0 < seconds <= 15

    monkeypatch.setattr(panel, "_clock", lambda: panel_now[0])
    monkeypatch.setattr(worker, "_clock", lambda: now[0])
    monkeypatch.setattr(worker, "_wait", schedule_wait)
    owner = Thread(target=host.run)
    owner.start()
    try:
        assert passes.get(timeout=3)[0] is False
        wait_for(lambda: host.status.state == Lifecycle.RUNNING)
        assert playback_client.read_status().code == "sleep"
        assert (
            panel.status.physical == State.UNKNOWN and panel.status.signal == State.OFF
        )

        set_temporary_override(db, True, 2, now=start)
        tick(True, wake=True)
        wait_for(lambda: playback.status.state == "playing")
        observed = playback_client.read_status()
        assert observed.code == "playing" and observed.instance
        wait_for(lambda: host.controls.status.available)
        wait_for(lambda: host.controls._painted_scope is not None)
        endpoints.actions.put("toggle_pause")
        wait_for(lambda: playback.status.paused and overlay_states[-1].visible)
        paused = playback_client.read_status()
        assert paused.code == "paused" and paused.instance == observed.instance
        web = endpoints.browsers[BrowserContext.UNTRUSTED_WEB]
        signal.hook = lambda method, _: (
            pytest.fail("panel slept before presentation retirement")
            if method == "off"
            and (web.url or (combined and overlay_states[-1].enabled))
            else None
        )

        now[0] = start + timedelta(days=70, hours=2)
        tick(None)
        assert worker.status.deferred and playback.status.paused
        deferred = playback_client.read_status()
        assert (deferred.desired, deferred.applied, deferred.phase, deferred.code) == (
            "sleep",
            "presentation",
            "deferred",
            "paused",
        )
        playback.setup.last_input -= 901
        tick(False)
        wait_for(lambda: not overlay_states[-1].enabled)
        assert not overlay_states[-1].visible and playback.status.paused
        sleeping = playback_client.read_status()
        assert sleeping.code == "sleep" and sleeping.instance is None
        assert playback.submit("resume").result(2) == Outcome.UNAVAILABLE
        assert get_operating_schedule(db).override_active is None
        now[0] = start
        tick(False)  # The backward jump must not resurrect the expired override.
        set_timezone(db, "Europe/Berlin")
        tick(True, wake=True)
        wait_for(lambda: playback.status.state == "paused")
        assert web.url == "https://example.test/0"
        set_temporary_override(db, False, 2, now=start)
        tick(False)
        transitions = [c for c in signal.calls if c in {"on", "off"}]
        assert transitions == ["on", "off", "on", "off"]
        assert signal.calls.count("wake") == (2 if combined else 0)
    finally:
        host.request_shutdown()
        owner.join(8)
    assert not owner.is_alive() and host.status.state == Lifecycle.STOPPED
    assert playback_client.read_status().code == "missing"


@pytest.mark.parametrize(
    "ddc_ready,mode", [(True, "signal"), (False, "signal"), (False, "signal_cec")]
)
def test_joined_active_startup_replaces_missing_signal(
    joined_signal, monkeypatch, ddc_ready, mode
):
    host, db, now, _, (_, enabled, _, commands) = joined_signal
    panel, monitor = host.panel_coordinator, host.output_monitor
    worker, playback = host.schedule_worker, host.playback_worker
    enabled[0] = True
    replace_operating_schedule(db, False, ())
    set_display_power_settings(db, mode, 30, 1800)
    signal_queries, ddc_calls = [], []

    def missing_tool(args, environment, cancelled):
        assert not args  # Signal never attempts a power command.
        signal_queries.append(args)
        raise PowerError(Reason.TOOL_MISSING)

    def probe_ddc(cancelled):
        ddc_calls.append("probe")
        assert playback.status.output_suppressed
        return (
            physical_on
            if ddc_ready
            else PowerResult(Kind.DDC, Status.DEGRADED, Reason.TIMEOUT)
        )

    physical_on = PowerResult(
        Kind.DDC, Status.PHYSICAL, Reason.CONFIRMED, physical=State.ON
    )
    monkeypatch.setattr(panel._backends[2]._command, "run", missing_tool)
    monkeypatch.setattr(panel._backends[1], "probe", probe_ddc)
    monkeypatch.setattr(panel._backends[1], "observe", lambda _: physical_on)
    worker._tick(lambda: 15)
    assert panel.status.active_backend == mode
    assert panel.status.reason == Reason.TOOL_MISSING and len(signal_queries) == 1
    assert panel.status.operating_active is True
    assert panel.status.signal == State.UNKNOWN and not panel.status.signal_sleep_owned
    assert monitor.reconcile() is None and playback.status.output_suppressed

    set_display_power_settings(db, "ddc", 30, 1800)
    now[0] = 15
    worker._tick(lambda: 15)
    assert panel.status.configured_backend == "ddc" and ddc_calls == ["probe"]
    assert panel.status.active_backend == Kind.DDC
    if not ddc_ready:
        assert panel.status.state == "degraded" and panel.status.evidence == "none"
        assert (
            worker.status.applied_active is None and playback.status.output_suppressed
        )
        now[0] = 30
        worker._tick(lambda: 15)
    assert panel.status.state == "ready" and panel.status.physical == State.ON
    assert (
        worker.status.applied_active is True and not playback.status.output_suppressed
    )
    wait_for(lambda: playback.status.state == "playing")
    assert not panel.intentional_signal_sleep and not commands


def test_joined_schedule_waits_through_signal_wake_delay(
    catalog,
    managed_configuration,
    endpoints,
    signal_output,
    tmp_path,
    monkeypatch,
    request,
):
    db, _, _, policy = catalog
    managed_configuration[1].set()
    _web_scenes(db, 1)
    set_display_power_settings(db, "signal", 30, 1800)
    replace_operating_schedule(db, True, ())
    # Keep WAL open without a transaction so this wake test does not race
    # the startup panel read to initialize WAL on the first nowait pass.
    request.addfinalizer(db.engine.connect().close)
    host = RuntimeHost(
        db, policy, {"PLAYBACK_LAUNCH": "managed", "PANEL_POWER_RUNTIME_ENABLED": True}
    )
    panel, monitor, server = (
        host.panel_coordinator,
        host.output_monitor,
        host.panel_control,
    )
    worker, playback = host.schedule_worker, host.playback_worker
    server.path = tmp_path / "panel.sock"
    monkeypatch.setattr(panel_client, "SOCKET_PATH", str(server.path))
    wlopm, enabled, _, commands = signal_output
    now, wall = [0.0], datetime(2026, 9, 7, tzinfo=UTC)
    panel._clock, worker._clock = lambda: now[0], lambda: wall
    reevaluate, pass_done, observing, finish = (Event() for _ in range(4))
    delay_started, delay_checked = Event(), Event()
    panel_wait = panel._wait

    def schedule_wait(seconds):
        pass_done.set()
        wait_for(lambda: reevaluate.is_set() or host.stop_event.is_set())
        reevaluate.clear()

    def wait_after_panel_pass(deadline):
        if now[0] == 5 and panel.status.reason == "wake_delay":
            delay_started.set()
        if now[0] == 34.99:
            delay_checked.set()
        panel_wait(deadline)

    def blocked_observation(args, environment, cancelled):
        # A final Sleep poll can still run after the test advances the clock.
        if (
            not args
            and panel.status.operating_active is True
            and not cancelled()
            and not observing.is_set()
        ):
            observing.set()
            assert finish.wait(4)
        return wlopm(args, environment, cancelled)

    monkeypatch.setattr(worker, "_wait", schedule_wait)
    monkeypatch.setattr(panel, "_wait", wait_after_panel_pass)
    monkeypatch.setattr(panel._backends[2]._command, "run", blocked_observation)
    owner = Thread(target=host.run)
    owner.start()
    try:
        assert pass_done.wait(4) and worker.status.applied_active is False
        pass_done.clear()
        now[0] = 5
        set_temporary_override(db, True, 2, now=wall)
        reevaluate.set()
        assert observing.wait(4)
        pending = panel_client.read_status().status
        assert pending["desired_active"] is True and pending["signal"] == "off"
        assert pending["intentional_signal_sleep"] and not enabled[0] and not commands
        assert worker.status.applied_active is False
        assert playback.status.output_suppressed and pending["state"] == "starting"
        wait_for(lambda: monitor.status.state == "suspended")

        finish.set()
        assert delay_started.wait(4)
        assert panel.status.signal == State.ON and commands == [("wlopm", "--on")]
        now[0] = 34.99
        panel._changed.set()
        assert delay_checked.wait(4)
        assert panel.status.state == "starting" and panel.intentional_signal_sleep
        assert playback.status.output_suppressed and monitor.reconcile() is None
        now[0] = 35
        panel._changed.set()
        wait_for(lambda: panel.status.state == "ready")
        pass_done.clear()
        reevaluate.set()
        assert pass_done.wait(4) and worker.status.applied_active is True
        wait_for(lambda: playback.status.state == "playing")
        wait_for(lambda: monitor.status.state == "running")
        assert not panel.intentional_signal_sleep
        assert commands == [("wlopm", "--on")]
    finally:
        finish.set()
        host.request_shutdown()
        owner.join(8)
    assert not owner.is_alive() and host.status.state == Lifecycle.STOPPED


def test_shutdown_joins_schedule_before_playback_without_releasing_pending_wake(
    scheduled_host, endpoints, monkeypatch
):
    host, signal = scheduled_host
    worker, panel, playback = (
        host.schedule_worker,
        host.panel_coordinator,
        host.playback_worker,
    )
    set_display_power_settings(worker.database, "signal", 30, 1800)
    assert (
        worker.stop_event is playback.stop_event is panel.stop_event is host.stop_event
    )
    panel_pass, allow_first_read = Event(), Event()
    original_wait = panel._wait
    run_pass = worker._tick

    def wait_for_panel(deadline):
        panel_pass.set()
        original_wait(deadline)

    def wait_before_read(remaining):
        assert allow_first_read.wait(3)
        run_pass(remaining)

    monkeypatch.setattr(panel, "_wait", wait_for_panel)
    monkeypatch.setattr(worker, "_tick", wait_before_read)
    joins = []
    for component in (worker, playback, host.controls, panel):
        join = component.join

        def record(join=join, component=component):
            joins.append(component.thread.name)
            join()

        monkeypatch.setattr(component, "join", record)
    owner = Thread(target=host.run)
    owner.start()
    try:
        assert panel_pass.wait(2)
        assert not signal.calls
        assert panel.status.operating_active is None
        wait_for(lambda: playback.status.output_suppressed)
        allow_first_read.set()
        wait_for(lambda: panel.status.reason == "wake_delay")
        assert playback.status.output_suppressed and signal.state == State.ON
    finally:
        allow_first_read.set()
        host.request_shutdown()
        owner.join(8)
    assert joins == ["schedule", "playback", "playback-controls", "panel-power"]
    assert host.status.state == Lifecycle.STOPPED
    assert playback.status.output_suppressed and not any(
        b.url for b in endpoints.browsers.values()
    )
    assert not any(
        c.thread.is_alive() for c in (worker, panel, playback, host.controls)
    )


def test_schedule_retirement_loss_is_fatal_before_panel_sleep(
    scheduled_host, endpoints
):
    host, signal = scheduled_host
    worker, playback = host.schedule_worker, host.playback_worker

    def fail():
        raise ChromiumError(Failure.CLEANUP_FAILED)

    def change_schedule(_):
        wait_for(lambda: playback.status.state == "playing")
        endpoints.browsers[BrowserContext.UNTRUSTED_WEB].on_stop = fail
        replace_operating_schedule(worker.database, True, ())

    worker._wait = change_schedule
    with pytest.raises(RuntimeError, match="Schedule worker failed: cleanup_failed"):
        host.run()
    assert host.status.state == Lifecycle.ERROR
    assert playback.failure == worker.failure == "cleanup_failed"
    assert "off" not in signal.calls
    assert not host.catalog_worker.thread.is_alive()


def test_sleep_acknowledges_retirement_after_mailbox_delay(
    scheduled_host, endpoints, monkeypatch
):
    host, signal = scheduled_host
    _web_scenes(host.schedule_worker.database, 2)
    playback, panel, worker = (
        host.playback_worker,
        host.panel_coordinator,
        host.schedule_worker,
    )
    web = endpoints.browsers[BrowserContext.UNTRUSTED_WEB]
    signal.state = State.ON
    now = [0.0]
    blank, unblock_blank, retiring, unblock_retirement = (Event() for _ in range(4))
    panel_waiting = Event()
    original_wait = panel._wait

    def wait_for_intent(deadline):
        panel_waiting.set()
        original_wait(deadline)

    monkeypatch.setattr(panel, "_wait", wait_for_intent)

    original_show = playback._machine.presenter.show

    def blocked_show(step, *, cancelled, **kwargs):
        blank.set()
        assert unblock_blank.wait(3)
        if cancelled():
            raise PresentationError(Outcome.CANCELLED, retained=True)
        return original_show(step, cancelled=cancelled, **kwargs)

    def retire():
        retiring.set()
        assert unblock_retirement.wait(3)

    submit = playback.set_output_suppressed

    def suppression(value, **kwargs):
        future = submit(value, **kwargs)
        result = future.result

        def wait(timeout=None):
            if future.done() or timeout is None:
                return result(timeout)
            now[0] += timeout
            if now[0] >= 3.25 and not unblock_blank.is_set():
                unblock_blank.set()
                assert retiring.wait(2)
            assert "off" not in signal.calls
            if now[0] >= 4.30:
                unblock_retirement.set()
                return result(2)
            raise TimeoutError

        future.result = wait
        return future

    from postcardscene.graphics.output import DisplayStatus
    from postcardscene.runtime.output import OutputMonitorStatus

    host.output_monitor.status = OutputMonitorStatus(
        "running", "running", DisplayStatus(True, "ready", "ready")
    )
    playback.start(initially_suppressed=True)
    panel.start()
    try:
        # Finish the panel's startup settings read before the one nowait pass.
        assert panel_waiting.wait(3)
        worker._tick(lambda: 15)
        assert worker.status.applied_active is True
        wait_for(lambda: playback.status.state == "playing")
        monkeypatch.setattr(operating_target, "monotonic", lambda: now[0])
        monkeypatch.setattr(playback._machine.presenter, "show", blocked_show)
        monkeypatch.setattr(playback, "set_output_suppressed", suppression)
        web.on_stop = retire
        playback.submit("next")
        assert blank.wait(2)
        replace_operating_schedule(worker.database, True, ())
        worker._tick(lambda: 15 - now[0])
        assert worker.failure is None and not host.stop_event.is_set()
        assert worker.status.applied_active is False
        assert playback.status.output_suppressed and signal.state == State.OFF
    finally:
        unblock_blank.set()
        unblock_retirement.set()
        playback.join()
        panel.join()


@pytest.mark.parametrize("mode", ["presentation", "screensaver"])
@pytest.mark.parametrize("loss", ["sleep", "output"])
def test_deferred_publication_without_administration(
    scheduled_host, endpoints, monkeypatch, mode, loss
):
    from types import SimpleNamespace

    from postcardscene.graphics.chromium import LaunchPending

    host, _ = scheduled_host
    assert host.local_setup is None
    worker = host.schedule_worker
    set_temporary_override(worker.database, mode, 1)
    player = host.playback_worker
    presenter = player._machine.presenter
    target = "show" if mode == "presentation" else "show_saver"
    original = getattr(presenter, target)
    deferred, cancelled = Event(), Event()
    browser = SimpleNamespace(cleanup_active=True, cancel_pending=cancelled.set)

    def prepare(*args, **kwargs):
        if not deferred.is_set():
            deferred.set()
            raise LaunchPending(browser)
        return original(*args, **kwargs)

    monkeypatch.setattr(presenter, target, prepare)
    owner = Thread(target=host.run)
    owner.start()
    try:
        assert deferred.wait(4)
        if loss == "sleep":
            set_temporary_override(worker.database, "sleep", 1)
        else:
            monkeypatch.setattr(
                "postcardscene.runtime.output.reconcile_display", lambda *a, **kw: None
            )
            host.output_monitor.invalidate_peer()
        browser.cleanup_active = False
        assert cancelled.wait(2)
        assert not player._machine.planner.history
        assert all(action in ("blank", "stop") for _, action in endpoints.calls)
    finally:
        host.request_shutdown()
        owner.join(8)
    assert host.status.state == Lifecycle.STOPPED
