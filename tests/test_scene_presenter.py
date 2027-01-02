"""C1 at the worker, real SQLite, image delivery and shared surface seams."""

import http.client
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from sqlalchemy import event

from postcardscene import domain as d
from postcardscene.catalog import MediaItem, get_media_item
from postcardscene.display_planner import DisplayPlanner
from postcardscene.graphics.chromium import BrowserContext, ChromiumError, Failure
from postcardscene.graphics.surfaces import ContentClass, ContentSurfaces
from postcardscene.runtime import playback, scene_presenter
from postcardscene.runtime.playback import PlaybackWorker
from postcardscene.runtime.playback_state import PlaybackState
from postcardscene.runtime.presentation import (
    Outcome,
    PresentationError,
)
from postcardscene.runtime.scene_presenter import ScenePresenter
from postcardscene.settings import set_active_sequence

OLD_URL = "https://example.test/old?private=original"
NEW_URL = "https://example.test/new?private=replacement"


def request(url, route="", method="GET"):
    target = urlsplit(url)
    connection = http.client.HTTPConnection(target.hostname, target.port, timeout=2)
    try:
        connection.request(method, target.path + route)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


class Browser:
    """Replace only the external browser; exercise real delivery and ownership."""

    def __init__(self, context, session, calls):
        self.context, self.session, self.calls = context, session, calls
        self.url = None
        self.dead = False
        self.on_blank = lambda: None
        self.on_frame = self.decode
        self.on_stop = lambda: None

    def blank(self, *, cancelled):
        self.calls.append((self.context, "blank"))
        self.on_blank()
        if cancelled():
            raise ChromiumError(Failure.CANCELLED)
        self.url = None

    def navigate_frame(self, url, *, cancelled, timeout_seconds, authorize=None):
        if authorize:
            authorize()
        assert self.url is None
        self.url = url
        self.on_frame(url)

    def decode(self, url):
        status, page = request(url)
        assert status == 200
        try:
            assets = [
                request(url, f"asset/{i}")[1] for i in range(page.count(b"<img "))
            ]
        except http.client.RemoteDisconnected:
            raise ChromiumError(Failure.NAVIGATION_FAILED) from None
        self.calls.append((self.context, assets))
        assert request(url, "ready", "POST")[0] == 204

    def publish_frame(self, url, publication, *, cancelled):
        self.check_frame(url, cancelled=cancelled, timeout_seconds=1)
        publication.authorize(monotonic() + 1)
        if publication.authorize_resume:
            publication.authorize_resume()

    def check_frame(self, url, *, cancelled, timeout_seconds):
        assert self.url == url
        if cancelled():
            raise ChromiumError(Failure.CANCELLED)

    def navigate(self, url, *, timeout_seconds, cancelled, authorize=None):
        assert self.url is None
        if authorize is not None:
            authorize()
        self.url = url
        self.calls.append((self.context, url))

    def browser_exited(self):
        return self.dead

    def weather(self, url, packets, started, *, cancelled):
        assert self.url == "utility" and url is None
        if cancelled():
            raise ChromiumError(Failure.CANCELLED)
        assert "rows" in packets()

    def show_utility(self, timezone, *, cancelled, authorize=None):
        assert self.url is None
        if authorize is not None:
            authorize()
        self.calls.append((self.context, "saver"))
        self.url = "utility"

    def stop(self):
        self.calls.append((self.context, "stop"))
        self.on_stop()
        self.url = None
        self.dead = False


def scene(session, name, kind, source):
    widget = d.create_widget(
        session, name=name, kind=kind, source_id=source, configuration={}
    )
    return d.create_scene(
        session, name=name, layout="single", placements=[("main", widget.id)]
    ).id


@pytest.fixture
def composition(catalog):
    return configure_composition(catalog, pair_count=2)


