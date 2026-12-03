"""Real headless Chromium at the C2 presenter and #89 worker boundaries."""

import os
import shutil
import signal
import socket
import subprocess
import sys
from functools import partial
from multiprocessing import active_children
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

import pytest

from postcardscene import domain, video_delivery, video_frame_server
from postcardscene.catalog import MediaItem, get_media_item
from postcardscene.display_planner import DisplayPlanner
from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumLaunchSpec,
)
from postcardscene.graphics.chromium._errors import Deadline, Failure
from postcardscene.graphics.surfaces import ContentClass, ContentSurfaces
from postcardscene.runtime.canvas_video import IntendedAudioOutput
from postcardscene.runtime.playback import PlaybackWorker
from postcardscene.runtime.presentation import Outcome, PresentationError
from postcardscene.runtime.scene_presenter import ScenePresenter
from postcardscene.settings import set_active_sequence
from postcardscene.video_delivery import VideoDelivery, VideoError, VideoFailure


def not_cancelled():
    return False


def wait_for(predicate, seconds=5):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        value = predicate()
        if value:
            return value
        sleep(0.03)
    pytest.fail("Timed out waiting for video state")


def retired(url):
    with pytest.raises(URLError) as exc:
        urlopen(url, timeout=1)
    assert isinstance(exc.value.reason, ConnectionRefusedError)


def media_fixture(path, *, audio=True, video=True):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg is required to generate headless media fixtures")
    video_args = ["-f", "lavfi", "-i", "testsrc2=size=160x90:rate=15"] if video else []
    audio_args = (
        ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"] if audio else []
    )
    codecs = (["-c:v", "libvpx", "-g", "15"] if video else []) + (
        ["-c:a", "libopus"] if audio else []
    )
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            *video_args,
            *audio_args,
            "-t",
            "4",
            *codecs,
            str(path),
        ],
        check=True,
        timeout=15,
        capture_output=True,
    )


def composition(catalog, *, media="av", opted_in=False, dwell=None, repeat=False):
    db, source_id, root, policy = catalog
    path = root / "private-original.webm"
    if media == "corrupt":
        path.write_bytes(b"not valid media")
    else:
        media_fixture(path, audio=media != "video", video=media != "audio")
    info = path.stat()
    with db.transaction(write=True) as session:
        session.add(
            MediaItem(
                source_id=source_id,
                relative_path=path.name,
                media_type="video",
                size_bytes=info.st_size,
                mtime_ns=info.st_mtime_ns,
                seen_generation=1,
            )
        )
        widget = domain.create_widget(
            session,
            name="Video",
            kind="video",
            source_id=source_id,
            configuration={"audio_enabled": opted_in, "volume": 67},
        )
        scene = domain.create_scene(
            session, name="Video", layout="single", placements=[("main", widget.id)]
        )
        sequence = domain.create_sequence(
            session,
            name="Sequence",
            mode="ordered",
            memberships=[(scene.id, dwell), (scene.id, None)]
            if repeat
            else [(scene.id, dwell)],
        )
        sequence_id = sequence.id
    set_active_sequence(db, sequence_id)
    return db, policy, DisplayPlanner(db).next().step


@pytest.fixture
def browser(tmp_path):
    binary = os.environ.get("POSTCARDSCENE_TEST_CHROMIUM") or next(
        (
            path
            for name in ("google-chrome", "chromium", "chromium-browser")
            if (path := shutil.which(name))
        ),
        None,
    )
    if not binary:
        pytest.skip("Chromium executable not available for headless C2 evidence")
    launcher = tmp_path / "headless.py"
    launcher.write_text(
        "import os, sys\n"
        f"binary = {binary!r}\n"
        # These overrides belong only to the non-audible software test, not
        # ChromiumLaunchSpec or the installed Wayland launcher.
        "os.execv(binary, [binary, *sys.argv[1:], '--headless', '--ozone-platform=headless', "
        "'--no-sandbox', '--mute-audio'])\n"
    )
    profile = tmp_path / "trusted"
    profile.mkdir(mode=0o700)
    session = SimpleNamespace(
        inspect=lambda: SimpleNamespace(available=True),
        client_environment=lambda: {},
    )
    controller = ChromiumController(
        session,
        BrowserContext.TRUSTED_IMAGE,
        ChromiumLaunchSpec((sys.executable, str(launcher)), profile),
    )
    web = SimpleNamespace(
        context=BrowserContext.UNTRUSTED_WEB, session=session, stop=lambda: None
    )
    surfaces = ContentSurfaces(controller, web)
    urls = []
    navigate = controller.navigate_frame

    def observe(url, **kwargs):
        urls.append(url)
        navigate(url, **kwargs)

    controller.navigate_frame = observe
    try:
        yield controller, surfaces, urls
    finally:
        surfaces.stop()


