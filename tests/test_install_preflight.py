"""Closed host fixtures prove preflight outcomes without installing prerequisites."""

import importlib.util
import json
import stat
import sys
from dataclasses import FrozenInstanceError, asdict
from pathlib import Path
from types import SimpleNamespace

import pytest


def load_support(name):
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).resolve().parents[1] / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


load_support("install_chrome")
load_support("install_services")
pf = load_support("install_preflight")


DPKG_SHOW = ("/usr/bin/dpkg-query", "-W")
STATE_FIELDS = "-f=${db:Status-Eflag} ${db:Status-Status}"
STATUS_QUERY = (*DPKG_SHOW, STATE_FIELDS + " ${Version}")
PACKAGE_STATES = (*DPKG_SHOW, STATE_FIELDS + "\\n")
DEPENDENCY_CHECK = ("/usr/bin/apt-get", *pf.APT_READ_OPTIONS, "-s", "check")


class FixtureHost:
    def __init__(self, distro="ubuntu", version="24.04", code="noble"):
        self.files = {
            "/etc/passwd": "root:x:0:0:root:/root:/bin/bash\n",
            "/etc/group": "root:x:0:\ninput:x:101:\n",
            "/etc/os-release": f'ID={distro}\nVERSION_ID="{version}"\nVERSION_CODENAME={code}\n',
            "/proc/sys/kernel/osrelease": "6.8.0-linux",
            "/proc/1/comm": "systemd\n",
            "/proc/self/mountinfo": "1 0 8:1 / / rw - ext4 /dev/root rw\n2 1 0:1 / /run rw - tmpfs tmpfs rw\n",
        }
        self.arch = "aarch64"
        self.width = 64
        self.python = ["CPython", [3, 12, 3], 64, "24.0"]
        self.present = {
            "/",
            "/usr",
            "/usr/bin",
            "/etc",
            "/home",
            "/etc/pam.d/common-session",
            "/usr/bin/python3",
        }
        self.installed = {"python3", "python3-venv"}
        self.overrides = {}
        self.stats = {}
        self.commands = []
        self.distro = distro
        self.codename = code
        if distro == "ubuntu":
            self.configure_chrome()

    def install_prerequisites(self):
        self.installed.update(pf.BASE_PACKAGES)
        for package, executable in pf.TOOLS:
            self.present.add("/usr/bin/" + executable)
            self.overrides[("/usr/bin/dpkg-query", "-S", "/usr/bin/" + executable)] = (
                0,
                f"{package}: /usr/bin/{executable}\n",
            )

    def configure_chrome(self):
        chrome = pf.chrome
        self.files[chrome.SOURCE] = (
            f"Types: deb\nURIs: {chrome.REPO}/\nSuites: stable\nComponents: main\n"
            f"Architectures: arm64\nSigned-By: {chrome.KEY}\n"
        )
        self.installed.add("google-chrome-stable:arm64")
        for path in (
            chrome.SOURCE,
            chrome.KEY,
            chrome.INDEX,
            chrome.LAUNCHER,
            "/opt/google/chrome/chrome",
        ):
            self.present.add(path)
            self.stats[path] = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o755)

    def read(self, path):
        return self.files[path]

    def exists(self, path):
        return path in self.present

    def lstat(self, path):
        return self.stats.get(
            path, SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755)
        )

    def realpath(self, path):
        return {
            "/usr/bin/python3": "/usr/bin/python3.12",
        }.get(path, path)

    def machine(self):
        return self.arch

    def bits(self):
        return self.width

    def command(self, args):
        self.commands.append(args)
        if args in self.overrides:
            return self.overrides[args]
        if args[0] == "/usr/bin/systemd-detect-virt":
            return 1, "none\n"
        if args == ("/usr/bin/dpkg", "--print-architecture"):
            return 0, "arm64\n"
        if args[:2] == ("/usr/bin/dpkg", "--verify"):
            return 0, ""
        if args[:2] == ("/usr/bin/dpkg-query", "-S"):
            package = {
                "/usr/bin/python3": "python3-minimal",
                "/usr/bin/python3.12": "python3.12-minimal",
                "/opt/google/chrome/google-chrome": pf.chrome.PACKAGE,
                "/opt/google/chrome/chrome": pf.chrome.PACKAGE,
            }.get(args[2], Path(args[2]).name)
            return 0, f"{package}: {args[2]}\n"
        if args[:-1] == STATUS_QUERY:
            name, _, arch = args[-1].partition(":")
            if args[-1] == "google-chrome-stable:arm64" and args[-1] in self.installed:
                return 0, "ok installed 158.0.8127.107-1"
            if arch == "arm64" and name in self.installed:
                return 0, "ok installed 1.0.0"
            return 1, ""
        if args == PACKAGE_STATES:
            return 0, "ok installed\nok config-files\nok installed\n"
        if args == DEPENDENCY_CHECK:
            return 0, ""
        if args[0] == "/usr/bin/python3":
            assert args[1:3] == ("-I", "-B")
            return 0, json.dumps(self.python)
        if args[:2] == ("/usr/bin/apt-get", "indextargets"):
            return 0, f"{pf.chrome.SOURCE}:1 yes\n"
        if args[0] == "/usr/bin/gpg":
            return 0, f"pub:-:4096:1:key\nfpr:::::::::{pf.chrome.SIGNER}:\n"
        if args[0] == "/usr/bin/gpgv":
            return 0, f"[GNUPG:] VALIDSIG subkey 0 {pf.chrome.SIGNER}\n"
        if args[0] == "/usr/bin/apt-cache":
            if args[-1] == "google-chrome-stable:arm64":
                return 0, chrome_policy()
            domain = (
                "ports.ubuntu.com/ubuntu-ports"
                if self.distro == "ubuntu"
                else "deb.debian.org/debian"
            )
            installed = "1.0.0" if args[-1] in self.installed else "(none)"
            return (
                0,
                f"{args[-1]}:\n  Installed: {installed}\n  Candidate: 1.0.0\n  Version table:\n     1.0.0 500\n        500 http://{domain} {self.codename}/main arm64 Packages\n",
            )
        if args[0] == "/usr/bin/systemctl" and args[1] in (
            "list-unit-files",
            "list-units",
        ):
            return 0, ""
        if args[:2] == ("/usr/bin/systemctl", "show"):
            if args[2] == "systemd-logind.service":
                return 0, "LoadState=loaded\nActiveState=active\nUnitFileState=static\n"
            return 0, "LoadState=not-found\nActiveState=inactive\nUnitFileState=\n"
        if args[-1] == "--version":
            return 0, "tool 1.0.0\n"
        raise AssertionError(f"Unexpected command: {args}")


