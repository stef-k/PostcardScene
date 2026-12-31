"""Immich authority and mixed Scene publication at runtime boundaries."""

import multiprocessing
from contextlib import nullcontext
from threading import Event
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_canvas_video_browser import browser as browser
from test_immich import ALBUM, OTHER, OWNER, row, selection

from postcardscene.display_planner import DisplayStep
from postcardscene.immich import admission
from postcardscene.immich.activation import Review
from postcardscene.immich.schedule import Schedule
from postcardscene.immich.selection import Asset, Selection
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
def test_thumbnail_denial_vs_asset_disappearance(monkeypatch, reason):
    from postcardscene.immich.api import Client, check

    def response(self, path, *args):
        if path.startswith("assets/") or reason == "query":
            return nullcontext(SimpleNamespace(status_code=404))
        import json
        from io import BytesIO

        from urllib3 import HTTPResponse

        rows = [] if reason == "membership" else [row()]
        data = json.dumps(dict(assets=dict(items=rows, nextCursor=None))).encode()
        raw = HTTPResponse(
            body=BytesIO(data),
            headers={"Content-Length": str(len(data))},
            preload_content=False,
        )
        return nullcontext(
            SimpleNamespace(
                status_code=200, headers={"Content-Type": "application/json"}, raw=raw
            )
        )

    monkeypatch.setattr(Client, "verify", lambda *a: (OWNER, False))
    monkeypatch.setattr(Client, "_response", response)
    a, b = [selection("album", album=k) for k in (ALBUM, OTHER)]
    owner, entry = active(a, b)
    identity = (a.instance, row()["id"])
    grant, other = [admission.pin(owner, i, identity) for i in range(2)]
    (walk,) = entry.membership.start([b], OWNER, 300, monotonic())
    walk.request(monotonic())
    result = check(
        dict(
            origin="https://photos.example:443", thumbnail=(identity[1], ALBUM, "IMAGE")
        ),
        [],
        b"",
        monotonic() + 3,
    )
    owner.test = dict(sample=True)
    owner.publish(
        "", SimpleNamespace(saved=entry.saved, started=monotonic(), result=result)
    )
    assert owner.test["result"] == dict(reason=reason, delay=0)
    plan = admission.Admission(owner, None)
    assert not plan.valid(grant)
    assert bool(plan.valid(other)) == (reason != "missing")
    walk.accept(dict(assets=dict(items=[row()], nextCursor=None)), monotonic())
    assert bool(entry.choose(b, monotonic())) == (reason != "missing")
    entry.discard()


@pytest.mark.parametrize("remote", ["absent", "timeout", "cancelled", "superseded"])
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
        target.fade = remote == "superseded" and cancelled.is_set()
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
    grant = SimpleNamespace(expires=monotonic() + 60, generation=1)
    monkeypatch.setattr(admission, "pin", lambda *args: grant)
    monkeypatch.setattr(admission.Admission, "valid", lambda *args: True)

    def transfer(g, end, verify=False, **kwargs):
        job = Mock()
        if verify and remote in ("cancelled", "superseded"):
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
    if remote == "superseded":
        with pytest.raises(rich_canvas.PresentationError):
            canvas.show_scene(step, read, None, False, lambda: False, None)
        return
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


@pytest.mark.parametrize("probe", ["stall", "success", "missing", "cancel"])
def test_local_photo_and_video_publication(browser, catalog, monkeypatch, probe):
    from PIL import Image
    from test_static_canvas import evaluate

    from postcardscene.image_frame_context import ImageSource
    from postcardscene.image_selection import SelectedImage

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
                box=[0, 0, 5000, 5000],
                kind="image",
                assets=[dict(path="asset/0", width=100, height=100)],
            ),
        ]
        assets = {
            "asset/0": (image, ImageSource(source, "local_directory", str(root), True))
        }
        return config, rich_canvas.Target(layers, assets, False, remote={0: video})

    grant = RangeGrant(**vars(admission.pin(owner, 0, video.media[0])))
    monkeypatch.setattr(admission, "pin", lambda *a: grant)
    if probe in ("stall", "cancel"):
        monkeypatch.setattr(admission, "prepare", silent)
    elif probe == "success":
        from test_canvas_video_browser import media_fixture

        movie = root / "movie.webm"
        media_fixture(movie, audio=False)
        entry.saved.movie = movie
    canvas = rich_canvas.RichCanvas(surfaces)
    canvas.connections = owner
    try:
        if probe == "cancel":
            cancelled = Event()
            navigate = controller.navigate_frame

            def cancel_after_navigation(*args, **kwargs):
                navigate(*args, **kwargs)
                cancelled.set()

            monkeypatch.setattr(controller, "navigate_frame", cancel_after_navigation)
            with pytest.raises(rich_canvas.VideoError) as error:
                canvas.show_scene(step, read, policy, False, cancelled.is_set, None)
            assert error.value.reason == rich_canvas.VideoFailure.CANCELLED
            assert canvas._delivery is None and canvas.remote.valid(grant)
            return
        shown = canvas.show_scene(step, read, policy, False, lambda: False, None)
        assert shown.survivors.layers == (
            (video, local) if probe == "success" else (local,)
        )
        assert canvas.remote.valid(grant) == (probe != "missing")
        assert evaluate(controller, "document.images[0].naturalWidth") == 100
        assert not shown.content.audio_available
    finally:
        entry.discard()


