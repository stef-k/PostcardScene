"""Preserve the managed account home and publish fresh native Chrome profiles."""

import io
import os
import pwd
import stat
import tempfile
import zipfile
from pathlib import Path

import postcardscene_install_host as host
from postcardscene_install_services import InstallError

HOME = Path("/home/postcardscene")
RECORD = ".postcardscene-managed-home"
RECORD_BYTES = b"postcardscene Chromium home v1\n"
COMMON = Path("chrome")
CONTEXTS = ("trusted_image", "untrusted_web")
MARKER = ".postcardscene-chromium"


def uses_managed_home(wheel):
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        return "postcardscene/graphics/chromium/_managed.py" in archive.namelist()


def directories(root):
    yield root
    yield from profile_directories(root / COMMON)


def profile_directories(parent):
    yield parent
    for name in CONTEXTS:
        root = parent / name
        yield root
        yield root / "profile"
        yield root / "profile/BrowserMetrics"


def check_storage():
    import postcardscene_install_preflight as preflight

    preflight.storage_check(preflight.Host(), "preserved", roots=(str(HOME),))


def inspect(identities):
    """Distinguish old authority, a published transition, and completed authority."""
    runtime, _, shared, _ = identities
    account = pwd.getpwnam("postcardscene")
    if (account.pw_uid, account.pw_gid) != (runtime, shared):
        raise InstallError("managed_home_identity_changed")
    legacy = account.pw_dir == str(host.DATABASE.parent)
    if not legacy and account.pw_dir != str(HOME):
        raise InstallError("managed_home_identity_changed")
    check_storage()
    host.require_unmounted(HOME)
    if not os.path.lexists(HOME):
        return "legacy" if legacy else "missing"
    host.metadata(HOME, runtime, shared, 0o700, stat.S_ISDIR)
    record = HOME / RECORD
    host.metadata(record)
    if host.read_regular(record, 128) != RECORD_BYTES:
        raise InstallError("managed_home_authority_invalid")
    if os.path.lexists(HOME / COMMON):
        for path in profile_directories(HOME / COMMON):
            host.metadata(path, runtime, shared, 0o700, stat.S_ISDIR)
        for name in CONTEXTS:
            marker = HOME / COMMON / name / MARKER
            host.metadata(marker, runtime, shared, 0o600)
            if host.read_regular(marker, 32) != name.encode("ascii"):
                raise InstallError("managed_home_authority_invalid")
    return "published" if legacy else "ready"


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(identities, run, *, profiles_only=False):
    runtime, _, shared, _ = identities
    # Stage on the same filesystem under a private root-owned parent. The
    # runtime UID cannot substitute descendants while root prepares them.
    with tempfile.TemporaryDirectory(
        prefix=".postcardscene-home-", dir=HOME.parent
    ) as scratch:
        target = HOME / COMMON if profiles_only else HOME
        candidate = Path(scratch) / target.name
        profiles = candidate if profiles_only else candidate / COMMON
        paths = tuple(
            profile_directories(candidate) if profiles_only else directories(candidate)
        )
        for path in paths:
            path.mkdir(mode=0o700)
        if not profiles_only:
            host.write_new(candidate / RECORD, RECORD_BYTES)
        for name in CONTEXTS:
            marker = profiles / name / MARKER
            host.write_new(marker, name.encode("ascii"), mode=0o600, gid=shared)
            os.chown(marker, runtime, shared)
        for path in reversed(paths):
            os.chown(path, runtime, shared)
            path.chmod(0o700)
            _sync_directory(path)
        run(
            (
                "/usr/bin/mv",
                "--no-clobber",
                "--no-target-directory",
                str(candidate),
                str(target),
            )
        )
        if os.path.lexists(candidate):
            raise InstallError("managed_home_collision")


def provision(identities, run, *, fresh=False):
    """Caller owns clean provisioning or checked, quiescent lifecycle authority."""
    state = inspect(identities)
    if fresh != (state == "missing"):
        raise InstallError("managed_home_authority_invalid")
    if state in ("legacy", "missing"):
        _publish(identities, run)
    elif not os.path.lexists(HOME / COMMON):
        # A previous installation owns the home, not the new path. Publish only
        # the new sibling subtree and leave all existing account data untouched.
        _publish(identities, run, profiles_only=True)
        _sync_directory(HOME)
    if state != "ready":
        _sync_directory(HOME.parent)
    if state in ("legacy", "published"):
        # Do not use --move-home: the old home is still live durable DB state.
        run(("/usr/sbin/usermod", "--home", str(HOME), "postcardscene"))
    if inspect(identities) != "ready" or not os.path.lexists(HOME / COMMON):
        raise InstallError("managed_home_authority_invalid")
