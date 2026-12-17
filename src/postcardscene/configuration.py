"""Trusted operator Python configuration shared by control and runtime."""

import grp
import ipaddress
import os
import stat
from pathlib import Path
from uuid import UUID

from postcardscene.graphics.hdmi_audio import HDMI_CARDS
from postcardscene.graphics.output_probe import CONNECTOR
from postcardscene.persistence import DEFAULT_DATABASE_PATH
from postcardscene.power.cec import DEVICE

BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
ACTIVE_ENV = Path("/opt/postcardscene/venv")
VIDEO_SLICE = Path("/sys/fs/cgroup/system.slice/system-postcardscene.slice")
VIDEO_PLAYBACK_RESERVE = 512 << 20
MANAGED_CONFIG = Path("/etc/postcardscene/config.py")


def load_operator_config():
    """Execute the explicitly selected host file; missing/unreadable files fail."""
    if "POSTCARDSCENE_CONFIG" not in os.environ:
        return {}
    path = Path(os.environ["POSTCARDSCENE_CONFIG"])
    return _execute_config(path, path.read_bytes())


def _execute_config(path, source):
    namespace = {"__file__": str(path)}
    exec(compile(source, str(path), "exec"), namespace)
    return {key: value for key, value in namespace.items() if key.isupper()}