def cdp(controller, method, params):
    result, _ = controller._control._call(
        method, params, Deadline(1, None), Failure.CDP_FAILED
    )
    return result


def inspect_video(controller):
    expression = """(() => {
        const v = document.querySelector('video');
        return {paused: v.paused, muted: v.muted, volume: v.volume, width: v.clientWidth,
                height: v.clientHeight, fit: getComputedStyle(v).objectFit};
    })()"""
    return cdp(
        controller,
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True},
    )["result"]["value"]


def install_sink_stub(controller):
    # Emulate only the browser's output-device acknowledgement. Track presence,
    # volume, mute, pause, and playback are observed on the real media element.
    navigate = controller.navigate_frame

    def simulate_sink(url, **kwargs):
        cdp(
            controller,
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": """
                HTMLMediaElement.prototype.setSinkId = async function (sink) {
                    Object.defineProperty(this, 'sinkId', {value: sink, configurable: true});
                };
            """
            },
        )
        navigate(url, **kwargs)

    controller.navigate_frame = simulate_sink


@pytest.mark.parametrize(
    "mode", ["routed", "no-track", "default-silent", "unavailable"]
)
def test_audio_requires_widget_track_and_acknowledged_host_sink(catalog, browser, mode):
    controller, surfaces, urls = browser
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    output = IntendedAudioOutput(port, "a" * 64)
    if mode != "unavailable":
        install_sink_stub(controller)
    db, policy, step = composition(
        catalog,
        media="video" if mode == "no-track" else "av",
        opted_in=mode != "default-silent",
    )
    presenter = ScenePresenter(db, policy, surfaces, audio_output=output)
    presenter.show(step, start_paused=True, cancelled=not_cancelled)
    assert inspect_video(controller)["muted"]
    presenter.resume(cancelled=not_cancelled)
    if mode == "routed":
        assert urlsplit(urls[-1]).port == port
        wait_for(lambda: presenter.snapshot(cancelled=not_cancelled).audio_available)
        assert not inspect_video(controller)["muted"]
        assert presenter.mute(cancelled=not_cancelled).muted
        assert inspect_video(controller)["muted"]
        assert presenter.set_volume(0, cancelled=not_cancelled).volume == 0
        assert presenter.set_volume(100, cancelled=not_cancelled).volume == 100
        with pytest.raises(PresentationError, match="^unavailable$"):
            presenter.set_volume(101, cancelled=not_cancelled)
        presenter.unmute(cancelled=not_cancelled)
        assert inspect_video(controller)["volume"] == 1
        presenter.pause(cancelled=not_cancelled)
        assert inspect_video(controller)["muted"]
        presenter.resume(cancelled=not_cancelled)
        cdp(
            controller,
            "Runtime.evaluate",
            {
                "expression": "Object.defineProperty(document.querySelector('video'), 'sinkId', {value: ''})"
            },
        )
        assert not presenter.snapshot(cancelled=not_cancelled).audio_available
        assert inspect_video(controller)["muted"]
    else:
        wait_for(
            lambda: presenter.snapshot(cancelled=not_cancelled).position_seconds > 0.3
        )
        assert not presenter.snapshot(cancelled=not_cancelled).audio_available
        with pytest.raises(PresentationError, match="^unavailable$"):
            presenter.unmute(cancelled=not_cancelled)
        assert inspect_video(controller)["muted"]
    presenter.clear(cancelled=not_cancelled)
    assert controller._process is None and surfaces.active == ContentClass.NONE
    retired(urls[0])


def test_real_frame_start_paused_transport_and_eof(catalog, browser):
    controller, surfaces, urls = browser
    db, policy, step = composition(catalog, opted_in=True)
    presenter = ScenePresenter(db, policy, surfaces)
    ready = presenter.show(step, start_paused=True, cancelled=not_cancelled).content
    assert ready.seekable and 3.9 <= ready.duration_seconds <= 4.1
    assert ready.position_seconds == 0 and not ready.audio_available
    for width, height in [(1920, 1080), (913, 547)]:
        cdp(
            controller,
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
        )
        state = inspect_video(controller)
        assert state == dict(
            paused=True,
            muted=True,
            volume=0.67,
            width=width,
            height=height,
            fit="contain",
        )
    ready = presenter.seek_relative(1.5, cancelled=not_cancelled)
    assert 1.4 <= ready.position_seconds <= 1.6
    assert inspect_video(controller)["paused"]
    presenter.resume(cancelled=not_cancelled)

    def progressed():
        return presenter.snapshot(cancelled=not_cancelled).position_seconds > 1.7

    wait_for(progressed)
    paused = presenter.pause(cancelled=not_cancelled)
    assert inspect_video(controller)["paused"]
    assert (
        presenter.snapshot(cancelled=not_cancelled).position_seconds
        == paused.position_seconds
    )
    assert presenter.seek_relative(-3600, cancelled=not_cancelled).position_seconds == 0
    presenter.seek_relative(3600, cancelled=not_cancelled)
    presenter.resume(cancelled=not_cancelled)
    wait_for(lambda: presenter.snapshot(cancelled=not_cancelled).ended)
    assert surfaces.active == ContentClass.NONE
    retired(urls[0])
    with pytest.raises(PresentationError, match="^unavailable$"):
        presenter.unmute(cancelled=not_cancelled)


@pytest.mark.parametrize("media", ["audio", "corrupt"])
def test_audio_clock_or_invalid_media_cannot_be_a_ready_frame(catalog, browser, media):
    _, surfaces, urls = browser
    db, policy, step = composition(catalog, media=media)
    presenter = ScenePresenter(db, policy, surfaces)
    with pytest.raises(PresentationError, match="^unavailable$") as caught:
        presenter.show(step, start_paused=False, cancelled=not_cancelled)
    assert caught.value.primary_reason in (
        VideoFailure.UNSUPPORTED,
        VideoFailure.DECODE,
    )
    assert surfaces.active == ContentClass.NONE
    retired(urls[0])


def test_stale_step_cannot_substitute_another_catalog_item(catalog, browser):
    _, surfaces, urls = browser
    db, policy, step = composition(catalog)
    root = catalog[2]
    moved = (root / step.media[0][1]).rename(root / "different-video.webm")
    with db.transaction(write=True) as session:
        item = get_media_item(session, *step.media[0])
        item.relative_path = moved.name
    presenter = ScenePresenter(db, policy, surfaces)
    with pytest.raises(PresentationError, match="^unavailable$"):
        presenter.show(step, start_paused=False, cancelled=not_cancelled)
    assert not urls and surfaces.active == ContentClass.NONE


def test_browser_exit_retires_file_and_is_not_eof(catalog, browser):
    controller, surfaces, urls = browser
    db, policy, step = composition(catalog)
    presenter = ScenePresenter(db, policy, surfaces)
    presenter.show(step, start_paused=False, cancelled=not_cancelled)
    os.kill(controller._process.pid, signal.SIGKILL)
    with pytest.raises(PresentationError, match="^unavailable$") as caught:
        wait_for(lambda: presenter.snapshot(cancelled=not_cancelled).ended)
    assert caught.value.primary_reason == VideoFailure.BROWSER
    assert surfaces.active == ContentClass.NONE
    retired(urls[0])


def _stalled_pread_worker(marker, *args):
    # This runs only inside the disposable reader, after a real FD transfer.
    def blocked(*_):
        marker.touch()
        sleep(60)

    video_frame_server.os.pread = blocked
    video_frame_server.video_delivery_worker(*args)


@pytest.mark.parametrize("action", ["timeout", "cancel", "shutdown"])
def test_stalled_fd_delivery_is_bounded_and_reaped(
    catalog, browser, monkeypatch, tmp_path, action
):
    _, surfaces, urls = browser
    db, policy, step = composition(catalog)
    presenter = ScenePresenter(db, policy, surfaces)
    marker = tmp_path / "read-pending"
    monkeypatch.setattr(
        video_delivery, "video_delivery_worker", partial(_stalled_pread_worker, marker)
    )
    started = monotonic()
    before = active_children()
    if action == "shutdown":
        worker = PlaybackWorker(db, presenter, Event())
        worker.start()
        try:
            wait_for(marker.exists)
        finally:
            worker.join()
        assert worker.status.state == "stopped"
    else:
        presenter._video._timeout = 2.5
        with pytest.raises(PresentationError) as caught:
            presenter.show(
                step,
                start_paused=False,
                cancelled=lambda: action == "cancel" and marker.exists(),
            )
        assert caught.value.primary_reason == (
            VideoFailure.CANCELLED if action == "cancel" else VideoFailure.TIMEOUT
        )
    assert marker.exists()
    assert monotonic() - started < 5
    assert surfaces.active == ContentClass.NONE and active_children() == before
    retired(urls[0])


def test_stalled_decoded_progress_is_failure_not_eof(catalog, browser):
    controller, surfaces, urls = browser
    db, policy, step = composition(catalog)
    presenter = ScenePresenter(db, policy, surfaces)
    presenter._video._stall = 0.2
    presenter.show(step, start_paused=False, cancelled=not_cancelled)
    cdp(
        controller,
        "Runtime.evaluate",
        {"expression": "document.querySelector('video').pause()"},
    )
    with pytest.raises(PresentationError, match="^unavailable$") as caught:
        wait_for(lambda: presenter.snapshot(cancelled=not_cancelled).ended)
    assert caught.value.primary_reason == VideoFailure.TIMEOUT
    assert surfaces.active == ContentClass.NONE
    retired(urls[0])


def _failed_pread_worker(*args):
    def unavailable(*_):
        raise OSError("private mount details")

    video_frame_server.os.pread = unavailable
    video_frame_server.video_delivery_worker(*args)


def test_cleanup_uncertainty_is_fatal_and_preserves_storage_failure(
    catalog, browser, monkeypatch
):
    _, surfaces, urls = browser
    db, policy, _ = composition(catalog)
    presenter = ScenePresenter(db, policy, surfaces)
    original_close = VideoDelivery.close
    blocked = True

    def fail_close(delivery):
        if blocked:
            raise VideoError(VideoFailure.CLEANUP_FAILED)
        original_close(delivery)

    monkeypatch.setattr(video_delivery, "video_delivery_worker", _failed_pread_worker)
    monkeypatch.setattr(VideoDelivery, "close", fail_close)
    worker = PlaybackWorker(db, presenter, Event())
    worker.start()
    try:
        assert worker.stop_event.wait(6)
        with pytest.raises(
            RuntimeError, match="cleanup_failed.*video_source_unavailable"
        ):
            worker.join()
        assert worker.failure == "cleanup_failed"
        assert worker.submit("next").result(timeout=1) == Outcome.REJECTED
        assert surfaces.active == ContentClass.TRUSTED_IMAGE
        assert len(urls) == 1
    finally:
        blocked = False
        worker.thread.join(4)
        presenter.stop()
    assert surfaces.active == ContentClass.NONE
    retired(urls[0])


@pytest.mark.parametrize("dwell", [None, 1])
def test_real_worker_advances_on_eof_or_deadline_and_suppresses(
    catalog, browser, dwell
):
    _, surfaces, urls = browser
    db, policy, step = composition(catalog, dwell=dwell, repeat=True)
    worker = PlaybackWorker.for_surfaces(db, policy, surfaces, Event())
    worker.start()
    try:
        wait_for(
            lambda: (
                worker.status.state == "playing"
                and worker.status.membership_id == step.membership_id
            )
        )
        started = monotonic()
        wait_for(
            lambda: (
                worker.status.state == "playing"
                and worker.status.membership_id != step.membership_id
            ),
            seconds=8,
        )
        assert (monotonic() - started < 3.5) == (dwell is not None)
        retired(urls[0])
        assert worker.set_output_suppressed(True).result(timeout=4) == Outcome.OK
        retired(urls[1])
        assert (
            worker.submit("seek_relative", 1).result(timeout=1) == Outcome.UNAVAILABLE
        )
        assert worker.status.output_suppressed
    finally:
        worker.join()
    assert surfaces.active == ContentClass.NONE
