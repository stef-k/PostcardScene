"""Linux appliance-session capability, independent of Flask and content policy."""

import os
import socket
import stat
import struct
import time
from dataclasses import dataclass
from pathlib import Path

CONTROL_DIRECTORY = Path("/run/postcardscene-wayland")
USER_RUNTIME_ROOT = Path("/run/user")
WAYLAND_DISPLAY = "wayland-0"
COMPOSITOR_RECORD = "compositor.pid"


@dataclass(frozen=True)
class SessionStatus:
    available: bool
    compositor_state: str
    runtime_directory_valid: bool
    reason: str

    def public_diagnostics(self) -> dict[str, str | bool]:
        """Only fixed vocabulary; never serialize the process environment."""
        return {
            "backend": "wayland/labwc",
            "available": self.available,
            "compositor_state": self.compositor_state,
            "runtime_directory_valid": self.runtime_directory_valid,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class WaylandSession:
    """One private local runtime directory, provisioned by systemd.

    The caller runs as the non-root graphical user. Ancestors are trusted host
    authority. A probe is a point-in-time capability check, not output/panel health.
    """

    runtime_directory: Path = CONTROL_DIRECTORY
    control_directory: Path | None = None

    @classmethod
    def managed(cls):
        """Use the dedicated UID's PAM runtime, never the caller's environment."""
        return cls(USER_RUNTIME_ROOT / str(os.geteuid()), CONTROL_DIRECTORY)

    def __post_init__(self):
        path = Path(self.runtime_directory)
        if not path.is_absolute() or ".." in path.parts or "\0" in str(path):
            raise ValueError("An absolute local runtime directory is required.")
        if len(os.fsencode(path / WAYLAND_DISPLAY)) >= 108:
            raise ValueError("Wayland socket path is too long.")
        object.__setattr__(self, "runtime_directory", path)
        if self.control_directory is None:
            object.__setattr__(self, "control_directory", path)

    @property
    def socket_path(self) -> Path:
        return self.runtime_directory / WAYLAND_DISPLAY

    def validate_directory(self) -> None:
        self._validate_private_directory(self.runtime_directory)

    def validate_control_directory(self) -> None:
        self._validate_private_directory(self.control_directory)

    def record_compositor(self, pid: int) -> None:
        """Publish the exec-only launcher's PID for this service generation."""
        self.validate_control_directory()
        fd = os.open(
            self.control_directory / COMPOSITOR_RECORD,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
        )
        with os.fdopen(fd, "wb") as stream:
            stream.write(f"{pid}\n".encode("ascii"))

    def _recorded_pid(self) -> int:
        self.validate_control_directory()
        fd = os.open(
            self.control_directory / COMPOSITOR_RECORD,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
        )
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
                or not 1 < info.st_size <= 11
            ):
                raise ValueError("Invalid compositor record.")
            data = stream.read(12)
        if not data.endswith(b"\n") or not data[:-1].isdigit():
            raise ValueError("Invalid compositor record.")
        pid = int(data)
        if not 0 < pid < 2**31:
            raise ValueError("Invalid compositor record.")
        return pid

    @staticmethod
    def _validate_private_directory(path: Path) -> None:
        info = path.lstat()
        if (
            os.geteuid() == 0
            or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700
            or path.resolve() != path
        ):
            raise ValueError(
                "Runtime directory requires non-root ownership and mode 0700."
            )

    def client_environment(self) -> dict[str, str]:
        """Explicit graphics variables to compose with a client's own allowlist.

        Consumers must omit DISPLAY/WAYLAND_SOCKET and select native Wayland in
        their engine arguments; this mapping is not the parent's full environment.
        """
        self.validate_directory()
        return {
            "XDG_RUNTIME_DIR": str(self.runtime_directory),
            "WAYLAND_DISPLAY": WAYLAND_DISPLAY,
            "XDG_SESSION_TYPE": "wayland",
            "XDG_CURRENT_DESKTOP": "labwc",
            "GDK_BACKEND": "wayland",
            "QT_QPA_PLATFORM": "wayland",
        }

    def inspect(self, *, compositor_pid: int | None = None) -> SessionStatus:
        """Bounded responsiveness and peer identity check (at most 250 ms I/O).

        Managed clients pin the peer to the graphics service's exec-only PID.
        An explicit MainPID must agree with the recorded owner, when present.
        """
        if compositor_pid is not None and (
            type(compositor_pid) is not int or compositor_pid <= 0
        ):
            raise ValueError("Compositor PID must be a positive integer.")
        try:
            self.validate_directory()
        except (OSError, ValueError):
            return SessionStatus(False, "unknown", False, "invalid_runtime_directory")
        if self.runtime_directory != self.control_directory:
            try:
                claimed_pid = self._recorded_pid()
            except (OSError, ValueError):
                return SessionStatus(False, "unavailable", True, "compositor_unclaimed")
            if compositor_pid not in (None, claimed_pid):
                return SessionStatus(False, "unavailable", True, "unexpected_peer")
            compositor_pid = claimed_pid
        if compositor_pid is not None:
            try:
                os.kill(compositor_pid, 0)
            except ProcessLookupError:
                return SessionStatus(False, "stopped", True, "compositor_exited")
            except PermissionError:
                return SessionStatus(False, "unknown", True, "compositor_inaccessible")
        try:
            info = self.socket_path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid():
                return SessionStatus(False, "unknown", True, "invalid_socket")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                deadline = time.monotonic() + 0.25
                connection.settimeout(0.25)
                connection.connect(str(self.socket_path))
                pid, uid, _ = struct.unpack(
                    "3i",
                    connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12),
                )
                if uid != os.geteuid() or (
                    compositor_pid is not None and pid != compositor_pid
                ):
                    return SessionStatus(False, "unknown", True, "unexpected_peer")
                _sync(connection, deadline)
        except (OSError, ValueError):
            return SessionStatus(False, "unavailable", True, "wayland_unresponsive")
        return SessionStatus(True, "running", True, "ready")


def _sync(connection: socket.socket, deadline: float) -> None:
    """Core wl_display.sync only: no registry, output or renderer protocol.

    Native-endian uint32 wire messages: display object 1, sync opcode 0,
    new callback object 2. Its first event must be callback.done (opcode 0).
    See the Wayland core protocol and wire-format specification.
    """
    connection.sendall(struct.pack("=III", 1, 12 << 16, 2))
    reply = bytearray()
    while len(reply) < 12:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        connection.settimeout(remaining)
        chunk = connection.recv(12 - len(reply))
        if not chunk:
            raise ValueError("Wayland closed before sync completion.")
        reply.extend(chunk)
    object_id, header, _ = struct.unpack("=III", reply)
    if object_id != 2 or header != 12 << 16:
        raise ValueError("Wayland did not complete sync.")