def chrome_policy(installed="158.0.8127.107-1", repository=None):
    repository = repository or pf.chrome.REPO
    version = "158.0.8127.107-1"
    return (
        f"google-chrome-stable:\n  Installed: {installed}\n  Candidate: {version}\n"
        f"  Version table:\n *** {version} 500\n"
        f"        500 {repository} stable/main arm64 Packages\n"
        "        100 /var/lib/dpkg/status\n"
    )


@pytest.mark.parametrize(
    "distro,version,code",
    [
        ("ubuntu", "24.04", "noble"),
        ("ubuntu", "26.04", "resolute"),
        ("debian", "13", "trixie"),
        ("raspbian", "13", "trixie"),
    ],
)
def test_supported_closed_immutable_plan(distro, version, code):
    host = FixtureHost(distro, version, code)
    result = pf.preflight(host)
    assert result.ok, result.reasons
    plan = result.plan
    assert plan.architecture == "aarch64"
    assert plan.apt_packages == pf.BASE_PACKAGES
    assert "mpv" not in plan.apt_packages and "/usr/bin/mpv" not in host.present
    assert not any(tool.executable == "/usr/bin/mpv" for tool in plan.tools)
    assert "gir1.2-gtklayershell-0.1" in plan.apt_packages
    browsers = plan.tools[len(pf.TOOLS) :]
    assert browsers == (
        (
            pf.Tool(
                "google-chrome-stable", "/opt/google/chrome/google-chrome", "installed"
            ),
        )
        if distro == "ubuntu"
        else ()
    )
    assert all(tool.state == "install_required" for tool in plan.tools[: len(pf.TOOLS)])
    with pytest.raises(FrozenInstanceError):
        plan.distro = "injected"


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("arch", "x86_64", "unsupported_architecture"),
        ("width", 32, "unsupported_architecture"),
        ("python", ["CPython", [3, 11, 9], 64, "24.0"], "python_bootstrap_required"),
        ("python", ["CPython", [3, 15, 0], 64, "24.0"], "python_bootstrap_required"),
        ("python", ["PyPy", [3, 12, 0], 64, "24.0"], "python_bootstrap_required"),
    ],
)
def test_platform_and_python_fail_closed(field, value, reason):
    host = FixtureHost()
    setattr(host, field, value)
    assert pf.preflight(host) == pf.Result(False, (reason,))


