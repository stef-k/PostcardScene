"""Remote control against real scheduled playback with software endpoints."""

import re
from threading import Thread
from time import monotonic, sleep

import pytest
from PIL import Image
from sqlalchemy import text
from test_runtime_schedule import (
    configured as configured,
)
from test_runtime_schedule import (
    endpoints as endpoints,
)
from test_runtime_schedule import (
    managed_configuration as managed_configuration,
)
from test_runtime_schedule import (
    scheduled_host as scheduled_host,
)
from test_runtime_schedule import (
    wait_for,
)

from postcardscene import domain, guided_photos, photo_client
from postcardscene.accounts import Administrator
from postcardscene.catalog import MediaCatalogState
from postcardscene.filesystem_source import PathPolicy
from postcardscene.operating_schedule import replace_operating_schedule
from postcardscene.photo_drafts import Drafts
from postcardscene.presentations import review_saved
from postcardscene.settings import read_playback_settings, set_active_sequence


def field(page, name):
    return re.search(f'name="{name}"[^>]*value="([^"]+)"', page.text)[1]


@pytest.fixture
def journey(scheduled_host, sources_ui, endpoints, monkeypatch):
    app, client, db, _, root = sources_ui
    host, signal = scheduled_host
    monkeypatch.setattr(photo_client, "SOCKET_PATH", str(host.photos.path))
    monkeypatch.setattr(
        host.schedule_worker, "_wait", lambda seconds: host.stop_event.wait(0.5)
    )
    set_active_sequence(db, None)
    a, b = root / "A", root / "B"
    a.mkdir()
    b.mkdir()
    for folder, color in [(a, "red"), (a, "green"), (a, "blue"), (b, "yellow")]:
        Image.new("RGB", (30, 20), color).save(folder / f"{color}.png")
    owner = Thread(target=host.run)
    owner.start()
    try:
        wait_for(lambda: host.photos.path.exists())
        assert app.test_client().get("/presentations").status_code == 302
        assert client.post("/presentations").status_code == 400
        token = field(client.get("/presentations"), "csrf_token")

        def post(url="/presentations", **data):
            return client.post(
                url, data=dict(csrf_token=token, **data), follow_redirects=True
            )

        yield client, post, db, host, signal, a, b
    finally:
        host.request_shutdown()
        owner.join(8)
        assert not owner.is_alive()


def start(post):
    page = post(action="create")
    return page.request.path, re.search(r'data-revision="(.*?)"', page.text)[1]


def draft(path, **changes):
    return (
        dict(
            name=path.name,
            path=str(path),
            scope="direct",
            fit="contain",
            seconds="1",
            mode="ordered",
        )
        | changes
    )


def preview(post, data):
    url, revision = start(post)
    settings = {k: data[k] for k in ("name", "fit", "seconds", "mode")}
    changed = post(url, action="settings", revision=revision, **settings).json
    selection = {"pick": data["pick"]} if "pick" in data else {"scope": data["scope"]}
    added = post(
        url,
        action="add",
        kind="local_directory",
        path=data["path"],
        revision=changed["revision"],
        **selection,
    )
    return url, post(url, action="preview", revision=added.json["revision"])


def convert(post, url, page):
    return post(
        url, action="save", revision=page.json["revision"], proof=page.json["proof"]
    )


def save(post, data):
    url, page = preview(post, data)
    assert "data:image/jpeg;base64," in page.json["preview"]
    assert page.headers["Cache-Control"] == "no-store"
    return convert(post, url, page).json["url"]


def show(client, post, url):
    wait_for(lambda: "Show on frame" in client.get(url).text)
    response = post(url, confirm=field(client.get(url), "confirm"))
    assert "Selected for the frame · playback unverified" in response.text


def snapshot(db, identity):
    with db.transaction() as session:
        saved = review_saved(session, identity).groups[0].saved
        state = session.get(MediaCatalogState, saved.source_id)
        return (
            saved,
            read_playback_settings(session),
            state.requested_generation,
            state.scan_generation,
        )


def verify_rollback(db, post, url, page):
    """Fail the final composition insert after folder and catalog token creation."""
    with db.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TRIGGER reject BEFORE INSERT ON sequence BEGIN SELECT RAISE(ABORT,'reject'); END"
            )
        )
    assert convert(post, url, page).status_code == 503
    with db.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER reject"))
        assert conn.scalar(text("SELECT count(*) FROM source WHERE name='B'")) == 0
        assert conn.scalar(text("SELECT count(*) FROM widget WHERE name='B'")) == 0
        assert conn.scalar(text("SELECT count(*) FROM scene WHERE name='B'")) == 0


