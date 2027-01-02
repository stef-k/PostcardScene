"""Public scalar selection and fixed decimal presentation."""

import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation, localcontext

from .response import Oversize, unique

OVERSIZED_NUMBER = object()
NUMBER = r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?"
BIDI = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
DENIED = re.compile(
    "password|passwd|secret|token|apikey|authorization|credential|cookie|signature"
)


def encoded(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def denied(key):
    folded = unicodedata.normalize("NFKC", key).casefold()
    name = "".join(c for c in folded if c.isalnum())
    return name in ("key", "auth", "sig") or bool(DENIED.search(name))


def safe(value):
    return (
        value
        and not BIDI.search(value)
        and all(unicodedata.category(c) not in ("Cc", "Cs") for c in value)
    )


def text(value, limit):
    value = " ".join(unicodedata.normalize("NFC", value).split())
    if not safe(value) or len(value) > limit:
        raise ValueError("Unsafe or oversized text")
    return value


def tokens(field):
    path, parents = field["path"], field["parents"]
    if (
        not isinstance(parents, str)
        or not path.startswith("/")
        or len(path.encode()) > 256
        or re.search("~(?![01])", path)
        or not 1 <= len(parents) <= 32
    ):
        raise ValueError
    for part, parent in zip(path[1:].split("/"), parents, strict=True):
        key = part.replace("~1", "/").replace("~0", "~")
        if parent == "a" and re.fullmatch("0|[1-9][0-9]*", key):
            yield int(key)
        elif parent == "o" and safe(key) and not denied(key):
            yield key
        else:
            raise ValueError


def validate(fields):
    if not isinstance(fields, list) or not 1 <= len(fields) <= 8:
        raise ValueError
    ids, labels = set(), set()
    for f in fields:
        if set(f) != set(
            "id label type path parents format decimals unit".split()
        ) or not re.fullmatch("[a-f0-9]{32}", f["id"]):
            raise ValueError
        list(tokens(f))
        ids.add(f["id"])
        f["label"] = text(f["label"], 40)
        labels.add(f["label"].casefold())
        if f["unit"]:
            f["unit"] = text(f["unit"], 12)
        fmt = f["format"]
        if (
            type(f["decimals"]) is not int
            or not 0 <= f["decimals"] <= 8
            or not isinstance(f["unit"], str)
        ):
            raise ValueError
        if fmt == "text":
            if f["type"] not in ("string", "boolean"):
                raise ValueError
        elif fmt not in ("number", "currency", "percent", "fraction") or f[
            "type"
        ] not in ("string", "number"):
            raise ValueError
        if fmt == "currency" and not re.fullmatch("[A-Z]{3}", f["unit"]):
            raise ValueError
        if fmt not in ("number", "currency") and f["unit"]:
            raise ValueError
    if len(ids) != len(fields) or len(labels) != len(fields):
        raise ValueError


def render(value, f):
    fmt = f["format"]
    if type(value) is bool:
        return "Yes" if value else "No"
    if isinstance(value, str):
        clean = text(value, 128)
        if fmt == "text":
            return clean
        if not re.fullmatch(NUMBER, value):
            raise ValueError
        value = Decimal(value)
    if not value:
        value = Decimal(0)
    if not -32 <= value.adjusted() <= 32 or len(value.as_tuple().digits) > 32:
        raise ValueError
    with localcontext(prec=50, rounding="ROUND_HALF_EVEN"):
        n = f["decimals"]
        rounded = round(value * (100 if fmt == "fraction" else 1), n)
        amount = f"{rounded or 0:.{n}f}"
    if fmt == "currency":
        result = f"{f['unit']} {amount}"
    elif fmt == "number":
        result = f"{amount} {f['unit']}".strip()
    else:
        result = amount + "%"
    if len(result) > 48:
        raise ValueError
    return result


def scalar(value):
    return {bool: "boolean", str: "string", Decimal: "number", type(None): "null"}.get(
        type(value)
    )


def observe(root, field):
    value = root
    for key in tokens(field):
        if not isinstance(value, list if isinstance(key, int) else dict):
            return dict(error="Container changed")
        try:
            value = value[key]
        except (IndexError, KeyError, OverflowError):
            return dict(error="Field missing")
    if value is OVERSIZED_NUMBER:
        return dict(error="Oversized number")
    if value is None:
        return dict(error="Null value")
    if scalar(value) != field["type"]:
        return dict(error="Type changed")
    try:
        return dict(value=render(value, field), label=field["label"])
    except (ValueError, InvalidOperation):
        return dict(error="Unsafe, oversized or incompatible value")


def candidates(root, token):
    rows = []

    def visit(value, path, parents):
        if value is OVERSIZED_NUMBER:
            return
        kind = scalar(value)
        if kind:
            if len(rows) >= 40:
                raise Oversize
            sample = value
            try:
                if kind == "string":
                    sample = text(value, 128)
                if kind == "number":
                    render(value, dict(format="number", unit="", decimals=2))
                    sample = str(value)
            except ValueError:
                return
            row = dict(
                path=path,
                parents=parents,
                type=kind,
                sample=sample,
                numeric=kind == "string" and bool(re.fullmatch(NUMBER, value)),
            )
            if len(encoded(dict(rows=rows + [row], truncated=False))) > 8192:
                raise Oversize
            rows.append(row)
            return
        array = isinstance(value, list)
        for k, v in enumerate(value) if array else value.items():
            key = str(k)
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if safe(key) and not denied(key) and len(child.encode()) <= 256:
                if token and token.decode() in child:
                    raise ValueError
                visit(v, child, parents + ("a" if array else "o"))

    try:
        visit(root, "", "")
    except Oversize:
        return dict(rows=rows, truncated=True)
    return dict(rows=rows, truncated=False)


def mapped(data, config, token):
    secret = token.decode("ascii")

    def check(s):
        s.encode()
        if secret and secret in s:
            raise ValueError

    def number(s):
        check(s)
        try:
            return Decimal(s)
        except InvalidOperation:
            return OVERSIZED_NUMBER

    root = json.loads(
        data.decode(),
        parse_float=number,
        parse_int=number,
        object_pairs_hook=unique,
        parse_constant=number_invalid,
    )
    if not isinstance(root, (dict, list)):
        raise ValueError
    count = 0

    def screen(value, depth):
        nonlocal count
        count += 1
        if count > 20000 or depth > 32 and isinstance(value, (dict, list)):
            raise Oversize
        if isinstance(value, dict):
            for k, v in value.items():
                screen(k, depth + 1)
                screen(v, depth + 1)
        elif isinstance(value, list):
            for v in value:
                screen(v, depth + 1)
        elif value is not OVERSIZED_NUMBER and not isinstance(value, Decimal):
            check(value if isinstance(value, str) else json.dumps(value))

    screen(root, 1)
    if config.get("inspect"):
        return candidates(root, token)
    return dict(values={f["id"]: observe(root, f) for f in config["fields"]})


def number_invalid(_):
    raise ValueError
