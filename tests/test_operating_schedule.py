from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from postcardscene.operating_schedule import (
    OperatingSchedule,
    WeeklyWindow,
    clear_expired_override,
    clear_temporary_override,
    evaluate_operating_schedule,
    get_operating_schedule,
    replace_operating_schedule,
    set_temporary_override,
)
from postcardscene.persistence import Database, DatabaseError
from postcardscene.schema import upgrade_database
from postcardscene.settings import set_timezone


def instant(value):
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


@pytest.fixture
def database(tmp_path):
    db = Database(tmp_path / "state.sqlite3")
    upgrade_database(db.path)
    yield db
    db.engine.dispose()


@pytest.mark.parametrize(
    "values",
    [
        (-1, 0, 60),
        (7, 0, 60),
        (True, 0, 60),
        (0, -1, 60),
        (0, 1440, 1440),
        (0, 0, 1441),
        (0, 0, 0),
        (0, 60, 60),
        (0, 0.5, 60),
    ],
)
def test_window_validation(values):
    with pytest.raises(ValueError):
        WeeklyWindow(*values)


@pytest.mark.parametrize("damage", ["trigger", "constraint", "column"])
def test_check_refuses_damaged_schedule_schema(database, damage):
    with database.engine.begin() as conn:
        if damage == "column":
            conn.exec_driver_sql(
                "ALTER TABLE application_settings RENAME COLUMN timezone TO old_timezone"
            )
        elif damage == "trigger":
            conn.exec_driver_sql("DROP TRIGGER operating_window_limit")
        else:
            from alembic.migration import MigrationContext
            from alembic.operations import Operations

            with Operations(MigrationContext.configure(conn)).batch_alter_table(
                "application_settings"
            ) as batch:
                batch.drop_constraint(
                    "ck_application_settings_weekly_revision", type_="check"
                )
    with pytest.raises(DatabaseError):
        database.check()


def test_atomic_replacement_defaults_and_reopen(database):
    assert get_operating_schedule(database) == OperatingSchedule("UTC")
    windows = (WeeklyWindow(0, 0, 1440),) * 64
    replace_operating_schedule(database, True, windows)
    previous = get_operating_schedule(database)
    for enabled, invalid in [
        (1, ()),
        (False, windows + windows[:1]),
        (False, ((0, 0, 60),)),
    ]:
        with pytest.raises(ValueError):
            replace_operating_schedule(database, enabled, invalid)
        assert get_operating_schedule(database) == previous
    other = Database(database.path)
    try:
        assert get_operating_schedule(other) == previous
    finally:
        other.engine.dispose()
    replace_operating_schedule(database, False, ())
    assert get_operating_schedule(database) == OperatingSchedule(
        "UTC", weekly_revision=2
    )


@pytest.mark.parametrize(
    "enabled,windows,when,active",
    [
        (False, (), "2026-09-07T12:00:00", True),
        (True, (), "2026-09-07T12:00:00", False),
        (True, (WeeklyWindow(0, 600, 660),), "2026-09-07T10:00:00", True),
        (True, (WeeklyWindow(0, 600, 660),), "2026-09-07T10:59:59", True),
        (True, (WeeklyWindow(0, 600, 660),), "2026-09-07T11:00:00", False),
        (True, (WeeklyWindow(0, 0, 1440),), "2026-09-07T23:59:59", True),
        (True, (WeeklyWindow(0, 0, 1440),), "2026-09-08T00:00:00", False),
    ],
)
def test_baselines_and_half_open_minutes(enabled, windows, when, active):
    decision = evaluate_operating_schedule(
        OperatingSchedule("UTC", enabled, windows), instant(when)
    )
    assert decision.active is active
    assert decision.reason == ("schedule" if enabled else "schedule_disabled")
    assert not decision.override_expired


def test_overnight_week_boundary_and_overlaps():
    schedule = OperatingSchedule(
        "UTC",
        True,
        (
            WeeklyWindow(6, 1380, 1440),
            WeeklyWindow(0, 0, 120),
            WeeklyWindow(0, 60, 180),
        ),
    )
    for when, expected in [
        ("2026-09-06T22:59:59", False),
        ("2026-09-06T23:00:00", True),
        ("2026-09-07T00:00:00", True),
        ("2026-09-07T01:30:00", True),
        ("2026-09-07T02:59:59", True),
        ("2026-09-07T03:00:00", False),
    ]:
        assert evaluate_operating_schedule(schedule, instant(when)).active is expected


