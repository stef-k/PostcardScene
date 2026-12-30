"""Cross-schedule observations and Show admission."""

from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_immich import ALBUM, OTHER, OWNER, row, selection
from test_immich_playback import active

from postcardscene.immich import admission, api, preview
from postcardscene.immich.activation import Review
from postcardscene.immich.schedule import Schedule


def reviewing(owner, entry):
    owner.review = Review(
        owner, dict(owner="editor", login="session", show=1, digest="draft")
    )
    schedule = Schedule(entry.saved, entry.items, owner.pages, monotonic())
    owner.review.entries[entry.saved.instance] = schedule
    return schedule


@pytest.mark.parametrize("global_loss", [False, True])
def test_preview_loss_survives_successful_second_sample(monkeypatch, global_loss):
    item = selection(
        "individual", picks=[dict(asset=row(n=n)["id"], album=ALBUM) for n in (5, 6)]
    )
    other = selection("album", album=OTHER)
    owner, entry = active(item, other)
    review = reviewing(owner, entry)
    for walk in review.membership.start(entry.items, OWNER, 300, monotonic()):
        for n in range(5, 5 + (len(walk.picks) or 1)):
            walk.accept(
                dict(assets=dict(items=[row(n=n)], nextCursor=None)), monotonic()
            )
    grant = admission.pin(owner, 0, (item.instance, row()["id"]))
    monkeypatch.setattr(preview, "selection", lambda request: (item, "image"))
    monkeypatch.setattr(
        preview, "photo", lambda *a, **kw: SimpleNamespace(data=b"x", width=1, height=1)
    )
    monkeypatch.setattr(api.Client, "verify", Mock(return_value=(OWNER, False)))
    first = [row(isTrashed=True)] if global_loss else []
    monkeypatch.setattr(
        api.Client,
        "_read",
        Mock(
            side_effect=[
                dict(assets=dict(items=items, nextCursor=None))
                for items in (first, [row(n=6)])
            ]
        ),
    )
    monkeypatch.setattr(
        api.Client, "member", Mock(return_value=api.Asset.read(row(n=6)))
    )
    result = api.check(
        dict(origin="https://example.org", preview=dict(cell="0", pages=100)),
        [],
        b"",
        monotonic() + 5,
    )
    owner.test = dict(sample=True)
    owner.publish("", SimpleNamespace(saved=entry.saved, result=result))
    assert result["reason"] == "ok" and not admission.authorized(owner, grant)
    for schedule in entry, review:
        assert schedule.choose(item, monotonic()).identity[1] == row(n=6)["id"]
        assert bool(schedule.choose(other, monotonic())) != global_loss
