"""Regression cases for preview, mixed admission and page publication."""

import json
from contextlib import nullcontext
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_immich import OTHER, OWNER, row, selection
from test_immich_playback import active
from test_immich_review import reviewing

from postcardscene.graphics._capability import Deadline
from postcardscene.immich import admission, api, preview
from postcardscene.immich.delivery import Grant


def folder():
    return selection(
        "folder", library=None, absolute=True, prefix=["Trips"], recursive=True
    )


def page(asset, cursor=None):
    return dict(assets=dict(items=[asset], nextCursor=cursor))


@pytest.mark.parametrize(
    "failure",
    ["query", "disagree", "moved", "offline", "server", "exact", "inconsistent"],
)
def test_preview_scope(monkeypatch, failure):
    item, album = folder(), selection("album", album=OTHER)
    owner, entry = active(item, album)
    review = reviewing(owner, entry)
    for walk in review.membership.start(entry.items, OWNER, 300, monotonic()):
        walk.accept(page(row()), monotonic())
    monkeypatch.setattr(preview, "selection", lambda request: (item, "image"))
    monkeypatch.setattr(api.Client, "verify", Mock(return_value=(OWNER, False)))
    moved = row("/Other/a.jpg", isOffline=failure == "offline")
    reads = {
        "inconsistent": [page(row()), page(row()), row("/Trips/Frame/b.jpg")],
        "disagree": [page(row()), page(row()), moved],
        "server": [api.Denied("server")],
        "exact": [page(row()), api.Denied("query")],
    }.get(failure, [page(row()), page(moved), moved])
    if failure == "query":
        monkeypatch.setattr(
            api.Client,
            "_response",
            lambda *args: nullcontext(SimpleNamespace(status_code=400)),
        )
    else:
        monkeypatch.setattr(api.Client, "_read", Mock(side_effect=reads))
    result = api.check(
        dict(origin="https://example.org", preview=dict(cell="0", pages=100)),
        [],
        b"",
        monotonic() + 5,
    )
    owner.test = dict(sample=True)
    owner.publish(
        "",
        SimpleNamespace(
            saved=entry.saved,
            started=monotonic(),
            result=json.loads(json.dumps(result)),
        ),
    )
    if failure == "inconsistent":
        assert result["reason"] == "invalid"
    for schedule in entry, review:
        assert bool(schedule.choose(item, monotonic())) == (
            failure in ("server", "inconsistent")
        )
        assert bool(schedule.choose(album, monotonic())) == (failure != "offline")
        if failure in ("query", "exact"):
            assert schedule.timers[item].reason == "query"


@pytest.mark.parametrize(
    "change",
    [
        dict(fileCreatedAt="2026-01-03T00:00:00Z"),
        dict(updatedAt="2026-01-03T00:00:00Z"),
        dict(originalPath="/Trips/Frame/b.jpg"),
        dict(originalPath="/Other/a.jpg"),
        dict(width=3),
        dict(type="VIDEO"),
        {},
    ],
)
def test_worker_pages(monkeypatch, change):
    item = folder()
    owner, entry = active(item)
    prior = entry.membership.current[item]
    free = owner.pages.free
    (walk,) = entry.membership.start([item], OWNER, 300, monotonic())
    first = row(fileCreatedAt="2026-01-02T00:00:00Z")
    monkeypatch.setattr(
        api.Client, "_read", Mock(side_effect=[page(first, "a"), page(first | change)])
    )
    for _ in range(2):
        result = api.check(
            dict(
                origin="https://example.org",
                continuation=json.loads(walk.request(monotonic())),
            ),
            [],
            b"",
            monotonic() + 5,
        )
        walk.accept(result, monotonic())
    assert walk.failed == ({item: "invalid"} if change else {})
    assert (entry.membership.current[item] is prior) == bool(change)
    assert owner.pages.free == free and entry.choose(item, monotonic())


@pytest.mark.parametrize("reason", ["query", "scope", "missing"])
def test_preview_does_not_revoke_newer_publication(reason):
    item = folder()
    owner, entry = active(item)
    review = reviewing(owner, entry)
    receipt = monotonic()
    started = monotonic()
    (walk,) = review.membership.start([item], OWNER, 300, started)
    walk.accept(page(row()), receipt)
    owner.test = dict(sample=True)
    result = dict(reason=reason, exact=(row()["id"], None), query_id=item.query_id)
    owner.publish(
        "", SimpleNamespace(saved=entry.saved, started=started, result=result)
    )
    assert not entry.choose(item, monotonic())
    assert review.choose(item, monotonic())


@pytest.mark.parametrize("reason", ["query", "scope"])
def test_inflight_shared_walk_preserves_independent_folder(reason):
    from postcardscene.immich.admission import observe

    item = folder()
    root = selection("folder", library=None, absolute=True, prefix=[], recursive=True)
    owner, entry = active(item, root)
    (walk,) = entry.membership.start(entry.items, OWNER, 300, monotonic())
    walk.request(monotonic())
    observe(owner, entry.saved, reason, row()["id"], item=item, started=monotonic())
    walk.accept(page(row()), monotonic())
    assert not entry.choose(item, monotonic())
    assert entry.choose(root, monotonic())


