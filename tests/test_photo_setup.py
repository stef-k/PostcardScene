"""Remote setup with the runtime socket and real disposable photo helper."""

import base64
import io
import json
from contextlib import closing
from threading import Event
from time import monotonic
from unittest.mock import MagicMock

import pytest
from PIL import Image
from test_photo_drafts import book as book

from postcardscene import photo_client
from postcardscene.photo_client import photos
from postcardscene.runtime import photo_listener


@pytest.fixture
def listener(catalog, tmp_path, monkeypatch):
    path = str(tmp_path / "photos.sock")
    for module in (photo_listener, photo_client):
        monkeypatch.setattr(module, "SOCKET_PATH", path)
    server = photo_listener.PhotoListener(catalog[3], Event())
    server.start()
    try:
        yield server
    finally:
        server.join()


@pytest.mark.parametrize("failure", ["malformed", "browse", "timeout"])
def test_terminal_check_retires_connection(catalog, listener, monkeypatch, failure):
    root = str(catalog[2])
    candidates = [["missing.png", 1, 2]]
    request = dict(
        kind="local_directory",
        path=root,
        recursive=False,
        action="check_picks",
        candidates=candidates,
    )
    check = json.dumps(request).encode()
    deadline = monotonic() + 5
    with closing(photo_client.PhotoClient()) as client:
        assert json.loads(client.exchange(check, deadline))["error"] == "no_picks"
        child = listener.child
        packet = b"{"
        if failure == "browse":
            packet = json.dumps(
                dict(request, action="browse", candidates=None)
            ).encode()
        elif failure == "timeout":
            monkeypatch.setattr(photo_listener, "monotonic", lambda: monotonic() + 4)
            packet = check
        expected = "timeout" if failure == "timeout" else "invalid"
        assert json.loads(client.exchange(packet, deadline)) == {"error": expected}
        try:
            assert client.exchange(check, deadline) == b""
        except (BrokenPipeError, ConnectionResetError):
            pass
        assert client.connection.recv(1) == b""
        assert not child.is_alive()

    photo = catalog[2] / "fresh.png"
    Image.new("RGB", (10, 10)).save(photo)
    item = [photo.name, photo.stat().st_size, photo.stat().st_mtime_ns]
    assert photos("check_picks", root, candidates=[item])["images"][0]["item"] == item
    assert listener.child is not child


def test_private_photo_reads(catalog, listener, tmp_path):
    root = catalog[2]
    album = root / "Album"
    album.mkdir()
    (root / "outside").symlink_to(tmp_path)
    assert photos("browse", str(root))["folders"] == ["Album"]
    assert photos("browse", str(root / "outside"))["error"] == "invalid"
    assert photos("sample", str(root))["error"] == "empty"
    (root / "clip.mp4").touch()
    assert photos("sample", str(root))["error"] == "unsupported"
    assert photos("sample", str(root / "missing"))["error"] == "unavailable"
    path = album / "portrait.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (640, 320), "green").save(path, exif=exif)
    (preview,) = photos("sample", str(root), True)["images"]
    with Image.open(io.BytesIO(base64.b64decode(preview["photo"]))) as photo:
        assert photo.size == (160, 320)
    path.rename(tmp_path / "secret.jpg")
    path.symlink_to(tmp_path / "secret.jpg")
    assert photos("check", str(root), True, [preview["item"]])["error"] == "invalid"
    for i in range(513):
        (album / str(i)).touch()
    assert photos("sample", str(album))["error"] == "limit"


def test_setup_without_roots_or_runtime(sources_ui, source_post, monkeypatch, tmp_path):
    app, client, _, _, root = sources_ui
    monkeypatch.setattr(photo_client, "SOCKET_PATH", str(tmp_path / "offline.sock"))
    page = source_post("/presentations", action="create")
    revision = page.text.split('data-revision="')[1].split('"')[0]
    assert (
        "Check that the runtime"
        in source_post(page.request.path, action="browse", revision=revision).text
    )
    app.config["MEDIA_ALLOWED_ROOTS"] = ()
    assert "No approved folders" in client.get("/presentations").text


