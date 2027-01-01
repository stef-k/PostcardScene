"""Real root file transaction, with systemd isolated at the fixed host seam."""

import os
import signal
import stat
from pathlib import Path

import pytest
from test_backup_restore import (
    built as built,
)
from test_backup_restore import replace_member
from test_backup_restore import (
    restorable as restorable,
)
from test_backup_restore import (
    staging as staging,
)
from test_cec_provisioning import kernel as kernel
from test_configuration import ENROLLED_CEC, managed_config_at
from test_power_backends import CEC_ACK, CEC_INFO, cec_reply

from postcardscene import configuration
from postcardscene.backup import capture, operation, restore
from postcardscene.backup import restore_execute as engine
from postcardscene.backup import restore_files as files
from postcardscene.backup import restore_host as host
from postcardscene.backup.files import BackupError
from postcardscene.persistence import Database
from postcardscene.power import _cec_host
from postcardscene.power._command import Command
from postcardscene.runtime import RuntimeHost, cli
from postcardscene.schema import upgrade_database
from postcardscene.settings import set_display_power_settings


@pytest.fixture
def managed(tmp_path, monkeypatch, restorable, staging):
    ids = (12001, 12002, 12001, 12002)
    paths = [tmp_path / name for name in ("config", "state", "web")]
    for path, uid, gid, mode in zip(
        paths,
        (0, ids[0], ids[1]),
        (ids[2], ids[2], ids[3]),
        (0o750, 0o2770, 0o700),
        strict=True,
    ):
        path.mkdir()
        os.chown(path, uid, gid)
        path.chmod(mode)
    for module in (capture,):
        monkeypatch.setattr(module, "CONFIG", paths[0] / "config.py")
        monkeypatch.setattr(module, "DATABASE", paths[1] / "postcardscene.sqlite3")
        monkeypatch.setattr(module, "KEY", paths[2] / "session.key")
    monkeypatch.setattr(operation, "KEY", capture.KEY)
    monkeypatch.setattr(operation, "identities", lambda: ids)
    lock = paths[2] / "backup.lock"
    lock.touch(mode=0o600)
    os.chown(lock, ids[1], ids[2])
    for entry in files.targets(ids):
        path, metadata, _, _ = entry
        path.write_bytes(b"corrupt old " + path.name.encode())
        os.chown(path, *metadata[:2])
        path.chmod(metadata[2])
        os.utime(path, ns=(123456789000, 987654321000))
    for suffix in ("-wal", "-shm"):
        path = capture.DATABASE.with_name(capture.DATABASE.name + suffix)
        path.write_bytes(b"old sidecar " + suffix.encode())
        os.chown(path, ids[1], ids[2])
        path.chmod(0o660)
    monkeypatch.setattr(host, "validate", lambda: (ids, "immutable"))
    monkeypatch.setattr(host, "immutable_authority", lambda: "immutable")
    calls = []
    monkeypatch.setattr(host, "stop", lambda identities: calls.append("stop"))

    def services():
        calls.append("services")
        with pytest.raises(BackupError, match="operation_busy"):
            with operation.restore_lock():
                pass

    monkeypatch.setattr(host, "activate_services", services)

    def timer():
        calls.append("timer")
        with operation.restore_lock():
            pass

    monkeypatch.setattr(host, "activate_timer", timer)
    candidate = restore.prepare_restore(restorable, staging)
    return ids, candidate, calls


def before(ids):
    return tuple((entry, files.current(*entry)) for entry in files.file_set(ids))


def test_corrupt_current_restored_without_destination(managed, restorable):
    ids, candidate, calls = managed
    restorable.unlink()
    engine.execute(candidate)
    assert calls == ["stop", "services", "timer"]
    database = Database(capture.DATABASE)
    database.check()
    database.engine.dispose()
    assert (
        capture.KEY.read_bytes()
        == (candidate.staging_root / "session.key").read_bytes()
    )
    assert len(files.file_set(ids)) == 3


def initialize_replacement(ids):
    """The clean target already has its own initialized, compatible database and key."""
    for path, *_ in files.file_set(ids):
        if path not in (capture.CONFIG, capture.KEY):
            path.unlink()
    upgrade_database(capture.DATABASE)
    os.chown(capture.DATABASE, ids[0], ids[2])
    capture.DATABASE.chmod(0o660)
    capture.KEY.write_bytes(b"n" * 32)


