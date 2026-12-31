"""Drive the internal hold on the real host, schedule, SQLite and playback owner."""

from threading import Event, Thread, current_thread

import pytest
from test_runtime_schedule import (
    configured as configured,
)
from test_runtime_schedule import (
    endpoints as endpoints,
)
from test_runtime_schedule import (
    managed_configuration as managed_configuration,
)
from test_runtime_schedule import (
    scheduled_host as scheduled_host,
)
from test_runtime_schedule import (
    wait_for,
)

from postcardscene.graphics.chromium import BrowserContext, ChromiumError, Failure
from postcardscene.graphics.control_protocol import TrustedAction
from postcardscene.graphics.output import DisplayStatus
from postcardscene.operating_schedule import (
    replace_operating_schedule,
    set_temporary_override,
)
from postcardscene.runtime import Lifecycle
from postcardscene.runtime.local_setup import LocalSetup
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import set_active_sequence


class Administration:
    compositor_pid = None

    def __init__(self, web):
        self.web = web
        self.visit = None
        self.open = Event()
        self.closed = Event()
        self.launch = self.retiring = lambda: None
        self.failure = False

    def recover(self):
        pass

    def start(self, visit, cancelled):
        assert not self.web.url
        self.visit = visit
        self.launch()
        if self.failure or cancelled():
            raise ChromiumError(Failure.CANCELLED)

    def poll(self, cancelled):
        # Only the first poll proves that login cleared the publication fence.
        self.open.set()
        assert not self.web.url
        if self.failure:
            raise ChromiumError(Failure.BROWSER_EXITED)

    def stop(self):
        assert not self.web.url and not self.visit.live
        self.retiring()
        self.closed.set()


@pytest.fixture
def setup(scheduled_host, endpoints, monkeypatch):
    host, signal = scheduled_host
    monkeypatch.setattr(
        "postcardscene.runtime.output.reconcile_display",
        lambda *a, **k: DisplayStatus(True, "ready", "ready"),
    )
    admin = Administration(endpoints.browsers[BrowserContext.UNTRUSTED_WEB])
    local = LocalSetup(host, admin)
    owner = Thread(target=host.run)
    owner.start()
    try:
        wait_for(
            lambda: host.playback_worker.status.state == "playing" and local.offer()
        )
        yield host, local, admin
    finally:
        host.request_shutdown()
        owner.join(8)
        assert not owner.is_alive() and host.status.state == Lifecycle.STOPPED


def confirm(host, local, action):
    scope = host.playback_worker.local_snapshot()[2]
    offer = local.offer()
    local.confirm(action, offer, scope)
    return offer, scope


def test_return_preserves_pause_dwell_and_rejects_stale_input(setup):
    host, local, admin = setup
    player = host.playback_worker
    assert player.submit("pause").result(2) == Outcome.OK
    paused = player.status
    machine = player._machine
    held, history = machine.current, machine.planner.history
    remaining, since = machine.remaining, machine.static.exposure.since
    machine.failures, machine.retry_previous, machine.retry_at = 2, True, 0.5
    entry = confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    assert player.submit("next").result(2) == Outcome.REJECTED
    assert not player.status.output_suppressed
    confirm(host, local, TrustedAction.RETURN)
    assert admin.closed.wait(2)
    wait_for(lambda: player.status.state == "paused")
    assert player.status == paused
    assert (machine.failures, machine.retry_previous, machine.retry_at) == (
        2,
        True,
        0.5,
    )
    assert machine.current is held and machine.planner.history == history
    assert (machine.remaining, machine.static.exposure.since) == (remaining, since)
    local.confirm(TrustedAction.SETUP, *entry)
    assert local.offer() is not entry[0] and not local.held


def test_inactivity_and_latest_selection(setup):
    host, local, admin = setup
    confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    visit = admin.visit
    visit.deadline -= 871
    wait_for(lambda: local.offer().warning)
    warn = confirm(host, local, TrustedAction.CONTINUE)
    wait_for(lambda: not local.offer().warning)
    local.confirm(TrustedAction.RETURN, *warn)
    set_active_sequence(host.schedule_worker.database, None)
    assert visit.live and not admin.closed.is_set()
    visit.deadline -= 901
    assert admin.closed.wait(2)
    wait_for(lambda: not local.held)
    assert not admin.web.url and host.playback_worker.status.sequence_id is None


