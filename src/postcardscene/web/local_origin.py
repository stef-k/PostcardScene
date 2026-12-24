"""Resolve a single appliance origin independently of request headers."""

import re
from ipaddress import ip_address
from urllib.parse import urlsplit

from werkzeug.sansio.utils import host_is_trusted

from postcardscene.web.server import serving_options


def _trusted(authority, hosts):
    # Werkzeug ignores ports and compares only up to the first colon.
    # Require the entire bracketed IPv6 literal as well.
    if authority.startswith("["):
        literal = authority.partition("]")[0] + "]"
        if not any(item == literal or item.startswith(literal + ":") for item in hosts):
            return False
    return host_is_trusted(authority, hosts)


def _authority(value, scheme, bind):
    if not isinstance(value, str) or not re.fullmatch(
        rf"{scheme}://(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\])(?::[0-9]+)?/?", value
    ):
        raise ValueError("Invalid local origin.")
    parsed = urlsplit(value)
    host = parsed.hostname
    try:
        address = ip_address(host)
    except ValueError:
        if (
            not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in host.split(".")
            )
            or host.split(".")[-1].isdigit()
        ):
            raise ValueError("Invalid local host.") from None
    else:
        if scheme == "http" and not bind.is_unspecified and address != bind:
            raise ValueError("Local address differs from the direct listener.")
        if address.is_unspecified:
            raise ValueError("A wildcard is not an origin.")
        host = f"[{address}]" if address.version == 6 else str(address)
    default = 443 if scheme == "https" else 80
    port = default if parsed.port is None else parsed.port
    if not port:
        raise ValueError("Invalid local port.")
    return host if port == default else f"{host}:{port}"


def local_origin(config):
    """Raise only for the local entry point. Remote serving remains independent."""
    options, overrides = serving_options(config)
    proxy = overrides["SESSION_COOKIE_SECURE"]
    scheme = "https" if proxy else "http"
    hosts = overrides["TRUSTED_HOSTS"]
    bind = ip_address(options["host"])
    port = options["port"]
    address = str(bind) if bind.version == 4 else f"[{bind}]"
    if "WEB_LOCAL_ORIGIN" in config:
        value = config["WEB_LOCAL_ORIGIN"]
    elif not proxy and not bind.is_unspecified and _trusted(address, hosts):
        value = f"http://{address}:{port}"
    elif len(hosts) == 1 and not hosts[0].startswith("."):
        value = f"{scheme}://{hosts[0]}"
        if not proxy and urlsplit(value).port is None:
            value += f":{port}"
    else:
        raise ValueError("Configure WEB_LOCAL_ORIGIN for local setup.")
    authority = _authority(value, scheme, bind)
    origin = f"{scheme}://{authority}"
    if not _trusted(authority, hosts) or (not proxy and urlsplit(origin).port != port):
        raise ValueError("Local origin must match serving authority.")
    return origin
