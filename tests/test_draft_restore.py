"""Whole archive rollback and replacement with the #170 host fixture."""

import re

import pytest
from PIL import Image
from test_backup_restore import built as built
from test_backup_restore import publish_snapshot
from test_backup_restore import restorable as restorable
from test_backup_restore import staging as staging
from test_restore_execution import before, initialize_replacement
from test_restore_execution import managed as managed
from test_sequences_ui import draft_fields

from postcardscene import domain, rich_drafts
from postcardscene import guided_photos as guided
from postcardscene.accounts import Administrator
from postcardscene.backup import capture
from postcardscene.backup import restore_execute as engine
from postcardscene.backup.files import DB_NAME, BackupError
from postcardscene.catalog_reconciliation import reconcile_filesystem_source
from postcardscene.persistence import Database
from postcardscene.photo_drafts import Conflict, Drafts
from postcardscene.web import create_app


def login(client):
    def csrf(path):
        return re.search(
            r'name="csrf_token"[^>]*value="([^"]+)"', client.get(path).text
        )[1]

    result = client.post(
        "/login",
        data=dict(
            username="private-admin",
            password="test password",
            csrf_token=csrf("/login"),
        ),
    )
    assert result.status_code == 302
    return csrf("/presentations")


def reject_forms(client, token, draft, proof, status):
    editor = "/presentations/draft/" + draft.id
    for url, fields in [
        ("/presentations", dict(action="rename", id=draft.id, name="Old")),
        ("/presentations", dict(action="delete", id=draft.id)),
        (
            editor,
            dict(
                action="settings",
                name="Old",
                seconds="3",
                mode="ordered",
                fit="contain",
            ),
        ),
        (editor, dict(action="save", proof=proof)),
    ]:
        result = client.post(
            url, data=dict(csrf_token=token, revision=draft.revision, **fields)
        )
        assert result.status_code == status


def account(database, policy):
    with database.transaction() as session:
        admin = session.get(Administrator, 1)
        assert admin.password_hash == "private-account-hash"
        return Drafts(database, policy, admin.session_id)


def reject(book, summary, proof):
    for action in [
        lambda: book.rename(summary, "stale"),
        lambda: book.change(summary, seconds="4"),
        lambda: book.delete(summary),
        lambda: guided.save(book, summary, proof),
    ]:
        with pytest.raises(Conflict):
            action()


def capture_browser(
    database, root, summary, sequence_id, monkeypatch, installation_secret
):
    # Exercise the actual cookie and CSRF boundary with the fixture account hash.
    monkeypatch.setattr("postcardscene.accounts.check_password_hash", lambda *_: True)
    installation_secret.write_bytes((database.path.parent / "session.key").read_bytes())
    config = dict(TESTING=True, MEDIA_ALLOWED_ROOTS=[str(root)])
    app = create_app(dict(config, DATABASE_PATH=database.path))
    browser = app.test_client()
    token = login(browser)
    cookie = browser.get_cookie(app.config["SESSION_COOKIE_NAME"])
    url = "/presentations/draft/" + summary.id
    page = browser.post(
        url,
        data=dict(csrf_token=token, revision=summary.revision, action="preview"),
    )
    web_proof = page.json["proof"]
    edit = f"/sequences/{sequence_id}/edit"
    stored = browser.get(edit)
    reference = re.search(r"Show · ([A-F0-9-]+)", stored.text)[1]
    advanced = draft_fields(stored)
    app.extensions["postcardscene.database"].engine.dispose()
    return config, cookie, token, url, web_proof, edit, advanced, reference


def reject_browser(state, fresh, stale, edited):
    config, cookie, token, url, web_proof, edit, advanced, reference = state
    app = create_app(dict(config, DATABASE_PATH=fresh.database.path))
    browser = app.test_client()
    browser.set_cookie(cookie.key, cookie.value)
    assert browser.get(url).status_code == 302
    reject_forms(browser, token, stale[0], web_proof, 302)
    fresh_token = login(browser)
    replay = browser.post(
        edit, data=dict(advanced, csrf_token=fresh_token, name="Stale")
    )
    assert "Reopen Sequences" in replay.text
    stored = browser.get(edit)
    assert f"Show · {reference}" in stored.text
    assert (
        f"Possible original · Show · {reference}" in browser.get("/presentations").text
    )
    current = draft_fields(stored)
    assert current["name"] == "Show"
    assert current["edit_proof"] != advanced["edit_proof"]
    reject_forms(browser, token, stale[0], web_proof, 400)
    for previous in stale:
        reject_forms(browser, fresh_token, previous, web_proof, 409)
    assert browser.get(url).status_code == 200
    replay = browser.post(
        url,
        data=dict(
            csrf_token=fresh_token,
            action="save",
            revision=edited.summary.revision,
            proof=web_proof,
        ),
    )
    assert replay.status_code == 409
    latest = fresh.resume(edited.summary.id)
    assert latest.summary == edited.summary and latest.content == edited.content
    app.extensions["postcardscene.database"].engine.dispose()


