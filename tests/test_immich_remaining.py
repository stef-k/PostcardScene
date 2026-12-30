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

from postcardscene.immich import api, preview


def folder():
    return selection(
        "folder", library=None, absolute=True, prefix=["Trips"], recursive=True
    )


def page(asset, cursor=None):
    return dict(assets=dict(items=[asset], nextCursor=cursor))


@pytest.mark.parametrize("failure", ["query", "moved", "offline", "server", "exact"])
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
        "", SimpleNamespace(saved=entry.saved, result=json.loads(json.dumps(result)))
    )
    for schedule in entry, review:
        assert bool(schedule.choose(item, monotonic())) == (failure == "server")
        assert bool(schedule.choose(album, monotonic())) == (failure != "offline")
        if failure in ("query", "exact"):
            assert schedule.timers[item].reason == "query"


@pytest.mark.parametrize(
    "change",
    [
        dict(fileCreatedAt="2026-01-03T00:00:00Z"),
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
    started = monotonic()
    (walk,) = review.membership.start([item], OWNER, 300, started)
    walk.accept(page(row()), monotonic())
    owner.test = dict(sample=True)
    result = dict(reason=reason, exact=(row()["id"], None), query_id=item.query_id)
    owner.publish(
        "", SimpleNamespace(saved=entry.saved, result=result, started=started)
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
    observe(owner, entry.saved, reason, row()["id"], item=item)
    walk.accept(page(row()), monotonic())
    assert not entry.choose(item, monotonic())
    assert entry.choose(root, monotonic())
