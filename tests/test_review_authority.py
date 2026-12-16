"""Review authority through overlapping media checks, edits and recovery."""

import pytest
from test_guided_photos import direct, named, photo
from test_photo_drafts import LOCAL
from test_photo_drafts import book as book
from test_photo_setup import listener as listener

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene.catalog_reconciliation import reconcile_filesystem_source
from postcardscene.photo_drafts import Conflict
from postcardscene.photo_overlap import GroupFailure


def set_enabled(db, source, root, enabled):
    with db.transaction(write=True) as session:
        d.update_source(
            session,
            source,
            name="Photos",
            kind=LOCAL,
            configuration=dict(path=str(root), recursive=False),
            enabled=enabled,
        )


def overlap_draft(book, catalog):
    db, source, root, policy = catalog
    direct(catalog)
    photo(root / "second.jpg")
    reconcile_filesystem_source(db, source, policy)
    whole = book.add(named(book), LOCAL, str(root))
    return book.add(
        whole.summary, LOCAL, str(root), picks=("available.jpg", "second.jpg")
    )


@pytest.mark.parametrize("change", ["live", "refresh", "writer"])
def test_restored_overlap_requires_new_decision(
    book, catalog, listener, monkeypatch, change
):
    db, identity, root, policy = catalog
    draft = overlap_draft(book, catalog)
    (pair,) = guided.compare(book, draft.summary)
    accepted = guided.decide(book, draft.summary, pair, "broader")
    review = guided.preview(book, accepted.summary)

    def lose_coverage():
        (root / "second.jpg").rename(root / "away")
        if change != "live":
            reconcile_filesystem_source(db, identity, policy)

    if change == "refresh":
        lose_coverage()
        changed = guided.preview(book, accepted.summary)
        assert not changed.proof and changed.comparisons[0].status == "partial"
        assert changed.summary != accepted.summary
    else:
        writer = book.writer

        def refresh_before_conversion(**options):
            patch.setattr(book, "writer", writer)
            lose_coverage()
            return writer(**options)

        with monkeypatch.context() as patch:
            if change == "writer":
                patch.setattr(book, "writer", refresh_before_conversion)
            else:
                lose_coverage()
            with pytest.raises(Conflict):
                guided.save(book, accepted.summary, review.proof)
    (root / "away").rename(root / "second.jpg")
    if change != "live":
        reconcile_filesystem_source(db, identity, policy)
    with pytest.raises(Conflict):
        guided.save(book, accepted.summary, review.proof)
    resumed = book.resume(draft.summary.id)
    assert not resumed.content.decisions
    renewed = guided.preview(book, resumed.summary)
    assert not renewed.proof and len(renewed.groups) == 2
    fresh = guided.decide(book, resumed.summary, renewed.comparisons[0], "broader")
    guided.save(book, fresh.summary, guided.preview(book, fresh.summary).proof)


@pytest.mark.parametrize("case", ["empty", "later", "ticket", "rename", "autosave"])
def test_interrupted_overlap_review(book, catalog, listener, monkeypatch, case):
    db, source, root, policy = catalog
    direct(catalog)
    photo(root / "second.jpg")
    reconcile_filesystem_source(db, source, policy)
    whole = book.add(named(book), LOCAL, str(root))
    draft = book.add(
        whole.summary, LOCAL, str(root), picks=("second.jpg", "available.jpg")
    )
    if case == "later":
        extra = root / "extra"
        extra.mkdir()
        photo(extra / "last.jpg")
        draft = book.add(draft.summary, LOCAL, str(extra))
    (pair,) = guided.compare(book, draft.summary)
    if case != "ticket":
        draft = guided.decide(book, draft.summary, pair, "both")
    expected = draft.summary
    review = guided.preview(book, expected)
    (root / "second.jpg").rename(root.parent / "away")
    if case == "empty":
        (root / "available.jpg").rename(root.parent / "other")
    if case == "later":
        (extra / "last.jpg").rename(root / "last")
    if case in ("rename", "autosave"):
        probe = guided.probe_groups

        def race(*args):
            result = probe(*args)
            if case == "rename":
                book.rename(expected, "Winner")
            else:
                book.change(expected, seconds="17")
            return result

        monkeypatch.setattr(guided, "probe_groups", race)
    with pytest.raises(GroupFailure if case in ("empty", "later") else Conflict):
        guided.preview(book, expected)
    if case in ("rename", "autosave"):
        monkeypatch.setattr(guided, "probe_groups", probe)
    (root.parent / "away").rename(root / "second.jpg")
    if case == "empty":
        (root.parent / "other").rename(root / "available.jpg")
    if case == "later":
        (root / "last").rename(extra / "last.jpg")
    current = book.resume(expected.id)
    if case == "rename":
        assert current.content.name == "Winner"
    if case == "autosave":
        assert current.content.seconds == "17"
    assert not current.content.decisions
    renewed = guided.preview(book, current.summary)
    assert not renewed.proof
    with pytest.raises(Conflict):
        guided.decide(book, expected, review.comparisons[0], "both")
    if review.proof:
        with pytest.raises(Conflict):
            guided.save(book, expected, review.proof)


