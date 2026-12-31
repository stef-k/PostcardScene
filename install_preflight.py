"""Read-only native install support; runnable without installing PostcardScene."""

import argparse
import json
import os
import platform
import re
import selectors
import signal
import stat
import struct
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path

if __name__ == "postcardscene_install_preflight":
    import postcardscene_install_chrome as chrome
    import postcardscene_install_services as services
else:
    import install_chrome as chrome
    import install_services as services

ROOTS = (
    "/opt/postcardscene",
    "/etc/postcardscene",
    "/var/lib/postcardscene",
    "/var/lib/postcardscene-web",
    "/var/cache/postcardscene",
    "/run/postcardscene",
    "/run/postcardscene-wayland",
    "/home/postcardscene",
)
TOOLS = (
    ("labwc", "labwc"),
    ("wlr-randr", "wlr-randr"),
    ("wlopm", "wlopm"),
    ("ddcutil", "ddcutil"),
    ("v4l-utils", "cec-ctl"),
)
BASE_PACKAGES = tuple(p for p, _ in TOOLS) + (
    "python3",
    "python3-venv",
    "python3-gi",
    "gir1.2-gtk-3.0",
    "gir1.2-gtklayershell-0.1",
    "systemd",
    "systemd-sysv",
    "libpam-systemd",
    "libseat1",
)
UNITS = services.SERVICES + services.AUXILIARY_UNITS
UNIT_FILE_STATES = {
    "enabled",
    "disabled",
    "static",
    "masked",
    "",
    "enabled-runtime",
    "linked",
    "linked-runtime",
    "masked-runtime",
    "indirect",
    "alias",
    "generated",
    "transient",
    "bad",
}
LOCAL_FILESYSTEMS = frozenset({"ext4", "ext3", "ext2", "btrfs", "xfs", "f2fs", "zfs"})
APT_READ_OPTIONS = ("-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "LANG": "C"}


class Rejected(Exception):
    """Only code-owned reason strings may cross the diagnostic boundary."""


@dataclass(frozen=True)
class Tool:
    package: str
    executable: str
    state: str


@dataclass(frozen=True)
class Plan:
    distro: str
    release: str
    architecture: str
    systemd: bool
    python: str
    python_version: str
    authority: str
    apt_packages: tuple[str, ...]
    seat_packages: tuple[str, ...]
    missing_packages: tuple[str, ...]
    seat: str
    tools: tuple[Tool, ...]
    actions: tuple[str, ...]
    installation: str = "clean"


@dataclass(frozen=True)
class Result:
    ok: bool
    reasons: tuple[str, ...]
    plan: Plan | None = None


class Host:
    """Bounded local reads and read-only commands; no application dependencies."""

    def read(self, path):
        with open(path, "rb") as stream:
            data = stream.read(262145)
        if len(data) > 262144:
            raise Rejected("host_metadata_unavailable")
        return data.decode("utf-8", errors="strict")

    def exists(self, path):
        try:
            os.lstat(path)
        except FileNotFoundError:
            return False
        return True

    def lstat(self, path):
        return os.lstat(path)

    def realpath(self, path):
        return os.path.realpath(path)

    def machine(self):
        return platform.machine()

    def bits(self):
        return struct.calcsize("P") * 8

    def command(self, args):
        # No inherited Python, loader, proxy, user-home or service environment.
        with subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=ENV,
            start_new_session=True,
        ) as process:
            try:
                return self._capture(process)
            finally:
                # Also retire descendants of wrappers on timeout/output overflow.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=1)

    def _capture(self, process):
        data = bytearray()
        deadline = time.monotonic() + 5
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                if not selector.select(timeout=0.05):
                    continue
                chunk = os.read(process.stdout.fileno(), 8192)
                if not chunk:
                    # Observe exit without reaping, retaining process-group authority.
                    while time.monotonic() < deadline:
                        result = os.waitid(
                            os.P_PID, process.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG
                        )
                        if result is not None:
                            status = (
                                result.si_status
                                if result.si_code == os.CLD_EXITED
                                else -result.si_status
                            )
                            return status, data.decode("utf-8", "strict")
                        time.sleep(0.01)
                    break
                data.extend(chunk)
                if len(data) > 262144:
                    break
        raise Rejected("command_unavailable")


