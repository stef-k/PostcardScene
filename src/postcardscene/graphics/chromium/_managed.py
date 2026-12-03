"""Host-owned package and profile selection for the appliance controller."""

import os
import platform
import pwd
import stat
from pathlib import Path

from ._errors import ChromiumError, Failure
from ._launch import BrowserContext, ChromiumLaunchSpec, private_directory
from ._snap_scope import SNAP_LAUNCHER, SnapScope

HOME = Path("/home/postcardscene")
COMMON = Path("snap/chromium/common/postcardscene")


def retire_managed_browser():
    """Service boundary for stop/restart, even without browser configuration."""
    try:
        account = pwd.getpwnam("postcardscene")
    except KeyError:
        return
    if account.pw_uid == os.geteuid() != 0:
        SnapScope().recover()


def managed_spec(context: BrowserContext) -> ChromiumLaunchSpec:
    if not isinstance(context, BrowserContext):
        raise ChromiumError(Failure.INVALID_SPEC)
    try:
        account = pwd.getpwnam("postcardscene")
        if (account.pw_uid, account.pw_dir) != (os.geteuid(), str(HOME)):
            raise ChromiumError(Failure.INVALID_SPEC)
        parent = HOME / COMMON
        profile = parent / context.value
        for path in (profile, *(p for p in profile.parents if p.is_relative_to(HOME))):
            private_directory(path)
        distro = platform.freedesktop_os_release()["ID"]
        launcher = {
            "ubuntu": SNAP_LAUNCHER,
            "debian": "/usr/bin/chromium",
            "raspbian": "/usr/bin/chromium",
        }[distro]
        executable = Path(launcher).stat()
        if (
            executable.st_uid != 0
            or not stat.S_ISREG(executable.st_mode)
            or not os.access(launcher, os.X_OK)
        ):
            raise ChromiumError(Failure.INVALID_SPEC)
    except (OSError, KeyError, ValueError):
        raise ChromiumError(Failure.INVALID_SPEC) from None
    return ChromiumLaunchSpec((launcher,), profile, home=HOME)
