"""Source identity constraints and transactional upgrade from the shipped schema."""

import pytest
from alembic import command
from sqlalchemy.exc import IntegrityError

from postcardscene.persistence import Database, DatabaseError
from postcardscene.schema import migration_config, upgrade_database

TOKEN = "0123456789abcdef" * 4
INSERT = "INSERT INTO source VALUES (NULL, 'Photos', 'local_directory', '{}', 1, ?)"


@pytest.fixture
def previous(tmp_path):
    db = Database(tmp_path / "previous.sqlite3", create=True)
    with db.engine.begin() as connection:
        command.upgrade(migration_config(connection), "0017_sequence_instance")
        connection.exec_driver_sql(INSERT, (TOKEN,))
        connection.exec_driver_sql(
            "INSERT INTO widget VALUES (7,'Photo','image','{}',1,1,'whole')"
        )
    yield db
    db.engine.dispose()


def snapshot(db):
    with db.engine.connect() as connection:
        return {
            table: connection.exec_driver_sql(f"SELECT * FROM {table}").all()
            for table in ("sqlite_master", "alembic_version", "source", "widget")
        }


@pytest.mark.parametrize("invalid", [TOKEN.encode(), TOKEN + "\0suffix"])
def test_invalid_existing_identity_refuses_upgrade(previous, invalid):
    with previous.engine.begin() as connection:
        connection.exec_driver_sql(INSERT, (invalid,))
    before = snapshot(previous)
    with pytest.raises(DatabaseError, match="Invalid Source instance"):
        upgrade_database(previous.path)
    assert snapshot(previous) == before


def test_trigger_replacement_rollback_and_retry(previous):
    with previous.engine.begin() as connection:
        connection.exec_driver_sql("""CREATE TRIGGER interrupt BEFORE UPDATE ON alembic_version
            BEGIN SELECT RAISE(ABORT, 'revision interrupted'); END""")
    before = snapshot(previous)
    with pytest.raises(IntegrityError, match="revision interrupted"):
        upgrade_database(previous.path)
    assert snapshot(previous) == before
    with previous.engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER interrupt")
    upgrade_database(previous.path)
    after = snapshot(previous)
    assert after["source"] == before["source"]
    assert [row[:-1] for row in after["widget"]] == before["widget"]
    assert len(bytes.fromhex(after["widget"][0][-1])) == 32
    with previous.engine.begin() as connection:
        connection.exec_driver_sql(INSERT, ("b" * 64,))
        for invalid in (
            TOKEN.encode(),
            TOKEN + "\0suffix",
            TOKEN[:-1],
            TOKEN + "a",
            TOKEN.upper(),
            "g" * 64,
        ):
            with pytest.raises(IntegrityError, match="Invalid Source instance"):
                connection.exec_driver_sql(INSERT, (invalid,))
        with pytest.raises(IntegrityError, match="UNIQUE"):
            connection.exec_driver_sql(INSERT, (TOKEN,))
