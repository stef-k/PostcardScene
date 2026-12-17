"""The two process entrypoints share operator-owned filesystem authority."""

import os
import stat
from types import SimpleNamespace

import pytest

from postcardscene import configuration
from postcardscene.configuration import load_runtime_config
from postcardscene.filesystem_source import InvalidSource, PathPolicy
from postcardscene.runtime import cli
from postcardscene.web import create_app

ENROLLED_CEC = (
    "PANEL_POWER_RUNTIME_ENABLED = True\n"
    "DISPLAY_CONNECTOR = 'HDMI-A-2'\n"
    "CEC_PROVISION_PLAYBACK = True\n"
)


def managed_config_at(monkeypatch, path):
    """Keep the real file checks, except for the disposable /tmp ancestor."""
    tmp = os.stat("/tmp")
    root_owned = configuration._require_root_owned

    def check(info):
        if (info.st_dev, info.st_ino) != (tmp.st_dev, tmp.st_ino):
            root_owned(info)

    monkeypatch.setattr(configuration, "_require_root_owned", check)
    monkeypatch.setattr(configuration, "MANAGED_CONFIG", path)
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(path))
    monkeypatch.setenv("POSTCARDSCENE_MANAGED_RUNTIME", "1")


def test_web_runtime_share_trusted_roots_and_database(tmp_path, monkeypatch):
    config = tmp_path / "operator.py"
    database = tmp_path / "state.sqlite3"
    root = tmp_path / "media"
    config.write_text(
        f"DATABASE_PATH = {str(database)!r}\n"
        f"MEDIA_ALLOWED_ROOTS = [{str(root)!r}]\n"
        "TRUSTED_HOSTS = ['localhost']\n"
    )
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    runtime = load_runtime_config()
    app = create_app()
    assert runtime["DATABASE_PATH"] == app.config["DATABASE_PATH"] == str(database)
    assert (
        PathPolicy(runtime["MEDIA_ALLOWED_ROOTS"])
        == PathPolicy(app.config["MEDIA_ALLOWED_ROOTS"])
        == PathPolicy([root])
    )
    assert "TRUSTED_HOSTS" not in runtime
    assert runtime["PANEL_POWER_RUNTIME_ENABLED"] is False
    assert not database.exists()


def test_default_policy_has_no_authority(monkeypatch):
    monkeypatch.delenv("POSTCARDSCENE_CONFIG", raising=False)
    assert create_app().config["MEDIA_ALLOWED_ROOTS"] == ()
    assert load_runtime_config()["MEDIA_ALLOWED_ROOTS"] == ()


@pytest.mark.parametrize("contents", ["missing", "unreadable"])
def test_config_file_failure_is_not_ignored(tmp_path, monkeypatch, capsys, contents):
    config = tmp_path / "operator.py"
    if contents == "unreadable":
        config.write_text("DATABASE_PATH = '/private/state'\n")
        config.chmod(0)
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    try:
        with pytest.raises(OSError):
            create_app()
        with pytest.raises(OSError):
            load_runtime_config()
        assert cli.main() == 1
        assert capsys.readouterr().err == (
            "INFO Runtime startup beginning.\n"
            "ERROR Runtime failed and cannot continue.\n"
        )
    finally:
        if config.exists():
            config.chmod(0o600)


@pytest.mark.parametrize("roots", ["'/media'", "['relative']", "['/']"])
def test_runtime_rejects_invalid_roots_before_host_start(tmp_path, monkeypatch, roots):
    config = tmp_path / "operator.py"
    config.write_text(f"MEDIA_ALLOWED_ROOTS = {roots}\n")
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    with pytest.raises(InvalidSource):
        PathPolicy(load_runtime_config()["MEDIA_ALLOWED_ROOTS"])
    monkeypatch.setattr(cli, "RuntimeHost", lambda *args: pytest.fail("host started"))
    assert cli.main() == 1


