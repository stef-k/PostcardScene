"""Run socket cases in a disposable Linux network namespace with local routes."""

import os
import socket
import ssl
import subprocess
import threading
import time

import pytest

from postcardscene.connections import destination, fetch
from postcardscene.connections.response import issue


def test_closed_enrollment_and_schema():
    for value in (
        "http://test.org",
        "https://user@test.org",
        "https://0x7f.1",
        "https://test.org?",
        "https://test.org:",
        "https://test.org/path",
        "https://[fe80::1%1]",
    ):
        with pytest.raises(ValueError):
            destination.origin(value)
    for value in (
        b'[{"iid":true}]',
        b'[{"iid":1,"iid":2}]',
        b'[{"iid":1,"x":1e999}]',
        b"[] []",
        b'[{"iid":0}]',
    ):
        with pytest.raises(ValueError):
            issue(value)
    assert issue(b"[]") is None
    assert issue(b'[{"iid":42,"title":"ignored"}]') == 42


@pytest.mark.skipif(
    os.getenv("PSC_ISOLATED_TLS") != "1", reason="requires isolated local routes"
)
@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111", "10.1.1.1"])
def test_pinned_request(tmp_path, monkeypatch, address):
    cert, key = tmp_path / "cert", tmp_path / "key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-x509",
            "-days",
            "1",
            "-subj",
            "/CN=git.example",
            "-addext",
            "subjectAltName=DNS:git.example,DNS:api.open-meteo.com,DNS:geocoding-api.open-meteo.com,DNS:api.pirateweather.net",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    names = []
    context.set_servername_callback(lambda sock, name, ctx: names.append(name))
    private = address.startswith("10.")
    port = 8443 if private else 443
    ip = destination.ip_address(address)
    monkeypatch.setattr(fetch, "CA", str(cert))
    replies = iter([{ip}, {destination.ip_address("127.0.0.1")}])
    monkeypatch.setattr(destination, "answers", lambda name: next(replies))
    seen = []
    with socket.create_server(
        ("::" if ip.version == 6 else address, port),
        family=socket.AF_INET6 if ip.version == 6 else socket.AF_INET,
    ) as server:
        server.settimeout(4)

        content = b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 12\r\n\r\n[{"iid":42}]'

        def record():
            with context.wrap_socket(server.accept()[0], server_side=True) as conn:
                seen.append(conn.recv(4096))
                conn.sendall(content)

        thread = threading.Thread(target=record)
        thread.start()
        args = (
            {"origin": f"https://git.example:{port}", "project": 9},
            [address] if private else [],
            b"synthetic",
            time.monotonic() + 10,
        )
        assert fetch.fetch(*args) == dict(reason="ok", iid=42)
        thread.join()
        assert fetch.fetch(*args) == dict(reason="destination")
        assert names == ["git.example"]
        if address == "8.8.8.8":
            monkeypatch.setattr(destination, "answers", lambda name: {ip})
            for location in ("https://git.example/next", "https://elsewhere.example"):
                content = f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 3000000\r\n\r\n".encode()
                thread = threading.Thread(target=record)
                thread.start()
                assert fetch.fetch(*args) == dict(reason="redirect")
                thread.join()
            assert len(seen) == 3
            # The same pinned TLS connection policy applies to all Weather operations.
            from test_weather import CONFIG

            from postcardscene.connections import weather

            for member in weather.HOSTS:
                config = CONFIG | dict(operation=member, query="Berlin")
                thread = threading.Thread(target=record)
                thread.start()
                assert fetch.fetch(config, *args[1:]) == dict(reason="redirect")
                thread.join()
                assert names[-1] == weather.HOSTS[member]
                assert (b"apikey: synthetic\r\n" in seen[-1]) == (
                    member == weather.PIRATE
                )
                assert (
                    b"PRIVATE-TOKEN" not in seen[-1]
                    and b"synthetic" not in seen[-1].splitlines()[0]
                )
                monkeypatch.setattr(
                    destination,
                    "answers",
                    lambda name: {destination.ip_address("127.0.0.1")},
                )
                assert fetch.fetch(config, *args[1:]) == dict(reason="destination")
                monkeypatch.setattr(destination, "answers", lambda name: {ip})

            # Exercise the actual verified transport for both Test and ordinary refresh.
            from test_data_panels import FIELD, JSON

            config = dict(
                JSON,
                origin="https://git.example:443",
                path="/rates?base=EUR",
                auth="token",
                fields=[dict(FIELD, path="/rate", parents="o", type="number")],
            )
            for inspect in (True, False):
                for literal in (b"3.75", b"123456"):
                    body = b'{"rate":' + literal + b"}"
                    content = (
                        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                        + str(len(body)).encode()
                        + b"\r\n\r\n"
                        + body
                    )
                    thread = threading.Thread(target=record)
                    thread.start()
                    reply = fetch.fetch(
                        dict(config, inspect=inspect),
                        [],
                        b"123456",
                        time.monotonic() + 10,
                    )
                    thread.join()
                    assert seen[-1].startswith(b"GET /rates?base=EUR HTTP/1.1")
                    assert b"X-Api-Key: 123456\r\n" in seen[-1]
                    if literal == b"123456":
                        assert reply == dict(reason="invalid")
                    else:
                        assert "3.75" in str(reply["content"])

            def reject():
                try:
                    with context.wrap_socket(
                        server.accept()[0], server_side=True
                    ) as conn:
                        assert not conn.recv(4096)
                except ssl.SSLError:
                    pass

            for host in ("wrong.example", "git.example"):
                if host == "git.example":
                    monkeypatch.setattr(
                        fetch, "CA", "/etc/ssl/certs/ca-certificates.crt"
                    )
                thread = threading.Thread(target=reject)
                thread.start()
                assert fetch.fetch(
                    dict(origin=f"https://{host}", project=9), *args[1:]
                ) == dict(reason="tls")
                thread.join()
    assert seen[0].startswith(
        b"GET /api/v4/projects/9/issues?state=opened&order_by=created_at&sort=desc&per_page=1 HTTP/1.1"
    )
    assert b"PRIVATE-TOKEN: synthetic\r\n" in seen[0]
    assert (
        b"Host: git.example:8443\r\n" if private else b"Host: git.example\r\n"
    ) in seen[0]


