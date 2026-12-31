"""Managed native install/remove from an externally checksum-verified release."""

import argparse
import configparser
import csv
import hashlib
import importlib.util
import os
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

# Reviewed #138/#139 input pins, checked against source by release-input validation.
# These are installer inputs, not a release manifest or published-bundle schema.
INPUT_HASHES = {
    "install_lifecycle.py": "5c4b927cbb92416b4b1924aff9aa43aa9fdfc61e404275adeb423acc8e962e1d",
    "install_inputs.py": "b9238f3ad67e1a7b9825f07ae2aa303ac5c432432b547f0990daec0c4b293a8b",
    "install_services.py": "1dd5fee3a27e92a5a763eb11dde0a8d2d67d6cf786468b4ca91a14c7f270f4bb",
    "install_host.py": "845f602b6ff00954c1fb1922bbaf5540a2dd455863014b04e98572dda3ccc368",
    "install_home.py": "97b020ab11965d82b46b8fd17195afd6f89dbbb8bd59be955bed2fcd2999187e",
    "install_chrome.py": "e1985c09ca9b5b10f56351698f45441196cf4980a0cd547aa659491dbb2bd888",
    "install_preflight.py": "bf54e5c5ab2b69ced699b9c305e71b6100fbca68fa5d84b5bf06a225afe5adcb",
    "install_update_state.py": "5979eea7b598c27b157e5f8f91230453d8d2430c1e2c613ea2f8ef3b53ece5d9",
    "install_update.py": "b113b7a578ba856d01a04ad632668f12ac9f706f06c69c05552388f9e2483954",
    "runtime-requirements.txt": "48b1419df2b8b88674a1a6203725471ddb822a5a1d9e01dc837834c327c05d10",
    "install_update_recovery.py": "9f73ea1c7af10b1c9c7c87fe0c46fb0b0bcdc23ccc11c6f6ada20e7d26577743",
    "install_update_database.py": "01db5a25f8a7f9f8c86ca7bbc11671b99218142316966706ef6f28546e418956",
    "install_update_transaction.py": "9917c123c1c660b36d7946d0ab77bb4f51780ec9cdc6e2a349689fc205694b8f",
    "install_update_assets.py": "d953baa60544b326ac795d28a18b6489822027983f73b8dda21e74a58016cb96",
    "install_update_finish.py": "53b580e36dc0416045f4fced498734dcd78d69e833fda2397bde1e214359bf67",
    "install_command.py": "dbacdbca6c89f46ea4d4cfd52c72cc3a74e4111cbaaf0de51dd74479d770a653",
}


class InstallError(Exception):
    """Only fixed safe reasons cross the installer output boundary."""


def read_input(path, limit=32 * 1024 * 1024):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise InstallError("invalid_bundle_input")
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise InstallError("invalid_bundle_input")
        return data


