"""Immich authority and mixed Scene publication at runtime boundaries."""

from contextlib import nullcontext
from threading import Event
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_canvas_video_browser import browser as browser
from postcardscene.immich.selection import Asset, Selection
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
                dict(
                    assets=dict(items=[row(n=n, type=items[0].kind)], nextCursor=None)
                ),
                monotonic(),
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


def silent(channel, *args):
    channel.poll(15)


def test_local_photo_published_while_video_probe_stalls(browser, catalog, monkeypatch):
    from PIL import Image
    from test_static_canvas import evaluate
    from postcardscene.image_selection import SelectedImage
    from postcardscene.image_frame_context import ImageSource

    controller, surfaces, _ = browser
    _, source, root, policy = catalog
    file = root / "photo.png"
    Image.new("RGB", (100, 100), "red").save(file)
    image = SelectedImage(
        source,
        file.name,
        file.stat().st_size,
        file.stat().st_mtime_ns,
        100,
        100,
        "square",
    )
    item = Selection("a" * 64, "VIDEO", "album", album=ALBUM)
    owner, entry = active(item)
    video = DisplayStep(1, 1, 1, 0, "video", ((item.instance, row()["id"]),))
    local = DisplayStep(1, 1, 1, 1, "image", (image.identity,))
    step = local.surviving([video, local])
    config = SimpleNamespace(scene=SimpleNamespace(widgets=(0, 1)))

    def read():
        layer = dict(box=[0, 0, 10000, 10000], enabled=True, opacity=100, fit="cover")
        layers = [
            dict(layer, kind="video", assets=[]),
            dict(
                layer,
                kind="image",
                assets=[dict(path="asset/0", width=100, height=100)],
            ),
        ]
        assets = {
            "asset/0": (image, ImageSource(source, "local_directory", str(root), True))
        }
        return config, rich_canvas.Target(layers, assets, False, remote={0: video})

    monkeypatch.setattr(admission, "prepare", silent)
    canvas = rich_canvas.RichCanvas(surfaces)
    canvas.connections = owner
    try:
        shown = canvas.show_scene(step, read, policy, False, lambda: False, None)
        assert shown.survivors.layers == (local,)
        assert evaluate(controller, "document.images[0].naturalWidth") == 100
        assert not shown.content.audio_available
    finally:
        entry.discard()


class RangeGrant(admission.Grant):
    def open(self, end, connected=None):
        from postcardscene.immich.api import Client, Denied

        client = Client.__new__(Client)

        def read(path, *args):
            if path.startswith("assets/"):
                raise Denied("missing")
            return dict(assets=dict(items=[row(type="VIDEO")], nextCursor=None))

        client._read = read
        return client, client.member(self.item, self.asset_id, OWNER)


def test_range_loss_withdraws_replay(monkeypatch):
    import requests
    from postcardscene.immich.media import Video
    from postcardscene.immich.schedule import candidate
    from postcardscene.rich_delivery import RichDelivery

    items = [Selection("a" * 64, "VIDEO", "album", album=k) for k in (ALBUM, OTHER)]
    owner, entry = active(*items)
    identity = (items[0].instance, row()["id"])
    grants = [admission.pin(owner, i, identity) for i in range(2)]
    grant = RangeGrant(**vars(grants[0]))
    monkeypatch.setattr(admission, "pin", lambda *a: grant)
    deadline = rich_canvas.Deadline(10)
    plan = admission.Admission(owner, deadline)
    target = rich_canvas.Target(
        [dict(kind="video", enabled=True, assets=[])],
        {},
        False,
        remote={0: SimpleNamespace(kind="video", media=[identity], widget_id=0)},
    )
    asset = Asset.read(row(type="VIDEO"))
    job = Mock()
    job.result.return_value = (asset, Video(10, "video/mp4", None, None))
    monkeypatch.setattr(plan, "launch", lambda *a: job)
    server = RichDelivery()
    try:
        plan.apply(target)
        server.launch(None, target.layers, {}, target.video, False, deadline)
        plan.finish_probe()
        plan.leases = {0: deadline.end}
        plan.next_check = {0: deadline.end}
        with pytest.raises(requests.ConnectionError):
            requests.get(
                server.url + "media", headers={"Range": "bytes=0-1"}, timeout=2
            )
        plan.update(Mock(), server.url, lambda: False)
        assert not plan.movie.lease.value
        assert not any(map(plan.valid, grants))
        assert not any(candidate(owner, i, exact=identity) for i in range(2))
    finally:
        server.close()
        plan.close()
        entry.discard()
