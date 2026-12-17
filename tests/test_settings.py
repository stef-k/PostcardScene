import re
import sqlite3
from importlib.metadata import version

import pytest
from alembic import command
from sqlalchemy.exc import IntegrityError

from postcardscene.accounts import set_password
from postcardscene.persistence import SCHEMA_REVISION, Database, DatabaseError
from postcardscene.schema import migration_config, upgrade_database
from postcardscene.settings import ApplicationSettings, get_timezone, set_timezone
from postcardscene.web import create_app


def csrf(client, path="/settings"):
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', client.get(path).text)[1]


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "DATABASE_PATH": tmp_path / "state.sqlite3"})
    database = app.extensions["postcardscene.database"]
    upgrade_database(database.path)
    set_password(database, "admin", "settings test password", initial=True)
    yield app
    database.engine.dispose()


@pytest.fixture
def client(app):
    client = app.test_client()
    response = client.post(
        "/login",
        data={
            "username": "admin",
            "password": "settings test password",
            "csrf_token": csrf(client, "/login"),
        },
    )
    assert response.status_code == 302
    return client


def test_explicit_settings_migration_and_preservation(tmp_path):
    database = Database(tmp_path / "old.sqlite3", create=True)
    with database.engine.begin() as connection:
        command.upgrade(migration_config(connection), "0002_administrator")
        connection.exec_driver_sql(
            "INSERT INTO administrator VALUES (1, 'admin', 'existing-hash', 'identity')"
        )
    create_app({"DATABASE_PATH": database.path})
    with pytest.raises(DatabaseError):
        get_timezone(database)
    assert upgrade_database(database.path).schema_revision == SCHEMA_REVISION
    assert get_timezone(database) == "UTC"
    set_timezone(database, "Europe/Athens")
    upgrade_database(database.path)
    assert get_timezone(database) == "Europe/Athens"
    with database.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT * FROM administrator").one() == (
            1,
            "admin",
            "existing-hash",
            "identity",
        )
        assert (
            connection.exec_driver_sql(
                "SELECT count(*) FROM application_settings"
            ).scalar_one()
            == 1
        )
    with pytest.raises(IntegrityError):
        with database.transaction() as session:
            session.add(ApplicationSettings(id=2, timezone="UTC"))
    database.engine.dispose()


def test_pages_and_writes_require_authentication(app):
    anonymous = app.test_client()
    for path in ["/", "/settings"]:
        assert anonymous.get(path).location.startswith("/login")
    response = anonymous.post(
        "/settings",
        data={"timezone": "Europe/Athens", "csrf_token": csrf(anonymous, "/login")},
    )
    assert response.location.startswith("/login")
    assert get_timezone(app.extensions["postcardscene.database"]) == "UTC"


def test_timezone_persists_across_reconstruction_and_requires_csrf(app, client):
    assert 'value="UTC"' in client.get("/settings").text
    for token in [None, "invalid"]:
        data = {"timezone": "Europe/Athens"}
        if token is not None:
            data["csrf_token"] = token
        assert client.post("/settings", data=data).status_code == 400
    assert get_timezone(app.extensions["postcardscene.database"]) == "UTC"
    response = client.post(
        "/settings",
        data={"timezone": "Europe/Athens", "csrf_token": csrf(client)},
        follow_redirects=True,
    )
    assert "Settings saved." in response.text
    rebuilt = create_app(app.config)
    fresh = rebuilt.test_client()
    fresh.set_cookie(
        "postcardscene_session", client.get_cookie("postcardscene_session").value
    )
    assert 'value="Europe/Athens"' in fresh.get("/settings").text
    assert get_timezone(rebuilt.extensions["postcardscene.database"]) == "Europe/Athens"


@pytest.mark.parametrize("timezone", ["Mars/Olympus", "../UTC", "/etc/passwd", ""])
def test_invalid_timezone_leaves_previous_value(app, client, timezone):
    database = app.extensions["postcardscene.database"]
    set_timezone(database, "Europe/Athens")
    response = client.post(
        "/settings", data={"timezone": timezone, "csrf_token": csrf(client)}
    )
    assert response.status_code == 200
    assert 'aria-invalid="true"' in response.text
    assert "Enter an IANA timezone" in response.text
    assert get_timezone(database) == "Europe/Athens"


