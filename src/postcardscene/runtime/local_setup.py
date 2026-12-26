"""One private setup hold, serviced exclusively by the playback owner."""

from time import monotonic, sleep

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.graphics.chromium import ChromiumError
from postcardscene.graphics.control_protocol import TrustedAction
from postcardscene.persistence import DatabaseError
from postcardscene.runtime.controls import ControlOffer
from postcardscene.runtime.local_visit import LocalVisit
from postcardscene.runtime.presentation import Outcome, PresentationError


class LocalSetup:
    """Internal assembly only. No configuration or production entry point."""

    def __init__(self, host, browser):
        self.host = host
        self.player = host.playback_worker
        self.browser = browser
        self.mailbox = host.stop_event.mailbox
        self.held = False
        self.pending = self.visit = self._offer = None
        self.player.setup = self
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

    def _can_handover(self):
        # The monitor may still advertise the last good sample after labwc exits.
        return (
            self.host.output_monitor.session.inspect().available
            and self.host.schedule_worker.active_now()
        )

    def _active_output(self):
        output = self.host.output_monitor.status
        return (
            self.host.schedule_worker.active
            and output.state == "running"
            and output.display
            and output.display.session_available
            and output.display.state == "ready"
        )

    def invalidate_entry(self):
        if not self.held:
            self._offer = None

    def _retire_offer(self):
        with self.mailbox:
            self.pending = self._offer = None
            self.mailbox.notify_all()

    def offer(self):
        with self.mailbox:
            if not self.held:
                if not self._ready() or not self.host.controls.status.available:
                    self._offer = None
                elif self._offer is None:
                    self._offer = ControlOffer()
            return self._offer

    def confirm(self, action, offer, scope):
        """Keep both paint identities until claimed on the playback thread."""
        with self.mailbox:
            if (
                self.pending is None
                and offer is not None
                and offer is self._offer
                and scope is not None
                and scope is self.player.local_snapshot()[2]
            ):
                self.pending = action, offer, scope
                self.mailbox.notify_all()

    def _claim(self):
        action, offer, scope = self.pending
        self.pending = None
        status, _, current, saver = self.player.local_snapshot()
        if (
            scope is not current
            or offer is not self._offer
            or saver
            or not self.host.controls.status.available
        ):
            return None
        if not self.held and status.state not in ("idle", "paused", "playing"):
            return None
        return action

    def _acquire(self):
        if not self._active_output():
            return
        self.held = True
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
        if self.held:
            self._reconcile()
            return True
        active = self._can_handover()
        with self.mailbox:
            if (
                self.pending is not pending
                or self._claim() != TrustedAction.SETUP
                or self.player._commands
                or not active
                or not self._ready()
                or not self.host.panel_coordinator.while_active(self._acquire)
                or not self.held
            ):
                return True
        self._run()
        return True

    def _run(self):
        machine = self.player._machine
        visit = self.visit = self._new_visit()
        machine.account_time()
        self.player._cancel_launch()
        machine.clear(retire_owner=True)
        machine.report("idle", "setup")
        try:
            visit.start()
            with self.mailbox:
                self._offer = ControlOffer(setup=True)
                self.player._set_admission("setup")
            controls = self.host.controls
            controls.cover.set()
            end = monotonic() + 1
            while not controls.covered.wait(0.025):
                if self._cancelled() or monotonic() >= end:
                    return
            if self._cancelled() or not self._can_handover():
                return
            self.browser.start(visit, self._cancelled)
            if self._cancelled() or not self._can_handover():
                return
            controls.cover.clear()
            while not self._cancelled():
                self.browser.poll(self._cancelled)
                with self.mailbox:
                    if not self.pending and not self.player._commands:
                        self.mailbox.wait(0.05)
        except ChromiumError as error:
            if error.cleanup_failed:
                raise PresentationError(Outcome.CLEANUP_FAILED) from None
        finally:
            self._retire()

    def _cancelled(self):
        with self.mailbox:
            visit = self.visit
            if (
                self.player.local_snapshot()[2] is None
                or self._offer is None
                or not visit.live
                or not self._ready()
                or not self.host.controls.status.available
            ):
                return True
            if self.pending:
                action = self._claim()
                if action == TrustedAction.RETURN:
                    self.player._set_admission(None)
                    return True
                if action == TrustedAction.CONTINUE and self._offer.warning:
                    visit.activity(monotonic())
            warning = visit.deadline - monotonic() <= 30
            if warning != self._offer.warning:
                self._offer = ControlOffer(setup=True, warning=warning)
            return False

    def _retire(self):
        with self.mailbox:
            self.player._set_admission(None)
            self.pending = self._offer = None
            visit, self.visit = self.visit, None
        if visit is None:
            return
        self.host.controls.cover.set()
        drained = visit.retire()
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

    def _reconcile(self):
        machine = self.player._machine
        if machine.suppressed:
            self.held = False
            return
        try:
            machine.configuration()
            machine.discard_stale_epoch()
            active = self._can_handover()
        except (DatabaseError, SQLAlchemyError):
            active = False
        with self.mailbox:
            if self.player._commands:
                return
            if (
                active
                and self._ready()
                and self.host.panel_coordinator.while_active(self._release)
                and not self.held
            ):
                return
            self.mailbox.wait(0.2)

    def _release(self):
        if not self._active_output():
            return
        machine = self.player._machine
        machine.retry_at = 0
        machine.static.setup_step = machine.current
        machine.static.waking = machine.current is None
        self.held = False
        self.player._set_admission("ordinary")
