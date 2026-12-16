"""Multi-Source composition, catalog and planner contracts. No live NAS."""

import pytest
from PIL import Image
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from test_display_planner import step

from postcardscene import domain as d
from postcardscene.catalog import MediaCatalogState, MediaItem
from postcardscene.catalog_reconciliation import reconcile_filesystem_source
from postcardscene.catalog_requests import queue_catalog_refresh
from postcardscene.display_planner import DisplayPlanner, PlanStatus
from postcardscene.filesystem_source import PathPolicy
from postcardscene.persistence import Database
from postcardscene.photo_groups import Group, approved_folder, review_groups
from postcardscene.photo_picks import MAX_MEMBERS
from postcardscene.presentations import (
    ConfirmationError,
    activate_review,
    review_saved,
    save_groups,
)
from postcardscene.settings import read_playback_settings, set_active_sequence


def catalog_photo(source, name):
    return MediaItem(
        source_id=source,
        relative_path=name,
        media_type="image",
        size_bytes=1,
        mtime_ns=2,
        seen_generation=1,
        metadata_status="ready",
        display_width=10,
        display_height=10,
        orientation="square",
    )


def direct_local(db, local, root, policy):
    """The simulated shares are below root, outside the direct Local rule."""
    with db.transaction(write=True) as session:
        d.get_source(session, local).configuration = dict(
            path=str(root), recursive=False
        )
    reconcile_filesystem_source(db, local, policy)


@pytest.fixture
def folders(catalog):
    db, local, root, policy = catalog
    for name in ("a.png", "b.png", "other.png"):
        Image.new("RGB", (10, 10)).save(root / name)
    direct_local(db, local, root, policy)
    with db.transaction(write=True) as session:
        nas = d.create_source(
            session,
            name="Photos",
            kind="mounted_directory",
            configuration=dict(path=str(root / "share"), recursive=False),
        ).id
        session.add(MediaCatalogState(source_id=nas, last_result="ready"))
        for name in ("a.png", "b.png", "other.png"):
            session.add(catalog_photo(nas, name))
        return approved_folder(session, local, policy), approved_folder(
            session, nas, policy
        )


def save(db, policy, groups, mode="ordered"):
    with db.transaction() as session:
        selection = review_groups(session, groups, policy)
    return save_groups(
        db, selection, policy, name="Trip", fit="cover", dwell=5, mode=mode
    )


def review(db, identity):
    with db.transaction() as session:
        return review_saved(session, identity)


def matched(saved, batch, deadline):
    return batch[0]


@pytest.mark.parametrize("mode", ["ordered", "shuffle"])
def test_two_exact_streams(catalog, folders, mode):
    db, _, _, policy = catalog
    local, nas = folders
    names = ("a.png", "b.png")
    identity = save(
        db,
        policy,
        [Group(nas, names[:1]), Group(local, names), Group(nas, names)],
        mode,
    )
    saved = review(db, identity)
    assert saved.active is None
    assert [g.saved.choices.picks for g in saved.groups] == [names, names]
    activate_review(db, saved, matched)
    planner = DisplayPlanner(db)
    actual = [step(planner).media[0] for _ in range(4)]
    expected = [(folder.source_id, name) for name in names for folder in (nas, local)]
    if mode == "ordered":
        assert actual == expected
    else:
        assert sorted(actual) == sorted(expected)
        assert actual[0][0] != actual[1][0] != actual[2][0]