def identity(host):
    values = {}
    for line in host.read("/etc/os-release").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key] = value.strip().strip('"').strip("'")
    distro, version = values.get("ID"), values.get("VERSION_ID", "")
    code = values.get("VERSION_CODENAME")
    if distro == "ubuntu" and (version, code) in (
        ("24.04", "noble"),
        ("26.04", "resolute"),
    ):
        return "ubuntu", version
    if distro in ("debian", "raspbian") and version == "13" and code == "trixie":
        return "debian-trixie", "13"
    raise Rejected("unsupported_os")


def platform_check(host):
    if host.machine() not in ("aarch64", "arm64") or host.bits() != 64:
        raise Rejected("unsupported_architecture")
    if "microsoft" in host.read("/proc/sys/kernel/osrelease").lower():
        raise Rejected("unsupported_environment")
    status, output = host.command(("/usr/bin/systemd-detect-virt", "--container"))
    if status != 1 or output.strip() != "none":
        raise Rejected("unsupported_environment")
    if host.read("/proc/1/comm").strip() != "systemd":
        raise Rejected("systemd_required")
    status, output = host.command(("/usr/bin/dpkg", "--print-architecture"))
    if status or output.strip() != "arm64":
        raise Rejected("unsupported_architecture")


def check_package_states(host):
    # APT can satisfy dependencies with a broken package. Inspect dpkg's
    # structured state across all architectures, independent of audit prose.
    status, output = host.command(
        ("/usr/bin/dpkg-query", "-W", "-f=${db:Status-Eflag} ${db:Status-Status}\\n")
    )
    allowed = {"ok installed", "ok config-files", "ok not-installed"}
    if status or not output or any(line not in allowed for line in output.splitlines()):
        raise Rejected("package_state_invalid")


def installed_version(host, package):
    # dpkg-query without a qualifier can return foreign records as well.
    names = (package,) if ":" in package else (package + ":arm64", package + ":all")
    fields_format = "-f=${db:Status-Eflag} ${db:Status-Status} ${Version}"
    for name in names:
        status, output = host.command(
            ("/usr/bin/dpkg-query", "-W", fields_format, name)
        )
        if status == 1:
            continue
        fields = output.split()
        if status or len(fields) not in (2, 3) or fields[0] != "ok":
            raise Rejected("package_state_invalid")
        if fields[1] == "installed" and len(fields) == 3:
            return fields[2]
        if fields[1] not in ("not-installed", "config-files"):
            raise Rejected("package_state_invalid")
    return None


def package_file(host, package, path, *, prefix="/usr/"):
    status, output = host.command(("/usr/bin/dpkg-query", "-S", path))
    if status or not any(
        line in (f"{package}: {path}", f"{package}:arm64: {path}")
        for line in output.splitlines()
    ):
        raise Rejected("unsupported_tool_authority")
    resolved = host.realpath(path)
    if not resolved.startswith(prefix):
        raise Rejected("unsupported_tool_authority")
    for ancestor in (Path(resolved), *Path(resolved).parents):
        info = host.lstat(str(ancestor))
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise Rejected("unsupported_tool_authority")


def owned(host, package, path):
    package_file(host, package, path)
    package_integrity(host, package)


def package_integrity(host, package):
    status, output = host.command(("/usr/bin/dpkg", "--verify", package))
    if status or output.strip():
        raise Rejected("unsupported_tool_authority")


