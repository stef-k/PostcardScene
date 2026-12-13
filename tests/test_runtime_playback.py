"""C3 wiring with the real host, mailbox, presenter and local input endpoint."""

import sys
from queue import Empty, Queue
from threading import Event, Thread
from types import SimpleNamespace

import pytest
from test_canvas_video_browser import composition as video_composition
from test_canvas_video_browser import retired
from test_scene_presenter import Browser, scene, wait_for
from test_scene_presenter import composition as composition

from postcardscene import domain
from postcardscene.catalog import MediaCatalogState
from postcardscene.catalog_requests import request_catalog_reconciliation
from postcardscene.configuration import load_runtime_config
from postcardscene.graphics import WaylandSession
from postcardscene.graphics._capability import CapabilityError
from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumError,
    ChromiumLaunchSpec,
    Failure,
)
from postcardscene.graphics.local_input import emit
from postcardscene.runtime import Lifecycle, RuntimeHost, cli, launch
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import set_active_sequence


@pytest.fixture
def configured(tmp_path, monkeypatch):
    session = WaylandSession(tmp_path / "session")
    session.runtime_directory.mkdir(mode=0o700)
    readiness = Event()
    monkeypatch.setattr(WaylandSession, "managed", lambda: session)
    monkeypatch.setattr(
        WaylandSession,
        "inspect",
        lambda self: SimpleNamespace(available=readiness.is_set()),
    )
    # Keep the real monitor/lifecycle without making host wlr-randr calls.
    monkeypatch.setattr(
        "postcardscene.runtime.output.reconcile_display", lambda *a, **k: None
    )
    group = {"command": (sys.executable,), "overlay_python": sys.executable}
    for key in ("trusted_profile", "web_profile"):
        root = tmp_path / key
        root.mkdir(mode=0o700)
        group[key] = str(root)
    return session, readiness, group


@pytest.fixture
def managed_configuration(configured, monkeypatch):
    session, readiness, group = configured
    keys = {
        BrowserContext.TRUSTED_IMAGE: "trusted_profile",
        BrowserContext.UNTRUSTED_WEB: "web_profile",
    }
    monkeypatch.setattr(
        launch,
        "managed_spec",
        lambda context: ChromiumLaunchSpec(group["command"], group[keys[context]]),
    )
    return session, readiness


@pytest.fixture
def endpoints(monkeypatch):
    calls = []
    browsers = {}
    overlay_starts = []
    overlay_stops = []
    actions = Queue()

    def browser(session, context, spec):
        assert context not in browsers
        browsers[context] = Browser(context, session, calls)
        return browsers[context]

    def overlay(session, system_python):
        def receive(*, timeout_seconds, cancelled):
            try:
                return actions.get(timeout=0.01)
            except Empty:
                return None

        return SimpleNamespace(
            command=(system_python,),
            status=SimpleNamespace(available=True),
            start=lambda **kw: overlay_starts.append(session),
            stop=lambda: overlay_stops.append(session),
            update=lambda *a, **kw: None,
            receive=receive,
        )

    monkeypatch.setattr(launch, "ChromiumController", browser)
    monkeypatch.setattr(launch, "Overlay", overlay)
    return SimpleNamespace(
        calls=calls,
        browsers=browsers,
        starts=overlay_starts,
        stops=overlay_stops,
        actions=actions,
    )


def _web_scenes(database, count):
    with database.transaction(write=True) as db:
        members = []
        for i in range(count):
            source = domain.create_source(
                db,
                name=f"Site {i}",
                kind="web_url",
                configuration={"url": f"https://example.test/{i}"},
            ).id
            members.append((scene(db, f"Site {i}", "web_view", source), None))
        sequence = domain.create_sequence(
            db, name="Web", mode="ordered", memberships=members
        ).id
    set_active_sequence(database, sequence)


def test_operator_disable_overrides_qualification_environment(monkeypatch, tmp_path):
    monkeypatch.delenv("POSTCARDSCENE_CONFIG", raising=False)
    monkeypatch.delenv("POSTCARDSCENE_PLAYBACK_LAUNCH", raising=False)
    assert load_runtime_config()["PLAYBACK_LAUNCH"] is False
    monkeypatch.setenv("POSTCARDSCENE_PLAYBACK_LAUNCH", "managed")
    config = load_runtime_config()
    assert config["PLAYBACK_LAUNCH"] == "managed"
    config = tmp_path / "operator.py"
    config.write_text("PLAYBACK_LAUNCH = False\n")
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    assert load_runtime_config()["PLAYBACK_LAUNCH"] is False