def test_mixed_refresh_and_recovery(catalog, folders):
    db, source, root, policy = catalog
    local, nas = folders
    target = save(db, policy, [Group(local, ("a.png",)), Group(nas)])
    activate_review(db, review(db, target), matched)
    db.engine.dispose()
    restarted = Database(db.path)
    try:
        (root / "a.png").rename(root / "renamed.png")
        reconcile_filesystem_source(restarted, source, policy)
        saved = review(restarted, target)
        assert saved.groups[0].unavailable == ("a.png",)
        planner = DisplayPlanner(restarted)
        assert planner.next().status == PlanStatus.INELIGIBLE
        assert step(planner).media == ((nas.source_id, "a.png"),)
        (root / "renamed.png").rename(root / "a.png")
        reconcile_filesystem_source(restarted, source, policy)
        assert step(DisplayPlanner(restarted)).media == ((source, "a.png"),)
        second = save(restarted, policy, [Group(local), Group(nas, ("b.png",))])
        activate_review(restarted, review(restarted, second), matched)
        Image.new("RGB", (5, 5)).save(root / "0.png")
        reconcile_filesystem_source(restarted, source, policy)
        planner = DisplayPlanner(restarted)
        assert [step(planner).media[0] for _ in range(4)] == [
            (source, "0.png"),
            (nas.source_id, "b.png"),
            (source, "a.png"),
            (nas.source_id, "b.png"),
        ]
    finally:
        restarted.engine.dispose()


def test_large_group_late_match_and_capacity(catalog, folders):
    db, _, _, policy = catalog
    local, nas = folders
    names = tuple(f"{i:04}.png" for i in range(130)) + ("b.png",)
    with db.transaction(write=True) as session:
        for name in names[:-1]:
            session.add(catalog_photo(nas.source_id, name))
    target = save(db, policy, [Group(nas, names), Group(local, ("b.png",))])
    saved = review(db, target)
    assert len(saved.groups[0].candidates) == len(names)
    seen = []

    def late(saved, batch, deadline):
        assert len(batch) <= 8
        seen.extend(name for name, _, _ in batch)
        return next(
            (
                item
                for item in batch
                if item[0] == "0129.png" or saved.source_id == local.source_id
            ),
            None,
        )

    activate_review(db, saved, late)
    assert len(seen) == 132
    assert step(DisplayPlanner(db)).media == ((nas.source_id, "0000.png"),)
    with db.transaction(write=True) as session:
        session.execute(
            delete(MediaItem).where(
                MediaItem.source_id == nas.source_id,
                MediaItem.relative_path.in_(names[:-1]),
            )
        )
    # Both unselected neighbours remain eligible in the Source.
    assert step(DisplayPlanner(db)).media == ((nas.source_id, "b.png"),)
    too_many = tuple(f"{i}.png" for i in range(MAX_MEMBERS + 1))
    with pytest.raises(ValueError, match=str(MAX_MEMBERS)):
        save(db, policy, [Group(local), Group(nas, too_many)])
    with pytest.raises(d.DomainError, match="2048"):
        save(db, policy, [Group(nas, too_many[:-1])] * 3)
    with db.transaction() as session:
        assert len(d.list_sequences(session)) == 1
        assert (
            d.photo_picks(
                session, d.get_widget(session, saved.groups[0].saved.widget_id)
            )
            == names
        )


def test_coverage_requires_current_same_scope(catalog, folders):
    db, source, _, policy = catalog
    local, nas = folders
    exact = Group(local, ("a.png", "missing.png", "a.png"))
    with db.transaction(write=True) as session:
        with pytest.raises(d.DomainError):
            review_groups(session, [exact], PathPolicy([]))
        selected = review_groups(
            session, [exact, Group(nas), Group(local), Group(local)], policy
        )
        assert selected.covered == (Group(local, ("a.png",)),)
        assert selected.groups == (
            Group(local, ("missing.png",)),
            Group(nas),
            Group(local),
        )
        queue_catalog_refresh(session, source)
    with pytest.raises(d.DomainError, match="coverage"):
        save_groups(
            db, selected, policy, name="Trip", fit="cover", dwell=5, mode="ordered"
        )
    with db.transaction() as session:
        retained = review_groups(session, selected.submitted, policy)
        assert not retained.covered and retained.groups == selected.submitted