@pytest.mark.parametrize("active", [True, False])
def test_override_precedence_expiry_restart_and_backward_clock(database, active):
    start = instant("2026-09-07T10:00:00")
    replace_operating_schedule(database, active, ())  # baseline opposite to override
    set_temporary_override(database, active, 1, now=start)
    reopened = Database(database.path)
    try:
        snapshot = get_operating_schedule(reopened)
        assert snapshot.override_until_utc == int(start.timestamp()) + 60
        before = evaluate_operating_schedule(snapshot, start + timedelta(seconds=59))
        assert before.active is active and before.reason == "override"
        expired = evaluate_operating_schedule(snapshot, start + timedelta(minutes=1))
        assert expired.active is not active and expired.override_expired
        assert not clear_expired_override(reopened, snapshot, now=start)
        assert clear_expired_override(reopened, snapshot, now=start + timedelta(days=5))
        assert not evaluate_operating_schedule(
            get_operating_schedule(reopened), start
        ).override_expired
        assert (
            evaluate_operating_schedule(get_operating_schedule(reopened), start).active
            is not active
        )
    finally:
        reopened.engine.dispose()


@pytest.mark.parametrize("identical", [False, True])
def test_compare_clear_preserves_concurrent_override(database, identical):
    now = instant("2026-09-07T10:00:00")
    set_temporary_override(database, True, 1, now=now)
    observed = get_operating_schedule(database)
    writer = Database(database.path)
    try:
        set_temporary_override(writer, identical, 1 if identical else 10080, now=now)
        newer = get_operating_schedule(writer)
        assert not clear_expired_override(
            database, observed, now=now + timedelta(minutes=1)
        )
        assert get_operating_schedule(database) == newer
        replace_operating_schedule(database, True, (WeeklyWindow(1, 0, 1440),))
        assert (
            get_operating_schedule(database).override_until_utc
            == newer.override_until_utc
        )
        clear_temporary_override(database)
        assert get_operating_schedule(database).override_active is None
    finally:
        writer.engine.dispose()


@pytest.mark.parametrize(
    "active,duration",
    [
        (1, 1),
        (None, 1),
        (True, True),
        (False, 0),
        (True, -1),
        (True, 10081),
        (True, 1.5),
    ],
)
def test_invalid_override_preserves_state(database, active, duration):
    set_temporary_override(database, False, 1)
    previous = get_operating_schedule(database)
    with pytest.raises(ValueError):
        set_temporary_override(database, active, duration)
    assert get_operating_schedule(database) == previous


def test_dst_skipped_and_repeated_minutes():
    # Athens skips 03:00..03:59 in March and repeats that hour in October.
    schedule = OperatingSchedule("Europe/Athens", True, (WeeklyWindow(6, 180, 240),))
    for when in ("2026-03-29T00:59:59", "2026-03-29T01:00:00"):
        assert not evaluate_operating_schedule(schedule, instant(when)).active
    for when in ("2026-10-25T00:30:00", "2026-10-25T01:30:00"):
        assert evaluate_operating_schedule(schedule, instant(when)).active
    assert not evaluate_operating_schedule(
        schedule, instant("2026-10-25T02:00:00")
    ).active


def test_timezone_changes_and_large_clock_jumps(database):
    replace_operating_schedule(database, True, (WeeklyWindow(0, 600, 660),))
    now = instant("2026-09-07T10:00:00")
    old = get_operating_schedule(database)
    assert evaluate_operating_schedule(old, now).active
    set_timezone(database, "Europe/Athens")
    fresh = get_operating_schedule(database)
    assert fresh.windows == old.windows
    assert not evaluate_operating_schedule(fresh, now).active
    for delta in (timedelta(weeks=100), timedelta(weeks=-100)):
        assert evaluate_operating_schedule(old, now + delta).active


