"""Authenticated host authority for interrupted setup and explicit data removal."""

import hashlib
import json
import os
import shutil
import stat
from pathlib import Path

import postcardscene_install_home as home
import postcardscene_install_host as host
import postcardscene_install_inputs as inputs
import postcardscene_install_update as update
from postcardscene_install_services import InstallError, service_state
from postcardscene_install_update_assets import sync
from postcardscene_install_update_database import verified_revision
from postcardscene_install_update_recovery import mutation_lock


def bootstrap(python, run):
    # SQLite's initial 0644 creation mode cannot gain group write from umask.
    # Reserve only a new empty file as its runtime owner; Alembic owns all content.
    reserve_database = (
        "import os; fd=os.open('/var/lib/postcardscene/postcardscene.sqlite3', "
        "os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o660); os.close(fd)"
    )
    run((python, "-I", "-c", reserve_database), user="postcardscene")
    cli = (python, "-I", "-m", "flask", "--app", "postcardscene.web:create_app")
    run((*cli, "auth", "init-secret"), user="postcardscene-web")
    run((*cli, "db", "upgrade"), user="postcardscene-web")
    run((*cli, "db", "check"), user="postcardscene-web")


def setup_record(bundle):
    """Bind the initialized files to this exact verified bundle without reading secrets."""
    manifest = host.read_regular(bundle / "release-manifest.json")
    files = [host.DATABASE, host.KEY, host.MARKER, CONFIG, PROVIDER]
    return json.dumps(
        [
            hashlib.sha256(manifest).hexdigest(),
            host.preserved_authority(),
            [(s.st_dev, s.st_ino) for s in map(Path.lstat, files)],
            [p.lstat().st_ctime_ns for p in files[1:]],
        ]
    ).encode()


def check_pending(marker, bundle, version, wheel, preflight):
    host.metadata(marker, mode=0o600)
    host.require_unmounted(host.ROOT)
    if host.read_regular(marker) != setup_record(bundle):
        raise InstallError("administrator_setup_changed")
    host.installed_authority(version, wheel, pending=marker)
    release = host.RELEASES / version
    try:
        update.installed_distribution(release, version, wheel, verify_package=True)
    except (OSError, InstallError) as error:
        raise InstallError("staged_application_invalid") from error
    if host.read_regular(release / "runtime-requirements.txt") != host.read_regular(
        bundle / "runtime-requirements.txt"
    ):
        raise InstallError("administrator_setup_changed")
    host.conflict_record(preflight)
    if service_state(preflight, "getty@tty1.service")["UnitFileState"] != "masked":
        raise InstallError("administrator_setup_services_changed")
    host.service_authority(preflight)
    host.require_no_processes(host.preserved_identities())
    for unit in (*host.SERVICES, *host.AUXILIARY_UNITS):
        state = service_state(preflight, unit)
        if state["ActiveState"] != "inactive" or state["UnitFileState"] not in (
            "disabled",
            "static",
        ):
            raise InstallError("administrator_setup_services_changed")
    if not preflight.preflight(installation="installed_managed").ok:
        raise InstallError("preflight_rejected")


def administrator_present(python, run):
    status = run(
        (
            python,
            "-I",
            "-B",
            "-c",
            "from postcardscene.web import create_app; "
            "from postcardscene.accounts import Administrator; "
            "from postcardscene.session_secret import read_secret; "
            "app=create_app(); read_secret(app.config['SESSION_SECRET_PATH']); "
            "db=app.extensions['postcardscene.database']; db.check()\n"
            "with db.transaction() as session:\n"
            " print(int(session.get(Administrator, 1) is not None))",
        ),
        user="postcardscene-web",
        capture=True,
        timeout=60,
    )
    if status not in (b"0\n", b"1\n"):
        raise InstallError("administrator_status_unavailable")
    return status == b"1\n"


