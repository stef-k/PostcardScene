"""One bounded mailbox and dedicated playback owner."""

from collections import deque
from concurrent.futures import Future
from threading import Condition, Event, Thread
from time import monotonic

from postcardscene.display_planner import DisplayPlanner
from postcardscene.runtime.playback_state import PlaybackState, valid_command
from postcardscene.runtime.presentation import (
    Outcome,
    PlaybackStatus,
    PresentationError,
)
from postcardscene.runtime.scene_presenter import ScenePresenter

MAILBOX_LIMIT = 32
JOIN_SECONDS = 5.0
_VIDEO_COMMANDS = frozenset({"seek_relative", "mute", "unmute", "set_volume"})
_CURRENT_VIDEO = object()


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
    ):
        self.stop_event = stop_event
        self._condition = Condition()
        self._commands = deque()
        self._check_static = False
        self._operation_cancel = Event()
        self._status = PlaybackStatus()
        self._video_ticket = None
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
                self._status = status

    def start(self, *, initially_suppressed=False):
        if initially_suppressed and self.thread.ident is None:
            # No presentation exists to retire before the first schedule decision.
            self._machine.suppressed = True
            self._machine.report("idle", "suppressed")
        self.thread.start()

    def submit(
        self, name, value=None, *, video_ticket=_CURRENT_VIDEO, release_if_ready=None
    ):
        """Submit a command, optionally authorized by an earlier control snapshot."""
        result = Future()
        with self._condition:
            current = self._video_ticket
            if (
                self._closed
                or self.stop_event.is_set()
                or not valid_command(name, value)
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
                self._commands.append((name, value, result, current, release_if_ready))
                if name in {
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
        self.stop_event.set()
        with self._condition:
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
            for _, _, result, _, _ in pending:
                if result.set_running_or_notify_cancel():
                    result.set_result(Outcome.REJECTED)
            self._machine.content = None
            self._machine.current = None
            self._machine.remaining = None
            self._machine.report("stopped", "stopped")

    def _loop(self):
        while not self.stop_event.is_set():
            with self._condition:
                check_static = self._check_static
                self._check_static = False
                command = (
                    self._commands.popleft()
                    if self._commands and not check_static
                    else None
                )
                ticket = self._video_ticket
                # Replace only under the mailbox lock, so intent arriving during
                # an operation cannot be erased by an event.clear race.
                token = Event()
                self._operation_cancel = token

            def cancelled():
                return self.stop_event.is_set() or token.is_set()

            if check_static:
                self._machine.execute(self._machine.check_static_owner, cancelled)
                continue
            if command is not None:
                name, value, result, submitted_ticket, release_if_ready = command
                if result.set_running_or_notify_cancel():
                    if self.stop_event.is_set():
                        result.set_result(Outcome.REJECTED)
                        continue
                    # A queued control belongs to the video visible on submission,
                    # even when Previous replays the same catalog identity.
                    if name in _VIDEO_COMMANDS and (
                        ticket is None or submitted_ticket is not ticket
                    ):
                        result.set_result(Outcome.UNAVAILABLE)
                        continue
                    try:
                        outcome = self._machine.execute(
                            lambda cancel: self._machine.command(
                                name, value, cancel, release_if_ready=release_if_ready
                            ),
                            cancelled,
                        )
                    except BaseException:
                        result.set_result(Outcome.CLEANUP_FAILED)
                        raise
                    result.set_result(outcome)
                continue
            timeout = self._machine.execute(self._machine.tick, cancelled)
            if isinstance(timeout, Outcome):
                timeout = 0.0
            with self._condition:
                if (
                    not self._commands
                    and not self._check_static
                    and not self.stop_event.is_set()
                ):
                    self._wait(self._condition, timeout)