def grouped_inactive(db, a, b, progress, client, post):
    with db.transaction() as session:
        login = session.get(Administrator, 1).session_id
    book = Drafts(db, PathPolicy([a.parent]), login)
    draft = book.rename(book.create().summary, "Grouped")
    first = book.add(draft.summary, "local_directory", str(a), picks=["blue.png"])
    second = book.add(first.summary, "local_directory", str(b))
    preview = guided_photos.preview(book, second.summary)
    progress()
    target, _ = guided_photos.save(book, second.summary, preview.proof)
    progress()
    wait_for(lambda: not guided_photos.saved_review(book, target)[0].reason)
    saved, _ = guided_photos.saved_review(book, target)
    url = f"/presentations/{target}"
    proof = field(client.get(url), "confirm")
    photo = b / "yellow.png"
    moved = photo.rename(b / "absent")
    try:
        assert "Group 2 · No eligible picks" in post(url, confirm=proof).text
    finally:
        moved.rename(photo)
    progress()
    with db.transaction(write=True) as session:
        domain.get_widget(session, saved.groups[-1].saved.widget_id).configuration = {
            "fit": "cover"
        }
    assert (
        "Selected for the frame · playback unverified"
        not in post(url, confirm=proof).text
    )
    assert "Edit a copy of Grouped" not in client.get("/presentations").text
    progress()


def test_remote_copy_during_normal_progression(journey, endpoints, monkeypatch):
    from test_mounted_photos import verify_stalled_reader

    client, post, db, host, signal, a, b = journey
    replace_operating_schedule(db, False, ())
    assert "Create your first" in client.get("/presentations").text
    url = save(post, draft(a))
    identity = int(url.split("/")[-1])
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id is None
    show(client, post, url)
    original = snapshot(db, identity)
    frames = [p.read_bytes() for p in sorted(a.iterdir())]

    def deliveries():
        return [assets[0] for _, assets in endpoints.calls if isinstance(assets, list)]

    def progress():
        start = len(deliveries())
        wait_for(lambda: len(deliveries()) > start)
        seen = deliveries()
        assert seen == [frames[i % 3] for i in range(len(seen))]
        assert snapshot(db, identity) == original
        assert signal.state == "on"

    # First selection waits for the ordinary five-second idle retry.
    deadline = monotonic() + 10
    while not deliveries():
        assert monotonic() < deadline, (
            host.playback_worker.status,
            host.schedule_status,
            signal.calls,
        )
        sleep(0.05)
    verify_stalled_reader(a.parent, host.photos, progress, wait_for, monkeypatch)
    copy = post(
        action="copy",
        original=field(client.get("/presentations"), "original"),
        source=identity,
    )
    assert 'value="Copy of A"' in copy.text and str(a) in copy.text
    progress()
    data = draft(b, fit="cover", seconds="2")
    editor, page = preview(post, data)
    assert "yellow.png" in page.json["preview"]
    progress()
    assert "Resume B" in client.get("/presentations").text
    progress()
    assert "whole seconds" in preview(post, data | {"seconds": "0"})[1].text
    progress()
    verify_rollback(db, post, editor, page)
    progress()
    shared = save(post, draft(a, name="Also A", fit="cover", seconds="3"))
    other = snapshot(db, int(shared.split("/")[-1]))[0]
    assert (
        other.source_id == original[0].source_id
        and other.widget_id != original[0].widget_id
    )
    progress()
    grouped_inactive(db, a, b, progress, client, post)
    second = save(post, data)
    assert "Saved inactive" in client.get(second).text
    progress()
    show(client, post, second)
    wait_for(lambda: deliveries()[-1] == (b / "yellow.png").read_bytes())
    target = int(second.split("/")[-1])
    wait_for(
        lambda: (
            host.playback_worker.status.sequence_id == target
            and host.playback_worker.status.state == "playing"
        )
    )