@pytest.mark.parametrize(
    "setting",
    [
        "PANEL_POWER_RUNTIME_ENABLED = 1",
        "PANEL_POWER_RUNTIME_ENABLED = 'true'",
        "DDC_DISPLAY = 2",
        "DISPLAY_CONNECTOR = 'DP-1'",
        "CEC_DEVICE = '/dev/cec0'",
        "PANEL_POWER_RUNTIME_ENABLED = True\nCEC_DEVICE = '/dev/cec01'",
        "PANEL_POWER_RUNTIME_ENABLED = True\nDDC_DISPLAY = True",
        "PANEL_POWER_RUNTIME_ENABLED = True\nDDC_DISPLAY = 10000",
        "PANEL_POWER_RUNTIME_ENABLED = True\nDISPLAY_CONNECTOR = 'DP-1'",
        "PANEL_POWER_RUNTIME_ENABLED = True\nDISPLAY_CONNECTOR = 'HDMI-A-1'\n"
        "CEC_PROVISION_PLAYBACK = True",
    ],
)
def test_invalid_panel_configuration_fails_before_start(tmp_path, monkeypatch, setting):
    config = tmp_path / "operator.py"
    config.write_text(setting)
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    with pytest.raises(ValueError):
        load_runtime_config()
    monkeypatch.setattr(cli, "RuntimeHost", lambda *args: pytest.fail("host started"))
    assert cli.main() == 1


def test_valid_panel_configuration(tmp_path, monkeypatch):
    config = tmp_path / "operator.py"
    config.write_text(
        "PANEL_POWER_RUNTIME_ENABLED = True\nCEC_DEVICE = '/dev/cec0'\n"
        "DDC_DISPLAY = 2\nDISPLAY_CONNECTOR = 'HDMI-A-1'\n"
    )
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    result = load_runtime_config()
    assert result["PANEL_POWER_RUNTIME_ENABLED"] is True
    assert result["CEC_DEVICE"] == "/dev/cec0"
    assert result["CEC_PROVISION_PLAYBACK"] is False
    assert result["DDC_DISPLAY"] == 2
    assert result["DISPLAY_CONNECTOR"] == "HDMI-A-1"


def test_graphics_connector_independent_of_panel_enablement(tmp_path, monkeypatch):
    config = tmp_path / "operator.py"
    config.write_text("DISPLAY_CONNECTOR = 'HDMI-A-2'\n")
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    result = load_runtime_config()
    assert result["PANEL_POWER_RUNTIME_ENABLED"] is False
    assert result["DISPLAY_CONNECTOR"] == "HDMI-A-2"


def test_cec_enrollment_requires_protected_managed_config(tmp_path, monkeypatch):
    config = tmp_path / "config.py"
    monkeypatch.setattr(configuration, "MANAGED_CONFIG", config)
    monkeypatch.setenv("POSTCARDSCENE_CONFIG", str(config))
    monkeypatch.setenv("POSTCARDSCENE_MANAGED_RUNTIME", "1")
    fstat = os.fstat
    owner = 0

    def installed_metadata(fd):
        info = fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            return SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o750)
        return SimpleNamespace(
            st_uid=owner, st_mode=info.st_mode, st_nlink=info.st_nlink
        )

    monkeypatch.setattr(configuration.os, "fstat", installed_metadata)
    enabled = "PANEL_POWER_RUNTIME_ENABLED = True\nCEC_PROVISION_PLAYBACK = True\n"
    config.write_text(enabled)
    config.chmod(0o640)
    with pytest.raises(ValueError, match="HDMI authority"):
        load_runtime_config()
    config.write_text(enabled + "DISPLAY_CONNECTOR = 'HDMI-A-2'\n")
    assert load_runtime_config()["CEC_PROVISION_PLAYBACK"] is False
    approval = tmp_path / "cec-playback"
    approval.write_text("HDMI-A-1\n")
    approval.chmod(0o640)
    assert load_runtime_config()["CEC_PROVISION_PLAYBACK"] is False
    approval.write_text("HDMI-A-2\n")
    assert load_runtime_config()["CEC_PROVISION_PLAYBACK"] is True
    approval.chmod(0o660)
    assert load_runtime_config()["CEC_PROVISION_PLAYBACK"] is False
    approval.chmod(0o640)
    approval.rename(tmp_path / "indirect-approval")
    approval.symlink_to(tmp_path / "indirect-approval")
    assert load_runtime_config()["CEC_PROVISION_PLAYBACK"] is False
    owner = 1001
    with pytest.raises(ValueError, match="root-controlled"):
        load_runtime_config()
    owner = 0
    config.chmod(0o660)
    with pytest.raises(ValueError, match="root-controlled"):
        load_runtime_config()
    config.rename(tmp_path / "indirect.py")
    config.symlink_to(tmp_path / "indirect.py")
    with pytest.raises(OSError):
        load_runtime_config()