def configure_composition(catalog, *, pair_count):
    db, source, root, policy = catalog
    digits = len(str(2 * pair_count - 1))
    with db.transaction() as session:
        for i in range(2 * pair_count):
            path = root / f"private-{i:0{digits}}.jpg"
            path.write_bytes(str(i).encode())
            stat = path.stat()
            session.add(
                MediaItem(
                    source_id=source,
                    relative_path=path.name,
                    media_type="image",
                    size_bytes=stat.st_size,
                    mtime_ns=stat.st_mtime_ns,
                    seen_generation=1,
                    display_width=10,
                    display_height=20,
                    orientation="portrait",
                    metadata_status="ready",
                )
            )
        web_source = d.create_source(
            session, name="Web", kind="web_url", configuration={"url": OLD_URL}
        ).id
        pair = scene(session, "Pair", "portrait_image_pair", source)
        web = scene(session, "Web", "web_view", web_source)
        image = scene(session, "Image", "image", source)
        sequence = d.create_sequence(
            session,
            name="Sequence",
            mode="ordered",
            memberships=[(pair, None)] * pair_count + [(web, None), (image, None)],
        ).id
    set_active_sequence(db, sequence)
    return db, policy, source, web_source


@pytest.fixture
def rendering():
    calls = []
    session = object()
    trusted = Browser(BrowserContext.TRUSTED_IMAGE, session, calls)
    web = Browser(BrowserContext.UNTRUSTED_WEB, session, calls)
    surfaces = ContentSurfaces(trusted, web)
    calls.clear()
    yield SimpleNamespace(trusted=trusted, web=web, surfaces=surfaces, calls=calls)
    trusted.on_stop = web.on_stop = lambda: None
    surfaces.stop()


def wait_for(predicate):
    end = monotonic() + 4
    while not predicate():
        assert monotonic() < end, "playback did not converge"
        sleep(0.005)


def command(worker, name, value=None, *, outcome=Outcome.OK, timeout=4):
    assert worker.submit(name, value).result(timeout=timeout) == outcome


def presenter_for(composition, rendering):
    db, policy, *_ = composition
    return ScenePresenter(db, policy, rendering.surfaces)


def test_worker_reuses_canvas_and_replays_exact_pairs_and_current_web(
    composition, rendering, caplog
):
    db, policy, _, web_source = composition
    active_transactions = set()
    event.listen(
        db.engine, "checkout", lambda _, record, __: active_transactions.add(record)
    )
    event.listen(
        db.engine, "checkin", lambda _, record: active_transactions.remove(record)
    )

    def outside_database():
        assert not active_transactions

    rendering.trusted.on_blank = outside_database
    rendering.web.on_blank = outside_database
    worker = PlaybackWorker.for_surfaces(db, policy, rendering.surfaces, Event())
    worker.start()
    try:
        wait_for(lambda: worker.status.state == "playing")
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"0", b"1"])
        command(worker, "next")
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"2", b"3"])
        assert (ContentClass.TRUSTED_IMAGE, "stop") not in rendering.calls
        command(worker, "next")
        assert rendering.trusted.url is None and rendering.web.url == OLD_URL
        web_scene_id = worker.status.scene_id
        assert OLD_URL not in repr(worker.status)
        command(worker, "pause")
        assert worker.status.paused and rendering.web.url == OLD_URL
        command(worker, "next")
        assert rendering.web.url is None
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"0"])

        def change_web_during_retirement():
            outside_database()
            with db.transaction(write=True) as session:
                d.get_source(session, web_source).configuration = {"url": NEW_URL}
                d.get_scene(session, web_scene_id).duration_seconds = 12

        def change_dwell_during_presentation():
            outside_database()
            with db.transaction(write=True) as session:
                d.get_scene(session, web_scene_id).duration_seconds = 20

        rendering.trusted.on_stop = change_web_during_retirement
        rendering.web.on_blank = change_dwell_during_presentation
        command(worker, "previous")
        assert rendering.web.url == NEW_URL
        assert worker.status.paused and worker.status.remaining_seconds == 20
        assert NEW_URL not in repr(worker.status)
        rendering.trusted.on_stop = lambda: None
        rendering.web.on_blank = outside_database
        command(worker, "previous")
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"2", b"3"])
        command(worker, "set_output_suppressed", True)
        assert rendering.trusted.url is rendering.web.url is None
        assert rendering.surfaces.active == ContentClass.NONE
        set_active_sequence(db, None)
        command(worker, "set_output_suppressed", False)
        wait_for(lambda: worker.status.reason == "idle" and worker.status.kind is None)
        assert rendering.trusted.url is rendering.web.url is None
    finally:
        worker.join()
    assert rendering.surfaces.active == ContentClass.NONE
    assert all(
        value not in repr(worker.status) + caplog.text
        for value in (OLD_URL, NEW_URL, "private-")
    )


