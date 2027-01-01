"""One authority syntax for enrollment, host grants and outbound requests."""

import re
import socket
from dataclasses import dataclass
from ipaddress import IPv4Address, ip_address, ip_network

import dns.resolver
import psutil

KIND = "project_issues"
PRIVATE = tuple(
    map(ip_network, "10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 fd00::/8".split())
)
# IANA special purpose allocations, including globally reachable exceptions.
SPECIAL = (
    tuple(
        map(
            ip_network,
            """0.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16
192.0.0.0/24 192.0.2.0/24 192.31.196.0/24 192.52.193.0/24 192.88.99.0/24
192.175.48.0/24 198.18.0.0/15 198.51.100.0/24 203.0.113.0/24 224.0.0.0/3
2001::/23 2001:db8::/32 2002::/16 2620:4f:8000::/48 3fff::/20""".split(),
        )
    )
    + PRIVATE
)


class Refused(ValueError):
    """No connection may be opened."""


@dataclass(frozen=True)
class Origin:
    host: str
    port: int

    @property
    def authority(self):
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"

    @property
    def url(self):
        return "https://" + self.authority


def origin(value):
    match = re.fullmatch(
        r"https://(\[[0-9A-Fa-f:.]+\]|[a-zA-Z0-9.-]{1,253})(?::([0-9]{1,5}))?/?", value
    )
    if not match:
        raise Refused
    host, port = match.groups()
    if host.startswith("["):
        address = ip_address(host[1:-1])
        if address.version != 6:
            raise Refused
        host = str(address)
    elif not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{1,63}", host.lower()
    ):
        host = str(IPv4Address(host))
    if not 1 <= int(port or 443) <= 65535:
        raise Refused
    return Origin(host.lower(), int(port or 443))


def grants(data):
    lines = data.decode("ascii").split("\n")
    if lines.pop() or len(lines) > 32 or len(set(lines)) != len(lines):
        raise Refused
    result = {}
    for line in lines:
        kind, url, address = line.split(" ")
        target = origin(url)
        ip = ip_address(address)
        if (
            kind not in (KIND, "immich", "feed", "mapped_json")
            or target.url != url
            or str(ip) != address
            or "%" in address
            or not any(ip in net for net in PRIVATE)
        ):
            raise Refused
        result.setdefault(url if kind == KIND else kind + " " + url, []).append(address)
    return {key: sorted(values) for key, values in result.items()}


def answers(host):
    try:
        return {ip_address(host)}
    except ValueError:
        pass
    resolver = dns.resolver.Resolver()
    return {
        ip_address(record.address)
        for family in ("A", "AAAA")
        for record in resolver.resolve(
            host + ".", family, raise_on_no_answer=False, search=False
        )
    }


def destination(target, approved):
    addresses = answers(target.host)
    local = {
        ip_address(entry.address.split("%")[0])
        for entries in psutil.net_if_addrs().values()
        for entry in entries
        if entry.family in (socket.AF_INET, socket.AF_INET6)
    }
    if not addresses or not local or local & addresses:
        raise Refused
    for ip in addresses:
        if approved:
            if str(ip) not in approved or not any(ip in net for net in PRIVATE):
                raise Refused
        elif (
            target.port != 443
            or any(ip in net for net in SPECIAL)
            or (ip.version == 6 and ip not in ip_network("2000::/3"))
        ):
            raise Refused
    return min(addresses, key=lambda ip: (ip.version, int(ip)))