def test_dashboard_real_database_health_and_unavailable_runtime(app, client):
    response = client.get("/")
    assert response.status_code == 200
    for text in [
        "PostcardScene",
        version("postcardscene"),
        SCHEMA_REVISION,
        "Healthy",
        "Not yet connected",
    ]:
        assert text in response.text
    database = app.extensions["postcardscene.database"]
    # Real integrity failure that leaves the administrator/session table usable.
    with sqlite3.connect(database.path) as connection:
        connection.executescript(
            "CREATE TABLE broken (id INTEGER REFERENCES administrator(id));"
            "INSERT INTO broken VALUES (999);"
        )
    response = client.get("/")
    assert response.status_code == 200
    assert "Needs attention" in response.text
    assert "Not yet connected" in response.text
    assert (
        'Database <span class="badge text-body border">Healthy</span>'
        not in response.text
    )
    for private in [
        str(database.path),
        "existing-hash",
        "PRAGMA",
        "foreign-key",
        "session_id",
    ]:
        assert private not in response.text


@pytest.mark.parametrize(
    "states,worst",
    [
        (("healthy", "healthy", "healthy"), "Healthy"),
        (("unavailable", "healthy", "healthy"), "Unavailable"),
        (("healthy", "unavailable", "warning"), "Warning"),
        (("healthy", "warning", "healthy"), "Warning"),
        (("unavailable", "critical", "healthy"), "Critical"),
        (("critical", "warning", "unavailable"), "Critical"),
        (("unavailable", "unavailable", "unavailable"), "Unavailable"),
    ],
)
def test_overview_owned_storage_is_safe_and_current(client, monkeypatch, states, worst):
    from types import SimpleNamespace

    from postcardscene import resource_health as health

    calls = []
    values = dict(zip((root for _, root in health.INSTALLED_ROOTS), states))

    def stat(root):
        calls.append(root)
        state = values[root]  # Any unrelated or auto-discovered path fails the test.
        if state == "unavailable":
            raise OSError(f"injected-secret-error {root}")
        free = {"healthy": 2 * health.GIB, "warning": health.GIB - 1, "critical": 0}
        return SimpleNamespace(
            f_frsize=1, f_blocks=10 * health.GIB, f_bavail=free[state]
        )

    monkeypatch.setattr(health.os, "statvfs", stat)
    for expected in (worst, "Healthy"):
        response = client.get("/")
        assert response.status_code == 200
        assert (
            f'Owned storage <span class="badge text-body border">{expected}</span>'
            in response.text
        )
        for label, state in zip(("Durable state", "Cache", "Runtime"), values.values()):
            assert f"{label}: {state}" in response.text
        assert "Schema revision:" in response.text
        assert "HTTP and code caches" in response.text
        assert "browser is inactive" in response.text
        assert (
            "profiles, website data, original media and durable state" in response.text
        )
        assert "free space on the affected filesystem" in response.text
        assert "Refreshing this page only checks storage" in response.text
        assert "No automatic cleanup" not in response.text
        assert "injected-secret-error" not in response.text
        values = dict.fromkeys(values, "healthy")
        for _, root in health.INSTALLED_ROOTS:
            assert str(root) not in response.text
    assert calls == [root for _, root in health.INSTALLED_ROOTS] * 2


def test_video_budget(client, app):
    from postcardscene.settings import set_video_budget, video_policy

    db = app.extensions["postcardscene.database"]
    assert video_policy(db).mib == 128
    token = csrf(client)
    path = "/settings/video-budget"
    assert client.post(path, data={"budget": "256"}).status_code == 400
    for value in ([], ["64"], ["128", "512"], ["65"], ["+64"]):
        response = client.post(path, data={"csrf_token": token, "budget": value})
        assert response.status_code == 200
        assert video_policy(db).mib == 128
    set_video_budget(db, 64)
    assert "64 MiB (retired" in client.get("/settings").text
    assert video_policy(db).browser is None
    assert (
        client.post(path, data={"csrf_token": token, "budget": "256"}).status_code
        == 302
    )
    assert video_policy(Database(db.path)).mib == 256