@pytest.mark.parametrize(
    "case", ["disagreement", "interrupted", "partial", "unchanged"]
)
def test_decision_committed_during_validation(
    book, catalog, listener, monkeypatch, case
):
    db, source, root, policy = catalog
    draft = overlap_draft(book, catalog)
    if case == "interrupted":
        # A later, independent pair is untouched by failure in the first group.
        extra = root / "extra"
        nested = extra / "nested"
        nested.mkdir(parents=True)
        photo(nested / "other.jpg")
        draft = book.add(draft.summary, LOCAL, str(extra), recursive=True)
        draft = book.add(draft.summary, LOCAL, str(nested))
        _, other = guided.compare(book, draft.summary)
        draft = guided.decide(book, draft.summary, other, "both")
    pair = guided.compare(book, draft.summary)[0]
    probe = guided.probe_groups

    def decide_during_probe(*args):
        accepted = guided.decide(book, draft.summary, pair, "broader")
        book.rename(accepted.summary, "Winner")
        return probe(*args)

    missing = [] if case == "unchanged" else ["second.jpg"]
    if case == "interrupted":
        missing.append("available.jpg")
    for name in missing:
        (root / name).rename(root.parent / name)
    if case == "partial":
        reconcile_filesystem_source(db, source, policy)
    with monkeypatch.context() as patch:
        patch.setattr(guided, "probe_groups", decide_during_probe)
        with pytest.raises(GroupFailure if case == "interrupted" else Conflict):
            guided.preview(book, draft.summary)
    for name in missing:
        (root.parent / name).rename(root / name)
    reconcile_filesystem_source(db, source, policy)
    current = book.resume(draft.summary.id)
    assert current.summary.name == "Winner"
    assert current.content.groups == draft.content.groups
    renewed = guided.preview(book, current.summary)
    if case == "unchanged":
        assert renewed.proof and len(renewed.groups) == 1
        return
    assert not renewed.proof and current.content.decisions == draft.content.decisions
    fresh = guided.decide(book, current.summary, renewed.comparisons[0], "broader")
    guided.save(book, fresh.summary, guided.preview(book, fresh.summary).proof)


@pytest.mark.parametrize(
    "authority", ["proof", "ticket", "decision", "rename", "decide"]
)
def test_binding_conflict_retires_authority(book, catalog, listener, authority):
    db, source, root, policy = catalog
    draft = overlap_draft(book, catalog)
    if authority == "proof":
        draft = book.remove(draft.summary, 1)
    if authority in ("decision", "rename", "decide"):
        (pair,) = guided.compare(book, draft.summary)
        draft = guided.decide(book, draft.summary, pair, "broader")
    review = guided.preview(book, draft.summary)
    for enabled in (False, True):
        set_enabled(db, source, root, enabled)
        if not enabled:
            if authority == "rename":
                draft = book.rename(draft.summary, "Retained")
                assert draft.conflicts and not draft.content.decisions
            elif authority == "decide":
                with pytest.raises(Conflict):
                    guided.decide(book, draft.summary, review.comparisons[0], "both")
            else:
                assert book.resume(draft.summary.id).conflicts
    reconcile_filesystem_source(db, source, policy)
    current = book.resume(draft.summary.id)
    assert not current.conflicts and current.content.groups == draft.content.groups
    if authority == "ticket":
        with pytest.raises(Conflict):
            guided.decide(book, draft.summary, review.comparisons[0], "both")
    else:
        with pytest.raises(Conflict):
            guided.save(book, draft.summary, review.proof)
    assert not current.content.decisions
    renewed = guided.preview(book, current.summary)
    assert bool(renewed.proof) == (authority == "proof")


