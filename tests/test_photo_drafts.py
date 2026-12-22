"""Draft-only persistence, bounded correction and backup protection."""

from dataclasses import replace
from itertools import combinations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from postcardscene import domain as d
from postcardscene import photo_drafts as service
from postcardscene.accounts import Administrator, revoke_sessions
from postcardscene.draft_snapshot import (
    MAX_BYTES,
    Content,
    Decision,
    compact,
    decode,
    encode,
)
from postcardscene.persistence import Database
from postcardscene.photo_drafts import Conflict, Drafts, StorageError
from postcardscene.photo_groups import Folder, Group
from postcardscene.resource_health import evaluate_space

LOCAL = "local_directory"


@pytest.fixture
def book(catalog):
    db, _, _, policy = catalog
    with db.transaction() as session:
        session.add(
            Administrator(
                id=1, username="owner", password_hash="unused", session_id="login"
            )
        )
    return Drafts(db, policy, "login")


def test_durable_page_correction_and_logout(book, catalog, monkeypatch):
    db, _, root, policy = catalog
    first = book.create()
    draft = book.change(
        first.summary, name="", seconds="12?", fit="cover", mode="shuffle"
    )
    assert first.summary.revision != draft.summary.revision
    with pytest.raises(Conflict):
        book.rename(first.summary, "old")
    for _ in range(service.PAGE_SIZE):
        book.create()
    page = book.page()
    assert len(page) == service.PAGE_SIZE and book.page(page[-1]) == (draft.summary,)
    revoke_sessions(db)
    with pytest.raises(Conflict):
        book.page()
    with pytest.raises(Conflict):
        book.delete(draft.summary)
    with db.transaction() as session:
        login = session.get(Administrator, 1).session_id
    monkeypatch.setattr(
        service, "time_ns", lambda: draft.summary.modified_ns + 3600 * 10**9
    )
    fresh = Drafts(Database(db.path), policy, login)
    assert fresh.resume(draft.summary.id) == draft
    renamed = fresh.rename(draft.summary, "New")
    assert renamed.content == replace(draft.content, name="New")
    assert renamed.summary.revision != draft.summary.revision
    fresh.delete(renamed.summary)
    with pytest.raises(Conflict):
        fresh.resume(renamed.summary.id)
    assert len(fresh.page()) == service.PAGE_SIZE


def test_capacity_and_pressure(book, catalog, monkeypatch):
    root = catalog[2]
    draft = book.create()
    names = tuple(f"{i}.jpg" for i in range(768))
    with pytest.raises(ValueError):
        book.add(draft.summary, LOCAL, str(root), picks=names[:513])
    for i, count in enumerate([768, 768, 512]):
        for start in range(0, count, 64):
            draft = book.add(
                draft.summary,
                LOCAL,
                str(root / str(i)),
                picks=names[start : start + 64],
            )
        if i == 0:
            with pytest.raises(ValueError):
                book.add(draft.summary, LOCAL, str(root / "0"), picks=["extra.jpg"])
    with pytest.raises(ValueError):
        book.add(draft.summary, LOCAL, str(root / "2"), picks=["extra.jpg"])
    for i in range(13):
        draft = book.add(draft.summary, LOCAL, str(root / str(i)))
    with pytest.raises(ValueError):
        book.add(draft.summary, LOCAL, str(root / "extra"))
    assert book.resume(draft.summary.id) == draft
    for free in [0, -1]:
        monkeypatch.setattr(
            service,
            "inspect_resource",
            lambda *_: evaluate_space("durable_state", 10 << 30, free),
        )
        with pytest.raises(StorageError):
            book.rename(draft.summary, "new")
    reduced = book.remove(draft.summary, 2, names[511])
    assert len(reduced.content.groups[2].picks) == 511
    free = 512 << 20
    assert book.rename(reduced.summary, "ok").low_space


def test_member_limit_and_failed_commit(book, monkeypatch):
    original = book.create()
    limit = 4 << 30
    sizes = iter([limit - 4096, limit, limit, limit + 4096])
    with monkeypatch.context() as patch:
        patch.setattr(service, "database_bytes", lambda _: next(sizes))
        allowed = book.rename(original.summary, "at limit")
        with pytest.raises(StorageError):
            book.rename(allowed.summary, "too large")
    assert book.resume(original.summary.id) == allowed
    with book.database.transaction(write=True) as session:
        session.connection().exec_driver_sql("""CREATE TRIGGER fail_update AFTER UPDATE ON photo_draft
            BEGIN SELECT RAISE(ABORT,'full'); END""")
    with pytest.raises(StorageError):
        book.rename(allowed.summary, "failure")
    assert book.resume(original.summary.id) == allowed


def test_maximum_encoded_snapshot(book):
    # Linux permits C0 controls other than NUL. Use six-byte JSON escapes
    # and a distinct three-character base-16 suffix for every direct name.
    names = tuple(
        "\x01" * 248
        + "".join(chr(14 + ((n >> shift) & 15)) for shift in (8, 4, 0))
        + ".jpg"
        for n in range(2048)
    )
    groups = []
    for i in range(16):
        prefix = f"/photos/{i:02}/"
        path = prefix + "\x01" * 2451 + "α🖼" + "a" * (4096 - len(prefix) - 2453)
        assert (
            len(compact(dict(path=path, recursive=False))) == d.MAX_CONFIGURATION_BYTES
        )
        folder = Folder(2**63 - 1 - i, "mounted_directory", path, False, f"{i:064x}")
        groups.append(Group(folder, names[i * 128 : (i + 1) * 128]))
    decisions = tuple(
        Decision(a, b, "broader", "d" * 64) for a, b in combinations(range(16), 2)
    )
    content = Content(
        "\x02" * 128,
        "\x03" * 128,
        "contain",
        "ordered",
        tuple(groups),
        decisions,
        (2**63 - 1, "a" * 64, "b" * 64),
    )
    payload = encode(content)
    assert decode(content.name, payload) == content
    with book.writer() as (session, owner, warning):
        draft = book._insert(session, owner, content, warning)
    with book.database.transaction() as session:
        _, targets = book.page_with_targets(session)
        assert targets[draft.summary.id] == content.baseline
    print(
        "JSON bytes",
        len(payload),
        "including title",
        len(payload) + len(compact(content.name)),
    )
    assert len(payload) < MAX_BYTES
    with pytest.raises(d.DomainError, match="too large"):
        decode("", b"x" * (MAX_BYTES + 1))


def test_source_instance_never_copied_or_edited(catalog):
    db, identity, _, _ = catalog
    with db.transaction() as session:
        source = d.get_source(session, identity)
        original = source.instance
        source.name = "New"
        clone = d.Source(
            name=source.name,
            configuration=source.configuration,
            kind=source.kind,
            enabled=True,
            instance=original,
        )
        session.add(clone)
        session.flush()
        assert len(bytes.fromhex(clone.instance)) == 32 and clone.instance != original
    with pytest.raises(IntegrityError), db.transaction() as session:
        d.get_source(session, identity).instance = "1" * 64
    with db.transaction() as session:
        assert (
            session.scalar(select(d.Source.instance).where(d.Source.id == identity))
            == original
        )