def test_exact_sample_skips_unavailable_members_only(catalog, listener):
    root = catalog[2]
    for name in ("before.png", "photo.png", "after.png"):
        Image.new("RGB", (20, 10)).save(root / name)
    (root / "link.png").symlink_to(root / "before.png")
    (root / "broken.jpg").write_bytes(b"bad")
    names = ["missing.png", "broken.jpg", "link.png", "photo.png"]
    reply = photos("picks", str(root), candidates=names)
    assert reply["missing"] == ["missing.png", "link.png"]
    assert reply["unsupported"] == ["broken.jpg"]
    (sample,) = reply["images"]
    assert sample["item"][0] == "photo.png"
    broken = root / "broken.jpg"
    item = [broken.name, broken.stat().st_size, broken.stat().st_mtime_ns]
    for action in ("check", "check_picks"):
        assert photos(action, str(root), candidates=[item])["error"] == "unsupported"
        missing = ["gone.jpg", 1, 2]
        assert photos(action, str(root), candidates=[missing])["error"] == "no_picks"
    stale = ["before.png", 0, 0]
    checked = photos("check_picks", str(root), candidates=[stale, sample["item"]])
    assert checked["images"] == [sample]
    for paths in ([], ["../photo.png"], ["movie.mp4"]):
        assert photos("picks", str(root), candidates=paths)["error"] == "invalid"


def test_exact_lookup_and_preview_limits(catalog, listener):
    root = catalog[2]
    Image.new("RGB", (20, 10)).save(root / "last.png")
    (root / "link.png").symlink_to(root / "last.png")
    assert photos("lookup", str(root), candidates="link.png")["names"] == []
    assert photos("lookup", str(root), candidates="../last.png")["error"] == "invalid"
    broken = [f"{i}.jpg" for i in range(8)]
    for name in broken:
        (root / name).write_bytes(b"bad")
    reply = photos("picks", str(root), candidates=[*broken, "last.png"])
    assert reply["error"] == "limit" and reply["unsupported"] == broken


@pytest.mark.parametrize(
    ("receive_seconds", "decode_seconds", "match"),
    [
        (3, 0, True),
        (1, 2, True),
        (3, 0, False),
    ],
)
def test_final_pick_batch_timeout(
    catalog, listener, monkeypatch, receive_seconds, decode_seconds, match
):
    now = 0
    exchange = photo_client.PhotoClient.exchange

    def receive(client, packet, deadline):
        nonlocal now
        reply = exchange(client, packet, deadline)
        now += receive_seconds
        return reply

    def decode(data):
        nonlocal now
        reply = json.loads(data)
        now += decode_seconds
        return reply

    monkeypatch.setattr(photo_client.PhotoClient, "exchange", receive)
    monkeypatch.setattr(photo_client, "json", MagicMock(dumps=json.dumps, loads=decode))
    monkeypatch.setattr(photo_client, "monotonic", lambda: now)
    candidates = [[f"{i}.png", 1, 1] for i in range(9)]
    if match:
        photo = catalog[2] / "8.png"
        Image.new("RGB", (10, 10)).save(photo)
        candidates[-1] = [photo.name, photo.stat().st_size, photo.stat().st_mtime_ns]
    assert photos("check_picks", str(catalog[2]), candidates=candidates) == {
        "error": "timeout"
    }
    assert now == 6


@pytest.mark.parametrize("sizes", [(768,), (1,) * 16, (768, 768, 512)])
def test_local_activation_capacity(catalog, listener, sizes, book):
    from test_photo_groups import catalog_photo, review, save

    from postcardscene import domain
    from postcardscene import guided_photos as guided
    from postcardscene.catalog import MediaCatalogState
    from postcardscene.photo_groups import Group, approved_folder
    from postcardscene.settings import read_playback_settings

    db, _, root, policy = catalog

    groups = []
    with db.transaction(write=True) as session:
        for i, size in enumerate(sizes):
            folder = root / str(i)
            folder.mkdir()
            source = domain.create_source(
                session,
                name="Album",
                kind="local_directory",
                configuration=dict(path=str(folder), recursive=False),
            )
            session.add(MediaCatalogState(source_id=source.id, last_result="ready"))
            names = tuple(f"{j:04}.png" for j in range(size))
            groups.append(Group(approved_folder(session, source.id, policy), names))
            # Only the last catalog candidate is still present on disk.
            photo = folder / names[-1]
            Image.new("RGB", (10, 10)).save(photo)
            rows = [catalog_photo(source.id, name) for name in names]
            rows[-1].size_bytes = photo.stat().st_size
            rows[-1].mtime_ns = photo.stat().st_mtime_ns
            session.add_all(rows)
    target = save(db, policy, groups)
    snapshot = review(db, target)
    assert tuple(len(group.candidates) for group in snapshot.groups) == sizes
    guided.show(book, target, guided.saved_review(book, target)[1])
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id == target


