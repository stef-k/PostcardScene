"""Synchronous image presentation beneath the shared SceneCanvas owner."""

from dataclasses import dataclass
from enum import StrEnum
from functools import partial

from postcardscene.filesystem_source import PathPolicy
from postcardscene.graphics._capability import CapabilityError
from postcardscene.graphics.chromium import ChromiumError, Failure
from postcardscene.graphics.surfaces import ContentClass, ContentSurfaces
from postcardscene.image_delivery import (
    FrameFailure,
    ImageDeliveryError,
    start_image_frame,
)
from postcardscene.image_frame_context import ImageSource
from postcardscene.image_selection import ImageFrame

_CANVAS = ContentClass.TRUSTED_IMAGE


class ImageFailure(StrEnum):
    BROWSER_UNAVAILABLE = "browser_unavailable"
    CONTENT_BUSY = "content_busy"
    CLEANUP_FAILED = "cleanup_failed"


class ImageRendererError(CapabilityError):
    """A FrameFailure or ImageFailure, with secondary retirement status."""


@dataclass(frozen=True)
class ImagePresentation:
    """An acknowledged static presentation, not an ongoing health guarantee."""

    image_count: int


def _browser_failure(error):
    if error.reason == Failure.CANCELLED:
        reason = FrameFailure.CANCELLED
    elif error.reason in (ImageFailure.CONTENT_BUSY, ImageFailure.CLEANUP_FAILED):
        reason = ImageFailure(error.reason)
    else:
        reason = ImageFailure.BROWSER_UNAVAILABLE
    result = ImageRendererError(reason)
    result.cleanup_failed = error.cleanup_failed
    return result


class ImageRenderer:
    """The playback caller serializes calls outside DB transactions."""

    def __init__(self, surfaces: ContentSurfaces, *, timeout_seconds: float = 10):
        self._surfaces = surfaces
        self._timeout = timeout_seconds
        self._helper = None

    def show(
        self,
        frame: ImageFrame,
        source: ImageSource,
        policy: PathPolicy,
        *,
        cancelled=None,
        publication=None,
    ) -> ImagePresentation:
        """Replace the current Canvas content and wait for actual decode."""
        try:
            with self._surfaces.operation(
                _CANVAS, retire_delivery=self._close_helper
            ) as browser:
                browser.blank(cancelled=cancelled)
                self._present(browser, frame, source, policy, cancelled, publication)
        except ImageRendererError:
            raise
        except (ChromiumError, CapabilityError) as error:
            raise _browser_failure(error) from None
        return ImagePresentation(len(frame.images))

    def _present(self, browser, frame, source, policy, cancelled, publication):
        try:
            if publication is not None and not callable(
                getattr(browser, "publish_frame", None)
            ):
                raise ImageRendererError(FrameFailure.PRESENTATION)
            self._helper = start_image_frame(
                frame,
                source,
                policy,
                cancelled=cancelled,
                timeout_seconds=self._timeout,
                **({"guarded": True} if publication is not None else {}),
            )
            url = self._helper.url
            self._navigate(browser, url, cancelled, publication)
            check = partial(
                browser.check_frame,
                url,
                cancelled=cancelled,
                timeout_seconds=self._timeout,
            )
            self._wait_for_decode(check)
            self._close_helper()
            if publication is not None:
                browser.publish_frame(url, publication, cancelled=cancelled)
            else:
                check()
        except ImageDeliveryError as error:
            if error.pending_cleanup is not None:
                self._helper = error.pending_cleanup
            # Report delivery failures inside the shared ownership operation,
            # so a browser that already navigated cannot retain partial content.
            raise ImageRendererError(error.reason) from None

    def _wait_for_decode(self, check):
        try:
            self._helper.wait_for_decode(check=check)
        except ImageDeliveryError as error:
            if error.reason == FrameFailure.DISCONNECTED:
                # Socket loss can be a symptom of browser death. An actual
                # decode assertion, unlike a disconnect, is not ambiguous.
                check()
            raise

    def _navigate(self, browser, url, cancelled, publication):
        try:
            browser.navigate_frame(
                url,
                cancelled=cancelled,
                timeout_seconds=self._timeout,
                authorize=publication.authorize_resume if publication else None,
            )
        except ChromiumError as error:
            if (
                error.reason in (Failure.NAVIGATION_FAILED, Failure.NAVIGATION_TIMEOUT)
                and not error.cleanup_failed
            ):
                # The frame server may have exited after publishing its URL.
                # An undecorated navigation failure cannot distinguish that
                # from a browser failure. A disconnect alone proves neither.
                failure = self._helper.pending_failure()
                if failure in (
                    FrameFailure.HELPER,
                    FrameFailure.UNSAFE,
                    FrameFailure.UNAVAILABLE,
                ):
                    raise ImageRendererError(failure) from None
            raise

    def _close_helper(self):
        if self._helper is None:
            return
        try:
            self._helper.close()
        except ImageDeliveryError:
            raise ImageRendererError(ImageFailure.CLEANUP_FAILED) from None
        self._helper = None

    def clear(self, *, cancelled=None):
        """Blank this Canvas without touching another content class."""
        if self._surfaces.active != _CANVAS:
            return
        try:
            with self._surfaces.operation(_CANVAS) as browser:
                browser.blank(cancelled=cancelled)
        except (ChromiumError, CapabilityError) as error:
            raise _browser_failure(error) from None

    def stop(self):
        """Retire the Canvas and any pending delivery; safe to call again."""
        if self._surfaces.active != _CANVAS:
            return
        try:
            self._surfaces.stop()
        except CapabilityError as error:
            raise _browser_failure(error) from None