def test_sleep_and_unresolved_selection(journey, endpoints):
    client, post, db, host, signal, a, b = journey
    replace_operating_schedule(db, True, ())
    wait_for(lambda: host.schedule_status.applied_active is False)
    first = save(post, draft(a))
    show(client, post, first)
    active_id = int(first.split("/")[-1])
    boundary = b.joinpath(*(["sub"] * 16))
    deeper = boundary / "extra"
    deeper.mkdir(parents=True)
    photo = (b / "yellow.png").rename(boundary / "yellow.png")
    url = save(post, draft(b, scope="recursive"))
    wait_for(lambda: "Show on frame" in client.get(url).text)
    token = field(client.get(url), "confirm")
    photo.rename(b / "away")
    assert "No eligible picks" in post(url, confirm=token).text
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id == active_id
    (b / "away").rename(photo)
    source_id = snapshot(db, int(url.split("/")[-1]))[0].source_id

    def refresh():
        assert "Catalog refresh queued" in post(f"/sources/{source_id}/refresh").text
        wait_for(lambda: "Show on frame" in client.get(url).text)

    outside = photo.rename(deeper / photo.name)
    refresh()
    assert (
        "Sample limit reached"
        in post(url, confirm=field(client.get(url), "confirm")).text
    )
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id == active_id
    outside.rename(photo)
    refresh()
    # A stale review cannot select a different configuration, even with live files.
    with db.transaction(write=True) as session:
        saved = domain.get_sequence(session, int(url.split("/")[-1]))
        saved.name = "Changed by another editor"
    assert "changed. Review" in post(url, confirm=token).text
    wakes = signal.calls.count("on")
    show(client, post, url)
    assert signal.calls.count("on") == wakes and signal.state == "off"
    assert host.playback_worker.status.output_suppressed
    assert not any(isinstance(asset, list) for _, asset in endpoints.calls)


def test_pick_review_missing_and_confirmation(journey):
    client, post, db, _, _, a, _ = journey
    data = draft(a, pick=["red.png"])
    editor, page = preview(post, data)
    assert 'alt="Preview of red.png' in page.json["preview"]
    assert "green.png" not in page.text and "blue.png" not in page.text
    response = convert(post, editor, page)
    url = response.json["url"]
    assert convert(post, editor, page).status_code == 409
    wait_for(lambda: "Show on frame" in client.get(url).text)
    copy = post(
        action="copy",
        original=field(client.get("/presentations"), "original"),
        source=url.split("/")[-1],
    )
    assert 'data-photo="red.png"' in copy.text
    token = field(client.get(url), "confirm")
    renamed = (a / "red.png").rename(a / "other.png")
    assert "No eligible picks" in preview(post, data)[1].text
    assert (
        "Selected for the frame · playback unverified"
        not in post(url, confirm=token).text
    )
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id is None
    renamed.rename(a / "red.png")
    show(client, post, url)
    source_id = snapshot(db, int(url.split("/")[-1]))[0].source_id
    renamed = (a / "red.png").rename(a / "other.png")
    post(f"/sources/{source_id}/refresh")
    wait_for(lambda: "No eligible picks" in client.get(url).text)
    page = client.get(url).text
    assert "Selected for the frame" in page and "Check again" in page
    assert "red.png · Missing or ineligible" in page
    assert "Show on frame" not in page
    renamed.rename(a / "red.png")
    post(f"/sources/{source_id}/refresh")
    wait_for(lambda: "Missing or ineligible" not in client.get(url).text)
    assert "Missing or ineligible" not in client.get(url).text


def test_large_folder_exact_lookup_and_draft_retention(journey):
    client, post, _, _, _, a, _ = journey
    photo = (a / "red.png").read_bytes()
    for i in range(610):
        (a / f"{i}.png").write_bytes(photo)
    editor, revision = start(post)
    scope = dict(kind="local_directory", path=str(a))
    listing = post(editor, action="list_photos", revision=revision, **scope).json[
        "html"
    ]
    assert "Partial list" in listing
    outside = next(f"{i}.png" for i in range(610) if f'value="{i}.png"' not in listing)
    picks = re.findall(r'name="pick" value="([^"]+)"', listing)[:70]
    changed = post(editor, action="add", revision=revision, pick=picks, **scope).json
    found = post(
        editor, action="add", revision=changed["revision"], exact=outside, **scope
    ).json
    picks.append(outside)
    assert all(f'data-photo="{name}"' in found["html"] for name in picks)
    assert (
        post(
            editor,
            action="add",
            revision=found["revision"],
            exact="../bad.png",
            **scope,
        ).status_code
        == 422
    )
    assert post(editor, action="remove", revision=revision, index=0).status_code == 409
    saved = save(post, draft(a, pick=[*picks, "gone.png"]))
    # The first full catalog scan needs multiple metadata batches.
    deadline = monotonic() + 30
    while client.get(saved).text.count(" · Missing or ineligible") != 1:
        assert monotonic() < deadline
        sleep(0.1)
    show(client, post, saved)
    review = client.get(saved).text
    assert "Some picks are missing" in review and "gone.png · Missing" in review
    assert all(f">{name}</li>" in review for name in picks)


