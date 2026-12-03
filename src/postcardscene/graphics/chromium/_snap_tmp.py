"""Restart-surviving authority over a managed Snap launch and its singleton socket."""

import json
import os
import re
import shutil
import stat
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import NamedTemporaryFile, mkdtemp
from uuid import uuid4

from ._errors import ChromiumError, Failure
from ._launch import owned_file, private_directory
from ._snap_scope import SnapScope, identity

LAUNCHER = "/snap/bin/chromium"
TEMP_ENV = "POSTCARDSCENE_CHROMIUM_TMP"
SCOPE_ENV = "POSTCARDSCENE_CHROMIUM_SCOPE"
_SINGLETONS = ("SingletonSocket", "SingletonLock", "SingletonCookie")
_BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
_HOOK_PREFIX = b"""# PostcardScene managed Chromium temporary directory
if [ -n "${POSTCARDSCENE_CHROMIUM_TMP:-}" ]; then
    case "$POSTCARDSCENE_CHROMIUM_TMP" in
        "$SNAP_USER_COMMON"/pcs-*) ;;
        *) exit 1 ;;
    esac
    [ -d "$POSTCARDSCENE_CHROMIUM_TMP" ] && [ -w "$POSTCARDSCENE_CHROMIUM_TMP" ] || exit 1
    export TMPDIR="$POSTCARDSCENE_CHROMIUM_TMP"
"""
_OLD_HOOK = _HOOK_PREFIX + b"fi\n"
_HOOK = (
    _HOOK_PREFIX
    + b"""    if [ -n "${POSTCARDSCENE_CHROMIUM_SCOPE:-}" ]; then
        IFS= read -r pcs_cgroup < /proc/self/cgroup || exit 1
        [ "$pcs_cgroup" = "0::$POSTCARDSCENE_CHROMIUM_SCOPE" ] || exit 1
    else
        exit 1
    fi
fi
"""
)


def _install_hook(home):
    path = home / ".chromium-browser.init"
    try:
        previous = owned_file(path, len(_HOOK))
    except FileNotFoundError:
        previous = None
    if previous == _HOOK:
        return
    if previous not in (None, _OLD_HOOK):
        raise ChromiumError(Failure.INVALID_SPEC)
    with NamedTemporaryFile(dir=home, prefix=".pcs-init-", delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write(_HOOK)
            staged.close()
            if previous is None:
                os.link(temporary, path)
            else:
                temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _boot():
    return _BOOT_ID.read_text(encoding="ascii").strip()


def _id_pair(value):
    if (
        not isinstance(value, list)
        or len(value) != 2
        or not all(type(number) is int and number >= 0 for number in value)
    ):
        raise ValueError
    return tuple(value)


@dataclass(frozen=True)
class _LaunchRecord:
    boot: str
    generation: str
    temp: str
    directory_id: tuple[int, int]
    scope_id: tuple[int, int] | None = None

    @classmethod
    def load(cls, path):
        boot, generation, temp, directory_id, scope_id = json.loads(
            owned_file(path, 512)
        )
        if not (
            re.fullmatch(r"[0-9a-f-]{36}", boot)
            and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", generation)
            and re.fullmatch(r"pcs-[a-z0-9_]{8}", temp)
        ):
            raise ValueError
        return cls(
            boot,
            generation,
            temp,
            _id_pair(directory_id),
            None if scope_id is None else _id_pair(scope_id),
        )

    def write(self, staged):
        staged.write(
            json.dumps(
                [
                    self.boot,
                    self.generation,
                    self.temp,
                    self.directory_id,
                    self.scope_id,
                ]
            ).encode("ascii")
        )

    def publish(self, path):
        with NamedTemporaryFile(
            dir=path.parent, prefix=".launch-", delete=False
        ) as staged:
            temporary = Path(staged.name)
            try:
                self.write(staged)
                staged.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)


