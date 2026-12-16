"""Grouped control operations against the real disposable reader."""

import base64
import io
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from PIL import Image
from sqlalchemy import select
from test_display_planner import step
from test_mounted_photos import mounted_worker
from test_photo_drafts import LOCAL
from test_photo_drafts import book as book
from test_photo_setup import listener as listener

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene import photo_drafts
from postcardscene.catalog import MediaCatalogState
from postcardscene.catalog_reconciliation import reconcile_filesystem_source
from postcardscene.display_planner import DisplayPlanner
from postcardscene.photo_drafts import Conflict, StorageError
from postcardscene.photo_overlap import GroupFailure
from postcardscene.runtime import photo_listener
from postcardscene.settings import read_playback_settings


def named(book):
    return book.rename(book.create().summary, "Album").summary


def photo(path):
    Image.new("RGB", (24, 32), "red").save(path)


def direct(catalog):
    db, identity, root, policy = catalog
    with db.transaction() as session:
        source = d.get_source(session, identity)
        source.configuration = dict(path=str(root), recursive=False)
    photo(root / "available.jpg")
    reconcile_filesystem_source(db, identity, policy)


@pytest.mark.parametrize("whole_first", [True, False])
def test_partial_exact_retention_and_return(catalog, book, listener, whole_first):
    db, source, root, policy = catalog
    direct(catalog)
    picks = ("available.jpg", "missing.jpg")
    order = (None, picks) if whole_first else (picks, None)
    expected = named(book)
    for names in order:
        expected = book.add(expected, LOCAL, str(root), picks=names).summary
    initial = guided.preview(book, expected)
    (pair,) = initial.comparisons
    assert pair.status == "partial" and not initial.proof
    assert pair.covered == picks[:1]
    with pytest.raises(d.DomainError):
        guided.decide(book, expected, pair, "broader")
    draft = guided.decide(book, expected, pair, "both")
    reviewed = guided.preview(book, draft.summary)
    assert len(reviewed.samples) == 2 and reviewed.proof
    target, _ = guided.save(book, draft.summary, reviewed.proof)
    saved, proof = guided.saved_review(book, target)
    assert [g.saved.choices.picks for g in saved.groups] == list(order)
    assert saved.groups[pair.narrow].unavailable == ("missing.jpg",)
    guided.show(book, target, proof)
    current, _ = guided.saved_review(book, target)
    assert current.active == target
    duplicate = book.create(copy=current)
    assert duplicate.content.groups == draft.content.groups
    book.delete(duplicate.summary)
    (root / "available.jpg").rename(root / "other.jpg")
    with pytest.raises(guided.ConfirmationError):
        guided.show(book, target, guided.saved_review(book, target)[1])
    (root / "other.jpg").rename(root / "available.jpg")
    photo(root / "missing.jpg")
    reconcile_filesystem_source(db, source, policy)
    updated, _ = guided.saved_review(book, target)
    assert {row[0] for row in updated.groups[pair.narrow].candidates} == set(picks)
    planner = DisplayPlanner(db)
    turns = [step(planner) for _ in range(4)]
    assert [turn.membership_id for turn in turns] == [
        g.saved.membership_id for g in saved.groups
    ] * 2
    assert [turn.media[0][1] for turn in turns[pair.narrow :: 2]] == list(picks)
    with db.transaction(write=True) as session:
        d.get_widget(session, saved.groups[0].saved.widget_id).configuration = {
            "fit": "cover"
        }
    with pytest.raises(Conflict):
        book.create(copy=guided.saved_review(book, target)[0])