@pytest.mark.parametrize("replacement", [False, True])
def test_restore_draft_authority(
    managed, built, restorable, catalog, replacement, monkeypatch, installation_secret
):
    ids, _, _ = managed
    scratch, _, _ = built
    _, _, root, policy = catalog
    # Restore runs as root, which cannot host the runtime socket. Use the same
    # packet decoder and pinned reader directly for this single group.
    import json

    from postcardscene.photo_client import PhotoClient
    from postcardscene.photo_sample import ReadBudget, inspect_folder

    monkeypatch.setattr(
        PhotoClient,
        "exchange",
        lambda self, packet, deadline: json.dumps(
            inspect_folder(policy, packet, ReadBudget())
        ).encode(),
    )
    database = Database(scratch / DB_NAME)
    original = account(database, policy)
    photo = root / "test.jpg"
    Image.new("RGB", (20, 30)).save(photo)
    with database.transaction() as session:
        source = domain.create_source(
            session,
            name="Album",
            kind="local_directory",
            configuration=dict(path=str(root), recursive=False),
        )
        identity = source.id
        widget = domain.create_widget(
            session, name="Photo", kind="image", configuration={}, source_id=identity
        )
        scene = domain.create_scene(
            session, name="Scene", layout="single", placements=[("main", widget.id)]
        )
        sequence = domain.create_sequence(
            session, name="Show", mode="ordered", memberships=[(scene.id, None)]
        )
        sequence_id, archived_instance = sequence.id, sequence.instance
    reconcile_filesystem_source(database, identity, policy)
    saved, activation = guided.saved_review(original, sequence_id)
    with database.transaction() as session:
        option = guided.selection_option(original, session, sequence_id)
    delete_token = guided.delete_proof(original, saved.baseline)
    edit_token = guided.edit_proof(original, saved)
    targeted = guided.start_edit(original, sequence_id, edit_token)
    draft = original.rename(original.create().summary, "Archived")
    draft = original.add(draft.summary, "local_directory", str(root))
    proof = guided.preview(original, draft.summary).proof
    browser_state = capture_browser(
        database, root, draft.summary, sequence_id, monkeypatch, installation_secret
    )
    rich_key = rich_drafts.create(
        original, "sequence", sequence_id, instance=archived_instance
    )
    with database.transaction() as session:
        rich_row, rich_content = rich_drafts.read(original, session, rich_key)
        revisions = {rich_row.revision}
    archive = publish_snapshot(scratch, restorable)
    later = original.change(draft.summary, seconds="9")
    original.delete(later.summary)
    if replacement:
        initialize_replacement(ids)
    old = before(ids)

    def fail(session):
        engine_original(session)
        raise OSError

    engine_original = engine.revoke_restored_access
    with monkeypatch.context() as patch:
        patch.setattr(engine, "revoke_restored_access", fail)
        with pytest.raises(BackupError, match="rolled_back"):
            engine.restore_archive(archive)
        assert before(ids) == old
    logins = {original.login}
    stale = [draft.summary, later.summary]
    for _ in range(2):
        engine.restore_archive(archive)
        assert capture.KEY.read_bytes() == (scratch / "session.key").read_bytes()
        restored = Database(capture.DATABASE)
        with restored.transaction() as session:
            assert (
                domain.get_sequence(session, sequence_id).instance == archived_instance
            )
        fresh = account(restored, policy)
        with restored.transaction() as session:
            row, content = rich_drafts.read(fresh, session, rich_key)
            assert content == rich_content and row.revision not in revisions
            revisions.add(row.revision)
        assert fresh.login not in logins
        logins.add(fresh.login)
        with pytest.raises(Conflict):
            guided.delete_saved(fresh, sequence_id, delete_token)
        with pytest.raises(Conflict):
            guided.activate_option(fresh, option)
        with pytest.raises(Conflict):
            guided.show(fresh, sequence_id, activation)
        recovered = fresh.resume(targeted.summary.id)
        assert recovered.content == targeted.content and not recovered.conflicts
        assert recovered.content.baseline == saved.baseline
        assert (
            recovered.content.groups[0].folder.instance
            == saved.groups[0].saved.instance
        )
        with pytest.raises(Conflict):
            guided.start_edit(fresh, sequence_id, edit_token)
        with pytest.raises(Conflict):
            fresh.rename(targeted.summary, "Old")
        assert (
            fresh.rename(recovered.summary, "Recovered").content.baseline
            == saved.baseline
        )
        current = fresh.resume(draft.summary.id)
        assert current.content == draft.content and not current.conflicts
        assert current.summary.modified_ns == draft.summary.modified_ns
        assert current.summary.revision not in {s.revision for s in stale}
        with pytest.raises(Conflict):
            Drafts(restored, policy, original.login).delete(current.summary)
        with pytest.raises(Conflict):
            guided.save(fresh, current.summary, proof)
        photo.rename(root / "gone.tmp")
        with pytest.raises(guided.ConfirmationError):
            guided.preview(fresh, current.summary)
        (root / "gone.tmp").rename(photo)
        edited = fresh.change(current.summary, seconds="9")
        reject_browser(browser_state, fresh, stale, edited)
        for form in stale:
            reject(fresh, form, proof)
        stale.extend([current.summary, edited.summary])
        fresh.delete(edited.summary)
        resumed = fresh.resume(targeted.summary.id)
        review = guided.preview(fresh, resumed.summary)
        assert guided.save(fresh, resumed.summary, review.proof)[0] == sequence_id