class RangeGrant(admission.Grant):
    def open(self, end, connected=None):
        from io import BytesIO

        from urllib3 import HTTPResponse

        from postcardscene.immich.api import Client, Denied

        if getattr(self.saved, "outage", False):
            if hasattr(self.saved, "resume"):
                assert self.saved.resume.wait(4)
            raise Denied("server")
        client = Client.__new__(Client)
        client.deadline = end
        mode = getattr(self.saved, "mode", "detail")

        def response(path, extra):
            if mode == "playback" or path == f"assets/{self.asset_id}":
                return nullcontext(SimpleNamespace(status_code=404))
            data = self.saved.movie.read_bytes()
            start, last = map(int, extra["Range"][6:].split("-"))
            body = data[start : last + 1]
            headers = {
                "Content-Type": "video/webm",
                "Content-Length": str(len(body)),
                "Content-Range": f"bytes {start}-{last}/{len(data)}",
            }
            return nullcontext(
                SimpleNamespace(
                    status_code=206,
                    headers=headers,
                    raw=HTTPResponse(body=BytesIO(body), preload_content=False),
                )
            )

        client._response = response

        def read(path, *args):
            if path.startswith("assets/"):
                if mode == "detail" and not hasattr(self.saved, "movie"):
                    return Client._read(client, path)
                return row(type="VIDEO")
            if mode == "album":
                raise Denied("query")
            return dict(assets=dict(items=[row(type="VIDEO")], nextCursor=None))

        client._read = read
        return client, client.member(self.item, self.asset_id, OWNER)


def overlap_renewal(plan, url, request_range, mode):
    # The delivery child already has its own copy of the saved connection.
    saved = plan.movie.grant.saved
    saved.outage = True
    if mode == "before":
        saved.resume = multiprocessing.get_context("spawn").Event()
    plan.next_check[0] = 0
    plan.update(Mock(), url, lambda: False)
    job = plan.renewals[0][2]
    if mode == "before":
        request_range()
        saved.resume.set()
    assert job.pipe.poll(3)
    close = job.close

    def during_close():
        try:
            request_range()
        finally:
            close()

    if mode in ("update", "retire"):
        job.close = during_close
    if mode != "retire":
        plan.update(Mock(), url, lambda: False)
    plan.retire()


def test_range_failure_published_during_route_shutdown():
    item = Selection("a" * 64, "VIDEO", "album", album=ALBUM)
    owner, entry = active(item)
    grant = admission.pin(owner, 0, (item.instance, row()["id"]))
    canvas = rich_canvas.RichCanvas(None)
    plan = canvas.remote = admission.Admission(owner, None)
    plan.movie = SimpleNamespace(
        failed_grant=grant, lease=SimpleNamespace(value=1), reason=None
    )

    def shutdown():
        # Simulate the last store by a handler that already checked its lease.
        assert not plan.movie.lease.value
        plan.movie.reason = "missing"

    canvas._delivery = SimpleNamespace(close=shutdown)
    try:
        canvas._close()
        assert not plan.valid(grant)
    finally:
        entry.discard()


