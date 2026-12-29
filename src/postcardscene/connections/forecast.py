"""Validate one provider observation. Only local labels enter presentation."""

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .weather import OPEN, SEARCH, choices, integer, number, zone

WMO = {0: "Clear", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast"}
for codes, name in [
    ((45, 48), "Fog"),
    ((51, 53, 55), "Drizzle"),
    ((56, 57), "Freezing drizzle"),
    ((61, 63, 65), "Rain"),
    ((66, 67), "Freezing rain"),
    ((71, 73, 75, 77), "Snow"),
    ((80, 81, 82), "Showers"),
    ((85, 86), "Snow showers"),
    ((95, 96, 99), "Thunderstorm"),
]:
    WMO.update(dict.fromkeys(codes, name))

ICONS = {
    k: k.capitalize() for k in ("rain", "snow", "thunderstorm", "fog", "wind", "sleet")
}
ICONS.update(
    {
        "clear-day": "Clear",
        "clear-night": "Clear",
        "partly-cloudy-day": "Partly cloudy",
        "partly-cloudy-night": "Partly cloudy",
        "cloudy": "Overcast",
    }
)


def stamp(n):
    return datetime.fromtimestamp(integer(n, 0, 253402300799), UTC)


def temperature(value):
    number(value, -100, 70)
    return value


def condition(code):
    if code is not None and type(code) is not int:
        raise ValueError
    return WMO.get(code)


def pair(low, high, pirate=False):
    values = [
        temperature(n) if n is not None and not (pirate and n == -999) else None
        for n in (low, high)
    ]
    if None in values:
        return None
    if low > high:
        raise ValueError
    return values


def units(data, key):
    block = data[key]
    declared = data[key + "_units"]
    expected = (
        ("time", "unixtime"),
        ("temperature_2m", "°C"),
        ("relative_humidity_2m", "%"),
        ("temperature_2m_min", "°C"),
        ("temperature_2m_max", "°C"),
        ("weather_code", "wmo code"),
    )
    for field, unit in expected:
        if field not in ("time", "weather_code") and (key == "daily") != field.endswith(
            ("_min", "_max")
        ):
            continue
        if block.get(field) is not None and declared[field] != unit:
            raise ValueError
    return block


def two(rows):
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError
    return rows


def days(times):
    a, b = times
    if (
        a.time() != datetime.min.time()
        or b.time() != datetime.min.time()
        or b.date() != a.date() + timedelta(days=1)
    ):
        raise ValueError


def open_daily(data, offset, local):
    block = units(data, "daily")
    times = [stamp(t) + timedelta(seconds=offset) for t in two(block["time"])]
    days(times)
    if times[0].date() not in local:
        raise ValueError

    def column(k):
        return [None, None] if block.get(k) is None else two(block[k])

    return {
        t.date().isoformat(): dict(range=pair(lo, hi), condition=condition(code))
        for t, lo, hi, code in zip(
            times,
            column("temperature_2m_min"),
            column("temperature_2m_max"),
            column("weather_code"),
            strict=True,
        )
    }


def pirate_daily(data, saved, returned, local):
    rows = two(data["daily"]["data"])
    times = [stamp(row["time"]).astimezone(returned) for row in rows]
    days(times)
    daily = {
        t.date().isoformat(): dict(
            range=pair(r.get("temperatureMin"), r.get("temperatureMax"), True),
            condition=None,
        )
        for t, r in zip(times, rows, strict=True)
    }
    if times[0].date() not in local or any(
        t.replace(tzinfo=saved, fold=0).timestamp() != t.timestamp() for t in times
    ):
        return {}
    return daily


def pirate(data, p, local):
    for k, limit in (("latitude", 90), ("longitude", 180)):
        if abs(number(data[k], -limit, limit) - Decimal(p[k])) > Decimal("0.00005"):
            raise ValueError
    if data["flags"]["units"] != "si":
        raise ValueError
    returned = zone(data["timezone"])
    current = data["currently"]
    icon = current.get("icon")
    if icon is not None and not isinstance(icon, str):
        raise ValueError
    humidity = current.get("humidity")
    if humidity in (None, -999):
        humidity = None
    else:
        humidity = int(
            (number(humidity, 0, 1) * 100).quantize(Decimal(1), ROUND_HALF_UP)
        )
    daily = (
        None
        if data.get("daily") is None
        else pirate_daily(data, zone(p["timezone"]), returned, local)
    )
    return dict(
        time=current["time"],
        temperature=temperature(current["temperature"]),
        humidity=humidity,
        condition=ICONS.get(icon),
        daily=daily,
        zone_mismatch=daily == {},
    )


def meteo(data, local):
    offset = integer(data["utc_offset_seconds"], -50400, 50400)
    current = units(data, "current")
    humidity = current.get("relative_humidity_2m")
    if humidity is not None:
        integer(humidity, 0, 100)
    daily = None if data.get("daily") is None else open_daily(data, offset, local)
    return dict(
        time=current["time"],
        temperature=temperature(current["temperature_2m"]),
        humidity=humidity,
        condition=condition(current.get("weather_code")),
        daily=daily,
    )


def normalize(data, c, start, receipt):
    if (
        not isinstance(data, dict)
        or data.get("error", False) is not False
        or "errors" in data
    ):
        raise ValueError
    op = c["operation"]
    if op == SEARCH:
        return dict(choices=choices(data))
    p = c["place"]
    tz = zone(p["timezone"])
    local = {datetime.fromtimestamp(t, tz).date() for t in (start, receipt)}
    result = meteo(data, local) if op == OPEN else pirate(data, p, local)
    if not receipt - 1800 <= stamp(result["time"]).timestamp() <= receipt + 300:
        raise ValueError
    return dict(
        weather=result
        | dict(
            supplier=op,
            backup=op != c["providers"][0],
            place=p["name"] + ", " + p["country_code"],
            zone=p["timezone"],
        )
    )
