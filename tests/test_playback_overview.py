"""Authenticated Overview against the actual private listener and shared catalog."""

import socket
from dataclasses import replace
from threading import Event
from time import monotonic_ns
from types import SimpleNamespace

import pytest
from test_canvas_video_browser import browser as browser
from test_canvas_video_browser import composition, wait_for
from test_playback_worker import Harness
from test_scene_presenter import rendering as rendering
from test_scene_presenter import scene
from test_static_canvas import evaluate, single_image

from postcardscene import domain, playback_client
from postcardscene.catalog import MediaCatalogState
from postcardscene.runtime.controls import control_state
from postcardscene.runtime.panel_control import PanelControl
from postcardscene.runtime.playback import PlaybackWorker
from postcardscene.runtime.playback_listener import PlaybackListener
from postcardscene.runtime.presentation import ContentSnapshot, Outcome, PlaybackStatus
from postcardscene.runtime.schedule import ScheduleStatus
from postcardscene.settings import set_active_sequence


@pytest.fixture
def listener(tmp_path, monkeypatch):
    panel = PanelControl(None, Event(), tmp_path / "panel.sock")
    owner = SimpleNamespace(status=PlaybackStatus(observed_ns=monotonic_ns()))
    schedule = SimpleNamespace(
        status=ScheduleStatus(
            state="ready",
            desired_mode="presentation",
            applied_mode="presentation",
            reason="schedule",
        )
    )
    listener = PlaybackListener(owner, schedule, panel)
    monkeypatch.setattr(playback_client, "SOCKET_PATH", listener.path)
    panel.start()
    try:
        listener.start()
        yield listener
    finally:
        listener.stop()
        panel.stop()


@pytest.fixture
def player(listener):
    return listener.player, listener.schedule


def test_selection_and_partial_outage_do_not_replace_observed_identity(
    sources_ui, player
):
    _, client, db, source, root = sources_ui
    owner, _ = player
    with db.transaction(write=True) as session:
        other = domain.create_source(
            session,
            name="Offline folder",
            kind="local_directory",
            configuration={"path": str(root / "private"), "recursive": True},
        )
        members = [
            (scene(session, "Photo", "image", key), None) for key in (source, other.id)
        ]
        first = domain.create_sequence(
            session, name="Trips", mode="ordered", memberships=members
        )
        second = domain.create_sequence(
            session,
            name="Trips",
            mode="ordered",
            memberships=members[:1],
            enabled=False,
        )
        session.add(MediaCatalogState(source_id=other.id, last_result="unavailable"))
        original, replacement, token = first.id, second.id, first.instance
        old_ref = token[:4].upper() + "-" + token[4:8].upper()
    set_active_sequence(db, original)
    page = client.get("/").text
    assert old_ref in page and "Idle" in page and "Playing" not in page
    assert "Offline folder" in page and "#refresh-the-catalog" in page
    owner.status = PlaybackStatus(
        state="playing",
        kind="image",
        sequence_id=original,
        sequence_instance=token,
        observed_ns=monotonic_ns(),
    )
    page = client.get("/").text
    assert page.count(old_ref) == 2 and "Playing" in page and "Offline folder" in page
    assert str(root) not in page and token not in page
    with db.transaction(write=True) as session:
        session.add(MediaCatalogState(source_id=source, last_result="unavailable"))
        domain.get_source(session, source).enabled = False
    assert "Offline folder" in client.get("/").text
    set_active_sequence(db, replacement)
    owner.status = replace(owner.status, state="paused", paused=True)
    page = client.get("/").text
    assert "Paused" in page and old_ref in page and "Disabled" in page
    assert "Offline folder" not in page and "different presentation" in page
    with db.transaction(write=True) as session:
        domain.remove_sequence(session, original)
    page = client.get("/").text
    assert "missing from this list" in page and page.count("Trips") == 1


def test_status_is_read_only_and_expires_without_reusing_held_identity(
    sources_ui, player
):
    app, client, *_ = sources_ui
    owner, schedule = player
    assert app.test_client().get("/").location.startswith("/login")
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
        peer.settimeout(1)
        peer.connect(str(playback_client.SOCKET_PATH))
        peer.sendall(playback_client.REQUEST + b" pause")
        assert peer.recv(128) == b""
    owner.status = PlaybackStatus(
        state="playing",
        kind="image",
        sequence_instance="a" * 64,
        observed_ns=monotonic_ns() - playback_client.MAX_AGE_NS,
    )
    page = client.get("/").text
    assert "Stale" in page and "Playing" not in page
    owner.status = replace(owner.status, kind=None, observed_ns=monotonic_ns())
    page = client.get("/").text
    assert "Screensaver" in page and "Playing" not in page
    owner.status = replace(owner.status, output_suppressed=True)
    schedule.status = ScheduleStatus(
        state="ready",
        desired_mode="sleep",
        applied_mode="sleep",
        desired_active=False,
        applied_active=False,
        observed_ns=monotonic_ns(),
    )
    page = client.get("/").text
    assert "Sleep" in page and "/schedule" in page and "Playing" not in page
    schedule.status = replace(
        schedule.status,
        desired_active=True,
        desired_mode="presentation",
        state="starting",
    )
    assert "Waiting" in client.get("/").text