@pytest.mark.parametrize("stale", ["pair", "scene", "widget", "source", "sequence"])
def test_presenter_revalidates_held_step_without_new_io(composition, rendering, stale):
    db, _, source, _ = composition
    planner = DisplayPlanner(db)
    planned = planner.next().step
    assert len(planned.media) == 2
    with db.transaction(write=True) as session:
        if stale == "pair":
            session.delete(get_media_item(session, source, planned.media[1][1]))
        elif stale == "scene":
            d.get_scene(session, planned.scene_id).enabled = False
        elif stale == "widget":
            d.get_widget(session, planned.widget_id).kind = "image"
        elif stale == "source":
            d.get_source(session, source).enabled = False
        else:
            d.get_sequence(session, planned.sequence_id).enabled = False
    presenter = presenter_for(composition, rendering)
    with pytest.raises(PresentationError, match="^unavailable$"):
        presenter.show(planned, start_paused=False, cancelled=lambda: False)
    assert not rendering.calls
    assert "private-" not in repr(planner.history)


def test_previous_skips_missing_file_in_catalog_eligible_pair(
    catalog, composition, rendering
):
    db, policy, source, _ = composition
    _, _, root, _ = catalog
    worker = PlaybackWorker.for_surfaces(db, policy, rendering.surfaces, Event())
    worker.start()
    try:
        wait_for(lambda: worker.status.state == "playing")
        first = worker.status.membership_id
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"0", b"1"])
        command(worker, "next")
        second = worker.status.membership_id
        assert second != first
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"2", b"3"])
        command(worker, "next")
        assert rendering.web.url == OLD_URL
        command(worker, "pause")

        missing = root / "private-3.jpg"
        parked = missing.rename(root.parent / missing.name)
        with db.transaction() as session:
            item = get_media_item(session, source, missing.name)
            assert item.metadata_status == "ready"
        command(worker, "previous")
        assert worker.status.state == "paused" and worker.status.membership_id == first
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"0", b"1"])

        parked.rename(missing)
        command(worker, "next")
        assert worker.status.state == "paused" and worker.status.membership_id == second
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"2", b"3"])
    finally:
        worker.join()


