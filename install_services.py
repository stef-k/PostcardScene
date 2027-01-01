"""Exact managed systemd authority and retirement primitives; authenticated by install.py."""

import os
import re
import signal
import subprocess
import time
from pathlib import Path

SERVICES = tuple(
    f"postcardscene-{name}.service" for name in ("graphics", "runtime", "web")
)
WAKE_UNITS = (
    "postcardscene-wake.socket",
    "postcardscene-wake.service",
)
LEGACY_UNITS = ("postcardscene-maintenance.socket", "postcardscene-maintenance.service")
INPUT_UNITS = WAKE_UNITS + LEGACY_UNITS
AUXILIARY_UNITS = ("postcardscene-backup.service", "postcardscene-backup.timer")


ASSETS = {
    f"{name}/systemd/postcardscene-{name}.service": f"/etc/systemd/system/postcardscene-{name}.service"
    for name in ("graphics", "runtime", "web")
}
ASSETS.update(
    {
        f"backup/systemd/{unit}": f"/etc/systemd/system/{unit}"
        for unit in AUXILIARY_UNITS
    }
)
ASSETS.update(
    {f"runtime/systemd/{unit}": f"/etc/systemd/system/{unit}" for unit in WAKE_UNITS}
)
ASSETS["graphics/pam.d/postcardscene-graphics"] = "/etc/pam.d/postcardscene-graphics"


class InstallError(Exception):
    """Only fixed safe reasons cross the installer output boundary."""


def service_state(preflight, unit):
    try:
        return preflight.service_state(preflight.Host(), unit)
    except preflight.Rejected:
        raise InstallError("service_state_unavailable") from None


def wake_error(host, installation, service_state):
    # DynamicUser would silently reuse a static account of the same name.
    accounts = host.read("/etc/passwd").splitlines()
    groups = host.read("/etc/group").splitlines()
    inputs = [line.split(":") for line in groups if line.startswith("input:")]
    if (
        any(line.startswith("psc-wake:") for line in accounts + groups)
        or len(inputs) != 1
        or len(inputs[0]) != 4
        or not inputs[0][2].isdigit()
        or int(inputs[0][2]) <= 0
        or {"postcardscene", "postcardscene-web", "psc-wake"}.intersection(
            inputs[0][3].split(",")
        )
    ):
        return "wake_identity_unavailable"
    # Old releases have neither unit. Never adopt a partial or masked pair.
    states = [service_state(host, unit) for unit in WAKE_UNITS]
    loads = {s["LoadState"] for s in states}
    if loads == {"not-found"} and all(
        s["ActiveState"] == "inactive" and not s["UnitFileState"] for s in states
    ):
        return
    if (
        installation != "installed_managed"
        or loads != {"loaded"}
        or any(s["UnitFileState"] != "static" for s in states)
    ):
        return "wake_service_unavailable"


def service_authority(preflight):
    observer = preflight.Host()
    names = preflight.unit_names(observer)
    if names - set((*SERVICES, *AUXILIARY_UNITS, *INPUT_UNITS)):
        raise InstallError("managed_service_authority_invalid")
    for unit in (*SERVICES, *AUXILIARY_UNITS, *INPUT_UNITS):
        if unit in INPUT_UNITS:
            if unit not in names:
                continue
            state = service_state(preflight, unit)
            if (
                state["LoadState"] == "not-found"
                and state["ActiveState"] == "inactive"
                and not state["UnitFileState"]
            ):
                continue
            if state["UnitFileState"] != "static":
                raise InstallError("unexpected_input_service")
        status, output = observer.command(
            ("/usr/bin/systemctl", "show", unit, "--property=FragmentPath,DropInPaths")
        )
        values = dict(line.split("=", 1) for line in output.splitlines())
        expected = (
            []
            if unit == SERVICES[0] or unit in AUXILIARY_UNITS or unit in INPUT_UNITS
            else [f"/etc/systemd/system/{unit}.d/permissions.conf"]
        )
        if (
            status
            or values.get("FragmentPath") != f"/etc/systemd/system/{unit}"
            or values.get("DropInPaths", "").split() != expected
        ):
            raise InstallError("managed_service_authority_invalid")


def _backup_status(run):
    properties = (
        "ActiveState,Result,InvocationID,MainPID,ControlPID,ControlGroup,"
        "ExecMainPID,ExecMainCode,ExecMainStatus,ExecMainExitTimestampMonotonic"
    )
    output = run(
        (
            "/usr/bin/systemctl",
            "show",
            AUXILIARY_UNITS[0],
            "--all",
            "--property=" + properties,
        ),
        capture=True,
        timeout=10,
    )
    return dict(
        line.split("=", 1)
        for line in output.decode(errors="replace").splitlines()
        if "=" in line
    )