def _read_managed_file(path, limit, *, approval=False):
    # Pin every component so the bytes read are from the file we checked.
    directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:-1]:
            child = os.open(
                component,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=directory,
            )
            os.close(directory)
            directory = child
            _require_root_owned(os.fstat(directory))
        fd = os.open(
            path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            _require_root_owned(info)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Invalid managed runtime configuration file.")
            if approval and (
                stat.S_IMODE(info.st_mode) != 0o640
                or info.st_gid != grp.getgrnam("postcardscene").gr_gid
            ):
                raise ValueError("Invalid export approval.")
            source = stream.read(limit + 1)
        if len(source) > limit:
            raise ValueError("Managed runtime configuration is too large.")
    finally:
        os.close(directory)
    return source


def _require_root_owned(info):
    if info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError("Managed runtime configuration must be root-controlled.")


def _cec_enrolled_here(connector):
    # Restore copies config.py exactly, but this approval belongs to the target.
    approval = MANAGED_CONFIG.with_name("cec-playback")
    expected = (connector + "\n").encode("ascii")
    try:
        return _read_managed_file(approval, len(expected)) == expected
    except (OSError, ValueError):
        return False


def load_runtime_config():
    managed = os.environ.get("POSTCARDSCENE_MANAGED_RUNTIME") == "1" and os.environ.get(
        "POSTCARDSCENE_CONFIG"
    ) == str(MANAGED_CONFIG)
    config = (
        _execute_config(MANAGED_CONFIG, _read_managed_file(MANAGED_CONFIG, 65536))
        if managed
        else load_operator_config()
    )
    enabled = config.get("PANEL_POWER_RUNTIME_ENABLED", False)
    cec = config.get("CEC_DEVICE")
    ddc = config.get("DDC_DISPLAY")
    connector = config.get("DISPLAY_CONNECTOR")
    provision = config.get("CEC_PROVISION_PLAYBACK", False)
    audio_output = config.get("VIDEO_HDMI_OUTPUT")
    if type(enabled) is not bool:
        raise ValueError("Panel runtime enablement must be boolean.")
    if cec is not None and (type(cec) is not str or not DEVICE.fullmatch(cec)):
        raise ValueError("Invalid trusted CEC selector.")
    if ddc is not None and (type(ddc) is not int or not 1 <= ddc <= 9999):
        raise ValueError("Invalid trusted DDC selector.")
    if connector is not None and (
        type(connector) is not str or not CONNECTOR.fullmatch(connector)
    ):
        raise ValueError("Invalid trusted display connector.")
    if not enabled and any(value is not None for value in (cec, ddc)):
        raise ValueError("Panel selectors require explicit runtime enablement.")
    if type(provision) is not bool or (
        provision and not (managed and enabled and connector)
    ):
        raise ValueError("CEC provisioning requires managed panel and HDMI authority.")
    if audio_output is not None and (
        type(audio_output) is not str or audio_output not in HDMI_CARDS
    ):
        raise ValueError("Invalid trusted HDMI audio output.")
    approved = provision and _cec_enrolled_here(connector)
    # An archived managed selector is an assertion, not a legacy route.
    if provision and not approved:
        cec = None
    return {
        "VIDEO_TRANSPORT": video_transport(config) if managed else None,
        "PANEL_POWER_RUNTIME_ENABLED": enabled,
        "CEC_DEVICE": cec,
        "CEC_PROVISION_PLAYBACK": approved,
        "DDC_DISPLAY": ddc,
        "DISPLAY_CONNECTOR": connector,
        "VIDEO_HDMI_OUTPUT": audio_output,
        "DATABASE_PATH": config.get("DATABASE_PATH", DEFAULT_DATABASE_PATH),
        "MEDIA_ALLOWED_ROOTS": config.get("MEDIA_ALLOWED_ROOTS", ()),
        "PLAYBACK_LAUNCH": config.get(
            "PLAYBACK_LAUNCH", os.environ.get("POSTCARDSCENE_PLAYBACK_LAUNCH", False)
        ),
    }


def video_transport(config):
    """Match the actual startup mode to a single host enrollment class."""
    if os.environ.get("POSTCARDSCENE_CONFIG") != str(MANAGED_CONFIG):
        return None
    mode = config.get("WEB_TRANSPORT_MODE", "direct_http")
    host = config.get("WEB_BIND_HOST", "127.0.0.1")
    insecure = config.get("WEB_ALLOW_INSECURE_REMOTE_HTTP", False)
    hosts = config.get("TRUSTED_HOSTS")
    try:
        _read_managed_file(MANAGED_CONFIG, 65536)
        if mode == "direct_http":
            if ipaddress.ip_address(host).is_loopback:
                return "direct-loopback"
            if insecure is True:
                return "direct-plaintext-lan"
        if (
            mode == "reverse_proxy_https"
            and host == "127.0.0.1"
            and config.get("WEB_BIND_PORT", 8080) == 8080
            and insecure is False
            and isinstance(hosts, (tuple, list))
            and len(hosts) == 1
            and isinstance(hosts[0], str)
            and not hosts[0].startswith(".")
        ):
            return "https-caddy-v1"
    except (OSError, ValueError, TypeError):
        return None


def video_generation():
    """Identify the boot, accounting hierarchy and managed activation for enrollment."""
    try:
        ACTIVE_ENV.with_name("update-state.json").lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError("Update in progress.")
    boot = UUID(BOOT_ID.read_text().strip())
    # Activation replaces the symlink. Restore and rollback republish config,
    # even when restoring identical bytes and timestamps (except ctime).
    active = ACTIVE_ENV.lstat()
    config = MANAGED_CONFIG.lstat()
    if not stat.S_ISLNK(active.st_mode) or not stat.S_ISREG(config.st_mode):
        raise ValueError("Invalid managed activation.")
    return (
        f"{boot} {VIDEO_SLICE.stat().st_ino} "
        f"{active.st_ino}:{active.st_ctime_ns} {config.st_ino}:{config.st_ctime_ns}"
    )


def video_approved(transport):
    """Check transport consent for the isolated remote video trial only."""
    if transport not in ("direct-loopback", "direct-plaintext-lan", "https-caddy-v1"):
        return False
    try:
        approval = _read_managed_file(
            MANAGED_CONFIG.with_name("video-export"), 256, approval=True
        )
        return (
            approval
            == f"{transport} trial-remote-video {video_generation()}\n".encode()
        )
    except (OSError, KeyError, ValueError):
        return False
