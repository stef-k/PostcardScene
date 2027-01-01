"""Prepare and publish one ordered graph on the trusted Chromium surface."""

from copy import deepcopy
from dataclasses import dataclass, field, replace
from time import monotonic, sleep

from sqlalchemy.exc import SQLAlchemyError

from postcardscene import domain as d
from postcardscene import rich_scenes as rich
from postcardscene.graphics._capability import CapabilityError, Deadline
from postcardscene.graphics.chromium import ChromiumError, VideoCommand
from postcardscene.graphics.hdmi_audio import hdmi_audio_ready
from postcardscene.image_frame_context import ImageDeliveryError, capture_image_source
from postcardscene.image_selection import (
    ImageFrame,
    build_image_frame,
    get_selected_image,
)
from postcardscene.persistence import DatabaseError
from postcardscene.playback_client import PHOTO_QUALITY
from postcardscene.playback_configuration import Eligibility, read_active_sequence
from postcardscene.rich_delivery import RichDelivery
from postcardscene.runtime import panels
from postcardscene.runtime.canvas_video import (
    _CANVAS,
    CanvasVideo,
    _mapped,
    _remaining,
    _snapshot,
)
from postcardscene.runtime.presentation import (
    CanvasPublication,
    ContentSnapshot,
    Outcome,
    PresentationError,
    PresentedStep,
)
from postcardscene.runtime.weather import VisibleWeather
from postcardscene.video_delivery import VideoError, VideoFailure
from postcardscene.video_file import VideoFileError, capture_video_source
from postcardscene.video_selection import read_selected_video

MEDIA_FAILURES = (
    VideoFailure.SOURCE,
    VideoFailure.UNSUPPORTED,
    VideoFailure.DECODE,
    VideoFailure.DELIVERY,
)


@dataclass(repr=False)
class Target:
    layers: list
    assets: dict
    fade: bool
    video: tuple | None = None
    volume: int | None = None
    bindings: dict = field(default_factory=dict)
    remote: dict = field(default_factory=dict)

    def stills(self, session, choice, layer):
        selected = [
            get_selected_image(session, choice.widget_id, *identity)
            for identity in choice.media
        ]
        if choice.kind == "photo_strip":
            groups = [[image] for image in selected if image]
        else:
            if not all(selected):
                return
            frame, count = build_image_frame(choice.kind, layer["fit"], *selected)
            if count != len(selected):
                return
            groups = [frame.images]
        for group in groups:
            # Pixel admission waits for verified remote headers in paint order.
            if any(image.size_bytes > 32 << 20 for image in group):
                continue
            source = capture_image_source(
                session, ImageFrame(tuple(group), layer["fit"])
            )
            for image in group:
                path = f"asset/{len(self.assets)}"
                self.assets[path] = (image, source)
                layer["assets"].append(
                    dict(
                        path=path,
                        width=image.display_width,
                        height=image.display_height,
                    )
                )

    def add(self, session, widget, spec, choice):
        layer = dict(
            box=spec["box"],
            opacity=spec["opacity"],
            fit=spec["fit"],
            kind=widget.kind,
            assets=[],
            enabled=False,
        )
        self.layers.append(layer)
        if not choice or not widget.enabled or choice.kind != widget.kind:
            return
        try:
            if "immich" in widget.configuration:
                self.remote[len(self.layers) - 1] = choice
                if widget.kind == "video" and widget.configuration.get("audio_enabled"):
                    self.volume = widget.configuration.get("volume", 50)
            elif widget.kind in ("headlines", "mapped_value"):
                spec = spec["widget"]
                config = spec["configuration"]
                self.bindings[len(self.layers) - 1] = (
                    widget.kind,
                    spec["source"],
                    config.get("second") or config.get("mapping"),
                )
            elif widget.kind == "weather":
                key = spec["widget"]["source"]
                layer["configuration"] = widget.configuration
                self.bindings[len(self.layers) - 1] = (
                    key[:64],
                    key[64:],
                    widget.configuration["units"],
                )
            elif widget.kind == "text_panel":
                layer["body"] = rich.literal(widget.configuration["body"])
            elif widget.kind == "video":
                context, selected = read_selected_video(
                    session, widget.id, *choice.media[0]
                )
                if selected is None:
                    return
                self.video = selected, capture_video_source(session, selected)
                self.volume = context.volume if context.audio_enabled else None
            else:
                self.stills(session, choice, layer)
            layer["enabled"] = True
        except (ValueError, VideoFileError, ImageDeliveryError):
            return


