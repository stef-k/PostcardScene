"""One worker-owned V0 presenter over the trusted Canvas and isolated web."""

from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.graphics._capability import CapabilityError
from postcardscene.graphics.chromium import ChromiumError, Failure, VideoCommand
from postcardscene.graphics.surfaces import ContentClass
from postcardscene.image_delivery import ImageDeliveryError
from postcardscene.image_frame_context import capture_image_source
from postcardscene.image_renderer import ImageRenderer, ImageRendererError
from postcardscene.image_selection import (
    IMAGE_WIDGET_KINDS,
    build_image_frame,
    get_selected_image,
    resolve_image_context,
)
from postcardscene.persistence import DatabaseError
from postcardscene.playback_configuration import Eligibility, read_active_sequence
from postcardscene.runtime.canvas_video import CanvasVideo
from postcardscene.runtime.presentation import (
    CanvasPublication,
    ContentSnapshot,
    Outcome,
    PresentationError,
    PresentedStep,
)
from postcardscene.runtime.rich_canvas import RichCanvas, read_target
from postcardscene.video_delivery import VideoError
from postcardscene.video_file import VideoFileError, VideoSource, capture_video_source
from postcardscene.video_selection import SelectedVideo, read_selected_video
from postcardscene.web_renderer import WebRenderer, WebRendererError
from postcardscene.web_selection import WebTarget, read_web_target


def _read_image(session, step):
    context = resolve_image_context(session, step.widget_id)
    if context.widget_kind != step.kind or not 1 <= len(step.media) <= 2:
        raise PresentationError(Outcome.UNAVAILABLE)
    images = [
        get_selected_image(session, step.widget_id, *identity)
        for identity in step.media
    ]
    if any(image is None for image in images):
        raise PresentationError(Outcome.UNAVAILABLE)
    frame, count = build_image_frame(step.kind, context.fit, *images)
    if count != len(images):
        # A historical pair is indivisible. No replacement lookahead or fallback.
        raise PresentationError(Outcome.UNAVAILABLE)
    return frame, capture_image_source(session, frame)


@dataclass(frozen=True, repr=False)
class _VideoTarget:
    selected: SelectedVideo
    source: VideoSource
    audio_volume: int | None


def _read_video(session, step):
    if len(step.media) != 1:
        raise PresentationError(Outcome.UNAVAILABLE)
    context, selected = read_selected_video(session, step.widget_id, *step.media[0])
    if selected is None:
        raise PresentationError(Outcome.UNAVAILABLE)
    return _VideoTarget(
        selected,
        capture_video_source(session, selected),
        context.volume if context.audio_enabled else None,
    )


def _read_target(database, step, observe_configuration):
    try:
        with database.transaction() as session:
            config = read_active_sequence(session, membership_id=step.membership_id)
            if (
                (observe_configuration is not None and observe_configuration(config))
                or config.eligibility != Eligibility.READY
                or config.sequence.id != step.sequence_id
                or config.scene.id != step.scene_id
                or config.scene.widget_id != step.widget_id
            ):
                raise PresentationError(Outcome.UNAVAILABLE)
            if step.kind in IMAGE_WIDGET_KINDS:
                return config, _read_image(session, step)
            if step.kind == "video":
                return config, _read_video(session, step)
            if step.kind == "web_view" and not step.media:
                return config, read_web_target(session, step.widget_id)
            raise PresentationError(Outcome.UNAVAILABLE)
    except (
        DatabaseError,
        SQLAlchemyError,
        ImageDeliveryError,
        VideoFileError,
        ValueError,
    ):
        raise PresentationError(Outcome.UNAVAILABLE) from None


def _check_cancelled(cancelled):
    if cancelled():
        raise PresentationError(Outcome.CANCELLED)


def _static_key(step, target, paused):
    if isinstance(target, WebTarget):
        return "web_view", target.url
    if step.kind == "video":
        return ("video", step.media) if paused else None
    return "image", step.media


