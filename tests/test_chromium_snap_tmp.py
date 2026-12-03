"""The Snap package resets TMPDIR before sourcing the account init hook."""

import os
import shlex
import sys
import time
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from postcardscene.graphics import chromium
from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumError,
    ChromiumLaunchSpec,
    Failure,
)


@pytest.fixture
def snap_launch(monkeypatch):
    with TemporaryDirectory(prefix="pcs-test-", dir="/tmp") as name:
        home = Path(name)
        common = home / "snap/chromium/common"
        profile = common / "trusted_image"
        profile.mkdir(mode=0o700, parents=True)
        common.chmod(0o700)
        snap_tmp = home / "isolated-tmp"
        snap_tmp.mkdir(mode=0o700)
        launcher = home / "chromium"
        monkeypatch.setattr(chromium, "SNAP_LAUNCHER", str(launcher))
        session = SimpleNamespace(
            inspect=lambda: SimpleNamespace(available=True),
            client_environment=lambda: {"WAYLAND_DISPLAY": "wayland-0"},
        )
        controller = ChromiumController(
            session,
            BrowserContext.TRUSTED_IMAGE,
            ChromiumLaunchSpec((str(launcher),), profile, home=home),
        )
        socket_link = profile / "profile/SingletonSocket"
        worker = home / "socket-worker.py"
        worker.write_text(
            "import os, signal, socket, sys, tempfile, time\n"
            "from pathlib import Path\n"
            "assert '--mute-audio' in sys.argv\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "address = Path(tempfile.mkdtemp(prefix='org.chromium.Chromium.')) / 'SingletonSocket'\n"
            "listener = socket.socket(socket.AF_UNIX)\n"
            "listener.bind(str(address))\n"
            f"os.symlink(address, {str(socket_link)!r})\n"
            "time.sleep(30)\n"
        )

        def launch(*, source_hook):
            launcher.write_text(
                "#!/bin/sh\n"
                f"export TMPDIR={shlex.quote(str(snap_tmp))}\n"
                f"export SNAP_USER_COMMON={shlex.quote(str(common))}\n"
                + ('. "$HOME/.chromium-browser.init"\n' if source_hook else "")
                + f'exec {shlex.quote(sys.executable)} {shlex.quote(str(worker))} "$@"\n'
            )
            launcher.chmod(0o700)

        def connect(_profile, _process, deadline):
            while not socket_link.exists():
                time.sleep(min(deadline.check(Failure.CDP_STARTUP), 0.01))
            deadline.check(Failure.CDP_STARTUP)
            return object()

        monkeypatch.setattr(chromium._cdp, "connect_browser", connect)
        monkeypatch.setattr(
            chromium._cdp,
            "PageControl",
            lambda *a: SimpleNamespace(
                attach=lambda *a: None,
                navigate=lambda *a: None,
                close=lambda: None,
            ),
        )
        try:
            yield controller, home, snap_tmp, socket_link, launch
        finally:
            with suppress(ChromiumError):
                controller.stop()


@pytest.mark.parametrize("cancel", [False, True])
def test_snap_reset_hook_keeps_even_forced_exit_socket_removable(snap_launch, cancel):
    controller, _, snap_tmp, link, launch = snap_launch
    launch(source_hook=True)
    if cancel:
        with pytest.raises(ChromiumError, match="cancelled") as caught:
            controller.ensure_started(cancelled=link.exists, timeout_seconds=3)
        assert not caught.value.cleanup_failed
    else:
        controller.ensure_started(timeout_seconds=3)
        assert link.exists()
        controller.stop()
    assert not link.exists()
    retired = link.readlink().parent.parent
    assert not retired.exists()
    assert not tuple(snap_tmp.iterdir())
    assert controller._process is controller._temp is None


def test_snap_package_ignoring_hook_cannot_claim_clean_retirement(snap_launch):
    controller, _, snap_tmp, link, launch = snap_launch
    launch(source_hook=False)
    with pytest.raises(ChromiumError, match="startup_failed") as caught:
        controller.ensure_started(timeout_seconds=3)
    assert caught.value.cleanup_failed
    assert controller._process is None and controller._temp is not None
    assert link.readlink().is_relative_to(snap_tmp) and link.exists()
    with pytest.raises(ChromiumError, match="cleanup_failed"):
        controller.stop()


def test_snap_never_adopts_an_existing_init_hook(snap_launch):
    controller, home, _, _, launch = snap_launch
    launch(source_hook=True)
    hook = home / ".chromium-browser.init"
    hook.write_text("exit 123\n")
    os.chmod(hook, 0o600)
    with pytest.raises(ChromiumError, match="invalid_spec"):
        controller.ensure_started(timeout_seconds=3)
    assert controller._process is controller._temp is None
    assert hook.read_text() == "exit 123\n"