def test_video_consent_is_bound_to_host_mode(tmp_path, monkeypatch):
    config = tmp_path / "config.py"
    managed_config_at(monkeypatch, config)
    monkeypatch.setattr(configuration, "_require_root_owned", lambda info: None)
    monkeypatch.setattr(
        configuration.grp, "getgrnam", lambda name: SimpleNamespace(gr_gid=os.getgid())
    )
    config.write_text("TRUSTED_HOSTS=['frame.example']\n")
    direct = load_runtime_config()["VIDEO_TRANSPORT"]
    assert direct == "direct-loopback" and not configuration.video_approved(direct)
    approval = tmp_path / "video-export"
    approval.write_text("direct-loopback\n")
    approval.chmod(0o640)
    assert not configuration.video_approved(direct)
    approval.write_text("direct-loopback remote-only-since-boot\n")
    assert not configuration.video_approved(direct)
    approval.write_text("direct-loopback trial-remote-video\n")
    assert not configuration.video_approved(direct)
    boot = tmp_path / "boot_id"
    boot.write_text("6adc0545-71e2-439d-8dd1-0c334b7de005\n")
    parent = tmp_path / "system-postcardscene.slice"
    parent.mkdir()
    active = tmp_path / "venv"
    active.symlink_to("old/venv")
    monkeypatch.setattr(configuration, "BOOT_ID", boot)
    monkeypatch.setattr(configuration, "VIDEO_SLICE", parent)
    monkeypatch.setattr(configuration, "ACTIVE_ENV", active)

    def enroll(mode):
        approval.write_text(
            f"{mode} trial-remote-video {configuration.video_generation()}\n"
        )
        assert configuration.video_approved(mode)

    enroll(direct)
    parent.rename(tmp_path / "previous")
    assert not configuration.video_approved(direct)
    parent.mkdir()
    assert not configuration.video_approved(direct)
    enroll(direct)
    boot.write_text("e6315762-dd53-402b-8c28-1a707e065dea\n")
    assert not configuration.video_approved(direct)
    enroll(direct)
    phase = tmp_path / "update-state.json"
    phase.write_text("prepared")
    assert not configuration.video_approved(direct)
    active.unlink()
    active.symlink_to("new/venv")
    phase.unlink()
    assert not configuration.video_approved(direct)
    enroll(direct)
    # Same-version restore and rollback both republish config, even for equal bytes.
    for _ in range(2):
        restored = tmp_path / "replacement"
        restored.write_bytes(config.read_bytes())
        restored.replace(config)
        assert not configuration.video_approved(direct)
        enroll(direct)
    approval.unlink()
    assert not configuration.video_approved(direct)
    approval.touch(mode=0o640)
    enroll(direct)
    lan = configuration.video_transport(
        dict(WEB_BIND_HOST="0.0.0.0", WEB_ALLOW_INSECURE_REMOTE_HTTP=True)
    )
    assert lan == "direct-plaintext-lan" and not configuration.video_approved(lan)
    tls = dict(
        WEB_TRANSPORT_MODE="reverse_proxy_https", TRUSTED_HOSTS=["frame.example"]
    )
    enroll("https-caddy-v1")
    assert configuration.video_approved(configuration.video_transport(tls))
    assert not configuration.video_approved(
        configuration.video_transport(tls | dict(WEB_BIND_PORT=8090))
    )
    approval.chmod(0o644)
    assert not configuration.video_approved("https-caddy-v1")
    approval.rename(tmp_path / "file")
    approval.symlink_to(tmp_path / "file")
    assert not configuration.video_approved("https-caddy-v1")