def test_pause_at_video_end_cannot_confirm_retired_content(player):
    owner, _ = player
    video = Harness("video")
    video.tick()
    owner.status = video.status
    assert playback_client.read_status().code == "playing"
    video.presenter.content = ContentSnapshot(active=False, ended=True)
    for command in ("pause", "resume"):
        video.command(command)
        owner.status = video.status
        observed = playback_client.read_status()
        assert observed.code == "unavailable" and observed.instance is None


@pytest.fixture
def video_worker(listener):
    video = Harness("video")
    worker = PlaybackWorker(
        None,
        video.presenter,
        Event(),
        planner=video.planner,
        configuration=video.configuration,
        clock=lambda: video.now,
    )
    listener.player = worker
    return video, worker


def test_clip_retired_during_startup_cannot_offer_or_admit_seek(video_worker):
    video, worker = video_worker
    video.presenter.content = ContentSnapshot(seekable=True, audio_available=True)
    show = video.presenter.show

    def show_clip(step, **kwargs):
        return replace(show(step, **kwargs), retired=step.membership_id == 2)

    def seek(ticket):
        return worker.submit_local(
            "seek_relative", 10, scope=scope, video_ticket=ticket
        )

    video.presenter.show = show_clip
    # Drive the real mailbox synchronously until the replacement is ready.
    worker._set_admission("ordinary")
    state = worker._machine
    state.tick(lambda: False)
    _, previous, scope, _ = worker.local_snapshot()
    assert previous is not None
    assert state.command("next", None, lambda: False) == Outcome.OK
    for _ in range(2):
        status, ticket = worker.control_snapshot()
        assert status.membership_id == 2 and status.allows_setup
        assert playback_client.read_status().code == "unavailable"
        controls = control_state(status)
        assert controls.enabled and not controls.seekable and not controls.audio
        assert ticket is None
        assert seek(ticket).result(timeout=0) == Outcome.UNAVAILABLE
        state.tick(lambda: False)

    video.presenter.snapshot = lambda **kwargs: ContentSnapshot(
        active=False, ended=True
    )
    video.now = state.poll_at
    state.tick(lambda: False)
    status, current = worker.control_snapshot()
    assert status.membership_id == 3 and control_state(status).seekable
    assert current not in (None, previous)
    assert seek(previous).result(timeout=0) == Outcome.UNAVAILABLE
    worker.start()
    try:
        assert seek(current).result(timeout=2) == Outcome.OK
        assert ("seek", 10) in video.presenter.calls
    finally:
        worker.join()


def test_video_eof_withdraws_playback_before_planning(video_worker):
    video, worker = video_worker
    state = worker._machine
    state.tick(lambda: False)
    assert playback_client.read_status().code == "playing"
    ticket = worker.control_snapshot()[1]
    assert ticket is not None
    plan = video.planner.next

    def next_after_eof():
        observed = playback_client.read_status()
        assert observed.code == "unavailable" and observed.instance is None
        status, current = worker.control_snapshot()
        assert status.video.ended and status.sequence_instance is None
        assert current is None
        return plan()

    video.planner.next = next_after_eof
    video.presenter.content = ContentSnapshot(active=False, ended=True)
    video.now = state.poll_at
    state.tick(lambda: False)
    assert worker.status.membership_id == 2
    assert worker.control_snapshot()[1] not in (None, ticket)
    assert playback_client.read_status().code == "playing"


@pytest.mark.parametrize("paused", [True, False])
def test_expired_photo_withdrawn_before_utility_ready(
    listener, catalog, rendering, paused
):
    db, policy = single_image(catalog)
    worker = PlaybackWorker.for_surfaces(db, policy, rendering.surfaces, Event())
    listener.player = worker
    state = worker._machine
    now = 0
    state.clock = state.static.exposure.clock = lambda: now
    state.tick(lambda: False)
    if paused:
        state.command("pause", None, lambda: False)
    assert playback_client.read_status().code == ("paused" if paused else "playing")
    show = rendering.trusted.show_utility

    def start_clock(*args, **kwargs):
        assert rendering.trusted.url is None
        observed = playback_client.read_status()
        assert observed.code == "loading" and observed.instance is None
        show(*args, **kwargs)

    rendering.trusted.show_utility = start_clock
    now = 301
    state.tick(lambda: False)
    observed = playback_client.read_status()
    assert observed.code == ("paused_saver" if paused else "saver")
    assert observed.instance is None


