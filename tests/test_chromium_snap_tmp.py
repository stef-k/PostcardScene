"""The Snap package resets TMPDIR before sourcing the account init hook."""

import errno
import json
import os
import select
import shlex
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from test_runtime_playback import _web_scenes
from test_scene_presenter import wait_for

from postcardscene.graphics import chromium
from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumError,
    ChromiumLaunchSpec,
    Failure,
    _snap_scope,
    _snap_tmp,
)
from postcardscene.runtime import RuntimeHost
from postcardscene.runtime import launch as runtime_launch

_SOCKET_BROWSER = """import os, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

profile = Path(next(arg.split('=', 1)[1] for arg in sys.argv if arg.startswith('--user-data-dir=')))
assert ('--mute-audio' in sys.argv) == (profile.parent.name == 'trusted_image')
signal.signal(signal.SIGTERM, signal.SIG_IGN)
address = Path(tempfile.mkdtemp(prefix='org.chromium.Chromium.')) / 'SingletonSocket'
listener = socket.socket(socket.AF_UNIX)
listener.bind(str(address))
(profile / 'SingletonSocket').symlink_to(address)
if os.getenv('PCS_TEST_CHILD'):
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], start_new_session=True)
    (Path.home() / 'child.pid').write_text(str(child.pid))
path = Path.home() / 'browser.pid'
path.with_suffix('.next').write_text(str(os.getpid()))
path.with_suffix('.next').replace(path)
time.sleep(30)
"""


@pytest.fixture(scope="module")
def user_manager():
    runtime = f"/run/user/{os.geteuid()}"
    result = subprocess.run(
        ["/usr/bin/systemctl", "--user", "show-environment"],
        env={"XDG_RUNTIME_DIR": runtime},
        capture_output=True,
        timeout=3,
        check=False,
    )
    return runtime if result.returncode == 0 else None


def _use_scope_free_launcher(monkeypatch):
    # Keep the init-hook tests usable on CI without a systemd user bus.
    monkeypatch.setattr(
        _snap_scope.SnapScope,
        "command",
        lambda self, argv: ["/bin/sh", "-c", _snap_scope._GATE, "test", *argv],
    )
    monkeypatch.setattr(_snap_scope.SnapScope, "capture", lambda *a: (0, 0))
    monkeypatch.setattr(_snap_scope.SnapScope, "retire", lambda *a: None)
    environment = _snap_tmp.SnapLaunchDirectory.environment

    def use_local_cgroup(owner, record, scope):
        result = environment(owner, record, scope)
        result[_snap_tmp.SCOPE_ENV] = Path("/proc/self/cgroup").read_text().strip()[3:]
        return result

    monkeypatch.setattr(_snap_tmp.SnapLaunchDirectory, "environment", use_local_cgroup)


@pytest.fixture
def snap_launch(monkeypatch, user_manager):
    with TemporaryDirectory(prefix="pcs-test-", dir="/tmp") as name:
        home = Path(name)
        common = home / "snap/chromium/common"
        profile = common / "trusted_image"
        profile.mkdir(mode=0o700, parents=True)
        common.chmod(0o700)
        snap_tmp = home / "isolated-tmp"
        snap_tmp.mkdir(mode=0o700)
        launcher = home / "chromium"
        monkeypatch.setattr(chromium, "SNAP_LAUNCHER", str(launcher))
        if user_manager is None:
            _use_scope_free_launcher(monkeypatch)
        session = SimpleNamespace(
            control_directory=home,
            inspect=lambda: SimpleNamespace(available=True),
            client_environment=lambda: {
                "WAYLAND_DISPLAY": "wayland-0",
                "XDG_RUNTIME_DIR": user_manager or str(home),
            },
        )
        controller = ChromiumController(
            session,
            BrowserContext.TRUSTED_IMAGE,
            ChromiumLaunchSpec((str(launcher),), profile, home=home),
        )
        socket_link = profile / "profile/SingletonSocket"
        worker = home / "socket-worker.py"
        worker.write_text(_SOCKET_BROWSER)

        def launch(*, source_hook, spawn_child=False):
            launcher.write_text(
                "#!/bin/sh\n"
                f"export TMPDIR={shlex.quote(str(snap_tmp))}\n"
                f"export SNAP_USER_COMMON={shlex.quote(str(common))}\n"
                + ('. "$HOME/.chromium-browser.init"\n' if source_hook else "")
                + ("export PCS_TEST_CHILD=1\n" if spawn_child else "")
                + f'exec {shlex.quote(sys.executable)} {shlex.quote(str(worker))} "$@"\n'
            )
            launcher.chmod(0o700)

        def connect(profile, _process, deadline):
            while not (profile.path / "SingletonSocket").exists():
                time.sleep(min(deadline.check(Failure.CDP_STARTUP), 0.01))
            deadline.check(Failure.CDP_STARTUP)
            return object()

        monkeypatch.setattr(chromium._cdp, "connect_browser", connect)
        monkeypatch.setattr(
            chromium._cdp,
            "PageControl",
            lambda *a: SimpleNamespace(
                attach=lambda *a: None,
                navigate=lambda url, *a, **k: url,
                close=lambda: None,
            ),
        )
        try:
            yield controller, home, snap_tmp, socket_link, launch
        finally:
            with suppress(ChromiumError):
                controller.stop()