def test_address_gate(monkeypatch):
    from types import SimpleNamespace

    interface = SimpleNamespace(family=socket.AF_INET, address="10.1.1.3")
    monkeypatch.setattr(
        destination.psutil, "net_if_addrs", lambda: {"test": [interface]}
    )
    allowed = "project_issues https://git.example:8443 10.1.1.1\n"
    target = destination.origin("https://git.example:8443")
    grant = destination.grants(allowed.encode())[target.url]
    with pytest.raises(ValueError):
        destination.grants((allowed * 2).encode())
    for answers in (
        ["8.8.8.8", "169.254.169.254"],
        ["::ffff:8.8.8.8"],
        ["10.1.1.2"],
        ["127.0.0.1"],
        ["100.64.1.1"],
    ):
        monkeypatch.setattr(
            destination,
            "answers",
            lambda name: set(map(destination.ip_address, answers)),
        )
        with pytest.raises(destination.Refused):
            destination.destination(target, grant)
        with pytest.raises(destination.Refused):
            destination.destination(destination.origin("https://git.example"), [])
    monkeypatch.setattr(
        destination, "answers", lambda name: {destination.ip_address("10.1.1.1")}
    )
    with pytest.raises(destination.Refused):
        destination.destination(target, [])
    assert str(destination.destination(target, grant)) == "10.1.1.1"
    interface.address = "10.1.1.1"
    with pytest.raises(destination.Refused):
        destination.destination(target, grant)