def package_available(host, package, distro, release, dpkg_version):
    status, output = host.command(
        ("/usr/bin/apt-cache", *APT_READ_OPTIONS, "policy", package)
    )
    if status or not re.search(r"Candidate: (?!\(none\))\S+", output):
        raise Rejected("package_unavailable")
    # Candidate and installed versions must both have an approved cached origin.
    candidate = re.search(r"Candidate: (\S+)", output).group(1)
    installed = re.search(r"Installed: (\S+)", output)
    versions = {candidate}
    if installed and installed.group(1) != "(none)":
        versions.add(installed.group(1))
    if package == chrome.PACKAGE + ":arm64":
        if installed is None or installed.group(1) != candidate:
            raise Rejected("chrome_security_update_required")
        repository = re.escape(chrome.REPO) + "/?"
        suite = "stable/main"
    else:
        domains = (
            r"(?:ports|archive|security)\.ubuntu\.com"
            if distro == "ubuntu"
            else r"(?:deb|security)\.debian\.org|archive\.raspberrypi\.com"
        )
        repository = r"https?://(?:" + domains + r")/\S*"
        codename = {"24.04": "noble", "26.04": "resolute", "13": "trixie"}[release]
        suite = codename + r"(?:-updates|-security|-backports)?/\S+"
    if not installed or installed.group(1) != (dpkg_version or "(none)"):
        raise Rejected("package_state_invalid")
    for version in versions:
        section = re.search(
            r"^ +(?:\*\*\* )?" + re.escape(version) + r" \d+\n((?: {8,}.*\n?)*)",
            output,
            re.MULTILINE,
        )
        if not section:
            raise Rejected("unsupported_package_authority")
        sources = [
            line.split()
            for line in section.group(1).splitlines()
            if "/var/lib/dpkg/status" not in line
        ]
        for source in sources:
            if (
                len(source) != 5
                or not re.fullmatch(repository, source[1])
                or not re.fullmatch(suite, source[2])
                or source[3:] != ["arm64", "Packages"]
            ):
                raise Rejected("unsupported_package_authority")
        if not sources:
            raise Rejected("unsupported_package_authority")
        if package == "labwc":
            number = re.match(r"(?:\d+:)?(\d+)\.(\d+)\.(\d+)", version)
            if not number or tuple(map(int, number.groups())) < (0, 7, 1):
                raise Rejected("tool_version_unsupported")


def python_check(host):
    if not installed_version(host, "python3") or not installed_version(
        host, "python3-venv"
    ):
        raise Rejected("python_bootstrap_required")
    owned(host, "python3-minimal", "/usr/bin/python3")
    resolved = host.realpath("/usr/bin/python3")
    if not re.fullmatch(r"/usr/bin/python3\.\d+", resolved):
        raise Rejected("python_bootstrap_required")
    owned(host, Path(resolved).name + "-minimal", resolved)
    script = (
        "import sys,struct,platform,venv,ensurepip,json; "
        "print(json.dumps([platform.python_implementation(),"
        "list(sys.version_info[:3]),struct.calcsize('P')*8,ensurepip.version()]))"
    )
    status, output = host.command(("/usr/bin/python3", "-I", "-B", "-c", script))
    try:
        implementation, version, bits, pip = json.loads(output)
        valid = (
            implementation == "CPython"
            and bits == 64
            and len(version) == 3
            and all(type(n) is int for n in version)
            and (3, 12) <= tuple(version[:2]) < (3, 15)
            and re.fullmatch(r"\d+(?:\.\d+)+", pip)
        )
    except (ValueError, TypeError, AttributeError):
        valid = False
    if status or not valid:
        raise Rejected("python_bootstrap_required")
    return ".".join(map(str, version))


def storage_check(host, installation="clean", *, roots=ROOTS):
    mounts = {}
    for line in host.read("/proc/self/mountinfo").splitlines():
        fields = line.split()
        separator = fields.index("-")
        path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])
        # A stacked mount is ambiguous here. Never probe beneath it.
        writable = path not in mounts and "rw" in fields[5].split(",")
        mounts[path] = fields[separator + 1], writable
    for root in ("/home", *roots):
        _, filesystem, writable = max(
            (
                (p, fs, writable)
                for p, (fs, writable) in mounts.items()
                if root == p or root.startswith(p.rstrip("/") + "/")
            ),
            key=lambda item: len(item[0]),
            default=("", "unknown", False),
        )
        allowed = LOCAL_FILESYSTEMS | ({"tmpfs"} if root.startswith("/run/") else set())
        if not writable or filesystem not in allowed:
            raise Rejected("unsupported_install_storage")
        if root == "/home" and not host.exists(root):
            raise Rejected("unsafe_install_root")
        path = Path(root)
        for ancestor in reversed(
            path.parents
            if installation != "clean" and root != "/home"
            else (path, *path.parents)
        ):
            if not host.exists(str(ancestor)):
                continue
            info = host.lstat(str(ancestor))
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != 0
                or info.st_mode & 0o022
                or ancestor == Path("/home")
                and info.st_mode & 0o011 != 0o011
            ):
                raise Rejected("unsafe_install_root")
        if installation == "clean" and root != "/home" and host.exists(root):
            # Standalone inspection never adopts even empty roots.
            raise Rejected("existing_installation_unrecognized")