def _interrupted_by_stop(before, after, started):
    # A oneshot remains activating throughout ExecStart. A previous failure
    # or a different invocation must never authorize clearing a failed unit.
    pid = before.get("MainPID", "")
    exited = after.get("ExecMainExitTimestampMonotonic", "")
    return (
        before.get("ActiveState") == "activating"
        and before.get("Result") == "success"
        and pid.isdecimal()
        and int(pid) > 0
        and after.get("ExecMainPID") == pid
        and re.fullmatch(r"[0-9a-f]{32}", before.get("InvocationID", "")) is not None
        and before["InvocationID"] == after.get("InvocationID")
        and after.get("ActiveState") == "failed"
        and after.get("Result") == "signal"
        and after.get("ExecMainCode") == str(os.CLD_KILLED)
        and after.get("ExecMainStatus") == str(signal.SIGTERM.value)
        and exited.isdecimal()
        and int(exited) >= started
    )


def _stopped_backup(run):
    state = _backup_status(run)
    # systemd releases the unit cgroup once the last worker has gone.
    if not (
        state.get("MainPID") == state.get("ControlPID") == "0"
        and state.get("ControlGroup") == ""
    ):
        raise InstallError("auxiliary_stop_failed")
    return state


def stop_auxiliary(run):
    # Retire the trigger first. Even a failed observation must not skip stop.
    service, timer = AUXILIARY_UNITS
    errors = (OSError, RuntimeError, InstallError, subprocess.SubprocessError)
    timer_failed = False
    for action in ("stop", "disable"):
        try:
            run(("/usr/bin/systemctl", action, timer))
        except errors:
            timer_failed = True
    try:
        try:
            before = _backup_status(run)
        finally:
            # ExecMainExitTimestampMonotonic uses microseconds since boot.
            started = time.monotonic_ns() // 1000
            run(("/usr/bin/systemctl", "stop", service))
        if timer_failed or before.get("ActiveState") == "failed":
            raise InstallError("auxiliary_stop_failed")
        after = _stopped_backup(run)
        if _interrupted_by_stop(before, after, started):
            # systemd resolves this path at dispatch. A replacement invalidates
            # the old path, whereas a name-based reset would clear its failure.
            run(
                (
                    "/usr/bin/busctl",
                    "call",
                    "org.freedesktop.systemd1",
                    "/org/freedesktop/systemd1/unit/" + before["InvocationID"],
                    "org.freedesktop.systemd1.Unit",
                    "ResetFailed",
                ),
                timeout=10,
            )
            after = _stopped_backup(run)
        if after.get("ActiveState") != "inactive" or after.get("Result") != "success":
            raise InstallError("auxiliary_stop_failed")
    except errors:
        raise InstallError("auxiliary_stop_failed") from None


def require_auxiliary_stopped(preflight):
    for unit in AUXILIARY_UNITS:
        state = service_state(preflight, unit)
        if state["ActiveState"] != "inactive" or state["UnitFileState"] not in (
            "disabled",
            "static",
            "",
        ):
            raise InstallError("auxiliary_stop_failed")


def require_auxiliary_installed(preflight):
    timer = service_state(preflight, AUXILIARY_UNITS[1])
    service = service_state(preflight, AUXILIARY_UNITS[0])
    if (
        timer
        != {"LoadState": "loaded", "ActiveState": "active", "UnitFileState": "enabled"}
        or service["LoadState"] != "loaded"
        or service["UnitFileState"] != "static"
    ):
        raise InstallError("managed_service_authority_invalid")


def require_stopped(preflight):
    for unit in SERVICES:
        if service_state(preflight, unit)["ActiveState"] != "inactive":
            raise InstallError("services_must_be_stopped")


def wheel_assets(wheel, assets):
    """Select the exact installed input assets for each supported predecessor."""
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        if "postcardscene/migrations/versions/0025_inactivity.py" in archive.namelist():
            return assets
        previous = {k: v for k, v in assets.items() if Path(v).name not in WAKE_UNITS}
        if "postcardscene/migrations/versions/0024_modes.py" in archive.namelist():
            previous.update(
                {
                    f"runtime/systemd/{unit}": f"/etc/systemd/system/{unit}"
                    for unit in LEGACY_UNITS
                }
            )
        return previous
