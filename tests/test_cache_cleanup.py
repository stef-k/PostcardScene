"""Managed cleanup through the real context lock and Linux cache directories."""

import os
from contextlib import nullcontext
from threading import Event, Thread
from unittest.mock import Mock

import pytest

from postcardscene import resource_health as health
from postcardscene.graphics import chromium
from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumError,
    ChromiumLaunchSpec,
    _launch,
)
from postcardscene.graphics.surfaces import ContentClass, ContentSurfaces
from postcardscene.runtime import cache_cleanup as cleanup
from postcardscene.runtime.playback import PlaybackWorker
from postcardscene.runtime.presentation import Outcome


@pytest.fixture
def managed(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir(mode=0o700)
    monkeypatch.setattr(_launch, "CACHE_ROOT", cache)
    monkeypatch.setattr(cleanup, "DURABLE", tmp_path)
    browsers = []
    for context in BrowserContext:
        root = tmp_path / context
        root.mkdir(mode=0o700)
        spec = ChromiumLaunchSpec(("/bin/false",), root, managed_cache=True)
        browser = ChromiumController(None, context, spec)
        _launch.launch_arguments(spec, browser._profile)
        browsers.append(browser)
    monkeypatch.setattr(
        cleanup,
        "inspect_resource",
        lambda kind, fd: health.evaluate_space(kind, 10 * health.GIB, 0),
    )
    return cleanup.CacheCleanup(browsers, Event()), browsers, cache / "chromium"


def put(path):
    path.write_bytes(b"private")
    path.chmod(0o600)
    return path


def test_pressure_and_recheck(managed, monkeypatch, caplog):
    worker, browsers, root = managed
    target = put(root / "trusted_image/SceneCanvas/Cache/secret-url")
    free = {"cache": 2 * health.GIB, "durable_state": -1, "runtime": 0}

    def inspect(kind, fd):
        return health.evaluate_space(
            kind, 10 * health.GIB, free[kind] if target.exists() else 2 * health.GIB
        )

    monkeypatch.setattr(cleanup, "inspect_resource", inspect)
    assert worker.check() is None
    free["cache"] = -1
    assert worker.check() is None
    free["durable_state"] = health.GIB - 1
    monkeypatch.setattr(cleanup, "DURABLE", "/proc")
    assert worker.check() is None
    assert target.exists()
    monkeypatch.setattr(cleanup, "DURABLE", root.parent)
    caplog.set_level("INFO")
    assert worker.check().removed == 1
    assert not target.exists()
    assert "cache=healthy durable_state=healthy" in caplog.text
    assert "secret-url" not in caplog.text


def test_ownership_and_preservation(managed, monkeypatch, caplog):
    worker, browsers, root = managed
    browser, _ = browsers
    profile = browser._profile
    target = put(root / "trusted_image/Default/Cache/item")
    code = put(root / "untrusted_web/Default/Code Cache/code")
    kept = [put(profile.path / "Cookies"), put(root / "trusted_image/Default/other")]
    browser._process = object()
    assert worker.check().blocked and target.exists()
    browser._process = None
    put(code)
    profile.acquire()
    try:
        assert worker.check().removed == 1
        assert target.exists() and not code.exists()
    finally:
        profile.release()
    put(profile.metadata)
    assert worker.check().blocked and profile.metadata.read_bytes() == b"private"
    assert target.exists()
    profile.metadata.unlink()
    stale = profile.path / "SingletonLock"
    stale.symlink_to("unknown-123")
    assert worker.check().blocked
    assert target.exists() and stale.is_symlink()
    stale.unlink()
    real_unlink = os.unlink

    def unlink(name, **kwargs):
        with pytest.raises(ChromiumError):
            profile.acquire()
        real_unlink(name, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    assert worker.check().removed == 1
    assert all(p.read_bytes() == b"private" for p in kept)
    assert "cache=critical durable_state=critical" in caplog.text


def test_repeated_passes_cross_rejected_entries_and_rotate_targets(
    managed, monkeypatch
):
    worker, _, root = managed
    cache = root / "trusted_image/Default/Cache"
    for i in range(1100):
        (cache / str(i)).symlink_to("missing")
    for folder in (cache, root / "untrusted_web/Default/Code Cache"):
        child = folder / "data"
        child.mkdir(mode=0o700)
        for i in range(1200):
            put(child / str(i))
    monkeypatch.setattr(cleanup.time, "monotonic", lambda: 0)
    removed = 0
    for _ in range(10):
        result = worker.check()
        assert result.examined <= 1024 and result.removed <= 512
        removed += result.removed
        if removed == 2400:
            break
    assert removed == 2400
    assert len(list(cache.iterdir())) == 1101


def test_rejected_entries_mount_and_depth(managed, monkeypatch):
    worker, _, root = managed
    cache = root / "trusted_image/Default/Cache"
    external = put(root.parent.parent / "media")
    (cache / "link").symlink_to(external.parent)
    (cache / "alias").hardlink_to(external)
    os.mkfifo(cache / "fifo")
    unsafe = put(cache / "unsafe")
    unsafe.chmod(0o666)
    mounted = cache / "bound"
    mounted.mkdir(mode=0o700)
    kept = put(mounted / "private")
    mount = cleanup._mount
    monkeypatch.setattr(
        cleanup,
        "_mount",
        lambda fd: -1 if os.path.samestat(os.fstat(fd), mounted.stat()) else mount(fd),
    )
    folder = cache
    for i in range(7):
        folder = folder / str(i)
        folder.mkdir(mode=0o700)
    big = put(folder / "large")
    os.truncate(big, 2**32)
    deep = folder / "deep"
    deep.mkdir(mode=0o700)
    below = put(deep / "item")
    result = worker.check()
    assert result.blocked and result.removed == 1
    assert not big.exists()
    assert all(
        p.exists()
        for p in (external, cache / "alias", cache / "fifo", unsafe, kept, below)
    )


def test_deadline_and_shutdown_before_unlink(managed, monkeypatch):
    worker, _, root = managed
    item = put(root / "trusted_image/Default/Cache/item")
    now = 0
    original = cleanup._mount

    def mount(fd):
        nonlocal now
        if os.path.samestat(os.fstat(fd), item.stat()):
            now += 0.1
        return original(fd)

    monkeypatch.setattr(cleanup.time, "monotonic", lambda: now)
    monkeypatch.setattr(cleanup, "_mount", mount)
    assert worker.check().limited and item.exists()
    worker.stop.set()
    assert worker.check().limited and item.exists()


def test_startup_retirement_and_host_cooldown(managed, monkeypatch):
    worker, browsers, root = managed
    browser = browsers[0]
    target = put(root / "trusted_image/Default/Cache/item")
    browser._process = type("Process", (), {"stop": lambda self: None})()
    now = 0
    calls = []

    def inspect(kind, fd):
        calls.append(now)
        return health.evaluate_space(
            kind, 10 * health.GIB, 2 * health.GIB if now == 0 else 0
        )

    def advance(seconds):
        nonlocal now
        now += seconds
        if now == 1:
            browser.stop()
        if now == 2:
            assert not target.exists()
            put(target)
            browser.retirements += 1
        if now == 61:
            assert target.exists()
        if now == 62:
            worker.stop.set()

    monkeypatch.setattr(cleanup, "inspect_resource", inspect)
    monkeypatch.setattr(cleanup.time, "monotonic", lambda: now)
    monkeypatch.setattr(worker.stop, "wait", advance)
    worker._run()
    assert calls == [0] * 2 + [1] * 4 + [61] * 4
    assert not target.exists()


def test_resuming_never_follows_a_moved_directory(managed, monkeypatch):
    worker, _, root = managed
    cache = root / "trusted_image/Default/Cache"
    data = cache / "data"
    data.mkdir(mode=0o700)
    for i in range(513):
        put(data / str(i))
    monkeypatch.setattr(cleanup.time, "monotonic", lambda: 0)
    assert worker.check().removed == 512
    moved = data.rename(root.parent.parent / "outside")
    data.mkdir(mode=0o700)
    assert worker.check().blocked
    assert len(list(moved.iterdir())) == 1


@pytest.mark.parametrize("when", ["descent", "file"])
def test_changed_directory_stops_deletion(managed, monkeypatch, when):
    worker, _, root = managed
    child = root / "trusted_image/Default/Cache/data"
    child.mkdir(mode=0o700)
    put(child / "item")
    outside = root.parent.parent / "moved"
    original = os.open

    def replace(name, flags, **kwargs):
        if name == ("data" if when == "descent" else "item") and not outside.exists():
            child.rename(outside)
            child.mkdir(mode=0o700)
            put(child / "item")
        return original(name, flags, **kwargs)

    monkeypatch.setattr(os, "open", replace)
    result = worker.check()
    assert result.blocked and result.removed == 0
    assert (child / "item").exists() and (outside / "item").exists()


@pytest.fixture
def launch(managed, monkeypatch):
    _, browsers, _ = managed
    session = Mock()
    for owner in browsers:
        owner.session = session
    session.client_environment.return_value = {}
    process = Mock()
    process.return_value.exited.return_value = False
    monkeypatch.setattr(chromium, "OwnedProcess", process)
    monkeypatch.setattr(chromium._cdp, "socket", Mock())
    monkeypatch.setattr(chromium._cdp, "connect", Mock())
    monkeypatch.setattr(chromium._cdp, "PageControl", Mock())

    def start(argv, environment):
        metadata = next(
            owner._profile.metadata
            for owner in browsers
            if f"--user-data-dir={owner._profile.path}" in argv
        )
        metadata.write_bytes(b"1234\n/devtools/browser/test")
        metadata.chmod(0o600)
        return process.return_value

    process.side_effect = start
    return process


@pytest.mark.parametrize("change", ["symlink", "replace", "rewrite"])
def test_only_verified_retired_metadata_permits_cleanup(managed, launch, change):
    worker, browsers, root = managed
    browser = browsers[0]
    metadata = browser._profile.metadata
    browser.ensure_started()
    browser.stop()
    target = put(root / "trusted_image/Default/Cache/item")
    assert worker.check().removed == 1
    put(target)
    if change == "symlink":
        metadata.unlink()
        metadata.symlink_to("unknown")
    elif change == "replace":
        metadata.rename(metadata.with_suffix(".old"))
        metadata.write_bytes(metadata.with_suffix(".old").read_bytes())
    else:
        metadata.write_bytes(b"4321\n/devtools/browser/test")
    before = metadata.lstat()
    assert worker.check().blocked and target.exists()
    assert metadata.lstat() == before


def test_selection_preempts_scan_and_reconciles_after_release(
    managed, launch, monkeypatch
):
    worker, browsers, root = managed
    surfaces = ContentSurfaces(*browsers)
    target = put(root / "trusted_image/Default/Cache/item")
    inspecting, release = Event(), Event()
    original = cleanup._mount

    def pause(fd):
        if os.path.samestat(os.fstat(fd), target.stat()):
            inspecting.set()
            assert release.wait(3)
        return original(fd)

    monkeypatch.setattr(cleanup, "_mount", pause)
    thread = Thread(target=worker.check)
    thread.start()
    try:
        assert inspecting.wait(2)
        surfaces.select(ContentClass.TRUSTED_IMAGE)
        assert surfaces.reason == "launch_pending" and not launch.called
    finally:
        release.set()
        thread.join(3)
    try:
        assert target.exists() and not thread.is_alive()
        surfaces.reconcile()
        assert surfaces.active == ContentClass.TRUSTED_IMAGE
        assert surfaces.reason == "ready" and launch.call_count == 1
    finally:
        surfaces.stop()


@pytest.mark.parametrize("suppress", [False, True])
def test_pending_web_launch_retries_same_step_unless_suppressed(
    managed, launch, catalog, suppress
):
    from test_scene_presenter import wait_for
    from test_static_playback import web_sequence

    db, _, _, policy = catalog
    first = "https://example.test/first"
    web_sequence(db, (first, "https://example.test/second"))
    _, browsers, _ = managed
    web = browsers[1]
    control = chromium._cdp.PageControl.return_value
    control.navigate.side_effect = lambda url, deadline: url
    surfaces = ContentSurfaces(*browsers)
    player = PlaybackWorker.for_surfaces(db, policy, surfaces, Event())
    try:
        with web.inactive_cache():
            player.start()
            wait_for(lambda: web.cache_busy)
            if suppress:
                assert player.set_output_suppressed(True).result(1) == Outcome.OK
                assert not launch.called and player.status.output_suppressed
                return
            assert not launch.called
        wait_for(lambda: player.status.state == "playing")
        assert control.navigate.call_args.args[0] == first
        assert launch.call_count == 1
    finally:
        player.join()


@pytest.mark.parametrize("contended", [False, True])
def test_paused_next_continues_after_failed_web_launch(
    managed, launch, catalog, contended
):
    from test_scene_presenter import OLD_URL, Browser, configure_composition, wait_for

    db, policy, *_ = configure_composition(catalog, pair_count=1)
    _, browsers, _ = managed
    web = browsers[1]
    trusted = Browser(BrowserContext.TRUSTED_IMAGE, web.session, [])
    surfaces = ContentSurfaces(trusted, web)
    player = PlaybackWorker.for_surfaces(db, policy, surfaces, Event())
    attempts, failures = [], []

    def navigate(url, deadline):
        if url == OLD_URL:
            attempts.append(player._machine.failures)
            raise ChromiumError(chromium.Failure.NAVIGATION_TIMEOUT)
        return url

    def image(url):
        failures.append(player._machine.failures)
        trusted.decode(url)

    chromium._cdp.PageControl.return_value.navigate.side_effect = navigate
    player.start()
    try:
        wait_for(lambda: player.status.state == "playing")
        assert player.status.membership_id == 1
        assert player.submit("pause").result(2) == Outcome.OK
        trusted.on_frame = image
        _, ticket, scope, _ = player.local_snapshot()
        with web.inactive_cache() if contended else nullcontext():
            result = player.submit_local("next", None, scope=scope, video_ticket=ticket)
            if contended:
                wait_for(lambda: web.cache_busy)
                assert not launch.called and not result.done()
        assert result.result(4) == Outcome.OK
        assert player.status.membership_id == 3 and player.status.paused
        assert attempts == [0, 0] and failures == [1]
    finally:
        player.join()
