"""Authenticated Immich enrollment and offline recovery."""

import secrets
from dataclasses import replace

from flask import request, url_for
from flask_login import current_user

from postcardscene.connections import ipc, records
from postcardscene.connections.destination import origin
from postcardscene.connections.records import Fault


def submit(op, old, owner, identity, mutate):
    raw = request.form
    if old and records.provider(old.config) != "immich":
        raise Fault("configuration")
    if old and op == "withdraw" and raw.get("confirm") == old.name:
        return mutate(
            old,
            replace(
                old,
                enabled=False,
                review=True,
                approved=[],
                envelope=(None, None, None),
                revision=secrets.token_hex(16),
            ),
        )
    if op not in ("test", "save"):
        raise Fault("configuration")
    name = raw.get("name", "").strip()
    if not 1 <= len(name) <= 128:
        raise Fault("name")
    try:
        url = origin(raw.get("origin", "")).url
    except ValueError:
        raise Fault("origin") from None
    if old and old.config["origin"] != url:
        raise Fault("account")
    minutes = raw.get("minutes", "")
    if not minutes.isdecimal() or len(minutes) > 4:
        raise Fault("minutes")
    settings = dict(
        version=1,
        kind="immich",
        account=old.config["account"] if old else None,
        auth="token",
        origin=url,
        minutes=int(minutes),
        network=raw.get("network"),
        originals="originals" in raw,
    )
    enabled = "enabled" in raw
    token = raw.get("token", "").encode()
    confirmed = raw.get("review") == "yes"
    if (
        old
        and op == "save"
        and not token
        and settings == old.config
        and not confirmed
        and (enabled == old.enabled or not enabled)
    ):
        return mutate(
            old,
            replace(old, name=name, enabled=enabled, revision=secrets.token_hex(16)),
        )
    approved = records.validate(settings, records.files.available(), enrolling=True)
    if approved != raw.get("addresses", "").split():
        raise Fault("approval")
    if not confirmed and (
        (old and (old.review or old.approved != approved)) or (approved and not old)
    ):
        raise Fault("review")
    config = dict(
        settings=settings,
        approved=approved,
        name=name,
        enabled=enabled,
        save=op == "save",
        confirmed=confirmed,
        login=current_user.id,
    )
    return ipc.call("immich", token, owner=owner, config=config, **identity)


def feedback(reply):
    if "saved" in reply:
        return dict(
            binding=reply["binding"],
            location=url_for("sources.index", _anchor="connection-" + reply["saved"]),
        )
    count = reply["albums"]
    albums = (
        f"{count} visible albums."
        if count is not None
        else "Album index too large. Use the library."
    )
    library = (
        "Media visible."
        if reply["library"]
        else (
            "No owned media on this page."
            if reply["more"]
            else "No owned media visible."
        )
    )
    excess = (
        " This key has extra permissions. Use a dedicated read-only key."
        if reply["excess"]
        else ""
    )
    return dict(
        message=f"Immich 4.0.1 · Account and permissions verified. {albums} {library}{excess}"
    )


def local_plan(scene, plan, number, admitted):
    from postcardscene.rich_review import cell_id

    local = []
    for position, (layer, entry) in enumerate(
        zip(scene["layers"], plan, strict=True), 1
    ):
        widget = layer["widget"]
        if not entry or "immich" in widget["configuration"]:
            local.append(None)
        elif widget["kind"] == "video":
            local.append(entry)
        else:
            reason, folder, cells = entry
            expected = admitted.get(f"{number}/{position}")
            selected = [c for c in cells if cell_id(c) in (expected or ())]
            if not selected or [cell_id(c) for c in selected] != expected:
                raise Fault("conflict")
            local.append((reason, folder, selected))
    return local


def show_command(book, identity):
    from contextlib import closing
    from time import monotonic

    from postcardscene import rich_review
    from postcardscene.photo_client import PhotoClient
    from postcardscene.saved_configuration import saved_baseline

    from .connections import authority, secure

    if not secure() or request.headers.get("Origin") != request.host_url.rstrip("/"):
        raise ValueError("Use the secure control address.")
    action = request.form["action"]
    with book.database.transaction() as db:
        proof, plans = rich_review.activation(book, db, identity, mixed=True)
        digest = saved_baseline(db, identity, full=True)[2]
    if not rich_review._matches(proof, request.form.get("proof")):
        raise ValueError("Show changed. Review again.")
    fields = dict(
        owner=authority(),
        login=current_user.id,
        show=str(identity),
        handle=request.form.get("handle", ""),
        digest=digest,
    )
    if action == "confirm":
        admitted = ipc.call("show", action="plan", **fields)["admitted"]
        deadline = monotonic() + 5
        with closing(PhotoClient()) as client:
            for number, (scene, plan) in enumerate(plans, 1):
                local = local_plan(scene, plan, number, admitted)
                try:
                    rich_review.probe(scene, local, deadline, client=client)
                except ValueError as error:
                    return dict(error=f"Scene {number} · {error}")
    visit = request.environ.get("postcardscene.visit")
    if visit:
        visit.check()
        if action == "confirm":
            visit.report(b"show")
    try:
        response = ipc.call("show", action=action, **fields)
        if response.get("state") == "failed":
            scene, layer = response["position"]
            from .connection_feedback import MESSAGES

            reason = response["reason"]
            detail = MESSAGES.get(reason, "Check the media or narrow the selection.")
            if reason == "query":
                detail = "Check album access or change the selection."
            response["message"] = f"Scene {scene} · Layer {layer} · {detail}"
    except Fault as error:
        if visit and action == "confirm":
            if str(error) in ("offline", "storage"):
                visit.peer.close()
            else:
                visit.report(b"rollback")
        raise
    if response.get("state") == "saved":
        if visit:
            visit.report(b"committed")
        response["location"] = url_for("presentations.index")
    return response


def assemble(reply, owner):
    import base64
    from time import monotonic

    deadline = monotonic() + 3
    total = reply["total"]
    missing = reply.get("missing", "")
    if not 0 < total <= 1 << 20:
        raise Fault("size")
    data = bytearray()
    while True:
        part = base64.b64decode(reply["part"], validate=True)
        if (
            monotonic() >= deadline
            or reply["total"] != total
            or reply["offset"] != len(data)
            or not 0 < len(part) <= 12288
            or len(data) + len(part) > total
        ):
            raise Fault("invalid")
        data.extend(part)
        if not reply["handle"]:
            if len(data) != total or reply["remaining"] <= 0:
                raise Fault("expired")
            return dict(
                photo=base64.b64encode(data).decode("ascii"),
                width=reply["width"],
                height=reply["height"],
                remaining=reply["remaining"],
                missing=missing,
            )
        reply = ipc.call(
            "chunk", owner=owner, handle=reply["handle"], offset=str(len(data))
        )
