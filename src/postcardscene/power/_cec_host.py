"""Private bounded-child entry point for managed Linux CEC access."""

import errno
import os
import pwd
import re
import stat
import sys
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from fcntl import ioctl
from pathlib import Path
from struct import Struct

from postcardscene.graphics.output_probe import CONNECTOR

from ._cec_managed import MESSAGES, tv_args
from ._command import TOOLS
from ._types import Kind

DRM = Path("/sys/class/drm")
CEC = (Path("/sys/class/cec"), Path("/sys/bus/cec/devices"))
DEV = Path("/dev")
NODE = re.compile(r"cec(?:0|[1-9][0-9]{0,3})")

# linux/cec.h and the Linux asm-generic ioctl encoding (including arm64).
CAP_LOG_ADDRS = 0x02
CAP_TRANSMIT = 0x04
CAP_CONNECTOR_INFO = 0x100
DRM_CONNECTOR = 1
PLAYBACK_ROLE = 3
S_MODE = 0x40046109
CEC_MODE_EXCL_INITIATOR = 0x02
CEC_MODE_EXCL_FOLLOWER = 0x20
CLAIM_MODE = Struct("=I").pack(CEC_MODE_EXCL_INITIATOR | CEC_MODE_EXCL_FOLLOWER)
_CAPS = Struct("=64xIII")
_CONNECTOR = Struct("=III56x")
_PHYS = Struct("=H")
_LOG = Struct("=4sHBBII15s4s4s4s48sx")
_PLAYBACK = _LOG.pack(
    b"\xff" * 4,
    0,
    5,
    1,
    0xFFFFFFFF,
    0,
    b"PostcardScene",
    b"\x04",
    b"\x03",
    b"",
    b"",
)


class Unavailable(Exception):
    pass


def _read(fd, number, layout):
    direction = 0xC0000000 if number == 0 else 0x80000000
    request = direction | 0x6100 | layout.size << 16 | number
    return layout.unpack(ioctl(fd, request, bytes(layout.size)))


def _drm_identity(connector):
    matches = [
        (path, match[1])
        for path in DRM.iterdir()
        if (match := re.fullmatch(r"card([0-9]+)-" + connector, path.name))
    ]
    if len(matches) != 1:
        raise Unavailable("ambiguous" if matches else "unavailable")
    path, card = matches[0]
    return int(card), int((path / "connector_id").read_text())


def _adapters():
    nodes = {}
    for root in CEC:
        try:
            paths = tuple(root.iterdir())
        except FileNotFoundError:
            continue
        for path in paths:
            if NODE.fullmatch(path.name):
                dev = (path / "dev").read_text().strip()
                # The same adapter may be visible through bus and class.
                if nodes.setdefault(path.name, dev) != dev:
                    raise Unavailable("ambiguous")
    return nodes


