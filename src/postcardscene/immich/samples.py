"""One login-bound, sequential JPEG transfer within the connection packet limit."""

import base64
import secrets
from time import monotonic

from postcardscene.connections.records import Fault

from .api import require_unchanged
from .media import photo
from .selection import Selection


def fetch(client, query, account):
    asset_id, album, kind = query
    scope = Selection("", kind, "individual", picks=((asset_id, album),))
    asset = client.member(scope, asset_id, account)
    image = photo(client, asset, size="thumbnail")
    require_unchanged(asset, client.member(scope, asset_id, account))
    return dict(reason="ok", jpeg=base64.b64encode(image.data).decode("ascii"))


def begin(runtime, saved, fields, state, token):
    handle = fields["album"]
    row = state.handles.pop(handle, None)
    if not row:
        raise Fault("expired")
    query = (row["id"], state.query["album"], row["kind"])
    result = runtime.start_test(
        saved,
        fields,
        saved.config | dict(thumbnail=query),
        saved.approved,
        token,
        state.epoch,
    )
    runtime.test["sample"] = state
    return result


def chunk(runtime, fields):
    test = runtime.test
    if (
        not test
        or "sample" not in test
        or fields["owner"] != test["owner"]
        or fields["handle"] != test["handle"]
    ):
        raise Fault("expired")
    state = test["sample"]
    if (
        runtime.browse is not state
        or state.expires <= monotonic()
        or state.epoch != runtime.epoch()
        or test["expires"] <= monotonic()
        or test.get("offset") != int(fields["offset"])
        or runtime.saved(vars(state.saved)) != state.saved
    ):
        runtime.cancel_test()
        raise Fault("expired")
    state.saved.authorize(runtime.grants)
    if hasattr(state, "request"):
        from .preview import selection

        try:
            selection(state.request)
        except (ValueError, KeyError, IndexError):
            runtime.cancel_test()
            raise Fault("expired") from None
    data = test["bytes"]
    start = test["offset"]
    part = data[start : start + 11520]
    test["offset"] += len(part)
    test["handle"] = secrets.token_hex(16)
    if test["offset"] == len(data):
        runtime.test = None
    return dict(
        part=base64.b64encode(part).decode("ascii"),
        width=test["result"].get("width"),
        height=test["result"].get("height"),
        missing=test["result"].get("missing", "") if not start else "",
        offset=start,
        total=len(data),
        handle=test["handle"] if runtime.test else "",
        remaining=state.expires - monotonic(),
    )


def first(runtime):
    test = runtime.test
    if test["result"]["reason"] != "ok":
        runtime.test = None
        return test["result"]
    test["bytes"] = base64.b64decode(test["result"].pop("jpeg"), validate=True)
    test["offset"] = 0
    return chunk(runtime, dict(offset="0", owner=test["owner"], handle=test["handle"]))