def test_video_windows(catalog, listener, monkeypatch):
    import os
    from types import SimpleNamespace

    from postcardscene import settings, video_ipc
    from postcardscene.photo_groups import Folder

    db, _, root, *_ = catalog
    listener.database = db
    monkeypatch.setattr(
        photo_listener.configuration, "video_approved", lambda mode: True
    )
    monkeypatch.setattr(
        photo_listener.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=os.getuid())
    )
    folder = Folder(None, "local_directory", str(root), True, None)
    policy = settings.video_policy(db)
    clip = root / "clip.MP4"
    with clip.open("wb") as stream:
        stream.write(b"0000ftyp")
        stream.seek(8 << 20)
        stream.write(b"end")
    output = io.BytesIO()
    assert video_ipc.fetch(folder, policy, monotonic() + 5, output) == (
        "mp4",
        clip.stat().st_size,
    )
    assert output.tell() == policy.head + policy.tail
    assert output.getvalue().endswith(b"end")
    from functools import partial

    from test_mounted_photos import mounted_worker

    share = root / "share"
    share.mkdir()
    (share / "clip.webm").write_bytes(b"\x1aE\xdf\xa3test")
    mounted = Folder(None, "mounted_directory", str(share), False, None)
    with pytest.raises(video_ipc.Refused, match="storage"):
        video_ipc.fetch(mounted, policy, monotonic() + 5, io.BytesIO())
    monkeypatch.setattr(
        photo_listener, "_worker", partial(mounted_worker, failure="loss")
    )
    with pytest.raises(video_ipc.Refused, match="storage"):
        video_ipc.fetch(mounted, policy, monotonic() + 5, io.BytesIO())
    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    assert video_ipc.fetch(mounted, policy, monotonic() + 5, io.BytesIO()) == (
        "webm",
        8,
    )
    settings.set_video_budget(db, 64)
    with pytest.raises(video_ipc.Refused, match="changed"):
        video_ipc.fetch(folder, policy, monotonic() + 5, io.BytesIO())


def test_video_rejects_truncated_or_trailing_packets():
    import socket

    from postcardscene.video_ipc import receive
    from postcardscene.video_policy import resolve

    for packets in (
        (b"too long", b"done"),
        (b"\0data",),
        (b"\0data", b"done", b"extra"),
    ):
        sender, receiver = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with receiver, pytest.raises(ValueError):
            with sender:
                sender.sendall(b'{"format":"mp4","size":4}')
                for part in packets:
                    sender.sendall(part)
            receive(receiver, resolve(128), monotonic() + 1, io.BytesIO().write)


@pytest.mark.parametrize("refusal", [True, False])
@pytest.mark.parametrize("extra", [False, True])
def test_video_empty_record_is_not_closure(refusal, extra):
    import socket

    from postcardscene.video_ipc import receive
    from postcardscene.video_policy import resolve

    sender, receiver = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with sender, receiver, pytest.raises(ValueError):
        if refusal:
            sender.send(b'{"error":"storage"}')
        else:
            sender.send(b'{"format":"mp4","size":4}')
            sender.send(b"\0data")
            sender.send(b"done")
        sender.send(b"")
        if extra:
            sender.send(b"X")
            sender.shutdown(socket.SHUT_WR)
        receive(receiver, resolve(128), monotonic() + 1, io.BytesIO().write)


