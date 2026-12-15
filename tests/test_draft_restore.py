"""Whole archive rollback and replacement with the #170 host fixture."""

import pytest
from PIL import Image
from test_backup_restore import built as built
from test_backup_restore import publish_snapshot
from test_backup_restore import restorable as restorable
from test_backup_restore import staging as staging
from test_restore_execution import before, initialize_replacement
from test_restore_execution import managed as managed

from postcardscene import domain
from postcardscene import guided_photos as guided
from postcardscene.accounts import Administrator
from postcardscene.backup import capture
from postcardscene.backup import restore_execute as engine
from postcardscene.backup.files import DB_NAME, BackupError
from postcardscene.catalog_reconciliation import reconcile_filesystem_source
from postcardscene.persistence import Database
from postcardscene.photo_drafts import Conflict, Drafts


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


@pytest.mark.parametrize("replacement", [False, True])
def test_restore_draft_authority(
    managed, built, restorable, catalog, replacement, monkeypatch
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
    reconcile_filesystem_source(database, identity, policy)
    draft = original.rename(original.create().summary, "Archived")
    draft = original.add(draft.summary, "local_directory", str(root))
    proof = guided.preview(original, draft.summary).proof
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
        fresh = account(restored, policy)
        assert fresh.login not in logins
        logins.add(fresh.login)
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
        for form in stale:
            reject(fresh, form, proof)
        stale.extend([current.summary, edited.summary])
        fresh.delete(edited.summary)