def test_naive_non_utc_and_invalid_snapshot_rejected(database):
    for now in (
        datetime(2026, 1, 1),
        datetime.fromisoformat("2026-01-01T00:00:00+02:00"),
    ):
        with pytest.raises(ValueError):
            evaluate_operating_schedule(OperatingSchedule("UTC"), now)
        with pytest.raises(ValueError):
            set_temporary_override(database, True, 1, now=now)
    for values in (
        {"override_mode": True},
        {"override_until_utc": 100},
        {"override_mode": False, "override_until_utc": -1},
        {"timezone": "Mars/Olympus"},
    ):
        with pytest.raises(ValueError):
            replace(OperatingSchedule("UTC"), **values)


@pytest.mark.parametrize(
    "assignment",
    [
        "schedule_enabled=2",
        "schedule_override_mode=2, schedule_override_until_utc=10",
        "schedule_override_mode=1",
        "schedule_override_mode=0, schedule_override_until_utc=-1",
        "timezone='Mars/Olympus'",
    ],
)
def test_malformed_persisted_settings_fail_closed(database, assignment):
    with database.engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        connection.exec_driver_sql(f"UPDATE application_settings SET {assignment}")
    with pytest.raises(DatabaseError, match="damaged"):
        get_operating_schedule(database)


@pytest.mark.parametrize(
    "values",
    [
        (-1, 0, 60),
        (7, 0, 60),
        (0, -1, 60),
        (0, 1440, 1440),
        (0, 0, 1441),
        (0, 0, 0),
        (0, 60, 60),
        (0, 0.5, 60),
    ],
)
def test_database_rejects_invalid_windows(database, values):
    with pytest.raises(IntegrityError):
        with database.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO operating_window (weekday, start_minute, end_minute) VALUES (?, ?, ?)",
                values,
            )


@pytest.mark.parametrize(
    "assignment",
    [
        "schedule_enabled=2",
        "schedule_enabled=0.5",
        "schedule_override_mode=2, schedule_override_until_utc=10",
        "schedule_override_mode=1",
        "schedule_override_until_utc=10",
        "schedule_override_mode=0, schedule_override_until_utc=-1",
        "schedule_override_mode=0, schedule_override_until_utc=1.5",
    ],
)
def test_database_rejects_invalid_override_settings(database, assignment):
    with pytest.raises(IntegrityError):
        with database.engine.begin() as connection:
            connection.exec_driver_sql(f"UPDATE application_settings SET {assignment}")


def test_database_window_limit_and_failed_insert_rolls_back_replacement(database):
    replace_operating_schedule(database, True, (WeeklyWindow(0, 0, 1440),) * 64)
    with pytest.raises(IntegrityError):
        with database.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO operating_window (weekday, start_minute, end_minute) VALUES (0, 0, 60)"
            )
    before = get_operating_schedule(database)
    # A real SQLite write failure after deletion must roll back the entire edit.
    with database.engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER reject_window BEFORE INSERT ON operating_window BEGIN SELECT RAISE(ABORT, 'write failure'); END"
        )
    with pytest.raises(IntegrityError):
        replace_operating_schedule(database, False, (WeeklyWindow(1, 0, 60),))
    assert get_operating_schedule(database) == before


def test_missing_settings_and_damaged_window_fail_closed(database):
    with database.engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        connection.exec_driver_sql(
            "INSERT INTO operating_window (weekday, start_minute, end_minute) VALUES (7, 0, 60)"
        )
    with pytest.raises(DatabaseError, match="damaged"):
        get_operating_schedule(database)
    with database.engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM application_settings")
    with pytest.raises(DatabaseError, match="missing"):
        get_operating_schedule(database)


def test_saver_wrap_conflict_and_stale_edits(database):
    original = get_operating_schedule(database)
    rows = (
        WeeklyWindow(6, 1320, 300, "screensaver"),
        WeeklyWindow(0, 300, 420, "sleep"),
    )
    replace_operating_schedule(database, True, rows, expected=original.week)
    saved = get_operating_schedule(database)
    assert (
        evaluate_operating_schedule(saved, instant("2026-09-07T04:59")).mode
        == "screensaver"
    )
    assert (
        evaluate_operating_schedule(saved, instant("2026-09-07T05:00")).mode == "sleep"
    )
    with pytest.raises(ValueError, match="changed"):
        replace_operating_schedule(database, False, (), expected=original.week)
    with pytest.raises(ValueError, match="Monday"):
        replace_operating_schedule(database, False, (*rows, WeeklyWindow(0, 290, 300)))
    assert saved == get_operating_schedule(database)
    set_temporary_override(database, "screensaver", 10, expected=saved.override)
    with pytest.raises(ValueError, match="changed"):
        clear_temporary_override(database, expected=saved.override)


