import os
from configparser import ConfigParser
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace

import pytest

from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumError,
)
from postcardscene.runtime import RuntimeHost, cli


def test_packaged_runtime_service_contract():
    assets = files("postcardscene.runtime").joinpath("systemd")
    assert {asset.name for asset in assets.iterdir()} == {
        "postcardscene-runtime.service",
        "postcardscene-maintenance.socket",
        "postcardscene-maintenance.service",
    }
    helper = ConfigParser(interpolation=None)
    helper.read_string(assets.joinpath("postcardscene-maintenance.service").read_text())
    isolated = helper["Service"]
    assert isolated["User"] == "psc-maintenance" and isolated.getboolean("DynamicUser")
    assert (
        isolated["SupplementaryGroups"] == "input"
        and isolated["DeviceAllow"] == "char-input r"
    )
    assert (
        isolated["RestrictAddressFamilies"] == "AF_UNIX"
        and isolated["ProtectSystem"] == "strict"
    )
    helper.read_string(assets.joinpath("postcardscene-maintenance.socket").read_text())
    assert (
        helper["Socket"]["SocketUser"] == "postcardscene"
        and helper["Socket"]["SocketMode"] == "0600"
    )
    unit = ConfigParser(interpolation=None)
    unit.optionxform = str
    raw = assets.joinpath("postcardscene-runtime.service").read_text()
    assert "Wants=postcardscene-maintenance.socket\n" in raw
    unit.read_string(raw.replace("Wants=postcardscene-maintenance.socket\n", ""))
    assert {section: dict(unit[section]) for section in unit.sections()} == {
        "Unit": {
            "Description": "PostcardScene runtime",
            "After": "postcardscene-graphics.service",
            "Wants": "postcardscene-graphics.service",
            "StartLimitIntervalSec": "60",
            "StartLimitBurst": "5",
        },
        "Service": {
            "Type": "exec",
            "LimitCORE": "0",
            "User": "postcardscene",
            "Group": "postcardscene",
            "Environment": (
                "POSTCARDSCENE_CONFIG=/etc/postcardscene/config.py "
                "POSTCARDSCENE_MANAGED_RUNTIME=1"
            ),
            "ExecStart": "/opt/postcardscene/venv/bin/postcardscene-runtime",
            "Restart": "on-failure",
            "RestartSec": "5",
            "TimeoutStartSec": "15",
            "TimeoutStopSec": "30",
            "KillMode": "control-group",
            "SendSIGKILL": "yes",
            "PrivateTmp": "yes",
            "ReadOnlyPaths": (
                "-/home/postcardscene/chrome/trusted_image/profile/BrowserMetrics "
                "-/home/postcardscene/chrome/untrusted_web/profile/BrowserMetrics"
            ),
            "StandardOutput": "journal",
            "StandardError": "journal",
        },
        "Install": {"WantedBy": "multi-user.target"},
    }