def test_confirmation_reaches_ninth_pick(journey, monkeypatch):
    client, post, db, _, _, a, b = journey
    first = save(post, draft(a))
    show(client, post, first)
    active = int(first.split("/")[-1])

    # Preview sorts by name. Catalog order is independent of that order.
    good = b / "first.png"
    png = (b / "yellow.png").read_bytes()  # Valid unselected neighbour.
    good.write_bytes(png)
    broken = [f"truncated-{i}.png" for i in range(8)]
    for name in broken:
        (b / name).write_bytes(png[: png.index(b"IDAT") + 4])
    url = save(post, draft(b, pick=[good.name, *broken]))
    assert "Saved inactive" in client.get(url).text
    wait_for(lambda: "Show on frame" in client.get(url).text)
    target = int(url.split("/")[-1])
    source = snapshot(db, target)[0].source_id
    with db.transaction(write=True) as session:
        session.execute(
            text(
                "UPDATE media_item SET id=(SELECT max(id)+1 FROM media_item) "
                "WHERE source_id=:source AND relative_path=:name"
            ),
            dict(source=source, name=good.name),
        )
    review = client.get(url)
    assert "Missing or ineligible" not in review.text
    token = field(review, "confirm")
    moved = good.rename(b / "away")
    assert "No supported photos found" in post(url, confirm=token).text
    assert snapshot(db, active)[1].active_sequence_id == active
    moved.rename(good)

    # Exhaust the shared budget after the first real batch.
    request = photo_client._request
    with monkeypatch.context() as patch:

        def slow_request(*args):
            reply = request(*args)
            patch.setattr(photo_client, "monotonic", lambda: monotonic() + 6)
            return reply

        patch.setattr(photo_client, "_request", slow_request)
        failure = post(url, confirm=token)
        assert (
            "took too long" in failure.text and "No eligible picks" not in failure.text
        )
        assert snapshot(db, active)[1].active_sequence_id == active

    response = post(url, confirm=token)
    assert "No eligible picks" not in response.text
    assert "Selected for the frame · playback unverified" in response.text
    assert snapshot(db, target)[1].active_sequence_id == target


@pytest.fixture
def video_start(journey, monkeypatch):
    import os
    from types import SimpleNamespace

    from waitress.buffers import ReadOnlyFileBasedBuffer

    from postcardscene.runtime import photo_listener
    from postcardscene.web import video_preview

    client, post, db, host, _, a, _ = journey
    clip = b"0000ftyp" + bytes(90000)
    (a / "video.mp4").write_bytes(clip)
    url, page = preview(post, draft(a))
    data = dict(
        draft=url.split("/")[-1],
        revision=page.json["revision"],
        index="0",
        csrf_token=field(client.get("/presentations"), "csrf_token"),
    )

    def start_video(**headers):
        return client.post(
            "/presentations/video",
            data=data,
            headers={"Origin": "http://localhost", **headers},
            environ_overrides={"wsgi.file_wrapper": ReadOnlyFileBasedBuffer},
        )

    assert start_video().status_code == 403
    monkeypatch.setattr(
        photo_listener.configuration, "video_approved", lambda mode: True
    )
    monkeypatch.setattr(
        photo_listener.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=os.getuid())
    )
    monkeypatch.setattr(video_preview, "_next_start", 0)
    return start_video, clip, url, page