@pytest.mark.parametrize("same_host", [False, True], ids=["replacement", "same-host"])
def test_restored_cec_config_requires_local_enrollment_at_service_start(
    managed, restorable, kernel, monkeypatch, same_host
):
    ids, _, calls = managed
    config = capture.CONFIG
    managed_config_at(monkeypatch, config)
    monkeypatch.setattr(configuration, "DEFAULT_DATABASE_PATH", capture.DATABASE)
    config.write_text(ENROLLED_CEC if same_host else "# Fresh installation defaults\n")
    marker = config.with_name("cec-playback")

    def authorize():
        marker.write_text("HDMI-A-2\n")
        marker.chmod(0o640)

    if same_host:
        authorize()
    else:
        initialize_replacement(ids)

    card, conn, node = (5, 56, 7) if same_host else (3, 92, 1)
    (kernel.drm / "card5-HDMI-A-2").rename(kernel.drm / f"card{card}-HDMI-A-2")
    (kernel.drm / f"card{card}-HDMI-A-2" / "connector_id").write_text(str(conn))
    adapter = kernel.add(
        node,
        identity=(1, card, conn),
        after={"address": 4, "role": 3, "mask": 1 << 4, "count": 1},
    )
    archived = ENROLLED_CEC.encode()  # No optional selector to disambiguate hosts.
    replace_member(restorable, "config.py", archived)

    def command(self, args, environment, cancelled, *, program=None):
        if program and args[2] == "claim":
            return f"managed-cec {_cec_host._dispatch(*args)}\n".encode()
        return b""

    monkeypatch.setattr(Command, "run", command)
    monkeypatch.setattr(RuntimeHost, "run", lambda self: self.panel_coordinator._tick())
    services = host.activate_services

    def start_services():
        services()
        assert config.read_bytes() == archived
        assert cli.main() == 0

    # Substitute systemd's service start, then run the real runtime CLI and
    # first coordinator pass against the target's eligible CEC adapter.
    monkeypatch.setattr(host, "activate_services", start_services)
    assert engine.restore_archive(restorable) == {"result": "restore_complete"}
    assert calls == ["stop", "services", "timer"]
    if not same_host:
        assert not marker.exists()
        assert kernel.writes == [] and adapter.role == 0
        authorize()
        assert cli.main() == 0
    assert kernel.writes == [node] and adapter.role == 3
    assert config.read_bytes() == archived
    from postcardscene.operating_schedule import WeeklyWindow, get_operating_schedule

    restored = Database(capture.DATABASE)
    try:
        schedule = get_operating_schedule(restored)
        assert schedule.enabled and schedule.weekly_revision == 1
        assert schedule.windows == (WeeklyWindow(6, 1320, 300, "screensaver"),)
        assert schedule.override == (1, "sleep", 1788999000)
    finally:
        restored.engine.dispose()


@pytest.mark.parametrize("active", [True, False], ids=["active", "sleep"])
def test_replacement_restore_never_uses_archived_cec_selector_on_other_connector(
    managed, restorable, kernel, monkeypatch, active
):
    ids, _, _ = managed
    initialize_replacement(ids)
    config = capture.CONFIG
    config.write_text("# Fresh installation defaults\n")
    managed_config_at(monkeypatch, config)
    monkeypatch.setattr(configuration, "DEFAULT_DATABASE_PATH", capture.DATABASE)

    target = kernel.add(1)  # HDMI-A-2, correctly matched but not yet claimed.
    other_connector = kernel.drm / "card5-HDMI-A-1"
    other_connector.mkdir()
    (other_connector / "connector_id").write_text("57\n")
    kernel.add(7, identity=(1, 5, 57), address=4, mask=1 << 4, count=1, role=3)
    archived = (ENROLLED_CEC + "CEC_DEVICE = '/dev/cec7'\n").encode()
    replace_member(restorable, "config.py", archived)

    messages = []

    def command(self, args, environment, cancelled, *, program=None):
        if program:
            with pytest.raises(_cec_host.Unavailable, match="^unavailable$"):
                _cec_host._dispatch(*args)
            return b"managed-cec unavailable\n"
        assert args[:2] == ["--device", "/dev/cec7"]
        if "--image-view-on" in args or "--standby" in args:
            messages.append(args)
            return CEC_ACK
        if "--give-device-power-status" in args:
            return cec_reply(int(active))  # The wrong panel needs a power change.
        return CEC_INFO

    def first_pass(runtime):
        panel = runtime.panel_coordinator
        set_display_power_settings(panel.database, "cec", 0, 1800)
        panel.apply_operating(active)
        panel._tick()

    monkeypatch.setattr(Command, "run", command)
    monkeypatch.setattr(RuntimeHost, "run", first_pass)
    monkeypatch.setattr(
        _cec_host.os, "execv", lambda *_: pytest.fail("Managed CEC tool launched")
    )
    services = host.activate_services

    def start_services():
        services()
        assert cli.main() == 0

    monkeypatch.setattr(host, "activate_services", start_services)
    marker = config.with_name("cec-playback")
    assert engine.restore_archive(restorable) == {"result": "restore_complete"}
    assert not marker.exists()
    assert not messages and not kernel.writes and target.role == 0

    # Local approval still cannot turn a mismatched selector into a route.
    marker.write_text("HDMI-A-2\n")
    marker.chmod(0o640)
    assert cli.main() == 0
    assert not messages and not kernel.writes and target.role == 0
    assert config.read_bytes() == archived


