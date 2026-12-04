"""Serialized playback execution; order, selection and history stay in #88."""

from dataclasses import replace
from math import isfinite

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.display_planner import PlanStatus
from postcardscene.persistence import DatabaseError
from postcardscene.playback_configuration import Eligibility
from postcardscene.runtime.presentation import (
    ContentSnapshot,
    Outcome,
    PlaybackStatus,
    PresentationError,
)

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
        return type(value) is bool
    if name == "set_volume":
        return type(value) is int and 0 <= value <= 100
    if name == "seek_relative":
        return type(value) in (int, float) and abs(value) <= 3600
    return False


class PlaybackState:
    """Worker-private state. Tests may drive this same seam with a fake clock."""

    def __init__(self, planner, configuration, presenter, clock, publish):
        self.planner = planner
        self.configuration = configuration
        self.presenter = presenter
        self.clock = clock
        self.publish = publish
        self.current = None
        self.content = None
        self.paused = False
        self.suppressed = False
        self.remaining = None
        self.updated = clock()
        self.poll_at = 0.0
        self.retry_at = 0.0
        self.previous_epoch = None
        self.failures = 0
        self.state = "idle"
        self.reason = "idle"

    def report(self, state=None, reason=None):
        if state is not None:
            self.state = state
        if reason is not None:
            self.reason = reason
        step = self.current
        self.publish(
            PlaybackStatus(
                state=self.state,
                reason=self.reason,
                paused=self.paused,
                output_suppressed=self.suppressed,
                sequence_id=step.sequence_id if step else None,
                membership_id=step.membership_id if step else None,
                scene_id=step.scene_id if step else None,
                widget_id=step.widget_id if step else None,
                kind=step.kind if step else None,
                remaining_seconds=self.remaining,
                video=self.content if step and step.kind == "video" else None,
            )
        )

    def account_time(self):
        now = self.clock()
        if self.content is not None and not self.paused and not self.suppressed:
            if self.remaining is not None:
                self.remaining = max(0.0, self.remaining - (now - self.updated))
        self.updated = now

    def clear(self, *, primary_reason=None, retire_owner=False):
        # Retirement must finish even when a newer command cancelled show.
        # The presenter owns a bounded cleanup deadline independent of that token.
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

    def idle(self, *, intentional=False):
        self.clear()
        self.current = None
        self.remaining = None
        self.previous_epoch = None
        self.failures = 0
        self.retry_at = self.clock() + BACKOFF_SECONDS
        self.report(
            "idle" if intentional else "degraded",
            "idle" if intentional else "unavailable",
        )

    def idle_if_unselected(self):
        eligibility = self.configuration().eligibility
        if eligibility == Eligibility.READY:
            return False
        self.idle(intentional=eligibility == Eligibility.IDLE)
        return True

    def discard_stale_previous(self):
        if self.previous_epoch is None or self.previous_epoch is self.planner.epoch:
            return False
        # A fresh epoch cannot exhaust the old history or replay its held target.
        self.previous_epoch = None
        self.current = None
        self.remaining = None
        self.failures = 0
        if not self.idle_if_unselected():
            self.report("degraded", "unavailable")
        return True

    def failed(self, error):
        if error.outcome == Outcome.CLEANUP_FAILED:
            raise error
        self.clear(primary_reason=error.primary_reason or error.outcome)
        if error.outcome == Outcome.CANCELLED:
            # Keep the current identity for a state command's re-presentation.
            self.report("idle", "cancelled")
            return
        reason = (
            error.primary_reason
            if self.current and self.current.kind == "video"
            else None
        )
        self.current = None
        self.remaining = None
        self.failures += 1
        self.report("degraded", reason or "unavailable")
        if self.failures >= FAILURE_LIMIT:
            self.retry_at = self.clock() + BACKOFF_SECONDS
            self.failures = 0

    def advance(self, direction, cancelled):
        if direction == "previous":
            return self.previous(cancelled)
        self.previous_epoch = None
        return self.apply_plan(self.planner.next(), cancelled)

    def previous(self, cancelled):
        while not cancelled():
            result = self.planner.previous()
            if self.discard_stale_previous():
                return Outcome.UNAVAILABLE
            if result.status != PlanStatus.READY:
                if result.status == PlanStatus.HISTORY_BOUNDARY:
                    if self.previous_epoch is not None and self.current is None:
                        # Stay black before ordinary fallback can resume.
                        self.retry_at = self.clock() + BACKOFF_SECONDS
                        self.previous_epoch = None
                elif result.status == PlanStatus.FAILURE and not cancelled():
                    self.previous_epoch = self.planner.epoch
                return self.apply_plan(result, cancelled)
            self.previous_epoch = self.planner.epoch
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
            if self.idle_if_unselected():
                return Outcome.UNAVAILABLE
            raise PresentationError(Outcome.UNAVAILABLE)
        self.clear()
        if self.suppressed:
            self.report("idle", "suppressed")
            return Outcome.OK
        return self.present(cancelled)

    def present(self, cancelled):
        if cancelled():
            raise PresentationError(Outcome.CANCELLED)
        result = self.planner.revalidate(self.current)
        if self.discard_stale_previous():
            return Outcome.UNAVAILABLE
        if cancelled():
            raise PresentationError(Outcome.CANCELLED)
        if result.status != PlanStatus.READY:
            raise PresentationError(Outcome.UNAVAILABLE)
        self.report("presenting", "loading")
        presented = self.presenter.show(
            self.current, start_paused=self.paused, cancelled=cancelled
        )
        if cancelled():
            raise PresentationError(Outcome.CANCELLED)
        self.accept_content(presented.content)
        if not self.content.active or self.content.ended:
            raise PresentationError(Outcome.UNAVAILABLE)
        self.remaining = dwell_seconds(presented.configuration, self.current.kind)
        self.updated = self.clock()
        self.poll_at = self.updated + VIDEO_POLL_SECONDS
        self.failures = 0
        self.previous_epoch = None
        self.report("paused" if self.paused else "playing", "ready")
        return Outcome.OK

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

    def tick(self, cancelled):
        self.account_time()
        if self.suppressed:
            return None
        if self.retry_at > self.clock():
            return self.retry_at - self.clock()
        if self.content is None:
            if self.current is None:
                direction = "previous" if self.previous_epoch is not None else "next"
                self.advance(direction, cancelled)
            else:
                self.present(cancelled)
            return 0.0
        video = self.current.kind == "video"
        # A known deadline needs no renderer reply. In particular a media
        # stall at the deadline must not delay retirement of a timed video.
        if not self.paused and self.remaining == 0:
            self.advance("next", cancelled)
            return 0.0
        if video and self.clock() >= self.poll_at:
            content = self.presenter.snapshot(
                cancelled=cancelled,
                timeout_seconds=None if self.paused else self.remaining,
            )
            self.account_time()
            self.poll_at = self.clock() + VIDEO_POLL_SECONDS
            if content is not None:
                self.accept_content(content)
            if cancelled():
                return 0.0
        if not self.paused and (self.remaining == 0 or (video and self.content.ended)):
            self.advance("next", cancelled)
            return 0.0
        self.report()
        wait = None if self.paused else self.remaining
        if video:
            poll = max(0.0, self.poll_at - self.clock())
            wait = poll if wait is None else min(wait, poll)
        return wait

    def check_static_owner(self, cancelled):
        if self.content is not None and self.current.kind != "video":
            content = self.presenter.snapshot(cancelled=cancelled)
            if content is not None:
                self.accept_content(content)

    def command(self, name, value, cancelled):
        self.account_time()
        if name in {"next", "previous"}:
            return self.advance(name, cancelled)
        if name == "set_output_suppressed":
            if value == self.suppressed:
                return Outcome.OK
            if value:
                self.clear(retire_owner=True)
            self.suppressed = value
            self.report("idle", "suppressed" if value else "idle")
            return Outcome.OK
        if name in {"pause", "resume", "toggle_pause"}:
            paused = not self.paused if name == "toggle_pause" else name == "pause"
            if paused != self.paused:
                self.paused = paused
                if self.content and self.current.kind == "video":
                    operation = (
                        self.presenter.pause if paused else self.presenter.resume
                    )
                    self.accept_content(operation(cancelled=cancelled))
                self.updated = self.clock()
            if self.content:
                self.report("paused" if self.paused else "playing", "ready")
            else:
                self.report()
            return Outcome.OK
        return self.video_command(name, value, cancelled)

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
        self.accept_content(content)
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
