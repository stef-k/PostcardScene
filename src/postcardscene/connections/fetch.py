"""Single-use helper. No session, ambient credentials or shared pool."""

import json
import logging
import re
import socket
import sys
import time
from contextlib import closing
from ipaddress import ip_address

import dns.exception
import requests
import urllib3

from . import data, weather
from .destination import Refused, destination, origin
from .response import MAX, Oversize, delay, result

CA = "/etc/ssl/certs/ca-certificates.crt"


class Pinned(requests.adapters.HTTPAdapter):
    def __init__(self, address, connected=None):
        super().__init__()

        class Connection(urllib3.connection.HTTPSConnection):
            def connect(self):
                super().connect()
                if connected:
                    connected(self.sock)

            def _new_conn(self):
                family = socket.AF_INET if address.version == 4 else socket.AF_INET6
                sock = socket.socket(family, socket.SOCK_STREAM)
                try:
                    sock.settimeout(self.timeout)
                    sock.connect((str(address), self.port))
                    if ip_address(sock.getpeername()[0]) != address:
                        raise Refused
                    return sock
                except BaseException:
                    sock.close()
                    raise

        self.connection = Connection

    def get_connection_with_tls_context(self, *args, **kwargs):
        pool = super().get_connection_with_tls_context(*args, **kwargs)
        pool.ConnectionCls = self.connection
        return pool


def report_loss(event):
    # Flush before attempting another sample, even if the worker later times out.
    print("!" + json.dumps(event), flush=True)


def fetch(config, approved, token, deadline, report_delay=None):
    try:
        start = time.time()
        if config.get("kind") == "immich":
            from postcardscene.immich.api import check

            return check(config, approved, token, deadline, report=report_loss)

        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "Connection": "close",
        }
        external = config.get("kind") in data.KINDS
        if external:
            target = origin(config["origin"])
            path = config["path"]
            headers.update(data.headers(config, token))
        elif "operation" in config:
            url, path, extra = weather.request(config, token)
            headers.update(extra)
            target = origin(url)
            approved = []
        else:
            target = origin(config["origin"])
            path = f"/api/v4/projects/{config['project']}/issues?state=opened&order_by=created_at&sort=desc&per_page=1"
            if token:
                headers["PRIVATE-TOKEN"] = token
        address = destination(target, approved)
        request = requests.Request("GET", target.url + path, headers=headers).prepare()
        if external and request.path_url != path:
            raise Refused
        timeout = min(3, deadline - time.monotonic())
        if timeout <= 0:
            return dict(reason="timeout")
        with (
            closing(Pinned(address)) as adapter,
            adapter.send(request, stream=True, verify=CA, timeout=timeout) as response,
        ):
            if external:
                return data.receive(response, config, token, report_delay)
            if "operation" not in config:
                reply = result(response)
                if report_delay and reply.get("delay"):
                    report_delay(reply["delay"])
                return reply
            return weather_result(response, config, start, report_delay)
    except Refused:
        reason = "destination"
    except dns.exception.Timeout:
        reason = "timeout"
    except dns.exception.DNSException:
        reason = "dns"
    except requests.exceptions.SSLError:
        reason = "tls"
    except (TimeoutError, requests.Timeout, urllib3.exceptions.TimeoutError):
        reason = "timeout"
    except Oversize:
        reason = "size"
    except (ValueError, urllib3.exceptions.ProtocolError):
        reason = "invalid"
    except Exception:
        reason = "network"
    return dict(reason=reason)


def pirate_delay(response):
    headers = response.headers
    if response.status_code != 429 and not re.fullmatch(
        "0+", headers.get("RateLimit-Remaining", "")
    ):
        return 0
    reset = headers.get("RateLimit-Reset", "")
    seconds = int(reset.lstrip("0")[:20] or "0") if re.fullmatch("[0-9]+", reset) else 0
    return max(min(MAX, seconds or 31 * 86400), delay(headers.get("Retry-After", "")))


def weather_result(response, c, start, report_delay=None):
    cooldown = pirate_delay(response) if c["operation"] == weather.PIRATE else 0
    if response.status_code in (429, 503):
        cooldown = max(cooldown, delay(response.headers.get("Retry-After", "")))
    if response.status_code == 429:
        cooldown = max(60, cooldown)
    if cooldown and report_delay:
        # The owner can retire this process during a stalled body read.
        report_delay(cooldown)
    try:
        reply = result(response, c, start)
    except (TimeoutError, requests.Timeout, urllib3.exceptions.TimeoutError):
        reply = dict(reason="timeout")
    except Oversize:
        reply = dict(reason="size")
    except (
        KeyError,
        AttributeError,
        TypeError,
        OverflowError,
        ValueError,
        urllib3.exceptions.ProtocolError,
    ):
        reply = dict(reason="invalid")
    except Exception:
        reply = dict(reason="network")
    if cooldown:
        reply["delay"] = cooldown
    return reply


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    config, approved, deadline = json.loads(sys.stdin.buffer.readline(16384))
    token = sys.stdin.buffer.read(513)
    if config.get("kind") in data.KINDS:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    reply = fetch(
        config,
        approved,
        token,
        deadline,
        lambda n: print("!" + json.dumps(dict(delay=n)), flush=True),
    )
    if config.get("kind") not in data.KINDS:
        print(json.dumps(reply))
        sys.exit()
    packet = json.dumps(reply, ensure_ascii=False, separators=(",", ":")).encode()
    sys.stdout.buffer.write(packet if len(packet) <= 16384 else b'{"reason":"size"}')
