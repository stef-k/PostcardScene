"""Managed cleanup through the real context lock and Linux cache directories."""

import os
from threading import Event

import pytest

from postcardscene import resource_health as health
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
    browser, web = browsers
    profile = browser._profile
    target = put(root / "trusted_image/Default/Cache/item")
    code = put(root / "untrusted_web/Default/Code Cache/code")
    kept = [put(profile.path / "Cookies"), put(root / "trusted_image/Default/other")]
    profile.acquire()
    try:
        assert worker.check().removed == 1
        assert target.exists() and not code.exists()
    finally:
        profile.release()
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