def test_next_change_across_athens_fold():
    from postcardscene.operating_schedule import next_change

    saved = OperatingSchedule(
        "Europe/Athens", True, (WeeklyWindow(6, 195, 210, "screensaver"),)
    )
    for hour, offset in [(0, 3), (1, 2)]:
        at, mode = next_change(saved, instant(f"2026-10-25T0{hour}:00"))
        assert (at.hour, at.minute, at.utcoffset(), mode) == (
            3,
            15,
            timedelta(hours=offset),
            "screensaver",
        )


@pytest.mark.parametrize(
    "enabled,count,active,until",
    [(0, 0, None, None), (1, 0, 1, 1), (1, 64, 0, 2**63 - 1)],
)
def test_upgrade_retains_binary_authority(tmp_path, enabled, count, active, until):
    from alembic import command

    from postcardscene.schema import migration_config

    db = Database(tmp_path / "legacy.sqlite3", create=True)
    with db.engine.begin() as conn:
        command.upgrade(migration_config(conn), "0023_saver")
        conn.exec_driver_sql(
            "UPDATE application_settings SET timezone='Europe/Athens', schedule_enabled=?, schedule_override_active=?, schedule_override_until_utc=?, schedule_override_revision=17",
            (enabled, active, until),
        )
        for i in range(count):
            conn.exec_driver_sql(
                "INSERT INTO operating_window VALUES (?,6,195,210)", (i + 10,)
            )
    upgrade_database(db.path)
    saved = get_operating_schedule(db)
    mode = {None: None, 1: "presentation", 0: "sleep"}[active]
    assert saved == OperatingSchedule(
        "Europe/Athens",
        bool(enabled),
        (WeeklyWindow(6, 195, 210),) * count,
        mode,
        until,
        17,
        0,
    )
    if count:
        with (
            db.engine.begin() as conn,
            pytest.raises(IntegrityError, match="64 operating"),
        ):
            conn.exec_driver_sql(
                "INSERT INTO operating_window VALUES (90,6,195,210,'presentation')"
            )


def test_existing_modes_upgrade_preserves_week_and_credential(tmp_path, monkeypatch):
    import os

    from alembic import command
    from sqlalchemy.orm import Session
    from test_connections_records import CONFIG

    from postcardscene.connections import records
    from postcardscene.schema import migration_config

    key = os.urandom(32)
    monkeypatch.setattr(records.files, "key", lambda: key)
    connection = records.prepare(None, "First", True, CONFIG, b"synthetic-token")
    db = Database(tmp_path / "dev346", create=True)
    with db.engine.begin() as conn:
        command.upgrade(migration_config(conn), "0024_modes")
        conn.exec_driver_sql(
            "UPDATE application_settings SET timezone='Europe/Athens', schedule_enabled=1, weekly_revision=42, schedule_override_mode='sleep', schedule_override_until_utc=2000000000, schedule_override_revision=17"
        )
        conn.exec_driver_sql(
            "INSERT INTO operating_window VALUES (19,6,1320,300,'screensaver')"
        )
        with Session(conn) as session, session.begin():
            records.save(session, None, connection)
        conn.exec_driver_sql(
            "UPDATE utility_component SET position=3 WHERE kind='clock'"
        )
        rows = "SELECT revision,position,kind,source_id,instance,options FROM utility_settings CROSS JOIN utility_component ORDER BY position"
        previous = conn.exec_driver_sql(rows).all()
    upgrade_database(db.path)
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql(rows).all() == previous
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    assert get_operating_schedule(db) == OperatingSchedule(
        "Europe/Athens",
        True,
        (WeeklyWindow(6, 1320, 300, "screensaver"),),
        "sleep",
        2000000000,
        17,
        42,
        15,
    )
    with db.transaction() as session:
        assert (
            records.current(session, connection.instance, connection.revision)[
                2
            ].secret()
            == b"synthetic-token"
        )
    db.engine.dispose()