@pytest.mark.parametrize("cancel", [False, True])
def test_snap_reset_hook_keeps_even_forced_exit_socket_removable(snap_launch, cancel):
    controller, home, snap_tmp, link, launch = snap_launch
    launch(source_hook=True)
    if cancel:
        with pytest.raises(ChromiumError, match="cancelled") as caught:
            controller.ensure_started(cancelled=link.exists, timeout_seconds=3)
        assert not caught.value.cleanup_failed
    else:
        controller.ensure_started(timeout_seconds=3)
        assert link.exists()
        controller.stop()
    assert not link.exists()
    assert not link.is_symlink()
    assert not list((home / "snap/chromium/common").glob("pcs-*"))
    assert not tuple(snap_tmp.iterdir())
    assert controller._process is controller._temp is None


def test_snap_package_ignoring_hook_cannot_claim_clean_retirement(snap_launch):
    controller, _, snap_tmp, link, launch = snap_launch
    launch(source_hook=False)
    with pytest.raises(ChromiumError, match="startup_failed") as caught:
        controller.ensure_started(timeout_seconds=3)
    assert caught.value.cleanup_failed
    assert controller._process is None and controller._temp is not None
    assert link.readlink().is_relative_to(snap_tmp) and link.exists()
    with pytest.raises(ChromiumError, match="cleanup_failed"):
        controller.stop()


def test_snap_never_adopts_an_existing_init_hook(snap_launch):
    controller, home, _, _, launch = snap_launch
    launch(source_hook=True)
    hook = home / ".chromium-browser.init"
    hook.write_text("exit 123\n")
    os.chmod(hook, 0o600)
    with pytest.raises(ChromiumError, match="invalid_spec"):
        controller.ensure_started(timeout_seconds=3)
    assert controller._process is controller._temp is None
    assert hook.read_text() == "exit 123\n"


@pytest.mark.parametrize("failure", ["allocate", "enospc", "replace"])
def test_snap_failed_preparation_rolls_back_without_residue(
    snap_launch, monkeypatch, failure
):
    controller, home, _, _, launch = snap_launch
    launch(source_hook=True)
    replace = Path.replace

    def allocation_failed(*args, **kwargs):
        raise OSError(errno.ENOSPC, "injected directory allocation failure")

    def partial_write(record, staged):
        assert (home / "snap/chromium/common" / record.temp).is_dir()
        staged.write(b"[")
        staged.flush()
        raise OSError(errno.ENOSPC, "injected journal write failure")

    def replace_denied(path, target):
        if target.name == ".snap-launch":
            raise PermissionError(errno.EACCES, "injected journal rename failure")
        return replace(path, target)

    with monkeypatch.context() as faults:
        if failure == "allocate":
            faults.setattr(_snap_tmp, "mkdtemp", allocation_failed)
        elif failure == "enospc":
            faults.setattr(_snap_tmp._LaunchRecord, "write", partial_write)
        else:
            faults.setattr(Path, "replace", replace_denied)
        with pytest.raises(ChromiumError, match="^startup_failed$") as caught:
            controller.ensure_started(timeout_seconds=3)
    assert not caught.value.cleanup_failed
    assert not list(controller.spec.profile_root.glob(".snap-launch*"))
    assert not list((home / "snap/chromium/common").glob("pcs-*"))
    assert not (home / "browser.pid").exists()
    assert controller._process is controller._temp is None
    controller.ensure_started(timeout_seconds=3)
    controller.stop()