@pytest.mark.parametrize("boundary", [1, 2, 3])
@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
def test_replacement_failure_rolls_back_exact_bytes_metadata(
    managed, monkeypatch, boundary, failure
):
    ids, candidate, calls = managed
    original = before(ids)
    replace = files.replace
    count = 0

    def fail(*args, **kwargs):
        nonlocal count
        replace(*args, **kwargs)
        count += 1
        if count == boundary:
            raise failure("private error")

    monkeypatch.setattr(files, "replace", fail)
    with pytest.raises(BackupError, match="^restore_failed_rolled_back$"):
        engine.execute(candidate)
    assert before(ids) == original
    assert calls == ["stop", "stop"]


@pytest.mark.parametrize("phase", ["activate_services", "activate_timer"])
def test_postcommit_failure_keeps_recovered_data(managed, monkeypatch, phase):
    ids, candidate, calls = managed
    old = capture.DATABASE.read_bytes()

    def fail():
        raise OSError("private service output")

    monkeypatch.setattr(host, phase, fail)
    with pytest.raises(BackupError, match="^restore_activation_failed$"):
        engine.execute(candidate)
    assert capture.DATABASE.read_bytes() != old
    Database(capture.DATABASE).check()
    assert calls[-1] == "stop"


def test_rollback_failure_preserves_private_scratch(managed, monkeypatch):
    ids, candidate, calls = managed

    def fail(*args, **kwargs):
        raise OSError("private")

    monkeypatch.setattr(engine, "validate_data", fail)
    monkeypatch.setattr(files, "rollback", fail)
    roots = set(Path("/tmp").glob("postcardscene-rollback-*"))
    with pytest.raises(BackupError, match="^restore_manual_recovery_required$"):
        engine.execute(candidate)
    remaining = set(Path("/tmp").glob("postcardscene-rollback-*")) - roots
    assert len(remaining) == 1
    root = remaining.pop()
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in root.iterdir())
    info = root.stat()
    restore.cleanup_staging(root, (info.st_dev, info.st_ino))
    assert calls == ["stop", "stop"]


def test_candidate_tamper_after_capture_is_rejected(managed, monkeypatch):
    ids, candidate, calls = managed
    original = before(ids)
    capture_current = files.capture_current

    def tamper(*args):
        result = capture_current(*args)
        (candidate.staging_root / "config.py").write_bytes(b"changed")
        return result

    monkeypatch.setattr(files, "capture_current", tamper)
    with pytest.raises(BackupError, match="^restore_failed_stopped$"):
        engine.execute(candidate)
    assert before(ids) == original
    assert calls == ["stop", "stop"]


@pytest.mark.parametrize("first", ["web", "root"])
def test_shared_inode_contention_both_directions(managed, monkeypatch, first):
    ids, candidate, calls = managed
    if first == "root":
        (capture.KEY.parent / "backup.lock").unlink()
    # Independent opens, real flock; only the public entry UID is simulated.
    original_uid = os.geteuid

    def web_lock():
        monkeypatch.setattr(os, "geteuid", lambda: ids[1])
        return operation.operation_lock()

    if first == "web":
        with web_lock():
            monkeypatch.setattr(os, "geteuid", original_uid)
            with pytest.raises(BackupError, match="operation_busy"):
                engine.execute(candidate)
        assert calls == []
    else:
        with operation.restore_lock():
            with pytest.raises(BackupError, match="operation_busy"):
                with web_lock():
                    pass
        with web_lock():
            pass


@pytest.mark.parametrize("damage", ["symlink", "hardlink", "fifo", "owner", "mode"])
def test_current_authority_rejects_before_systemd(managed, tmp_path, damage):
    ids, candidate, calls = managed
    target = capture.DATABASE
    if damage == "symlink":
        target.unlink()
        target.symlink_to(tmp_path / "missing")
    elif damage == "hardlink":
        os.link(target, tmp_path / "other")
    elif damage == "fifo":
        target.unlink()
        os.mkfifo(target, 0o660)
    elif damage == "owner":
        os.chown(target, 0, 0)
    else:
        target.chmod(0o666)
    with pytest.raises((BackupError, OSError)):
        engine.execute(candidate)
    assert calls == []


