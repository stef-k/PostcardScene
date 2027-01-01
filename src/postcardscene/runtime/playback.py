"""One bounded mailbox and dedicated playback owner."""

from collections import deque
from concurrent.futures import Future
from functools import partial
from threading import Condition, Event, Thread
from time import monotonic

from postcardscene.display_planner import DisplayPlanner
from postcardscene.graphics.chromium import LaunchPending
from postcardscene.runtime.playback_state import PlaybackState
from postcardscene.runtime.presentation import (
    Outcome,
    PlaybackStatus,
    PresentationError,
)
from postcardscene.runtime.scene_presenter import ScenePresenter
from postcardscene.runtime.static_protection import read_static_policy

LAUNCH_RETRY_SECONDS = 0.01
MAILBOX_LIMIT = 32
JOIN_SECONDS = 5.0
_VIDEO_COMMANDS = frozenset({"seek_relative", "mute", "unmute", "set_volume"})
_CURRENT_VIDEO = object()
_INTERNAL = object()


class RuntimeStop(Event):
    """Close runtime admission and wake playback under the shared mailbox."""

    def __init__(self):
        super().__init__()
        self.mailbox = Condition()

    def set(self):
        with self.mailbox:
            super().set()
            self.mailbox.notify_all()


def valid_command(name, value):
    if name in {
        "activity",
        "next",
        "previous",
        "pause",
        "resume",
        "toggle_pause",
        "mute",
        "unmute",
    }:
        return value is None
    if name == "set_output_suppressed":
        return type(value) is bool or value in ("hold", "screensaver")
    if name == "set_volume":
        return type(value) is int and 0 <= value <= 100
    if name == "seek_relative":
        return type(value) in (int, float) and abs(value) <= 3600
    return False


def _is_sleep(name, value):
    return name == "set_output_suppressed" and (value is True or value == "hold")