def service_state(host, unit):
    status, output = host.command(
        (
            "/usr/bin/systemctl",
            "show",
            unit,
            "--no-pager",
            "--all",
            "--property=LoadState,ActiveState,UnitFileState",
        )
    )
    values = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    if status or values.get("LoadState") not in ("loaded", "not-found", "masked"):
        raise Rejected("service_state_unavailable")
    active_states = {"active", "inactive", "failed"}
    if unit == "postcardscene-backup.service":
        active_states.add("activating")  # A running Type=oneshot remains activating.
    if values.get("ActiveState") not in active_states:
        raise Rejected("service_state_unavailable")
    if values.get("UnitFileState") not in UNIT_FILE_STATES:
        raise Rejected("service_state_unavailable")
    return values


def unit_names(host):
    names = set()
    for operation in ("list-unit-files", "list-units"):
        status, output = host.command(
            (
                "/usr/bin/systemctl",
                operation,
                "--all",
                "--no-legend",
                "--plain",
                "--no-pager",
                "postcardscene*",
            )
        )
        # list-unit-files returns 1 for an empty pattern match.
        empty = operation == "list-unit-files" and status == 1 and not output.strip()
        if status and not empty:
            raise Rejected("service_state_unavailable")
        names.update(line.split()[0] for line in output.splitlines())
    return names


def maintenance_check(host, installation):
    # DynamicUser would silently reuse a static account of the same name.
    accounts = host.read("/etc/passwd").splitlines()
    groups = host.read("/etc/group").splitlines()
    inputs = [line.split(":") for line in groups if line.startswith("input:")]
    if (
        any(line.startswith("psc-maintenance:") for line in accounts + groups)
        or len(inputs) != 1
        or len(inputs[0]) != 4
        or not inputs[0][2].isdigit()
        or int(inputs[0][2]) <= 0
        or {"postcardscene", "postcardscene-web", "psc-maintenance"}.intersection(
            inputs[0][3].split(",")
        )
    ):
        raise Rejected("maintenance_identity_unavailable")
    # Old releases have neither unit. Never adopt a partial or masked pair.
    states = [service_state(host, unit) for unit in services.MAINTENANCE_UNITS]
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
        raise Rejected("maintenance_service_unavailable")


def service_check(host, seat, installation="clean"):
    maintenance_check(host, installation)
    for path in ("/etc/passwd", "/etc/group"):
        if installation == "clean" and any(
            line.split(":", 1)[0] in ("postcardscene", "postcardscene-web")
            for line in host.read(path).splitlines()
        ):
            raise Rejected("existing_installation_unrecognized")
    # systemd can retain inactive not-found entries after daemon-reload.
    allowed = (
        set((*UNITS, *services.MAINTENANCE_UNITS)) if installation != "clean" else set()
    )
    if unit_names(host) - allowed:
        raise Rejected("existing_service_unrecognized")
    for unit in UNITS:
        state = service_state(host, unit)
        if installation == "installed_managed":
            if state["LoadState"] != "loaded":
                raise Rejected("existing_service_unrecognized")
            continue
        if (
            state["LoadState"] != "not-found"
            or state["ActiveState"] != "inactive"
            or state["UnitFileState"] != ""
        ):
            raise Rejected("existing_service_unrecognized")
    actions = []
    for unit, action in (
        ("getty@tty1.service", "reserve_tty1"),
        ("display-manager.service", "resolve_display_manager"),
    ):
        state = service_state(host, unit)
        if installation == "installed_managed":
            if state["ActiveState"] != "inactive" or state["UnitFileState"] not in (
                "disabled",
                "static",
                "masked",
                "",
            ):
                raise Rejected("managed_graphics_conflict")
        elif state["LoadState"] == "loaded":
            actions.append(action)
    if seat is not None:
        state = service_state(host, "systemd-logind.service")
        if state["LoadState"] != "loaded" or state["ActiveState"] != "active":
            raise Rejected("logind_required")
        if not host.exists("/etc/pam.d/common-session"):
            raise Rejected("pam_required")
    if seat == "seatd":
        actions.append("provision_seatd_socket_access")
    return tuple(actions)