def test_fixed_authority_matches_installer():
    from test_native_install import host as install_host
    from test_native_install import services as install_services

    assert host.SERVICES == install_services.SERVICES == install_host.SERVICES
    assert host.AUXILIARY_UNITS == install_services.AUXILIARY_UNITS
    assert capture.DATABASE == install_host.DATABASE
    assert capture.KEY == install_host.KEY


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_signal_uses_failure_path(managed, monkeypatch, sig):
    ids, candidate, calls = managed
    original = before(ids)

    def interrupted(*args, **kwargs):
        os.kill(os.getpid(), sig)

    monkeypatch.setattr(engine, "validate_data", interrupted)
    with (
        engine.interruptions(),
        pytest.raises(BackupError, match="restore_failed_rolled_back"),
    ):
        engine.execute(candidate)
    assert before(ids) == original
    assert calls == ["stop", "stop"]


def test_restore_lock_bootstraps_and_public_entry_stays_web_only(managed):
    ids, _, _ = managed
    lock = capture.KEY.parent / "backup.lock"
    lock.unlink()
    with operation.restore_lock():
        info = lock.stat()
        assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (
            ids[1],
            ids[2],
            0o600,
        )
    with operation.restore_lock():
        assert lock.stat().st_ino == info.st_ino
    with pytest.raises(BackupError, match="web_identity_required"):
        with operation.operation_lock():
            pass


@pytest.mark.parametrize("damage", ["symlink", "hardlink", "owner", "group", "mode"])
def test_restore_lock_requires_exact_existing_authority(managed, tmp_path, damage):
    _, candidate, calls = managed
    lock = capture.KEY.parent / "backup.lock"
    if damage == "symlink":
        lock.unlink()
        lock.symlink_to(tmp_path / "absent")
    elif damage == "hardlink":
        os.link(lock, tmp_path / "linked-lock")
    elif damage == "owner":
        os.chown(lock, 0, -1)
    elif damage == "group":
        os.chown(lock, -1, 0)
    else:
        lock.chmod(0o660)
    with pytest.raises((BackupError, OSError)):
        engine.execute(candidate)
    assert calls == []


def test_catalog_failure_discards_generated_sidecars_before_rollback(
    managed, monkeypatch
):
    ids, candidate, calls = managed
    original = before(ids)

    def fail(*args, **kwargs):
        for suffix in ("-wal", "-shm"):
            path = capture.DATABASE.with_name(capture.DATABASE.name + suffix)
            path.write_bytes(b"incoming stale SQLite bytes")
            os.chown(path, 0, ids[2])
            path.chmod(0o660)
        raise OSError("catalog invalidation failed")

    monkeypatch.setattr(engine, "validate_data", fail)
    with pytest.raises(BackupError, match="restore_failed_rolled_back"):
        engine.execute(candidate)
    assert before(ids) == original
    assert calls == ["stop", "stop"]


@pytest.mark.parametrize("phase", ["activate_services", "activate_timer"])
def test_activation_and_cleanup_failure_keep_host_outcome(managed, monkeypatch, phase):
    _, candidate, calls = managed
    old = capture.DATABASE.read_bytes()
    original_cleanup = restore.cleanup_staging

    def fail(*args):
        raise OSError("private failure")

    def cleanup_failure(*args):
        original_cleanup(*args)
        fail()

    monkeypatch.setattr(host, phase, fail)
    monkeypatch.setattr(restore, "cleanup_staging", cleanup_failure)
    with pytest.raises(BackupError, match="^restore_activation_failed$") as caught:
        engine.execute(candidate)
    assert caught.value.cleanup_uncertain
    assert capture.DATABASE.read_bytes() != old
    assert calls[-1] == "stop"


def test_manual_recovery_and_candidate_cleanup_failure(managed, monkeypatch, capsys):
    import json

    from postcardscene.backup import cli

    _, candidate, calls = managed
    original_cleanup = restore.cleanup_staging
    roots = set(Path("/tmp").glob("postcardscene-rollback-*"))

    def fail(*args, **kwargs):
        raise OSError("private rollback failure")

    def cleanup_failure(root, identity):
        # The candidate fixture owns its separate staged files; this is the
        # command's empty private root allocated before the injected preparation.
        root.rmdir()
        raise OSError("private scratch failure")

    monkeypatch.setattr(restore, "prepare_restore", lambda *args: candidate)
    monkeypatch.setattr(engine, "validate_data", fail)
    monkeypatch.setattr(files, "rollback", fail)
    monkeypatch.setattr(restore, "cleanup_staging", cleanup_failure)
    try:
        assert cli.main(["restore", "archive"]) == 1
        assert json.loads(capsys.readouterr().out) == {
            "error": "restore_manual_recovery_required",
            "cleanup": "restore_cleanup_uncertain",
        }
        assert calls == ["stop", "stop"]
        remaining = set(Path("/tmp").glob("postcardscene-rollback-*")) - roots
        assert len(remaining) == 1
    finally:
        for root in set(Path("/tmp").glob("postcardscene-rollback-*")) - roots:
            info = root.stat()
            original_cleanup(root, (info.st_dev, info.st_ino))