@pytest.mark.parametrize("failure", ["header", "dimensions", "decode"])
def test_mixed_strip_header_admission(tmp_path, monkeypatch, failure):
    from PIL import Image

    from postcardscene.filesystem_source import PathPolicy
    from postcardscene.graphics._capability import Deadline
    from postcardscene.image_frame_context import ImageSource
    from postcardscene.image_selection import SelectedImage
    from postcardscene.immich import admission
    from postcardscene.rich_delivery import RichDelivery
    from postcardscene.rich_review import cell_id
    from postcardscene.runtime.rich_canvas import Target

    item = selection("album", album=OTHER)
    owner, entry = active(item)
    reviewing(owner, entry)
    review = owner.review
    owner.policy = PathPolicy((tmp_path,))
    source = ImageSource(1, "local_directory", str(tmp_path), False)
    assets = {}
    cells = []
    for i, (name, height) in enumerate([("bad.jpg", 2000), ("valid.jpg", 1500)]):
        path = tmp_path / name
        if not i and failure == "header":
            path.write_bytes(b"invalid")
        else:
            Image.new(
                "RGB", (4000, height - int(not i and failure == "dimensions"))
            ).save(path)
            if not i and failure == "decode":
                path.write_bytes(path.read_bytes()[:1024])
                with Image.open(path) as image, pytest.raises(OSError):
                    image.load()
        stat = path.stat()
        cell = (name, stat.st_size, stat.st_mtime_ns, 4000, height)
        cells.append(cell)
        assets[name] = review.readers[7, i] = (
            SelectedImage(1, *cell, "landscape"),
            source,
        )
    review.local[7] = (None, cells)
    remote = Mock()
    remote.result.return_value = (
        api.Asset.read(row()),
        4000,
        4000,
        "image/jpeg",
        "fullsize",
        100,
    )
    monkeypatch.setattr(admission, "Transfer", Mock(return_value=remote))
    monkeypatch.setattr(review, "samples", lambda *args: [Mock()])
    review.check_scene([(0, "image", (1, 1)), (7, "photo_strip", (1, 2))], {0: item})
    expected = 0 if failure == "decode" else 1
    assert review.admitted == {"1/2": [cell_id(cells[expected])]}

    layer = dict(
        kind="photo_strip",
        assets=[
            dict(path=k, width=4000, height=v[0].display_height)
            for k, v in assets.items()
        ],
    )
    choice = SimpleNamespace(
        kind="image", widget_id=0, media=[(item.instance, row()["id"])]
    )
    target = Target(
        [dict(kind="image", assets=[]), layer], assets, False, remote={0: choice}
    )
    deadline = Deadline(8)
    delivery = RichDelivery()
    plan = admission.Admission(owner, deadline)
    try:
        delivery.prepare_local(owner.policy, assets, deadline)
        plan.apply(target, delivery)
        assert [a["path"] for a in layer["assets"]] == [cells[expected][0]]
        assert plan.remaining == expected * 2000000
    finally:
        delivery.close()
        plan.close()


class FailingGrant(Grant):
    def open(self, end):
        client = api.Client(dict(origin="https://example.org"), [], end)
        if self.saved.failure == "query":
            client._response = lambda *args: nullcontext(
                SimpleNamespace(status_code=400)
            )
        else:
            client._read = Mock(
                side_effect=[
                    page(row()),
                    row("/Other/a.jpg")
                    if self.saved.failure == "scope"
                    else api.Denied("missing"),
                ]
            )
        client.member(self.item, self.asset_id, OWNER)


@pytest.mark.parametrize("failure", ["query", "scope", "missing"])
@pytest.mark.parametrize("show", [True, False])
def test_queued_transfer_cannot_revoke_replacement(failure, show):
    item = folder()
    owner, entry = active(item)
    entry.saved.failure = failure
    review = reviewing(owner, entry)
    owner.review.expires = monotonic() + 15
    (walk,) = review.membership.start([item], OWNER, 300, monotonic())
    walk.accept(page(row()), monotonic())
    origin, peer = (review, entry) if show else (entry, review)
    grant = (
        next(owner.review.samples(item, "image"))
        if show
        else admission.pin(owner, 0, (item.instance, row()["id"]))
    )
    deadline = Deadline(10)
    job = admission.Transfer(FailingGrant(**vars(grant)), deadline.end)
    try:
        assert job.pipe.poll(5)
        (walk,) = peer.membership.start([item], OWNER, 300, monotonic())
        walk.accept(page(row()), monotonic())
        assert peer.choose(item, monotonic())
        assert job.result(deadline, owner) is None
        assert not origin.choose(item, monotonic())
        assert peer.choose(item, monotonic())
        assert peer.timers[item].reason != "query"
    finally:
        job.close()


def test_cancelled_preview_cannot_drain_queued_losses():
    from collections import deque
    from threading import Event

    item = folder()
    owner, entry = active(item)
    owner.test = dict(sample=True)
    job = owner.jobs[""] = SimpleNamespace(
        saved=entry.saved,
        started=monotonic(),
        cancel=Event(),
        epoch=0,
        thread=Mock(),
        losses=deque([("missing", row()["id"], None)]),
    )
    owner.cancel_test()
    assert job.cancel.is_set()
    owner.collect()
    assert entry.choose(item, monotonic())


@pytest.mark.parametrize("event", ["cancel", "sleep", "auth"])
def test_show_failure_respects_current_authority(event):
    from threading import Event

    item = folder()
    owner, entry = active(item)
    review = reviewing(owner, entry)
    (walk,) = review.membership.start([item], OWNER, 300, monotonic())
    walk.accept(page(row()), monotonic())
    grant = next(owner.review.samples(item, "image"))
    owner.test = dict(sample=True, saved=entry.saved)
    preview_job = owner.jobs[""] = SimpleNamespace(cancel=Event())
    if event == "cancel":
        owner.review.expires = 0
    if event == "sleep":
        owner.schedule = SimpleNamespace(connection_epoch=None)
    admission.withdraw(owner, grant, "auth")
    assert bool(entry.choose(item, monotonic())) == (event != "auth")
    assert preview_job.cancel.is_set() == (event == "auth")
    if event == "auth":
        assert not review.choose(item, monotonic())
        assert owner.review.state == "unavailable" and owner.test is None