@pytest.mark.parametrize("replacement", [False, True])
def test_restored_connections_require_review_and_preserve_utility_links(
    managed, built, restorable, replacement, monkeypatch
):
    import os

    from sqlalchemy import select

    from postcardscene.connections import records

    scratch = built[0]
    db = Database(scratch / DB_NAME)
    key = os.urandom(32)
    monkeypatch.setattr(records.files, "key", lambda: key)
    config = dict(
        kind="immich",
        account="00000000-0000-0000-0000-000000000001",
        network="public",
        auth="token",
        minutes=15,
        version=1,
        origin="https://photos.example:443",
        originals=False,
    )
    from test_data_panels import FEED, FIELD, JSON
    from test_weather import CONFIG

    from postcardscene import saver

    mapped = records.prepare(None, "Data", True, dict(JSON, auth="token"), b"fixture")
    feed = records.prepare(None, "News", True, FEED, b"")
    weather = records.prepare(None, "Berlin", True, CONFIG, b"")
    options = dict(units="F", place=False, icon=True, today=False, humidity=True)
    saved = records.prepare(None, "Photos", True, config, b"fixture")
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
        records.save(session, None, weather)
        records.save(session, None, mapped)
        records.save(session, None, feed)
        saver.replace(
            session,
            saver.snapshot(session)["revision"],
            [
                dict(
                    kind="weather",
                    binding=weather.instance + weather.revision,
                    options=options,
                ),
                dict(kind="date"),
                dict(kind="feed", binding=feed.instance + feed.revision, options={}),
                dict(
                    kind="mapped",
                    binding=mapped.instance + mapped.revision,
                    options=dict(mapping=FIELD["id"]),
                ),
            ],
        )
        revision = saver.snapshot(session)["revision"]
    db.engine.dispose()
    archive = publish_snapshot(scratch, restorable)
    if replacement:
        initialize_replacement(managed[0])
        key = os.urandom(32)
    engine.restore_archive(archive)
    db = Database(capture.DATABASE)
    with db.transaction(write=True) as session:
        source = session.scalar(
            select(domain.Source).where(domain.Source.instance == saved.instance)
        )
        restored = saver.snapshot(session)
        assert restored["revision"] != revision
        row, date, news, value = restored["rows"]
        assert news["error"] == value["error"] == "review"
        assert value["options"] == dict(mapping=FIELD["id"])
        target = session.scalar(
            select(domain.Source).where(domain.Source.instance == mapped.instance)
        )
        held = records.snapshot(target, session.get(records.Binding, target.id))
        assert (
            held.review
            and held.envelope == (None, None, None)
            and held.config == mapped.config
        )
        saver.replace(session, restored["revision"], [date])
        repaired = records.prepare(
            held, held.name, True, held.config, b"fresh", confirmed=True
        )
        records.save(session, held, repaired)
        assert (
            records.data_source(session, target, "mapped_json", FIELD["id"]).secret()
            == b"fresh"
        )
        assert row["identity"]["code"] == weather.instance and row["options"] == options
        assert (
            row["error"] == "review"
            and not row["binding"]
            and date == dict(kind="date")
        )
        old = records.snapshot(source, session.get(records.Binding, source.id))
        assert old.config == config and old.review and old.revision != saved.revision
        assert old.envelope == (None, None, None)
        with pytest.raises(records.Fault, match="review"):
            old.authorize({})
        with pytest.raises(records.Fault, match="token"):
            records.prepare(old, old.name, True, config, b"", confirmed=True)
        fresh = records.prepare(old, old.name, True, config, b"fresh", confirmed=True)
        records.save(session, old, fresh)
    with db.transaction() as session:
        result = records.current(session, saved.instance, fresh.revision)[2]
        result.authorize({})
        assert result.secret() == b"fresh"
    db.engine.dispose()