@pytest.mark.parametrize(
    "transport", ["direct-loopback", "direct-plaintext-lan", "https-caddy-v1"]
)
def test_video_admission(journey, video_start, video_counters, monkeypatch, transport):
    from postcardscene.settings import set_video_budget
    from postcardscene.video_policy import PROFILES
    from postcardscene.web import video_preview

    client, _, db, *_ = journey
    client.application.extensions["video_transport"] = transport
    start_video, clip, *_ = video_start
    for key in video_counters:
        if key[1] in ("memory.high", "memory.max"):
            video_counters[key] = "max"
    for policy in PROFILES.values():
        if not policy.head:
            continue
        set_video_budget(db, policy.mib)
        monkeypatch.setattr(video_preview, "_next_start", 0)
        check_video_transfer(start_video, clip, video_counters, policy, monkeypatch)


def check_video_transfer(start_video, clip, video_counters, policy, monkeypatch):
    from postcardscene.web import video_preview

    with monkeypatch.context() as pressure:
        pressure.setattr(
            video_preview, "_folder", lambda book: pytest.fail("discovery")
        )
        video_counters["system.slice", "memory.stat"] = f"sock {policy.socket_limit}"
        assert start_video().json == {"error": "memory"}
    video_counters["system.slice", "memory.stat"] = f"sock {policy.socket_limit - 1}"
    assert start_video(Range="bytes=0-1").status_code == 400
    assert start_video(Origin="https://elsewhere").status_code == 400
    response = start_video()
    assert response.status_code == 200, response.data
    assert start_video().json == {"error": "busy"}
    assert response.data == clip
    response.close()
    assert not video_preview._slot.locked()


def test_video_preserves_review(journey, video_start, monkeypatch, video_counters):
    from functools import partial

    from postcardscene.runtime import photo_listener
    from postcardscene.web import video_preview

    client, post, db, _, _, a, _ = journey
    client.application.extensions["video_transport"] = "https-caddy-v1"
    start_video, clip, url, page = video_start
    with monkeypatch.context() as faults:
        for failure, cause, size in [
            (OSError, "storage", 140008),
            (TimeoutError, "timeout", 65538),
            (MemoryError, "memory", 65555),
            (None, "storage", 65539),
        ]:
            (a / "video.mp4").write_bytes(clip[:8] + bytes(size - 8))
            faults.setattr(
                photo_listener,
                "_worker",
                partial(failing_video_worker, failure=failure),
            )
            faults.setattr(video_preview, "_next_start", 0)
            refused = start_video()
            assert refused.json == {"error": cause}
            assert not video_preview._slot.locked()
    from postcardscene.settings import set_video_budget

    (a / "video.mp4").write_bytes(clip)
    fetch = video_preview.video_ipc.fetch

    def downgrade(*args):
        result = fetch(*args)
        set_video_budget(db, 64)
        return result

    monkeypatch.setattr(video_preview.video_ipc, "fetch", downgrade)
    monkeypatch.setattr(video_preview, "_next_start", 0)
    assert start_video().json == {"error": "changed"}
    assert not video_preview._slot.locked()
    assert convert(post, url, page).json["url"]


def failing_video_worker(connection, roots, video, *, failure):
    import os
    from unittest.mock import patch

    from postcardscene.runtime.photo_listener import _worker

    read = os.pread

    def fail_second(fd, length, offset):
        if offset and failure:
            raise failure
        if offset:
            # Invalidate the pin after the short last read.
            data = read(fd, length, offset)
            os.truncate(f"/proc/self/fd/{fd}", 0)
            return data
        return read(fd, length, offset)

    with patch("os.pread", fail_second):
        _worker(connection, roots, video)


def test_retired_video_editor(journey, video_start, monkeypatch):
    from postcardscene.persistence import DatabaseError
    from postcardscene.settings import set_video_budget, video_policy
    from postcardscene.web import video_preview

    client, post, db, *_ = journey
    start_video, _, url, page = video_start

    def rows():
        return client.get(url).text, post(
            url, action="compare", revision=page.json["revision"]
        ).json["html"]

    set_video_budget(db, 64)
    for html in rows():
        assert "64 MiB" in html and "Settings" in html and "data-video " not in html
    assert start_video().json == {"error": "retired"}
    assert video_policy(db).mib == 64
    with monkeypatch.context() as broken:

        def unreadable(database):
            raise DatabaseError("unavailable")

        broken.setattr(video_preview, "video_policy", unreadable)
        for html in rows():
            assert "cannot read" in html and "data-video " not in html
    post("/settings/video-budget", budget="256")
    for html in rows():
        assert "data-video " in html and video_policy(db).identity in html
