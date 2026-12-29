"""Closed set of Weather operations and signed-place schema."""

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from importlib.metadata import version
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SEARCH = "search"
OPEN = "open-meteo"
PIRATE = "pirate"
HOSTS = {
    SEARCH: "geocoding-api.open-meteo.com",
    OPEN: "api.open-meteo.com",
    PIRATE: "api.pirateweather.net",
}
NAMES = {OPEN: "Open-Meteo", PIRATE: "Pirate Weather"}


def label(value):
    if not isinstance(value, str) or any(
        unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in value
    ):
        raise ValueError
    value = value.strip()
    if not 1 <= len(value.encode()) <= 128:
        raise ValueError
    return value


def query(value):
    if (
        not isinstance(value, str)
        or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in value)
        or not 2 <= len(value.strip()) <= 80
    ):
        raise ValueError
    return value.strip()


def zone(value):
    try:
        return ZoneInfo(label(value))
    except (ZoneInfoNotFoundError, OSError):
        raise ValueError from None


def number(value, low, high):
    if type(value) not in (float, int) or not low <= value <= high:
        raise ValueError
    return Decimal(str(value))


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError
    return value


def coordinate(value, limit):
    return str(number(value, -limit, limit).quantize(Decimal("0.00001"), ROUND_HALF_UP))


def place(row):
    code = label(row["country_code"])
    if not re.fullmatch("[a-zA-Z]{2}", code):
        raise ValueError
    return dict(
        id=integer(row["id"], 1, 2**63 - 1),
        name=label(row["name"]),
        country_code=code.upper(),
        admin1=label(row["admin1"]) if "admin1" in row else None,
        timezone=zone(row["timezone"]).key,
        latitude=coordinate(row["latitude"], 90),
        longitude=coordinate(row["longitude"], 180),
    )


def choices(data):
    rows = data.get("results", [])
    if not isinstance(rows, list) or len(rows) > 5:
        raise ValueError
    options = [place(row) for row in rows]
    if len({p["id"] for p in options}) != len(rows):
        raise ValueError
    return options


def configuration(p, providers, minutes):
    raw = dict(p)
    if raw.get("admin1") is None:
        raw.pop("admin1", None)
    for k in ("latitude", "longitude"):
        raw[k] = float(raw[k])
    if place(raw) != p or type(minutes) is not int or minutes not in (15, 30, 60):
        raise ValueError
    if (
        not isinstance(providers, list)
        or not 1 <= len(providers) <= 2
        or len(set(providers)) != len(providers)
        or not set(providers) <= NAMES.keys()
    ):
        raise ValueError
    return dict(
        version=1,
        network="public",
        auth="token" if PIRATE in providers else "anonymous",
        minutes=minutes,
        place=p,
        providers=providers,
    )


def authority(c):
    if (
        type(c["version"]) is not int
        or configuration(c["place"], c["providers"], c["minutes"]) != c
    ):
        raise ValueError
    return [
        [1, "forecast", member, i, c["place"]]
        for i, member in enumerate(c["providers"])
    ]


def binding(instance, c):
    p = c["place"]
    return [
        instance,
        "weather",
        "public",
        "https://api.pirateweather.net:443",
        "forecast",
        p["latitude"],
        p["longitude"],
        p["timezone"],
        c["providers"],
        "apikey",
    ]


def request(c, token):
    op = c["operation"]
    headers = {"User-Agent": "PostcardScene/" + version("postcardscene")}
    if op == SEARCH:
        path = "/v1/search"
        params = dict(name=query(c["query"]), count=5, format="json", language="en")
    else:
        p = c["place"]
        lat, lon = p["latitude"], p["longitude"]
        if op == OPEN:
            path = "/v1/forecast"
            params = dict(
                latitude=lat,
                longitude=lon,
                timezone=p["timezone"],
                temperature_unit="celsius",
                timeformat="unixtime",
                forecast_days=2,
                current="temperature_2m,weather_code,relative_humidity_2m",
                daily="temperature_2m_max,temperature_2m_min,weather_code",
            )
        elif op == PIRATE and token:
            headers["apikey"] = token
            path = f"/forecast/placeholder/{lat},{lon}"
            params = dict(
                units="si", blocks="currently,daily,flags", daily_indices="0,1"
            )
        else:
            raise ValueError
    return "https://" + HOSTS[op] + ":443", path + "?" + urlencode(params), headers
