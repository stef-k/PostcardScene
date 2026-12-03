"""Serialized media transport beneath the one trusted Canvas surface."""

from dataclasses import dataclass
from time import monotonic, sleep

from postcardscene.graphics._capability import CapabilityError, Deadline
from postcardscene.graphics.chromium import ChromiumError, Failure, VideoCommand
from postcardscene.graphics.chromium._video import valid_delta, valid_sink, valid_volume
from postcardscene.graphics.surfaces import ContentClass
from postcardscene.runtime.presentation import ContentSnapshot
from postcardscene.video_delivery import VideoDelivery, VideoError, VideoFailure

_CANVAS = ContentClass.TRUSTED_IMAGE
_BROWSER_FAILURES = {
    Failure.CANCELLED: VideoFailure.CANCELLED,
    Failure.NAVIGATION_TIMEOUT: VideoFailure.TIMEOUT,
    "timeout": VideoFailure.TIMEOUT,
    "content_busy": VideoFailure.BROWSER,
    "cleanup_failed": VideoFailure.CLEANUP_FAILED,
}


@dataclass(frozen=True, repr=False)
class IntendedAudioOutput:
    """Host-qualified Chromium sink for this exact loopback origin/profile."""

    port: int
    sink_id: str

    def __post_init__(self):
        if (
            type(self.port) is not int
            or not 1024 <= self.port <= 65535
            or self.sink_id is None
            or not valid_sink(self.sink_id)
        ):
            raise ValueError("Invalid intended Chromium audio output.")


def _mapped(error):
    failure = VideoError(_BROWSER_FAILURES.get(error.reason, VideoFailure.BROWSER))
    failure.cleanup_failed = error.cleanup_failed
    return failure


def _remaining(deadline):
    deadline.check()
    return max(0.001, deadline.end - monotonic())


def _seconds(value):
    return value if type(value) in (float, int) and 0 <= value < float("inf") else None


def _snapshot(state):
    ended = state["ended"]
    audio = not ended and state["audio"]
    return ContentSnapshot(
        active=not ended,
        ended=ended,
        position_seconds=_seconds(state.get("position")),
        duration_seconds=_seconds(state.get("duration")),
        seekable=not ended and state["seekable"],
        audio_available=audio,
        muted=state["muted"] if audio else None,
        volume=state["volume"] if audio else None,
    )


def _check_state(state):
    flags = (
        "accepted",
        "playing",
        "paused",
        "seeking",
        "ended",
        "noVideo",
        "seekable",
        "audio",
    )
    if any(type(state.get(name)) is not bool for name in flags):
        raise VideoError(VideoFailure.BROWSER)
    if type(state.get("frames")) is not int or not 0 <= state["frames"] < 2**53:
        raise VideoError(VideoFailure.BROWSER)
    if state["audio"] and (
        type(state.get("muted")) is not bool or not valid_volume(state.get("volume"))
    ):
        raise VideoError(VideoFailure.BROWSER)
    code = state.get("error")
    if code == 2:
        raise VideoError(VideoFailure.SOURCE)
    if code == 3:
        raise VideoError(VideoFailure.DECODE)
    if code == 4 or state["noVideo"]:
        raise VideoError(VideoFailure.UNSUPPORTED)
    if code != 0:
        raise VideoError(VideoFailure.BROWSER)


