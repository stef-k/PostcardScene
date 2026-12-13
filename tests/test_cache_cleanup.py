"""Managed cleanup through the real context lock and Linux cache directories."""

import os
from threading import Event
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
from postcardscene.runtime import cache_cleanup as cleanup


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
    target = put(root / "trusted_image/Default/Cache/secret-url")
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
    browser = browsers[0]
    session = Mock()
    for owner in browsers:
        owner.session = session
    browser.session.client_environment.return_value = {}
    process = Mock()
    process.return_value.exited.return_value = False
    monkeypatch.setattr(chromium, "OwnedProcess", process)
    monkeypatch.setattr(chromium._cdp.socket, "create_connection", Mock())
    monkeypatch.setattr(chromium._cdp, "connect", Mock())
    monkeypatch.setattr(chromium._cdp, "PageControl", Mock())
    metadata = browser._profile.metadata

    def start(*args):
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
