"""Root-owned home publication and recovery without adopting foreign authority."""

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_native_install import IDLE_BACKUP, installer
from test_native_install import bundle as bundle
from test_update_host import managed as managed

pytestmark = pytest.mark.skipif(os.geteuid() != 0, reason="requires root ownership")


@pytest.fixture
def managed_home(bundle, tmp_path, monkeypatch):
    installer.load_support(bundle)
    home = sys.modules["postcardscene_install_home"]
    monkeypatch.setattr(home, "HOME", tmp_path / "postcardscene")
    monkeypatch.setattr(home, "check_storage", lambda: None)
    monkeypatch.setattr(home.host, "trusted_parent", lambda _: None)
    account = SimpleNamespace(
        pw_dir=str(home.host.DATABASE.parent), pw_uid=1001, pw_gid=1002
    )
    monkeypatch.setattr(home.pwd, "getpwnam", lambda _: account)
    return home, account, (1001, 1003, 1002, 1004)


def test_published_home_recovers_before_passwd_change(managed_home):
    home, account, identities = managed_home

    def interrupted(args):
        if args[0].endswith("usermod"):
            raise KeyboardInterrupt
        subprocess.run(args, check=True)

    with pytest.raises(KeyboardInterrupt):
        home.provision(identities, interrupted)
    assert home.inspect(identities) == "published"
    original = home.HOME.stat()

    def finish(args):
        assert args == ("/usr/sbin/usermod", "--home", str(home.HOME), "postcardscene")
        account.pw_dir = str(home.HOME)

    home.provision(identities, finish)
    assert home.inspect(identities) == "ready"
    assert os.path.samestat(home.HOME.stat(), original)
    home.provision(identities, lambda _: pytest.fail("changed ready account"))


@pytest.mark.parametrize(
    "kind", ["empty", "symlink", "owned_unmarked", "nested_symlink"]
)
def test_collisions_never_authorize_account_change(managed_home, kind):
    home, account, identities = managed_home
    foreign = home.HOME.parent / "unrelated"
    foreign.mkdir()
    (foreign / "keep").touch()
    if kind == "symlink":
        home.HOME.symlink_to(foreign, target_is_directory=True)
    elif kind == "empty":
        home.HOME.mkdir(mode=0o700)
    else:
        for path in home.directories(home.HOME):
            path.mkdir(mode=0o700)
            os.chown(path, *identities[::2])
        if kind == "nested_symlink":
            home_record = home.HOME / home.RECORD
            home_record.write_bytes(home.RECORD_BYTES)
            path = home.HOME / home.COMMON / home.CONTEXTS[1]
            (path / "profile/BrowserMetrics").rmdir()
            (path / "profile").rmdir()
            path.rmdir()
            path.symlink_to(foreign)
    with pytest.raises((OSError, home.InstallError)):
        home.provision(identities, lambda _: pytest.fail("modified colliding home"))
    assert account.pw_dir == str(home.host.DATABASE.parent)
    assert (foreign / "keep").is_file()


def test_existing_managed_home_keeps_legacy_data_with_fresh_chrome_profiles(
    managed_home,
):
    home, account, identities = managed_home
    runtime, _, shared, _ = identities
    home.HOME.mkdir(mode=0o700)
    os.chown(home.HOME, runtime, shared)
    account.pw_dir = str(home.HOME)
    (home.HOME / home.RECORD).write_bytes(home.RECORD_BYTES)
    legacy = home.HOME / "snap/chromium/common/postcardscene/trusted_image/profile"
    legacy.mkdir(parents=True)
    data = legacy / "Cookies"
    data.write_bytes(b"old profile remains untouched")
    old = data.stat()
    home.provision(identities, lambda args: subprocess.run(args, check=True))
    for role in home.CONTEXTS:
        root = home.HOME / "chrome" / role
        assert (root / home.MARKER).read_bytes() == role.encode("ascii")
        assert (root / "profile/BrowserMetrics").is_dir()
    assert data.read_bytes() == b"old profile remains untouched"
    assert os.path.samestat(old, data.stat())
    home.provision(identities, lambda _: pytest.fail("replaced an existing home"))


