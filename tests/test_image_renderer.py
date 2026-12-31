"""ImageRenderer through real helper delivery and the shared surface owner."""

import errno
import http.client
import multiprocessing
from dataclasses import replace
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from postcardscene import image_renderer
from postcardscene.filesystem_source import PathPolicy
from postcardscene.graphics._capability import CapabilityError
from postcardscene.graphics.chromium import BrowserContext, ChromiumError, Failure
from postcardscene.graphics.surfaces import ContentClass, ContentSurfaces
from postcardscene.image_delivery import FrameFailure, ImageDeliveryError
from postcardscene.image_frame_context import ImageSource
from postcardscene.image_renderer import ImageFailure, ImageRenderer, ImageRendererError
from postcardscene.image_selection import ImageFrame, SelectedImage


def request(url, route="", method="GET"):
    parsed = urlsplit(url)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=2)
    try:
        connection.request(method, parsed.path + route)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


class Canvas:
    context = BrowserContext.TRUSTED_IMAGE

    def __init__(self):
        self.session = object()
        self.url = None
        self.on_load = lambda url: None
        self.failure = None
        self.stop_fails = False

    def blank(self, *, cancelled):
        self.url = None
        if cancelled and cancelled():
            raise ChromiumError(Failure.CANCELLED)

    def navigate_frame(self, url, *, cancelled, timeout_seconds, authorize=None):
        if authorize:
            authorize()
        assert self.url is None
        try:
            assert request(url)[0] == 200
        except OSError:
            raise ChromiumError(Failure.NAVIGATION_FAILED) from None
        self.url = url
        self.on_load(url)

    def check_frame(self, url, *, cancelled, timeout_seconds):
        assert self.url == url
        if self.failure:
            raise ChromiumError(self.failure)
        if cancelled and cancelled():
            raise ChromiumError(Failure.CANCELLED)

    def stop(self):
        if self.stop_fails:
            raise ChromiumError(Failure.CLEANUP_FAILED)
        self.url = None


@pytest.fixture
def rendering(tmp_path):
    photo = tmp_path / "private-image.jpg"
    photo.write_bytes(b"selected image bytes")
    stat = photo.stat()
    selected = SelectedImage(
        1, photo.name, stat.st_size, stat.st_mtime_ns, 20, 10, "landscape"
    )
    args = (
        ImageFrame((selected,), "contain"),
        ImageSource(1, "local_directory", str(tmp_path), True),
        PathPolicy([tmp_path]),
    )
    browser = Canvas()
    dormant = dict(session=browser.session, stop=lambda: None)
    surfaces = ContentSurfaces(
        browser,
        SimpleNamespace(context=BrowserContext.UNTRUSTED_WEB, **dormant),
        SimpleNamespace(**dormant),
    )
    renderer = ImageRenderer(surfaces, timeout_seconds=1)
    yield renderer, surfaces, browser, args
    renderer.stop()


def decoded(url):
    assert request(url, "asset/0") == (200, b"selected image bytes")
    assert request(url, "ready", "POST")[0] == 204


def test_ready_reaps_helper_but_retains_page_until_replaced_or_cleared(rendering):
    renderer, surfaces, browser, args = rendering
    browser.on_load = decoded
    before = multiprocessing.active_children()
    assert renderer.show(*args).image_count == 1
    first_url = browser.url
    assert surfaces.active == ContentClass.TRUSTED_IMAGE
    assert multiprocessing.active_children() == before
    with pytest.raises(ConnectionRefusedError):
        request(first_url)
    renderer.show(*args)
    assert browser.url != first_url
    assert multiprocessing.active_children() == before
    renderer.clear()
    assert browser.url is None
    renderer.stop()
    renderer.stop()
    assert surfaces.active == ContentClass.NONE


@pytest.mark.parametrize(
    "mode,reason",
    [
        ("stale", FrameFailure.UNSAFE),
        ("failed", FrameFailure.PRESENTATION),
        ("stall", FrameFailure.TIMEOUT),
        ("crash", ImageFailure.BROWSER_UNAVAILABLE),
        ("cancel", FrameFailure.CANCELLED),
    ],
)
def test_failure_after_navigation_retires_both_owners_and_recovers(
    rendering, mode, reason
):
    renderer, surfaces, browser, args = rendering
    browser.on_load = decoded
    renderer.show(*args)
    cancel = False

    def interrupt(url):
        nonlocal cancel
        if mode == "failed":
            request(url, "failed", "POST")
        elif mode == "stale":
            with pytest.raises(http.client.RemoteDisconnected):
                request(url, "asset/0")
        elif mode == "crash":
            browser.failure = Failure.BROWSER_EXITED
        elif mode == "cancel":
            cancel = True
        # A stall has a loaded document and bytes but no decode or progress.
        else:
            assert request(url, "asset/0")[0] == 200

    replacement = args
    if mode == "stale":
        frame, source, policy = args
        stale = replace(frame.images[0], size_bytes=1)
        replacement = replace(frame, images=(stale,)), source, policy
    browser.on_load = interrupt
    before = multiprocessing.active_children()
    with pytest.raises(ImageRendererError) as caught:
        renderer.show(*replacement, cancelled=lambda: cancel)
    assert caught.value.reason == reason
    assert str(caught.value) == reason.value
    assert not caught.value.cleanup_failed
    assert browser.url is None
    assert surfaces.active == ContentClass.NONE
    assert multiprocessing.active_children() == before
    browser.failure = None
    browser.on_load = decoded
    renderer.show(*args)
    assert browser.url