@pytest.fixture
def managed_chrome(tmp_path, monkeypatch):
    from postcardscene.graphics import WaylandSession
    from postcardscene.graphics.chromium import _managed

    session = WaylandSession(tmp_path / "session")
    session.runtime_directory.mkdir(mode=0o700)
    home = tmp_path / "postcardscene"
    launcher = tmp_path / "chrome"
    launcher.touch(mode=0o700)
    lstat = Path.lstat

    def launcher_metadata(path):
        info = lstat(path)
        if path == launcher:
            return SimpleNamespace(st_uid=0, st_mode=info.st_mode)
        return info

    monkeypatch.setattr(Path, "lstat", launcher_metadata)
    monkeypatch.setattr(_managed, "HOME", home)
    monkeypatch.setattr(_managed, "LAUNCHER", launcher)
    monkeypatch.setattr(_managed.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(
        _managed.platform, "freedesktop_os_release", lambda: {"ID": "ubuntu"}
    )
    monkeypatch.setattr(
        _managed.pwd,
        "getpwnam",
        lambda _: SimpleNamespace(pw_uid=os.geteuid(), pw_dir=str(home)),
    )
    monkeypatch.setattr(WaylandSession, "managed", lambda: session)
    home.mkdir(mode=0o700)
    parent = home / "chrome"
    parent.mkdir(mode=0o700)
    for context in BrowserContext:
        root = parent / context.value
        root.mkdir(mode=0o700)
        marker = root / ".postcardscene-chromium"
        marker.write_text(context.value)
        marker.chmod(0o600)
        (root / "profile").mkdir(mode=0o700)
        (root / "profile/BrowserMetrics").mkdir(mode=0o700)
    return session, home, launcher


def test_managed_contexts_use_pinned_session_and_guarded_chrome_profiles(
    managed_chrome, monkeypatch
):
    from postcardscene.graphics.chromium import _managed

    session, home, launcher = managed_chrome
    parent = home / "chrome"
    with pytest.raises(ChromiumError, match="invalid_spec"):
        ChromiumController.managed(BrowserContext.TRUSTED_IMAGE)
    monkeypatch.setattr(os, "statvfs", lambda _: SimpleNamespace(f_flag=os.ST_RDONLY))
    image = ChromiumController.managed(BrowserContext.TRUSTED_IMAGE)
    web = ChromiumController.managed(BrowserContext.UNTRUSTED_WEB)
    assert image.session is web.session is session
    assert image.spec.command == web.spec.command == (str(launcher),)
    assert image.spec.home == web.spec.home == home
    assert image.spec.profile_root == parent / "trusted_image"
    assert web.spec.profile_root == parent / "untrusted_web"
    web.spec.profile_root.chmod(0o750)
    with pytest.raises(ChromiumError, match="invalid_spec"):
        ChromiumController.managed(BrowserContext.UNTRUSTED_WEB)
    monkeypatch.setattr(
        _managed.platform, "freedesktop_os_release", lambda: {"ID": "debian"}
    )
    with pytest.raises(ChromiumError, match="invalid_spec"):
        ChromiumController.managed(BrowserContext.TRUSTED_IMAGE)


def test_managed_host_launches_with_private_native_caches(
    catalog, managed_chrome, monkeypatch, tmp_path
):
    from postcardscene.graphics import WaylandSession, chromium
    from postcardscene.graphics.chromium import Failure, _launch
    from postcardscene.runtime import launch

    database, _, _, policy = catalog
    monkeypatch.setattr(os, "statvfs", lambda _: SimpleNamespace(f_flag=os.ST_RDONLY))
    monkeypatch.setattr(
        WaylandSession, "inspect", lambda self: SimpleNamespace(available=True)
    )
    assert _launch.CACHE_ROOT == Path("/var/cache/postcardscene")
    cache = tmp_path / "cache"
    monkeypatch.setattr(_launch, "CACHE_ROOT", cache)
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
    host = RuntimeHost(database, policy, {"PLAYBACK_LAUNCH": "managed"})
    assert host.cache_cleanup.browsers == tuple(browsers.values())
    assert host.cache_cleanup.stop is host.stop_event
    with pytest.raises(ChromiumError, match="invalid_spec"):
        browsers[BrowserContext.TRUSTED_IMAGE].ensure_started()
    assert not calls and not cache.exists()
    cache.mkdir(mode=0o700)
    for context, size in (
        ("trusted_image", 33_554_432),
        ("untrusted_web", 536_870_912),
    ):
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
        directory.symlink_to(browser.spec.profile_root)
        with pytest.raises(ChromiumError, match="invalid_spec"):
            browser.ensure_started()
        assert not calls


@pytest.mark.parametrize(
    ("choice", "expected"), [(False, 0), ("managed", 0), ("mapping", 1), (0, 1)]
)
def test_packaged_runtime_accepts_only_disabled_or_pinned_playback(
    catalog, tmp_path, monkeypatch, choice, expected
):
    database = catalog[0]
    profiles = [tmp_path / name for name in ("trusted", "web")]
    for path in profiles:
        path.mkdir(mode=0o700)
    group = {
        "command": ("/usr/bin/true",),
        "trusted_profile": str(profiles[0]),
        "web_profile": str(profiles[1]),
        "overlay_python": "/usr/bin/python3",
    }
    launch = group if choice == "mapping" else choice
    config = tmp_path / "operator.py"
    config.write_text(
        f"DATABASE_PATH = {str(database.path)!r}\nPLAYBACK_LAUNCH = {launch!r}\n"
    )
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    monkeypatch.setenv("POSTCARDSCENE_MANAGED_RUNTIME", "1")
    constructed = []

    def stopped_host(*args):
        constructed.append(args[2]["PLAYBACK_LAUNCH"])
        return SimpleNamespace(run=lambda: None)

    monkeypatch.setattr(cli, "RuntimeHost", stopped_host)
    assert cli.main() == expected
    assert constructed == ([choice] if expected == 0 else [])
    assert not any(list(path.iterdir()) for path in profiles)


@pytest.mark.parametrize(
    "failure", ["startup", "component_cleanup", "database_cleanup"]
)
def test_cli_failures_are_nonzero_and_sanitized(failure, catalog, monkeypatch, capsys):
    sensitive = (
        "secret /private/media https://private.invalid/token /dev/cec9 HDMI-A-99"
    )

    def fail(*args):
        raise RuntimeError(sensitive)

    database = catalog[0]
    host = RuntimeHost(database, catalog[3])
    monkeypatch.setattr(host, "_wait_for_shutdown", host.request_shutdown)
    monkeypatch.setattr(cli, "Database", lambda path: database)
    monkeypatch.setattr(cli, "RuntimeHost", lambda *args: host)
    monkeypatch.setattr(
        cli,
        "load_runtime_config",
        lambda: {"DATABASE_PATH": database.path, "MEDIA_ALLOWED_ROOTS": []},
    )
    if failure == "startup":
        monkeypatch.setattr(cli, "load_runtime_config", fail)
    elif failure == "component_cleanup":
        original_join = host.catalog_worker.join

        def failed_join():
            original_join()
            fail()

        monkeypatch.setattr(host.catalog_worker, "join", failed_join)
    else:
        monkeypatch.setattr(database.engine, "dispose", fail)
    try:
        assert cli.main() == 1
    finally:
        monkeypatch.undo()
    captured = capsys.readouterr()
    assert captured.out == ""
    expected = "INFO Runtime startup beginning.\n"
    if failure != "startup":
        expected += (
            "INFO Runtime entering normal service operation.\n"
            "INFO Runtime shutdown beginning.\n"
        )
        assert not host.catalog_worker.thread.is_alive()
    assert captured.err == expected + "ERROR Runtime failed and cannot continue.\n"
