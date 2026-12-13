"""Host-owned package and profile selection for the appliance controller."""

import os
import platform
import pwd
import stat
from pathlib import Path

from ._errors import ChromiumError, Failure
from ._launch import BrowserContext, ChromiumLaunchSpec, private_directory

HOME = Path("/home/postcardscene")
LAUNCHER = Path("/opt/google/chrome/google-chrome")


def managed_spec(context: BrowserContext, *, hdmi_card=None) -> ChromiumLaunchSpec:
    if not isinstance(context, BrowserContext):
        raise ChromiumError(Failure.INVALID_SPEC)
    profile = _managed_profile(context)
    return ChromiumLaunchSpec(
        (str(LAUNCHER),), profile, home=HOME, hdmi_card=hdmi_card, managed_cache=True
    )


def _managed_profile(context: BrowserContext) -> Path:
    try:
        if (
            platform.freedesktop_os_release()["ID"] != "ubuntu"
            or platform.machine() != "aarch64"
        ):
            raise ChromiumError(Failure.INVALID_SPEC)
        account = pwd.getpwnam("postcardscene")
        if (account.pw_uid, account.pw_dir) != (os.geteuid(), str(HOME)):
            raise ChromiumError(Failure.INVALID_SPEC)
        parent = HOME / "chrome"
        profile = parent / context.value
        metrics = profile / "profile/BrowserMetrics"
        for path in (HOME, parent, profile, metrics.parent, metrics):
            private_directory(path)
        if not os.statvfs(metrics).f_flag & os.ST_RDONLY:
            raise ChromiumError(Failure.INVALID_SPEC)
        executable = LAUNCHER.lstat()
        if (
            executable.st_uid != 0
            or not stat.S_ISREG(executable.st_mode)
            or executable.st_mode & 0o022
            or not os.access(LAUNCHER, os.X_OK)
        ):
            raise ChromiumError(Failure.INVALID_SPEC)
    except (OSError, KeyError, ValueError):
        raise ChromiumError(Failure.INVALID_SPEC) from None
    return profile