def test_missing_launch_group_never_constructs_browser(catalog, configured, endpoints):
    database, _, _, policy = catalog
    host = RuntimeHost(database, policy, {})
    assert host.playback_worker is host.controls is None
    assert host.catalog_worker is not None
    assert not endpoints.browsers


@pytest.mark.parametrize(
    "change",
    [
        None,
        {"overlay_python": None},
        {"overlay_python": "/not/installed"},
        {"command": ("chromium",)},
        {"command": ("/not/installed",)},
        {"trusted_profile": "/"},
        {"web_profile": None},
        {"mpv": "/usr/bin/mpv"},
    ],
)
def test_invalid_launch_group_fails_before_start(catalog, configured, change):
    database, _, _, policy = catalog
    _, _, group = configured
    if change is None:
        group.pop("web_profile")
    else:
        group.update(change)
    with pytest.raises((ValueError, ChromiumError, CapabilityError)):
        RuntimeHost(database, policy, {"PLAYBACK_LAUNCH": group})


def test_managed_host_launches_with_private_native_caches(
    catalog, configured, monkeypatch, tmp_path
):
    from postcardscene.graphics import chromium
    from postcardscene.graphics.chromium import _launch, _managed

    database, _, _, policy = catalog
    _, ready, _ = configured
    ready.set()
    cache = tmp_path / "cache"
    cache.mkdir(mode=0o700)
    monkeypatch.setattr(_launch, "CACHE_ROOT", cache)
    monkeypatch.setattr(_managed, "HOME", tmp_path)
    monkeypatch.setattr(_managed, "LAUNCHER", sys.executable)
    profiles = {
        BrowserContext.TRUSTED_IMAGE: tmp_path / "trusted_profile",
        BrowserContext.UNTRUSTED_WEB: tmp_path / "web_profile",
    }
    monkeypatch.setattr(_managed, "_managed_profile", profiles.__getitem__)
    browsers = {}
    calls = []

    def controller(session, context, spec):
        browsers[context] = chromium.ChromiumController(session, context, spec)
        return browsers[context]

    def record(argv, environment):
        calls.append(argv)
        raise ChromiumError(Failure.STARTUP_FAILED)

    monkeypatch.setattr(launch, "ChromiumController", controller)
    monkeypatch.setattr(chromium, "OwnedProcess", record)
    RuntimeHost(database, policy, {"PLAYBACK_LAUNCH": "managed"})
    for context, size in (("trusted_image", 33554432), ("untrusted_web", 536870912)):
        browser = browsers[context]
        directory = cache / "chromium" / context
        with pytest.raises(ChromiumError, match="startup_failed"):
            browser.ensure_started()
        assert [arg for arg in calls.pop() if "cache" in arg.split("=")[0]] == [
            f"--disk-cache-dir={directory}",
            f"--disk-cache-size={size}",
        ]
        assert directory.stat().st_mode & 0o777 == 0o700
        directory.rename(directory.with_suffix(".original"))
        directory.symlink_to(profiles[context])
        with pytest.raises(ChromiumError, match="invalid_spec"):
            browser.ensure_started()
        assert not calls