def create_admin(python, run):
    cli = (python, "-I", "-m", "flask", "--app", "postcardscene.web:create_app")
    run(
        (*cli, "auth", "create-admin"),
        user="postcardscene-web",
        interactive=True,
        timeout=900,
    )


def finish_setup(bundle, version, wheel, preflight, run, *, resume):
    marker = host.ROOT / "pending-admin"
    python = str(host.RELEASES / version / "venv/bin/python")
    host.preserved_authority()
    with mutation_lock():
        if resume:
            check_pending(marker, bundle, version, wheel, preflight)
        else:
            host.write_new(marker, setup_record(bundle), 0o600)
        # An interrupted caller may have lost the child's success after commit.
        if not resume or not administrator_present(python, run):
            create_admin(python, run)
        marker.unlink()


CONFIG = Path("/etc/postcardscene/config.py")


def check_configuration(shared, *, purged=False):
    directory = CONFIG.parent
    if purged and not os.path.lexists(directory):
        return
    host.trusted_parent(directory)
    host.metadata(directory, 0, shared, 0o750, stat.S_ISDIR)
    approval = directory / "cec-playback"
    expected = set() if purged else {CONFIG}
    provider_files(shared)
    if not purged and os.path.lexists(PROVIDER):
        expected.add(PROVIDER)
    if os.path.lexists(ORIGINS):
        expected.add(ORIGINS)
    if os.path.lexists(approval):
        host.metadata(approval, 0, shared, 0o640)
        expected.add(approval)
    if set(directory.iterdir()) != expected:
        raise InstallError("unexpected_configuration_files")


def account_record(identities):
    if home.inspect(identities) != "ready":
        raise InstallError("managed_home_authority_invalid")
    marker = (home.HOME / home.RECORD).lstat()
    return json.dumps([identities, marker.st_ino]).encode()


def purged_accounts(preflight):
    """Reuse only accounts left by an explicit purge, never coincidental names."""
    host.trusted_parent(host.ROOT)
    host.metadata(host.ROOT, mode=0o755, kind=stat.S_ISDIR)
    host.require_unmounted(host.ROOT)
    host.require_unmounted(CONFIG.parent)
    receipt = host.ROOT / "retained-accounts"
    host.metadata(receipt, mode=0o600)
    identities = host.preserved_identities()
    if host.read_regular(receipt) != account_record(identities):
        raise InstallError("retained_accounts_changed")
    check_configuration(identities[2], purged=True)
    absent = (
        host.DATABASE.parent,
        host.KEY.parent,
        home.HOME / home.COMMON,
        host.CACHE,
        *host.TRANSIENTS,
        *map(Path, host.ASSETS.values()),
        *host.DROPINS,
        host.TMPFILES,
    )
    if set(host.ROOT.iterdir()) != {receipt} or any(map(os.path.lexists, absent)):
        raise InstallError("unexpected_installation_files")
    preflight.service_check(preflight.Host(), None, "preserved")
    host.require_no_processes(identities)
    return identities


def profile_roots(identities):
    """The pre-native Snap release owned only one marked subtree inside Snap."""
    runtime, _, shared, _ = identities
    roots = []
    for relative in (home.COMMON, Path("snap/chromium/common/postcardscene")):
        path = home.HOME
        for part in relative.parts:
            path /= part
            if not os.path.lexists(path):
                break
            host.metadata(path, runtime, shared, 0o700, stat.S_ISDIR)
        else:
            check_profiles(path, runtime, shared)
            roots.append(path)
    return roots


