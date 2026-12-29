"""Low-space maintenance for the two managed Chromium contexts."""

import logging
import os
import stat
import time
from collections import deque
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from threading import Thread

from postcardscene.graphics.chromium import ChromiumError, _launch
from postcardscene.resource_health import INSTALLED_ROOTS, inspect_resource

DURABLE = dict(INSTALLED_ROOTS)["durable_state"]
_LOG = logging.getLogger("postcardscene.runtime.lifecycle")
_DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


class _Limit(Exception):
    pass


@dataclass
class Pass:
    deadline: float
    examined: int = 0
    removed: int = 0
    blocked: bool = False
    limited: bool = False

    def check(self, stop, browser):
        if stop.is_set() or time.monotonic() >= self.deadline:
            raise _Limit
        if browser.cache_busy:
            raise OSError


def _mount(fd):
    # st_dev alone cannot detect a bind of another directory on the same volume.
    with open(f"/proc/self/fdinfo/{fd}", "rb") as info:
        for line in info:
            if line.startswith(b"mnt_id:") and line[7:].strip().isdigit():
                return int(line[7:])
    raise OSError


def _validate(fd, mode, mount):
    info = os.fstat(fd)
    if (
        info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != mode
        or _mount(fd) != mount
    ):
        raise OSError
    return info


class _Changed(Exception):
    """The open branch no longer belongs to the installed cache tree."""


@dataclass
class _Directory:
    fd: int
    root: int
    chain: tuple = ()

    def verify(self, mount, check):
        # The marker excludes cooperating writers through unlink. A descriptor
        # alone would follow a directory renamed out of the allowlist.
        try:
            check()
            with _cache_root() as (parent, current), ExitStack() as stack:
                if current != mount or not os.path.samestat(
                    os.fstat(parent.fd), os.fstat(self.root)
                ):
                    raise _Changed
                for name, pinned in self.chain:
                    parent = stack.enter_context(
                        _directory(parent, name, mount, check, os.fstat(pinned))
                    )
        except (OSError, ChromiumError):
            raise _Changed from None


@contextmanager
def _directory(parent, name, mount, check, expected=None):
    check()
    if expected is None:
        expected = os.stat(name, dir_fd=parent.fd, follow_symlinks=False)
        check()
    fd = os.open(name, _DIRECTORY, dir_fd=parent.fd)
    try:
        check()
        if not os.path.samestat(expected, _validate(fd, 0o700, mount)):
            raise OSError
        yield _Directory(fd, parent.root, (*parent.chain, (name, fd)))
    finally:
        os.close(fd)


def _unlink(parent, entry, mount, check):
    name = entry.name
    # O_PATH inspects even special entries without opening them for I/O.
    fd = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent.fd)
    try:
        check()
        info = _validate(fd, 0o600, mount)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_ino != entry.inode()
        ):
            raise OSError
        parent.verify(mount, check)
        check()
        current = os.stat(name, dir_fd=parent.fd, follow_symlinks=False)
        if (
            not os.path.samestat(info, current)
            or current.st_nlink != 1
            or current.st_mode != info.st_mode
            or current.st_uid != info.st_uid
        ):
            raise OSError
        check()
        os.unlink(name, dir_fd=parent.fd)
    finally:
        os.close(fd)


class _Tree:
    """Keep only one scandir cursor per level. Reopen authority on every pass."""

    def __init__(self, browser, profile, name):
        self.profile = profile
        self.browser = browser
        self.name = name
        self.stack = []

    def close(self):
        while self.stack:
            self.stack.pop()[2].close()

    def scan(self, root, mount, work, stop):
        def check():
            work.check(stop, self.browser)

        check()
        with self.browser.inactive_cache():
            check()
            with (
                _directory(root, "chromium", mount, check) as parent,
                _directory(parent, self.browser.context.value, mount, check) as context,
                _directory(context, self.profile, mount, check) as profile,
            ):
                try:
                    self._walk(profile, self.name, 0, mount, work, check)
                except (OSError, _Changed):
                    self.close()
                    raise

    def _walk(self, parent, name, depth, mount, work, check, expected=None):
        check()
        with _directory(parent, name, mount, check, expected) as directory:
            fd = directory.fd
            identity = os.fstat(fd)
            if depth == len(self.stack):
                self.stack.append((name, identity, os.scandir(fd)))
            _, previous, entries = self.stack[depth]
            if not os.path.samestat(previous, identity):
                raise OSError
            # Resume the interrupted child before advancing its parent.
            if depth + 1 < len(self.stack):
                self._walk(
                    directory, self.stack[depth + 1][0], depth + 1, mount, work, check
                )
            while True:
                check()
                if work.examined >= 1024 or work.removed >= 512:
                    raise _Limit
                entry = next(entries, None)
                if entry is None:
                    self.stack.pop()[2].close()
                    return
                work.examined += 1
                try:
                    check()
                    info = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                    if info.st_ino != entry.inode():
                        raise OSError
                    check()
                    if stat.S_ISDIR(info.st_mode):
                        if depth >= 7:
                            raise OSError
                        self._walk(
                            directory, entry.name, depth + 1, mount, work, check, info
                        )
                    else:
                        _unlink(directory, entry, mount, check)
                        work.removed += 1
                except OSError:
                    work.blocked = True
                    while len(self.stack) > depth + 1:
                        self.stack.pop()[2].close()