class PlaybackWorker:
    """Construct/start once; the host calls join after its stop_event wakes.

    submit never executes presenter work. Its Future resolves to a fixed Outcome
    on execution (or immediately for invalid/full/closed mailboxes). No executor
    pool is involved. All planner/presenter calls, including final stop, run on
    this one thread. The host must join on process cancellation to wake a dwell
    wait immediately. request_shutdown performs both cancellation and wakeup.
    """

    @classmethod
    def for_surfaces(
        cls, database, path_policy, surfaces, stop_event, *, hdmi_card=None
    ):
        """Bind the concrete presenter to this worker without starting playback."""
        return cls(
            database,
            ScenePresenter(database, path_policy, surfaces, hdmi_card=hdmi_card),
            stop_event,
            read_policy=partial(read_static_policy, database),
        )

    def __init__(
        self,
        database,
        presenter,
        stop_event,
        *,
        planner=None,
        configuration=None,
        clock=monotonic,
        wait=None,
        read_policy=None,
    ):
        self.stop_event = stop_event
        self._condition = (
            stop_event.mailbox if isinstance(stop_event, RuntimeStop) else Condition()
        )
        self._commands = deque()
        self.setup = None
        self._pending_launch = None
        self._executing_local = False
        self._check_static = False
        self._operation_cancel = Event()
        self._status = PlaybackStatus()
        self._video_ticket = None
        self._scope = None
        self._input_mode = None
        self._failure = None
        self._failure_primary_reason = None
        self._closed = False
        self._wait = wait or (lambda condition, timeout: condition.wait(timeout))
        planner = planner if planner is not None else DisplayPlanner(database)
        self._machine = PlaybackState(
            planner,
            configuration or planner.configuration,
            presenter,
            clock,
            self._publish,
            read_policy=read_policy,
            admission=self._set_admission,
            mailbox=self._condition,
        )
        # An uncooperative backend must not prevent fatal process exit/reaping.
        self.thread = Thread(target=self._run, name="playback", daemon=True)

    @property
    def status(self):
        with self._condition:
            return self._status

    def control_snapshot(self):
        """Pair the capability snapshot with its opaque presentation ticket."""
        with self._condition:
            return self._status, self._video_ticket

    def local_snapshot(self):
        """Return private input authority alongside the controls capability snapshot."""
        with self._condition:
            return (
                self._status,
                self._video_ticket,
                self._local_scope(),
                self._input_mode == "saver",
            )

    def _set_admission(self, mode):
        with self._condition:
            if self._closed or self.stop_event.is_set():
                mode = None
            if self._input_mode != mode:
                self._input_mode = mode
                self._scope = object() if mode is not None else None

    @property
    def failure(self):
        with self._condition:
            return self._failure

    @property
    def failure_primary_reason(self):
        """Fixed presentation reason retained alongside a fatal outcome, if known."""
        with self._condition:
            return self._failure_primary_reason

    def _publish(self, status):
        with self._condition:
            if self._failure is None:
                if (
                    status.video is None
                    or not status.video.active
                    or status.video.ended
                ):
                    self._video_ticket = None
                elif self._video_ticket is None:
                    self._video_ticket = object()
                if self.setup and self._status.state != status.state:
                    self.setup.playback_changed(status)
                self._status = status

    def bind_connections(self, owner):
        self._machine.presenter.bind_connections(owner)
        if isinstance(self._machine.planner, DisplayPlanner):
            self._machine.planner.connections = owner

    def start(self, *, initially_suppressed=False):
        if initially_suppressed and self.thread.ident is None:
            # No presentation exists to retire before the first schedule decision.
            self._machine.suppressed = True
            self._machine.report("idle", "suppressed")
        else:
            self._set_admission("ordinary")
        self.thread.start()

    def submit(
        self, name, value=None, *, video_ticket=_CURRENT_VIDEO, release_if_ready=None
    ):
        """Submit an internal command, including schedule-owned output suppression."""
        return self._submit(name, value, video_ticket, release_if_ready, _INTERNAL)

    def submit_local(self, name, value, *, scope, video_ticket):
        """Admit only input carrying the still-current producing paint scope."""
        return self._submit(name, value, video_ticket, None, scope)

    def _admitted(self, scope):
        return scope is _INTERNAL or (
            scope is not None and scope is self._local_scope()
        )

    def _local_scope(self):
        if self.stop_event.is_set() or any(
            _is_sleep(name, value) and not future.cancelled()
            for name, value, future, *_ in self._commands
        ):
            return None
        return self._scope

    def _submit(self, name, value, video_ticket, release_if_ready, scope):
        result = Future()
        with self._condition:
            current = self._video_ticket
            if (
                self._closed
                or self.stop_event.is_set()
                or (self.setup and self.setup.held and not _is_sleep(name, value))
                or (self._status.scheduled_saver and name != "set_output_suppressed")
                or (
                    _is_sleep(name, value)
                    and self.setup
                    and (self.setup.in_setup or (value is True and self.setup.recent()))
                )
                or not valid_command(name, value)
                or not self._admitted(scope)
                or (scope is not _INTERNAL and name == "set_output_suppressed")
            ):
                result.set_result(Outcome.REJECTED)
            elif (
                name in _VIDEO_COMMANDS
                and video_ticket is not _CURRENT_VIDEO
                and (current is None or video_ticket is not current)
            ):
                result.set_result(Outcome.UNAVAILABLE)
            elif len(self._commands) >= MAILBOX_LIMIT:
                result.set_result(Outcome.BUSY)
            else:
                self._commands.append(
                    (name, value, result, current, release_if_ready, scope)
                )
                sleep = _is_sleep(name, value)
                if sleep and self._scope is not None:
                    # Invalidate queued input even if this Sleep is cancelled.
                    # In that case the existing surface can admit a fresh scope.
                    self._scope = object()
                if not (sleep and self._executing_local) and name in {
                    "activity",
                    "next",
                    "previous",
                    "pause",
                    "resume",
                    "toggle_pause",
                    "set_output_suppressed",
                }:
                    self._operation_cancel.set()
                self._condition.notify_all()
        return result

    def set_output_suppressed(self, suppressed, *, release_if_ready=None):
        return self.submit(
            "set_output_suppressed", suppressed, release_if_ready=release_if_ready
        )

    def request_static_owner_check(self):
        """Coalesce the existing output sample into a playback-owner wakeup."""
        with self._condition:
            if (
                not self._closed
                and self._status.state in ("playing", "paused")
                and self._status.kind != "video"
            ):
                self._check_static = True
                self._condition.notify_all()

    def request_shutdown(self):
        with self._condition:
            self.stop_event.set()
            self._set_admission(None)
            self._operation_cancel.set()
            self._condition.notify_all()

    def join(self):
        """Cancel and join within five seconds; never claim uncertain cleanup."""
        self.request_shutdown()
        self.thread.join(JOIN_SECONDS)
        if self.thread.is_alive():
            self._fatal("shutdown_timeout")
        failure = self.failure
        if failure is not None:
            primary = self.failure_primary_reason
            detail = f" (primary: {primary})" if primary is not None else ""
            raise RuntimeError(f"Playback worker failed: {failure}{detail}")

    def _fatal(self, reason, *, primary_reason=None):
        with self._condition:
            if self._failure is None:
                self._failure = reason
                self._failure_primary_reason = primary_reason
            self._status = PlaybackStatus(state="error", reason=self._failure)
            self._video_ticket = None
            self._closed = True
            self.stop_event.set()
            self._set_admission(None)
            self._operation_cancel.set()
            self._condition.notify_all()

    def _run(self):
        try:
            self._loop()
        except PresentationError as error:
            self._fatal(
                "cleanup_failed"
                if error.outcome == Outcome.CLEANUP_FAILED
                else "worker_failed",
                primary_reason=error.primary_reason,
            )
        except BaseException:
            self._fatal("worker_failed")
        finally:
            self._cancel_launch()
            self._set_admission(None)
            self._machine.report("stopping", "stopping")
            try:
                self._machine.presenter.stop()
            except PresentationError as error:
                self._fatal("cleanup_failed", primary_reason=error.primary_reason)
            except BaseException:
                self._fatal("cleanup_failed")
            with self._condition:
                self._closed = True
                pending = tuple(self._commands)
                self._commands.clear()
            for _, _, result, _, _, _ in pending:
                if result.set_running_or_notify_cancel():
                    result.set_result(Outcome.REJECTED)
            self._machine.content = None
            self._machine.current = None
            self._machine.remaining = None
            self._machine.report("stopped", "stopped")

    def _claim_command(self):
        """Claim execution under the same lock that admits pending Sleep."""
        while self._commands:
            command = self._commands.popleft()
            name, value, result, submitted_ticket, _, scope = command
            if not result.set_running_or_notify_cancel():
                continue
            if self.stop_event.is_set() or not self._admitted(scope):
                return command, Outcome.REJECTED
            # A queued control belongs to the video visible on submission,
            # even when Previous replays the same catalog identity.
            if name in _VIDEO_COMMANDS and (
                self._video_ticket is None or submitted_ticket is not self._video_ticket
            ):
                return command, Outcome.UNAVAILABLE
            if _is_sleep(name, value):
                # Close the gap between leaving the queue and retiring output.
                self._set_admission(None)
            self._executing_local = scope is not _INTERNAL
            return command, None
        return None, None

    def _cancel_launch(self):
        if self._pending_launch is not None:
            browser, _, result = self._pending_launch
            self._pending_launch = None
            browser.cancel_pending()
            if result is not None:
                result.set_result(Outcome.CANCELLED)

    def _execute(self, operation, cancelled, result=None):
        """Defer only the selected presentation, leaving the mailbox runnable."""
        try:
            outcome = self._machine.execute(operation, cancelled)
        except LaunchPending as pending:
            self._pending_launch = pending.browser, pending.retry, result
            return LAUNCH_RETRY_SECONDS
        except BaseException:
            if result is not None:
                result.set_result(Outcome.CLEANUP_FAILED)
            raise
        if result is not None:
            result.set_result(outcome)
            return 0.0
        return 0.0 if isinstance(outcome, Outcome) else outcome

    def _retry_launch(self, cancelled):
        browser, retry, result = self._pending_launch
        if browser.cleanup_active:
            return LAUNCH_RETRY_SECONDS
        self._pending_launch = None
        try:
            return self._execute(retry, cancelled, result)
        finally:
            if self._pending_launch is None:
                browser.cancel_pending()

    def _unknown_policy(self):
        if self.setup:
            status = self.setup.host.schedule_worker.status
            return status.state == "degraded" and status.desired_mode is None
        return False

    def _loop(self):
        while not self.stop_event.is_set():
            if self.setup and self.setup.service():
                continue
            with self._condition:
                if self._unknown_policy() and not self._commands:
                    self._condition.wait(0.2)
                    continue
                check_static = self._check_static
                self._check_static = False
                self._executing_local = False
                command, outcome = (
                    (None, None) if check_static else self._claim_command()
                )
                if self.setup and self.setup.held and command is None:
                    # Even a cancelled queued Sleep must return through reconciliation.
                    continue
                # Replace only under the mailbox lock, so intent arriving during
                # an operation cannot be erased by an event.clear race.
                token = Event()
                self._operation_cancel = token

            def cancelled():
                return (
                    self.stop_event.is_set() or token.is_set() or self._unknown_policy()
                )

            if check_static:
                self._machine.execute(self._machine.check_static_owner, cancelled)
                continue
            if command is not None:
                name, value, result, _, release_if_ready, _ = command
                if outcome is not None:
                    result.set_result(outcome)
                    continue
                if name not in _VIDEO_COMMANDS:
                    self._cancel_launch()
                timeout = self._execute(
                    lambda cancel: self._machine.command(
                        name, value, cancel, release_if_ready=release_if_ready
                    ),
                    cancelled,
                    result,
                )
            elif self._pending_launch is not None:
                timeout = self._retry_launch(cancelled)
            else:
                timeout = self._execute(self._machine.tick, cancelled)
            if command is not None and not timeout:
                continue
            with self._condition:
                if (
                    not self._commands
                    and not (
                        self.setup and (self.setup.pending or self.setup.wake_snapshot)
                    )
                    and not self._check_static
                    and not self.stop_event.is_set()
                ):
                    self._wait(self._condition, timeout)