def test_first_use_mixed_rollback_and_retry(catalog, book, listener, monkeypatch):
    db, identity, root, _ = catalog
    with db.transaction() as session:
        d.remove_source(session, identity)
    share = root / "share"
    share.mkdir()
    photo(share / "x.jpg")
    photo(root / "sibling.jpg")
    photo(root / "last.jpg")
    names = tuple(f"{i}.jpg" for i in range(100)) + ("last.jpg",)
    local = book.add(named(book), LOCAL, str(root), picks=names)
    draft = book.add(local.summary, "mounted_directory", str(share))
    with pytest.raises(GroupFailure, match="unavailable") as error:
        guided.preview(book, draft.summary)
    assert error.value.index == 1
    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    result = guided.preview(book, draft.summary)
    assert [row[0][0] for row in result.samples] == ["last.jpg", "x.jpg"]
    assert Image.open(io.BytesIO(base64.b64decode(result.samples[0][1]))).size == (
        320,
        180,
    )
    limit = 4 << 30
    sizes = iter((limit, limit + 4096, limit - 4096, limit))
    measure = photo_drafts.database_bytes

    def boundary(session):
        assert measure(session) > 0
        size = next(sizes)
        if session.scalar(select(d.Sequence)):
            assert session.scalar(select(photo_drafts.PhotoDraft)) is None
            assert len(session.scalars(select(MediaCatalogState)).all()) == 2
        return size

    monkeypatch.setattr(photo_drafts, "database_bytes", boundary)
    with pytest.raises(StorageError):
        guided.save(book, draft.summary, result.proof)
    assert book.resume(draft.summary.id) == draft
    with db.transaction() as session:
        for model in [d.Source, d.Widget, d.Scene, d.Sequence, MediaCatalogState]:
            assert session.scalar(select(model)) is None
    target, _ = guided.save(book, draft.summary, result.proof)
    saved, _ = guided.saved_review(book, target)
    assert saved.active is None and all(item.reason for item in saved.groups)
    assert set(saved.groups[0].saved.choices.picks) == set(names)
    assert not book.page()
    with pytest.raises(Conflict):
        guided.save(book, draft.summary, result.proof)


@pytest.mark.parametrize("reverse", [False, True])
def test_recursive_consolidation_and_removal(book, catalog, listener, reverse):
    root = catalog[2]
    coast = root / "Coast"
    nested = coast / "May"
    other = root / "Coastline"
    nested.mkdir(parents=True)
    other.mkdir()
    photo(nested / "a.png")
    photo(other / "b.png")
    paths = [coast, other, nested]
    expected = named(book)
    for folder in paths[:: -1 if reverse else 1]:
        expected = book.add(
            expected, LOCAL, str(folder), recursive=folder == coast
        ).summary
    (pair,) = guided.compare(book, expected)
    assert pair.status == "proven"
    accepted = guided.decide(book, expected, pair, "broader")
    assert [g.folder.path for g in guided.preview(book, accepted.summary).groups] == [
        str(coast),
        str(other),
    ]
    restored = book.remove(accepted.summary, pair.broad)
    assert not restored.content.decisions
    assert str(nested) in {g.folder.path for g in restored.content.groups}


def test_recreated_source_before_preview_and_in_writer(
    book, catalog, listener, monkeypatch
):
    db, identity, root, policy = catalog
    direct(catalog)
    draft = book.add(named(book), LOCAL, str(root))
    result = guided.preview(book, draft.summary)
    original = book.writer

    def replace_before_commit(**options):
        with db.transaction() as session:
            d.remove_source(session, identity)
            assert (
                d.create_source(
                    session,
                    name="Photos",
                    kind=LOCAL,
                    configuration=dict(path=str(root), recursive=False),
                ).id
                == identity
            )
        reconcile_filesystem_source(db, identity, policy)
        return original(**options)

    with monkeypatch.context() as patch:
        patch.setattr(book, "writer", replace_before_commit)
        with pytest.raises(Conflict):
            guided.save(book, draft.summary, result.proof)
    assert book.resume(draft.summary.id).conflicts == (0,)
    with pytest.raises(Conflict):
        guided.preview(book, draft.summary)
    removed = book.remove(draft.summary, 0)
    fresh = book.add(removed.summary, LOCAL, str(root))
    assert fresh.content.groups != draft.content.groups and not fresh.conflicts


@pytest.mark.parametrize("race", ["save", "change", "rename", "delete", "preview"])
def test_late_results_and_consumption(book, catalog, listener, monkeypatch, race):
    db, _, root, _ = catalog
    photo(root / "one.png")
    draft = book.add(named(book), LOCAL, str(root))
    expected = draft.summary
    proof = guided.preview(book, expected).proof
    # Pause after IPC and before revalidation. Both callers use independent transactions.
    original = guided.probe_groups
    barrier = Barrier(2, timeout=10)

    def delayed(*args):
        samples = original(*args)
        barrier.wait()
        barrier.wait()
        return samples

    monkeypatch.setattr(guided, "probe_groups", delayed)
    with ThreadPoolExecutor(1) as pool:
        future = (
            pool.submit(guided.preview, book, expected)
            if race == "preview"
            else pool.submit(guided.save, book, expected, proof)
        )
        barrier.wait()
        monkeypatch.setattr(guided, "probe_groups", original)
        if race == "save":
            guided.save(book, expected, proof)
        elif race == "delete":
            book.delete(expected)
        elif race == "rename":
            book.rename(expected, "renamed")
        else:
            book.change(expected, seconds="?")
        barrier.wait()
        with pytest.raises(Conflict):
            future.result()
    with db.transaction() as session:
        assert len(session.scalars(select(d.Sequence)).all()) == int(race == "save")
        assert read_playback_settings(session).active_sequence_id is None


