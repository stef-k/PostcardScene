"""Host-owned package and profile selection for the appliance controller."""

import os
import platform
import pwd
import stat
from pathlib import Path

from ._errors import ChromiumError, Failure
from ._launch import BrowserContext, ChromiumLaunchSpec, private_directory

HOME = Path("/home/postcardscene")
COMMON = Path("snap/chromium/common/postcardscene")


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
            "ubuntu": "/snap/bin/chromium",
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
    # Snap's /tmp is in a separate mount namespace. Use the existing short,
    # private parent in SNAP_USER_COMMON for the launch-owned socket directory.
    return ChromiumLaunchSpec((launcher,), profile, home=HOME, temp_root=parent)