@pytest.mark.parametrize("unreaped", ["browser", "delivery"])
def test_uncertain_retirement_blocks_all_replacement(rendering, monkeypatch, unreaped):
    renderer, surfaces, browser, args = rendering
    start = image_renderer.start_image_frame
    helpers = []
    fail = unreaped == "delivery"

    def start_tracked(*args, **kwargs):
        helper = start(*args, **kwargs)
        helpers.append(helper)
        close = helper.close

        def finish():
            if fail:
                raise ImageDeliveryError(FrameFailure.HELPER)
            close()

        helper.close = finish
        return helper

    monkeypatch.setattr(image_renderer, "start_image_frame", start_tracked)
    browser.on_load = lambda url: request(url, "failed", "POST")
    browser.stop_fails = unreaped == "browser"
    try:
        with pytest.raises(ImageRendererError) as caught:
            renderer.show(*args)
        assert caught.value.reason == FrameFailure.PRESENTATION
        assert caught.value.cleanup_failed
        assert surfaces.active == ContentClass.TRUSTED_IMAGE
        with pytest.raises(ImageRendererError, match="cleanup_failed"):
            renderer.show(*args)
        with pytest.raises(CapabilityError, match="cleanup_failed"):
            surfaces.select(ContentClass.UNTRUSTED_WEB)
        with pytest.raises(ImageRendererError, match="cleanup_failed"):
            renderer.stop()
        assert len(helpers) == 1
    finally:
        browser.stop_fails = False
        fail = False
        renderer.stop()
    assert surfaces.active == ContentClass.NONE
    browser.on_load = decoded
    renderer.show(*args)


def test_pipe_exhaustion_is_a_typed_failure_and_retires_surface(rendering, monkeypatch):
    renderer, surfaces, browser, args = rendering
    browser.on_load = decoded
    renderer.show(*args)
    spawn = multiprocessing.get_context("spawn")

    def exhaust(*args, **kwargs):
        raise OSError(errno.EMFILE, "private diagnostic")

    monkeypatch.setattr(spawn, "Pipe", exhaust)
    with pytest.raises(ImageRendererError, match="^helper$") as caught:
        renderer.show(*args)
    assert caught.value.reason == FrameFailure.HELPER
    assert not caught.value.cleanup_failed
    assert surfaces.active == ContentClass.NONE
    assert browser.url is None


@pytest.mark.parametrize("helper_exits", [True, False])
def test_navigation_rejection_distinguishes_dead_helper(
    rendering, monkeypatch, helper_exits
):
    renderer, surfaces, browser, args = rendering
    start = image_renderer.start_image_frame
    if helper_exits:

        def exit_after_bind(*args, **kwargs):
            helper = start(*args, **kwargs)
            helper._process.kill()
            helper._process.join(1)
            return helper

        monkeypatch.setattr(image_renderer, "start_image_frame", exit_after_bind)
    else:

        def reject(_url):
            raise ChromiumError(Failure.NAVIGATION_FAILED)

        browser.on_load = reject
    before = multiprocessing.active_children()
    with pytest.raises(ImageRendererError) as caught:
        renderer.show(*args)
    expected = FrameFailure.HELPER if helper_exits else ImageFailure.BROWSER_UNAVAILABLE
    assert caught.value.reason == expected
    assert not caught.value.cleanup_failed
    assert surfaces.active == ContentClass.NONE
    assert browser.url is None
    assert multiprocessing.active_children() == before
    monkeypatch.setattr(image_renderer, "start_image_frame", start)
    browser.on_load = decoded
    renderer.show(*args)


@pytest.mark.parametrize("crashed", [True, False])
def test_asset_disconnect_distinguishes_crashed_browser(
    rendering, monkeypatch, crashed
):
    renderer, surfaces, browser, args = rendering
    start = image_renderer.start_image_frame

    def start_with_disconnect(*args, **kwargs):
        helper = start(*args, **kwargs)

        def disconnected(*, check):
            check()  # The browser responds before the transport drops.
            if crashed:
                browser.failure = Failure.BROWSER_EXITED
            raise ImageDeliveryError(FrameFailure.DISCONNECTED)

        helper.wait_for_decode = disconnected
        return helper

    monkeypatch.setattr(image_renderer, "start_image_frame", start_with_disconnect)
    with pytest.raises(ImageRendererError) as caught:
        renderer.show(*args)
    expected = (
        ImageFailure.BROWSER_UNAVAILABLE if crashed else FrameFailure.DISCONNECTED
    )
    assert caught.value.reason == expected
    assert surfaces.active == ContentClass.NONE
    assert browser.url is None
