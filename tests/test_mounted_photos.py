"""Simulate mount topology inside the spawned reader, retaining real Linux IPC."""

import errno
import fcntl
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from pathlib import Path
from time import monotonic
from unittest.mock import patch

import pytest
from PIL import Image
from test_mounted_source import _mount_line
from test_photo_drafts import book as book
from test_photo_setup import listener as listener

from postcardscene import guided_photos as guided
from postcardscene.photo_client import PhotoClient, photos
from postcardscene.runtime import photo_listener

_worker = photo_listener._worker


def mounted_worker(connection, policy, video=None, *, failure=None):
    root = policy.allowed_roots[0] / "share"
    local = _mount_line("/", "ext4")
    network = local + _mount_line(root, "cifs", 2)
    lost = False

    def read(path):
        nonlocal lost
        if path.parent == Path("/proc/self/fdinfo"):
            target = Path(os.readlink(f"/proc/self/fd/{path.name}"))
            if failure == "fdinfo" and target.is_file():
                raise FileNotFoundError
            remote = target.is_relative_to(root)
            if failure == "directory" or (
                failure == "file"
                and target.is_file()
                and not os.O_PATH & fcntl.fcntl(int(path.name), fcntl.F_GETFL)
            ):
                remote = False
            if failure == "loss":
                lost = True
            return f"mnt_id:\t{2 if remote else 1}\n"
        assert path == Path("/proc/self/mountinfo")
        return local if lost else network

    with patch.object(Path, "read_text", read):
        _worker(connection, policy, video)


def stalled_worker(connection, policy, video=None):
    root = policy.allowed_roots[0] / "share"

    def stall(fd):
        (root / "started").touch()
        # Real blocking FIFO open in place of a hung directory read.
        with (root / "blocked").open("rb"):
            raise AssertionError

    with patch.object(os, "scandir", stall):
        mounted_worker(connection, policy, video)


def verify_stalled_reader(root, server, progress, wait_for, monkeypatch):
    share = root / "share"
    share.mkdir()
    os.mkfifo(share / "blocked")
    with monkeypatch.context() as patcher, ThreadPoolExecutor(1) as pool:
        patcher.setattr(photo_listener, "_worker", stalled_worker)
        start = monotonic()
        result = pool.submit(photos, "browse", str(share), kind="mounted_directory")
        wait_for(lambda: (share / "started").exists())
        child = server.child
        progress()
        assert child.is_alive() and not result.done()
        assert result.result(timeout=5) == {"error": "timeout"}
        wait_for(lambda: not child.is_alive())
        assert monotonic() - start < 6
    assert photos("browse", str(root))["folders"]
    verify_video_progress(share, server, progress, wait_for, monkeypatch)


