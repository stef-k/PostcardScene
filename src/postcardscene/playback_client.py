"""One private playback observation. No command parameters or media data."""

import re
import socket
import struct
from dataclasses import dataclass
from pathlib import Path
from time import monotonic_ns

SOCKET_PATH = Path("/run/postcardscene/playback.sock")
REQUEST = b"playback/3"
LIMIT = 256
TIMEOUT = 0.1
MAX_AGE_NS = 30_000_000_000
_CODES = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcd"
_PHOTOS = b"efghijklmnopqrstuvwxyz0123456789"
_REPLY = re.compile(
    rb"playback/3 ([1-9][0-9]{0,18}) ([1-9][0-9]{0,18}) "
    rb"(-|presentation|screensaver|sleep) (-|presentation|screensaver|sleep) "
    rb"(starting|ready|degraded|stopping|stopped|error|waking|login|maintenance) "
    rb"(schedule|override|schedule_disabled|unavailable|cleanup_failed|configuration|expiry|panel|retirement) "
    rb"([01]) ([0-9]{1,3}) (unchecked|armed|missing|unavailable) (none|timeout|failed|launch|unavailable|readiness) "
    rb"(?:(playing|paused) ([0-9a-f]{64})(?: ([1-7]?[0-9a-f]{1,15}) ([%s]{1,4}|\+[%s]{1,4}))?|(idle|loading|setup|sleep|waiting|saver|paused_saver|unavailable))"
    % (_CODES, _CODES + _PHOTOS)
)


# One bounded byte per position. Enumeration order belongs to playback/3.
LAYERS = tuple(
    (kind, state)
    for kind in (
        "image",
        "portrait_image_pair",
        "photo_strip",
        "text_panel",
        "video",
        "weather",
    )
    for state in ("ready", "partial", "unavailable", "truncated", "covered")
)

# Append without changing the existing playback/3 codes.
PHOTO_QUALITY = tuple(
    source + suffix
    for source in ("fullsize", "original", "preview", "mixed")
    for suffix in ("", "_upscaled")
)
LAYERS += tuple(
    (kind, quality)
    for kind in ("image", "portrait_image_pair", "photo_strip")
    for quality in PHOTO_QUALITY
) + tuple(("photo_strip", "partial_" + quality) for quality in PHOTO_QUALITY)


def encode_layers(status):
    key = status.membership_id
    if not status.layers:
        return ""
    if not 1 <= len(status.layers) <= 4 or type(key) is not int or not 1 <= key < 2**63:
        raise ValueError("Invalid observed occurrence.")
    codes = bytes((_CODES + _PHOTOS)[LAYERS.index(entry)] for entry in status.layers)
    marker = "+" if any(c in _PHOTOS for c in codes) else ""
    return f" {key:x} {marker}{codes.decode('ascii')}"


@dataclass(frozen=True)
class Observation:
    code: str
    instance: str | None = None
    age_ns: int | None = None
    membership: int | None = None
    layers: tuple = ()
    desired: str | None = None
    applied: str | None = None
    phase: str = "starting"
    reason: str = "unavailable"
    paused: bool = False
    maintenance_seconds: int = 0
    recovery: str = "unchecked"
    maintenance_failure: str = "none"

    @property
    def remaining_ms(self):
        if self.age_ns is not None:
            return (MAX_AGE_NS - self.age_ns) // 1_000_000


def _coherent(phase, desired, applied, seconds, code, paused):
    if phase in (b"waking", b"login", b"maintenance"):
        return (
            0 < seconds <= 900
            and desired == b"sleep"
            and applied == b"-"
            and code == (b"waiting" if phase == b"waking" else b"setup")
        )
    if seconds:
        return False
    if phase != b"ready":
        return code == b"waiting" or (
            phase == b"starting" and desired == applied == b"-"
        )
    if desired != applied or desired == b"-":
        return False
    if desired == b"sleep":
        return code == b"sleep"
    if code in (b"sleep", b"waiting"):
        return False
    if desired == b"screensaver":
        return code in (b"saver", b"paused_saver", b"setup", b"loading", b"unavailable")
    if code in (b"playing", b"paused"):
        return (code == b"paused") == (paused == b"1")
    return True


def read_status():
    """Return a fresh sample or an explicit absence, never a cached success."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as peer:
            peer.settimeout(TIMEOUT)
            peer.connect(str(SOCKET_PATH))
            _, uid, _ = struct.unpack(
                "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            )
            if not uid or uid != SOCKET_PATH.parent.lstat().st_uid:
                return Observation("missing")
            peer.sendall(REQUEST)
            packet = peer.recv(LIMIT + 1)
    except OSError:
        return Observation("missing")
    match = _REPLY.fullmatch(packet)
    if not match:
        return Observation("missing")
    (
        timestamp,
        worker,
        desired,
        applied,
        phase,
        reason,
        paused,
        seconds,
        recovery,
        maintenance_failure,
        media,
        instance,
        occurrence,
        codes,
        other,
    ) = match.groups()
    if not _coherent(phase, desired, applied, int(seconds), media or other, paused):
        return Observation("missing")
    if occurrence and occurrence.startswith(b"0"):
        return Observation("missing")
    if codes and codes.startswith(b"+"):
        codes = codes[1:]
        if not any(c in _PHOTOS for c in codes):
            return Observation("missing")
    now = monotonic_ns()
    age = max(now - int(timestamp), now - int(worker))
    if now < max(int(timestamp), int(worker)) or not 0 <= age < MAX_AGE_NS:
        return Observation("stale")
    return Observation(
        (media or other).decode(),
        instance.decode() if instance else None,
        age,
        int(occurrence, 16) if occurrence else None,
        tuple(LAYERS[(_CODES + _PHOTOS).index(c)] for c in codes or b""),
        desired.decode() if desired != b"-" else None,
        applied.decode() if applied != b"-" else None,
        phase.decode(),
        reason.decode(),
        paused == b"1",
        int(seconds),
        recovery.decode(),
        maintenance_failure.decode(),
    )