@pytest.mark.parametrize(
    "mode",
    [
        "detail",
        "playback",
        "album",
        "sleep",
        "replacement",
        "update",
        "retire",
        "before",
        "outage",
    ],
)
def test_range_loss_withdraws_replay(monkeypatch, mode):
    import requests

    from postcardscene.immich.media import Video
    from postcardscene.immich.schedule import candidate
    from postcardscene.rich_delivery import RichDelivery

    items = [Selection("a" * 64, "VIDEO", "album", album=k) for k in (ALBUM, OTHER)]
    owner, entry = active(*items)
    identity = (items[0].instance, row()["id"])
    grants = [admission.pin(owner, i, identity) for i in range(2)]
    entry.saved.mode = mode if mode in ("playback", "album") else "detail"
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
        plan.apply(target, server)
        server.launch(None, target.layers, {}, target.video, False, deadline)
        plan.finish_probe()
        plan.leases = {0: deadline.end}
        plan.next_check = {0: deadline.end}

        def request_range():
            with pytest.raises(requests.ConnectionError):
                requests.get(
                    server.url + "media", headers={"Range": "bytes=0-1"}, timeout=2
                )

        overlap = mode in ("update", "retire", "before", "outage")
        if overlap:
            overlap_renewal(plan, server.url, request_range, mode)
            assert plan.movie.reason == (None if mode == "outage" else "missing")
        else:
            request_range()
        if mode == "sleep":
            owner.schedule = SimpleNamespace(connection_epoch=None)
        if mode == "replacement":
            for walk in entry.membership.start(items, OWNER, 300, monotonic()):
                walk.accept(
                    dict(assets=dict(items=[row(type="VIDEO")], nextCursor=None)),
                    monotonic(),
                )
        if not overlap:
            plan.update(Mock(), server.url, lambda: False)
        assert not plan.movie.lease.value
        if mode == "sleep":
            owner.schedule.connection_epoch = 1
            plan.retire()
        valid = list(map(plan.valid, grants))
        replay = [bool(candidate(owner, i, exact=identity)) for i in range(2)]
        expected = [mode == "outage", mode in ("album", "outage")]
        assert (valid, replay) == (
            expected,
            [True, True] if mode in ("sleep", "replacement") else expected,
        )
    finally:
        server.close()
        plan.close()
        entry.discard()


def test_buffered_video_resumes_same_range_after_browser_stops_reading(tmp_path):
    from time import sleep

    import requests

    from postcardscene.immich.delivery import Movie
    from postcardscene.immich.media import Video
    from postcardscene.rich_delivery import RichDelivery

    data = bytes(range(251)) * 16000
    path = tmp_path / "movie.webm"
    path.write_bytes(data)
    item = Selection("a" * 64, "VIDEO", "album", album=ALBUM)
    deadline = rich_canvas.Deadline(12)
    asset = Asset.read(row(type="VIDEO"))
    grant = RangeGrant(SimpleNamespace(movie=path), item, asset.id, 0, deadline.end, 0)
    movie = Movie(
        grant,
        None,
        SimpleNamespace(value=deadline.end),
        asset,
        Video(len(data), "video/webm", None, None),
    )
    server = RichDelivery()
    try:
        server.launch(None, [], {}, movie, False, deadline)
        with requests.get(server.url + "media", stream=True, timeout=5) as response:
            # Chrome can buffer enough to stop reading beyond the upstream timeout.
            sleep(3.5)
            assert movie.reason is None
            assert response.content == data
    finally:
        server.close()


@pytest.mark.parametrize(
    "kind,failure", [("VIDEO", None), ("VIDEO", "server"), ("IMAGE", "missing")]
)
def test_refresh_preserves_only_continuously_authorized_layers(kind, failure):
    from postcardscene.immich.delivery import Movie

    item = Selection("a" * 64, kind, "album", album=ALBUM)
    owner, entry = active(item)
    asset = Asset.read(row(type=kind))
    grant = admission.pin(owner, 0, (item.instance, asset.id))
    plan = admission.Admission(owner, None)
    expiry = monotonic() + 40
    if kind == "VIDEO":
        plan.movie = Movie(grant, None, SimpleNamespace(value=expiry))
    plan.pins = {0: [(grant, asset)]}
    plan.leases = {0: expiry}
    plan.next_check = {0: expiry}

    def refresh():
        (walk,) = entry.membership.start([item], OWNER, 300, monotonic())
        walk.accept(
            dict(assets=dict(items=[row(type=kind)], nextCursor=None)), monotonic()
        )
        plan.update(Mock(), "scene", lambda: False)

    try:
        plan.update(Mock(), "scene", lambda: False)
        job = Mock(grant=grant, end=expiry)
        job.pipe.recv.return_value = failure or asset
        plan.renewals[0] = (monotonic(), 0, job)
        refresh()
        assert plan.leases[0] == (0 if failure else expiry)
        if plan.movie:
            assert plan.movie.lease.value == plan.leases[0]
        assert not plan.valid(grant)
        admission.withdraw(owner, grant, "missing")
        assert plan.valid(plan.pins[0][0][0])
        if failure:
            return
        entry.membership.withdraw(asset.id)
        refresh()
        assert not plan.movie.lease.value
    finally:
        plan.retire()
        entry.discard()
