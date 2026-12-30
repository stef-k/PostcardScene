"""Immich authority and mixed Scene publication at runtime boundaries."""

from contextlib import nullcontext
from threading import Event
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_immich import ALBUM, OTHER, OWNER, row, selection

from postcardscene.display_planner import DisplayStep
from postcardscene.immich import admission
from postcardscene.immich.activation import Review
from postcardscene.immich.schedule import Schedule
from postcardscene.runtime import rich_canvas
from postcardscene.runtime.connections import Connections


def active(*items):
    owner = Connections(None, Event())
    saved = SimpleNamespace(
        instance=items[0].instance, config=dict(account=OWNER, minutes=5)
    )
    entry = owner.entries[saved.instance] = Schedule(
        saved, items, owner.pages, monotonic()
    )
    owner.widgets = dict(enumerate(items))
    for walk in entry.membership.start(items, OWNER, 300, monotonic()):
        for n in range(5, 5 + (len(walk.picks) or 1)):
            walk.accept(
                dict(assets=dict(items=[row(n=n)], nextCursor=None)), monotonic()
            )
    return owner, entry


def test_show_auth_revokes_active_grant_and_cancels_refresh():
    item = selection("album", album=ALBUM)
    owner, entry = active(item)
    grant = admission.pin(owner, 0, (item.instance, row()["id"]))
    review = owner.review = Review(
        owner, dict(owner="editor", login="session", show=1, digest="draft")
    )
    review.entries[item.instance] = Schedule(
        entry.saved, [item], owner.pages, monotonic()
    )
    job = owner.jobs[item.instance] = SimpleNamespace(saved=entry.saved, cancel=Event())
    unrelated = owner.jobs["other"] = SimpleNamespace(cancel=Event())
    owner.publish(
        "@" + item.instance,
        SimpleNamespace(
            saved=entry.saved,
            epoch=0,
            receipt=(monotonic(), 0),
            result=dict(reason="auth"),
        ),
    )
    assert not admission.Admission(owner, None).valid(grant)
    assert job.cancel.is_set() and entry.timers[item].reason == "auth"
    assert not unrelated.cancel.is_set()
    # A fresh schedule may authorize the same identity, never the prior grant.
    recovered, new_entry = active(item)
    plan = admission.Admission(recovered, None)
    assert plan.valid(admission.pin(recovered, 0, grant.identity))
    assert not plan.valid(grant)
    new_entry.discard()


def test_empty_exact_pick_withdraws_before_next_response():
    ids = [row(n=n)["id"] for n in (5, 6)]
    item = selection("individual", picks=[dict(asset=k, album=ALBUM) for k in ids])
    owner, entry = active(item)
    first, second = [admission.pin(owner, 0, (item.instance, k)) for k in ids]
    (walk,) = entry.membership.start([item], OWNER, 300, monotonic())
    walk.accept(dict(assets=dict(items=[], nextCursor=None)), monotonic())
    plan = admission.Admission(owner, None)
    assert not plan.valid(first)
    assert (
        plan.valid(second)
        and entry.choose(item, monotonic()).identity == second.identity
    )
    walk.accept(dict(assets=dict(items=[row(n=6)], nextCursor=None)), monotonic())
    assert entry.choose(item, monotonic()).identity == second.identity
    entry.discard()


def test_denied_album_does_not_cancel_an_independent_pending_pick():
    item = selection(
        "individual",
        picks=[
            dict(asset=row()["id"], album=ALBUM),
            dict(asset=row(n=6)["id"], album=OTHER),
        ],
    )
    owner, entry = active(item)
    now = monotonic()
    entry.turn(now)
    entry.complete(dict(reason="ok"), now, 0)
    entry.turn(now)
    entry.complete(dict(reason="query"), now, 0)
    assert entry.choose(item, now).identity[1] == row(n=6)["id"]
    assert entry.turn(now)["continuation"]["filter"]["albumIds"]["any"] == [OTHER]
    entry.complete(
        dict(reason="ok", assets=dict(items=[row(n=6)], nextCursor=None)), now, 0
    )
    assert entry.choose(item, now).identity[1] == row(n=6)["id"]
    assert entry.due == float("inf")
    entry.discard()