@contextmanager
def _cache_root():
    path = _launch.CACHE_ROOT
    _launch.private_directory(path)
    parent = os.open(path.parent, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        root = os.open(path.name, _DIRECTORY, dir_fd=parent)
        try:
            mount = _mount(root)
            info = _validate(root, 0o700, mount)
            # A separate cache filesystem is valid. A same-device bind over
            # the installation root is not the provisioned directory.
            if info.st_dev == os.fstat(parent).st_dev and mount != _mount(parent):
                raise OSError
            yield _Directory(root, root), mount
        finally:
            os.close(root)
    finally:
        os.close(parent)


def _health(directory):
    root = directory.fd
    cache = inspect_resource("cache", root)
    try:
        durable = os.open(DURABLE, _DIRECTORY)
        try:
            state = inspect_resource("durable_state", durable)
            shared = os.fstat(durable).st_dev == os.fstat(root).st_dev
        finally:
            os.close(durable)
    except OSError:
        state = inspect_resource("durable_state", DURABLE)
        shared = False
    low = ("warning", "critical")
    return (
        cache.state,
        state.state,
        cache.state in low or (shared and state.state in low),
    )


class CacheCleanup:
    """One managed RuntimeHost worker. Retirement never waits for maintenance."""

    def __init__(self, browsers, stop):
        self.browsers = browsers
        self.stop = stop
        self.trees = deque(
            _Tree(browser, profile, name)
            for name in ("Cache", "Code Cache")
            for browser in browsers
            for profile in _launch.cache_profiles(browser.context)
        )
        self.thread = Thread(target=self._run, name="chrome-cache", daemon=True)

    def start(self):
        self.thread.start()

    def join(self):
        self.thread.join(timeout=1)
        if self.thread.is_alive():
            _LOG.warning("Chrome cache cleanup shutdown pending.")

    def _run(self):
        due = allowed = 0
        previous = None
        try:
            while not self.stop.is_set():
                now = time.monotonic()
                retired = tuple(b.retirements for b in self.browsers)
                if now >= allowed and (now >= due or retired != previous):
                    previous = retired
                    due = now + 60
                    if self.check() is not None:
                        allowed = time.monotonic() + 60
                self.stop.wait(1)
        finally:
            for tree in self.trees:
                tree.close()

    def check(self):
        """Check pinned storage and report only measured states and safe counts."""
        work = Pass(time.monotonic() + 0.1)
        try:
            with _cache_root() as (root, mount):
                if not _health(root)[2]:
                    return None
                self._reclaim(root, mount, work)
                cache, durable, low = _health(root)
        except (OSError, ChromiumError):
            _LOG.warning("Chrome cache cleanup blocked. Storage authority unavailable.")
            work.blocked = True
            return work
        _LOG.log(
            logging.WARNING if low or work.blocked else logging.INFO,
            "Chrome cache examined=%d removed=%d blocked=%s limited=%s cache=%s durable_state=%s",
            work.examined,
            work.removed,
            work.blocked,
            work.limited,
            cache,
            durable,
        )
        return work

    def _reclaim(self, root, mount, work):
        for _ in range(len(self.trees)):
            tree = self.trees[0]
            self.trees.rotate(-1)
            try:
                tree.scan(root, mount, work, self.stop)
            except _Limit:
                work.limited = True
                break
            except (OSError, ChromiumError, _Changed):
                work.blocked = True
