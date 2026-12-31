"""Serialized playback execution; order, selection and history stay in #88."""

from dataclasses import replace
from math import isfinite
from time import monotonic_ns

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.display_planner import PlanStatus
from postcardscene.graphics.chromium import Failure, LaunchPending
from postcardscene.persistence import DatabaseError
from postcardscene.playback_configuration import Eligibility
from postcardscene.runtime.presentation import (
    ContentSnapshot,
    Outcome,
    PlaybackStatus,
    PresentationError,
)
from postcardscene.runtime.static_playback import StaticPlayback

FAILURE_LIMIT = 8
BACKOFF_SECONDS = 5.0
VIDEO_POLL_SECONDS = 0.5


def dwell_seconds(configuration, kind):
    duration = configuration.membership.duration_override_seconds
    if duration is None:
        duration = configuration.scene.duration_seconds
    if duration is None and kind != "video":
        duration = configuration.settings.default_scene_dwell_seconds
    return duration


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


class PlaybackState:
    """Worker-private state. Tests may drive this same seam with a fake clock."""

    def __init__(
        self,
        planner,
        configuration,
        presenter,
        clock,
        publish,
        *,
        read_policy=None,
        admission=None,
        mailbox=None,
    ):
        self.planner = planner
        self.configuration = configuration
        self.presenter = presenter
        self.clock = clock
        self.publish = publish
        self.current = None
        self.content = None
        self.sequence_instance = None
        self.observed_ns = 0
        self.paused = False
        self.suppressed = False
        self.scheduled_saver = False
        self.holding = False
        self.saver_retry = 0
        self.remaining = None
        self.nonvideo = None
        self.updated = clock()
        self.poll_at = 0.0
        self.epoch = planner.epoch
        self.retry_at = 0.0
        self.retry_previous = False
        self.failures = 0
        self.state = "idle"
        self.reason = "idle"
        self.admission = admission or (lambda mode: None)
        self.static = (
            StaticPlayback(read_policy, clock, self.admission, mailbox)
            if read_policy is not None
            else None
        )

    def report(self, state=None, reason=None):
        if state is not None:
            self.state = state
        if reason is not None:
            self.reason = reason
        step = self.current
        video = self.content if step and step.kind == "video" else None
        # A clip retired during startup retains its decoded frame until the
        # first EOF poll. Only the terminal snapshot may outlive its instance.
        if video and self.sequence_instance is None and not video.ended:
            video = None
        self.publish(
            PlaybackStatus(
                state=self.state,
                reason=self.reason,
                paused=self.paused,
                output_suppressed=self.suppressed,
                scheduled_saver=self.scheduled_saver,
                sequence_id=step.sequence_id if step else None,
                membership_id=step.membership_id if step else None,
                scene_id=step.scene_id if step else None,
                widget_id=step.widget_id if step else None,
                kind=step.kind
                if step and not (self.static and self.static.saver)
                else None,
                sequence_instance=self.sequence_instance if self.content else None,
                observed_ns=self.observed_ns if self.content else monotonic_ns(),
                remaining_seconds=self.remaining,
                video=video,
                layers=self.content.layers if self.content else (),
            )
        )

    def account_time(self):
        now = self.clock()
        if self.content is not None and not self.paused and not self.suppressed:
            if self.nonvideo is not None:
                self.nonvideo = max(0, self.nonvideo - (now - self.updated))
            if self.remaining is not None:
                self.remaining = max(0.0, self.remaining - (now - self.updated))
        self.updated = now

    def clear(self, *, primary_reason=None, retire_owner=False):
        # Retirement must finish even when a newer command cancelled show.
        # The presenter owns a bounded cleanup deadline independent of that token.
        if self.static and self.static.saver:
            self.admission(None)
            self.static.saver = False
        try:
            if retire_owner:
                self.presenter.stop()
            else:
                self.presenter.clear(cancelled=lambda: False)
        except PresentationError as error:
            raise PresentationError(
                Outcome.CLEANUP_FAILED,
                primary_reason=primary_reason or error.primary_reason,
            ) from None
        except Exception:
            raise PresentationError(
                Outcome.CLEANUP_FAILED, primary_reason=primary_reason
            ) from None
        self.content = None

    def idle(self, *, intentional=False, retire_owner=False, primary_reason=None):
        self.clear(retire_owner=retire_owner, primary_reason=primary_reason)
        if intentional and self.static:
            self.static.reset()
        self.current = None
        self.remaining = None
        self.retry_previous = False
        self.failures = 0
        self.retry_at = self.clock() + BACKOFF_SECONDS
        self.report(
            "idle" if intentional else "degraded",
            "idle" if intentional else "unavailable",
        )

    def settle_unavailable_plan(self):
        eligibility = self.configuration().eligibility
        changed = self.discard_stale_epoch()
        if eligibility == Eligibility.READY:
            return changed
        self.idle(intentional=eligibility == Eligibility.IDLE)
        return True

    def discard_stale_epoch(self):
        if self.epoch is self.planner.epoch:
            return False
        if self.content is not None or (self.static and self.static.saver):
            self.clear()
        if self.static:
            # Selection invalidates logical steps, not physical exposure to the
            # same content under the replacement Sequence.
            if self.static.setup_step is not None:
                self.static.setup_step = None
                self.static.waking = True
            self.static.forward = None
            self.static.interrupted_web = None
        # Epoch ownership outlives reverse intent, including the final cooldown.
        self.epoch = self.planner.epoch
        self.retry_previous = False
        self.retry_at = 0.0
        self.current = None
        self.remaining = None
        self.failures = 0
        self.report("idle", "suppressed" if self.suppressed else "idle")
        return True

    def failed(self, error):
        if error.outcome == Outcome.CLEANUP_FAILED:
            raise error
        if (
            self.static
            and self.content is not None
            and not self.paused
            and self.current.kind == "web_view"
            and error.primary_reason == Failure.BROWSER_EXITED
        ):
            self.static.interrupted_web = self.current
        self.clear(primary_reason=error.primary_reason or error.outcome)
        if error.outcome == Outcome.CANCELLED:
            # Keep the current identity for a state command's re-presentation.
            self.report("idle", "cancelled")
            return
        if self.scheduled_saver:
            self.saver_retry = self.clock() + BACKOFF_SECONDS
            self.admission("scheduled")
            self.report("degraded", "unavailable")
            return
        reason = (
            error.primary_reason
            if self.current and self.current.kind == "video"
            else None
        )
        if not (self.static and self.static.exposure.key is not None):
            self.current = None
        self.remaining = None
        self.failures += 1
        self.report("degraded", reason or "unavailable")
        if self.failures >= FAILURE_LIMIT:
            self.backoff()

    @property
    def attempts_left(self):
        return FAILURE_LIMIT - self.failures

    def backoff(self):
        self.retry_at = self.clock() + BACKOFF_SECONDS
        self.failures = 0

    def advance(self, direction, cancelled, *, automatic=False):
        running_video = (
            self.content is not None
            and self.current.kind == "video"
            and not self.paused
        )
        if self.static and (not running_video or self.current.layers):
            return self.static.advance(self, direction, cancelled, automatic=automatic)
        if direction == "previous":
            return self.previous(cancelled)
        self.retry_previous = False
        return self.apply_plan(self.planner.next(), cancelled)

    def previous(self, cancelled):
        if self.retry_at > self.clock():
            # A command can observe a replacement before the normal retry wake.
            # Do not advance the reverse cursor while its cooldown is still valid.
            try:
                self.configuration()
            except (DatabaseError, SQLAlchemyError):
                return Outcome.UNAVAILABLE
            self.discard_stale_epoch()
            return Outcome.CANCELLED if cancelled() else Outcome.UNAVAILABLE
        while not cancelled():
            result = self.planner.previous()
            if self.discard_stale_epoch():
                return Outcome.CANCELLED if cancelled() else Outcome.UNAVAILABLE
            if result.status != PlanStatus.READY:
                if result.status == PlanStatus.HISTORY_BOUNDARY:
                    if self.retry_previous and self.current is None:
                        # Stay black before ordinary fallback can resume.
                        self.retry_at = self.clock() + BACKOFF_SECONDS
                        self.retry_previous = False
                elif result.status == PlanStatus.FAILURE and not cancelled():
                    self.retry_previous = True
                return self.apply_plan(result, cancelled)
            self.retry_previous = True
            try:
                return self.apply_plan(result, cancelled)
            except PresentationError as error:
                if error.outcome != Outcome.UNAVAILABLE:
                    raise
                self.failed(error)
                if self.retry_at > self.clock():
                    return Outcome.UNAVAILABLE
        raise PresentationError(Outcome.CANCELLED)

    def apply_plan(self, result, cancelled):
        self.discard_stale_epoch()
        if result.status == PlanStatus.HISTORY_BOUNDARY:
            return Outcome.UNAVAILABLE
        if result.status == PlanStatus.READY:
            # Planning already moved the cursor. Keep this exact identity even
            # if a state command cancels before presentation starts.
            self.current = result.step
            self.remaining = None
            self.retry_at = 0.0
        if cancelled():
            raise PresentationError(Outcome.CANCELLED)
        if result.status != PlanStatus.READY:
            if (
                result.status == PlanStatus.CONFIGURATION_CHANGED
                or self.settle_unavailable_plan()
            ):
                return Outcome.UNAVAILABLE
            raise PresentationError(Outcome.UNAVAILABLE)
        self.clear()
        return self.present(cancelled)

    def present(self, cancelled):
        # The prior surface is already clear, even if revalidation blocks.
        self.report("presenting", "loading")
        if cancelled():
            raise PresentationError(Outcome.CANCELLED)
        result = self.planner.revalidate(self.current)
        if self.discard_stale_epoch():
            return Outcome.CANCELLED if cancelled() else Outcome.UNAVAILABLE
        if cancelled():
            raise PresentationError(Outcome.CANCELLED)
        if result.status != PlanStatus.READY:
            raise PresentationError(Outcome.UNAVAILABLE)
        if self.static:
            exposure = self.static.exposure
            exposure.refresh(boundary=True)
            if exposure.policy is None and (
                self.current.kind != "video" or self.paused
            ):
                raise PresentationError(Outcome.UNAVAILABLE)
        try:
            presented = self.presenter.show(
                self.current,
                start_paused=self.paused,
                cancelled=cancelled,
                observe_configuration=self.planner.observe_configuration,
            )
        except LaunchPending as pending:
            # The planner already moved. Retry the current step, never next().
            pending.retry = self.present
            raise
        except PresentationError as error:
            # The presenter may have observed a selection we cannot reread.
            # Reconcile before cancellation or ordinary failure can keep old state.
            if (
                error.outcome == Outcome.CLEANUP_FAILED
                or not self.discard_stale_epoch()
            ):
                raise
            return Outcome.CANCELLED if cancelled() else Outcome.UNAVAILABLE
        if cancelled():
            raise PresentationError(Outcome.CANCELLED)
        self.ready(self.current, presented)
        return Outcome.OK

    def ready(self, step, presented, *, renew=False, restore=False):
        self.accept_content(presented.content)
        if not self.content.active or self.content.ended:
            raise PresentationError(Outcome.UNAVAILABLE)
        step = presented.survivors or step
        self.current = step
        self.sequence_instance = (
            None if presented.retired else presented.configuration.sequence.instance
        )
        if not restore:
            self.remaining = dwell_seconds(presented.configuration, step.kind)
            self.nonvideo = (
                dwell_seconds(presented.configuration, "rich") if step.layers else None
            )
        self.updated = self.clock()
        if presented.revealed_at is not None:
            self.updated = presented.revealed_at
            self.account_time()
        self.poll_at = self.updated + VIDEO_POLL_SECONDS
        self.failures = 0
        self.retry_at = 0.0
        self.retry_previous = False
        if self.static:
            self.static.interrupted_web = None
            self.static.exposure.ready(
                presented.static_key, renew=renew, revealed_at=presented.revealed_at
            )
        self.report("paused" if self.paused else "playing", "ready")

    def accept_content(self, content):
        if not isinstance(content, ContentSnapshot):
            raise PresentationError(Outcome.UNAVAILABLE)
        if not content.active and not content.ended:
            raise PresentationError(Outcome.UNAVAILABLE)

        # Only bounded scalars cross into public status, even from a faulty adapter.
        def seconds(value):
            return (
                value
                if type(value) in (int, float) and isfinite(value) and value >= 0
                else None
            )

        if content.video_removed and self.current and self.current.layers:
            original = self.current
            self.current = original.surviving(
                [layer for layer in self.current.layers if layer.kind != "video"]
            )
            self.planner.drop_video(original, self.current)
            self.remaining = self.nonvideo
            if self.static:
                self.static.exposure.video((), False)
        self.observed_ns = monotonic_ns()
        self.content = replace(
            content,
            active=content.active is True,
            ended=content.ended is True,
            position_seconds=seconds(content.position_seconds),
            duration_seconds=seconds(content.duration_seconds),
            seekable=content.seekable is True,
            audio_available=content.audio_available is True,
            muted=content.muted if type(content.muted) is bool else None,
            volume=content.volume
            if type(content.volume) is int and 0 <= content.volume <= 100
            else None,
        )
        if self.content.ended:
            self.sequence_instance = None

    def tick(self, cancelled):
        self.account_time()
        if self.suppressed:
            return None
        if self.scheduled_saver:
            if self.clock() < self.saver_retry:
                return self.saver_retry - self.clock()
            return self.static.scheduled_tick(self, cancelled)
        if self.static:
            return self.static.tick(self, cancelled)
        return self.tick_media(cancelled)

    def tick_media(self, cancelled):
        if self.retry_at > self.clock():
            return self.retry_at - self.clock()
        if self.content is None:
            if self.current is None:
                direction = "previous" if self.retry_previous else "next"
                self.advance(direction, cancelled, automatic=True)
            else:
                self.present(cancelled)
            return 0.0
        video = self.current.kind == "video"
        # A known deadline needs no renderer reply. In particular a media
        # stall at the deadline must not delay retirement of a timed video.
        if not self.paused and self.remaining == 0:
            self.advance("next", cancelled, automatic=True)
            return 0.0
        weather = any(k == "weather" for k, _ in self.content.layers)
        remote = any(
            layer.media and isinstance(layer.media[0][0], str)
            for layer in self.current.layers
        )
        if (video or weather or remote) and self.clock() >= self.poll_at:
            content = self.presenter.snapshot(
                cancelled=cancelled,
                timeout_seconds=None if self.paused else self.remaining,
            )
            self.account_time()
            self.poll_at = self.clock() + (VIDEO_POLL_SECONDS if video or remote else 1)
            if content is not None:
                self.accept_content(content)
                if self.static and any(
                    k == "weather" and s != "unavailable" for k, s in content.layers
                ):
                    exposure = self.static.exposure
                    if ("weather",) not in exposure.starts:
                        exposure.ready(frozenset(exposure.starts) | {("weather",)})
                if self.content.ended:
                    # Canvas has retired the video. Revoke its ticket and
                    # observation before cancellation or planning can delay us.
                    self.report()
            if cancelled():
                return 0.0
        if not self.paused and (self.remaining == 0 or (video and self.content.ended)):
            self.advance("next", cancelled, automatic=True)
            return 0.0
        self.report()
        wait = None if self.paused else self.remaining
        if video or weather or remote:
            poll = max(0.0, self.poll_at - self.clock())
            wait = poll if wait is None else min(wait, poll)
        return wait

    def check_static_owner(self, cancelled):
        if self.static and self.static.saver:
            if self.presenter.snapshot(cancelled=cancelled) is not None:
                self.report()
        elif self.content is not None and self.current.kind != "video":
            content = self.presenter.snapshot(cancelled=cancelled)
            if content is not None:
                self.accept_content(content)
                self.report()

    def _set_output_suppressed(self, value, release_if_ready):
        # A black hold between awake modes must not end static exposure.
        if value is True or value == "hold":
            if self.suppressed and not self.holding:
                return Outcome.OK
            self.admission(None)
            self.clear(retire_owner=True)
            self.suppressed = True
            self.scheduled_saver = False
            self.holding = value == "hold"
            if self.static and not self.holding:
                self.static.reset()
            self.report("idle", "suppressed")
            return Outcome.OK
        if not self.suppressed:
            return Outcome.OK

        def release():
            self.suppressed = False
            self.holding = False
            self.scheduled_saver = value == "screensaver"
            self.saver_retry = 0

        if release_if_ready is None:
            release()
        elif not release_if_ready(release):
            return Outcome.UNAVAILABLE
        if self.scheduled_saver:
            self.admission("scheduled")
        elif self.static:
            self.static.setup_step = self.current
            self.static.waking = self.current is None
        else:
            self.admission("ordinary")
        self.report("idle", "idle")
        return Outcome.OK

    def command(self, name, value, cancelled, *, release_if_ready=None):
        self.account_time()
        if name == "set_output_suppressed":
            return self._set_output_suppressed(value, release_if_ready)
        if self.suppressed or self.scheduled_saver:
            return Outcome.UNAVAILABLE
        if name == "activity":
            return (
                self.static.reveal(self, cancelled)
                if self.static
                else Outcome.UNAVAILABLE
            )
        if name in {"next", "previous"}:
            return self.advance(name, cancelled)
        if name in {"pause", "resume", "toggle_pause"}:
            return self.change_pause(name, cancelled)
        return self.video_command(name, value, cancelled)

    def change_pause(self, name, cancelled):
        paused = not self.paused if name == "toggle_pause" else name == "pause"
        if paused != self.paused:
            self.paused = paused
            if self.content and (self.current.kind == "video" or self.current.layers):
                operation = self.presenter.pause if paused else self.presenter.resume
                self.accept_content(operation(cancelled=cancelled))
                if self.static and self.content.active:
                    exposure = self.static.exposure
                    exposure.refresh(boundary=True)
                    exposure.video(
                        self.current.media, paused and self.current.kind == "video"
                    )
                    if paused and exposure.policy is None:
                        self.clear()
                        self.backoff()
                        self.report("degraded", "unavailable")
                        return Outcome.OK
            self.updated = self.clock()
        if self.static and self.static.saver and name == "toggle_pause":
            self.report()
            return self.static.reveal(self, cancelled)
        if self.content:
            self.report("paused" if self.paused else "playing", "ready")
        else:
            self.report()
        return Outcome.OK

    def video_command(self, name, value, cancelled):
        if not self.content or self.current.kind != "video" or not self.content.active:
            return Outcome.UNAVAILABLE
        if name == "seek_relative":
            available = self.content.seekable
        else:
            available = self.content.audio_available or (
                name == "set_volume"
                and self.content.volume == 0
                and type(value) is int
                and value > 0
            )
        if not available:
            return Outcome.UNAVAILABLE
        operation = getattr(self.presenter, name)
        try:
            content = (
                operation(cancelled=cancelled)
                if value is None
                else operation(value, cancelled=cancelled)
            )
        except PresentationError as error:
            if error.outcome == Outcome.UNAVAILABLE and error.primary_reason is None:
                return Outcome.UNAVAILABLE
            raise
        before = self.content.frame_seconds
        self.accept_content(content)
        if self.content.ended:
            self.report()
            return Outcome.UNAVAILABLE
        if (
            self.static
            and self.paused
            and name == "seek_relative"
            and before is not None
            and self.content.frame_seconds is not None
            and self.content.frame_seconds != before
        ):
            self.static.exposure.video(self.current.media, True, seek=True)
        self.report()
        return Outcome.OK

    def execute(self, operation, cancelled):
        """Contain known content/storage failures; unexpected bugs stay fatal."""
        try:
            return operation(cancelled)
        except (DatabaseError, SQLAlchemyError):
            self.failed(PresentationError(Outcome.UNAVAILABLE))
        except PresentationError as error:
            self.failed(error)
            return error.outcome
        return Outcome.UNAVAILABLE