@pytest.mark.parametrize("whole_first", [False, True])
def test_review_checks_covered_names_beyond_sample(
    book, catalog, listener, whole_first
):
    db, identity, root, policy = catalog
    direct(catalog)
    names = tuple(f"{i}.jpg" for i in range(10))
    for name in names:
        photo(root / name)
    reconcile_filesystem_source(db, identity, policy)
    expected = named(book)
    for picks in (None, names) if whole_first else (names, None):
        expected = book.add(expected, LOCAL, str(root), picks=picks).summary
    (pair,) = guided.compare(book, expected)
    assert pair.covered == names and pair.status == "proven"
    accepted = guided.decide(book, expected, pair, "broader")
    with pytest.raises(Conflict):
        guided.decide(book, accepted.summary, pair, "narrower")
    result = guided.preview(book, accepted.summary)
    assert len(result.samples) == 1 and result.groups[0].picks is None
    (root / names[-1]).rename(root / "away")
    with pytest.raises(Conflict):
        guided.save(book, accepted.summary, result.proof)
    reconcile_filesystem_source(db, identity, policy)
    changed = guided.preview(book, book.resume(accepted.summary.id).summary)
    assert not changed.proof and changed.comparisons[0].status == "partial"
    kept = guided.decide(book, changed.summary, changed.comparisons[0], "narrower")
    assert [g.picks for g in kept.content.groups] == [names]


def test_uncertain_provisional_overlap_and_last_removal(book, catalog, listener):
    root = catalog[2]
    photo(root / "pick.jpg")
    first = book.add(named(book), LOCAL, str(root), picks=["pick.jpg"])
    again = book.add(first.summary, LOCAL, str(root), picks=["pick.jpg"])
    assert again.content == first.content
    both = book.add(again.summary, LOCAL, str(root))
    result = guided.preview(book, both.summary)
    assert result.proof and len(result.groups) == 2
    assert not Image.open(io.BytesIO(base64.b64decode(result.samples[0][1]))).getpixel(
        (0, 0)
    )[0]
    # No durable decision exists for uncertain overlap. Even a successful
    # intervening observation must prevent reuse when the first file returns.
    pick = root / "pick.jpg"
    original = pick.rename(root.parent / "original.jpg")
    Image.new("RGB", (32, 24), "blue").save(pick)
    assert guided.preview(book, both.summary).proof
    original.replace(pick)
    with pytest.raises(Conflict):
        guided.save(book, both.summary, result.proof)
    fill = book.change(both.summary, fit="cover")
    filled = guided.preview(book, fill.summary)
    assert (
        Image.open(io.BytesIO(base64.b64decode(filled.samples[0][1]))).getpixel((0, 0))[
            0
        ]
        > 240
    )
    with pytest.raises(Conflict):
        guided.save(book, fill.summary, result.proof)
    assert result.comparisons[0].status == "uncertain"
    exact = book.remove(fill.summary, 1)
    empty = book.remove(exact.summary, 0, "pick.jpg")
    assert not empty.content.groups
    with pytest.raises(d.DomainError):
        guided.preview(book, empty.summary)


def declare_mount(db, root):
    with db.transaction(write=True) as session:
        return d.create_source(
            session,
            name="NAS",
            kind="mounted_directory",
            configuration=dict(path=str(root), recursive=False),
        ).id


