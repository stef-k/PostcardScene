"""C3a ownership at the controller and existing service boundaries."""

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from postcardscene.graphics import chromium, cli
from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumError,
    ChromiumLaunchSpec,
    _managed,
    _snap_scope,
)

_OWNER = """
import sys
from pathlib import Path
from postcardscene.graphics import chromium
from postcardscene.graphics.chromium import BrowserContext, ChromiumController, ChromiumLaunchSpec
from postcardscene.graphics.chromium import _snap_scope as scope
from types import SimpleNamespace

root, unit, mode, launcher = sys.argv[1:]
root = Path(root)
scope._UNIT = unit
scope._RUNTIME = root / "run"
chromium.SNAP_LAUNCHER = launcher
environment = {"XDG_RUNTIME_DIR": str(scope.USER_RUNTIME_ROOT / str(scope.os.geteuid()))}
session = SimpleNamespace(
    inspect=lambda: SimpleNamespace(available=True),
    client_environment=lambda: environment,
)
spec = ChromiumLaunchSpec((launcher,), root / "web", home=root)
controller = ChromiumController(session, BrowserContext.UNTRUSTED_WEB, spec)
slot = scope.SnapScope
if mode == "before_exec":
    contains = slot._contains
    def wait_before_gate(self, process):
        if contains(self, process):
            (root / "gated").touch()
            sys.stdin.read()
        return False
    slot._contains = wait_before_gate

def connect(*args):
    root.joinpath("ready").touch()
    sys.stdin.read()
    return object()

chromium._cdp.connect_browser = connect
controller.ensure_started()
"""

_BROWSER = """import os, subprocess, sys, time
from pathlib import Path

home = Path.home()
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                         start_new_session=True)
scratch = home / "scratch"
scratch.mkdir(exist_ok=True)
(scratch / "retained").touch()
home.joinpath("pids.new").write_text(f"{os.getpid()} {child.pid}")
home.joinpath("pids.new").replace(home / "pids")
time.sleep(30)
"""


def _wait_for(check):
    end = time.monotonic() + 8
    while not (value := check()):
        if time.monotonic() >= end:
            pytest.fail("Managed browser fixture did not converge.")
        time.sleep(0.01)
    return value


def _live(pid):
    try:
        info = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1]
    except FileNotFoundError:
        return False
    return info.split()[0] != "Z"