def test_timed_video_withdrawn_before_revalidating_replacement(listener):
    video = Harness("video", override=1)
    listener.player = video
    video.tick()
    assert playback_client.read_status().code == "playing"
    revalidate = video.planner.revalidate

    def after_clear(step):
        observed = playback_client.read_status()
        assert observed.code == "loading" and observed.instance is None
        return revalidate(step)

    video.planner.revalidate = after_clear
    video.tick(1)
    assert video.status.membership_id == 2


def test_seek_discovering_eof_retires_playback_without_claiming_success(
    listener, catalog, browser
):
    controller, surfaces, _ = browser
    db, policy, _ = composition(catalog, media="video")
    worker = PlaybackWorker.for_surfaces(db, policy, surfaces, Event())
    listener.player = worker
    state = worker._machine
    state.tick(lambda: False)
    assert playback_client.read_status().code == "playing"
    # Drive the worker synchronously so the seek observes EOF before a poll.
    wait_for(lambda: evaluate(controller, "document.querySelector('video').ended"), 8)
    assert state.command("seek_relative", 1, lambda: False) == "unavailable"
    assert surfaces.active == "none"
    observed = playback_client.read_status()
    assert observed.code == "unavailable" and observed.instance is None
    assert worker.control_snapshot()[1] is None


def test_observed_occurrence_and_layer_repairs(sources_ui, player):
    _, client, _, _, _ = sources_ui
    owner, _ = player
    owner.status = PlaybackStatus(
        state="playing",
        kind="rich",
        sequence_instance="a" * 64,
        sequence_id=2,
        membership_id=2**63 - 1,
        layers=(
            ("photo_strip", "partial"),
            ("video", "unavailable"),
            ("image", "covered"),
            ("text_panel", "truncated"),
        ),
        observed_ns=monotonic_ns(),
    )
    observed = playback_client.read_status()
    assert observed.layers == owner.status.layers
    page = client.get("/").text
    assert f"Observed occurrence {owner.status.membership_id}" in page
    assert (
        "missing cells" in page and "text shortened" in page and "Source health" in page
    )
    assert owner.status.sequence_instance not in page


@pytest.mark.parametrize(
    ("state", "layers", "codes"),
    [
        (
            "playing",
            (("image", "ready"), ("weather", "ready"), ("weather", "ready")),
            "AZZ",
        ),
        ("paused", (("video", "ready"), ("weather", "unavailable")), "Ub"),
        (
            "playing",
            (("weather", "partial"), ("weather", "truncated"), ("weather", "covered")),
            "acd",
        ),
        (
            "playing",
            (
                ("image", "ready"),
                ("image", "fullsize"),
                ("photo_strip", "partial_preview_upscaled"),
            ),
            "+Ae7",
        ),
        ("playing", (("mapped_value", "ready"), ("headlines", "covered")), "!?"),
        (
            "paused",
            (
                ("headlines", "ready"),
                ("photo_strip", "partial_mixed_upscaled"),
                ("mapped_value", "partial"),
            ),
            "+(9#",
        ),
    ],
)
def test_provider_playback_status(sources_ui, player, state, layers, codes):
    _, client, _, _, _ = sources_ui
    owner, _ = player
    owner.status = PlaybackStatus(
        state=state,
        paused=state == "paused",
        kind="rich",
        sequence_instance="a" * 64,
        membership_id=10,
        layers=layers,
        observed_ns=monotonic_ns(),
    )
    assert playback_client.encode_layers(owner.status) == f" a {codes}"
    sample = playback_client.read_status()
    assert (sample.code, sample.membership, sample.layers) == (state, 10, layers)
    page = client.get("/").text
    assert f"<strong>{state.title()}</strong>" in page
    if codes == "Ub":
        assert "weather · Unavailable" in page and "Weather Source" in page
    elif codes == "+Ae7":
        assert (
            "Immich preview fallback" in page
            and "upscaled" in page
            and "missing cells" in page
        )
    elif codes == "acd":
        assert "weather · Degraded · partial" in page


@pytest.mark.parametrize("codes", ["Ae", "+A", "A[", "AZZZZ", "+!?", "!e"])
def test_invalid_layer_reply_is_rejected(player, monkeypatch, codes):
    owner, _ = player
    owner.status = PlaybackStatus(
        state="playing",
        kind="rich",
        sequence_instance="a" * 64,
        observed_ns=monotonic_ns(),
    )
    monkeypatch.setattr(
        "postcardscene.runtime.playback_listener.encode_layers",
        lambda status: f" 1 {codes}",
    )
    assert playback_client.read_status().code == "missing"