def test_local_entry_respects_declared_mount(book, catalog, listener, monkeypatch):
    db, _, root, _ = catalog
    share = root / "share"
    child = share / "child"
    child.mkdir(parents=True)
    photo(child / "decoy.jpg")
    draft = book.add(named(book), LOCAL, str(child))
    review = guided.preview(book, draft.summary)
    writer = book.writer
    with monkeypatch.context() as patch:

        def declare_before_write(**options):
            declare_mount(db, share)
            return writer(**options)

        patch.setattr(book, "writer", declare_before_write)
        with pytest.raises(Conflict):
            guided.save(book, draft.summary, review.proof)
    assert book.resume(draft.summary.id).conflicts == (0,)
    fresh = named(book)
    for path in (share, child):
        with pytest.raises(Conflict):
            book.add(fresh, LOCAL, str(path))
    sibling = root / "share2"
    sibling.mkdir()
    photo(sibling / "ok.jpg")
    local = book.add(fresh, LOCAL, str(sibling))
    assert guided.preview(book, local.summary).proof


def test_late_binding_survives_replacement(book, catalog, listener):
    db, identity, root, policy = catalog
    draft = book.add(named(book), LOCAL, str(root))
    assert draft.content.groups[0].folder.instance is None
    direct(catalog)
    review = guided.preview(book, draft.summary)
    with db.transaction(write=True) as session:
        d.remove_source(session, identity)
        assert (
            d.create_source(
                session,
                name="Replacement",
                kind=LOCAL,
                configuration=dict(path=str(root), recursive=False),
            ).id
            == identity
        )
    reconcile_filesystem_source(db, identity, policy)
    current = book.resume(draft.summary.id)
    assert current.conflicts == (0,)
    assert current.summary == review.summary != draft.summary
    with pytest.raises(Conflict):
        guided.preview(book, current.summary)
    with pytest.raises(Conflict):
        book.rename(draft.summary, "stale")
    removed = book.remove(current.summary, 0)
    fresh = book.add(removed.summary, LOCAL, str(root))
    assert guided.preview(book, fresh.summary).proof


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


def test_late_binding_loses_to_rename(book, catalog, monkeypatch):
    draft = book.add(named(book), LOCAL, str(catalog[2]))
    direct(catalog)
    writer = book.writer

    def rename_before_pin(**options):
        monkeypatch.setattr(book, "writer", writer)
        book.rename(draft.summary, "New title")
        return writer(**options)

    monkeypatch.setattr(book, "writer", rename_before_pin)
    with pytest.raises(Conflict):
        guided.compare(book, draft.summary)
    current = book.resume(draft.summary.id)
    assert current.summary.name == "New title"
    assert current.content.groups == draft.content.groups


@pytest.mark.parametrize("stage", ["review", "show", "writer"])
def test_saved_local_rechecks_mount(book, catalog, listener, monkeypatch, stage):
    db, _, root, _ = catalog
    direct(catalog)
    draft = book.add(named(book), LOCAL, str(root))
    target, _ = guided.save(
        book, draft.summary, guided.preview(book, draft.summary).proof
    )
    if stage == "review":
        declare_mount(db, root)
        with pytest.raises(Conflict):
            guided.saved_review(book, target)
        return
    saved, proof = guided.saved_review(book, target)
    if stage == "show":
        declare_mount(db, root)
    else:
        check = guided.check_batch

        def declare_after_check(*args):
            result = check(*args)
            assert result
            declare_mount(db, root)
            return result

        monkeypatch.setattr(guided, "check_batch", declare_after_check)
    with pytest.raises((Conflict, guided.ConfirmationError)):
        guided.show(book, target, proof)
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id == saved.active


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
        with db.transaction(write=True) as session:
            d.update_source(
                session,
                source,
                name="Photos",
                kind=LOCAL,
                configuration=dict(path=str(root), recursive=False),
                enabled=enabled,
            )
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
                with db.transaction(write=True) as session:
                    d.update_source(
                        session, source, name="Photos", kind=LOCAL,
                        configuration=dict(path=str(root), recursive=False),
                        enabled=enabled,
                    )
                if not enabled:
                    assert book.resume(expected.id).conflicts
            reconcile_filesystem_source(db, source, policy)
        winner = guided.preview(book, current)
        return samples

    winner = None
    monkeypatch.setattr(guided, "probe_groups", delayed)
    with pytest.raises(Conflict):
        guided.preview(book, expected)
    if kind == "proof":
        guided.save(book, winner.summary, winner.proof)
    else:
        guided.decide(book, winner.summary, winner.comparisons[0], "both")
