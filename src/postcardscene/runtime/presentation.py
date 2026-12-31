"""Typed, target-free execution boundary for V0 playback."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Callable, Protocol

from postcardscene.display_planner import DisplayStep
from postcardscene.playback_configuration import PlaybackConfiguration


class Outcome(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    CANCELLED = "cancelled"
    CLEANUP_FAILED = "cleanup_failed"
    BUSY = "busy"
    REJECTED = "rejected"


class PresentationError(Exception):
    def __init__(
        self, outcome: Outcome, *, primary_reason: StrEnum | None = None, retained=False
    ):
        self.primary_reason = (
            primary_reason if isinstance(primary_reason, StrEnum) else None
        )
        self.outcome = Outcome(outcome)
        self.retained = retained
        super().__init__(self.outcome.value)


@dataclass(frozen=True)
class ContentSnapshot:
    active: bool = True
    ended: bool = False
    position_seconds: float | None = None
    duration_seconds: float | None = None
    seekable: bool = False
    audio_available: bool = False
    muted: bool | None = None
    volume: int | None = None
    video_removed: bool = False
    layers: tuple = ()
    frame_seconds: float | None = field(default=None, repr=False)


@dataclass(frozen=True)
class PresentedStep:
    """Ready content and the detached configuration used to authorize it."""

    content: ContentSnapshot
    configuration: PlaybackConfiguration
    static_key: tuple | None = field(default=None, repr=False)
    retired: bool = False
    survivors: DisplayStep | None = None
    revealed_at: float | None = None


@dataclass(frozen=True)
class CanvasPublication:
    """Exposure cutoff and one authorization request for the prepared document."""

    end: float
    clock: Callable[[], float]
    authorize: Callable[[float], None]
    authorize_resume: Callable[[], None] | None = None


@dataclass(frozen=True, repr=False)
class StaticAttempt:
    """Private exposure rules for one attempt through the existing presenter."""

    key: tuple | None
    deadline: float | None
    clock: Callable
    authorize: Callable[[float], None]
    before_handover: Callable
    match: str = "either"
    recover_web: bool = False
    authorize_resume: Callable[[], None] | None = None

    cutoff: Callable | None = None

    def limit(self, key):
        if self.cutoff:
            return self.cutoff(key)
        return self.deadline if key is not None and key == self.key else None

    def permits(self, key):
        from postcardscene.runtime.static_protection import keys

        cutoff = self.limit(key)
        if cutoff is not None and self.clock() >= cutoff:
            return False
        same = key is not None and keys(key) == keys(self.key)
        if not same:
            return self.match != "held"
        return (
            self.match != "different"
            and (
                not isinstance(key, tuple)
                or key[0] != "web_view"
                or (self.match == "held" and self.recover_web)
            )
            and self.deadline is not None
            and self.clock() < self.deadline
        )


@dataclass(frozen=True)
class PlaybackStatus:
    admission: object = field(default_factory=object, compare=False, repr=False)
    layers: tuple = ()
    state: str = "idle"
    reason: str = "idle"
    paused: bool = False
    output_suppressed: bool = False
    scheduled_saver: bool = False
    sequence_id: int | None = None
    membership_id: int | None = None
    scene_id: int | None = None
    widget_id: int | None = None
    kind: str | None = None
    remaining_seconds: float | None = None
    video: ContentSnapshot | None = None
    sequence_instance: str | None = field(default=None, repr=False)
    observed_ns: int = field(default=0, compare=False, repr=False)

    @property
    def allows_setup(self) -> bool:
        """Ordinary loading retains setup eligibility within the same input scope."""
        return (
            self.scheduled_saver
            or not self.output_suppressed
            and self.state
            in {
                "idle",
                "presenting",
                "playing",
                "paused",
            }
        )


class Presenter(Protocol):
    """All calls belong to one worker and must bound cancellation and cleanup.

    show re-resolves exact step authority, returns its configuration for dwell,
    and honors start_paused before video can become audible. It passes the
    authoritative read to observe_configuration before any eligibility check.
    An epoch change rejects the presentation and retires the owner.
    clear retires content/audio to safe black; stop fully retires the owner.
    Raise PresentationError with CLEANUP_FAILED if retirement is uncertain.
    Ordinary failures use UNAVAILABLE; cancellation uses CANCELLED.
    No raw target or backend exception is part of this contract.
    """

    def show(
        self,
        step: DisplayStep,
        *,
        start_paused: bool,
        cancelled: Callable[[], bool],
        observe_configuration: Callable[[PlaybackConfiguration], bool],
    ) -> PresentedStep: ...

    def snapshot(
        self, *, cancelled: Callable[[], bool], timeout_seconds: float | None = None
    ) -> ContentSnapshot | None:
        """Read without re-presenting. None means interrupted or dwell budget expired."""
        ...

    def pause(self, *, cancelled: Callable[[], bool]) -> ContentSnapshot: ...

    def resume(self, *, cancelled: Callable[[], bool]) -> ContentSnapshot: ...

    def seek_relative(
        self, seconds: float, *, cancelled: Callable[[], bool]
    ) -> ContentSnapshot: ...

    def mute(self, *, cancelled: Callable[[], bool]) -> ContentSnapshot: ...

    def unmute(self, *, cancelled: Callable[[], bool]) -> ContentSnapshot: ...

    def set_volume(
        self, volume: int, *, cancelled: Callable[[], bool]
    ) -> ContentSnapshot: ...

    def clear(self, *, cancelled: Callable[[], bool]) -> None: ...

    def stop(self) -> None: ...
