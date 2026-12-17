"""Validate the same finite response at both seqpacket receivers."""

import json
import select
import socket
from time import monotonic

from postcardscene import photo_client
from postcardscene.panel_client import decode_packet

ERRORS = (
    "limit",
    "absent",
    "unsupported",
    "storage",
    "timeout",
    "runtime",
    "memory",
    "changed",
    "busy",
)


class Refused(Exception):
    pass


def _receive(source, maximum, deadline, peer, stopping):
    while True:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        ready, _, _ = select.select(
            [source, peer] if peer else [source], [], [], min(remaining, 0.1)
        )
        if stopping() or peer in ready:
            raise ConnectionError
        if source in ready:
            data, _, flags, _ = source.recvmsg(maximum)
            if flags or monotonic() >= deadline:
                raise ValueError
            return data


def receive(source, policy, deadline, write, peer=None, stopping=lambda: False):
    def read(limit):
        return _receive(source, limit, deadline, peer, stopping)

    header = read(1024)
    status = decode_packet(header)
    if type(status) is not dict:
        raise ValueError
    if set(status) == {"error"} and status["error"] in ERRORS:
        if read(1):
            raise ValueError
        raise Refused(status["error"])
    if set(status) != {"format", "size"}:
        raise ValueError
    format, size = status["format"], status["size"]
    policy.windows(format, size)
    if peer:
        write(header)
    for _, length in policy.packets(format, size):
        data = read(length)
        if len(data) != length:
            raise ValueError
        write(data)
    terminal = read(1024)
    if read(1):
        raise ValueError
    if terminal != b"done":
        status = decode_packet(terminal)
        if (
            isinstance(status, dict)
            and set(status) == {"error"}
            and status["error"] in ERRORS
        ):
            raise Refused(status["error"])
        raise ValueError
    if peer:
        write(b"done")
    return format, size


def fetch(folder, policy, deadline, buffer):
    packet = json.dumps(
        dict(
            action="video",
            kind=folder.kind,
            path=folder.path,
            recursive=folder.recursive,
            policy=policy.identity,
        )
    ).encode()
    if len(packet) > photo_client.REQUEST_LIMIT:
        raise Refused("limit")
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.settimeout(photo_client._remaining(deadline))
        client.connect(photo_client.SOCKET_PATH)
        client.settimeout(min(0.25, photo_client._remaining(deadline)))
        client.sendall(packet)
        return receive(client, policy, deadline, buffer.write)
