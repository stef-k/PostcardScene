"""Trusted operator Python configuration shared by control and runtime."""

import os
import stat
from pathlib import Path

from postcardscene.graphics.hdmi_audio import HDMI_CARDS
from postcardscene.graphics.output_probe import CONNECTOR
from postcardscene.persistence import DEFAULT_DATABASE_PATH
from postcardscene.power.cec import DEVICE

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


def _read_managed_file(path, limit):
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
    # Only public serving authority crosses to the display owner. Never pass
    # Flask configuration, session secrets or unvalidated browser destinations.
    serving = (
        "WEB_TRANSPORT_MODE",
        "WEB_BIND_HOST",
        "WEB_BIND_PORT",
        "WEB_ALLOW_INSECURE_REMOTE_HTTP",
        "TRUSTED_HOSTS",
        "WEB_LOCAL_ORIGIN",
    )
    return {
        **{key: config[key] for key in serving if enabled and key in config},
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
