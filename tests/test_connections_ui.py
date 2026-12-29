import os
import re

from sqlalchemy import select

from postcardscene.connections import records
from postcardscene.domain import Source


def test_transport_csrf_revision_and_restore(sources_ui, monkeypatch):
    app, client, db, _, _ = sources_ui
    base = "http://127.0.0.1:8080"
    route = "/sources/connections"
    assert client.get(route + "/new").status_code == 403
    client.set_cookie(
        app.config["SESSION_COOKIE_NAME"],
        client.get_cookie(app.config["SESSION_COOKIE_NAME"]).value,
        domain="127.0.0.1",
    )
    page = client.get(route + "/new", base_url=base)
    assert page.status_code == 200
    key = os.urandom(32)
    monkeypatch.setattr(records.files, "key", lambda: key)
    fields = dict(
        name="Tracker",
        project="5",
        network="public",
        origin="https://git.example",
        auth="token",
        minutes="15",
        token="synthetic-ui-marker",
        enabled="y",
    )

    def post(op, **extra):
        response = client.post(
            route,
            base_url=base,
            headers={"Origin": base},
            data=dict(fields, op=op, **extra),
        )
        assert "synthetic-ui-marker" not in response.text
        return response

    assert post("save").status_code == 400
    fields["csrf_token"] = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', page.text
    )[1]
    assert post("save").status_code == 200
    with db.transaction() as session:
        source = session.scalar(select(Source).where(Source.kind == "project_issues"))
        saved = records.snapshot(source, session.get(records.Binding, source.id))
    assert saved.secret() == b"synthetic-ui-marker"
    fields.update(instance=saved.instance, revision=saved.revision)
    assert (
        "synthetic-ui-marker"
        not in client.get(route + "/" + saved.instance, base_url=base).text
    )
    with db.transaction(write=True) as session:
        records.revoke(session, all_connections=True)
        session.flush()
        revision = session.scalar(select(records.Binding.revision))
    assert post("save").json["error"] == "conflict"
    fields["revision"] = revision
    for op in ("test", "retry", "save"):
        assert post(op).json["error"] == "review"
    assert post("save", review="yes").status_code == 200
    app.config["WEB_BIND_HOST"] = "0.0.0.0"
    assert post("save").status_code == 403
