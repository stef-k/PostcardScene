"""One authenticated packet per local operation. Token bytes follow the JSON header."""

import json
import pwd
import socket
import struct
import time
from pathlib import Path

from .records import Fault
from .response import unique

PATH = Path("/run/postcardscene/connections.sock")
LIMIT = 16384
FIELDS = {
    "preview": {
        "draft",
        "version",
        "scene",
        "position",
        "cell",
        "owner",
        "instance",
        "revision",
        "login",
    },
    "chunk": {"owner", "handle", "offset"},
    "show": {"action", "owner", "handle", "digest", "show", "login"},
    "browse": {
        "instance",
        "revision",
        "owner",
        "view",
        "album",
        "direction",
        "session",
    },
    "poll": {"handle", "owner"},
    "cancel": {"handle", "owner"},
    "observations": {"bindings"},
    "status": {"instance", "revision"},
    "retry": {"instance", "revision"},
    "test": {"instance", "revision", "config", "owner"},
    "immich": {"instance", "revision", "config", "owner"},
}


def peer(sock, name):
    _, uid, _ = struct.unpack(
        "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    )
    return uid == pwd.getpwnam(name).pw_uid


def unpack(packet):
    if len(packet) > LIMIT:
        raise ValueError
    head, sep, token = packet.partition(b"\n")
    message = json.loads(head, object_pairs_hook=unique)
    if (
        not sep
        or type(message) is not dict
        or type(message.get("v")) is not int
        or type(message.get("length")) is not int
        or message.pop("v") != 1
        or message.pop("length") != len(token)
    ):
        raise ValueError
    op = message.pop("op")
    if set(message) != FIELDS[op] or (token and op not in ("test", "immich")):
        raise ValueError
    if any(type(value) is not str for key, value in message.items() if key != "config"):
        raise ValueError
    return op, message, token


def call(op, token=b"", **fields):
    end = time.monotonic() + 0.5
    packet = (
        json.dumps(
            dict(v=1, op=op, length=len(token), **fields),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        + b"\n"
        + token
    )
    if len(packet) > LIMIT:
        raise Fault("configuration")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
            client.settimeout(0.5)
            client.connect(str(PATH))
            if not peer(client, "postcardscene"):
                raise Fault("offline")
            client.settimeout(max(0, end - time.monotonic()))
            client.sendall(packet)
            client.settimeout(max(0, end - time.monotonic()))
            result = {}
            for _ in range(4 if op == "observations" else 1):
                client.settimeout(max(0, end - time.monotonic()))
                data = client.recv(LIMIT + 1)
                if len(data) > LIMIT:
                    raise ValueError
                part = json.loads(data)
                result.update(part)
                if (
                    op != "observations"
                    or "error" in result
                    or len(result) == len(json.loads(fields["bindings"]))
                ):
                    break
            else:
                raise ValueError
    except (OSError, ValueError, KeyError):
        raise Fault("offline") from None
    if "error" in result:
        raise Fault(result["error"])
    return result