def test_runtime_reuses_local_controls_and_retires_lost_paused_owner(
    catalog, managed_configuration, endpoints
):
    database, _, _, policy = catalog
    session, ready = managed_configuration
    _web_scenes(database, 2)
    host = RuntimeHost(database, policy, {"PLAYBACK_LAUNCH": "managed"})
    assert host.controls.playback is host.playback_worker
    assert host.controls.overlay.command == ("/usr/bin/python3",)
    assert host.output_monitor.session is session
    assert all(browser.session is session for browser in endpoints.browsers.values())
    owner = Thread(target=host.run)
    owner.start()
    try:
        wait_for(lambda: host.playback_worker.status.state == "playing")
        assert not endpoints.starts
        ready.set()
        wait_for(lambda: host.controls.status.available)
        emit(session, "next")
        wait_for(lambda: host.controls._painted_scope is not None)
        endpoints.actions.put("next")
        wait_for(lambda: endpoints.calls[-1][1] == "https://example.test/1")
        actions = [action for _, action in endpoints.calls[2:]]
        assert actions[:2] == ["blank", "https://example.test/0"]
        assert "blank" in actions[2:-1] and "stop" not in actions
        controls_thread = host.controls.thread
        playback_thread = host.playback_worker.thread
        ready.clear()
        wait_for(lambda: not host.controls.channel.path.exists())
        assert not host.controls.status.available
        ready.set()
        wait_for(lambda: host.controls.status.available)
        assert host.controls.thread is controls_thread and controls_thread.is_alive()
        assert (
            host.playback_worker.thread is playback_thread
            and playback_thread.is_alive()
        )
        assert host.playback_worker.status.state == "playing"
        wait_for(lambda: host.controls._painted_scope is not None)
        endpoints.actions.put("previous")
        wait_for(lambda: endpoints.calls[-1][1] == "https://example.test/0")
        endpoints.actions.put("toggle_pause")
        wait_for(lambda: host.playback_worker.status.state == "paused")
        before = len(endpoints.calls)
        endpoints.browsers[BrowserContext.UNTRUSTED_WEB].dead = True
        wait_for(lambda: endpoints.calls[-1][1] == "saver")
        assert host.playback_worker.status.paused
        assert endpoints.calls[before][1] == "stop"
        wait_for(
            lambda: (
                host.controls._painted_scope is host.playback_worker.local_snapshot()[2]
            )
        )
        endpoints.actions.put("next")
        wait_for(lambda: endpoints.calls[-1][1] == "https://example.test/1")
    finally:
        host.request_shutdown()
        owner.join(8)
    assert not owner.is_alive() and host.status.state == Lifecycle.STOPPED
    assert endpoints.starts == endpoints.stops == [session, session]
    assert len(endpoints.browsers) == 2
    assert not host.controls.channel.path.exists()
    assert not any(b.url for b in endpoints.browsers.values())


@pytest.mark.parametrize("kind", ["image", "video", "web", "cleanup_failure"])
def test_runtime_exit_cancels_pending_delivery_and_joins_owners(
    catalog, managed_configuration, endpoints, kind, monkeypatch, capsys, request
):
    db, source, _, policy = catalog
    _, ready = managed_configuration
    ready.set()
    if kind == "image":
        request.getfixturevalue("composition")
    elif kind == "video":
        video_composition(catalog, media="corrupt")
    else:
        _web_scenes(db, 1)
    host = RuntimeHost(db, policy, {"PLAYBACK_LAUNCH": "managed"})
    actual = []
    pending = Event()

    def navigate(url, *, cancelled, timeout_seconds):
        actual.append(url)
        pending.set()
        wait_for(cancelled)
        raise ChromiumError(Failure.CANCELLED)

    trusted, web = endpoints.browsers.values()
    trusted.navigate_frame = web.navigate = navigate
    if kind == "video":
        blank = trusted.blank
        trusted.blank = lambda *, cancelled, timeout_seconds: blank(cancelled=cancelled)
    if kind == "cleanup_failure":

        def fail():
            raise ChromiumError(Failure.CLEANUP_FAILED)

        web.on_stop = fail

    catalog_finished = Event()

    def stop():
        def handled():
            with db.transaction() as s:
                return not s.get(MediaCatalogState, source).refresh_pending

        try:
            if not pending.wait(4):
                return
            wait_for(lambda: host.controls.status.available)
            request_catalog_reconciliation(db, source)
            # The catalog finishes while pending browser work is blocked.
            wait_for(handled)
            catalog_finished.set()
        finally:
            host.request_shutdown()

    stopper = Thread(target=stop)
    stopper.start()
    monkeypatch.setattr(cli, "RuntimeHost", lambda *args: host)
    monkeypatch.setattr(
        cli,
        "load_runtime_config",
        lambda: {"DATABASE_PATH": db.path, "MEDIA_ALLOWED_ROOTS": []},
    )
    assert cli.main() == (1 if kind == "cleanup_failure" else 0)
    stopper.join(5)
    assert not stopper.is_alive() and pending.is_set() and catalog_finished.is_set()
    assert host.status.state == (
        Lifecycle.ERROR if kind == "cleanup_failure" else Lifecycle.STOPPED
    )
    assert host.playback_worker.submit("next").result() == Outcome.REJECTED
    if kind == "cleanup_failure":
        assert host.playback_worker.failure == "cleanup_failed"
        assert "failed and cannot continue" in capsys.readouterr().err
    else:
        assert all(not browser.url for browser in endpoints.browsers.values())
        if kind in {"image", "video"}:
            retired(actual[0])
    assert not host.controls.channel.path.exists()
    assert not any(
        c.thread.is_alive()
        for c in (
            host.playback_worker,
            host.controls,
            host.catalog_worker,
            host.output_monitor,
        )
    )