class ScenePresenter:
    """All calls are serialized by PlaybackWorker. No managed launch here."""

    def __init__(self, database, path_policy, surfaces, *, hdmi_card=None):
        self._database = database
        self._policy = path_policy
        self._surfaces = surfaces
        self._image = ImageRenderer(surfaces)
        self._web = WebRenderer(surfaces)
        self._rich = RichCanvas(surfaces, hdmi_card=hdmi_card)
        self._video = CanvasVideo(surfaces, hdmi_card=hdmi_card)
        self._rich_active = False
        self._video_active = False
        self._ready = False
        self._cleanup_failed = False

    def show(
        self, step, *, start_paused, cancelled, observe_configuration=None, attempt=None
    ):
        self._require_usable()
        _check_cancelled(cancelled)
        content = (
            ContentClass.UNTRUSTED_WEB
            if step.kind == "web_view"
            else ContentClass.TRUSTED_IMAGE
        )
        with self._surfaces.launch_priority(content):
            if step.layers:
                return self._show_rich(
                    step, start_paused, cancelled, observe_configuration, attempt
                )
            return self._show(
                step, content, start_paused, cancelled, observe_configuration, attempt
            )

    def _show_rich(self, step, paused, cancelled, observe, attempt):
        if attempt:
            attempt.before_handover()
        self._stop()
        try:
            self._rich_active = True
            shown = self._rich.show_scene(
                step,
                lambda: read_target(self._database, step, observe),
                self._policy,
                paused,
                cancelled,
                attempt,
            )
            _check_cancelled(cancelled)
            self._ready = True
            return shown
        except VideoError as error:
            self._presentation_failed(error)
        except PresentationError as error:
            self._stop(primary_reason=error.outcome)
            raise

    def _show(
        self, step, content, start_paused, cancelled, observe_configuration, attempt
    ):
        handed_over = False
        try:
            retiring = (
                step.kind == "video"
                or self._rich_active
                or self._video_active
                or self._surfaces.active not in (ContentClass.NONE, content)
            )
            if attempt is not None:
                config, target = _read_target(
                    self._database, step, observe_configuration
                )
                self._preflight(
                    attempt, _static_key(step, target, start_paused), retained=True
                )
            _check_cancelled(cancelled)
            if attempt is not None:
                attempt.before_handover()
            handed_over = True
            self._ready = False
            if retiring:
                self._stop()
                _check_cancelled(cancelled)
            if retiring or attempt is None:
                config, target = _read_target(
                    self._database, step, observe_configuration
                )
            key = _static_key(step, target, start_paused)
            self._preflight(attempt, key, retained=False)
            _check_cancelled(cancelled)

            def read_final_target():
                nonlocal config
                config, latest = _read_target(
                    self._database, step, observe_configuration
                )
                return latest

            if isinstance(target, WebTarget):

                def authorize_web():
                    nonlocal key, target
                    target = read_final_target()
                    key = _static_key(step, target, start_paused)
                    self._preflight(attempt, key, retained=False)
                    _check_cancelled(cancelled)
                    return target

                self._web.show(
                    target,
                    cancelled=cancelled,
                    authorize=authorize_web if attempt else None,
                    authorize_resume=attempt.authorize_resume if attempt else None,
                )
                if attempt is not None and attempt.recover_web:
                    # Compare with the target authorized for the successful navigation.
                    if read_final_target() != target:
                        raise PresentationError(Outcome.UNAVAILABLE)
                snapshot = ContentSnapshot()
            else:
                publication = self._publication(attempt, key, target, read_final_target)
                snapshot = self._present_media(
                    target, start_paused, cancelled, publication
                )
            _check_cancelled(cancelled)
        except (ImageRendererError, WebRendererError, VideoError) as error:
            self._presentation_failed(error)
        except PresentationError as error:
            if error.outcome != Outcome.CLEANUP_FAILED and (
                handed_over or (attempt is None and not error.retained)
            ):
                self._stop(primary_reason=error.primary_reason or error.outcome)
            if not handed_over and attempt is not None:
                error.retained = True
            raise
        self._ready = True
        # A short clip can retire after its first frame, before show returns.
        # Keep the ready frame for normal EOF progression, never as live evidence.
        return PresentedStep(
            snapshot, config, key, retired=self._surfaces.active == ContentClass.NONE
        )

    @staticmethod
    def _preflight(attempt, key, *, retained):
        if attempt is not None and not attempt.permits(key):
            raise PresentationError(Outcome.UNAVAILABLE, retained=retained)

    @staticmethod
    def _publication(attempt, key, prepared, read_final_target):
        if attempt is None:
            return None
        limit = attempt.limit(key)
        held = limit is not None
        if not held and not attempt.authorize_resume:
            return None

        def authorize(reveal_end):
            if read_final_target() != prepared:
                raise PresentationError(Outcome.UNAVAILABLE)
            if held:
                attempt.authorize(reveal_end)

        # A new identity has only the controller's one-second reveal deadline.
        return CanvasPublication(
            limit if held else float("inf"),
            attempt.clock,
            authorize,
            authorize_resume=attempt.authorize_resume,
        )

    def _present_media(self, target, start_paused, cancelled, publication):
        # The adapters blank same-owner content before navigating. Image delivery
        # is already retired on readiness, but the decoded document stays visible.
        if isinstance(target, _VideoTarget):
            # C1's decoded image can be blanked in place. Transitioning into
            # or out of video retires the whole browser and delivery authority.
            self._video_active = True
            return self._video.show(
                target.selected,
                target.source,
                self._policy,
                audio_volume=target.audio_volume,
                start_paused=start_paused,
                cancelled=cancelled,
                **({"publication": publication} if publication is not None else {}),
            )
        else:
            frame, source = target
            self._image.show(
                frame,
                source,
                self._policy,
                cancelled=cancelled,
                **({"publication": publication} if publication is not None else {}),
            )
        return ContentSnapshot()

    def saver_delay(self):
        from time import monotonic

        return max(0, self._saver.poll_at - monotonic())

    def poll_saver(self, *, cancelled):
        try:
            with self._surfaces.operation(ContentClass.TRUSTED_IMAGE) as browser:
                self._saver.update(browser, cancelled)
        except (ChromiumError, CapabilityError) as error:
            self._presentation_failed(error)

    def show_saver(self, timezone, *, cancelled, authorize=None):
        from .weather import UtilityView

        self._saver = UtilityView(self._database, self._rich.connections)
        self._require_usable()
        _check_cancelled(cancelled)
        try:
            with self._surfaces.launch_priority(ContentClass.TRUSTED_IMAGE):
                self._stop()
                with self._surfaces.operation(ContentClass.TRUSTED_IMAGE) as browser:
                    browser.show_utility(
                        timezone, cancelled=cancelled, authorize=authorize
                    )
                    self._saver.update(browser, cancelled)
                _check_cancelled(cancelled)
        except (ChromiumError, CapabilityError) as error:
            self._presentation_failed(error)
        except PresentationError as error:
            self._stop(primary_reason=error.outcome)
            raise
        self._ready = True

    def update_saver(self, timezone, *, cancelled):
        self._require_usable()
        try:
            with self._surfaces.operation(ContentClass.TRUSTED_IMAGE) as browser:
                browser.update_utility(timezone, cancelled=cancelled)
        except (ChromiumError, CapabilityError) as error:
            self._presentation_failed(error)

    def _presentation_failed(self, error):
        reason = error.reason
        if error.cleanup_failed or reason == Outcome.CLEANUP_FAILED:
            self._fatal_cleanup(reason)
        outcome = (
            Outcome.CANCELLED if reason == Outcome.CANCELLED else Outcome.UNAVAILABLE
        )
        self._stop(primary_reason=reason)
        raise PresentationError(outcome, primary_reason=reason) from None

    def clear(self, *, cancelled):
        """Retire the document to black regardless of command cancellation."""
        self._require_usable()
        if not self._ready:
            return
        self._ready = False
        if self._video_active or self._rich_active:
            self._stop()
            return
        renderer = (
            self._image
            if self._surfaces.active == ContentClass.TRUSTED_IMAGE
            else self._web
        )
        try:
            renderer.clear(cancelled=lambda: False)
        except (ImageRendererError, WebRendererError) as error:
            if error.cleanup_failed or error.reason == Outcome.CLEANUP_FAILED:
                self._fatal_cleanup(error.reason)
            # If blanking failed but retirement succeeded, compositor black is
            # just as safe. Stop any remaining owner before reporting success.
            self._stop(primary_reason=error.reason)

    def stop(self):
        self._stop()

    def _stop(self, *, primary_reason=None):
        self._ready = False
        try:
            self._surfaces.stop()
        except CapabilityError:
            self._fatal_cleanup(primary_reason)
        self._rich_active = False
        self._video_active = False

    def _fatal_cleanup(self, primary_reason):
        self._cleanup_failed = True
        raise PresentationError(
            Outcome.CLEANUP_FAILED, primary_reason=primary_reason
        ) from None

    def reset_panels(self):
        self._rich.positions = {}

    def bind_connections(self, owner):
        self._rich.connections = owner

    def _require_usable(self):
        if self._cleanup_failed:
            self._fatal_cleanup(None)

    def snapshot(self, *, cancelled, timeout_seconds=None):
        self._require_usable()
        if self._video_active or self._rich_active:
            try:
                return (self._rich if self._rich_active else self._video).transport(
                    VideoCommand.STATUS,
                    cancelled=cancelled,
                    timeout_seconds=timeout_seconds,
                )
            except VideoError as error:
                self._presentation_failed(error)
        if cancelled():
            return None
        if self._ready:
            try:
                with self._surfaces.operation(self._surfaces.active) as browser:
                    exited = browser.browser_exited()
            except ChromiumError as error:
                self._presentation_failed(error)
            if exited:
                self._stop(primary_reason=Failure.BROWSER_EXITED)
                raise PresentationError(
                    Outcome.UNAVAILABLE, primary_reason=Failure.BROWSER_EXITED
                )
        return ContentSnapshot(active=self._ready)

    def pause(self, *, cancelled):
        return self._transport(VideoCommand.PAUSE, cancelled=cancelled)

    def resume(self, *, cancelled):
        return self._transport(VideoCommand.PLAY, cancelled=cancelled)

    def _transport(self, command, value=None, *, cancelled):
        self._require_usable()
        if self._video_active and cancelled():
            self._stop(primary_reason=Outcome.CANCELLED)
            raise PresentationError(Outcome.CANCELLED)
        _check_cancelled(cancelled)
        flow = command in (VideoCommand.PAUSE, VideoCommand.PLAY)
        if self._video_active or self._rich_active:
            try:
                content = (self._rich if self._rich_active else self._video).transport(
                    command, value, cancelled=cancelled
                )
            except VideoError as error:
                self._presentation_failed(error)
            # Even an unavailable seek or audio command can discover EOF.
            if content is not None:
                return content
        if flow:
            # Pause/Resume are logical for static content, never page controls.
            return ContentSnapshot(active=self._ready)
        raise PresentationError(Outcome.UNAVAILABLE)

    def mute(self, *, cancelled):
        return self._transport(VideoCommand.MUTE, cancelled=cancelled)

    def unmute(self, *, cancelled):
        return self._transport(VideoCommand.UNMUTE, cancelled=cancelled)

    def seek_relative(self, seconds, *, cancelled):
        return self._transport(VideoCommand.SEEK, seconds, cancelled=cancelled)

    def set_volume(self, volume, *, cancelled):
        return self._transport(VideoCommand.SET_VOLUME, volume, cancelled=cancelled)
