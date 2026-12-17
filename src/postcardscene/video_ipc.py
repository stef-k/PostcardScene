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
            if monotonic() >= deadline:
                raise TimeoutError
            if flags:
                raise ValueError
            return data


def receive(source, policy, deadline, write, peer=None, stopping=lambda: False):
    def read(limit):
        return _receive(source, limit, deadline, peer, stopping)

    def closure():
        # Linux attaches credentials to every record, even an empty one.
        # With no ancillary buffer that sets MSG_CTRUNC. Only EOF has no flags.
        source.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        if read(1):
            raise ValueError

    def status_packet(packet):
        if len(packet) > 1024:
            raise ValueError
        status = decode_packet(packet)
        if type(status) is not dict:
            raise ValueError
        if set(status) == {"error"} and status["error"] in ERRORS:
            closure()
            raise Refused(status["error"])
        return status

    header = read(1024)
    status = status_packet(header)
    if set(status) != {"format", "size"}:
        raise ValueError
    format, size = status["format"], status["size"]
    policy.windows(format, size)
    if peer:
        write(header)
    for _, length in policy.packets(format, size):
        packet = read(max(length + 1, 1024))
        if not packet.startswith(b"\0"):
            status_packet(packet)
            raise ValueError
        if len(packet) != length + 1:
            raise ValueError
        write(packet if peer else packet[1:])
    terminal = read(1024)
    if terminal != b"done":
        status_packet(terminal)
        raise ValueError
    closure()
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
        try:
            return receive(client, policy, deadline, buffer.write)
        except ValueError:
            raise Refused("runtime") from None