@pytest.mark.parametrize("reason", ["query", "membership", "missing"])
def test_album_denial_vs_asset_disappearance(reason):
    a, b = [selection("album", album=k) for k in (ALBUM, OTHER)]
    owner, entry = active(a, b)
    identity = (a.instance, row()["id"])
    grant, other = [admission.pin(owner, i, identity) for i in range(2)]
    (walk,) = entry.membership.start([b], OWNER, 300, monotonic())
    walk.request(monotonic())
    admission.withdraw(owner, grant, reason)
    plan = admission.Admission(owner, None)
    assert not plan.valid(grant)
    assert bool(plan.valid(other)) == (reason != "missing")
    walk.accept(dict(assets=dict(items=[row()], nextCursor=None)), monotonic())
    assert bool(entry.choose(b, monotonic())) == (reason != "missing")
    entry.discard()


@pytest.mark.parametrize("remote", ["absent", "timeout", "cancelled"])
def test_mixed_strip_survives_absent_or_timed_out_remote(monkeypatch, remote):
    local = DisplayStep(1, 1, 1, 1, "photo_strip", tuple((1, str(i)) for i in range(3)))
    video = DisplayStep(1, 1, 1, 2, "video", (("a", "remote"),))
    cancelled = Event()
    step = local.surviving([local] if remote == "absent" else [local, video])
    config = SimpleNamespace(scene=SimpleNamespace(widgets=(1, 2)))

    def read():
        target = rich_canvas.Target([], {}, False)
        for choice, settings in [
            (local, {}),
            (video, {"immich": {}, "audio_enabled": True}),
        ]:
            target.add(
                None,
                SimpleNamespace(kind=choice.kind, enabled=True, configuration=settings),
                dict(box=[], opacity=1, fit="fit"),
                choice if choice in step.layers else None,
            )
        return config, target

    monkeypatch.setattr(
        rich_canvas,
        "get_selected_image",
        lambda s, w, *k: SimpleNamespace(
            identity=k, display_width=4000, display_height=4000, size_bytes=1
        ),
    )
    monkeypatch.setattr(rich_canvas, "capture_image_source", lambda *args: None)
    delivery = Mock()
    monkeypatch.setattr(rich_canvas, "RichDelivery", lambda: delivery)
    grant = SimpleNamespace(expires=monotonic() + 60)
    monkeypatch.setattr(admission, "pin", lambda *args: grant)
    monkeypatch.setattr(admission.Admission, "valid", lambda *args: True)

    def transfer(g, end, verify=False, **kwargs):
        job = Mock()
        if verify and remote == "cancelled":
            job.result.side_effect = lambda *args: cancelled.set()
        job.result.return_value = (
            None if verify else (SimpleNamespace(kind="VIDEO"), None)
        )
        return job

    monkeypatch.setattr(admission, "Transfer", transfer)
    browser = Mock()
    state = dict(
        settled=True,
        states=["covered", "ready"] if remote != "absent" else ["ready", "unavailable"],
        ids=[["asset/0"], []],
        detached=remote == "absent",
    )
    browser.scene_state.side_effect = lambda *a, **kw: dict(state)

    def update(url, packets, *args, **kwargs):
        if packets.get("leases") == {1: 0}:
            state.update(states=["ready", "unavailable"], detached=True)

    browser.weather.side_effect = update
    browser.publish_frame.side_effect = lambda url, p, **kw: p.authorize(monotonic())
    canvas = rich_canvas.RichCanvas(
        SimpleNamespace(operation=lambda *a, **kw: nullcontext(browser))
    )
    if remote == "cancelled":
        with pytest.raises(rich_canvas.VideoError) as error:
            canvas.show_scene(step, read, None, False, cancelled.is_set, None)
        assert error.value.reason == rich_canvas.VideoFailure.CANCELLED
        browser.publish_frame.assert_not_called()
        return
    result = canvas.show_scene(step, read, None, False, cancelled.is_set, None)
    assert list(delivery.launch.call_args.args[2]) == ["asset/0"]
    assert (
        result.survivors.kind == "rich"
        and result.survivors.layers[0].media == local.media[:1]
    )
    assert not result.content.audio_available and state["detached"]
    browser.publish_frame.assert_called_once()