def _open_node(stack, name, dev):
    fd = os.open(DEV / name, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    if (
        not stat.S_ISCHR(info.st_mode)
        or info.st_uid != 0
        or dev != f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
    ):
        raise Unavailable("unavailable")
    return fd


@dataclass(frozen=True)
class Adapter:
    fd: int
    name: str
    identity: tuple[int, int]
    capabilities: int
    slots: int
    physical: int
    address: int | None
    unclaimed: bool
    pending: bool
    playback: bool

    @property
    def stamp(self):
        card, connector = self.identity
        return f"{self.name}:{card}:{connector}:{self.physical}:{self.address}"


def _inspect(fd, name, identity):
    slots, capabilities, _ = _read(fd, 0, _CAPS)
    if not capabilities & CAP_CONNECTOR_INFO or _read(fd, 10, _CONNECTOR) != (
        DRM_CONNECTOR,
        *identity,
    ):
        return None
    (physical,) = _read(fd, 1, _PHYS)
    addresses, mask, _, count, _, flags, _, _, roles, _, _ = _read(fd, 3, _LOG)
    first = addresses[0]
    address = first if count == 1 and 1 <= first <= 14 and mask == 1 << first else None
    return Adapter(
        fd,
        name,
        identity,
        capabilities,
        slots,
        physical,
        address,
        unclaimed=count == mask == 0,
        pending=count == 1 and mask == 0 and roles[0] == PLAYBACK_ROLE and flags == 0,
        playback=roles[0] == PLAYBACK_ROLE and flags == 0,
    )


@contextmanager
def _route(connector, selector):
    identity, nodes = _drm_identity(connector), _adapters()
    with ExitStack() as stack:
        matches = []
        for name, dev in nodes.items():
            fd = _open_node(stack, name, dev)
            # Count matches before considering eligibility, including Tx support.
            if candidate := _inspect(fd, name, identity):
                matches.append(candidate)
        if len(matches) != 1:
            raise Unavailable("ambiguous" if matches else "unavailable")
        match = matches[0]
        if (
            selector not in {"-", f"/dev/{match.name}"}
            or _drm_identity(connector) != identity
            or _adapters() != nodes
        ):
            raise Unavailable("unavailable")
        match = _inspect(match.fd, match.name, identity)
        if (
            match is None
            or not match.capabilities & CAP_TRANSMIT
            or match.physical == 0xFFFF
            or not re.fullmatch(r"[1-9a-f]+0*", f"{match.physical:04x}")
        ):
            raise Unavailable("unavailable")
        yield match


def _maintain(adapter, connector, selector, action):
    if adapter.address is not None:
        return "ready"
    if not (
        action == "claim"
        and adapter.unclaimed
        and adapter.capabilities & CAP_LOG_ADDRS
        and adapter.slots >= 1
    ):
        return "unavailable"
    # Either exclusive owner can set logical addresses. Reserve both modes
    # atomically before the final check. Closing this handle releases both.
    ioctl(adapter.fd, S_MODE, CLAIM_MODE)
    try:
        with _route(connector, selector) as fresh:
            if (fresh.name, fresh.identity) != (adapter.name, adapter.identity):
                return "unavailable"
    except Unavailable:
        return "unavailable"
    if _inspect(adapter.fd, adapter.name, adapter.identity) != adapter:
        return "unavailable"
    # Never clear a role, supply a logical address, or set a physical address.
    # O_NONBLOCK leaves CEC address allocation to the kernel.
    ioctl(adapter.fd, 0xC0006104 | _LOG.size << 16, _PLAYBACK)
    with _route(connector, selector) as fresh:
        if (fresh.name, fresh.identity, fresh.physical) == (
            adapter.name,
            adapter.identity,
            adapter.physical,
        ) and fresh.playback:
            if fresh.address is not None:
                return "ready"
            if fresh.pending:
                return "pending"
    return "unavailable"


def _dispatch(connector, selector, action, stamp):
    with _route(connector, selector) as adapter:
        if action in {"check", "claim"}:
            return _maintain(adapter, connector, selector, action)
        if adapter.address is None:
            return "pending" if adapter.pending else "unavailable"
        args = []
        if action == "info":
            print("route " + adapter.stamp, flush=True)
        elif stamp == adapter.stamp and action in MESSAGES:
            args = [*tv_args(adapter.address), *MESSAGES[action]]
        else:
            return "unavailable"
        # The kernel does not recycle a CEC minor while this file is open.
        # Hold it through exec and let cec-ctl reopen this exact device inode.
        os.set_inheritable(adapter.fd, True)
        tool = TOOLS[Kind.CEC]
        os.execv(tool, [tool, "--device", f"/proc/self/fd/{adapter.fd}", *args])


def main():
    connector, selector, action, stamp = sys.argv[1:]
    uid = os.geteuid()
    try:
        runtime_uid = pwd.getpwnam("postcardscene").pw_uid
    except KeyError:
        return 2
    if not uid or uid != runtime_uid or not CONNECTOR.fullmatch(connector):
        return 2
    try:
        result = _dispatch(connector, selector, action, stamp)
    except Unavailable as error:
        result = str(error)
    except OSError as error:
        result = (
            "tool_missing"
            if error.filename == TOOLS[Kind.CEC] and error.errno == errno.ENOENT
            else "unavailable"
        )
    except ValueError:
        result = "unavailable"
    print("managed-cec " + result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