@pytest.mark.parametrize("interrupt,expected_pair", [("pause", 0), ("next", 2)])
def test_previous_backoff_interrupted_by_transport(
    catalog, rendering, interrupt, expected_pair
):
    composition = configure_composition(catalog, pair_count=10)
    db, _, root, _ = catalog
    presenter = presenter_for(composition, rendering)
    show = presenter.show
    failures = []
    retry_failed = Event()
    release_retry = Event()
    now = 0.0
    restored = root / "private-05.jpg"
    parked = root.parent / restored.name

    def show_pair(step, **kwargs):
        try:
            return show(step, **kwargs)
        except PresentationError as error:
            if error.outcome == Outcome.UNAVAILABLE:
                failures.append(step.membership_id)
                if len(failures) == 9:
                    # Queue the command after delivery failed but before retry can continue.
                    retry_failed.set()
                    assert release_retry.wait(4)
            raise

    def wait(condition, timeout):
        nonlocal now
        if timeout is not None and 0 < timeout < 30:
            assert timeout == 5 and failures == list(reversed(memberships[2:]))
            parked.rename(restored)
            now += timeout
        elif timeout != 0:
            condition.wait()

    memberships = []
    presenter.show = show_pair
    worker = PlaybackWorker(db, presenter, Event(), clock=lambda: now, wait=wait)
    worker.start()
    try:
        wait_for(lambda: worker.status.state == "playing")
        for _ in range(10):
            memberships.append(worker.status.membership_id)
            command(worker, "next")
        assert rendering.web.url == OLD_URL
        for number in range(3, 20, 2):
            missing = root / f"private-{number:02}.jpg"
            missing.rename(root.parent / missing.name)

        # Bound aggregate delivery I/O separately from the injected five-second backoff.
        command(worker, "previous", outcome=Outcome.UNAVAILABLE, timeout=30)
        assert retry_failed.wait(10)
        assert now == 5 and failures == list(reversed(memberships[1:]))
        result = worker.submit(interrupt)
        release_retry.set()
        assert result.result(timeout=4) == Outcome.OK
        expected_state = "paused" if interrupt == "pause" else "playing"
        wait_for(lambda: worker.status.state == expected_state)
        assert worker.status.membership_id == memberships[expected_pair]
        left = 2 * expected_pair
        assert rendering.calls[-1] == (
            ContentClass.TRUSTED_IMAGE,
            [str(left).encode(), str(left + 1).encode()],
        )
    finally:
        release_retry.set()
        worker.join()


@pytest.mark.parametrize("retirement", ["clean", "cancelled", "failed"])
def test_presenter_observed_idle_discards_history_even_when_reselected(
    catalog, rendering, monkeypatch, retirement
):
    db, policy, *_ = configure_composition(catalog, pair_count=4)
    presenter = ScenePresenter(db, policy, rendering.surfaces)
    worker = PlaybackWorker(db, presenter, Event(), clock=lambda: 0.0)
    worker.start()
    try:
        wait_for(lambda: worker.status.state == "playing")
        selected, first = worker.status.sequence_id, worker.status.membership_id
        pause = []
        for _ in range(3):
            command(worker, "next")
        read = scene_presenter._read_target

        def observe_idle(database, step, *args, **kwargs):
            monkeypatch.setattr(scene_presenter, "_read_target", read)
            set_active_sequence(db, None)
            return read(database, step, *args, **kwargs)

        def reselect_during_retirement():
            rendering.trusted.on_stop = lambda: None
            set_active_sequence(db, selected)
            if retirement == "cancelled":
                pause.append(worker.submit("pause"))
            if retirement == "failed":
                raise ChromiumError(Failure.CLEANUP_FAILED)

        monkeypatch.setattr(scene_presenter, "_read_target", observe_idle)
        rendering.trusted.on_stop = reselect_during_retirement
        outcome = worker.submit("previous").result(timeout=4)
        if retirement == "failed":
            assert outcome == Outcome.CLEANUP_FAILED
            assert worker.stop_event.wait(4)
            assert worker.status.reason == "cleanup_failed"
            assert (
                rendering.calls.count((ContentClass.TRUSTED_IMAGE, [b"0", b"1"])) == 1
            )
            return
        cancelled = retirement == "cancelled"
        if cancelled:
            assert pause[0].result(timeout=4) == Outcome.OK
        wait_for(lambda: worker.status.state == ("paused" if cancelled else "playing"))
        assert worker.status.membership_id == first
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"0", b"1"])
        assert outcome == (Outcome.CANCELLED if cancelled else Outcome.UNAVAILABLE)
        command(worker, "previous", outcome=Outcome.UNAVAILABLE)
    finally:
        if retirement == "failed":
            with pytest.raises(RuntimeError, match="cleanup_failed"):
                worker.join()
        else:
            worker.join()