def test_rollback_refresh_and_active_isolation(catalog, folders):
    db, source, _, policy = catalog
    local, nas = folders
    active = save(db, policy, [Group(local)])
    set_active_sequence(db, active)
    planner = DisplayPlanner(db)
    assert step(planner).media == ((source, "a.png"),)
    with db.transaction(write=True) as session:
        queue_catalog_refresh(session, source)
        session.execute(
            text(
                "CREATE TRIGGER reject BEFORE INSERT ON sequence BEGIN SELECT RAISE(ABORT,'reject'); END"
            )
        )
    before = review(db, active)
    groups = [Group(nas), Group(local, ("other.png",))]
    with pytest.raises(IntegrityError):
        save(db, policy, groups)
    with db.transaction(write=True) as session:
        assert len(d.list_sources(session)) == 2
        assert len(d.list_widgets(session)) == len(d.list_scenes(session)) == 1
        assert not session.scalar(select(d.WidgetPhoto))
        session.execute(text("DROP TRIGGER reject"))
    target = save(db, policy, groups)
    saved = review(db, target)
    assert saved.reason and saved.groups[1].saved.source_id != source
    with db.transaction() as session:
        assert session.get(MediaCatalogState, source).requested_generation == 1
        assert session.get(
            MediaCatalogState, saved.groups[1].saved.source_id
        ).refresh_pending
    assert review(db, active) == before
    assert step(planner).media == ((source, "b.png"),)


@pytest.mark.parametrize(
    "change", ["active", "candidate", "membership", "incomplete", "foreign"]
)
def test_stale_or_incomplete_second_group(catalog, folders, change):
    db, _, _, policy = catalog
    local, nas = folders
    old = save(db, policy, [Group(local)])
    set_active_sequence(db, old)
    target = save(db, policy, [Group(local), Group(nas, ("a.png",))])
    saved = review(db, target)

    def check(group, batch, deadline):
        if group.source_id == nas.source_id:
            if change == "active":
                set_active_sequence(db, None)
            elif change == "incomplete":
                raise ConfirmationError("timeout")
            elif change == "foreign":
                return ("other.png", 1, 2)
            else:
                with db.transaction(write=True) as session:
                    if change == "candidate":
                        session.scalar(
                            select(MediaItem).filter_by(
                                source_id=nas.source_id, relative_path="a.png"
                            )
                        ).mtime_ns += 1
                    else:
                        d.set_photo_picks(session, group.widget_id, ["b.png"])
        return batch[0]

    with pytest.raises(ConfirmationError):
        activate_review(db, saved, check)
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id == (
            None if change == "active" else old
        )


def test_exact_writer_work_is_independent_of_unselected_rows(catalog, folders):
    db, _, _, policy = catalog
    _, nas = folders
    target = save(db, policy, [Group(nas, ("b.png", "missing.png"))])

    def writer_review():
        ticks = 0

        def count():
            nonlocal ticks
            ticks += 1

        with db.transaction(write=True) as session:
            connection = session.connection().connection.driver_connection
            connection.set_progress_handler(count, 100)
            try:
                saved = review_saved(session, target)
            finally:
                connection.set_progress_handler(None, 0)
        return saved, ticks

    before, baseline = writer_review()
    with db.transaction(write=True) as session:
        session.execute(
            text("""
            WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<5000)
            INSERT INTO media_item(source_id, relative_path, media_type, size_bytes,
                mtime_ns, seen_generation, display_width, display_height, orientation, metadata_status)
            SELECT :source, i || '.png', 'image', 1, 2, 1, 2, 1, 'landscape', 'ready' FROM n
            """),
            dict(source=nas.source_id),
        )
    after, ticks = writer_review()
    assert after == before and after.groups[0].unavailable == ("missing.png",)
    assert ticks <= baseline + 10


def test_activation_preparation_spends_shared_deadline(catalog, folders, monkeypatch):
    from postcardscene import presentations

    db, _, _, policy = catalog
    local, nas = folders
    active = save(db, policy, [Group(local)])
    set_active_sequence(db, active)
    target = save(db, policy, [Group(nas, ("b.png",))])
    saved = review(db, target)
    clock = iter((0, 5))
    monkeypatch.setattr(presentations, "monotonic", lambda: next(clock))
    with pytest.raises(ConfirmationError, match="timeout"):
        activate_review(db, saved, lambda *_: pytest.fail("Started an expired check"))
    assert review(db, target).active == active
