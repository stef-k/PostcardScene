import pytest

from postcardscene.session_secret import initialize_secret


@pytest.fixture(autouse=True)
def installation_secret(tmp_path, monkeypatch):
    path = tmp_path / "session.key"
    initialize_secret(path)
    monkeypatch.setattr("postcardscene.web.DEFAULT_SECRET_PATH", path)
    return path


@pytest.fixture
def catalog(tmp_path):
    from postcardscene import domain as d
    from postcardscene.filesystem_source import PathPolicy
    from postcardscene.persistence import Database
    from postcardscene.schema import upgrade_database

    root = tmp_path / "photos"
    root.mkdir()
    db = Database(tmp_path / "catalog.sqlite3")
    upgrade_database(db.path)
    with db.transaction() as session:
        source_id = d.create_source(
            session,
            name="Photos",
            kind="local_directory",
            configuration={"path": str(root), "recursive": True},
        ).id
    yield db, source_id, root, PathPolicy([root])
    db.engine.dispose()


@pytest.fixture
def sources_ui(catalog):
    import re

    from postcardscene.accounts import set_password
    from postcardscene.web import create_app

    db, source_id, root, _ = catalog
    app = create_app(
        {"TESTING": True, "DATABASE_PATH": db.path, "MEDIA_ALLOWED_ROOTS": [str(root)]}
    )
    set_password(db, "admin", "sources test password", initial=True)
    client = app.test_client()
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', client.get("/login").text
    )[1]
    client.post(
        "/login",
        data={
            "username": "admin",
            "password": "sources test password",
            "csrf_token": token,
        },
    )
    yield app, client, db, source_id, root
    app.extensions["postcardscene.database"].engine.dispose()


@pytest.fixture
def source_post(sources_ui):
    import re

    _, client, _, _, root = sources_ui
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', client.get("/sources/new").text
    )[1]

    def post(route="/sources/new", **changes):
        data = dict(
            name="Library",
            kind="local_directory",
            path=str(root),
            recursive="y",
            enabled="y",
            csrf_token=token,
        )
        data.update(changes)
        return client.post(
            route,
            data={key: value for key, value in data.items() if value is not None},
            follow_redirects=True,
        )

    return post


@pytest.fixture
def video_counters(monkeypatch):
    from pathlib import Path

    from postcardscene.video_policy import MIB

    counters = {
        ("self", "cgroup"): "0::/system.slice/system-postcardscene.slice/web.service",
        ("proc", "vmstat"): "nr_foll_pin_acquired 3\nnr_foll_pin_released 3",
        ("proc", "meminfo"): "MemAvailable: 8388608 kB",
    }
    for unit, current, spare in [
        ("system.slice", 1000, 608),
        ("system-postcardscene.slice", 180, 608),
        ("web.service", 60, 14),
        ("postcardscene-runtime.service", 90, 582),
        ("caddy.service", 30, 12),
    ]:
        counters[unit, "memory.stat"] = (
            f"anon {current * MIB}\nsock 0\nkernel 0\nfile 0\nactive_file 0\ninactive_file 0"
            "\nfile_dirty 0\nfile_writeback 0\nshmem 0\nunevictable 0"
        )
        counters[unit, "memory.current"] = str(current * MIB)
        counters[unit, "memory.swap.current"] = "0"
        for limit in ("memory.max", "memory.high"):
            counters[unit, limit] = str((current + spare) * MIB)
    original = Path.read_text

    def read(path, *args, **kwargs):
        key = path.parent.name, path.name
        return counters[key] if key in counters else original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    return counters
