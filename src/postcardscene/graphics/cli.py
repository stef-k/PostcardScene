"""Exec-only labwc launch and bounded systemd readiness; no restart supervisor."""

import argparse
import errno
import fcntl
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path
from xml.etree import ElementTree

from postcardscene.graphics import WaylandSession, local_input

ASSETS = Path(__file__).parent


def _validate_socket_slot(session: WaylandSession) -> None:
    """Allow libwayland to reclaim its own abandoned slot after a crash."""
    path = session.socket_path
    lock = path.with_suffix(".lock")
    entries = set(session.runtime_directory.glob("wayland-*"))
    if not entries:
        return
    if lock not in entries or entries - {path, lock}:
        raise ValueError("Unexpected Wayland socket state.")
    fd = os.open(lock, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
        ):
            raise ValueError("Unexpected Wayland lock.")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path in entries:
            _require_stale_socket(path)
    finally:
        os.close(fd)


def _require_stale_socket(path: Path) -> None:
    info = path.lstat()
    if (
        not stat.S_ISSOCK(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ValueError("Unexpected Wayland socket.")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(0.1)
        try:
            peer.connect(str(path))
        except OSError as error:
            if error.errno == errno.ECONNREFUSED:
                return
            raise
    raise ValueError("Wayland socket is already listening.")


def setup_directory(session, labwc):
    """Prepare bindings before exec for this compositor generation only."""
    base = ASSETS / "labwc"
    emitter = local_input.EMITTER
    if not emitter.is_file() or not os.access(emitter, os.X_OK):
        return base
    try:
        result = subprocess.run(
            [labwc, "--version"],
            capture_output=True,
            timeout=2,
            check=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        if result.stdout.split()[:2] != [b"labwc", b"0.9.3"]:
            return base
        target = session.control_directory / "setup"
        config = ElementTree.parse(base / "rc.xml")
        config.getroot().remove(config.find("keyboard"))
        config.getroot().append(local_input.setup_keyboard(emitter))
        target.mkdir(mode=0o700)
        for name in ("autostart", "environment", "menu.xml", "shutdown"):
            shutil.copyfile(base / name, target / name)
        config.write(target / "rc.xml")
        return target
    except (OSError, subprocess.SubprocessError, ValueError, ElementTree.ParseError):
        print("Local setup bindings unavailable.", file=sys.stderr)
        return base


def launch(session: WaylandSession) -> None:
    session.validate_directory()
    _validate_socket_slot(session)
    environment = session.client_environment()
    environment.pop("WAYLAND_DISPLAY")  # Never nest inside an existing compositor.
    environment.update(
        PATH="/usr/bin:/bin",
        HOME=str(session.runtime_directory),
        XDG_CONFIG_HOME=str(ASSETS),
        XDG_CONFIG_DIRS=str(ASSETS),
        WLR_BACKENDS="drm,libinput",
        WLR_XWAYLAND="/usr/bin/false",
        XKB_DEFAULT_OPTIONS="srvrkeys:none",
    )
    # Only seat provisioning is inherited. No desktop hooks, tokens, DISPLAY,
    # loader overrides, or session-bus activation environment are propagated.
    seat_backend = os.environ.get("LIBSEAT_BACKEND", "logind")
    if seat_backend not in ("logind", "seatd"):
        raise ValueError("Unsupported seat backend.")
    environment["LIBSEAT_BACKEND"] = seat_backend
    for key in ("XDG_SESSION_ID", "XDG_SEAT", "XDG_VTNR"):
        if key in os.environ:
            environment[key] = os.environ[key]
    directory = ASSETS / "labwc"
    if session.runtime_directory != session.control_directory:
        session.record_compositor(os.getpid())
        directory = setup_directory(session, "/usr/bin/labwc")
    os.execve("/usr/bin/labwc", ["labwc", "-C", str(directory)], environment)


def wait_ready(session: WaylandSession, compositor_pid: int) -> int:
    deadline = time.monotonic() + 10
    while True:
        status = session.inspect(compositor_pid=compositor_pid)
        if status.available:
            return 0
        if (
            not status.runtime_directory_valid
            or status.reason in ("compositor_exited", "unexpected_peer")
            or time.monotonic() >= deadline
        ):
            print(json.dumps(status.public_diagnostics()), file=sys.stderr)
            return 1
        time.sleep(0.1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("launch", "wait", "status"))
    parser.add_argument("--pid", type=int)
    args = parser.parse_args()
    if args.action == "wait" and args.pid is None:
        parser.error("wait requires --pid from the compositor service MainPID")
    try:
        session = WaylandSession.managed()
        if args.action == "launch":
            if os.environ.get("XDG_RUNTIME_DIR") != str(session.runtime_directory):
                raise ValueError("Expected the dedicated PAM runtime directory.")
            launch(session)
        elif args.action == "wait":
            return wait_ready(session, args.pid)
        else:
            status = session.inspect(compositor_pid=args.pid)
            print(json.dumps(status.public_diagnostics()))
            return 0 if status.available else 1
    except (OSError, ValueError):
        print("Graphical session operation failed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
