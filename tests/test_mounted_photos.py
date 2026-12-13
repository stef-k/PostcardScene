"""Simulate mount topology inside the spawned reader, retaining real Linux IPC."""

import os
from functools import partial
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from test_mounted_source import _mount_line
from test_photo_setup import listener as listener

from postcardscene.photo_client import photos
from postcardscene.runtime import photo_listener

_worker = photo_listener._worker


def mounted_worker(connection, policy, *, failure=None):
    root = policy.allowed_roots[0] / "share"
    local = _mount_line("/", "ext4")
    network = local + _mount_line(root, "cifs", 2)
    lost = False

    def read(path):
        nonlocal lost
        if path.parent == Path("/proc/self/fdinfo"):
            target = Path(os.readlink(f"/proc/self/fd/{path.name}"))
            remote = target.is_relative_to(root)
            if failure == "directory" or (failure == "file" and target.is_file()):
                remote = False
            if failure == "loss":
                lost = True
            return f"mnt_id:\t{2 if remote else 1}\n"
        assert path == Path("/proc/self/mountinfo")
        return local if lost else network

    with patch.object(Path, "read_text", read):
        _worker(connection, policy)


def test_mounted_reads(catalog, listener, monkeypatch):
    share = catalog[2] / "share"
    album = share / "album"
    album.mkdir(parents=True)
    photo = album / "last.jpg"
    Image.new("RGB", (20, 10)).save(photo)
    read = partial(photos, kind="mounted_directory")
    assert read("browse", str(share)) == {"error": "unavailable"}
    for failure in ("directory", "file", "loss"):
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
    for i in range(513):
        (album / str(i)).touch()
    assert read("list_photos", str(album))["partial"]
    assert read("lookup", str(album), candidates=photo.name)["names"] == [photo.name]
    reply = read("picks", str(album), candidates=["link.jpg", photo.name])
    assert reply["missing"] == ["link.jpg"]
    assert reply["images"][0]["photo"] == sample["photo"]