@pytest.mark.parametrize("phase", ["entry", "open", "retiring"])
def test_sleep_preempts_setup_without_intermediate_playback(setup, phase, monkeypatch):
    host, local, admin = setup
    schedule = host.schedule_worker
    player = host.playback_worker
    sleeping = Event()

    def sleep():
        replace_operating_schedule(schedule.database, True, ())
        sleeping.set()

    if phase == "entry":
        admin.launch = sleep
    if phase == "retiring":
        admin.retiring = sleep
    confirm(host, local, TrustedAction.SETUP)
    if phase != "entry":
        assert admin.open.wait(2)
    if phase == "open":
        sleep()
    if phase == "retiring":
        confirm(host, local, TrustedAction.RETURN)
    assert sleeping.wait(2)
    schedule._tick(lambda: 15)
    assert admin.closed.is_set() and player.status.output_suppressed
    assert not admin.web.url and schedule.status.applied_active is False
    replace_operating_schedule(schedule.database, False, ())
    schedule._tick(lambda: 15)
    wait_for(lambda: player.status.state == "playing")
    assert not local.held and not admin.visit.live


@pytest.mark.parametrize("phase", ["clock", "handback", "navigation"])
def test_sleep_committed_during_return_prevents_publication(setup, phase, monkeypatch):
    host, local, admin = setup
    confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    schedule = host.schedule_worker
    db = schedule.database
    entered, resume, finished = Event(), Event(), Event()
    method = "_clock" if phase == "clock" else "active_now"
    original = getattr(schedule, method)
    reconcile = local._reconcile

    def delayed():
        result = original()
        if current_thread() is host.playback_worker.thread and local.visit is None:
            entered.set()
            assert resume.wait(3)
        return result

    def observe():
        reconcile()
        if entered.is_set():
            finished.set()

    monkeypatch.setattr(local, "_reconcile", observe)
    if phase == "navigation":
        admin.web.on_blank = delayed
    else:
        monkeypatch.setattr(schedule, method, delayed)
    admin.web.calls.clear()
    confirm(host, local, TrustedAction.RETURN)
    assert entered.wait(2)
    try:
        if phase == "clock":
            replace_operating_schedule(db, True, ())
        else:
            set_temporary_override(db, False, 5)
        assert not schedule.active_now()
    finally:
        resume.set()
    assert finished.wait(2)
    assert local.held and not admin.web.url
    schedule._tick(lambda: 15)
    assert host.playback_worker.status.output_suppressed
    assert all(action in ("blank", "stop") for _, action in admin.web.calls)