def read_target(database, step, observe):
    try:
        with database.transaction() as session:
            config = read_active_sequence(session, membership_id=step.membership_id)
            if (
                (observe and observe(config))
                or config.eligibility != Eligibility.READY
                or config.sequence.id != step.sequence_id
                or config.scene.id != step.scene_id
                or config.scene.fingerprint != step.fingerprint
            ):
                raise PresentationError(Outcome.UNAVAILABLE)
            scene, ids = rich.read_scene(session, d.get_scene(session, step.scene_id))
            target = Target([], {}, scene["transition"] == "fade")
            choices = {c.widget_id: c for c in step.layers}
            for key, layer in zip(ids, scene["layers"], strict=True):
                target.add(session, d.get_widget(session, key), layer, choices.get(key))
            return config, target
    except (ValueError, SQLAlchemyError, DatabaseError):
        raise PresentationError(Outcome.UNAVAILABLE) from None


VISIBLE = (
    "ready",
    "partial",
    "truncated",
    *PHOTO_QUALITY,
    *("partial_" + q for q in PHOTO_QUALITY),
)


def observations(layers, status):
    """Report Canvas visibility without reselecting media or resetting exposure."""
    for i, (kind, enabled) in enumerate(layers):
        state = status["states"][i]
        if not enabled or (
            kind == "video" and (status["detached"] or state == "covered")
        ):
            state = "unavailable"
        elif kind == "photo_strip" and state == "ready" and len(status["ids"][i]) < 3:
            state = "partial"
        if state in ("ready", "partial") and status.get("quality"):
            quality = status["quality"][i]
            if quality in PHOTO_QUALITY:
                state = ("partial_" if state == "partial" else "") + quality
        yield kind, state


def survivors(config, target, step, status, paused, observed):
    choices = {layer.widget_id: layer for layer in step.layers}
    accepted = []
    keys = set()
    for i, key in enumerate(config.scene.widgets):
        kind, state = observed[i]
        if state == "unavailable":
            if kind in panels.KINDS and key in choices:
                accepted.append(choices[key])
            continue
        paths = status["ids"][i]
        layer = target.layers[i]
        choice = choices[key]
        if kind in panels.KINDS:
            keys.add((kind,))
        elif kind == "text_panel":
            keys.add(("text", layer["body"]))
        elif kind == "video":
            if paused:
                keys.add(("video", choice.media))
        else:
            media = tuple(target.assets[path][0].identity for path in paths)
            keys.update(("photo", identity) for identity in media)
            choice = replace(choice, media=media)
        accepted.append(choice)
    if not accepted or not any(state in VISIBLE for _, state in observed):
        raise PresentationError(Outcome.UNAVAILABLE)
    return step.surviving(accepted), frozenset(keys) or None