@pytest.fixture
def reserved_slot(tmp_path, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("requires a non-root appliance UID")
    unit = f"snap.pcstest.pcstest-{uuid4()}.scope"
    monkeypatch.setattr(_snap_scope, "_UNIT", unit)
    run = tmp_path / "run"
    run.mkdir(mode=0o750)
    run.chmod(0o750)
    monkeypatch.setattr(_snap_scope, "_RUNTIME", run)
    monkeypatch.setattr(
        _managed.pwd, "getpwnam", lambda _: SimpleNamespace(pw_uid=os.geteuid())
    )
    return _snap_scope.SnapScope()


@pytest.fixture
def manager_environment(reserved_slot):
    env = {"XDG_RUNTIME_DIR": str(reserved_slot._user_runtime)}
    status = subprocess.run(
        ["/usr/bin/systemctl", "--user", "show-environment"],
        env=env,
        capture_output=True,
        timeout=3,
        check=False,
    )
    if status.returncode:
        pytest.skip("requires a non-root systemd user manager")
    return env


def test_service_recovery_without_user_manager_needs_kernel_proof(
    tmp_path, monkeypatch, capsys, reserved_slot
):
    root = tmp_path / "cgroups"
    directory = root / reserved_slot.group[1:]
    root.mkdir()
    (root / "cgroup.controllers").touch()
    monkeypatch.setattr(_snap_scope, "_CGROUP", root)
    monkeypatch.setattr(sys, "argv", ["graphics", "retire-managed-browser"])

    def disconnected(argv, **kwargs):
        assert argv[-2:] == ["stop", _snap_scope._UNIT]
        assert kwargs["timeout"] <= 3
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(_snap_scope.subprocess, "run", disconnected)
    assert cli.main() == 0  # No cgroup on the unified hierarchy, even without a bus.
    directory.mkdir(parents=True)
    (directory / "cgroup.events").write_text("populated 1\n")
    assert cli.main() == 1  # A disconnected manager did not prove retirement.
    assert capsys.readouterr().err == "Managed browser cleanup could not be verified.\n"


@pytest.mark.parametrize("when", ["before_exec", "after_exec"])
def test_reserved_scope_recovers_owner_death_without_profiles(
    tmp_path, monkeypatch, reserved_slot, manager_environment, when
):
    for role in ("trusted", "web"):
        (tmp_path / role).mkdir(mode=0o700)
    launcher = tmp_path / "chromium"
    launcher.write_text(f"#!{sys.executable}\n{_BROWSER}")
    launcher.chmod(0o700)
    args = [sys.executable, "-c", _OWNER, str(tmp_path), _snap_scope._UNIT]
    with subprocess.Popen([*args, when, str(launcher)], stdin=subprocess.PIPE) as owner:
        try:
            if when == "before_exec":
                _wait_for((tmp_path / "gated").exists)
            else:
                _wait_for((tmp_path / "pids").exists)
                pids = [int(value) for value in (tmp_path / "pids").read_text().split()]
                assert len(pids) == 2 and all(_live(pid) for pid in pids)
                assert os.getsid(pids[0]) != os.getsid(pids[1])
                with pytest.raises(ChromiumError, match="cleanup_failed"):
                    _managed.retire_managed_browser()  # A live owner holds the slot.
            owner.kill()
            owner.wait(timeout=5)

            for role in ("trusted", "web"):
                (tmp_path / role).chmod(0o750)
            monkeypatch.setattr(sys, "argv", ["graphics", "retire-managed-browser"])
            assert cli.main() == 0
            assert cli.main() == 0
            if when == "before_exec":
                assert not (tmp_path / "pids").exists()
            else:
                _wait_for(lambda: not any(_live(pid) for pid in pids))
                assert (tmp_path / "scratch/retained").is_file()
            assert not reserved_slot._populated()
        finally:
            if owner.poll() is None:
                owner.kill()
                owner.wait(timeout=5)
            reserved_slot.recover()


def test_managed_retirement_does_not_depend_on_valid_cdp_metadata(
    tmp_path, monkeypatch, reserved_slot, manager_environment
):
    profile_root = tmp_path / "trusted"
    profile_root.mkdir(mode=0o700)
    launcher = tmp_path / "chromium"
    launcher.write_text(f"#!{sys.executable}\n{_BROWSER}")
    launcher.chmod(0o700)
    monkeypatch.setattr(chromium, "SNAP_LAUNCHER", str(launcher))
    monkeypatch.setattr(chromium._cdp, "connect_browser", lambda *args: object())
    monkeypatch.setattr(
        chromium._cdp,
        "PageControl",
        lambda *args: SimpleNamespace(
            attach=lambda *args: None,
            navigate=lambda *args: None,
            close=lambda: None,
        ),
    )
    session = SimpleNamespace(
        inspect=lambda: SimpleNamespace(available=True),
        client_environment=lambda: manager_environment,
    )
    spec = ChromiumLaunchSpec((str(launcher),), profile_root, home=tmp_path)
    controller = ChromiumController(session, BrowserContext.TRUSTED_IMAGE, spec)
    sentinel = tmp_path / "unrelated"
    sentinel.write_text("unchanged")
    metadata = profile_root / "profile/DevToolsActivePort"
    try:
        controller.ensure_started()
        _wait_for((tmp_path / "pids").exists)
        metadata.symlink_to(sentinel)
        controller.stop()
        assert not reserved_slot._populated()
        assert metadata.is_symlink() and sentinel.read_text() == "unchanged"
        with pytest.raises(ChromiumError, match="invalid_spec") as failure:
            controller.ensure_started()
        assert not failure.value.cleanup_failed
    finally:
        controller.stop()


def test_competing_context_cannot_retire_the_slot(tmp_path, monkeypatch, reserved_slot):
    reserved_slot.acquire()
    monkeypatch.setattr(chromium, "SNAP_LAUNCHER", "/qualified/snap")
    profile = tmp_path / "trusted"
    profile.mkdir(mode=0o700)
    spec = ChromiumLaunchSpec(("/qualified/snap",), profile, home=tmp_path)
    session = SimpleNamespace(
        inspect=lambda: SimpleNamespace(available=True), client_environment=dict
    )
    try:
        controller = ChromiumController(session, BrowserContext.TRUSTED_IMAGE, spec)
        with pytest.raises(ChromiumError, match="startup_failed") as failure:
            controller.ensure_started()
        assert not failure.value.cleanup_failed
    finally:
        reserved_slot.release()


def test_missing_manager_does_not_release_browser_gate(
    tmp_path, monkeypatch, reserved_slot
):
    if not Path("/usr/bin/systemd-run").exists():
        pytest.skip("requires the packaged systemd-run binary")
    (tmp_path / "cgroups").mkdir()
    (tmp_path / "cgroups/cgroup.controllers").touch()
    monkeypatch.setattr(_snap_scope, "_CGROUP", tmp_path / "cgroups")
    profile = tmp_path / "profile-root"
    profile.mkdir(mode=0o700)
    launcher = tmp_path / "chromium"
    launcher.write_text(f"#!{sys.executable}\n{_BROWSER}")
    launcher.chmod(0o700)
    monkeypatch.setattr(chromium, "SNAP_LAUNCHER", str(launcher))
    spec = ChromiumLaunchSpec((str(launcher),), profile, home=tmp_path)
    session = SimpleNamespace(
        inspect=lambda: SimpleNamespace(available=True),
        client_environment=lambda: {"XDG_RUNTIME_DIR": str(tmp_path / "not-a-session")},
    )
    controller = ChromiumController(session, BrowserContext.TRUSTED_IMAGE, spec)
    with pytest.raises(ChromiumError, match="startup_failed") as failure:
        controller.ensure_started(timeout_seconds=2)
    assert not failure.value.cleanup_failed
    assert not (tmp_path / "pids").exists()
    assert not (tmp_path / ".chromium-browser.init").exists()
