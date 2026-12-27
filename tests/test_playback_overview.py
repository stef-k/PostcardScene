"""Authenticated Overview against the actual private listener and shared catalog."""

import socket
from dataclasses import replace
from threading import Event
from time import monotonic_ns
from types import SimpleNamespace

import pytest
from test_scene_presenter import scene

from postcardscene import domain, playback_client
from postcardscene.catalog import MediaCatalogState
from postcardscene.runtime.panel_control import PanelControl
from postcardscene.runtime.playback_listener import PlaybackListener
from postcardscene.runtime.presentation import PlaybackStatus
from postcardscene.runtime.schedule import ScheduleStatus
from postcardscene.settings import set_active_sequence


@pytest.fixture
def player(tmp_path, monkeypatch):
    panel = PanelControl(None, Event(), tmp_path / "panel.sock")
    owner = SimpleNamespace(status=PlaybackStatus(observed_ns=monotonic_ns()))
    schedule = SimpleNamespace(status=ScheduleStatus())
    listener = PlaybackListener(owner, schedule, panel)
    monkeypatch.setattr(playback_client, "SOCKET_PATH", listener.path)
    panel.start()
    try:
        listener.start()
        yield owner, schedule
    finally:
        listener.stop()
        panel.stop()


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
        desired_active=False,
        applied_active=False,
        observed_ns=monotonic_ns(),
    )
    page = client.get("/").text
    assert "Sleep" in page and "/schedule" in page and "Playing" not in page
    schedule.status = replace(schedule.status, desired_active=True)
    assert "Waiting" in client.get("/").text


def test_pause_at_video_end_cannot_confirm_retired_content(player):
    from test_playback_worker import Harness

    from postcardscene.runtime.presentation import ContentSnapshot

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


def test_clip_retired_before_show_returns_cannot_confirm_playback(player):
    from test_playback_worker import Harness

    owner, _ = player
    video = Harness("video")
    show = video.presenter.show
    video.presenter.show = lambda *a, **kw: replace(show(*a, **kw), retired=True)
    video.tick()
    owner.status = video.status
    assert playback_client.read_status().code == "unavailable"