def test_video_residual_admission(video_counters):
    import runpy

    from flask import Flask

    from postcardscene.video_policy import MIB, resolve
    from postcardscene.web import video_preview

    counters = video_counters
    app = Flask(__name__)
    app.extensions["video_transport"] = "https-caddy-v1"
    with app.app_context():
        check = video_preview._headroom
        assert check(resolve(128))
        limits = {
            k: v for k, v in counters.items() if k[1] in ("memory.high", "memory.max")
        }
        counters.update(dict.fromkeys(limits, "max"))
        assert check(resolve(512))
        # Unrelated reclamation keeps the common total constant.
        proxy = counters["caddy.service", "memory.stat"]
        counters["caddy.service", "memory.stat"] = proxy.replace(
            str(30 * MIB), str(105 * MIB)
        )
        assert not check(resolve(512))
        fresh = runpy.run_path(video_preview.__file__)["_headroom"]
        assert not fresh(resolve(128))
        counters["caddy.service", "memory.stat"] = proxy
        counters["caddy.service", "memory.swap.current"] = str(5 * MIB)
        assert fresh(resolve(512))
        assert not fresh(resolve(128))
        counters["caddy.service", "memory.swap.current"] = "0"
        assert fresh(resolve(128))
        # A stale outer reading must not hide slice or aggregate live sockets.
        for units in [
            ("system-postcardscene.slice",),
            ("web.service", "caddy.service"),
        ]:
            original = counters.copy()
            for unit in units:
                key = unit, "memory.stat"
                counters[key] = counters[key].replace(
                    "sock 0", f"sock {4 * MIB // len(units)}"
                )
            assert not fresh(resolve(128))
            counters.update(original)
        counters.update(limits)
        for unit, name in [
            ("web.service", "memory.max"),
            ("caddy.service", "memory.high"),
            ("postcardscene-runtime.service", "memory.max"),
            ("system.slice", "memory.high"),
            ("system-postcardscene.slice", "memory.max"),
        ]:
            limit = counters[unit, name]
            counters[unit, name] = str(int(limit) - 1)
            assert not fresh(resolve(128))
            counters[unit, name] = limit
        counters["proc", "meminfo"] = "MemAvailable: 622591 kB"
        assert not fresh(resolve(128))


def test_video_terminal_needs_shutdown_before_deadline():
    import socket

    from postcardscene.video_ipc import receive
    from postcardscene.video_policy import resolve

    sender, receiver = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with sender, receiver, pytest.raises(TimeoutError):
        sender.send(b'{"format":"mp4","size":4}')
        sender.send(b"\0data")
        sender.send(b"done")
        receive(receiver, resolve(128), monotonic() + 0.05, io.BytesIO().write)


@pytest.mark.parametrize("recreated", [False, True])
def test_cold_cache_downgrade(video_counters, recreated):
    from flask import Flask

    from postcardscene.video_policy import MIB, resolve
    from postcardscene.web.video_preview import _headroom

    app = Flask(__name__)
    app.extensions["video_transport"] = "https-caddy-v1"
    unit = "postcardscene-runtime.service"
    counters = video_counters
    parent = "system-postcardscene.slice"
    owner = parent if recreated else unit
    key = owner, "memory.stat"
    cold = (
        counters[key]
        .replace("inactive_file 0", f"inactive_file {145 * MIB}")
        .replace("\nfile 0", f"\nfile {145 * MIB}")
    )
    counters[key] = cold
    with app.app_context():
        counters[owner, "memory.current"] = str((325 if recreated else 235) * MIB)
        assert not _headroom(resolve(128))
        for limit in ("memory.high", "memory.max"):
            counters[unit, limit] = str(900 * MIB)
            counters["web.service", limit] = str(100 * MIB)
            counters["system.slice", limit] = str(2000 * MIB)
            counters[parent, limit] = str(1000 * MIB)
        assert _headroom(resolve(128))
        for name in ("file_dirty", "file_writeback", "unevictable", "shmem", "kernel"):
            counters[key] = cold.replace(f"{name} 0", f"{name} {5 * MIB}")
            assert _headroom(resolve(512))
            assert not _headroom(resolve(128))
        counters[key] = cold.replace(f"inactive_file {145 * MIB}", "inactive_file 0")
        assert not _headroom(resolve(128))
        counters[key] = cold
        counters["proc", "vmstat"] = "nr_foll_pin_acquired 4\nnr_foll_pin_released 3"
        assert not _headroom(resolve(128))
        counters["proc", "vmstat"] = "nr_foll_pin_acquired 4\nnr_foll_pin_released 4"
        assert _headroom(resolve(128))

        # The parent includes live charges. After recreation only the
        # parent still sees the predecessor's cache and kernel memory.
        counters[parent, "memory.stat"] = cold.replace("kernel 0", f"kernel {3 * MIB}")
        if not recreated:
            counters[unit, "memory.stat"] = counters[parent, "memory.stat"]
        assert _headroom(resolve(128))
        counters[parent, "memory.swap.current"] = str(2 * MIB)
        assert not _headroom(resolve(128))
        counters[parent, "memory.swap.current"] = "0"
        assert _headroom(resolve(128))
        counters["self", "cgroup"] = "0::/system.slice/web.service"
        assert not _headroom(resolve(128))
