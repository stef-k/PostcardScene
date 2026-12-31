"""One systemd-activated, read-only three-key login request on Linux seat0."""

import ctypes
import fcntl
import grp
import os
import pwd
import re
import select
import socket
import stat
import struct
from pathlib import Path
from time import CLOCK_MONOTONIC, monotonic_ns

SHIFTS = {42, 54}
F10 = 68
KEYS = SHIFTS | {F10}
SECOND = 10**9
EVENT = struct.Struct("@llHHi")
REQUEST = struct.Struct("!32sQ")


class Gesture:
    """Consume only filtered edges, requiring all keys up after every reset."""

    def __init__(self, held=()):
        self.down = set(held)
        self.last = 0
        self.reset()

    def reset(self):
        self.blocked = bool(self.down)
        self.deadline = None
        self.taps = 0

    def edge(self, key, value, stamp, now):
        if value == 2:
            return False
        duplicate = (key in self.down) == bool(value) or stamp < self.last
        self.last = max(self.last, stamp)
        if value:
            self.down.add(key)
        else:
            self.down.discard(key)
        if (
            self.blocked
            or duplicate
            or not 0 <= now - stamp <= 2 * SECOND
            or (self.deadline is not None and stamp > self.deadline)
        ):
            self.reset()
        elif key in SHIFTS and value and not self.taps:
            self.deadline = stamp + (3 if self.down == SHIFTS else 2) * SECOND
        elif key == F10 and SHIFTS <= self.down and self.taps < 2:
            if not value:
                self.taps += 1
                if self.taps == 2:
                    self.deadline = stamp + 2 * SECOND
        elif key in SHIFTS and not value and self.taps == 2:
            if not self.down:
                self.reset()
                return True
        else:
            self.reset()
        return False


def session_id(uid):
    def fields(path):
        return dict(
            line.split("=", 1)
            for line in Path(path).read_text().splitlines()
            if "=" in line
        )

    seat = fields("/run/systemd/seats/seat0")
    token = seat["ACTIVE"]
    if not re.fullmatch("[a-zA-Z0-9]+", token):
        raise ValueError
    session = fields("/run/systemd/sessions/" + token)
    expected = dict(
        UID=str(uid),
        ACTIVE="1",
        REMOTE="0",
        SEAT="seat0",
        TTY="tty1",
        SERVICE="postcardscene-graphics",
    )
    if not expected.items() <= session.items():
        raise ValueError
    return token


def keyboard(path):
    info = path.lstat()
    if not stat.S_ISCHR(info.st_mode) or os.major(info.st_rdev) != 13:
        return None
    sys = Path("/sys/class/input") / path.name
    device = (sys / "device").resolve(strict=True)
    if not str(device).startswith("/sys/devices/") or not any(
        re.fullmatch("usb[0-9]+", p) for p in device.parts
    ):
        return None
    if (device / "id/bustype").read_text().strip() != "0003":
        return None
    minor = os.minor(info.st_rdev)
    if (sys / "dev").read_text().strip() != f"13:{minor}":
        return None
    data = Path(f"/run/udev/data/c13:{minor}").read_text().splitlines()
    if "E:ID_INPUT_KEYBOARD=1" not in data or any(
        line.startswith("E:ID_SEAT=") and line != "E:ID_SEAT=seat0" for line in data
    ):
        return None
    # sysfs omits leading zeroes on each native word, including interior words.
    words = (device / "capabilities/key").read_text().split()
    bits = sum(
        int(word, 16) << (i * struct.calcsize("L") * 8)
        for i, word in enumerate(reversed(words))
    )
    if all(bits & (1 << key) for key in KEYS):
        return info.st_ino, info.st_rdev, device


class Keyboard:
    def __init__(self, path, identity):
        self.identity = identity
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            info = os.fstat(self.fd)
            if (info.st_ino, info.st_rdev) != identity[:2] or keyboard(
                path
            ) != identity:
                raise ValueError
            # EVIOCSCLOCKID and EVIOCSMASK. Admit only EV_KEY and three codes.
            fcntl.ioctl(self.fd, 0x400445A0, struct.pack("i", CLOCK_MONOTONIC))
            for kind, bits in ((0, 2), (1, sum(1 << key for key in KEYS))):
                mask = ctypes.create_string_buffer(bits.to_bytes(96, "little"), 96)
                fcntl.ioctl(
                    self.fd,
                    0x40104593,
                    struct.pack("IIQ", kind, 96, ctypes.addressof(mask)),
                )
            for _ in range(16):
                try:
                    os.read(self.fd, 64 * EVENT.size)
                except BlockingIOError:
                    break
            else:
                raise ValueError
            held = int.from_bytes(fcntl.ioctl(self.fd, 0x800C4518, bytes(12)), "little")
            self.gesture = Gesture(k for k in KEYS if held & (1 << k))
            self.armed = monotonic_ns()
        except BaseException:
            os.close(self.fd)
            raise

    def read(self):
        data = os.read(self.fd, 32 * EVENT.size)
        if not data:
            raise OSError
        for sec, usec, kind, code, value in EVENT.iter_unpack(data):
            if kind == 0 and code == 0:
                continue
            stamp = sec * SECOND + usec * 1000
            if kind != 1 or code not in KEYS or stamp < self.armed:
                raise ValueError
            if self.gesture.edge(code, value, stamp, monotonic_ns()):
                return stamp


def watch(peer, uid, seat):
    devices = {}
    previous = None
    try:
        while session_id(uid) == seat:
            for path in list(devices):
                if not path.exists() or keyboard(path) != devices[path].identity:
                    os.close(devices.pop(path).fd)
            for path in Path("/dev/input").glob("event[0-9]*"):
                if path not in devices and (identity := keyboard(path)):
                    devices[path] = Keyboard(path, identity)
            if bool(devices) != previous:
                previous = bool(devices)
                peer.sendall(b"armed" if devices else b"missing")
            ready, _, _ = select.select(
                [peer, *(k.fd for k in devices.values())], [], [], 0.4
            )
            if peer in ready:
                return None
            for path, device in devices.items():
                if device.fd in ready and (stamp := device.read()):
                    if keyboard(path) == device.identity and session_id(uid) == seat:
                        return stamp
                    return None
    finally:
        for device in devices.values():
            os.close(device.fd)


def main():
    # systemd assigns a transient UID and matching private GID. Refuse any
    # fallback to a privileged or shared account before opening input.
    uid = os.geteuid()
    group = grp.getgrnam("input").gr_gid
    if (
        not 61184 <= uid <= 65519
        or os.getegid() != uid
        or group in (0, uid)
        or set(os.getgroups()) - {uid} != {group}
    ):
        return
    with socket.socket(fileno=3) as listener:
        listener.settimeout(2)
        peer, _ = listener.accept()
        with peer:
            peer.settimeout(2)
            uid = pwd.getpwnam("postcardscene").pw_uid
            if (
                struct.unpack(
                    "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                )[1]
                != uid
            ):
                return
            seat = session_id(uid)
            nonce = peer.recv(128)
            if nonce[32:] != seat.encode():
                return
            stamp = watch(peer, uid, seat)
            if stamp:
                peer.sendall(REQUEST.pack(nonce[:32], stamp))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError):
        raise SystemExit(1) from None
