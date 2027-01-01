"""One private setup hold, serviced exclusively by the playback owner."""

from time import monotonic, sleep

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.graphics.chromium import ChromiumError
from postcardscene.graphics.control_protocol import TrustedAction
from postcardscene.persistence import DatabaseError
from postcardscene.playback_configuration import Eligibility
from postcardscene.runtime.controls import ControlOffer
from postcardscene.runtime.local_visit import INACTIVITY_SECONDS, LocalVisit
from postcardscene.runtime.presentation import Outcome, PresentationError


class LocalSetup:
    """Coordinate the visit with the existing playback and controls owners."""

    def __init__(self, host, browser, *, available=None):
        self.host = host
        self.player = host.playback_worker
        self.browser = browser
        self.available = available
        self.mailbox = host.stop_event.mailbox
        self.last_input = None
        self.timeout = INACTIVITY_SECONDS
        self.in_setup = False
        self.wake_snapshot = None
        if available:
            from postcardscene.runtime.wake import WakeInput

            host.schedule_worker.wake = WakeInput()
        self.live = False
        self.held = False
        self._recheck_entry = False
        self._output = self._schedule = None
        self.pending = self.visit = self._offer = None
        self.player.setup = self
        if browser is None:
            self.compositor_pid = None
            return
        host.local_setup = self
        host.controls.offer = self.offer
        host.controls.confirm = self.confirm
        host.controls.retire_offer = self._retire_offer

    def _new_visit(self):
        return LocalVisit(
            self.host.stop_event,
            self.host.panel_control.path.with_name("visit.sock"),
            self.host.schedule_worker.database,
            directory_owner=self.host.panel_control,
        )

    def recover(self):
        """Before any panel command or playback, even after abrupt owner death."""
        self.browser.recover()
        if not self._new_visit().drained():
            raise RuntimeError("Visit writer retirement unconfirmed.")

    def _ready(self):
        panel = self.host.panel_coordinator.status
        return (
            panel.state == "ready" and panel.operating_active and self._active_output()
        )

    def _peer_ready(self):
        # Never substitute a different compositor for the visit's pinned peer.
        monitor = self.host.output_monitor
        owner = self.browser or self
        pid = owner.compositor_pid
        managed = monitor.session.runtime_directory != monitor.session.control_directory
        if managed and self.held and self.visit is None:
            # Only the playback owner reaches handback, after confirmed teardown.
            # Playback needs the recorded peer, even without setup bindings.
            try:
                pid = monitor.session._recorded_pid()
            except (OSError, ValueError):
                monitor.invalidate_peer()
                return False
        peer = monitor.session.inspect(compositor_pid=pid)
        if (
            not peer.available
            or pid != owner.compositor_pid
            and owner.compositor_pid is not None
        ):
            if peer.available:
                owner.compositor_pid = pid
            # Discard in-flight work and wait for a new monitor generation.
            monitor.invalidate_peer()
            return False
        owner.compositor_pid = pid
        return True

    def _can_handover(self):
        snapshot = self.host.schedule_worker.active_now()
        return snapshot if snapshot and self._peer_ready() else None

    def _active_output(self):
        return (
            self.in_setup
            or self.host.schedule_worker.active
            or (self.host.schedule_worker.status.deferred and self.recent())
        ) and self._output_ready()

    def _output_ready(self):
        output = self.host.output_monitor.status
        return (
            self.host.output_monitor.readiness is not None
            and output.state == "running"
            and output.display
            and output.display.session_available
            and output.display.state == "ready"
        )

    def playback_changed(self, status):
        """Recheck capabilities off the playback thread without retiring valid input."""
        if not self.held:
            self._recheck_entry = True
            if not status.allows_setup:
                self._offer = None

    def _retire_offer(self):
        with self.mailbox:
            self.pending = self._offer = None
            self.mailbox.notify_all()

    def _entry_blocked(self):
        # A failed scheduled paint keeps its publication guard, but must
        # still allow F12 recovery during the utility retry interval.
        if not self.held:
            return False
        status = self.player.status
        return not (
            self.visit is None and status.scheduled_saver and status.state == "degraded"
        )

    def offer(self):
        with self.mailbox:
            if self._entry_blocked():
                return self._offer
            output = self.host.output_monitor.readiness
            if not self._ready() or not self.host.controls.status.available:
                self._offer = None
                return None
            if self._output is not output:
                self._offer = None
            if self._offer and not self._recheck_entry:
                return self._offer
            previous = self._offer
            self._recheck_entry = False
        peer = self.available() if self.available else None
        with self.mailbox:
            if self._entry_blocked() or self._offer is not previous:
                return self._offer
            if (
                (self.available and not peer)
                or output is not self.host.output_monitor.readiness
                or not self._ready()
                or not self.host.controls.status.available
                or not self.player.status.allows_setup
            ):
                self._offer = None
            elif previous is None or peer != self.browser.compositor_pid:
                self.browser.compositor_pid = peer
                self._output = output
                self._offer = ControlOffer()
            return self._offer

    def confirm(self, action, offer, scope, when=None):
        """Keep both paint identities until claimed on the playback thread."""
        with self.mailbox:
            if (
                self.pending is None
                and offer is not None
                and offer is self._offer
                and scope is not None
                and scope is self.player.local_snapshot()[2]
            ):
                self.pending = action, offer, scope, when
                self.mailbox.notify_all()

    def _claim(self):
        action, offer, scope, when = self.pending
        self.pending = None
        status, _, current, saver = self.player.local_snapshot()
        if (
            scope is not current
            or offer is not self._offer
            or saver
            or not self.host.controls.status.available
        ):
            return None
        if not self.held and not status.allows_setup:
            return None
        if action == TrustedAction.CONTINUE and offer.warning and when is not None:
            self.visit.activity(when)
        return action

    def defers(self, mode, minutes):
        with self.mailbox:
            self.timeout = minutes * 60
            if self.visit:
                self.visit.configure(self.timeout)
            return self.in_setup or (mode == "sleep" and self.recent())

    def recent(self):
        return (
            self.last_input is not None and monotonic() - self.last_input < self.timeout
        )

    def interact(self, scope, when):
        with self.mailbox:
            if scope is not None and scope is self.player.local_snapshot()[2]:
                if self.visit:
                    self.visit.activity(when)
                elif not self.held and (
                    self.last_input is None or when > self.last_input
                ):
                    self.last_input = when

    def _acquire(self):
        if not self._active_output():
            return
        self.in_setup = self.held = True
        self._offer = None
        self.player._set_admission(None)

    def service(self):
        """Before ordinary mailbox work. A queued Sleep always takes precedence."""
        with self.mailbox:
            if self.player._commands:
                return False
            pending = self.pending
            if not self.held and not pending:
                return False
            if self.wake_snapshot is not None:
                self._schedule, self.wake_snapshot = self.wake_snapshot, None
                self._offer = None
                pending_wake = True
            else:
                pending_wake = False
        if pending_wake:
            self._run()
            return True
        if self.held and (not pending or self._entry_blocked()):
            self._reconcile()
            return True
        self._schedule = self._can_handover()
        if self.recent() and self.host.schedule_worker.status.deferred:
            self._schedule = self.host.schedule_worker.active_now(local=True)
        peer = self.available() if self.available else None
        with self.mailbox:
            if (
                self.pending is not pending
                or self._claim() != TrustedAction.SETUP
                or peer != self.browser.compositor_pid
                or self._interrupted()
                or not self._ready()
                or not self.host.panel_coordinator.while_active(self._acquire)
                or not self.held
            ):
                if pending[1] is self._offer:
                    self._offer = None
                return True
        self._run()
        return True

    def wake_peer(self, remaining):
        # The panel may settle before the output monitor's next sample.
        end = monotonic() + min(3, remaining())
        while not self.host.stop_event.is_set() and monotonic() < end:
            with self.mailbox:
                if self._output_ready() and self.host.controls.status.available:
                    generation = self.host.output_monitor.readiness
                    break
            self.host.stop_event.wait(0.05)
        else:
            return None
        peer = self.available()
        return (peer, generation) if peer and monotonic() < end else None

    def wake(self, snapshot, peer, generation):
        with self.mailbox:
            if (
                self.held
                or not self.player.status.output_suppressed
                or generation is not self.host.output_monitor.readiness
                or not self.host.controls.status.available
            ):
                return False
            self.browser.compositor_pid = peer
            self._output = generation
            self.in_setup = self.held = True
            self.wake_snapshot = snapshot
            self.mailbox.notify_all()
            return True

    def _run(self):
        machine = self.player._machine
        visit = self.visit = self._new_visit()
        visit.configure(self._schedule.inactivity_minutes * 60)
        visit.allow_video = (
            self.host.schedule_worker.status.desired_mode == "presentation"
        )
        machine.account_time()
        self.player._cancel_launch()
        machine.clear(retire_owner=True)
        machine.report("idle", "setup")
        try:
            try:
                visit.start()
            except (OSError, ValueError, RuntimeError):
                return
            if self.host.photos:
                self.host.photos.visit = visit
            with self.mailbox:
                self._offer = ControlOffer(setup=True)
                self.player._set_admission("setup")
                scope = self.player.local_snapshot()[2]
            controls = self.host.controls
            controls.cover.set()
            end = monotonic() + 1
            while not controls.covered.wait(0.025):
                if self._cancelled() or monotonic() >= end:
                    return
            if self._cancelled() or not self._peer_ready():
                return
            self.browser.start(visit, self._cancelled)
            self._policy(visit)
            if self._cancelled() or not self._authorize(
                controls.cover.clear, visit, scope
            ):
                return
            next_sample = monotonic() + 15
            while not self._cancelled():
                self._policy(visit)
                self.browser.poll(self._cancelled)
                if monotonic() >= next_sample:
                    machine.report()
                    next_sample = monotonic() + 15
                with self.mailbox:
                    if not self.pending and not self.player._commands:
                        self.mailbox.wait(0.05)
        except ChromiumError as error:
            if error.cleanup_failed:
                raise PresentationError(Outcome.CLEANUP_FAILED) from None
        finally:
            self._retire()

    def _policy(self, visit):
        status = self.host.schedule_worker.status
        visit.allow_video = (
            status.desired_mode == "presentation" and status.reason != "configuration"
        )
        if hasattr(self.browser, "operating_policy"):
            self.browser.operating_policy(self._cancelled)
        exposure = self.player._machine.static.exposure
        exposure.refresh()
        exposure.check()

    def _visit_authorized(self):
        return (
            self.visit is not None
            and self.visit.live
            and self._output is self.host.output_monitor.readiness
            and self.player.local_snapshot()[2] is not None
            and self._offer is not None
            and self._ready()
            and self.host.controls.status.available
        )

    def visit_current(self, status):
        """Check the sampled playback report against the uncovered visit."""
        with self.mailbox:
            return (
                self.live and status is self.player.status and self._visit_authorized()
            )

    def _cancelled(self):
        with self.mailbox:
            visit = self.visit
            if not self._visit_authorized():
                return True
            if self.pending:
                action = self._claim()
                if action == TrustedAction.RETURN:
                    self.player._set_admission(None)
                    return True
            warning = visit.deadline - monotonic() <= 30
            if warning != self._offer.warning:
                self._offer = ControlOffer(setup=True, warning=warning)
            return False

    def _retire(self):
        with self.mailbox:
            self.player._set_admission(None)
            self.pending = self._offer = None
            if self.player._machine.suppressed and not self.live:
                self.host.schedule_worker.wake.state = "failed"
            self.live = False
            self.last_input = None
            visit, self.visit = self.visit, None
        if visit is None:
            return
        self.host.controls.cover.set()
        drained = visit.retire()
        if self.host.photos:
            self.host.photos.visit = None
        try:
            self.browser.stop()
        except (OSError, ChromiumError):
            raise PresentationError(Outcome.CLEANUP_FAILED) from None
        finally:
            visit.stop()
        end = monotonic() + 1
        while not drained and not visit.drained():
            if monotonic() >= end:
                raise PresentationError(Outcome.CLEANUP_FAILED)
            sleep(0.025)
        self.host.controls.cover.clear()
        with self.mailbox:
            self.in_setup = False
            if self.player._machine.suppressed:
                self.held = False
            self.host.schedule_worker.changed.set()
            self.mailbox.notify_all()

    def _reconcile(self):
        machine = self.player._machine
        if machine.suppressed:
            self.held = False
            return
        try:
            if self.player._pending_launch is None:
                if not machine.scheduled_saver and self.host.schedule_worker.active:
                    machine.configuration()
                    machine.discard_stale_epoch()
                self._output = self.host.output_monitor.readiness
                self._schedule = self._can_handover()
            if self._ready() and not self._interrupted():
                self._resume(machine)
        except (DatabaseError, SQLAlchemyError):
            self._schedule = None
        except PresentationError as error:
            if error.outcome != Outcome.CANCELLED:
                raise
        if not self.held:
            return
        if self._interrupted() or not self._ready():
            self.player._cancel_launch()
            self.player._set_admission(None)
            if machine.reason != "setup" and not machine.suppressed:
                machine.clear(retire_owner=True)
                machine.report("idle", "setup")
        with self.mailbox:
            if not self.player._commands:
                self.mailbox.wait(0.01 if self.player._pending_launch else 0.2)

    def _interrupted(self):
        return (
            self.host.stop_event.is_set()
            or bool(self.player._commands)
            or not self._schedule
            or self._output is not self.host.output_monitor.readiness
            or not self._active_output()
        )

    def _resume(self, machine):
        # Reuse the normal planner, static rules and deferred browser launch.
        # Only this first tick needs setup authority at its publication points.
        machine.static.resume = self._publish
        try:
            if self.player._pending_launch:
                self.player._retry_launch(self._interrupted)
            else:
                machine.static.setup_step = machine.current
                machine.static.waking = machine.current is None
                self.player._execute(machine.tick, self._interrupted)
        finally:
            machine.static.resume = None
        # Only deliberate Idle may finish without a ready presenter.
        # A failed deferred launch still needs a guarded retry.
        if (
            self.held
            and machine.retry_at
            and machine.reason == "idle"
            and not machine.scheduled_saver
            and machine.current is None
            and not machine.retry_previous
            and machine.configuration().eligibility != Eligibility.READY
            and not self.player._pending_launch
            and not self._interrupted()
        ):
            self._publish(
                lambda: self.player._set_admission("ordinary"),
                final=True,
            )

    def _authorize(self, change, visit=None, scope=None):
        """Order cover release and first playback publication against Sleep."""
        schedule = self.host.schedule_worker
        applied = False

        def apply():
            nonlocal applied
            # The panel intent lock is held. Do not query panel status here.
            if self._interrupted():
                return
            if visit is not None and (
                visit is not self.visit
                or not visit.live
                or self._offer is None
                or scope is not self.player.local_snapshot()[2]
                or self.pending
                or not self.host.controls.status.available
                or not self.host.controls.covered.is_set()
            ):
                return
            if visit is not None:
                self.live = True
            change()
            applied = True

        if not self._interrupted() and self._peer_ready():
            try:
                with schedule.database.transaction(write=True, nowait=True) as session:
                    if visit is not None:
                        from postcardscene.operating_schedule import (
                            read_operating_schedule,
                        )

                        saved = read_operating_schedule(session)
                        allowed = (
                            self.in_setup
                            and schedule._evaluate(saved).mode
                            == schedule.status.desired_mode
                        )
                    else:
                        allowed = schedule.still_active(session, self._schedule)
                    if allowed:
                        with self.mailbox:
                            self.host.panel_coordinator.while_active(apply)
            except (DatabaseError, SQLAlchemyError):
                if applied:
                    raise
        return applied

    def _publish(self, change=None, *, final=False):
        def publish():
            if change is not None:
                change()
            if final:
                self.held = False

        if not self._authorize(publish):
            self._schedule = None
            raise PresentationError(Outcome.CANCELLED)