def test_presenter_observed_replacement_does_not_spend_eighth_failure(
    catalog, rendering, monkeypatch
):
    db, policy, *_ = configure_composition(catalog, pair_count=8)
    _, _, root, _ = catalog
    planner = DisplayPlanner(db)
    presenter = ScenePresenter(db, policy, rendering.surfaces)
    statuses = []
    state = PlaybackState(
        planner, planner.configuration, presenter, lambda: 0.0, statuses.append
    )

    def navigate(direction):
        return state.execute(
            lambda cancelled: state.command(direction, None, cancelled), lambda: False
        )

    assert navigate("next") == Outcome.OK
    first = state.current
    with db.transaction(write=True) as session:
        replacement = d.create_sequence(
            session,
            name="Replacement",
            mode="ordered",
            memberships=[(first.scene_id, None)],
        ).id
    for _ in range(8):
        assert navigate("next") == Outcome.OK
    assert rendering.web.url == OLD_URL
    for number in range(3, 16, 2):
        missing = root / f"private-{number:02}.jpg"
        missing.rename(root.parent / missing.name)
    read = scene_presenter._read_target
    attempts = []

    def observe_replacement(database, step, *args, **kwargs):
        attempts.append(step.membership_id)
        if step == first:
            assert len(attempts) == 8 and state.failures == 7
            set_active_sequence(db, replacement)
        return read(database, step, *args, **kwargs)

    monkeypatch.setattr(scene_presenter, "_read_target", observe_replacement)
    assert navigate("previous") == Outcome.UNAVAILABLE
    assert state.execute(state.tick, lambda: False) == 0
    assert statuses[-1].sequence_id == replacement
    assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"0", b"1"])


def test_pending_image_cancellation_retires_delivery_before_next(
    composition, rendering
):
    db, policy, *_ = composition
    pending = Event()
    urls = []

    def pending_once(url):
        urls.append(url)
        rendering.trusted.on_frame = rendering.trusted.decode
        pending.set()

    rendering.trusted.on_frame = pending_once
    worker = PlaybackWorker.for_surfaces(db, policy, rendering.surfaces, Event())
    worker.start()
    try:
        assert pending.wait(4)
        command(worker, "next")
        assert (ContentClass.TRUSTED_IMAGE, "stop") in rendering.calls
        assert rendering.calls[-1] == (ContentClass.TRUSTED_IMAGE, [b"2", b"3"])
        with pytest.raises(ConnectionRefusedError):
            request(urls[0])
    finally:
        worker.join()


def test_unavailable_graphics_goes_black_and_backs_off(composition, rendering):
    db, _, *_ = composition
    attempts = []
    backed_off = Event()

    def unavailable():
        attempts.append(1)
        raise ChromiumError(Failure.SESSION_UNAVAILABLE)

    def wait(condition, timeout):
        if timeout > 0:
            if not backed_off.is_set():
                assert 4 < timeout <= 5
                backed_off.set()
            condition.wait(timeout)

    rendering.trusted.on_blank = rendering.web.on_blank = unavailable
    worker = PlaybackWorker(
        db, presenter_for(composition, rendering), Event(), wait=wait
    )
    worker.start()
    try:
        assert backed_off.wait(4)
        assert len(attempts) == 8
        assert worker.status.state == "degraded"
        assert rendering.trusted.url is rendering.web.url is None
        assert rendering.surfaces.active == ContentClass.NONE
        assert not worker.stop_event.is_set()
        rendering.trusted.on_blank = rendering.web.on_blank = lambda: None
        command(worker, "next")
        assert worker.status.state == "playing"
    finally:
        worker.join()