def load_support(bundle):
    # This minimal bootstrap read cannot depend on code it has yet to authenticate.
    # Authenticate the whole fixed input set before executing any support bytes.
    inputs = {name: read_input(bundle / name) for name in INPUT_HASHES}
    for name, digest in INPUT_HASHES.items():
        if hashlib.sha256(inputs[name]).hexdigest() != digest:
            raise InstallError("install_support_mismatch")
    modules = []
    members = None
    for name in (
        "install_inputs.py",
        "install_services.py",
        "install_command.py",
        "install_host.py",
        "install_home.py",
        "install_chrome.py",
        "install_preflight.py",
        "install_update_state.py",
        "install_update.py",
        "install_update_recovery.py",
        "install_update_database.py",
        "install_update_transaction.py",
        "install_update_assets.py",
        "install_update_finish.py",
        "install_lifecycle.py",
    ):
        spec = importlib.util.spec_from_loader(
            "postcardscene_" + name[:-3], loader=None
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        exec(compile(inputs[name], name, "exec"), module.__dict__)
        if name in ("install_inputs.py", "install_host.py", "install_preflight.py"):
            modules.append(module)
        if name == "install_inputs.py":
            try:
                members = module.validate_manifest(bundle, inputs)
            except module.InstallError as error:
                raise InstallError(str(error)) from None
    return *modules, members


def validate_inputs(bundle):
    inputs, host, preflight, members = load_support(bundle)
    try:
        validated = inputs.validate_inputs(bundle, members, host.ASSETS)
    except inputs.InstallError as error:
        raise InstallError(str(error)) from None
    return *validated, preflight, host


def prepare_update(bundle, run=None):
    """Internal #175 staging seam; no CLI action or recovery authorization."""
    _, _, preflight, members = load_support(bundle)
    update = sys.modules["postcardscene_install_update"]
    return update.prepare_target(update.target_inputs(bundle, members), preflight, run)


def validate_preserved_application(python, run):
    # Only the private snapshot is opened by SQLite; no init, upgrade or admin CLI.
    run(
        (
            python,
            "-I",
            "-B",
            "-c",
            "import tempfile; from pathlib import Path; from sqlalchemy import select; "
            "from postcardscene.doctor.data import configuration, snapshot; "
            "from postcardscene.persistence import Database; "
            "from postcardscene.accounts import Administrator; "
            "configuration(); "
            "\nwith tempfile.TemporaryDirectory() as scratch:\n"
            " db=Database(snapshot(Path(scratch))); db.check()\n"
            " with db.transaction() as session:\n"
            "  assert session.scalar(select(Administrator.id).limit(1)) is not None\n"
            " db.engine.dispose()",
        ),
        timeout=60,
    )
    run(
        (
            python,
            "-I",
            "-B",
            "-c",
            "from postcardscene.session_secret import read_secret; "
            "read_secret('/var/lib/postcardscene-web/session.key')",
        ),
        user="postcardscene-web",
    )


class Installation:
    def __init__(self, bundle, run=None):
        self.bundle = bundle
        self.run = run
        self.host = None
        self.phase = "validation"
        self.release = None
        self.reinstall_parent = None
        self.durable = False
        self.activation = False

    def install(self):
        validated = validate_inputs(self.bundle)
        self.host = validated[-1]
        if self.run is None:
            self.run = self.host.command
        try:
            self._install(*validated)
        except (self.host.InstallError, validated[-2].Rejected) as error:
            raise InstallError(str(error)) from None

    def _install(self, version, wheel_name, wheel, requirements, preflight, host):
        state = host.classify(version, wheel, preflight)
        if state == "removed_preserved":
            return self._reinstall(
                version, wheel_name, wheel, requirements, preflight, host
            )
        lifecycle = sys.modules["postcardscene_install_lifecycle"]
        if state == "partial_or_unknown" and os.path.lexists(
            host.ROOT / "pending-admin"
        ):
            self._require_terminal()
            return self._administrator(version, wheel, preflight, resume=True)
        if state != "clean":
            if state != "partial_or_unknown" or not os.path.lexists(
                host.ROOT / "retained-accounts"
            ):
                raise InstallError("partial_or_unknown_manual_reconciliation_required")
            lifecycle.purged_accounts(preflight)
        after_purge = state != "clean"
        options = {"installation": "preserved"} if after_purge else {}
        result = preflight.preflight(**options)
        if not result.ok:
            raise InstallError("preflight_rejected")
        self._require_terminal()
        self.phase = "packages"
        host.install_packages(result.plan, self.run, preflight)
        result = preflight.preflight(**options)
        if (
            not result.ok
            or result.plan.missing_packages
            or any(t.state != "installed" for t in result.plan.tools)
        ):
            raise InstallError("post_package_preflight_rejected")
        self.phase = "payload"
        if after_purge:
            identities = lifecycle.purged_accounts(preflight)
        else:
            host.directory(host.ROOT)
        parent = host.directory(host.RELEASES)
        if after_purge:
            self.reinstall_parent = parent
        self.release = host.RELEASES / version
        python = host.stage_payload(
            self.release, wheel_name, wheel, requirements, result.plan, self.run
        )
        self.phase = "identities_and_roots"
        if after_purge:
            host.require_no_processes(identities)
            (host.ROOT / "retained-accounts").unlink()
        else:
            identities = host.provision_identities(self.run)
        runtime, web, shared, private = identities
        sys.modules["postcardscene_install_home"].provision(
            identities, self.run, fresh=not after_purge
        )
        config = lifecycle.CONFIG
        if not after_purge or not os.path.lexists(config.parent):
            host.directory(config.parent, gid=shared, mode=0o750)
        host.write_new(config, host.CONFIG, 0o640, shared)
        lifecycle.provision(shared)
        host.directory(host.DATABASE.parent, runtime, shared, 0o2770)
        host.directory(host.KEY.parent, web, private, 0o700)
        host.directory(host.CACHE, runtime, shared, 0o700)
        self.phase = "assets"
        host.install_assets(wheel, self.run)
        host.reserve_graphics(preflight, self.run)
        # Fresh services have never been enabled/started. Recheck their state
        # without an early daemon-reload before durable mutation.
        host.require_stopped(preflight)
        self.phase = "bootstrap"
        self.durable = True
        lifecycle.bootstrap(python, self.run)
        self._administrator(version, wheel, preflight, resume=False)

    @staticmethod
    def _require_terminal():
        if os.geteuid() != 0 or not sys.stdin.isatty():
            raise InstallError("root_interactive_terminal_required")

    def _administrator(self, version, wheel, preflight, *, resume):
        self.phase = "administrator"
        sys.modules["postcardscene_install_lifecycle"].finish_setup(
            self.bundle, version, wheel, preflight, self.run, resume=resume
        )
        self.release = self.host.RELEASES / version
        self.durable = True
        self._activate()

    def _activate(self):
        host = self.host
        self.phase = "activation"
        host.activate_payload(self.release)
        self.activation = True
        self.run(("/usr/bin/systemctl", "daemon-reload"))
        self.run(("/usr/bin/systemctl", "enable", *self.host.SERVICES))
        for unit in host.SERVICES:
            self.run(("/usr/bin/systemctl", "start", unit))
        timer = host.AUXILIARY_UNITS[1]
        self.run(("/usr/bin/systemctl", "enable", timer))
        self.run(("/usr/bin/systemctl", "start", timer))
        self.run(("/usr/bin/systemctl", "is-active", "--quiet", timer))
        self.run(("/usr/bin/systemctl", "is-active", "--quiet", *self.host.SERVICES))
        self.phase = "complete"

    def _reinstall(self, version, wheel_name, wheel, requirements, preflight, host):
        if os.geteuid() != 0:
            raise InstallError("root_required")
        result = preflight.preflight(installation="preserved")
        if not result.ok:
            raise InstallError("preflight_rejected")
        self.phase = "packages"
        host.install_packages(result.plan, self.run, preflight)
        if host.classify(version, wheel, preflight) != "removed_preserved":
            raise InstallError("partial_or_unknown_manual_reconciliation_required")
        result = preflight.preflight(installation="preserved")
        if (
            not result.ok
            or result.plan.missing_packages
            or any(t.state != "installed" for t in result.plan.tools)
        ):
            raise InstallError("post_package_preflight_rejected")
        self.phase = "payload"
        self.reinstall_parent = host.directory(host.RELEASES)
        self.release = host.RELEASES / version
        python = host.stage_payload(
            self.release, wheel_name, wheel, requirements, result.plan, self.run
        )
        self.phase = "preserved_compatibility"
        validate_preserved_application(python, self.run)
        identities = host.preserved_authority()
        runtime, _, shared, _ = identities
        host.require_no_processes(identities)
        self.phase = "reprovisioning"
        sys.modules["postcardscene_install_home"].provision(identities, self.run)
        # From here installed assets may refer to the staged payload. Preserve it
        # on failure and stop services; durable data is never bootstrapped.
        self.durable = True
        host.directory(Path("/var/cache/postcardscene"), runtime, shared, 0o700)
        host.reserve_graphics(preflight, self.run, preserved=True)
        host.install_assets(wheel, self.run)
        host.require_stopped(preflight)
        self._activate()
        if host.classify(version, wheel, preflight) != "installed_managed":
            raise InstallError("reinstalled_authority_incoherent")
        self.phase = "complete"

    def remove(self, *, purge=False):
        version, name, wheel, _, preflight, self.host = validate_inputs(self.bundle)
        if self.run is None:
            self.run = self.host.command
        if os.geteuid() != 0:
            raise InstallError("root_required")
        try:
            if purge:
                self._require_terminal()
                self.phase = sys.modules["postcardscene_install_lifecycle"].purge(
                    version, name, wheel, preflight, self.run
                )
                return
            state = self.host.classify(version, wheel, preflight)
            if state == "removed_preserved":
                self.phase = "already_removed_preserved"
                return
            if state != "installed_managed":
                raise InstallError("partial_or_unknown_manual_reconciliation_required")
            validate_preserved_application(
                str(Path("/opt/postcardscene/venv/bin/python")), self.run
            )
            self.phase = "removal"
            self.host.remove_managed(version, wheel, preflight, self.run)
            if self.host.classify(version, wheel, preflight) != "removed_preserved":
                raise InstallError("removal_incomplete_manual_reconciliation_required")
            self.phase = "removed_preserved"
        except (
            self.host.InstallError,
            preflight.Rejected,
            sys.modules["postcardscene_install_inputs"].InstallError,
        ) as error:
            raise InstallError(str(error)) from None

    def update(self, destination=None, archive=None):
        _, host, preflight, members = load_support(self.bundle)
        self.host = host
        self.phase = "update"
        update = sys.modules["postcardscene_install_update"]
        finish = sys.modules["postcardscene_install_update_finish"]
        try:
            target = update.target_inputs(self.bundle, members)
            finish.execute(
                target,
                preflight,
                destination=destination,
                archive=archive,
                run=self.run,
            )
        except (
            host.InstallError,
            update.inputs.InstallError,
            preflight.Rejected,
        ) as error:
            raise InstallError(str(error)) from None
        self.phase = "complete"

    def recover(self):
        if self.phase == "administrator":
            print(
                "Administrator setup incomplete. Keep the existing files. "
                "If the prompt was interrupted, rerun sudo python3 -B install.py install "
                "from this same bundle. If validation failed, keep services stopped "
                "and inspect the staged installation.",
                file=sys.stderr,
            )
            return
        if self.durable:
            if self.activation:
                try:
                    self.host.stop_auxiliary(self.run)
                except (
                    OSError,
                    InstallError,
                    self.host.InstallError,
                    subprocess.SubprocessError,
                ):
                    print(
                        "Auxiliary stop/disable failed; prevent scheduled execution before recovery.",
                        file=sys.stderr,
                    )
            if self.activation:
                try:
                    self.run(("/usr/bin/systemctl", "disable", *self.host.SERVICES))
                except (
                    OSError,
                    InstallError,
                    self.host.InstallError,
                    subprocess.SubprocessError,
                ):
                    print(
                        "Disable failed; prevent automatic service startup before recovery.",
                        file=sys.stderr,
                    )
            try:
                self.run(("/usr/bin/systemctl", "stop", *self.host.SERVICES))
            except (
                OSError,
                InstallError,
                self.host.InstallError,
                subprocess.SubprocessError,
            ):
                print(
                    "Service stop failed; inspect and stop installed units before recovery.",
                    file=sys.stderr,
                )
        elif self.release is not None:
            # Exact fresh root-controlled payload only; never durable/config authority.
            try:
                if self.reinstall_parent is not None:
                    self.host.discard_reinstall_staging(
                        self.release, self.reinstall_parent
                    )
                else:
                    self.host.discard_staged_payload(self.release)
            except (OSError, self.host.InstallError):
                print(
                    "Staged payload cleanup failed; preserve it for inspection.",
                    file=sys.stderr,
                )
        print(
            f"Install failed during {self.phase}. Preserve config, state and signing key. "
            "Inspect host package/service status and the managed-install recovery instructions; "
            "do not delete state or rerun as an update.",
            file=sys.stderr,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "action", choices=("install", "remove", "update", "reset-provider-key")
    )
    parser.add_argument(
        "--purge",
        action="store_true",
        help="With remove, permanently erase managed application data after confirmation.",
    )
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--backup-destination")
    recovery.add_argument("--recovery-archive")
    args = parser.parse_args()
    if args.purge and args.action != "remove":
        parser.error("--purge requires remove.")
    if args.action != "update" and (args.backup_destination or args.recovery_archive):
        parser.error("Recovery options require update.")
    operation = Installation(Path(__file__).resolve().parent)
    try:
        if args.action == "reset-provider-key":
            operation._require_terminal()
            version, _, wheel, _, preflight, host = validate_inputs(operation.bundle)
            try:
                sys.modules["postcardscene_install_lifecycle"].reset_provider(
                    version, wheel, preflight, host.command
                )
            except host.InstallError as error:
                raise InstallError("provider_reset_incomplete") from error
        elif args.action == "update":
            operation.update(args.backup_destination, args.recovery_archive)
        elif args.purge:
            operation.remove(purge=True)
        else:
            getattr(operation, args.action)()
    except (
        InstallError,
        OSError,
        ValueError,
        KeyError,
        configparser.Error,
        csv.Error,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
        KeyboardInterrupt,
        EOFError,
    ) as error:
        if isinstance(error, InstallError):
            print("Install reason: " + str(error), file=sys.stderr)
        if args.action == "install":
            operation.recover()
        elif args.action == "update":
            print(
                "Update incomplete; preserve state and rerun this exact target bundle. "
                "Committed updates finish forward only.",
                file=sys.stderr,
            )
        else:
            print(
                "Removal incomplete; preserve remaining targets and reconcile manually.",
                file=sys.stderr,
            )
        return 1
    if operation.phase == "cancelled":
        print("Removal cancelled. Nothing changed.")
    elif operation.phase == "purged":
        print(
            "PostcardScene and its data removed. Original media, backups, host packages and service accounts kept. Run sudo python3 -B install.py install for a fresh start."
        )
    elif args.action == "remove":
        print(
            f"{operation.phase}: preserved config, durable database/admin, private signing key, backups, service identities and /opt/postcardscene/service-conflicts.json. Host packages retained."
        )
    else:
        print(
            "Installation complete. Services are active. Open http://127.0.0.1:8080 "
            "on the appliance for the default configuration, or use your configured address."
        )
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    raise SystemExit(main())