@pytest.mark.parametrize("loss", ["peer", "output", "recovered"])
def test_late_loss_cancels_first_resumed_show(
    setup, managed_configuration, monkeypatch, loss
):
    host, local, admin = setup
    confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    monitor = host.output_monitor
    _, available = managed_configuration
    presenter = host.playback_worker._machine.presenter
    show = presenter.show
    ready = monitor.status
    finished = Event()

    def delayed(*args, **kwargs):
        if loss == "peer":
            available.clear()
        else:
            monitor.status = type(ready)()
            if loss == "recovered":
                monitor.status = ready
        try:
            return show(*args, **kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(presenter, "show", delayed)
    admin.web.calls.clear()
    confirm(host, local, TrustedAction.RETURN)
    assert finished.wait(2)
    assert local.held and not admin.web.url
    assert not any(action == "blank" for _, action in admin.web.calls)
    monkeypatch.setattr(presenter, "show", show)
    available.set()
    monitor.status = ready
    wait_for(lambda: host.playback_worker.status.state == "playing")


def test_outstanding_writer_and_readiness_loss_keep_output_blank(
    setup, managed_configuration, monkeypatch
):
    host, local, admin = setup
    confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    panel = host.panel_coordinator
    release = panel.while_active
    monitor = host.output_monitor
    ready = monitor.status
    lost = Event()

    def lose_output(change):
        monitor.status = type(ready)()
        lost.set()
        return release(change)

    monkeypatch.setattr(panel, "while_active", lose_output)
    with host.schedule_worker.database.transaction(write=True):
        confirm(host, local, TrustedAction.RETURN)
        assert admin.closed.wait(2)
        assert not admin.visit.drained() and not lost.is_set()
        assert local.held and not admin.web.url
    assert lost.wait(2)
    assert local.held and not admin.web.url
    monkeypatch.setattr(panel, "while_active", release)
    # Even a ready monitor sample can outlive the compositor.
    session, available = managed_configuration
    inspect = type(session).inspect
    checked = Event()

    def observe(session, **kwargs):
        result = inspect(session, **kwargs)
        if current_thread() is host.playback_worker.thread and not result.available:
            checked.set()
        return result

    available.clear()
    monkeypatch.setattr(type(session), "inspect", observe)
    monitor.status = ready
    assert checked.wait(2)
    assert local.held and not admin.web.url
    available.set()
    wait_for(lambda: host.playback_worker.status.state == "playing")


def test_failed_browser_cannot_renew_expired_static_exposure(setup):
    host, local, admin = setup
    player = host.playback_worker
    assert player.submit("pause").result(2) == Outcome.OK
    state = player._machine
    held = state.current
    confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    for key in state.static.exposure.starts:
        state.static.exposure.starts[key] -= 1801
    admin.failure = True
    assert admin.closed.wait(2)
    wait_for(lambda: player.local_snapshot()[3])
    assert state.current is held and state.static.exposure.expired
    assert player.status.paused and not admin.web.url


def test_recheck_offer_after_queued_confirmation(setup, monkeypatch):
    host, local, admin = setup
    schedule = host.schedule_worker
    entered, finish = Event(), Event()

    def blocked():
        entered.set()
        return finish.wait(2)

    monkeypatch.setattr(schedule, "active_now", blocked)
    confirm(host, local, TrustedAction.SETUP)
    assert entered.wait(2)
    sleep = host.playback_worker.set_output_suppressed(True)
    assert sleep.cancel()
    finish.set()
    wait_for(lambda: local.pending is None)
    assert not local.held and admin.visit is None


def test_uncertain_administration_stop_prevents_panel_sleep(
    scheduled_host, endpoints, monkeypatch
):
    host, signal = scheduled_host
    monkeypatch.setattr(
        "postcardscene.runtime.output.reconcile_display",
        lambda *a, **k: DisplayStatus(True, "ready", "ready"),
    )
    admin = Administration(endpoints.browsers[BrowserContext.UNTRUSTED_WEB])
    local = LocalSetup(host, admin)
    schedule = host.schedule_worker

    def fail():
        raise ChromiumError(Failure.CLEANUP_FAILED)

    def sleep_after_entry(_):
        wait_for(
            lambda: host.playback_worker.status.state == "playing" and local.offer()
        )
        confirm(host, local, TrustedAction.SETUP)
        assert admin.open.wait(2)
        replace_operating_schedule(schedule.database, True, ())

    admin.retiring = fail
    schedule._wait = sleep_after_entry
    with pytest.raises(RuntimeError):
        host.run()
    assert host.playback_worker.failure == "cleanup_failed"
    assert not admin.visit.live and local.held
    assert "off" not in signal.calls and not admin.web.url


def test_scheduled_saver_preserves_visit_pause_and_panel(setup):
    host, local, admin = setup
    player = host.playback_worker
    worker = host.schedule_worker
    panel = host.panel_coordinator
    initial = panel._generation
    assert player.submit("pause").result(2) == Outcome.OK
    confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    for mode in ("screensaver", "presentation", "screensaver"):
        set_temporary_override(worker.database, mode, 1)
        worker._tick(lambda: 15)
        assert worker.status.applied_mode == mode
        assert local.live and not admin.closed.is_set()
    confirm(host, local, TrustedAction.RETURN)
    assert admin.closed.wait(2)
    wait_for(lambda: player.status.scheduled_saver and player.status.state == "paused")
    assert player.submit("resume").result(2) == Outcome.REJECTED
    assert panel._generation == initial
    for mode in (
        "presentation",
        "screensaver",
        "sleep",
        "screensaver",
        "presentation",
        "sleep",
        "presentation",
    ):
        set_temporary_override(worker.database, mode, 1)
        worker._tick(lambda: 15)
        assert worker.status.applied_mode == mode
        if mode == "sleep":
            assert player.status.output_suppressed
        else:
            wait_for(lambda: player.status.state == "paused")
            assert player.status.scheduled_saver == (mode == "screensaver")


@pytest.mark.parametrize(
    "destination",
    ["timeout", "presentation", "screensaver", "expiry", "replacement", "launch"],
)
def test_one_use_maintenance_reserves_before_wake_and_expires(
    setup, monkeypatch, tmp_path, destination
):
    import socket
    from dataclasses import replace
    from time import monotonic, monotonic_ns

    from postcardscene import playback_client
    from postcardscene.runtime import maintenance, operating_target

    host, local, admin = setup
    worker = host.schedule_worker
    monkeypatch.setattr(playback_client, "SOCKET_PATH", host.playback_listener.path)
    grant = local.maintenance
    worker.maintenance = grant
    local.available = lambda: None
    monkeypatch.setattr(maintenance, "session_id", lambda uid: "c1")
    path = str(tmp_path / "arm")
    monkeypatch.setattr(maintenance, "PATH", path)
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(path)
        listener.listen()
        listener.settimeout(2)
        set_temporary_override(worker.database, "sleep", 10)
        worker._tick(lambda: 15)
        assert host.playback_worker.status.output_suppressed
        peer, _ = listener.accept()
        with peer:
            nonce = peer.recv(128)[:32]
            peer.sendall(maintenance.REQUEST.pack(nonce, monotonic_ns()))
            assert grant.receive(worker, 1)
        player = host.playback_worker
        with player._condition:
            player._status = replace(
                player.status, observed_ns=monotonic_ns() - 60_000_000_000
            )
        # A wake taking longer than the panel wait must wake the worker on
        # completion, without sleeping through the rest of the 15-second poll.
        with monkeypatch.context() as delayed:
            delayed.setattr(operating_target, "_wait_for", lambda *_: None)
            before = monotonic()
            worker._tick(lambda: 15)
        assert not grant.launch and not admin.open.is_set()
        sample = playback_client.read_status()
        assert (sample.phase, sample.code, sample.desired, sample.applied) == (
            "waking",
            "waiting",
            "sleep",
            None,
        )
        wait_for(lambda: host.panel_coordinator.status.state == "ready")
        start = monotonic()
        grant.wait(worker, 1)
        assert monotonic() - start < 0.5
        worker._tick(lambda: 15)
        assert grant.request is None and grant.peer is None
        assert local.held and before + 900 <= grant.until <= monotonic() + 900
        assert host.panel_coordinator.status.operating_active
        admin.failure = destination == "launch"
        local.available = lambda: 123
        monkeypatch.setattr(local, "_peer_ready", lambda: True)
        if admin.failure:
            assert admin.closed.wait(2)
            wait_for(lambda: not local.held)
            worker._tick(lambda: 15)
            assert worker.status.maintenance_failure == "launch"
            assert not local.live and not host.panel_coordinator.status.operating_active
            grant.close()
            return
        assert admin.open.wait(2)
        assert playback_client.read_status().phase == "login"
        assert not admin.visit.allow_video and admin.visit.deadline == grant.until
        activity = monotonic()
        admin.visit.activity(activity)
        assert admin.visit.deadline == grant.until
        if destination == "timeout":
            grant.until = monotonic() - 1
        elif destination != "replacement":
            check_transfer(
                worker, local, admin, destination, monkeypatch, activity + 900
            )
        if destination != "timeout":
            set_temporary_override(worker.database, "sleep", 10)
        worker._tick(lambda: 15)
        assert admin.closed.wait(2)
        assert not host.panel_coordinator.status.operating_active
        assert not grant.until and not local.live
        grant.close()
        if destination == "timeout":
            assert worker.status.maintenance_failure == "timeout"
            assert playback_client.read_status().maintenance_failure == "timeout"


def check_transfer(worker, local, admin, destination, monkeypatch, inactivity_deadline):
    from datetime import UTC, datetime, timedelta

    visit = local.visit
    if destination == "expiry":
        monkeypatch.setattr(
            worker, "_clock", lambda: datetime.now(UTC) + timedelta(minutes=11)
        )
        destination = "presentation"
    else:
        set_temporary_override(worker.database, destination, 1)
    publish = worker._publish

    def pause(**changes):
        if changes.get("desired_active"):
            assert not admin.closed.wait(0.15)
        publish(**changes)

    with monkeypatch.context() as delayed:
        delayed.setattr(worker, "_publish", pause)
        worker._tick(lambda: 15)
    assert worker.status.applied_mode == destination
    assert local.live and local.visit is visit and visit.deadline == inactivity_deadline
    assert visit.allow_video == (destination == "presentation")
    assert not local.maintenance.until
    monkeypatch.setattr(worker, "_clock", lambda: datetime.now(UTC))


def test_visit_rejects_recovered_output_generation(setup):
    host, local, admin = setup
    confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    monitor = host.output_monitor
    with local.mailbox:
        ready = monitor.status
        monitor.status = type(ready)()
        monitor.status = ready
    assert admin.closed.wait(2)