@pytest.mark.parametrize("failure", ["permission", "missing", "substituted"])
def test_snap_unverified_rollback_keeps_owner_and_blocks_retry(
    snap_launch, monkeypatch, failure
):
    controller, home, _, _, launch = snap_launch
    launch(source_hook=True)
    common = home / "snap/chromium/common"
    moved = common / "moved"
    unrelated = common / "pcs-unrelated"
    unrelated.mkdir()
    directory = None
    rmdir = Path.rmdir

    def publication_failed(record, staged):
        nonlocal directory
        directory = common / record.temp
        if failure != "permission":
            directory.rename(moved)
        if failure == "substituted":
            directory.mkdir(mode=0o700)
        raise OSError(errno.ENOSPC, "injected journal publication failure")

    def rmdir_denied(path):
        if path == directory and failure == "permission":
            raise PermissionError(errno.EACCES, "injected rollback failure")
        return rmdir(path)

    try:
        with monkeypatch.context() as faults:
            faults.setattr(_snap_tmp._LaunchRecord, "write", publication_failed)
            faults.setattr(Path, "rmdir", rmdir_denied)
            with pytest.raises(ChromiumError, match="^startup_failed$") as caught:
                controller.ensure_started(timeout_seconds=3)
            assert caught.value.cleanup_failed
            owner = controller._temp
            assert owner is not None
            for _ in range(2):
                with pytest.raises(ChromiumError, match="^cleanup_failed$"):
                    controller.ensure_started(timeout_seconds=3)
                assert controller._temp is owner
            assert not (home / "browser.pid").exists()
            assert unrelated.is_dir()
            assert directory.is_dir() == (failure != "missing")
            assert moved.is_dir() == (failure != "permission")
    finally:
        if moved.is_dir():
            if directory.is_dir():
                directory.rmdir()
            moved.rename(directory)
        controller.stop()
    assert unrelated.is_dir() and not directory.exists()
    assert not list(controller.spec.profile_root.glob(".snap-launch*"))


def test_snap_interrupted_publication_fences_fresh_owner(snap_launch, monkeypatch):
    controller, home, _, _, launch = snap_launch
    launch(source_hook=True)
    waiting = home / "writing-journal"

    def pause_with_partial_record(record, staged):
        staged.write(b"[")
        staged.flush()
        waiting.touch()
        signal.pause()

    with monkeypatch.context() as faults:
        faults.setattr(_snap_tmp._LaunchRecord, "write", pause_with_partial_record)
        owner = os.fork()
        if owner == 0:
            try:
                controller.ensure_started(timeout_seconds=3)
            finally:
                os._exit(1)
        try:
            wait_for(waiting.exists)
        finally:
            os.kill(owner, signal.SIGKILL)
            os.waitpid(owner, 0)
    (directory,) = (home / "snap/chromium/common").glob("pcs-*")
    pending = controller.spec.profile_root / ".snap-launch.pending"
    with pytest.raises(ChromiumError, match="^cleanup_failed$"):
        controller.recover()
    assert directory.is_dir() and pending.read_bytes() == b"["
    assert not (home / "browser.pid").exists()


def test_unrecorded_profile_link_is_not_recovery_authority(snap_launch):
    controller, _, snap_tmp, link, launch = snap_launch
    launch(source_hook=True)
    other = snap_tmp / "SingletonSocket"
    other.write_text("unrelated")
    link.symlink_to(other)
    with pytest.raises(ChromiumError, match="^cleanup_failed$"):
        controller.recover()
    assert link.readlink() == other and other.read_text() == "unrelated"


def test_sigkill_before_scope_publication_cannot_open_exec_gate(
    snap_launch, monkeypatch
):
    controller, home, _, link, launch = snap_launch
    launch(source_hook=True)
    waiting = home / "waiting-to-publish"
    publish = _snap_tmp._LaunchRecord.publish

    def pause_at_gate(record, path):
        if record.scope_id is not None:
            waiting.touch()
            signal.pause()
        publish(record, path)

    monkeypatch.setattr(_snap_tmp._LaunchRecord, "publish", pause_at_gate)
    owner = os.fork()
    if owner == 0:
        try:
            controller.ensure_started(timeout_seconds=3)
        finally:
            os._exit(1)
    try:
        wait_for(waiting.exists)
    finally:
        os.kill(owner, signal.SIGKILL)
        os.waitpid(owner, 0)
    controller.recover()
    assert not link.is_symlink() and not (home / "browser.pid").exists()
    assert not list((home / "snap/chromium/common").glob("pcs-*"))


