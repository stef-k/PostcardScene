"""Provision and recognize only the fixed managed Chromium home."""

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
COMMON = Path("snap/chromium/common/postcardscene")
CONTEXTS = ("trusted_image", "untrusted_web")


def uses_managed_home(wheel):
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        return "postcardscene/graphics/chromium/_managed.py" in archive.namelist()


def directories(root):
    yield root
    yield from (root / part for part in reversed(COMMON.parents) if part.parts)
    yield root / COMMON
    yield from (root / COMMON / name for name in CONTEXTS)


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
    for path in directories(HOME):
        host.metadata(path, runtime, shared, 0o700, stat.S_ISDIR)
    record = HOME / RECORD
    host.metadata(record)
    if host.read_regular(record, 128) != RECORD_BYTES:
        raise InstallError("managed_home_authority_invalid")
    return "published" if legacy else "ready"


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(identities, run):
    runtime, _, shared, _ = identities
    # Stage on the same filesystem under a private root-owned parent. The
    # runtime UID cannot substitute descendants while root prepares them.
    with tempfile.TemporaryDirectory(
        prefix=".postcardscene-home-", dir=HOME.parent
    ) as scratch:
        candidate = Path(scratch) / HOME.name
        paths = tuple(directories(candidate))
        for path in paths:
            path.mkdir(mode=0o700)
        host.write_new(candidate / RECORD, RECORD_BYTES)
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
                str(HOME),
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
    if state != "ready":
        _sync_directory(HOME.parent)
    if state in ("legacy", "published"):
        # Do not use --move-home: the old home is still live durable DB state.
        run(("/usr/sbin/usermod", "--home", str(HOME), "postcardscene"))
    if inspect(identities) != "ready":
        raise InstallError("managed_home_authority_invalid")