class SnapLaunchDirectory:
    """The profile lock serializes recovery and publication across owner processes."""

    def __init__(self, home, profile):
        self.home = home
        self.parent = home / "snap/chromium/common"
        self.journal = profile.root / ".snap-launch"
        self._staging = profile.root / ".snap-launch.pending"
        self._staging_fd = None
        self._pending_path = None
        self._pending_fd = None
        self._profile = profile.path
        self._socket_link = self._profile / _SINGLETONS[0]

    def prepare(self):
        try:
            private_directory(self.home)
            private_directory(self.parent)
            # Linux sockaddr_un needs a terminating NUL.
            longest = (
                self.parent
                / "pcs-XXXXXXXX/org.chromium.Chromium.XXXXXX/SingletonSocket"
            )
            if len(os.fsencode(longest)) >= 108:
                raise ChromiumError(Failure.INVALID_SPEC)
            _install_hook(self.home)
            boot = _boot()
            return self._prepare_record(boot, str(uuid4()))
        except OSError:
            raise ChromiumError(Failure.STARTUP_FAILED) from None

    def _prepare_record(self, boot, generation):
        # A fixed staging name fences a new owner if this process dies before
        # it can either publish the journal or verify allocation rollback.
        self._staging_fd = os.open(
            self._staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
        )
        with os.fdopen(self._staging_fd, "wb", closefd=False) as staged:
            self._pending_path = path = Path(mkdtemp(prefix="pcs-", dir=self.parent))
            # Keep the new inode pinned until publication or rollback. The
            # filesystem can otherwise reuse its identity after removal.
            self._pending_fd = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
            record = _LaunchRecord(
                boot, generation, path.name, identity(os.fstat(self._pending_fd))
            )
            record.write(staged)
        self._verify_path(self._staging, self._staging_fd)
        self._staging.replace(self.journal)
        try:
            self._close_staging()
        finally:
            self._close_pending()
        return record

    @staticmethod
    def _verify_path(path, fd):
        if fd is None or identity(path.lstat()) != identity(os.fstat(fd)):
            raise ChromiumError(Failure.CLEANUP_FAILED)

    def _close_pending(self):
        fd, self._pending_fd = self._pending_fd, None
        self._pending_path = None
        os.close(fd)

    def _close_staging(self):
        fd, self._staging_fd = self._staging_fd, None
        os.close(fd)

    def _rollback_allocation(self):
        if self._pending_path is not None:
            private_directory(self._pending_path)
            self._verify_path(self._pending_path, self._pending_fd)
            # Nothing has been launched. Only the exact empty directory may
            # be removed, and absence is not proof that it was not moved.
            self._pending_path.rmdir()
            self._close_pending()
        self._verify_path(self._staging, self._staging_fd)
        self._staging.unlink()
        self._close_staging()

    def authorize(self, scope, record, process, deadline):
        record = replace(record, scope_id=scope.capture(process, deadline))
        try:
            record.publish(self.journal)
        except OSError:
            raise ChromiumError(Failure.STARTUP_FAILED) from None
        deadline.check(Failure.STARTUP_FAILED)
        process.release_gate()

    def environment(self, record, scope):
        return {TEMP_ENV: str(self.parent / record.temp), SCOPE_ENV: scope.group}

    def _target(self):
        try:
            return self._socket_link.readlink()
        except FileNotFoundError:
            return None

    @staticmethod
    def _contains(path, target):
        return (
            target.parent.parent == path
            and target.parent.name != ".."
            and target.name == "SingletonSocket"
        )

    def verify_socket(self, record):
        """Corroborate the actual browser's singleton location at startup."""
        try:
            path = self.parent / record.temp
            private_directory(path)
            if identity(path.lstat()) != record.directory_id:
                raise ChromiumError(Failure.CLEANUP_FAILED)
            target = self._target()
            if target is not None and self._contains(path, target):
                private_directory(target.parent)
                info = target.lstat()
                if stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid():
                    return
        except (OSError, ChromiumError):
            pass
        raise ChromiumError(Failure.STARTUP_FAILED)

    def _remove_singletons(self, path):
        target = self._target()
        if target is not None and not self._contains(path, target):
            # A link is never authority to access a path outside the launch.
            raise ChromiumError(Failure.CLEANUP_FAILED)
        for name in _SINGLETONS:
            link = self._profile / name
            try:
                info = link.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
                raise ChromiumError(Failure.CLEANUP_FAILED)
            link.unlink()

    def _remove_temp(self, path, expected):
        try:
            private_directory(path)
            directory = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return
        try:
            if identity(os.fstat(directory)) != expected:
                raise ChromiumError(Failure.CLEANUP_FAILED)
            # Anchor recursive deletion to the recorded inode, not a second
            # pathname lookup that could enter a replacement directory.
            for name in os.listdir(directory):
                entry = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if stat.S_ISDIR(entry.st_mode):
                    shutil.rmtree(name, dir_fd=directory)
                else:
                    os.unlink(name, dir_fd=directory)
            if identity(path.lstat()) != expected:
                raise ChromiumError(Failure.CLEANUP_FAILED)
            path.rmdir()
        finally:
            os.close(directory)

    def retire(self):
        try:
            if self._staging_fd is not None:
                self._rollback_allocation()
            self._recover()
        except (OSError, ValueError, TypeError, ChromiumError):
            raise ChromiumError(Failure.CLEANUP_FAILED) from None

    def _recover(self):
        try:
            self._staging.lstat()
        except FileNotFoundError:
            pass
        else:
            # An interrupted publication is not authority to delete anything.
            raise ChromiumError(Failure.CLEANUP_FAILED)
        try:
            record = _LaunchRecord.load(self.journal)
        except FileNotFoundError:
            if any(os.path.lexists(self._profile / name) for name in _SINGLETONS):
                raise ChromiumError(Failure.CLEANUP_FAILED) from None
            return
        if record.scope_id is not None and record.boot == _boot():
            SnapScope(record.generation).retire(record.scope_id)
        path = self.parent / record.temp
        self._remove_temp(path, record.directory_id)
        self._remove_singletons(path)
        self.journal.unlink()
