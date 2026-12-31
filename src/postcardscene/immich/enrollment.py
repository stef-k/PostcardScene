"""One runtime-owned verification tied to a single login and submitted form."""

import time
from contextlib import nullcontext

from sqlalchemy import select

from postcardscene.accounts import Administrator
from postcardscene.connections import records
from postcardscene.connections.records import Fault
from postcardscene.domain import DomainError


def begin(runtime, saved, fields, token, epoch):
    if runtime.test or "" in runtime.jobs:
        raise Fault("busy")
    request = fields["config"]
    config = request["settings"]
    if records.provider(config) != "immich" or (
        saved
        and (
            records.provider(saved.config) != "immich"
            or config["origin"] != saved.config["origin"]
        )
    ):
        raise Fault("configuration")
    config["account"] = saved.config["account"] if saved else None
    approved = records.validate(config, runtime.grants, enrolling=True)
    if approved != request["approved"]:
        raise Fault("approval")
    if not token:
        if (
            not saved
            or saved.review
            or saved.approved != approved
            or config["network"] != saved.config["network"]
        ):
            raise Fault("token")
        saved.authorize(runtime.grants)
        token = saved.secret()
    records.validate_token(token)
    worker = config | dict(
        browse=not request["save"], account=config["account"] if saved else None
    )
    reply = runtime.start_test(saved, fields, worker, approved, token, epoch)
    runtime.test["enroll"] = request
    if request["save"]:
        runtime.test["credential"] = token
    return reply


def consume(runtime, test):
    result = test["result"]
    account = result.pop("account", None)
    request = test["enroll"]
    if result["reason"] != "ok" or not request["save"]:
        return result
    old = test["saved"]
    draft = records.prepare(
        old,
        request["name"],
        request["enabled"],
        request["settings"] | dict(account=account),
        test["credential"],
        confirmed=request["confirmed"],
    )
    if draft.approved != request["approved"]:
        raise Fault("approval")
    admission = (
        runtime.schedule.connection_admission() if runtime.schedule else nullcontext(0)
    )
    try:
        with (
            admission as epoch,
            runtime.database.transaction(write=True, nowait=True) as db,
        ):
            if not db.scalar(
                select(Administrator.id).where(
                    Administrator.session_id == request["login"]
                )
            ):
                raise Fault("expired")
            if epoch != test["epoch"] or runtime.stop_event.is_set():
                raise Fault("sleep")
            if time.monotonic() >= test["expires"]:
                raise Fault("expired")
            records.save(db, old, draft)
    except DomainError:
        raise Fault("used") from None
    return dict(
        saved=draft.instance,
        binding=draft.instance + draft.revision if draft.enabled else "",
    )