@pytest.fixture
def installed_layout(managed, monkeypatch, tmp_path, bundle):
    update, target, current, pf = managed
    host = update.host
    lifecycle = sys.modules["postcardscene_install_lifecycle"]
    monkeypatch.setattr(host, "trusted_parent", lambda path: path.relative_to(tmp_path))
    home = lifecycle.home
    # The disposable managed release fixture substitutes systemd, accounts and
    # device authority. All removal targets, the lock and SQLite are real files.
    pf.ROOTS = (str(host.ROOT),)
    pf.Host = object
    pf.Rejected = RuntimeError
    pf.service_check = lambda *a: ()
    pf.preflight = lambda **kw: SimpleNamespace(
        ok=True, plan=SimpleNamespace(tools=(), missing_packages=())
    )
    monkeypatch.setattr(home, "check_storage", lambda: None)
    monkeypatch.setattr(home, "HOME", tmp_path / "home")
    monkeypatch.setattr(host, "KEY", tmp_path / "web/session.key")
    monkeypatch.setattr(host, "DATABASE", tmp_path / "state/postcardscene.sqlite3")
    monkeypatch.setattr(lifecycle, "CONFIG", tmp_path / "etc/config.py")
    monkeypatch.setattr(
        lifecycle, "PROVIDER", lifecycle.CONFIG.with_name("provider.key")
    )
    monkeypatch.setattr(
        lifecycle, "ORIGINS", lifecycle.CONFIG.with_name("provider-origins")
    )
    # The disposable accounts all map to root, with no system provider group.
    monkeypatch.setattr(lifecycle, "provider_files", lambda shared: None)
    monkeypatch.setattr(host, "preserved_identities", host.preserved_authority)
    for name in (
        "require_no_processes",
        "require_stopped",
        "require_auxiliary_stopped",
        "restore_graphics",
        "reserve_graphics",
        "install_assets",
    ):
        monkeypatch.setattr(host, name, lambda *a: None)
    for path in (home.HOME, host.KEY.parent, host.DATABASE.parent):
        path.mkdir(mode=0o700)
    lifecycle.CONFIG.parent.mkdir(mode=0o750)
    lifecycle.CONFIG.write_bytes(host.CONFIG)
    lifecycle.provision(0)
    approval = lifecycle.CONFIG.with_name("cec-playback")
    approval.write_bytes(b"HDMI-A-2\n")
    approval.chmod(0o640)
    host.KEY.write_bytes(os.urandom(32))
    (home.HOME / home.RECORD).write_bytes(home.RECORD_BYTES)
    external = home.HOME / "unrelated"
    external.write_bytes(b"keep")
    legacy = home.HOME / "snap/chromium/common/postcardscene"
    for base in (home.HOME / home.COMMON, legacy):
        for parent in reversed(base.parents):
            if not parent.exists():
                parent.mkdir(mode=0o700)
        for directory in home.profile_directories(base):
            directory.mkdir(mode=0o700)
        for context in home.CONTEXTS:
            marker = base / context / home.MARKER
            marker.write_bytes(context.encode())
            marker.chmod(0o600)
            (marker.parent / "profile/SingletonSocket").symlink_to(external)
    with closing(sqlite3.connect(host.DATABASE)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA application_id=1347633998")
        db.execute("CREATE TABLE alembic_version(version_num TEXT)")
        db.execute("INSERT INTO alembic_version VALUES ('0012_backup_policy')")
        db.commit()

    inputs = (
        target.version,
        target.wheel_name,
        target.wheel,
        target.requirements,
        pf,
        host,
    )
    monkeypatch.setattr(installer, "validate_inputs", lambda _: inputs)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))

    def run(args, **kw):
        if args[1] == "show":
            return IDLE_BACKUP
        if args[0] == "/usr/bin/mv":
            subprocess.run(args, check=True)

    return installer.Installation(bundle, run), current, external, legacy, approval