def verify_video_progress(share, server, progress, wait_for, monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace

    from postcardscene import settings, video_ipc
    from postcardscene.photo_groups import Folder

    (share / "started").unlink()
    (share / "test.mp4").write_bytes(b"0000ftyp" + bytes(90000))
    folder = Folder(None, "mounted_directory", str(share), False, None)
    policy = settings.video_policy(server.database)
    with monkeypatch.context() as patcher, ThreadPoolExecutor(1) as pool:
        patcher.setattr(
            photo_listener.configuration, "video_approved", lambda mode: True
        )
        patcher.setattr(
            photo_listener.pwd,
            "getpwnam",
            lambda name: SimpleNamespace(pw_uid=os.getuid()),
        )
        patcher.setattr(photo_listener, "_worker", stalled_worker)
        result = pool.submit(
            video_ipc.fetch, folder, policy, monotonic() + 5, BytesIO()
        )
        wait_for(lambda: (share / "started").exists())
        progress()
        assert not result.done()
        with pytest.raises(video_ipc.Refused, match="timeout"):
            result.result(timeout=5)
        wait_for(lambda: not server.child.is_alive())
        patcher.setattr(photo_listener, "_worker", mounted_worker)
        assert video_ipc.fetch(folder, policy, monotonic() + 5, BytesIO()) == (
            "mp4",
            90008,
        )
        progress()


def test_mounted_reads(catalog, listener, monkeypatch):
    share = catalog[2] / "share"
    album = share / "album"
    album.mkdir(parents=True)
    photo = album / "last.jpg"
    Image.new("RGB", (20, 10)).save(photo)
    read = partial(photos, kind="mounted_directory")
    assert read("browse", str(share)) == {"error": "unavailable"}
    for failure in ("directory", "file", "loss", "fdinfo"):
        monkeypatch.setattr(
            photo_listener, "_worker", partial(mounted_worker, failure=failure)
        )
        assert read("sample", str(share), True) == {"error": "unavailable"}
    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    assert photos("sample", str(share), True) == {"error": "unavailable"}
    assert read("browse", str(share))["folders"] == ["album"]
    assert read("sample", str(share))["error"] == "empty"
    (sample,) = read("sample", str(share), True)["images"]
    assert sample["item"][0] == "album/last.jpg"
    (album / "link.jpg").symlink_to(photo)
    names = {f"{i}.jpg" for i in range(513)}
    for name in names:
        (album / name).touch()
    listing = read("list_photos", str(album))
    assert listing["partial"]
    omitted = next(iter(names.difference(listing["names"])))
    assert read("lookup", str(album), candidates=omitted)["names"] == [omitted]
    reply = read("picks", str(album), candidates=["link.jpg", photo.name])
    assert reply["missing"] == ["link.jpg"]
    assert reply["images"][0]["photo"] == sample["photo"]


def test_mixed_preview_save_and_confirmation(catalog, listener, monkeypatch, book):
    from test_photo_groups import catalog_photo, direct_local, review

    from postcardscene import domain
    from postcardscene.catalog import MediaCatalogState
    from postcardscene.presentations import ConfirmationError
    from postcardscene.settings import read_playback_settings

    db, local, root, policy = catalog
    Image.new("RGB", (10, 10)).save(root / "first.png")
    direct_local(db, local, root, policy)
    share = root / "share"
    share.mkdir()
    names = tuple(f"{i:04}.png" for i in range(768))
    broken = share / names[0]
    broken.write_bytes(b"bad")
    last = share / names[-1]
    Image.new("RGB", (20, 10)).save(last)
    with db.transaction(write=True) as session:
        nas = domain.create_source(
            session,
            name="NAS",
            kind="mounted_directory",
            configuration=dict(path=str(share), recursive=False),
        ).id
        session.add(MediaCatalogState(source_id=nas, last_result="ready"))
        rows = [catalog_photo(nas, name) for name in names]
        for row, path in ((rows[0], broken), (rows[-1], last)):
            row.size_bytes = path.stat().st_size
            row.mtime_ns = path.stat().st_mtime_ns
        session.add_all(rows)
    draft = book.change(book.create().summary, name="Trip", fit="cover", seconds="5")
    draft = book.add(draft.summary, "local_directory", str(root))
    for batch in (names[:512], names[512:]):
        draft = book.add(draft.summary, "mounted_directory", str(share), picks=batch)
    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    result = guided.preview(book, draft.summary)
    assert [sample[0][0] for sample in result.samples] == ["first.png", last.name]
    monkeypatch.setattr(photo_listener, "_worker", _worker)
    with pytest.raises(ConfirmationError, match="unavailable"):
        guided.save(book, draft.summary, result.proof)
    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    result = guided.preview(book, draft.summary)
    target, _ = guided.save(book, draft.summary, result.proof)
    snapshot = review(db, target)
    assert len(snapshot.groups[1].candidates) == 768
    monkeypatch.setattr(photo_listener, "_worker", _worker)
    with pytest.raises(ConfirmationError, match="unavailable"):
        guided.show(book, target, guided.saved_review(book, target)[1])
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id is None
    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    guided.show(book, target, guided.saved_review(book, target)[1])
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id == target


def test_preview_byte_limit_spans_locations(catalog, listener, monkeypatch):
    root = catalog[2]
    share = root / "share"
    share.mkdir()
    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    photo = root / "large.png"
    Image.new("RGB", (10, 10)).save(photo)
    with photo.open("ab") as stream:
        stream.truncate(64 << 20)
    Image.new("RGB", (10, 10)).save(share / "last.png")
    with closing(PhotoClient()) as client:
        for _ in range(8):
            assert photos("picks", str(root), candidates=[photo.name], client=client)[
                "images"
            ]
        reply = photos(
            "picks",
            str(share),
            candidates=["last.png"],
            kind="mounted_directory",
            client=client,
        )
        assert reply == {"error": "limit", "missing": [], "unsupported": []}


def changing_worker(connection, policy, *, change):
    from postcardscene import photo_sample

    root = policy.allowed_roots[0]
    first = _mount_line(root / "first", "cifs", 2)
    stable = _mount_line("/", "ext4") + _mount_line(root / "second", "nfs", 3)
    inspect = photo_sample.inspect_folder
    completed = 0
    final_open = False

    def batch(*args):
        nonlocal completed
        result = inspect(*args)
        completed += 1
        return result

    def read(path):
        nonlocal final_open
        if path.parent == Path("/proc/self/fdinfo"):
            target = Path(os.readlink(f"/proc/self/fd/{path.name}"))
            if target == root / "local.png":
                final_open = True
            for name, identity in (("first", 2), ("second", 3)):
                if target.is_relative_to(root / name):
                    return f"mnt_id: {identity}\n"
            return "mnt_id: 1\n"
        assert path == Path("/proc/self/mountinfo")
        if completed == 2:
            if change == "lost" or (change == "during" and final_open):
                return stable
            if change == "replaced":
                return stable + _mount_line(root / "first", "cifs", 4)
            if change == "export":
                return stable + first.replace("server:/export", "server:/other")
            if change == "unrelated" and final_open:
                return stable + first + _mount_line("/other", "nfs", 4)
        return stable + first

    with (
        patch.object(Path, "read_text", read),
        patch.object(photo_sample, "inspect_folder", batch),
    ):
        _worker(connection, policy)


@pytest.mark.parametrize("change", ["lost", "replaced", "export", "during"])
def test_mount_continuity(catalog, listener, monkeypatch, change, book):
    from test_photo_groups import catalog_photo, direct_local, review, save

    from postcardscene import domain
    from postcardscene.catalog import MediaCatalogState
    from postcardscene.photo_groups import Group, approved_folder
    from postcardscene.presentations import ConfirmationError
    from postcardscene.settings import set_active_sequence

    db, local, root, policy = catalog
    image = Image.new("RGB", (10, 10))
    image.save(root / "local.png")
    direct_local(db, local, root, policy)
    groups = []
    with db.transaction(write=True) as session:
        for name in ("first", "second"):
            folder = root / name
            folder.mkdir()
            photo = folder / "photo.png"
            image.save(photo)
            source = domain.create_source(
                session,
                name=name,
                kind="mounted_directory",
                configuration=dict(path=str(folder), recursive=False),
            )
            session.add(MediaCatalogState(source_id=source.id, last_result="ready"))
            row = catalog_photo(source.id, photo.name)
            row.size_bytes, row.mtime_ns = (
                photo.stat().st_size,
                photo.stat().st_mtime_ns,
            )
            session.add(row)
            groups.append(Group(approved_folder(session, source.id, policy)))
        groups.append(Group(approved_folder(session, local, policy)))
    active = save(db, policy, groups[-1:])
    set_active_sequence(db, active)
    target = save(db, policy, groups)

    monkeypatch.setattr(
        photo_listener, "_worker", partial(changing_worker, change=change)
    )
    with pytest.raises(ConfirmationError, match="unavailable"):
        guided.show(book, target, guided.saved_review(book, target)[1])
    assert review(db, target).active == active
    monkeypatch.setattr(
        photo_listener, "_worker", partial(changing_worker, change="unrelated")
    )
    guided.show(book, target, guided.saved_review(book, target)[1])
    assert review(db, target).active == target


def failed_open_worker(connection, policy, *, number):
    original = os.open

    def fail_image(path, flags, **kwargs):
        if path == "photo.png" and not flags & os.O_PATH:
            raise OSError(number, "image open")
        return original(path, flags, **kwargs)

    with patch.object(os, "open", fail_image):
        mounted_worker(connection, policy)


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        (errno.EIO, "unavailable"),
        (errno.ESTALE, "unavailable"),
        (errno.EACCES, "unavailable"),
        (errno.ETIMEDOUT, "timeout"),
        (errno.ENOENT, "no_picks"),
    ],
)
def test_image_open_failure(catalog, listener, monkeypatch, number, expected):
    folder = catalog[2] / "share"
    folder.mkdir()
    photo = folder / "photo.png"
    Image.new("RGB", (10, 10)).save(photo)
    item = [photo.name, photo.stat().st_size, photo.stat().st_mtime_ns]
    monkeypatch.setattr(
        photo_listener, "_worker", partial(failed_open_worker, number=number)
    )
    requests = {
        "sample": None,
        "check": [item],
        "picks": [photo.name],
        "check_picks": [item],
    }
    assert {
        action: photos(action, str(folder), candidates=items, kind="mounted_directory")[
            "error"
        ]
        for action, items in requests.items()
    } == dict.fromkeys(requests, expected)


