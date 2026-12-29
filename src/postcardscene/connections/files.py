"""Installed provider file authority shared by the two service identities."""

import grp
import os
import pwd
import stat
from pathlib import Path

from .destination import grants

ROOT = Path("/etc/postcardscene")
KEY = ROOT / "provider.key"
GRANTS = ROOT / "provider-origins"


def authority():
    group = grp.getgrnam("postcardscene")
    members = set(group.gr_mem) | {
        u.pw_name for u in pwd.getpwall() if u.pw_gid == group.gr_gid
    }
    accounts = [pwd.getpwnam(name) for name in ("postcardscene", "postcardscene-web")]
    if (
        len({a.pw_uid for a in accounts}) != 2
        or group.gr_gid == 0
        or any(not a.pw_uid or a.pw_gid != group.gr_gid for a in accounts)
    ):
        raise ValueError
    if members != {"postcardscene", "postcardscene-web"}:
        raise ValueError
    for parent in ROOT.parents:
        info = parent.lstat()
        if info.st_uid or not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
            raise ValueError
    fd = os.open(ROOT, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        check(fd, group.gr_gid, stat.S_IFDIR | 0o750)
    finally:
        os.close(fd)
    return group.gr_gid


def check(fd, gid, mode):
    info = os.fstat(fd)
    if (
        info.st_uid
        or info.st_gid != gid
        or info.st_mode != mode
        or (stat.S_ISREG(mode) and info.st_nlink != 1)
        or any(name.startswith("system.posix_acl") for name in os.listxattr(fd))
    ):
        raise ValueError


def read(path, limit):
    gid = authority()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        check(fd, gid, stat.S_IFREG | 0o640)
        data = os.read(fd, limit + 1)
        if len(data) > limit or len(data) != os.fstat(fd).st_size:
            raise ValueError
        return data
    finally:
        os.close(fd)


def key():
    value = read(KEY, 32)
    if len(value) != 32:
        raise ValueError
    return value


def approvals():
    try:
        return grants(read(GRANTS, 16384))
    except FileNotFoundError:
        return {}


def available():
    try:
        return approvals()
    except (OSError, ValueError, KeyError):
        return {}