def test_interrupted_purge_blocks_reinstall_and_preserves_uncheckpointed_wal(
    installed_layout, monkeypatch
):
    operation, *_ = installed_layout
    host = sys.modules["postcardscene_install_host"]
    # Exit without closing SQLite so the committed change lives only in the WAL.
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sqlite3, sys; db = sqlite3.connect(sys.argv[1]); "
            "db.execute('PRAGMA user_version=21'); os._exit(0)",
            host.DATABASE,
        ],
        check=True,
    )
    wal = Path(str(host.DATABASE) + "-wal")
    assert wal.stat().st_size > 0
    unlink = Path.unlink

    def interrupt(path, **kwargs):
        if path == host.DATABASE:
            raise OSError("interrupted database deletion")
        unlink(path, **kwargs)

    monkeypatch.setattr("builtins.input", lambda _: "yes")
    monkeypatch.setattr(Path, "unlink", interrupt)
    with pytest.raises(OSError, match="interrupted database deletion"):
        operation.remove(purge=True)
    assert host.DATABASE.exists() and host.KEY.exists()
    assert not (host.ROOT / "retained-accounts").exists()
    monkeypatch.setattr(
        host, "stage_payload", lambda *a: pytest.fail("reinstall admitted")
    )
    with pytest.raises(installer.InstallError, match="manual_reconciliation_required"):
        operation.install()
    with closing(sqlite3.connect(host.DATABASE)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (21,)


def test_complete_removal_and_fresh_install_keep_external_data(
    installed_layout, monkeypatch
):
    operation, current, external, legacy, approval = installed_layout
    lifecycle = sys.modules["postcardscene_install_lifecycle"]
    host, home = lifecycle.host, lifecycle.home
    monkeypatch.setattr("builtins.input", lambda _: "no")
    operation.remove(purge=True)
    assert operation.phase == "cancelled" and current.exists()
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    foreign = host.DATABASE.parent / "backup.tar.gz"
    foreign.touch()
    with pytest.raises(installer.InstallError, match="unexpected_database_files"):
        operation.remove(purge=True)
    assert current.exists() and foreign.exists()
    foreign.unlink()
    with (
        lifecycle.mutation_lock(),
        pytest.raises(installer.InstallError, match="operation_busy"),
    ):
        operation.remove(purge=True)
    assert host.KEY.exists() and current.exists()
    link = host.CACHE / "unexpected"
    link.symlink_to(external)
    with pytest.raises(installer.InstallError, match="unsafe_removal_tree"):
        operation.remove(purge=True)
    assert current.exists() and (host.ROOT / "venv").is_symlink()
    link.unlink()
    runtime = host.TRANSIENTS[0]
    runtime.mkdir(mode=0o750)
    residue = runtime / "keep"
    residue.touch()
    with pytest.raises(installer.InstallError, match="runtime_files_remain"):
        operation.remove(purge=True)
    assert residue.exists() and current.exists() and (host.ROOT / "venv").is_symlink()
    residue.unlink()
    cache = home.HOME / home.COMMON / "trusted_image/cache"
    cache.mkdir(mode=0o700)
    (cache / "fontconfig").mkdir()
    (cache / "dconf").mkdir()
    cache.chmod(0o775)
    with pytest.raises(installer.InstallError, match="managed_authority_invalid"):
        operation.remove(purge=True)
    assert current.exists()
    cache.chmod(0o755)
    operation.remove(purge=True)
    assert operation.phase == "purged"
    assert not any(
        path.exists()
        for path in (
            host.DATABASE.parent,
            host.KEY.parent,
            lifecycle.CONFIG,
            lifecycle.PROVIDER,
            home.HOME / home.COMMON,
            legacy,
            host.RELEASES,
        )
    )
    assert approval.read_bytes() == b"HDMI-A-2\n" and external.read_bytes() == b"keep"
    monkeypatch.setattr(host, "stage_payload", lambda *a: "/staged/python")
    monkeypatch.setattr(
        host, "provision_identities", lambda *a: pytest.fail("recreated users")
    )
    monkeypatch.setattr(host, "activate_payload", lambda *a: None)
    monkeypatch.setattr(lifecycle, "bootstrap", lambda *a: None)
    monkeypatch.setattr(lifecycle, "finish_setup", lambda *a, **kw: None)
    operation.install()
    assert operation.phase == "complete"
    assert lifecycle.CONFIG.read_bytes() == host.CONFIG
    assert lifecycle.PROVIDER.stat().st_size == 32
    assert (home.HOME / home.COMMON).is_dir() and not legacy.exists()
    assert not (host.ROOT / "retained-accounts").exists()


def reset_units(host, pf, provider):
    oneshot, timer = host.AUXILIARY_UNITS
    states = {
        unit: dict(LoadState="loaded", ActiveState="active", UnitFileState="enabled")
        for unit in (*host.SERVICES, timer)
    }
    states[oneshot] = dict(
        LoadState="loaded", ActiveState="inactive", UnitFileState="static"
    )
    pf.service_state = lambda observer, unit: states[unit]

    def systemctl(args):
        unit = states[args[-1]]
        if args[1] == "enable":
            assert provider.stat().st_size == 32
            unit.update(ActiveState="active", UnitFileState="enabled")
        elif args[1] == "stop":
            unit.update(ActiveState="inactive")
        else:
            assert args[1] == "disable"
            unit.update(UnitFileState="disabled")

    return states, systemctl


def test_repeat_provider_reset_after_committed_revocation(
    installed_layout, managed, monkeypatch, catalog
):
    from sqlalchemy import select
    from test_connections_records import CONFIG

    from postcardscene.connections import records

    update, _, current, pf = managed
    host = update.host
    lifecycle = sys.modules["postcardscene_install_lifecycle"]
    services = sys.modules["postcardscene_install_services"]
    monkeypatch.setattr(
        host, "require_auxiliary_installed", services.require_auxiliary_installed
    )
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    version = current.name
    _, wheel = update.stored_release(version)
    timer = host.AUXILIARY_UNITS[1]
    states, systemctl = reset_units(host, pf, lifecycle.PROVIDER)
    db = catalog[0]
    monkeypatch.setattr(host, "DATABASE", db.path)
    monkeypatch.setattr(records.files, "key", lifecycle.PROVIDER.read_bytes)
    token = records.prepare(None, "Private", True, CONFIG, b"synthetic-token")
    public = records.prepare(None, "Public", True, dict(CONFIG, auth="anonymous"), b"")
    with db.transaction(write=True) as session:
        records.save(session, None, token)
        records.save(session, None, public)
    lifecycle.PROVIDER.unlink()
    signing = host.KEY.read_bytes()
    interrupt = True

    def run(args, **options):
        if args[0] == "/usr/bin/systemctl":
            systemctl(args)
            return
        assert options["user"] == "postcardscene-web"
        assert all(state["ActiveState"] == "inactive" for state in states.values())
        with db.transaction(write=True) as session:
            records.revoke(session, all_connections=False)
        if interrupt:
            raise KeyboardInterrupt

    def check_revocation():
        with db.transaction() as session:
            assert (
                records.current(session, public.instance, public.revision)[2] == public
            )
            source = session.scalar(
                select(records.domain.Source).filter_by(instance=token.instance)
            )
            saved = records.snapshot(source, session.get(records.Binding, source.id))
            assert saved.review and saved.revision != token.revision
            assert saved.envelope == (None, None, None)
            assert saved.config == token.config and saved.enabled

    with pytest.raises(KeyboardInterrupt):
        lifecycle.reset_provider(version, wheel, pf, run)
    check_revocation()
    assert not lifecycle.PROVIDER.exists()
    assert states[timer]["UnitFileState"] == "disabled"
    assert host.classify(version, wheel, pf) == "partial_or_unknown"
    interrupt = False
    states[host.SERVICES[0]]["ActiveState"] = "active"
    with pytest.raises(host.InstallError, match="installed_host_required"):
        lifecycle.reset_provider(version, wheel, pf, run)
    states[host.SERVICES[0]]["ActiveState"] = "inactive"
    lifecycle.reset_provider(version, wheel, pf, run)
    assert host.KEY.read_bytes() == signing
    assert all(
        states[u]["ActiveState"] == "active" and states[u]["UnitFileState"] == "enabled"
        for u in (*host.SERVICES, timer)
    )
    check_revocation()
