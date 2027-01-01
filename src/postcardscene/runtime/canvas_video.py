"""Serialized media transport beneath the one trusted Canvas surface."""

from time import monotonic, sleep

from postcardscene.graphics._capability import CapabilityError, Deadline
from postcardscene.graphics.chromium import ChromiumError, Failure, VideoCommand
from postcardscene.graphics.chromium._video import valid_delta, valid_volume
from postcardscene.graphics.hdmi_audio import hdmi_audio_ready, hdmi_pcm_owner
from postcardscene.graphics.surfaces import ContentClass
from postcardscene.runtime.presentation import ContentSnapshot
from postcardscene.video_delivery import VideoDelivery, VideoError, VideoFailure

_CANVAS = ContentClass.TRUSTED_IMAGE
_REQUEST_SECONDS = 1.0
_AUDIO_CONTROLS = (VideoCommand.MUTE, VideoCommand.UNMUTE, VideoCommand.SET_VOLUME)
_BROWSER_FAILURES = {
    Failure.CANCELLED: VideoFailure.CANCELLED,
    Failure.NAVIGATION_TIMEOUT: VideoFailure.TIMEOUT,
    Failure.VIDEO_TIMEOUT: VideoFailure.TIMEOUT,
    "timeout": VideoFailure.TIMEOUT,
    "content_busy": VideoFailure.BROWSER,
    "cleanup_failed": VideoFailure.CLEANUP_FAILED,
}


def _mapped(error):
    failure = VideoError(_BROWSER_FAILURES.get(error.reason, VideoFailure.BROWSER))
    failure.cleanup_failed = error.cleanup_failed
    return failure


def _remaining(deadline):
    remaining = deadline.end - monotonic()
    deadline.check()
    return remaining


def _seconds(value):
    return value if type(value) in (float, int) and 0 <= value < float("inf") else None