def disappearing_worker(connection, policy, *, entry, kind, root_loss=None):
    share = policy.allowed_roots[0] / "share"
    original = os.open
    opened = False

    def disappear(path, flags, **kwargs):
        nonlocal opened
        if path == entry:
            if entry == "a.png" and flags & os.O_PATH:
                (share / path).unlink()
            elif entry == "album" and flags & os.O_DIRECTORY:
                os.rmdir(path, dir_fd=kwargs["dir_fd"])
                if root_loss:
                    share.rename(share.with_name("offline"))
                    if root_loss == "replace":
                        share.mkdir()
            elif entry == share.name and flags & os.O_DIRECTORY:
                if opened:
                    share.rename(share.with_name("offline"))
                opened = True
        return original(path, flags, **kwargs)

    with patch.object(os, "open", disappear):
        worker = mounted_worker if kind == "mounted_directory" else _worker
        worker(connection, policy)


@pytest.mark.parametrize(
    ("kind", "entry"),
    [
        ("mounted_directory", "a.png"),
        ("mounted_directory", "album"),
        ("local_directory", "album"),
    ],
)
def test_disappearing_entry(catalog, listener, monkeypatch, kind, entry):
    folder = catalog[2] / "share"
    folder.mkdir()
    monkeypatch.setattr(
        photo_listener, "_worker", partial(disappearing_worker, entry=entry, kind=kind)
    )
    image = Image.new("RGB", (10, 10))
    image.save(folder / "b.png")

    def read():
        target = folder / entry
        if entry == "album":
            target.mkdir()
        else:
            image.save(target)
        reply = photos("sample", str(folder), entry == "album", kind=kind)
        assert not target.exists()
        return reply

    reply = read()
    assert [sample["item"][0] for sample in reply.get("images", [])] == ["b.png"], reply
    (folder / "b.png").unlink()
    assert read() == {"error": "limit"}