class CanvasVideo:
    def __init__(
        self,
        surfaces,
        *,
        audio_output=None,
        timeout_seconds=10.0,
        stall_seconds=10.0,
    ):
        if audio_output is not None and not isinstance(
            audio_output, IntendedAudioOutput
        ):
            raise ValueError("Invalid intended Chromium audio output.")
        self._surfaces = surfaces
        self._audio_output = audio_output
        self._timeout = timeout_seconds
        self._stall = stall_seconds
        self._delivery = None
        self._paused = False
        self._progress = None
        self._end = None

    def show(self, selected, source, policy, audio, *, start_paused, cancelled):
        deadline = Deadline(self._timeout, cancelled)
        self._end = None
        try:
            with self._surfaces.operation(
                _CANVAS, retire_delivery=self._close
            ) as browser:
                self._delivery = VideoDelivery()
                output = self._audio_output if audio.audio_enabled else None
                self._delivery.start(
                    selected,
                    source,
                    policy,
                    deadline,
                    port=output.port if output else 0,
                )
                browser.blank(cancelled=cancelled, timeout_seconds=_remaining(deadline))
                browser.navigate_frame(
                    self._delivery.url,
                    cancelled=cancelled,
                    timeout_seconds=_remaining(deadline),
                )
                audio_sink = (
                    output.sink_id
                    if output and self._delivery.port == output.port
                    else None
                )
                state = self._request(
                    browser, deadline, VideoCommand.PREPARE, (audio.volume, audio_sink)
                )
                state = self._wait(
                    browser, deadline, state, lambda state: state["frames"] > 0
                )
                if not state["paused"] or state["ended"]:
                    raise VideoError(VideoFailure.BROWSER)
                ready = _snapshot(state)
                self._paused = start_paused
                if not start_paused:
                    state = self._play(browser, deadline)
                self._reset_progress(state)
            if state["ended"]:
                # The decoded frame was authoritative before this very short
                # clip ended. Retire now and report its real EOF on the first poll.
                self._finish(state)
                return ready
            return _snapshot(state)
        except VideoError:
            raise
        except (ChromiumError, CapabilityError) as error:
            raise _mapped(error) from None

    def _request(self, browser, deadline, command=VideoCommand.STATUS, value=None):
        self._delivery.check()
        state = browser.control_video(
            self._delivery.url,
            command,
            value,
            cancelled=deadline.cancelled,
            timeout_seconds=min(1.0, _remaining(deadline)),
        )
        self._delivery.check()
        deadline.check()
        _check_state(state)
        return state

    def _wait(self, browser, deadline, state, ready):
        while not state["ended"] and not ready(state):
            sleep(deadline.check())
            state = self._request(browser, deadline)
        return state

    def _play(self, browser, deadline):
        state = self._request(browser, deadline, VideoCommand.PLAY)
        return self._wait(browser, deadline, state, lambda state: state["playing"])

    def _reset_progress(self, state):
        self._progress = _seconds(state.get("frameTime")), monotonic()

    def _check_progress(self, state):
        frame_time, last = self._progress
        if self._paused or frame_time != _seconds(state.get("frameTime")):
            self._reset_progress(state)
        elif monotonic() - last >= self._stall:
            raise VideoError(VideoFailure.TIMEOUT)

    def _seek(self, browser, deadline, state, delta):
        before = state["frames"]
        result = self._request(browser, deadline, VideoCommand.SEEK, delta)
        if result["accepted"] and result["seeking"]:
            result = self._wait(
                browser,
                deadline,
                result,
                lambda state: not state["seeking"] and state["frames"] > before,
            )
        return result

    def transport(self, command, value=None, *, cancelled):
        """None means unavailable control, not a media/cleanup failure."""
        if self._end is not None:
            return self._end
        if self._delivery is None:
            return None
        if command == VideoCommand.SEEK and not valid_delta(value):
            return None
        if command == VideoCommand.VOLUME and not valid_volume(value):
            return None
        deadline = Deadline(self._timeout, cancelled)
        try:
            with self._surfaces.operation(_CANVAS) as browser:
                state = self._request(browser, deadline)
                if not state["ended"]:
                    state = self._apply(browser, deadline, state, command, value)
            if state["ended"]:
                return self._finish(state)
            return _snapshot(state) if state["accepted"] else None
        except VideoError:
            raise
        except (ChromiumError, CapabilityError) as error:
            raise _mapped(error) from None

    def _finish(self, state):
        self._surfaces.stop()
        self._end = _snapshot(state)
        return self._end

    def _apply(self, browser, deadline, state, command, value):
        if command == VideoCommand.STATUS:
            self._check_progress(state)
            return state
        if command == VideoCommand.PLAY:
            state = self._play(browser, deadline)
            self._paused = False
        elif command == VideoCommand.SEEK:
            state = self._seek(browser, deadline, state, value)
        else:
            state = self._request(browser, deadline, command, value)
            if command == VideoCommand.PAUSE:
                self._paused = True
        if state["accepted"] and command in (
            VideoCommand.PLAY,
            VideoCommand.PAUSE,
            VideoCommand.SEEK,
        ):
            self._reset_progress(state)
        return state

    def _close(self):
        if self._delivery is not None:
            self._delivery.close()
            self._delivery = None