def test_failed_retirement_keeps_primary_error_and_latches(composition, rendering):
    db, *_ = composition
    planner = DisplayPlanner(db)
    image = planner.next().step
    planner.next()
    web = planner.next().step
    presenter = presenter_for(composition, rendering)

    def unreaped():
        raise ChromiumError(Failure.CLEANUP_FAILED)

    rendering.trusted.on_frame = lambda url: request(url, "failed", "POST")
    rendering.trusted.on_stop = unreaped
    with pytest.raises(PresentationError) as caught:
        presenter.show(image, start_paused=False, cancelled=lambda: False)
    assert caught.value.outcome == Outcome.CLEANUP_FAILED
    assert caught.value.primary_reason == "presentation"
    assert rendering.surfaces.active == ContentClass.TRUSTED_IMAGE
    with pytest.raises(PresentationError, match="^cleanup_failed$"):
        presenter.show(web, start_paused=False, cancelled=lambda: False)
    assert rendering.web.url is None


@pytest.mark.parametrize("during_clear", [False, True])
def test_worker_preserves_primary_presentation_failure_on_join(
    composition, rendering, caplog, during_clear
):
    db, policy, *_ = composition

    def unreaped():
        raise ChromiumError(Failure.CLEANUP_FAILED)

    def unavailable():
        raise ChromiumError(Failure.SESSION_UNAVAILABLE)

    if not during_clear:
        rendering.trusted.on_frame = lambda url: request(url, "failed", "POST")
        rendering.trusted.on_stop = unreaped
    worker = PlaybackWorker.for_surfaces(db, policy, rendering.surfaces, Event())
    worker.start()
    try:
        if during_clear:
            wait_for(lambda: worker.status.state == "playing")
            rendering.trusted.on_blank = unavailable
            rendering.trusted.on_stop = unreaped
            command(worker, "next", outcome=Outcome.CLEANUP_FAILED)
        assert worker.stop_event.wait(4)
    finally:
        with pytest.raises(RuntimeError, match="cleanup_failed") as caught:
            worker.join()
    assert worker.failure == worker.status.reason == "cleanup_failed"
    primary = "browser_unavailable" if during_clear else "presentation"
    assert f"primary: {primary}" in str(caught.value)
    assert worker.failure_primary_reason == primary
    assert rendering.surfaces.active == ContentClass.TRUSTED_IMAGE
    assert rendering.calls.count((ContentClass.TRUSTED_IMAGE, "stop")) == 2
    command(worker, "next", outcome=Outcome.REJECTED)
    assert rendering.web.url is None
    assert (
        rendering.trusted.url
        not in str(caught.value) + repr(worker.status) + caplog.text
    )


@pytest.mark.parametrize("stalled", [False, True])
def test_worker_cannot_replace_owner_after_failed_or_stalled_retirement(
    composition, rendering, monkeypatch, stalled
):
    db, policy, *_ = composition
    entered, release = Event(), Event()

    def fail_stop():
        entered.set()
        if stalled:
            release.wait(4)
        raise ChromiumError(Failure.CLEANUP_FAILED)

    worker = PlaybackWorker.for_surfaces(db, policy, rendering.surfaces, Event())
    worker.start()
    try:
        wait_for(lambda: worker.status.state == "playing")
        command(worker, "next")
        rendering.trusted.on_stop = fail_stop
        result = worker.submit("next")  # Cross from trusted pair to isolated web.
        assert entered.wait(4)
        if stalled:
            monkeypatch.setattr(playback, "JOIN_SECONDS", 0.02)
        else:
            assert worker.stop_event.wait(4)
        with pytest.raises(
            RuntimeError, match="shutdown_timeout" if stalled else "cleanup_failed"
        ):
            worker.join()
        assert rendering.surfaces.active == ContentClass.TRUSTED_IMAGE
        assert not any(
            context == ContentClass.UNTRUSTED_WEB for context, _ in rendering.calls
        )
    finally:
        release.set()
        worker.request_shutdown()
        worker.thread.join(4)
    assert not worker.thread.is_alive()
    assert result.result(timeout=0) == Outcome.CLEANUP_FAILED
