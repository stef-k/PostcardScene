"""Internal #239 mount over the real control app, SQLite and seqpacket listener."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest
from sqlalchemy import event
from test_guided_photos import direct
from test_photo_setup import listener as listener
from test_presentations import field
from test_runtime_schedule import wait_for
from test_saved_configuration import shared as shared
from test_web_server import FORWARDED, boundary

from postcardscene.accounts import set_password
from postcardscene.runtime.local_visit import LocalVisit
from postcardscene.settings import (
    get_playback_settings,
    get_timezone,
    set_active_sequence,
)
from postcardscene.web.local_origin import local_origin
from postcardscene.web.local_visit import (
    LOCAL,
    PREFIX,
    PROOF,
    VisitDatabase,
    VisitRequest,
    mount_local,
)
from postcardscene.web.server import production_app


def browser(app, visit):
    client = app.test_client()
    cookie = visit.cookie(local_origin(app.config))
    assert cookie["httpOnly"] and not cookie["secure"] and cookie["sameSite"] == "Lax"
    client.set_cookie(cookie["name"], cookie["value"], path=cookie["path"])
    return client


def login(client, password="sources test password"):
    page = client.get("/local/login")
    assert 'action="/local/login"' in page.text
    return client.post(
        "/local/login",
        data=dict(
            username="admin", password=password, csrf_token=field(page, "csrf_token")
        ),
    )


@pytest.fixture
def local(sources_ui, tmp_path, monkeypatch):
    monkeypatch.setattr("postcardscene.web.server.VISIT_SOCKET", tmp_path / "run/visit")
    _, shipped, db, _, root = sources_ui
    app, _ = production_app(
        dict(
            TRUSTED_HOSTS=["localhost"],
            SERVER_NAME="localhost:8080",
            DATABASE_PATH=db.path,
            MEDIA_ALLOWED_ROOTS=[str(root)],
        )
    )
    directory = tmp_path / "run"
    directory.mkdir(mode=0o700)
    visit = LocalVisit(Event(), directory / "visit", db)
    visit.start()
    try:
        assert shipped.get("/local/login").status_code == 404
        remote = app.test_client()
        remote.set_cookie(
            "postcardscene_session", shipped.get_cookie("postcardscene_session").value
        )

        client = browser(app, visit)
        assert login(client).location == "/local/"
        yield app, client, remote, visit
    finally:
        visit.stop()


def test_visit_boundary(local):
    app, client, remote, visit = local
    assert client.get("/local/settings").status_code == 200
    assert client.get("/").status_code == 302
    assert app.test_client().get("/local/login").status_code == 403
    assert remote.get("/local/").status_code == 403
    cookie = client.get_cookie(LOCAL, path=PREFIX)
    assert cookie.http_only and cookie.same_site == "Lax" and not cookie.secure
    assert cookie.origin_only and cookie.expires is None
    other = browser(app, visit)
    other.set_cookie(
        LOCAL, remote.get_cookie("postcardscene_session").value, path=PREFIX
    )
    assert other.get("/local/").location.startswith("/local/login")
    other.set_cookie("postcardscene_session", cookie.value)
    assert other.get("/").status_code == 302
    assert other.get("/local/").status_code == 403
    assert visit.retire()
    assert client.get("/local/").status_code == 403
    visit.stop()
    assert client.get("/local/login").status_code == 403
    assert remote.get("/settings").status_code == 200
    replacement = LocalVisit(Event(), visit.path, visit.database)
    replacement.start()
    try:
        assert client.get("/local/").status_code == 403
        client.set_cookie(PROOF, replacement.proof, path=PREFIX)
        assert client.get("/local/").location.startswith("/local/login")
        replacement.deadline = 0
        assert client.get("/local/login").status_code == 403
    finally:
        replacement.stop()


def test_stale_login_cannot_publish_across_visits(local, monkeypatch):
    from postcardscene.web import auth

    app, _, _, visit = local
    client = browser(app, visit)
    authenticate = auth.authenticate
    replacement = LocalVisit(Event(), visit.path, visit.database)

    def switch_visit(*args):
        identity = authenticate(*args)
        assert visit.retire()
        visit.stop()
        replacement.start()
        return identity

    monkeypatch.setattr(auth, "authenticate", switch_visit)
    try:
        late = login(client)
        assert late.status_code == 403 and "Set-Cookie" not in late.headers
        assert (
            browser(app, replacement).get("/local/").location.startswith("/local/login")
        )
    finally:
        replacement.stop()


def test_remote_logout_and_strong_session_protection(local):
    app, client, remote, visit = local
    assert (
        remote.post(
            "/logout", data=dict(csrf_token=field(remote.get("/"), "csrf_token"))
        ).status_code
        == 302
    )
    assert client.get("/local/").location.startswith("/local/login")
    assert login(client).location == "/local/"
    assert client.get("/local/", headers={"User-Agent": "changed"}).location.startswith(
        "/local/login"
    )
    assert login(client).location == "/local/"
    app.config["PERMANENT_SESSION_LIFETIME"] = -1
    assert client.get("/local/").location.startswith("/local/login")


def test_csrf_throttle(local):
    app, _, _, visit = local
    client = browser(app, visit)
    assert client.post("/local/login").status_code == 400
    for _ in range(5):
        assert login(client, "incorrect").status_code == 401
    assert login(client).status_code == 429


@pytest.mark.parametrize("prefix", ["", "/local"])
def test_logout_when_login_lookup_is_unavailable(local, prefix):
    app, client, remote, visit = local
    browser = client if prefix else remote
    csrf = field(browser.get(f"{prefix}/"), "csrf_token")
    database = app.extensions["postcardscene.database"]
    app.extensions["postcardscene.database"] = VisitDatabase(
        database.path.with_suffix(".missing")
    )
    response = browser.post(f"{prefix}/logout", data=dict(csrf_token=csrf))
    assert response.status_code == 503 and "may still be signed in" in response.text
    assert (
        f'action="{prefix}/logout"' in response.text
        and "no-store" in response.cache_control
    )
    app.extensions["postcardscene.database"] = database
    assert client.get("/local/").status_code == remote.get("/").status_code == 200
    retry = browser.post(
        f"{prefix}/logout", data=dict(csrf_token=field(response, "csrf_token"))
    )
    assert retry.location == f"{prefix}/login"
    assert client.get("/local/").status_code == remote.get("/").status_code == 302


def test_logout_retry_and_reset(local):
    app, client, remote, visit = local
    db = visit.database
    app.extensions["postcardscene.database"] = VisitDatabase(db.path, timeout=0.15)
    csrf = field(client.get("/local/"), "csrf_token")
    with closing(sqlite3.connect(db.path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        failure = client.post("/local/logout", data=dict(csrf_token=csrf))
        assert failure.status_code == 503 and "may still be signed in" in failure.text
        assert 'action="/local/logout"' in failure.text
    assert client.get("/local/").status_code == remote.get("/").status_code == 200
    assert (
        client.post("/local/logout", data=dict(csrf_token=csrf)).location
        == "/local/login"
    )
    assert remote.get("/").status_code == 302
    assert login(client).location == "/local/"
    set_password(db, "admin", "replacement password")
    assert client.get("/local/").location.startswith("/local/login")


@pytest.mark.parametrize("queued", [True, False])
def test_retirement_orders(local, queued):
    app, client, remote, visit = local
    db = visit.database
    entered, release = Event(), Event()
    csrf = field(client.get("/local/"), "csrf_token")
    engine = app.extensions["postcardscene.database"].engine

    @event.listens_for(engine, "before_cursor_execute")
    def suspend(conn, cursor, sql, *args):
        if queued and sql == "BEGIN IMMEDIATE":
            entered.set()
        if not queued and sql.startswith("UPDATE application_settings"):
            entered.set()
            assert release.wait(5)

    with ThreadPoolExecutor(1) as pool, closing(sqlite3.connect(db.path)) as writer:
        if queued:
            writer.execute("BEGIN IMMEDIATE")
        pending = pool.submit(
            client.post,
            "/local/settings",
            data=dict(
                csrf_token=csrf,
                original_zone="UTC",
                original_timeout="15",
                inactivity_minutes="15",
                timezone="Europe/Athens",
            ),
        )
        try:
            assert entered.wait(3)
            assert not visit.retire()
            assert client.get("/local/login").status_code == 403
            visit.stop()
            with pytest.raises(RuntimeError, match="unconfirmed"):
                LocalVisit(Event(), visit.path, db).start()
        finally:
            writer.rollback()
            release.set()
        response = pending.result(3)
    assert visit.retire()
    assert get_timezone(db) == ("UTC" if queued else "Europe/Athens")
    assert response.status_code == 403
    assert remote.get("/").status_code == 200


def test_control_origin(local):
    _, _, _, visit = local
    assert (
        local_origin(dict(TRUSTED_HOSTS=["localhost", "127.0.0.1"]))
        == "http://127.0.0.1:8080"
    )
    with pytest.raises(ValueError):
        local_origin(dict(TRUSTED_HOSTS=["192.0.2.1"]))
    with pytest.raises(ValueError):
        local_origin(
            dict(
                TRUSTED_HOSTS=["[::1]"],
                WEB_BIND_HOST="::",
                WEB_ALLOW_INSECURE_REMOTE_HTTP=True,
                WEB_LOCAL_ORIGIN="http://[::2]:8080",
            )
        )
    lan = dict(
        TRUSTED_HOSTS=[".example"],
        WEB_BIND_HOST="0.0.0.0",
        WEB_ALLOW_INSECURE_REMOTE_HTTP=True,
    )
    with pytest.raises(ValueError):
        local_origin(lan)
    assert (
        local_origin(dict(lan, WEB_LOCAL_ORIGIN="http://control.example:8080/"))
        == "http://control.example:8080"
    )
    for bad in (
        "http://control.example",
        "http://other:8080",
        "http://user@control.example:8080",
        "http://control.example:8080/?",
    ):
        with pytest.raises(ValueError):
            local_origin(dict(lan, WEB_LOCAL_ORIGIN=bad))
    with boundary("reverse_proxy_https") as (client, app):
        with pytest.raises(ValueError):
            local_origin(app.config)
        app.config["WEB_LOCAL_ORIGIN"] = "https://control.example"
        mount_local(app, visit.path)
        cookie = visit.cookie(local_origin(app.config))
        assert cookie["secure"] and cookie["url"] == "https://control.example/local/"
        assert "domain" not in cookie and "expires" not in cookie
        client.set_cookie(cookie["name"], cookie["value"], path=cookie["path"])
        peer = dict(REMOTE_ADDR="127.0.0.1")
        for headers in (
            {},
            dict(FORWARDED, **{"X-Forwarded-Host": "other.example"}),
            dict(FORWARDED, **{"X-Forwarded-Proto": "http"}),
        ):
            assert (
                client.get(
                    "/local/login", headers=headers, environ_overrides=peer
                ).status_code
                == 403
            )
        page = client.get("/local/login", headers=FORWARDED, environ_overrides=peer)
        assert page.status_code == 200
        cookie = page.headers["Set-Cookie"]
        assert all(
            attr in cookie
            for attr in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/local")
        )
        assert visit.proof not in page.text + cookie


@pytest.mark.parametrize("loss", ["before", "after", "none", "rollback", "timeout"])
def test_guided_outcome(local, catalog, shared, listener, monkeypatch, loss):
    app, client, _, visit = local
    listener.visit = visit
    db = visit.database
    direct(catalog)
    path = f"/local/presentations/{shared[0]}"
    page = client.get(path)
    data = {name: field(page, name) for name in ("csrf_token", "confirm")}
    report = VisitRequest.report

    def interrupt(self, packet):
        if packet == b"show" and loss == "rollback":
            set_active_sequence(db, shared[0])
        if packet == b"committed" and loss == "after":
            self.peer.close()
            set_active_sequence(db, None)
        report(self, packet)

    monkeypatch.setattr(VisitRequest, "report", interrupt)
    if loss == "timeout":
        monkeypatch.setattr("postcardscene.runtime.local_visit.SHOW_TIMEOUT", 0.2)

        @event.listens_for(
            app.extensions["postcardscene.database"]._nowait_sessions.kw["bind"],
            "commit",
        )
        def suspend(conn):
            if not conn.get_execution_options().get("sqlite_write"):
                return
            wait_for(lambda: visit.outcome == "unknown")
            assert not visit.retire()

    if loss == "before":
        from flask import request
        from sqlalchemy.exc import SQLAlchemyError

        from postcardscene.web.local_visit import LEASE

        @event.listens_for(
            app.extensions["postcardscene.database"]._nowait_sessions.kw["bind"],
            "commit",
        )
        def disconnect(conn):
            if not conn.get_execution_options().get("sqlite_write"):
                return
            request.environ[LEASE].peer.close()
            raise SQLAlchemyError()

    response = client.post(path, data=data)
    if loss == "before":
        assert get_playback_settings(db).active_sequence_id is None
        set_active_sequence(db, shared[0])
    if loss in ("before", "after", "timeout"):
        wait_for(lambda: visit.outcome == "unknown")
        assert response.status_code in (403, 503)
        assert client.post(path, data=data).status_code == 403
    elif loss == "rollback":
        assert visit.outcome == "rollback"
        assert client.get(path).status_code == 200
    else:
        assert visit.outcome == "committed"
        assert response.location == path
        assert client.get(path).status_code == 403
    assert get_playback_settings(db).active_sequence_id == (
        None if loss == "after" else shared[0]
    )


def test_single_window_recovery(local):
    _, client, remote, visit = local
    page = client.get("/local/presentations")
    editor = client.post(
        "/local/presentations",
        data=dict(action="create", csrf_token=field(page, "csrf_token")),
        follow_redirects=True,
    )
    assert editor.request.path.startswith("/local/presentations/")
    assert 'target="_blank"' not in editor.text
    assert "Return to frame" in editor.text and "Draft saved" in editor.text
    assert 'href="/local/login"' in editor.text
    assert 'src="/local/static/photo-editor.js"' in editor.text
    other = remote.get(editor.request.path.removeprefix("/local"))
    assert 'target="_blank"' in other.text and "Return to frame" not in other.text
    assert visit.live


def test_old_show_completion_cannot_retire_replacement(
    local, shared, listener, catalog, monkeypatch
):
    app, client, _, visit = local
    listener.visit = visit
    direct(catalog)
    path = f"/local/presentations/{shared[0]}"
    page = client.get(path)
    data = {name: field(page, name) for name in ("csrf_token", "confirm")}
    report = VisitRequest.report
    replacement = LocalVisit(Event(), visit.path, visit.database)

    def delayed(self, packet):
        if packet == b"committed":
            self.peer.close()
            wait_for(lambda: visit.outcome == "unknown")
            visit.stop()
            replacement.start()
        report(self, packet)

    monkeypatch.setattr(VisitRequest, "report", delayed)
    try:
        assert client.post(path, data=data).status_code in (403, 503)
        assert replacement.live and replacement.outcome is None
        assert get_playback_settings(visit.database).active_sequence_id == shared[0]
    finally:
        replacement.stop()


def test_maintenance_week_and_new_sleep_override(local, monkeypatch):
    from html import unescape

    from postcardscene import playback_client
    from postcardscene.operating_schedule import (
        get_operating_schedule,
        replace_operating_schedule,
    )

    _, client, _, visit = local
    db = visit.database
    replace_operating_schedule(db, True, ())
    sample = playback_client.Observation(
        "setup", desired="sleep", phase="maintenance", maintenance_seconds=500
    )
    monkeypatch.setattr(playback_client, "read_status", lambda: sample)
    page = client.get("/local/schedule")
    assert "Draft saved" not in page.text
    token = field(page, "csrf_token")
    week = dict(csrf_token=token, week=unescape(field(page, "week")), enabled="y")
    week.update(
        {
            "windows-0-weekday": "6",
            "windows-0-start": "09:00",
            "windows-0-end": "12:00",
            "windows-0-mode": "sleep",
        }
    )
    with monkeypatch.context() as unavailable:
        unavailable.setattr(
            playback_client,
            "read_status",
            lambda: playback_client.Observation("missing"),
        )
        warning = client.post("/local/schedule", data=week)
        assert (
            "If maintenance is active" in warning.text
            and "Confirm Sleep" in warning.text
        )
        assert not get_operating_schedule(db).windows
    before = get_operating_schedule(db)
    client.post(
        "/local/schedule",
        data=dict(week, confirm_sleep=field(warning, "confirm_sleep")),
    )
    assert get_operating_schedule(db) == before
    saved = client.post("/local/schedule", data=week, follow_redirects=True)
    assert (
        "Schedule saved." in saved.text
        and "Maintenance continues until Return or expiry" in saved.text
    )
    before = get_operating_schedule(db)
    assert len(before.windows) == 1
    data = dict(
        csrf_token=token,
        authority=unescape(field(saved, "authority")),
        state="sleep",
        duration_minutes=30,
    )
    path = "/local/schedule/override"
    prompt = client.post(path, data=data)
    override = prompt.text.split('action="/local/schedule/override"')[1].split(
        "</form>"
    )[0]
    assert "ends setup immediately" in override and "Confirm Sleep" in override
    assert "Current saved windows" not in prompt.text
    data["confirm_sleep"] = field(prompt, "confirm_sleep")
    for mode in ("presentation", "screensaver"):
        rejected = client.post(path, data=dict(data, state=mode))
        assert get_operating_schedule(db) == before
        assert "Confirm Sleep no longer matches" in rejected.text
    data["duration_minutes"] = 15
    assert "Confirm Sleep no longer matches" in client.post(path, data=data).text
    assert get_operating_schedule(db) == before
    data["duration_minutes"] = 30
    assert client.post(path, data=data).status_code == 302
    assert get_operating_schedule(db).override_mode == "sleep"
