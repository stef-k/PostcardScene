"""Authenticated host authority for interrupted setup and explicit data removal."""

import hashlib
import json
from pathlib import Path

import postcardscene_install_host as host
from postcardscene_install_services import InstallError, service_state
from postcardscene_install_update_recovery import mutation_lock


def setup_record(bundle):
    """Bind the initialized files to this exact verified bundle without reading secrets."""
    manifest = host.read_regular(bundle / "release-manifest.json")
    files = [host.DATABASE, host.KEY, host.MARKER]
    return json.dumps(
        [
            hashlib.sha256(manifest).hexdigest(),
            host.preserved_authority(),
            [(s.st_dev, s.st_ino) for s in map(Path.lstat, files)],
            host.KEY.lstat().st_ctime_ns,
        ]
    ).encode()


def check_pending(marker, bundle, version, wheel, preflight):
    host.metadata(marker, mode=0o600)
    if host.read_regular(marker) != setup_record(bundle):
        raise InstallError("administrator_setup_changed")
    host.installed_authority(version, wheel, pending=marker)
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