def _snapshot(state, audio_verified=False):
    ended = state["ended"]
    audio = not ended and audio_verified and state["audioAvailable"]
    return ContentSnapshot(
        active=not ended,
        ended=ended,
        position_seconds=_seconds(state.get("position")),
        duration_seconds=_seconds(state.get("duration")),
        seekable=not ended and state["seekable"],
        audio_available=audio,
        muted=state["muted"] if audio else None,
        # Chrome does not open a PCM at initial volume 0. Permit one increase
        # on an armed track without advertising a verified audio route.
        volume=state.get("volume") if audio or state.get("volume") == 0 else None,
        frame_seconds=_seconds(state.get("frameTime")),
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
        "audioAvailable",
    )
    if any(type(state.get(name)) is not bool for name in flags):
        raise VideoError(VideoFailure.BROWSER)
    if type(state.get("frames")) is not int or not 0 <= state["frames"] < 2**53:
        raise VideoError(VideoFailure.BROWSER)
    if state["audioAvailable"]:
        if type(state.get("muted")) is not bool or not valid_volume(
            state.get("volume")
        ):
            raise VideoError(VideoFailure.BROWSER)
    elif state.get("muted") is not None or state.get("volume") is not None:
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
        timeout_seconds=10.0,
        stall_seconds=10.0,
        hdmi_card=None,
    ):
        self._surfaces = surfaces
        self._timeout = timeout_seconds
        self._stall = stall_seconds
        self._hdmi_card = hdmi_card
        self._audio_armed = False
        self._audio_verified = False
        self._delivery = None
        self._paused = False
        self._progress = None
        self._end = None

    def show(
        self,
        selected,
        source,
        policy,
        *,
        start_paused,
        cancelled,
        audio_volume=None,
        publication=None,
    ):
        deadline = Deadline(self._timeout, cancelled)
        self._end = None
        try:
            with self._surfaces.operation(
                _CANVAS, retire_delivery=self._close
            ) as browser:
                if publication is not None and (
                    (not start_paused and publication.authorize_resume is None)
                    or not callable(getattr(browser, "publish_frame", None))
                ):
                    raise VideoError(VideoFailure.BROWSER)
                self._delivery = VideoDelivery()
                self._delivery.start(
                    selected,
                    source,
                    policy,
                    deadline,
                    **({"guarded": True} if publication is not None else {}),
                )
                browser.blank(cancelled=cancelled, timeout_seconds=_remaining(deadline))
                browser.navigate_frame(
                    self._delivery.url,
                    authorize=publication.authorize_resume if publication else None,
                    cancelled=cancelled,
                    timeout_seconds=_remaining(deadline),
                )
                state = self._request(browser, deadline)
                state = self._wait(
                    browser, deadline, state, lambda state: state["frames"] > 0
                )
                if not state["paused"] or state["ended"]:
                    raise VideoError(VideoFailure.BROWSER)
                if audio_volume is not None and hdmi_audio_ready(self._hdmi_card):
                    state = self._request(
                        browser, deadline, VideoCommand.ARM_AUDIO, audio_volume
                    )
                    self._audio_armed = state["accepted"]
                    state = self._check_audio_route(browser, deadline, state)
                ready = _snapshot(state)
                self._paused = start_paused
                if publication is not None:
                    # Reveal the prepared frame while still paused and muted.
                    browser.publish_frame(
                        self._delivery.url, publication, cancelled=cancelled
                    )
                if not start_paused:
                    authorize = publication.authorize_resume if publication else None
                    state = self._play(browser, deadline, authorize=authorize)
                    if not state["ended"]:
                        state = self._check_audio_route(browser, deadline, state)
                self._reset_progress(state)
            if state["ended"]:
                # The decoded frame was authoritative before this very short
                # clip ended. Retire now and report its real EOF on the first poll.
                self._finish(state)
                return ready
            return _snapshot(state, self._audio_verified)
        except VideoError:
            raise
        except (ChromiumError, CapabilityError) as error:
            raise _mapped(error) from None

    def _request(
        self,
        browser,
        deadline,
        command=VideoCommand.STATUS,
        value=None,
        *,
        authorize=None,
    ):
        self._delivery.check()
        state = browser.control_video(
            self._delivery.url,
            command,
            value,
            cancelled=deadline.cancelled,
            authorize=authorize,
            timeout_seconds=min(_REQUEST_SECONDS, _remaining(deadline)),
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

    def _play(self, browser, deadline, *, authorize=None):
        state = self._request(browser, deadline, VideoCommand.PLAY, authorize=authorize)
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

    def transport(self, command, value=None, *, cancelled, timeout_seconds=None):
        """None means unavailable control or a poll interrupted without mutation."""
        if self._end is not None:
            return self._end
        if self._delivery is None:
            return None
        if command == VideoCommand.SEEK and not valid_delta(value):
            return None
        if command == VideoCommand.SET_VOLUME and not valid_volume(value):
            return None
        limit = self._timeout
        if timeout_seconds is not None:
            limit = min(limit, timeout_seconds)
        deadline = Deadline(limit, cancelled)
        timed_poll = timeout_seconds is not None and timeout_seconds <= min(
            self._timeout, _REQUEST_SECONDS
        )
        try:
            with self._surfaces.operation(_CANVAS) as browser:
                state = self._read_transport(browser, deadline, command, timed_poll)
                if state is None:
                    return None
                if not state["ended"]:
                    state = self._check_audio_route(browser, deadline, state)
                    if not self._control_available(state, command, value):
                        return None
                    state = self._apply(browser, deadline, state, command, value)
            if state["ended"]:
                return self._finish(state)
            return _snapshot(state, self._audio_verified) if state["accepted"] else None
        except VideoError:
            raise
        except (ChromiumError, CapabilityError) as error:
            raise _mapped(error) from None

    def _read_transport(self, browser, deadline, command, timed_poll):
        try:
            return self._request(browser, deadline)
        except (ChromiumError, CapabilityError) as error:
            # Only a read may be abandoned. Genuine renderer/storage failures
            # and interrupted mutations still retire the presentation.
            if command == VideoCommand.STATUS and not error.cleanup_failed:
                if error.reason == Failure.CANCELLED or (
                    timed_poll and error.reason in (Failure.VIDEO_TIMEOUT, "timeout")
                ):
                    return None
            raise

    def _finish(self, state):
        self._surfaces.stop()
        self._end = _snapshot(state)
        return self._end

    def _control_available(self, state, command, value):
        return (
            command not in _AUDIO_CONTROLS
            or self._audio_verified
            or (
                command == VideoCommand.SET_VOLUME
                and state.get("volume") == 0
                and value > 0
            )
        )

    def _check_audio_route(self, browser, deadline, state):
        if not self._audio_armed:
            return state
        if not hdmi_audio_ready(self._hdmi_card):
            return self._drop_audio(browser, deadline)
        if not state["audioAvailable"]:
            return state
        pid = hdmi_pcm_owner(self._hdmi_card)
        if pid is not None:
            if not browser.owns_process(pid):
                return self._drop_audio(browser, deadline)
            self._audio_verified = True
        elif not (state["paused"] or state["muted"] or state["volume"] == 0):
            # With audible playback requested, a missing owner may be Chrome's
            # fake output rather than the intended physical PCM.
            self._audio_verified = False
        return state

    def _drop_audio(self, browser, deadline):
        self._audio_armed = False
        self._audio_verified = False
        return self._request(browser, deadline, VideoCommand.DROP_AUDIO)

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
        self._audio_armed = False
        self._audio_verified = False
        if self._delivery is not None:
            self._delivery.close()
            self._delivery = None