class RichCanvas(CanvasVideo):
    connections = None
    remote = None

    def _close(self):
        try:
            if self.remote:
                self.remote.retire()
        finally:
            try:
                super()._close()
            finally:
                # A range handler may have checked its lease just before
                # retirement. Reap the only writer before the final read.
                if self.remote:
                    self.remote.check_movie()

    def show_scene(self, step, read, policy, paused, cancelled, attempt):
        deadline = Deadline(10, cancelled)
        from postcardscene.immich.admission import Admission

        config, target = read()
        if getattr(self, "sequence", None) != config.sequence:
            self.sequence = config.sequence
            self.positions = {}
        self.rotation = panels.Rotation(self.positions, step.fingerprint)
        expected = (config, deepcopy(target))
        admission = Admission(self.connections, deadline)
        if self.remote:
            self._close()
        self.remote = admission
        self._end = None
        self._paused = paused
        self._audio_armed = self._audio_verified = False
        try:
            with self._surfaces.operation(
                _CANVAS, retire_delivery=self._close
            ) as browser:
                self._delivery = RichDelivery()
                self._delivery.prepare_local(policy, target.assets, deadline)
                admission.apply(target, self._delivery)
                fade = (
                    target.fade
                    and not paused
                    and (not attempt or attempt.match == "either")
                )
                self._delivery.launch(
                    policy, target.layers, target.assets, target.video, fade, deadline
                )
                self.url = self._delivery.url
                browser.navigate_frame(
                    self.url,
                    authorize=attempt.authorize_resume if attempt else None,
                    cancelled=cancelled,
                    timeout_seconds=_remaining(deadline),
                )
                admission.finish_probe()
                status = self._prepare_layers(browser, target, deadline)
                actual, key = survivors(
                    config, target, step, status, paused, self.layers
                )
                if attempt and attempt.match == "held" and actual != step:
                    raise PresentationError(Outcome.UNAVAILABLE)
                if actual.kind != "video":
                    if not status["detached"]:
                        raise VideoError(VideoFailure.BROWSER)
                    self._close()
                self._publish(
                    browser,
                    deadline,
                    attempt,
                    key,
                    read,
                    expected,
                    actual,
                    status,
                )
                self.rotation.transport(monotonic(), paused)
                self.rotation.visible(self.layers)
                revealed_at = attempt.clock() if attempt else None
                content = ContentSnapshot(layers=self.layers)
                if actual.kind == "video":
                    try:
                        content = self._start_video(browser, target, deadline, attempt)
                    except VideoError as error:
                        if error.reason not in MEDIA_FAILURES:
                            raise
                        self._retire(browser, cancelled, deadline)
                        actual = actual.surviving(
                            [layer for layer in actual.layers if layer.kind != "video"]
                        )
                        key = frozenset(k for k in key or () if k[0] != "video")
                        content = ContentSnapshot(layers=self.layers)
                return PresentedStep(
                    content, config, key, survivors=actual, revealed_at=revealed_at
                )
        except VideoError:
            raise
        except (ChromiumError, CapabilityError) as error:
            raise _mapped(error) from None

        finally:
            admission.close()

    def _prepare_layers(self, browser, target, deadline):
        status = self._settle(browser, deadline)
        self._delivery.finish_stills()
        self.remote.close()
        self.weather = VisibleWeather(self.connections, target.bindings, self.rotation)
        if target.bindings:
            self.weather.update(browser, self.url, deadline.cancelled)
        if self.remote.pins:
            self.remote.recheck(deadline, status["detached"])
            self.remote.update(browser, self.url, deadline.cancelled)
        if target.bindings or self.remote.pins:
            # Lease withdrawal can uncover local layers or detach the movie.
            status = self._settle(browser, deadline)
        self._layers = tuple(
            (layer["kind"], layer["enabled"]) for layer in target.layers
        )
        self.layers = tuple(observations(self._layers, status))
        return status

    def _settle(self, browser, deadline):
        while True:
            action = "settle" if monotonic() >= deadline.end - 2 else "status"
            status = browser.scene_state(
                self.url,
                action,
                cancelled=deadline.cancelled,
                timeout_seconds=min(1, _remaining(deadline)),
            )
            if status["settled"]:
                return status
            sleep(deadline.check())

    def _publish(self, browser, deadline, attempt, key, read, expected, actual, status):
        if (
            attempt
            and actual.kind == "video"
            and not self._paused
            and attempt.match == "different"
        ):
            # A playing video is a new forward choice even with identical overlays.
            # The original cutoff still rejects expired shared text and photos.
            attempt = replace(attempt, match="either")
        if attempt and not attempt.permits(key):
            raise PresentationError(Outcome.UNAVAILABLE)
        limit = attempt.limit(key) if attempt else None
        clock = attempt.clock if attempt else monotonic
        end = clock() + _remaining(deadline)

        def authorize(reveal):
            self.weather.update(browser, self.url, deadline.cancelled, force=True)
            if (
                read() != expected
                or browser.scene_state(self.url, "status", cancelled=deadline.cancelled)
                != status
                or not self.remote.can_reveal()
            ):
                raise PresentationError(Outcome.UNAVAILABLE)
            deadline.check()
            if limit is not None:
                attempt.authorize(reveal)

        publication = CanvasPublication(
            min(limit, end) if limit is not None else end,
            clock,
            authorize,
            attempt.authorize_resume if attempt else None,
        )
        browser.publish_frame(self.url, publication, cancelled=deadline.cancelled)

    def _start_video(self, browser, target, deadline, attempt):
        state = self._request(browser, deadline)
        if target.volume is not None and hdmi_audio_ready(self._hdmi_card):
            state = self._request(
                browser, deadline, VideoCommand.ARM_AUDIO, target.volume
            )
            self._audio_armed = state["accepted"]
        if not self._paused:
            state = self._play(
                browser,
                deadline,
                authorize=attempt.authorize_resume if attempt else None,
            )
            state = self._check_audio_route(browser, deadline, state)
        self._reset_progress(state)
        return replace(_snapshot(state, self._audio_verified), layers=self.layers)

    def transport(self, command, value=None, *, cancelled, timeout_seconds=None):
        try:
            with self._surfaces.operation(_CANVAS) as browser:
                if command in (VideoCommand.PAUSE, VideoCommand.PLAY):
                    self._paused = command == VideoCommand.PAUSE
                self.rotation.transport(monotonic(), self._paused)
                self.weather.update(browser, self.url, cancelled)
                self.remote.update(browser, self.url, cancelled)
                action = "pause" if command == VideoCommand.PAUSE else "status"
                state = browser.scene_state(self.url, action, cancelled=cancelled)
                self.layers = tuple(observations(self._layers, state))
                self.rotation.visible(self.layers)
                if self._delivery is None:
                    if not any(s in VISIBLE for _, s in self.layers):
                        raise VideoError(VideoFailure.DECODE)
                    return ContentSnapshot(layers=self.layers)
                if state["retired"]:
                    return self._retire(browser, cancelled)
            result = super().transport(
                command, value, cancelled=cancelled, timeout_seconds=timeout_seconds
            )
            if self._delivery is None and not self._end:
                return ContentSnapshot(layers=self.layers, video_removed=True)
            return replace(result, layers=self.layers) if result else None
        except VideoError:
            raise
        except (ChromiumError, CapabilityError) as error:
            raise _mapped(error) from None

    def _read_transport(self, browser, deadline, command, timed_poll):
        try:
            state = super()._read_transport(browser, deadline, command, timed_poll)
            if state and command == VideoCommand.STATUS and not state["ended"]:
                self._check_progress(state)
            return state
        except VideoError as error:
            if error.reason not in (*MEDIA_FAILURES, VideoFailure.TIMEOUT):
                raise
            self._retire(browser, deadline.cancelled)
            return None

    def _retire(self, browser, cancelled, deadline=None):
        # Resource selection can finish asynchronously after load() clears src.
        deadline = deadline or Deadline(1, cancelled)
        while True:
            status = browser.scene_state(
                self.url,
                "detach",
                cancelled=cancelled,
                timeout_seconds=min(1, _remaining(deadline)),
            )
            if status["detached"]:
                break
            sleep(deadline.check())
        self.layers = tuple(observations(self._layers, status))
        if not any(
            kind != "video" and state in (*VISIBLE, "covered")
            for kind, state in self.layers
        ):
            raise VideoError(VideoFailure.DECODE)
        self._close()
        return ContentSnapshot(layers=self.layers, video_removed=True)
