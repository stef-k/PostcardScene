"""Direct Immich selection from native metadata observations."""

from uuid import UUID

import pytest

from postcardscene.immich.selection import Asset, Selection

OWNER, PARTNER, ALBUM, OTHER = [str(UUID(int=n)) for n in range(1, 5)]


def selection(mode, **values):
    return Selection.read(
        dict(version=1, instance="a" * 64, kind="IMAGE", mode=mode, values=values)
    )


def row(path="/Trips/Frame/a.jpg", n=5, **kwargs):
    return dict(
        dict(
            id=str(UUID(int=n)),
            ownerId=OWNER,
            libraryId=None,
            originalPath=path,
            type="IMAGE",
            isArchived=False,
            isOffline=False,
            isTrashed=False,
            visibility="timeline",
            updatedAt="2026-01-02T03:04:05Z",
            width=4000,
            height=3000,
            isEdited=False,
        ),
        **kwargs,
    )


def test_literal_named_directories_and_folder_scope():
    scope = dict(library=None, absolute=True, prefix=["Trips", "Frame"])
    named = selection("named", **scope, names=["Frame", "Frame", "%_é"])
    direct = selection("folder", **scope, recursive=False)
    nested = selection("folder", **scope, recursive=True)
    for path, expected in [
        ("/Trips/Frame/a.jpg", (False, True, True)),
        ("/Trips/Frame/May/Frame/Frame/a.jpg", (True, False, True)),
        ("/Trips/Frame/%_é/x", (True, False, True)),
        ("/Trips/Frame/May/Frame", (False, False, True)),
        ("/Trips/Frame/frame/c.jpg", (False, False, True)),
        ("/Trips/Frame2/Frame/a", (False, False, False)),
        ("Trips/Frame/Frame/a", (False, False, False)),
        ("/Trips/Frame/../Frame/a", (False, False, False)),
    ]:
        asset = Asset.read(row(path))
        assert (
            tuple(s.matches(asset, OWNER) for s in (named, direct, nested)) == expected
        )
    missing = row()
    del missing["libraryId"]
    assert not direct.matches(Asset.read(missing), OWNER)


def test_shared_pick_cannot_borrow_library_or_other_album_access():
    asset = Asset.read(row(ownerId=PARTNER))
    picks = selection(
        "individual",
        picks=[dict(asset=asset.id, album=a) for a in (ALBUM, OTHER, None)],
    )
    assert picks.matches(asset, OWNER, ALBUM)
    assert not picks.matches(asset, OWNER, OTHER)
    assert not picks.matches(asset, OWNER)
    assert not selection(
        "individual", picks=[dict(asset=asset.id, album=None)]
    ).matches(asset, OWNER)
    for change in (
        dict(isTrashed=True),
        dict(isOffline=True),
        dict(visibility="archive"),
        dict(type="VIDEO"),
    ):
        assert not picks.matches(Asset.read(row(**change)), OWNER, ALBUM)
    with pytest.raises(ValueError):
        Asset.read(row(isTrashed=None))