@pytest.mark.parametrize(
    "path,value,reason",
    [
        (
            "/etc/os-release",
            "ID=evil\nID_LIKE=ubuntu\nVERSION_ID=24.04",
            "unsupported_os",
        ),
        (
            "/etc/os-release",
            "ID=ubuntu\nVERSION_ID=22.04\nVERSION_CODENAME=jammy",
            "unsupported_os",
        ),
        (
            "/proc/sys/kernel/osrelease",
            "microsoft-WSL2 secret",
            "unsupported_environment",
        ),
        ("/proc/1/comm", "other secret", "systemd_required"),
        (
            "/proc/self/mountinfo",
            "1 0 8:1 / / rw - nfs server:/secret rw\n",
            "unsupported_install_storage",
        ),
    ],
)
def test_bad_host_metadata_is_sanitized(path, value, reason):
    host = FixtureHost()
    host.files[path] = value
    assert pf.preflight(host) == pf.Result(False, (reason,))


def test_container_and_missing_venv():
    host = FixtureHost()
    host.overrides[("/usr/bin/systemd-detect-virt", "--container")] = (
        0,
        "docker secret",
    )
    assert pf.preflight(host).reasons == ("unsupported_environment",)
    host.overrides.clear()
    host.installed.remove("python3-venv")
    assert pf.preflight(host).reasons == ("python_bootstrap_required",)


@pytest.mark.parametrize(
    "mode,uid",
    [
        (stat.S_IFLNK | 0o777, 0),
        (stat.S_IFREG | 0o755, 0),
        (stat.S_IFDIR | 0o755, 1000),
        (stat.S_IFDIR | 0o777, 0),
    ],
)
def test_unsafe_existing_ancestors(mode, uid):
    host = FixtureHost()
    host.present.add("/var/lib")
    host.stats["/var/lib"] = SimpleNamespace(st_mode=mode, st_uid=uid)
    assert pf.preflight(host).reasons == ("unsafe_install_root",)


def test_unknown_installation_and_service_rejected():
    host = FixtureHost()
    host.present.add("/opt/postcardscene")
    assert pf.preflight(host).reasons == ("existing_installation_unrecognized",)
    host.present.remove("/opt/postcardscene")
    command = (
        "/usr/bin/systemctl",
        "show",
        pf.UNITS[0],
        "--no-pager",
        "--all",
        "--property=LoadState,ActiveState,UnitFileState",
    )
    host.overrides[command] = (
        0,
        "LoadState=loaded\nActiveState=inactive\nUnitFileState=disabled\n",
    )
    assert pf.preflight(host).reasons == ("existing_service_unrecognized",)


@pytest.mark.parametrize(
    "release", [("ubuntu", "26.04", "resolute"), ("debian", "13", "trixie")]
)
def test_clean_preflight_does_not_adopt_an_existing_home(release):
    host = FixtureHost(*release)
    host.present.add("/home/postcardscene")
    assert pf.preflight(host).reasons == ("existing_installation_unrecognized",)


def test_missing_home_parent_is_rejected_before_provisioning():
    host = FixtureHost()
    host.present.remove("/home")
    assert pf.preflight(host).reasons == ("unsafe_install_root",)


@pytest.mark.parametrize("mode,ready", [(0o711, True), (0o750, False), (0o701, False)])
def test_home_parent_must_be_searchable_by_the_service_uid(mode, ready):
    host = FixtureHost()
    host.stats["/home"] = SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | mode)
    assert pf.preflight(host).ok is ready


@pytest.mark.parametrize("stacked", [False, True])
def test_network_home_rejected_without_probing_it(monkeypatch, stacked):
    host = FixtureHost()
    if stacked:
        host.files["/proc/self/mountinfo"] += (
            "3 1 8:2 / /home rw - ext4 /dev/local rw\n"
        )
    host.files["/proc/self/mountinfo"] += (
        f"4 {3 if stacked else 1} 0:2 / /home rw - nfs4 server:/home rw\n"
    )
    exists = host.exists

    def exists_without_home(path):
        assert not Path(path).is_relative_to("/home")
        return exists(path)

    monkeypatch.setattr(host, "exists", exists_without_home)
    assert pf.preflight(host).reasons == ("unsupported_install_storage",)


