"""Saving another presentation must never reconnect missing dependencies."""

import re
import sqlite3
from contextlib import closing
from threading import Event

import pytest
from sqlalchemy.exc import OperationalError
from test_display_planner import step
from test_guided_photos import direct, photo
from test_photo_setup import listener as listener
from test_presentations import draft, field, save, show
from test_saved_configuration import shared as shared
from test_saved_deletion import state

from postcardscene import domain as d
from postcardscene.display_planner import DisplayPlanner
from postcardscene.runtime.catalog_refresh import CatalogRefreshWorker
from postcardscene.settings import select_sequence


@pytest.mark.parametrize("missing", ["Widget", "Source"])
@pytest.mark.parametrize("selected", [True, False])
def test_unrelated_save(shared, sources_ui, catalog, listener, missing, selected):
    _, client, db, _, root = sources_ui
    target, _, _ = shared
    direct(catalog)
    folder = root / "New"
    folder.mkdir()
    photo(folder / "new.jpg")
    originals = {p: p.read_bytes() for p in root.rglob("*.jpg")}
    manager = "/presentations"
    url = f"{manager}/{target}"
    advanced = f"/sequences/{target}"
    page = client.get(manager)
    token = field(page, "csrf_token")

    def post(route=manager, **data):
        return client.post(
            route, data=dict(csrf_token=token, **data), follow_redirects=True
        )

    edit = dict(action="edit", source=target, edit_proof=field(page, "edit_proof"))
    resume = post(**edit).request.path
    deletion = field(client.get(advanced + "/edit"), "delete_proof")
    confirm = field(client.get(url), "confirm")
    if selected:
        with db.transaction(write=True) as session:
            select_sequence(session, target)
    with closing(sqlite3.connect(db.path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        if missing == "Widget":
            conn.execute("UPDATE scene_placement SET widget_id=2")
        else:
            conn.execute("UPDATE widget SET source_id=2")

    warning = f"A {missing} is missing"
    assert warning in client.get(manager).text
    assert client.get(url).status_code == 409
    before = state(db)
    healthy = save(post, draft(folder))
    assert healthy == "/presentations/2"
    with db.transaction() as session:
        source = d.list_sources(session)[-1].id
    assert CatalogRefreshWorker(db, catalog[3], Event()).consume_one()
    if selected:
        plan = DisplayPlanner(db).next()
        assert plan.step is None, plan.step.media
    else:
        form = client.get(advanced + "/edit")
        assert "delete_proof" not in form.text
        assert not re.search('name="edit_proof"[^>]*value="[^"]+"', form.text)
    current = client.get(manager)
    assert warning in current.text and f'href="{url}"' not in current.text
    assert f'name="source" value="{target}"' not in current.text
    assert f'action="{url}/delete"' not in current.text
    assert client.get(url).status_code == 409
    assert before <= state(db)
    saved = state(db)
    assert post(**edit).status_code == 409
    assert post(url, confirm=confirm).status_code == 409
    assert post(advanced + "/delete", delete_proof=deletion).status_code == 409
    assert client.get(resume).status_code == 200
    assert state(db) == saved
    show(client, post, healthy)
    assert step(DisplayPlanner(db)).media == ((source, "new.jpg"),)
    assert all(p.read_bytes() == data for p, data in originals.items())


def test_contended_allocation_and_rollback(shared, catalog):
    db, _, _, _ = catalog
    with closing(sqlite3.connect(db.path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("UPDATE widget SET source_id=2")
        conn.execute("UPDATE scene_placement SET widget_id=2")

    def allocate(session):
        source = d.create_source(
            session, name="New", kind="local_directory", configuration={}
        )
        widget = d.create_widget(
            session, name="New", kind="image", configuration={}, source_id=source.id
        )
        return source.id, widget.id

    before = state(db)
    with pytest.raises(RuntimeError, match="abort"):
        with db.transaction(write=True) as session:
            assert allocate(session) == (3, 3)
            with pytest.raises(OperationalError, match="locked"):
                with db.transaction(write=True, nowait=True) as competing:
                    allocate(competing)
            raise RuntimeError("abort")
    assert state(db) == before
    with db.transaction(write=True) as session:
        assert allocate(session) == (3, 3)
    with db.transaction(write=True) as session:
        assert allocate(session) == (4, 4)
    assert before <= state(db)
