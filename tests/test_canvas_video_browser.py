"""Real headless Chromium at the C2 presenter and #89 worker boundaries."""

import json
import os
import shutil
import signal
import subprocess
import sys
from functools import partial
from multiprocessing import active_children
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.error import URLError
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


def composition(
    catalog, *, media="av", opted_in=False, dwell=None, repeat=False, volume=67
):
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
            configuration={"audio_enabled": opted_in, "volume": volume},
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
        # These overrides belong only to the headless software test, not
        # ChromiumLaunchSpec or the installed Wayland launcher.
        "os.execv(binary, [binary, *sys.argv[1:], '--headless', '--ozone-platform=headless', "
        "'--no-sandbox'])\n"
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
        # A browser prepared by a test needs cleanup even if the presenter
        # fails before it acquires a surface.
        if surfaces.active == ContentClass.NONE:
            controller.stop()
        else:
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


@pytest.fixture
def virtual_audio(tmp_path):
    pulse = os.environ.get("POSTCARDSCENE_TEST_PULSEAUDIO") or shutil.which(
        "pulseaudio"
    )
    if not pulse or not all(shutil.which(name) for name in ("pactl", "parec")):
        pytest.skip("PulseAudio client tools and server are required for sink evidence")
    socket_path = tmp_path / "pulse.sock"
    env = {
        **os.environ,
        "PULSE_SERVER": f"unix:{socket_path}",
        "PULSE_RUNTIME_PATH": str(tmp_path),
        "PULSE_STATE_PATH": str(tmp_path),
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={tmp_path / 'no-session-bus'}",
    }

    def pactl(*args, check=True):
        return subprocess.run(
            ["pactl", *args], env=env, capture_output=True, timeout=2, check=check
        )

    process = subprocess.Popen(
        [
            pulse,
            "-n",
            "--exit-idle-time=-1",
            "--use-pid-file=no",
            f"--load=module-native-protocol-unix socket={socket_path} auth-anonymous=1",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for(lambda: pactl("info", check=False).returncode == 0)
        selected = pactl("load-module", "module-null-sink", "sink_name=selected")
        pactl("load-module", "module-null-sink", "sink_name=fallback")
        pactl("set-default-sink", "fallback")
        # A null sink with no active playback does not clock its monitor.
        for sink in ("selected", "fallback"):
            module = (
                pactl("load-module", "module-sine", f"sink={sink}")
                .stdout.decode()
                .strip()
            )
            inputs = json.loads(pactl("-f", "json", "list", "sink-inputs").stdout)
            index = next(
                item["index"] for item in inputs if str(item["owner_module"]) == module
            )
            pactl("set-sink-input-mute", str(index), "1")
        yield pactl, env, selected.stdout.decode().strip()
    finally:
        process.terminate()
        process.wait(timeout=3)


def has_samples(env, monitor):
    with subprocess.Popen(
        [
            "parec",
            f"--device={monitor}.monitor",
            "--raw",
            "--format=s16le",
            "--channels=1",
            "--latency-msec=20",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as record:
        try:
            samples, _ = record.communicate(timeout=2.7)
        except subprocess.TimeoutExpired:
            record.terminate()
            samples, _ = record.communicate(timeout=2)
    assert samples, f"No samples captured from {monitor}.monitor"
    return any(samples)


def test_trusted_browser_cannot_emit_audio_after_sink_loss(
    catalog, browser, virtual_audio
):
    controller, surfaces, urls = browser
    pactl, env, selected = virtual_audio
    controller.session.client_environment = lambda: {
        "PULSE_SERVER": env["PULSE_SERVER"],
        "PULSE_SINK": "selected",
    }
    db, policy, step = composition(catalog, opted_in=True)
    presenter = ScenePresenter(db, policy, surfaces)
    ready = presenter.show(step, start_paused=False, cancelled=not_cancelled).content
    assert not ready.audio_available and ready.muted is None and ready.volume is None
    # Challenge the launch boundary itself. A future page-side unmute or stale
    # routing acknowledgement must not send sound to either OS sink.
    cdp(
        controller,
        "Runtime.evaluate",
        {
            "expression": "const v = document.querySelector('video'); v.loop = true; v.muted = false"
        },
    )
    selected_sound = has_samples(env, "selected")
    pactl("unload-module", selected)
    fallback_sound = has_samples(env, "fallback")
    assert not fallback_sound, "Audio escaped to the fallback sink after sink loss"
    assert not selected_sound
    presenter.clear(cancelled=not_cancelled)
    retired(urls[0])


def test_real_frame_transport_audio_route_loss_and_eof(catalog, browser, monkeypatch):
    controller, surfaces, urls = browser
    hdmi_ready = True
    monkeypatch.setattr(
        "postcardscene.runtime.canvas_video.hdmi_audio_ready", lambda _: hdmi_ready
    )
    pcm_owner = None
    monkeypatch.setattr(
        "postcardscene.runtime.canvas_video.hdmi_pcm_owner", lambda _: pcm_owner
    )
    monkeypatch.setattr(controller, "owns_process", lambda pid: pid == 42)
    db, policy, step = composition(catalog, opted_in=True, volume=0)
    presenter = ScenePresenter(db, policy, surfaces, hdmi_card="vc4hdmi1")
    ready = presenter.show(step, start_paused=True, cancelled=not_cancelled).content
    assert ready.seekable and 3.9 <= ready.duration_seconds <= 4.1
    assert ready.position_seconds == 0
    for width, height in [(1920, 1080), (913, 547)]:
        cdp(
            controller,
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
        )
        assert inspect_video(controller) == dict(
            paused=True,
            muted=True,
            volume=0,
            width=width,
            height=height,
            fit="contain",
        )
    sought = presenter.seek_relative(1.5, cancelled=not_cancelled)
    assert 1.4 <= sought.position_seconds <= 1.6 and inspect_video(controller)["paused"]
    silent = presenter.resume(cancelled=not_cancelled)
    assert not silent.audio_available and silent.volume == 0
    initial_increase = presenter.set_volume(10, cancelled=not_cancelled)
    assert not initial_increase.audio_available and initial_increase.volume is None
    with pytest.raises(PresentationError, match="^unavailable$"):
        presenter.set_volume(35, cancelled=not_cancelled)
    pcm_owner = 42
    wait_for(lambda: presenter.snapshot(cancelled=not_cancelled).audio_available)
    assert not inspect_video(controller)["muted"]
    assert presenter.mute(cancelled=not_cancelled).muted
    assert presenter.set_volume(0, cancelled=not_cancelled).volume == 0
    with pytest.raises(PresentationError, match="^unavailable$"):
        presenter.set_volume(101, cancelled=not_cancelled)
    assert not presenter.unmute(cancelled=not_cancelled).muted
    assert presenter.set_volume(100, cancelled=not_cancelled).volume == 100

    hdmi_ready = False
    degraded = presenter.snapshot(cancelled=not_cancelled)
    assert not degraded.audio_available and inspect_video(controller)["muted"]
    hdmi_ready = True
    with pytest.raises(PresentationError, match="^unavailable$"):
        presenter.unmute(cancelled=not_cancelled)
    presenter.pause(cancelled=not_cancelled)
    assert inspect_video(controller)["paused"]
    assert presenter.seek_relative(-3600, cancelled=not_cancelled).position_seconds == 0
    presenter.seek_relative(3600, cancelled=not_cancelled)
    presenter.resume(cancelled=not_cancelled)
    wait_for(lambda: presenter.snapshot(cancelled=not_cancelled).ended)
    assert surfaces.active == ContentClass.NONE
    retired(urls[0])


@pytest.mark.parametrize("media", ["audio", "corrupt"])
def test_audio_clock_or_invalid_media_cannot_be_a_ready_frame(catalog, browser, media):
    controller, surfaces, urls = browser
    db, policy, step = composition(catalog, media=media)
    presenter = ScenePresenter(db, policy, surfaces)
    # Decoder classification requires a ready browser, not a cold-start race.
    controller.ensure_started(timeout_seconds=20)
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
    controller, surfaces, urls = browser
    db, policy, step = composition(catalog)
    presenter = ScenePresenter(db, policy, surfaces)
    marker = tmp_path / "read-pending"
    monkeypatch.setattr(
        video_delivery, "video_delivery_worker", partial(_stalled_pread_worker, marker)
    )
    # Measure the stalled-read bound rather than the browser's launch time.
    controller.ensure_started(timeout_seconds=20)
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
        wait_for(lambda: worker.status.state == "playing")
        assert worker.status.membership_id == step.membership_id
        started = monotonic()
        # The worker publishes the next membership only after retiring the old
        # clip, before waiting for the replacement browser to become ready.
        wait_for(
            lambda: worker.status.membership_id not in (None, step.membership_id),
            seconds=8,
        )
        assert (monotonic() - started < 3.5) == (dwell is not None)
        retired(urls[0])
        wait_for(
            lambda: (
                worker.status.state == "playing"
                and worker.status.membership_id != step.membership_id
            ),
            seconds=8,
        )
        assert worker.set_output_suppressed(True).result(timeout=4) == Outcome.OK
        retired(urls[1])
        assert (
            worker.submit("seek_relative", 1).result(timeout=1) == Outcome.UNAVAILABLE
        )
        assert worker.status.output_suppressed
    finally:
        worker.join()
    assert surfaces.active == ContentClass.NONE


def stall_status_reply(controller, monkeypatch):
    """Leave a genuine status reply unread on the existing CDP connection."""
    original = controller.control_video
    entered = Event()

    def control(url, command, *args, **kwargs):
        if command != "status" or entered.is_set():
            return original(url, command, *args, **kwargs)
        page = controller._control

        def stall(deadline, failure):
            entered.set()
            while True:
                sleep(page._check(deadline, failure))

        with monkeypatch.context() as patch:
            patch.setattr(page, "_receive", stall)
            return original(url, command, *args, **kwargs)

    monkeypatch.setattr(controller, "control_video", control)
    return entered


@pytest.mark.parametrize("interrupt", ["pause", "deadline"])
def test_worker_interrupts_a_pending_browser_status_read(
    catalog, browser, monkeypatch, interrupt
):
    controller, surfaces, urls = browser
    db, policy, step = composition(catalog, dwell=1, repeat=True)
    presenter = ScenePresenter(db, policy, surfaces)
    planner = DisplayPlanner(db)
    advances = []
    next_step = planner.next

    def advance():
        advances.append(monotonic())
        return next_step()

    monkeypatch.setattr(planner, "next", advance)
    worker = PlaybackWorker(db, presenter, Event(), planner=planner)
    worker.start()
    try:
        wait_for(lambda: worker.status.state == "playing")
        started = monotonic()
        browser_process = controller._process
        entered = stall_status_reply(controller, monkeypatch)
        assert entered.wait(1)
        if interrupt == "pause":
            assert worker.submit("pause").result(timeout=2) == Outcome.OK
            paused = worker.status
            assert paused.state == "paused"
            assert 0 < paused.remaining_seconds < 0.7
            assert paused.video.position_seconds >= 0.35
            sleep(0.55)  # Include a further poll while paused.
            assert worker.status.remaining_seconds == paused.remaining_seconds
            assert worker.status.video.position_seconds == paused.video.position_seconds
            assert controller._process is browser_process
            assert len(urls) == 1
            with urlopen(urls[0], timeout=1) as endpoint:
                assert endpoint.status == 200
            assert worker.submit("resume").result(timeout=2) == Outcome.OK
            started = monotonic()
        wait_for(lambda: len(advances) == 2, seconds=2)
        if interrupt == "deadline":
            assert 0.85 < advances[1] - started < 1.25
        else:
            assert advances[1] - started == pytest.approx(
                paused.remaining_seconds, abs=0.15
            )
        wait_for(lambda: worker.status.membership_id != step.membership_id)
        retired(urls[0])
    finally:
        worker.join()


def test_browser_restart_retires_each_singleton_socket_directory(browser):
    controller, _, _ = browser
    controller.ensure_started()
    socket_link = controller._profile.path / "SingletonSocket"
    first_socket = socket_link.readlink()
    assert first_socket.is_socket()
    try:
        # Force the old browser to leave its SingletonSocket behind.
        os.kill(controller._process.pid, signal.SIGKILL)
        wait_for(controller._process.exited)
        controller.restart()
        second_socket = socket_link.readlink()
        assert second_socket.is_socket() and second_socket != first_socket
        assert not first_socket.parent.exists()
        controller.stop()
        assert not second_socket.parent.exists()
    finally:
        controller.stop()