@pytest.mark.parametrize("client", ["wlr-randr", "wlopm"])
def test_installed_wayland_client_version_does_not_require_a_compositor(client):
    host = FixtureHost()
    path = "/usr/bin/" + client
    host.present.add(path)
    host.installed.add(client)
    host.overrides[(path, "--version")] = (1, "failed to connect to display")
    result = pf.preflight(host)
    assert result.ok and pf.Tool(client, path, "installed") in result.plan.tools
    assert (path, "--version") not in host.commands


def test_service_competition_is_explicit_action_and_seat_is_selected():
    host = FixtureHost()
    for unit in ("getty@tty1.service", "display-manager.service"):
        host.overrides[
            (
                "/usr/bin/systemctl",
                "show",
                unit,
                "--no-pager",
                "--all",
                "--property=LoadState,ActiveState,UnitFileState",
            )
        ] = (0, "LoadState=loaded\nActiveState=active\nUnitFileState=enabled\n")
    plan = pf.preflight(host, seat="seatd").plan
    assert plan.actions == (
        "reserve_tty1",
        "resolve_display_manager",
        "provision_seatd_socket_access",
    )
    assert plan.seat_packages == ("seatd",)
    assert "seatd" in plan.missing_packages
    assert pf.preflight(host, seat="secret; evil").reasons == (
        "unsupported_seat_authority",
    )


def test_installed_tool_validation_and_manual_conflict():
    host = FixtureHost()
    host.present.add("/usr/bin/labwc")
    assert pf.preflight(host).reasons == ("unsupported_tool_authority",)
    host.installed.add("labwc")
    assert pf.preflight(host).plan.tools[0].state == "installed"
    host.overrides[("/usr/bin/labwc", "--version")] = (0, "secret malformed")
    assert pf.preflight(host).reasons == ("tool_version_invalid",)
    host.overrides[("/usr/bin/labwc", "--version")] = (0, "labwc 0.6.0")
    assert pf.preflight(host).reasons == ("tool_version_unsupported",)
    host.present.remove("/usr/bin/labwc")
    assert pf.preflight(host).reasons == ("tool_unavailable",)


def test_package_origin_and_unavailability():
    host = FixtureHost()
    command = ("/usr/bin/apt-cache", *pf.APT_READ_OPTIONS, "policy", "labwc")
    host.overrides[command] = (0, "Candidate: (none)\n")
    assert pf.preflight(host).reasons == ("package_unavailable",)
    host.overrides[command] = (
        0,
        "Installed: (none)\n  Candidate: 1.0\n     1.0 500\n        500 https://secret.invalid/ noble/main arm64 Packages\n",
    )
    assert pf.preflight(host).reasons == ("unsupported_package_authority",)


@pytest.mark.parametrize(
    "record",
    ["ok half-configured 1.0.0", "reinstreq installed 1.0.0", "ok installed 2.0.0"],
)
def test_damaged_or_inconsistent_library_is_not_a_missing_package(record):
    host = FixtureHost()
    host.installed.add("python3-gi")
    host.overrides[(*STATUS_QUERY, "python3-gi:arm64")] = (0, record)
    assert pf.preflight(host) == pf.Result(False, ("package_state_invalid",))


def test_native_and_architecture_independent_records_satisfy_prerequisites():
    host = FixtureHost()
    host.install_prerequisites()
    gtk = "gir1.2-gtk-3.0"
    host.overrides[(*STATUS_QUERY, gtk)] = (0, "ok installed 1.0.0" * 2)
    assert pf.preflight(host).plan.missing_packages == ()
    host.installed.remove(gtk)
    host.overrides[(*STATUS_QUERY, gtk)] = (0, "ok installed 1.0.0")
    assert pf.preflight(host).plan.missing_packages == (gtk,)
    host.installed.add(gtk)
    host.overrides[(*STATUS_QUERY, gtk + ":arm64")] = (1, "")
    host.overrides[(*STATUS_QUERY, gtk + ":all")] = (0, "ok installed 1.0.0")
    assert pf.preflight(host).plan.missing_packages == ()


def test_browser_authorities_do_not_launch_browser():
    host = FixtureHost()
    host.present.add("/snap/bin/chromium")
    result = pf.preflight(host)
    assert result.ok
    assert result.plan.tools[-1].executable == pf.chrome.LAUNCHER
    assert not any(
        args[0].startswith(("/opt/google/", "/snap/")) for args in host.commands
    )


