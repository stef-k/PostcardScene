"""Use the packaged Chromium init hook after snap-confine resets TMPDIR."""

import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile

from ._errors import ChromiumError, Failure
from ._launch import LaunchDirectory, owned_file, private_directory

LAUNCHER = "/snap/bin/chromium"
TEMP_ENV = "POSTCARDSCENE_CHROMIUM_TMP"
_HOOK = b"""# PostcardScene managed Chromium temporary directory
if [ -n "${POSTCARDSCENE_CHROMIUM_TMP:-}" ]; then
    case "$POSTCARDSCENE_CHROMIUM_TMP" in
        "$SNAP_USER_COMMON"/pcs-*) ;;
        *) exit 1 ;;
    esac
    [ -d "$POSTCARDSCENE_CHROMIUM_TMP" ] && [ -w "$POSTCARDSCENE_CHROMIUM_TMP" ] || exit 1
    export TMPDIR="$POSTCARDSCENE_CHROMIUM_TMP"
fi
"""


def _install_hook(home):
    path = home / ".chromium-browser.init"
    if not os.path.lexists(path):
        # Publish complete bytes without taking over a pre-existing user hook.
        with NamedTemporaryFile(dir=home, prefix=".pcs-init-") as staged:
            staged.write(_HOOK)
            staged.flush()
            try:
                os.link(staged.name, path)
            except FileExistsError:
                pass
    if owned_file(path, len(_HOOK)) != _HOOK:
        raise ChromiumError(Failure.INVALID_SPEC)


class SnapLaunchDirectory(LaunchDirectory):
    def __init__(self, home, profile):
        parent = home / "snap/chromium/common"
        self._socket_link = profile.path / "SingletonSocket"
        self._escaped = False
        try:
            private_directory(home)
            private_directory(parent)
            # Linux sockaddr_un needs a terminating NUL. Keep the parent above
            # the longer appliance/profile paths used by Chromium.
            longest = (
                parent / "pcs-XXXXXXXX/org.chromium.Chromium.XXXXXX/SingletonSocket"
            )
            if len(os.fsencode(longest)) >= 108:
                raise ChromiumError(Failure.INVALID_SPEC)
            self._previous = self._target()
            _install_hook(home)
        except OSError:
            raise ChromiumError(Failure.INVALID_SPEC) from None
        super().__init__(parent)

    def environment(self):
        # TMPDIR itself cannot cross snap-confine.
        return {TEMP_ENV: str(self.path)}

    def _target(self):
        try:
            return Path(self._socket_link.readlink())
        except FileNotFoundError:
            return None

    def _contains(self, target):
        return (
            target is not None
            and target.parent.parent == self.path
            and target.name == "SingletonSocket"
        )

    def verify_socket(self):
        """Corroborate the actual browser's singleton location at startup."""
        try:
            target = self._target()
            if not self._contains(target):
                self._escaped = True
            else:
                private_directory(target.parent)
                info = target.lstat()
                if stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid():
                    return
        except (OSError, ChromiumError):
            self._escaped = True
        raise ChromiumError(Failure.STARTUP_FAILED)

    def retire(self):
        try:
            target = self._target()
            # A pre-existing link is not authority over a previous launch.
            if target not in (None, self._previous) and not self._contains(target):
                self._escaped = True
        except OSError:
            self._escaped = True
        super().retire()
        if self._escaped:
            raise ChromiumError(Failure.CLEANUP_FAILED)
