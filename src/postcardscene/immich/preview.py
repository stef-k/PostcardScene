"""Representative samples from one acknowledged rich Scene and Source revision."""

import base64
from time import monotonic
from types import SimpleNamespace

from postcardscene.connections.records import Fault
from postcardscene.persistence import Database
from postcardscene.photo_drafts import Drafts
from postcardscene.rich_drafts import read
from postcardscene.rich_scenes import STILLS

from .index import Pages
from .media import photo
from .refresh import Membership
from .selection import widget_selection


def begin(runtime, saved, fields):
    if runtime.test or "" in runtime.jobs:
        raise Fault("busy")
    epoch = runtime.epoch()
    if epoch is None:
        raise Fault("sleep")
    if not saved or not saved.enabled or saved.config.get("kind") != "immich":
        raise Fault("disabled")
    saved.authorize(runtime.grants)
    request = {
        key: fields[key]
        for key in ("draft", "login", "version", "scene", "position", "cell")
    }
    request.update(
        database=str(runtime.database.path), binding=saved.instance + saved.revision
    )
    pages = min(runtime.pages.free, 1024)
    if not pages:
        raise Fault("capacity")
    request["pages"] = pages
    result = runtime.start_test(
        saved,
        fields,
        saved.config | dict(preview=request),
        saved.approved,
        saved.secret(),
        epoch,
    )
    runtime.jobs[""].reserved = pages
    runtime.pages.free -= pages
    state = SimpleNamespace(
        token=None, saved=saved, epoch=epoch, expires=monotonic() + 30
    )
    state.request = request
    runtime.browse = state
    runtime.test["sample"] = state
    return result


def selection(request):
    if any(
        not request[k].isascii() or not request[k].isdecimal()
        for k in ("scene", "position", "cell")
    ):
        raise ValueError
    db = Database(request["database"])
    book = Drafts(db, None, request["login"])
    with db.transaction(nowait=True) as session:
        _, data = read(book, session, request["draft"], request["version"])
        scene = data["show"]["scenes"][int(request["scene"])]["scene"]
        widget = scene["layers"][int(request["position"])]["widget"]
        if widget["source"] != request["binding"]:
            raise ValueError
        return widget_selection(
            widget["configuration"], widget["kind"], widget["source"][:64]
        ), widget["kind"]


def fetch(client, request, account):
    from .api import Denied

    item, kind = selection(request)
    try:
        return sample(client, request, account, item, kind)
    except Denied as error:
        error.result["query_id"] = item.query_id
        raise


def sample(client, request, account, item, kind):
    from .api import Denied, require_unchanged

    cell = int(request["cell"])
    if not 0 <= cell < STILLS.get(kind, 1):
        raise ValueError
    membership = Membership(Pages(request["pages"] * 4096))
    try:
        (walk,) = membership.start([item], account, 300, monotonic())
        walk.requests = 3
        while walk.staging:
            try:
                data = client._read("search/metadata", walk.request(monotonic()))
            except Denied as error:
                if error.result["reason"] == "query":
                    album = walk.picks[walk.position][1] if walk.picks else walk.album
                    error.result["exact"] = (None, album)
                raise
            walk.accept(data, monotonic(), (client,))
        if walk.failed:
            raise Denied("size")
        index = membership.current[item].index
        if not index.count:
            raise Denied("no_matches")
        missing = index.missing_picks()
        after = None
        for _ in range(cell + 1):
            row = index.choose(after=after, wrap=False)
            if not row or (kind == "portrait_image_pair" and cell and row[1] >= row[2]):
                raise Denied("short_sample")
            after = row[0]
    finally:
        membership.cancel()
    asset = client.member(item, after, account)
    image = photo(client, asset, size="preview")
    require_unchanged(asset, client.member(item, after, account))
    client.exact = None
    if selection(request) != (item, kind):
        raise Denied("changed")
    return dict(
        reason="ok",
        jpeg=base64.b64encode(image.data).decode("ascii"),
        width=image.width,
        height=image.height,
        missing=missing,
    )
