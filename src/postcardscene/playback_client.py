"""One private playback observation. No command parameters or media data."""

import re
import socket
import struct
from dataclasses import dataclass
from pathlib import Path
from time import monotonic_ns

SOCKET_PATH = Path("/run/postcardscene/playback.sock")
REQUEST = b"playback/2"
LIMIT = 128
TIMEOUT = 0.1
MAX_AGE_NS = 30_000_000_000
_CODES = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcd"
_PHOTOS = b"efghijklmnopqrstuvwxyz0123456789"
_REPLY = re.compile(
    rb"playback/2 ([1-9][0-9]{0,18}) "
    rb"(?:(playing|paused) ([0-9a-f]{64})(?: ([1-7]?[0-9a-f]{1,15}) ([%s]{1,4}|\+[%s]{1,4}))?|(idle|loading|setup|sleep|waiting|saver|paused_saver|unavailable))"
    % (_CODES, _CODES + _PHOTOS)
)


# One bounded byte per position. Enumeration order belongs to playback/2.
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

# Append without changing the existing playback/2 codes.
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

    @property
    def remaining_ms(self):
        if self.age_ns is not None:
            return (MAX_AGE_NS - self.age_ns) // 1_000_000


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
    timestamp, media, instance, occurrence, codes, other = match.groups()
    if occurrence and occurrence.startswith(b"0"):
        return Observation("missing")
    if codes and codes.startswith(b"+"):
        codes = codes[1:]
        if not any(c in _PHOTOS for c in codes):
            return Observation("missing")
    age = monotonic_ns() - int(timestamp)
    if not 0 <= age < MAX_AGE_NS:
        return Observation("stale")
    return Observation(
        (media or other).decode(),
        instance.decode() if instance else None,
        age,
        int(occurrence, 16) if occurrence else None,
        tuple(LAYERS[(_CODES + _PHOTOS).index(c)] for c in codes or b""),
    )