@pytest.mark.parametrize("kind", ["ticket", "proof"])
@pytest.mark.parametrize("event", ["resume", "failure", "rename"])
def test_delayed_review_authority(book, catalog, listener, monkeypatch, kind, event):
    db, source, root, policy = catalog
    draft = overlap_draft(book, catalog)
    if kind == "proof":
        draft = book.remove(draft.summary, 1)
    probe = guided.probe_groups
    expected = draft.summary
    if event == "resume":
        guided.preview(book, expected)

    def delayed(*args):
        nonlocal winner
        samples = probe(*args)
        monkeypatch.setattr(guided, "probe_groups", probe)
        current = expected
        if event == "rename":
            current = book.rename(expected, "Winner").summary
        elif event == "failure":
            root.rename(root.parent / "away")
            with pytest.raises(GroupFailure):
                guided.preview(book, expected)
            (root.parent / "away").rename(root)
        else:
            for enabled in (False, True):
                set_enabled(db, source, root, enabled)
                if not enabled:
                    assert book.resume(expected.id).conflicts
            reconcile_filesystem_source(db, source, policy)
            return samples
        winner = guided.preview(book, current)
        return samples

    winner = None
    monkeypatch.setattr(guided, "probe_groups", delayed)
    with pytest.raises(Conflict):
        guided.preview(book, expected)
    if event == "resume":
        winner = guided.preview(book, expected)
    if event == "rename":
        assert book.resume(expected.id).summary == winner.summary
    if kind == "proof":
        guided.save(book, winner.summary, winner.proof)
    else:
        guided.decide(book, winner.summary, winner.comparisons[0], "both")


def test_stale_conversion_preserves_new_proof(book, catalog, listener, monkeypatch):
    draft = overlap_draft(book, catalog)
    expected = book.remove(draft.summary, 1).summary
    proof = guided.preview(book, expected).proof
    writer = book.writer
    winner = None

    def before_conversion(**options):
        nonlocal winner
        monkeypatch.setattr(book, "writer", writer)
        edited = book.change(expected, seconds="17")
        winner = guided.preview(book, edited.summary)
        return writer(**options)

    monkeypatch.setattr(book, "writer", before_conversion)
    with pytest.raises(Conflict):
        guided.save(book, expected, proof)
    assert book.resume(expected.id).content.seconds == "17"
    guided.save(book, winner.summary, winner.proof)


@pytest.mark.parametrize("reviewed", [False, True])
@pytest.mark.parametrize("changed", [False, True])
def test_parallel_preview_evidence(
    book, catalog, listener, monkeypatch, changed, reviewed
):
    root = catalog[2]
    path = root / "one.jpg"
    photo(path)
    expected = book.add(named(book), LOCAL, str(root)).summary
    initial = guided.preview(book, expected) if reviewed else None
    probe = guided.probe_groups
    winner = None

    def delayed(*args):
        nonlocal winner
        samples = probe(*args)
        monkeypatch.setattr(guided, "probe_groups", probe)
        if changed:
            path.rename(root.parent / "original")
            photo(root / "two.jpg")
        winner = guided.preview(book, expected)
        return samples

    monkeypatch.setattr(guided, "probe_groups", delayed)
    if changed:
        with pytest.raises(Conflict):
            guided.preview(book, expected)
    else:
        assert guided.preview(book, expected).proof == winner.proof
    if initial:
        assert (winner.proof != initial.proof) == changed
    guided.save(book, expected, winner.proof)


@pytest.mark.parametrize("removed", [False, True])
def test_late_failure_only_retires_surviving_group(
    book, catalog, listener, monkeypatch, removed
):
    root = catalog[2]
    first = root / "first"
    first.mkdir()
    photo(first / "one.jpg")
    photo(root / "two.jpg")
    draft = book.add(named(book), LOCAL, str(first))
    expected = book.add(draft.summary, LOCAL, str(root)).summary
    probe = guided.probe_groups
    winner = None

    def delayed_failure(*args):
        nonlocal winner
        monkeypatch.setattr(guided, "probe_groups", probe)
        first.rename(root / "away")
        try:
            return probe(*args)
        except GroupFailure:
            (root / "away").rename(first)
            edited = (
                book.remove(expected, 0) if removed else book.rename(expected, "Winner")
            )
            winner = guided.preview(book, edited.summary)
            raise

    monkeypatch.setattr(guided, "probe_groups", delayed_failure)
    with pytest.raises(GroupFailure):
        guided.preview(book, expected)
    assert book.resume(expected.id).summary == winner.summary
    if not removed:
        with pytest.raises(Conflict):
            guided.save(book, winner.summary, winner.proof)
        winner = guided.preview(book, winner.summary)
    guided.save(book, winner.summary, winner.proof)