def check_profiles(chrome, runtime, shared):
    if set(chrome.iterdir()) != {chrome / name for name in home.CONTEXTS}:
        raise InstallError("unexpected_profile_files")
    links = set()
    for context in chrome.iterdir():
        host.metadata(context, runtime, shared, 0o700, stat.S_ISDIR)
        marker = context / home.MARKER
        host.metadata(marker, runtime, shared, 0o600)
        if host.read_regular(marker, 32) != context.name.encode():
            raise InstallError("unexpected_profile_files")
        host.metadata(context / "profile", runtime, shared, 0o700, stat.S_ISDIR)
        if {p.name for p in context.iterdir()} - {
            home.MARKER,
            "profile",
            "config",
            "cache",
        }:
            raise InstallError("unexpected_profile_files")
        for name in ("config", "cache"):
            path = context / name
            if os.path.lexists(path):
                # Chrome can create its XDG cache as 0755 inside the private context.
                mode = 0o700
                if (
                    chrome == home.HOME / home.COMMON
                    and name == "cache"
                    and stat.S_IMODE(path.lstat().st_mode) == 0o755
                ):
                    mode = 0o755
                host.metadata(path, runtime, shared, mode, stat.S_ISDIR)
        links.update(
            context / "profile" / name
            for name in ("SingletonCookie", "SingletonLock", "SingletonSocket")
        )
    host.validate_tree(chrome, runtime, shared, allowed_links=links)


def purge_inventory():
    identities = host.preserved_authority()
    record = account_record(identities)
    for root in (host.ROOT, CONFIG.parent, host.DATABASE.parent, host.KEY.parent):
        host.require_unmounted(root)
    check_configuration(identities[2])
    if set(host.DATABASE.parent.iterdir()) - {
        host.DATABASE,
        Path(str(host.DATABASE) + "-wal"),
        Path(str(host.DATABASE) + "-shm"),
    }:
        raise InstallError("unexpected_database_files")
    lock = host.KEY.with_name("backup.lock")
    if set(host.KEY.parent.iterdir()) - {lock, host.KEY}:
        raise InstallError("unexpected_private_files")
    return record, tuple(
        path.lstat().st_ino
        for path in (host.DATABASE, host.KEY, CONFIG, PROVIDER, ORIGINS)
        if os.path.lexists(path)
    )


def purge(version, wheel_name, wheel, preflight, run):
    """Retire only verified application state, retaining service account ownership."""
    target = inputs.inspect_wheel(wheel, wheel_name, host.ASSETS)
    installed = os.path.lexists(host.ROOT / "venv")
    if installed:
        version = update.active_version()
        _, wheel = update.stored_release(version)
    expected = "installed_managed" if installed else "removed_preserved"
    if host.classify(version, wheel, preflight) != expected:
        raise InstallError("unrecognized_installation")
    plan = preflight.preflight(
        installation="installed_managed" if installed else "preserved"
    )
    if not plan.ok:
        raise InstallError("preflight_rejected")
    inventory = purge_inventory()
    profile_roots(host.preserved_identities())
    if verified_revision(target["application_id"]) not in target["revisions"]:
        raise InstallError("unrecognized_database")
    answer = input(
        "Permanently remove PostcardScene, all presentations, settings, administrator, "
        "signing key and browser profiles? Original media and backup archives stay. [y/N] "
    )
    if answer.strip().lower() not in ("y", "yes"):
        return "cancelled"
    with mutation_lock() as fd:
        if (
            host.classify(version, wheel, preflight) != expected
            or purge_inventory() != inventory
        ):
            raise InstallError("installation_changed")
        if installed:
            host.remove_managed(version, wheel, preflight, run)
        if host.classify(version, wheel, preflight) != "removed_preserved":
            raise InstallError("removal_incomplete_manual_reconciliation_required")
        if verified_revision(target["application_id"]) not in target["revisions"]:
            raise InstallError("unrecognized_database")
        if purge_inventory() != inventory:
            raise InstallError("installation_changed")
        profiles = profile_roots(host.preserved_identities())
        lock = host.KEY.with_name("backup.lock")
        if not os.path.samestat(lock.lstat(), os.fstat(fd)):
            raise InstallError("operation_lock_invalid")
        erase_state(lock, inventory[0], profiles)
    return "purged"


