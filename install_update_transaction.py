"""Internal recovery-locked forward transaction, ending at durable committed."""

import json
import os
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import postcardscene_install_host as host
import postcardscene_install_update as update
import postcardscene_install_update_database as database
import postcardscene_install_update_recovery as recovery
from postcardscene_install_services import INPUT_UNITS, InstallError


def installed_inputs():
    return [
        unit
        for unit in INPUT_UNITS
        if os.path.lexists(Path("/etc/systemd/system") / unit)
    ]


def require_quiesced(preflight):
    """Verify the stopped installation before mutating durable state."""
    for unit in (*host.AUXILIARY_UNITS, *host.SERVICES):
        expected = "static" if unit == host.AUXILIARY_UNITS[0] else "disabled"
        if host.service_state(preflight, unit) != {
            "LoadState": "loaded",
            "ActiveState": "inactive",
            "UnitFileState": expected,
        }:
            raise InstallError("services_must_be_stopped")
    for unit in installed_inputs():
        if host.service_state(preflight, unit)["ActiveState"] != "inactive":
            raise InstallError("input_services_must_be_stopped")
    host.require_no_processes(host.preserved_identities())


def quiesce(preflight, run):
    """Retire every unit even after failure; never infer this from a phase file."""
    failed = False
    timer, oneshot = host.AUXILIARY_UNITS[1], host.AUXILIARY_UNITS[0]
    actions = [("stop", timer), ("disable", timer), ("stop", oneshot)]
    actions.extend(
        (action, unit)
        for unit in reversed(host.SERVICES)
        for action in ("stop", "disable")
    )
    actions.extend(("stop", unit) for unit in installed_inputs())
    for action, unit in actions:
        try:
            run(("/usr/bin/systemctl", action, unit), timeout=45)
        except (Exception, KeyboardInterrupt):
            failed = True
    try:
        require_quiesced(preflight)
    except (Exception, KeyboardInterrupt):
        failed = True
    if failed:
        raise InstallError("update_quiescence_failed")


def target_database(target, run, lock_fd, *, upgrade):
    python = str(host.RELEASES / target.version / "venv/bin/python")
    cli = (python, "-I", "-m", "flask", "--app", "postcardscene.web:create_app", "db")
    if upgrade:
        run(
            (*cli, "upgrade"),
            user="postcardscene-web",
            timeout=300,
            pass_fds=(lock_fd,),
        )
    data = run(
        (*cli, "check"),
        user="postcardscene-web",
        timeout=300,
        capture=True,
        pass_fds=(lock_fd,),
    )
    try:
        checked = json.loads(data, object_pairs_hook=update.inputs.unique_object)
    except (ValueError, TypeError) as error:
        raise InstallError("update_database_check_failed") from error
    if checked != {
        "application": "postcardscene",
        "application_version": target.version,
        "sqlite_application_id": target.identity["application_id"],
        "schema_revision": target.identity["schema"],
    }:
        raise InstallError("update_database_check_failed")


def prepared_state(current, target):
    return update.state_files.UpdateState(
        "prepared",
        current["version"],
        current["wheel_sha256"],
        current["schema"],
        target.version,
        target.identity["wheel_sha256"],
        target.manifest_sha256,
        target.identity["schema"],
    )


def commit(current, target, state, preflight, point, run, destination, archive):
    import os

    import postcardscene_install_lifecycle as lifecycle

    lock_fd = point.lock_fd
    first = "0020_connections" in target.identity[
        "revisions"
    ] and "0020_connections" not in current.get("revisions", {})
    if first and state is None and os.path.lexists(lifecycle.PROVIDER):
        raise InstallError("unexpected_provider_key")
    if state is not None and state.phase == "committed":
        import postcardscene_install_update_finish as finish

        _, coherent = finish.recognize(target, preflight)
        if not coherent:
            quiesce(preflight, run)
        target_database(target, run, lock_fd, upgrade=False)
        return state
    if state is None or state.phase == "prepared":
        point.select(destination, archive)
        if state is None:
            state = prepared_state(current, target)
            update.state_files.write(state)
        quiesce(preflight, run)
    else:
        quiesce(preflight, run)
        head = database.classify(state, target.identity["application_id"])
        if state.from_schema != state.to_schema and head == "target":
            target_database(target, run, lock_fd, upgrade=False)
            state = replace(state, phase="committed")
            update.state_files.write(state)
            return state
        # Old head (including operator same-version restore) gets a fresh gate.
        # Same-schema reruns still execute the exact target upgrade/check pair.
        point.select(destination, archive)
        quiesce(preflight, run)
    if database.classify(state, target.identity["application_id"]) != "old":
        raise InstallError("update_database_unrecognized")
    if first and not os.path.lexists(lifecycle.PROVIDER):
        lifecycle.provision(host.preserved_identities()[2])
    if first or os.path.lexists(lifecycle.PROVIDER):
        lifecycle.provider_files(host.preserved_identities()[2])
    state = replace(state, phase="migrating")
    update.state_files.write(state)
    target_database(target, run, lock_fd, upgrade=True)
    state = replace(state, phase="committed")
    update.state_files.write(state)
    return state


@contextmanager
def transaction(target, preflight, *, destination=None, archive=None, run=None):
    """Stage then commit, retaining the same flock across the caller's context.

    #177 may finish forward inside this context. Exiting never activates services,
    rolls back data, removes phase authority or deletes old release bytes.
    """
    if destination is not None and archive is not None:
        raise InstallError("recovery_selection_conflict")
    run = run or host.command
    current, target, initial = update.prepare_target(target, preflight, run)
    try:
        with recovery.mutation_lock() as lock_fd:
            # A competing attempt could have committed while we staged. Its phase
            # is authoritative; never overwrite it with stale prepared state.
            state = update.state_files.read()
            if state is not None:
                update.require_state_target(state, current, target)
            point = recovery.Recovery(current, lock_fd, run)
            try:
                committed = commit(
                    current, target, state, preflight, point, run, destination, archive
                )
                yield committed
            except (Exception, KeyboardInterrupt) as error:
                persisted = update.state_files.read()
                if persisted is not None and persisted.phase == "committed":
                    try:
                        quiesce(preflight, run)
                    except (Exception, KeyboardInterrupt) as cleanup:
                        error.add_note(
                            "Committed update retirement uncertain; preserve target authority."
                        )
                        raise error from cleanup
                raise
    except (Exception, KeyboardInterrupt) as error:
        if initial is None:
            try:
                if update.state_files.read() is None:
                    update.discard_target(target, current["version"])
            except (OSError, InstallError) as cleanup:
                error.add_note(
                    "Staged target cleanup uncertain; preserve for inspection."
                )
                raise error from cleanup
        raise