def test_temporary_directory_substitution_latches_cleanup_failure(snap_launch):
    controller, _, _, link, launch = snap_launch
    launch(source_hook=True)
    controller.ensure_started(timeout_seconds=3)
    directory = link.readlink().parent.parent
    moved = directory.with_name("moved")
    directory.rename(moved)
    directory.mkdir(mode=0o700)
    preserved = directory / "unrelated"
    preserved.write_text("keep")
    with pytest.raises(ChromiumError, match="^cleanup_failed$"):
        controller.stop()
    with pytest.raises(ChromiumError, match="^cleanup_failed$"):
        controller.ensure_started(timeout_seconds=3)
    assert preserved.read_text() == "keep" and link.is_symlink()
    preserved.unlink()
    directory.rmdir()
    moved.rename(directory)
    controller.stop()


def _configure_installed_launch(monkeypatch, controller, home, other):
    monkeypatch.setattr(runtime_launch, "SNAP_LAUNCHER", chromium.SNAP_LAUNCHER)
    monkeypatch.setattr(
        "postcardscene.runtime.WaylandSession.managed", lambda: controller.session
    )
    specs = (
        controller.spec,
        ChromiumLaunchSpec(controller.spec.command, other, home=home),
    )
    monkeypatch.setattr(
        runtime_launch, "_launch_specs", lambda group: (*specs, sys.executable)
    )
    monkeypatch.setattr(
        runtime_launch,
        "retained_snap_specs",
        lambda: tuple(zip(BrowserContext, specs, strict=True)),
    )


def test_runtime_kill_retires_orphan_before_new_host_workers(
    snap_launch, user_manager, catalog, monkeypatch
):
    if user_manager is None:
        pytest.skip("requires a running systemd user manager")
    controller, home, _, _, launch = snap_launch
    launch(source_hook=True, spawn_child=True)
    database, _, _, policy = catalog
    _web_scenes(database, 1)
    pid_file = home / "browser.pid"
    other = controller.spec.profile_root.with_name("web")
    other.mkdir(mode=0o700)
    link = other / "profile/SingletonSocket"
    _configure_installed_launch(monkeypatch, controller, home, other)
    owner = os.fork()
    if owner == 0:
        try:
            RuntimeHost(database, policy, {"PLAYBACK_LAUNCH": "managed"}).run()
        finally:
            os._exit(1)
    try:
        wait_for(pid_file.exists)
        browser_pid = int(pid_file.read_text())
        child_pid = int((home / "child.pid").read_text())
        with (
            os.fdopen(os.pidfd_open(browser_pid), "rb") as browser,
            os.fdopen(os.pidfd_open(child_pid), "rb") as child,
        ):
            assert (
                Path(f"/proc/{browser_pid}/cgroup").read_bytes()
                != Path(f"/proc/{owner}/cgroup").read_bytes()
            )
            assert os.getsid(child_pid) != os.getsid(browser_pid)
            os.kill(owner, signal.SIGKILL)
            _, status = os.waitpid(owner, 0)
            assert os.WTERMSIG(status) == signal.SIGKILL
            owner = None
            assert link.exists()  # The exact browser remains live after owner death.
            previous = link.readlink().parent.parent
            journal = other / ".snap-launch"
            valid = journal.read_bytes()
            substituted = json.loads(valid)
            substituted[-1][1] += 1
            journal.write_text(json.dumps(substituted))
            try:
                with pytest.raises(ChromiumError, match="^cleanup_failed$"):
                    RuntimeHost(database, policy, {"PLAYBACK_LAUNCH": "managed"})
                assert not select.select([browser, child], [], [], 0)[0]
                assert link.exists() and previous.is_dir()
            finally:
                journal.write_bytes(valid)
            next_host = RuntimeHost(database, policy, {"PLAYBACK_LAUNCH": False})
            assert next_host.playback_worker is next_host.controls is None
            assert set(select.select([browser, child], [], [], 0)[0]) == {
                browser,
                child,
            }
            assert not previous.exists() and not link.is_symlink()
        launch(source_hook=True)
        controller.ensure_started(timeout_seconds=3)
        wait_for(lambda: int(pid_file.read_text()) != browser_pid)
    finally:
        if owner is not None:
            os.kill(owner, signal.SIGKILL)
            os.waitpid(owner, 0)
        controller.stop()
        RuntimeHost(database, policy, {"PLAYBACK_LAUNCH": "managed"})
