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
from postcardscene.operating_schedule import replace_operating_schedule
from postcardscene.runtime import Lifecycle
from postcardscene.runtime.local_setup import LocalSetup
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import set_active_sequence


class Administration:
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
        self.open.set()
        self.launch()
        if self.failure or cancelled():
            raise ChromiumError(Failure.CANCELLED)

    def poll(self, cancelled):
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
    entry = confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    assert player.submit("next").result(2) == Outcome.REJECTED
    assert not player.status.output_suppressed
    confirm(host, local, TrustedAction.RETURN)
    assert admin.closed.wait(2)
    wait_for(lambda: player.status.state == "paused")
    assert player.status == paused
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

    def observe(session):
        result = inspect(session)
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
    state.static.exposure.since -= 1801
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
    assert not local.held and not admin.open.is_set()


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