def test_preflight_mutation_sentinel(monkeypatch, tmp_path):
    # The entire successful orchestration runs with filesystem mutation forbidden.
    import builtins
    import os
    import subprocess

    def forbidden(*args, **kwargs):
        raise AssertionError("preflight attempted mutation or an unapproved subprocess")

    initial_files = tuple(tmp_path.iterdir())
    original_open = builtins.open

    def read_only(file, mode="r", *args, **kwargs):
        assert not any(flag in mode for flag in "wax+")
        return original_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", read_only)
    for name in (
        "mkdir",
        "makedirs",
        "chmod",
        "chown",
        "unlink",
        "remove",
        "rename",
        "replace",
        "rmdir",
    ):
        monkeypatch.setattr(os, name, forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    host = FixtureHost()
    before = dict(host.files)
    assert pf.preflight(host).ok
    assert host.files == before
    assert tuple(tmp_path.iterdir()) == initial_files
    assert "secret" not in json.dumps(asdict(pf.preflight(host)))


@pytest.mark.parametrize("seat", ["logind", "seatd"])
def test_missing_pam_logind_and_foreign_account(seat):
    host = FixtureHost()
    command = (
        "/usr/bin/systemctl",
        "show",
        "systemd-logind.service",
        "--no-pager",
        "--all",
        "--property=LoadState,ActiveState,UnitFileState",
    )
    host.overrides[command] = (
        0,
        "LoadState=masked\nActiveState=inactive\nUnitFileState=masked\n",
    )
    assert pf.preflight(host, seat=seat).reasons == ("logind_required",)
    del host.overrides[command]
    host.present.remove("/etc/pam.d/common-session")
    assert pf.preflight(host, seat=seat).reasons == ("pam_required",)
    host.present.add("/etc/pam.d/common-session")
    host.files["/etc/passwd"] += "postcardscene:x:1000:1000:secret:/secret:/bin/sh\n"
    assert pf.preflight(host).reasons == ("existing_installation_unrecognized",)


@pytest.mark.parametrize(
    "damage", ["source", "key", "signature", "origin", "old_version", "executable"]
)
def test_chrome_authority_and_security_policy_fail_closed(damage):
    host = FixtureHost()
    chrome = pf.chrome
    reason = "chrome_apt_authority_invalid"
    if damage == "source":
        host.files[chrome.SOURCE] += "Trusted: yes\n"
    elif damage == "executable":
        host.overrides[("/usr/bin/dpkg", "--verify", "google-chrome-stable:arm64")] = (
            0,
            "secret modified file",
        )
        reason = "unsupported_tool_authority"
    elif damage in {"key", "signature"}:
        pf.preflight(host)
        tool = "/usr/bin/gpg" if damage == "key" else "/usr/bin/gpgv"
        command = next(command for command in host.commands if command[0] == tool)
        output = (
            "pub:foreign\nfpr:::::::::secret:\n"
            if damage == "key"
            else "[GNUPG:] VALIDSIG secret"
        )
        host.overrides[command] = (0, output)
    else:
        pf.preflight(host)
        command = next(
            command
            for command in host.commands
            if command[-1] == "google-chrome-stable:arm64"
            and command[0] == "/usr/bin/apt-cache"
        )
        if damage == "origin":
            host.overrides[command] = (
                0,
                chrome_policy(repository="https://secret.invalid/"),
            )
            reason = "unsupported_package_authority"
        else:
            host.overrides[command] = (0, chrome_policy(installed="158.0.8127.100-1"))
            reason = "chrome_security_update_required"
    result = pf.preflight(host)
    assert result == pf.Result(False, (reason,))
    assert "secret" not in json.dumps(asdict(result))


def test_ubuntu_requires_operator_installed_chrome_without_falling_back():
    host = FixtureHost()
    host.installed.discard("google-chrome-stable:arm64")
    host.present.discard("/opt/google/chrome/google-chrome")
    assert pf.preflight(host).reasons == ("chrome_package_required",)


def test_real_read_only_command_boundary_ignores_injected_environment(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("PYTHONPATH", "/secret")
    monkeypatch.setenv("HOME", str(tmp_path))
    status, output = pf.Host().command(
        (
            sys.executable,
            "-I",
            "-B",
            "-c",
            "import os; print(os.getenv('PYTHONPATH')); print(os.getenv('HOME'))",
        )
    )
    assert status == 0
    assert output == "None\nNone\n"


def test_command_output_limit_and_fail_closed_read_error():
    with pytest.raises(pf.Rejected, match="command_unavailable"):
        pf.Host().command((sys.executable, "-I", "-B", "-c", "print('x'*300000)"))
    host = FixtureHost()
    del host.files["/proc/self/mountinfo"]
    assert pf.preflight(host) == pf.Result(False, ("host_inspection_unavailable",))


@pytest.mark.parametrize(
    "source",
    [
        "500 https://secret.invalid/ noble/main arm64 Packages",
        "500 http://ports.ubuntu.com/ubuntu-ports jammy/main arm64 Packages",
        "500 http://ports.ubuntu.com/ubuntu-ports noble/main amd64 Packages",
    ],
)
def test_mixed_or_wrong_release_package_authority_fails(source):
    host = FixtureHost()
    command = ("/usr/bin/apt-cache", *pf.APT_READ_OPTIONS, "policy", "labwc")
    _, output = host.command(command)
    host.overrides[command] = (0, output + "        " + source + "\n")
    assert pf.preflight(host).reasons == ("unsupported_package_authority",)


def test_read_only_mount_and_missing_installed_chrome_launcher():
    host = FixtureHost()
    host.files["/proc/self/mountinfo"] = "1 0 8:1 / / ro - ext4 /dev/root rw\n"
    assert pf.preflight(host).reasons == ("unsupported_install_storage",)
    host = FixtureHost()
    host.stats[pf.chrome.LAUNCHER].st_mode = stat.S_IFREG | 0o644
    assert pf.preflight(host).reasons == ("tool_unavailable",)


@pytest.mark.parametrize("installation", ["clean", "installed_managed"])
def test_input_helper_requires_separate_dynamic_identity(installation):
    host = FixtureHost()
    host.files["/etc/group"] = "root:x:0:\n"
    with pytest.raises(pf.Rejected, match="maintenance_identity"):
        pf.service_check(host, None, installation)
    host.files["/etc/group"] += "input:x:101:\n"
    host.files["/etc/passwd"] += "psc-maintenance:x:105:105::/:/bin/bash\n"
    with pytest.raises(pf.Rejected, match="maintenance_identity"):
        pf.service_check(host, None, installation)


def test_masked_input_service_is_not_an_upgrade_prerequisite():
    host = FixtureHost()
    unit = pf.services.MAINTENANCE_UNITS[1]
    host.overrides[
        (
            "/usr/bin/systemctl",
            "show",
            unit,
            "--no-pager",
            "--all",
            "--property=LoadState,ActiveState,UnitFileState",
        )
    ] = (0, "LoadState=masked\nActiveState=inactive\nUnitFileState=masked\n")
    with pytest.raises(pf.Rejected, match="maintenance_service"):
        pf.service_check(host, None, "installed_managed")


def test_internal_preserved_mode_retains_platform_policy_and_cli_default():
    host = FixtureHost()
    host.files["/etc/passwd"] += (
        "postcardscene:x:100:100::/var/lib/postcardscene:/usr/sbin/nologin\n"
    )
    assert pf.preflight(host).reasons == ("existing_installation_unrecognized",)
    result = pf.preflight(host, installation="preserved")
    assert result.ok and result.plan.installation == "preserved"
    host.arch = "x86_64"
    assert not pf.preflight(host, installation="preserved").ok
    assert not pf.preflight(FixtureHost(), installation="adopt").ok


def test_preserved_prerequisites_allow_only_inactive_not_found_cached_units():
    host = FixtureHost()
    listing = (
        "/usr/bin/systemctl",
        "list-units",
        "--all",
        "--no-legend",
        "--plain",
        "--no-pager",
        "postcardscene*",
    )
    host.overrides[listing] = (
        0,
        "postcardscene-runtime.service not-found inactive dead\n",
    )
    assert pf.preflight(host, installation="preserved").ok
    assert not pf.preflight(host).ok
    host.overrides[listing] = (
        0,
        "postcardscene-foreign.service not-found inactive dead\n",
    )
    assert not pf.preflight(host, installation="preserved").ok


def test_empty_unit_file_listing_status_is_not_a_failed_inspection():
    host = FixtureHost()
    listing = (
        "/usr/bin/systemctl",
        "list-unit-files",
        "--all",
        "--no-legend",
        "--plain",
        "--no-pager",
        "postcardscene*",
    )
    host.overrides[listing] = (1, "")
    assert pf.preflight(host).ok
    assert pf.preflight(host, installation="preserved").ok
    host.overrides[listing] = (2, "")
    assert not pf.preflight(host, installation="preserved").ok