def tool_check(host, package, executable, *, version):
    path = "/usr/bin/" + executable
    for directory in ("/usr/local/bin/", "/usr/local/sbin/"):
        if host.exists(directory + executable):
            raise Rejected("unsupported_tool_authority")
    if not host.exists(path):
        if version:
            raise Rejected("tool_unavailable")
        return Tool(package, path, "install_required")
    if not version:
        raise Rejected("unsupported_tool_authority")
    owned(host, package, path)
    if not host.lstat(host.realpath(path)).st_mode & 0o111:
        raise Rejected("tool_unavailable")
    if executable in ("wlr-randr", "wlopm"):
        # Wayland clients may connect instead of printing a version.
        status, output = 0, version
    else:
        status, output = host.command((path, "--version"))
    match = re.search(r"\b(\d+)\.(\d+)(?:\.(\d+))?", output)
    if status or not match:
        raise Rejected("tool_version_invalid")
    if executable == "labwc" and tuple(int(n or 0) for n in match.groups()) < (0, 7, 1):
        raise Rejected("tool_version_unsupported")
    return Tool(package, path, "installed")


def chrome_check(host, distro, release):
    version = installed_version(host, chrome.PACKAGE + ":arm64")
    if not version:
        raise Rejected("chrome_package_required")
    chrome.verify_source(host)
    package_available(host, chrome.PACKAGE + ":arm64", distro, release, version)
    for path in (chrome.LAUNCHER, "/opt/google/chrome/chrome"):
        package_file(host, chrome.PACKAGE, path, prefix="/opt/google/chrome/")
        mode = host.lstat(path).st_mode
        if not stat.S_ISREG(mode) or not mode & 0o111:
            raise Rejected("tool_unavailable")
    package_integrity(host, chrome.PACKAGE + ":arm64")
    return Tool(chrome.PACKAGE, chrome.LAUNCHER, "installed")


def preflight(host=None, *, seat="logind", installation="clean"):
    # Internal prerequisite reuse only. The installer must separately recognize
    # removed_preserved/installed_managed before these modes; no CLI switch.
    host = host or Host()
    try:
        if installation not in ("clean", "preserved", "installed_managed"):
            raise Rejected("unsupported_installation_mode")
        if seat not in ("logind", "seatd"):
            raise Rejected("unsupported_seat_authority")
        distro, release = identity(host)
        platform_check(host)
        python_version = python_check(host)
        storage_check(host, installation)
        actions = service_check(host, seat, installation)
        packages = BASE_PACKAGES
        seat_packages = ("seatd",) if seat == "seatd" else ()
        required = packages + seat_packages
        versions = {p: installed_version(host, p) for p in required}
        for package, version in versions.items():
            package_available(host, package, distro, release, version)
        missing = tuple(p for p in required if not versions[p])
        if missing and installation == "installed_managed":
            raise Rejected("update_prerequisites_missing")
        check_package_states(host)
        if not missing:
            status, _ = host.command(
                ("/usr/bin/apt-get", *APT_READ_OPTIONS, "-s", "check")
            )
            if status:
                raise Rejected("package_dependencies_invalid")
        tools = tuple(tool_check(host, p, e, version=versions[p]) for p, e in TOOLS)
        if distro == "ubuntu":
            tools += (chrome_check(host, distro, release),)
        if installation == "installed_managed" and any(
            tool.state != "installed" for tool in tools
        ):
            raise Rejected("update_prerequisites_missing")
        return Result(
            True,
            (),
            Plan(
                distro,
                release,
                "aarch64",
                True,
                "/usr/bin/python3",
                python_version,
                "ubuntu-archive-and-signed-google-chrome"
                if distro == "ubuntu"
                else "debian-rpi-archive",
                packages,
                seat_packages,
                missing,
                seat,
                tools,
                actions,
                installation,
            ),
        )
    except (Rejected, chrome.AuthorityError) as exc:
        return Result(False, (str(exc),))
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError):
        return Result(False, ("host_inspection_unavailable",))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--seat", choices=("logind", "seatd"), default="logind")
    args = parser.parse_args()
    result = preflight(seat=args.seat)
    if args.json:
        print(json.dumps(asdict(result), sort_keys=True))
    elif result.ok:
        print(
            "Preflight passed: clean ARM64 host; provisioning actions require installer handling."
        )
        print(
            "Apt packages: "
            + ", ".join(result.plan.apt_packages + result.plan.seat_packages)
        )
        print(
            "Missing tools: "
            + (
                ", ".join(
                    tool.executable
                    for tool in result.plan.tools
                    if tool.state == "install_required"
                )
                or "none"
            )
        )
        print("Required actions: " + (", ".join(result.plan.actions) or "none"))
    else:
        print("Preflight failed: " + ", ".join(result.reasons))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