@pytest.mark.parametrize("kind", ["local_directory", "mounted_directory"])
@pytest.mark.parametrize(
    ("root_loss", "decoded"), [("remove", False), ("remove", True), ("replace", True)]
)
def test_root_loss_during_child_open(
    catalog, listener, monkeypatch, kind, root_loss, decoded
):
    folder = catalog[2] / "share"
    (folder / "album").mkdir(parents=True)
    photo = folder / "0.png"
    image = Image.new("RGB", (10, 10))
    if decoded:
        image.save(photo)
    worker = partial(disappearing_worker, entry="album", kind=kind, root_loss=root_loss)
    with monkeypatch.context() as patcher:
        patcher.setattr(photo_listener, "_worker", worker)
        reply = photos("sample", str(folder), True, kind=kind)
    if root_loss == "replace":
        folder.rmdir()
    folder.with_name("offline").rename(folder)
    assert not (folder / "album").exists()
    assert reply == {"error": "unavailable"}
    if not decoded:
        image.save(photo)
    if kind == "mounted_directory":
        monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    item = [photo.name, photo.stat().st_size, photo.stat().st_mtime_ns]
    result = photos("check", str(folder), True, candidates=[item], kind=kind)
    assert result["images"][0]["item"] == item


@pytest.mark.parametrize("action", ["check", "check_picks"])
@pytest.mark.parametrize("kind", ["local_directory", "mounted_directory"])
def test_disappearing_root(catalog, listener, monkeypatch, action, kind):
    folder = catalog[2] / "share"
    folder.mkdir()
    photo = folder / "a.png"
    Image.new("RGB", (10, 10)).save(photo)
    item = [photo.name, photo.stat().st_size, photo.stat().st_mtime_ns]
    read = partial(photos, action, str(folder), candidates=[item], kind=kind)
    worker = mounted_worker if kind == "mounted_directory" else _worker
    monkeypatch.setattr(
        photo_listener,
        "_worker",
        partial(disappearing_worker, entry=folder.name, kind=kind),
    )
    result = read()
    folder.with_name("offline").rename(folder)
    assert result == {"error": "unavailable"}
    monkeypatch.setattr(photo_listener, "_worker", worker)
    assert read()["images"][0]["item"] == item


def test_stale_candidate(catalog, listener, monkeypatch):
    folder = catalog[2] / "share"
    folder.mkdir()
    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    image = Image.new("RGB", (10, 10))
    image.save(folder / "a.png")
    photo = folder / "b.png"
    image.save(photo)
    item = [photo.name, photo.stat().st_size, photo.stat().st_mtime_ns]
    read = partial(photos, path=str(folder), kind="mounted_directory")
    stale = ["a.png", 1, 2]
    for action in ("check_picks", "check"):
        result = read(action, candidates=[stale, item])
        assert "images" in result, result
        assert result["images"][0]["item"] == item
        assert read(action, candidates=[stale])["error"] == "no_picks"
    assert read("check", candidates=[["../a.png", 1, 2], item]) == {"error": "invalid"}