def erase_state(lock, record, profiles):
    # Revoke preserved reinstall durably before erasing any application data.
    pending = host.MARKER.rename(host.ROOT / "purge-in-progress")
    sync(host.ROOT)
    for profile in profiles:
        shutil.rmtree(profile)
    # A surviving main file must never lose its committed WAL transactions.
    host.DATABASE.unlink()
    sync(host.DATABASE.parent)
    for suffix in ("-shm", "-wal"):
        Path(str(host.DATABASE) + suffix).unlink(missing_ok=True)
    host.DATABASE.parent.rmdir()
    PROVIDER.unlink(missing_ok=True)
    sync(CONFIG.parent)
    CONFIG.unlink()
    if not any(CONFIG.parent.iterdir()):
        CONFIG.parent.rmdir()
    host.KEY.unlink()
    lock.unlink()
    host.KEY.parent.rmdir()
    host.write_new(host.ROOT / "retained-accounts", record, 0o600)
    pending.unlink()
    sync(host.ROOT)


PROVIDER = CONFIG.with_name("provider.key")
ORIGINS = CONFIG.with_name("provider-origins")


def provider_files(shared):
    import grp
    import pwd

    group = grp.getgrnam("postcardscene")
    if group.gr_gid != shared or not shared:
        raise InstallError("provider_group_invalid")
    members = set(group.gr_mem) | {
        u.pw_name for u in pwd.getpwall() if u.pw_gid == shared
    }
    if members != {"postcardscene", "postcardscene-web"}:
        raise InstallError("provider_group_invalid")
    host.trusted_parent(CONFIG)
    host.metadata(CONFIG.parent, 0, shared, 0o750, stat.S_ISDIR)
    for path in (CONFIG.parent, PROVIDER, ORIGINS):
        if not os.path.lexists(path):
            continue
        if path != CONFIG.parent:
            info = host.metadata(path, 0, shared, 0o640)
            if info.st_nlink != 1 or (path == PROVIDER and info.st_size != 32):
                raise InstallError("provider_file_invalid")
        if any(
            x.startswith("system.posix_acl")
            for x in os.listxattr(path, follow_symlinks=False)
        ):
            raise InstallError("provider_acl_invalid")


def provision(shared):
    provider_files(shared)
    host.write_new(PROVIDER, os.urandom(32), 0o640, shared)
    sync(CONFIG.parent)
    provider_files(shared)


def reset_provider(version, wheel, preflight, run):
    import postcardscene_install_update_transaction as transaction

    if (
        os.geteuid() != 0
        or host.classify(version, wheel, preflight, provider_reset=True)
        != "installed_managed"
    ):
        raise InstallError("installed_host_required")
    if input(
        "All token connections will need review and token re-entry. Reset provider key? [y/N] "
    ).strip().lower() not in ("yes", "y"):
        return
    with mutation_lock() as fd:
        if (
            update.state_files.read() is not None
            or host.classify(version, wheel, preflight, provider_reset=True)
            != "installed_managed"
        ):
            raise InstallError("installation_changed")
        shared = host.preserved_identities()[2]
        provider_files(shared)
        transaction.quiesce(preflight, run)
        run(
            (
                "/opt/postcardscene/venv/bin/python",
                "-I",
                "-c",
                "from postcardscene.persistence import Database\nfrom postcardscene.connections.records import revoke\nwith Database().transaction(write=True) as db: revoke(db,all_connections=False)",
            ),
            user="postcardscene-web",
            pass_fds=(fd,),
        )
        transaction.require_quiesced(preflight)
        provider_files(shared)
        staged = PROVIDER.with_name(".provider-" + os.urandom(16).hex())
        host.write_new(staged, os.urandom(32), 0o640, shared)
        os.replace(staged, PROVIDER)
        sync(CONFIG.parent)
        provider_files(shared)
        for unit in host.SERVICES:
            run(("/usr/bin/systemctl", "enable", "--now", unit))
    run(("/usr/bin/systemctl", "enable", "--now", host.AUXILIARY_UNITS[1]))
