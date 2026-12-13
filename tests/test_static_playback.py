"""Static protection at the actual planner, presenter and mailbox boundaries."""

from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest
from test_canvas_video_browser import browser as browser
from test_scene_presenter import rendering as rendering
from test_scene_presenter import scene, wait_for
from test_static_canvas import action, machine_at, pixel

from postcardscene import domain
from postcardscene.graphics.chromium import (
    BrowserContext,
    ChromiumController,
    ChromiumError,
    Failure,
)
from postcardscene.graphics.surfaces import ContentSurfaces
from postcardscene.persistence import DatabaseError
from postcardscene.runtime.playback import PlaybackWorker
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import (
    set_active_sequence,
    set_default_scene_dwell,
    set_display_power_settings,
    set_timezone,
)


def web_sequence(db, urls, *, dwell=60):
    with db.transaction(write=True) as session:
        sources = [
            domain.create_source(
                session, name=f"Web {i}", kind="web_url", configuration={"url": url}
            ).id
            for i, url in enumerate(urls)
        ]
        members = [
            (scene(session, f"Web {i}", "web_view", source), dwell)
            for i, source in enumerate(sources)
        ]
        sequence_id = domain.create_sequence(
            session, name="Sequence", mode="ordered", memberships=members
        ).id
    set_active_sequence(db, sequence_id)
    return sources


def targets(rendering):
    return [
        value
        for _, value in rendering.calls
        if isinstance(value, str) and value.startswith("http")
    ]


@pytest.mark.parametrize(
    "transition", ["next", "dwell", "failed", "cancelled", "epoch"]
)
def test_early_web_repeat_is_skipped_before_navigation(
    catalog, rendering, monkeypatch, transition
):
    db, _, _, policy = catalog
    url_a, url_b = "https://example.test/a", "https://example.test/b"
    web_sequence(db, (url_a, url_a, url_b))
    now = [0.0]
    state = machine_at(db, policy, rendering.surfaces, now)
    assert action(state, "next") == Outcome.OK
    initial = state.current
    navigate = rendering.web.navigate
    cancel = Event()

    def foreground(url, **kwargs):
        navigate(url, **kwargs)
        assert url == url_b
        assert state.planner.history == (initial,) and state.current is initial
        assert state.static.exposure.key == ("web_view", url_a)
        assert state.static.exposure.since == 0
        if transition == "failed":
            raise ChromiumError(Failure.NAVIGATION_TIMEOUT)
        if transition == "cancelled":
            cancel.set()
        if transition == "epoch":
            set_active_sequence(db, None)

    monkeypatch.setattr(rendering.web, "navigate", foreground)
    now[0] = 60
    if transition == "failed":
        state.failures = 6  # Same URL and B share the only two slots remaining.
    if transition == "dwell":
        state.execute(state.tick, cancel.is_set)
    else:
        action(state, "next", cancel.is_set)
    assert targets(rendering) == [url_a, url_b] + (
        [url_b] if transition == "failed" else []
    )
    if transition in ("next", "dwell"):
        assert state.planner.history == (initial, state.current)
        assert state.current.membership_id != initial.membership_id + 1
        assert state.static.exposure.key == ("web_view", url_b)
        assert state.static.exposure.since == 60
    elif transition == "epoch":
        assert state.planner.history == () and state.current is None
        assert rendering.web.url is None and not state.static.saver
    else:
        assert state.planner.history == (initial,) and state.current is initial
        assert rendering.web.url is None and state.static.exposure.since == 0
        assert state.static.saver == (transition == "failed")
    assert state.static.forward is None


def test_fresh_final_url_and_paused_outage_never_reload_held_web(catalog, rendering):
    db, _, _, policy = catalog
    url_a, url_b = "https://example.test/a", "https://example.test/b"
    _, source_b = web_sequence(db, (url_a, url_b))
    now = [0.0]
    state = machine_at(db, policy, rendering.surfaces, now)
    assert action(state, "next") == Outcome.OK
    initial = state.current
    assert action(state, "pause") == Outcome.OK
    # Lose the foreground owner, before expiry. Pause must not choose B or navigate A.
    rendering.web.dead = True
    now[0] = 60
    state.execute(state.check_static_owner, lambda: False)
    state.execute(state.tick, lambda: False)
    assert state.static.saver and targets(rendering) == [url_a]

    def change_during_retirement():
        with db.transaction(write=True) as session:
            domain.get_source(session, source_b).configuration = {"url": url_a}
        rendering.trusted.on_stop = lambda: None

    rendering.trusted.on_stop = change_during_retirement
    state.failures = 7
    assert action(state, "next") == Outcome.UNAVAILABLE
    assert targets(rendering) == [url_a]
    assert state.planner.history == (initial,) and state.current is initial
    assert state.static.saver and state.paused and state.static.exposure.since == 0
    assert action(state, "activity") == Outcome.OK
    assert targets(rendering) == [url_a, url_a]
    assert not state.static.saver and state.paused and state.static.exposure.since == 60


def test_running_web_crash_retries_held_page_without_renewing_age(
    catalog, rendering, monkeypatch
):
    db, _, _, policy = catalog
    url = "https://example.test/only"
    web_sequence(db, (url,))
    set_display_power_settings(db, "auto", 5, 300)
    now = [0.0]
    state = machine_at(db, policy, rendering.surfaces, now)
    assert action(state, "next") == Outcome.OK
    held = state.current
    navigate = rendering.web.navigate

    def unavailable(*args, **kwargs):
        navigate(*args, **kwargs)
        raise ChromiumError(Failure.NAVIGATION_FAILED)

    rendering.web.dead = True
    now[0] = 10
    state.execute(state.check_static_owner, lambda: False)
    monkeypatch.setattr(rendering.web, "navigate", unavailable)
    state.execute(state.tick, lambda: False)
    assert state.static.saver and state.retry_at == 15
    assert targets(rendering) == [url] * 3  # Original plus one two-try show.
    monkeypatch.setattr(rendering.web, "navigate", navigate)
    now[0] = 14
    state.execute(state.tick, lambda: False)
    assert state.static.saver and len(targets(rendering)) == 3
    now[0] = 15
    state.execute(state.tick, lambda: False)
    assert rendering.web.url == url and not state.static.saver
    assert state.current is held and state.planner.history == (held,)
    assert state.static.exposure.since == 0

    rendering.web.dead = True
    now[0] = 299
    state.execute(state.check_static_owner, lambda: False)

    def expire(*args, **kwargs):
        navigate(*args, **kwargs)
        now[0] = 300

    monkeypatch.setattr(rendering.web, "navigate", expire)
    state.execute(state.tick, lambda: False)
    assert state.static.saver and rendering.web.url is None
    now[0] = state.retry_at
    state.execute(state.tick, lambda: False)
    assert state.static.exposure.expired and len(targets(rendering)) == 5


@pytest.mark.parametrize("edit", ["change_url", "disable"])
def test_held_web_recovery_rechecks_source_after_navigation(
    catalog, rendering, monkeypatch, edit
):
    db, _, _, policy = catalog
    url = "https://example.test/a"
    (source_id,) = web_sequence(db, (url,))
    now = [0.0]
    state = machine_at(db, policy, rendering.surfaces, now)
    assert action(state, "next") == Outcome.OK
    held = state.current
    deadline = state.static.exposure.deadline
    navigate = rendering.web.navigate

    def edit_during_load(*args, **kwargs):
        navigate(*args, **kwargs)
        with db.transaction(write=True) as session:
            domain.update_source(
                session,
                source_id,
                name="Web 0",
                kind="web_url",
                configuration={
                    "url": "https://example.test/b" if edit == "change_url" else url
                },
                enabled=edit != "disable",
            )

    rendering.web.dead = True
    now[0] = 10
    state.execute(state.check_static_owner, lambda: False)
    monkeypatch.setattr(rendering.web, "navigate", edit_during_load)
    state.execute(state.tick, lambda: False)
    assert targets(rendering) == [url, url]
    assert rendering.web.url is None and state.content is None
    assert state.static.saver and state.retry_at == 15
    assert state.current is held and state.planner.history == (held,)
    assert state.static.exposure.deadline == deadline


def test_running_outage_prefers_alternative_and_latches_expiry(catalog, rendering):
    db, _, _, policy = catalog
    url_a, url_b = "https://example.test/a", "https://example.test/b"
    source_a, _ = web_sequence(db, (url_a, url_b))
    now = [0.0]
    state = machine_at(db, policy, rendering.surfaces, now)
    assert action(state, "next") == Outcome.OK
    assert action(state, "next") == Outcome.OK
    assert action(state, "previous") == Outcome.OK
    held, alternative = state.planner.history
    rendering.web.dead = True
    now[0] = 60
    state.execute(state.check_static_owner, lambda: False)
    state.execute(state.tick, lambda: False)
    assert state.current is alternative and state.planner.history == (held, alternative)
    assert targets(rendering) == [url_a, url_b, url_a, url_b]
    assert state.static.exposure.since == 60
    assert action(state, "pause") == Outcome.OK
    # Lower the limit during exposure. It takes effect on the next policy wake.
    now[0] = 370
    set_display_power_settings(db, "auto", 5, 300)
    state.execute(state.tick, lambda: False)
    assert state.static.saver and state.static.exposure.expired and state.paused
    set_display_power_settings(db, "auto", 5, 14400)
    set_timezone(db, "Europe/Athens")
    rendering.trusted.update_utility = lambda tz, **_: rendering.calls.append(
        ("utility", tz)
    )
    now[0] += 5
    state.execute(state.tick, lambda: False)
    assert state.static.saver and state.static.exposure.expired
    assert ("utility", "Europe/Athens") in rendering.calls
    with db.transaction(write=True) as session:
        domain.get_source(session, source_a).configuration = {"url": url_b}
    assert action(state, "previous") == Outcome.UNAVAILABLE
    assert state.planner.history == (held, alternative) and state.current is alternative
    set_active_sequence(db, None)
    now[0] += 5
    state.execute(state.tick, lambda: False)
    assert (
        not state.static.saver
        and state.current is None
        and rendering.trusted.url is None
    )


@pytest.mark.parametrize("cancel_sleep", [False, True])
def test_saver_scope_is_checked_before_cancellation_and_after_queueing(
    catalog, rendering, cancel_sleep
):
    db, _, _, policy = catalog
    url = "https://example.test/a"
    web_sequence(db, (url,))
    set_display_power_settings(db, "auto", 5, 300)
    worker = PlaybackWorker.for_surfaces(db, policy, rendering.surfaces, Event())
    now = [0.0]
    state = worker._machine
    state.clock = state.static.exposure.clock = lambda: now[0]
    state.updated = now[0]
    worker.start()
    try:
        wait_for(lambda: worker.status.state == "playing")
        ordinary = worker.local_snapshot()[2]
        assert worker.submit("pause").result(3) == Outcome.OK
        with worker._condition:
            now[0] = 300
            worker._condition.notify_all()
        wait_for(lambda: worker.local_snapshot()[3])
        _, _, saver, _ = worker.local_snapshot()
        held = state.current
        assert saver is not ordinary and saver is not None
        with worker._condition:
            token = worker._operation_cancel
            assert not token.is_set()
            assert (
                worker.submit_local(
                    "next", None, scope=ordinary, video_ticket=None
                ).result()
                == Outcome.REJECTED
            )
            assert not token.is_set()
            queued = worker.submit_local(
                "toggle_pause", None, scope=saver, video_ticket=None
            )
            assert not queued.done()
            sleep = worker.set_output_suppressed(True)
            old = worker.submit_local("activity", None, scope=saver, video_ticket=None)
            if cancel_sleep:
                assert sleep.cancel()
                reopened = worker.local_snapshot()[2]
                assert reopened is not None and reopened is not saver
        assert queued.result(3) == old.result(3) == Outcome.REJECTED
        assert state.current is held and state.planner.history == (held,)
        assert targets(rendering) == [url] and worker.status.paused
        if cancel_sleep:
            assert state.static.saver and not worker.status.output_suppressed
            assert (
                worker.submit_local(
                    "activity", None, scope=reopened, video_ticket=None
                ).result(3)
                == Outcome.OK
            )
            assert targets(rendering) == [url, url] and worker.status.paused
            return
        assert sleep.result(3) == Outcome.OK
        assert worker.local_snapshot()[2] is None
        assert (
            worker.submit_local("next", None, scope=None, video_ticket=None).result()
            == Outcome.REJECTED
        )
        assert worker.set_output_suppressed(False).result(3) == Outcome.OK
        wait_for(lambda: worker.local_snapshot()[2] is not None)
        assert targets(rendering) == [url, url] and worker.status.paused
        with worker._condition:
            token = worker._operation_cancel
            pending = token.is_set()
            assert (
                worker.submit_local(
                    "next", None, scope=saver, video_ticket=None
                ).result()
                == Outcome.REJECTED
            )
            assert token.is_set() == pending
        scope = worker.local_snapshot()[2]
        assert (
            worker.submit_local(
                "toggle_pause", None, scope=scope, video_ticket=None
            ).result(3)
            == Outcome.OK
        )
        assert not worker.status.paused
    finally:
        worker.join()
    assert worker.local_snapshot()[2] is None
    assert (
        worker.submit_local("next", None, scope=scope, video_ticket=None).result()
        == Outcome.REJECTED
    )


def test_sleep_does_not_cancel_a_local_action_that_won_execution(
    catalog, rendering, monkeypatch
):
    db, _, _, policy = catalog
    url = "https://example.test/a"
    web_sequence(db, (url,))
    set_display_power_settings(db, "auto", 5, 300)
    worker = PlaybackWorker.for_surfaces(db, policy, rendering.surfaces, Event())
    state = worker._machine
    now = [0.0]
    state.clock = state.static.exposure.clock = lambda: now[0]
    state.updated = now[0]
    entered, release = Event(), Event()
    reveal = state.static.reveal

    def held_reveal(owner, cancelled):
        entered.set()
        assert release.wait(3)
        assert not cancelled()
        return reveal(owner, cancelled)

    monkeypatch.setattr(state.static, "reveal", held_reveal)
    worker.start()
    try:
        wait_for(lambda: worker.status.state == "playing")
        assert worker.submit("pause").result(3) == Outcome.OK
        with worker._condition:
            now[0] = 300
            worker._condition.notify_all()
        wait_for(lambda: worker.local_snapshot()[3])
        action = worker.submit_local(
            "toggle_pause", None, scope=worker.local_snapshot()[2], video_ticket=None
        )
        assert entered.wait(3)
        sleep = worker.set_output_suppressed(True)
        release.set()
        assert action.result(3) == sleep.result(3) == Outcome.OK
        assert targets(rendering) == [url, url] and not worker.status.paused
        assert worker.status.output_suppressed and rendering.web.url is None
    finally:
        release.set()
        worker.join()


@pytest.mark.parametrize("across_backoff", [False, True])
def test_running_outage_skips_failed_history_read(
    catalog, rendering, monkeypatch, across_backoff
):
    db, _, _, policy = catalog
    urls = tuple(f"https://example.test/{part}" for part in "abc")
    web_sequence(db, urls)
    now = [0.0]
    state = machine_at(db, policy, rendering.surfaces, now)
    for name in ("next", "next", "next", "previous", "previous"):
        assert action(state, name) == Outcome.OK
    history = state.planner.history
    a, b, c = history
    validated = []
    valid_history = state.planner._valid_history

    def read(step):
        validated.append(step)
        assert state.planner.history == history and state.current is a
        assert state.planner._cursor == 0
        if step is b:
            raise DatabaseError("failed replay authority read")
        return valid_history(step)

    monkeypatch.setattr(state.planner, "_valid_history", read)
    if across_backoff:
        state.failures = 6  # Owner loss and the B probe fill this window.
    rendering.web.dead = True
    now[0] = 60
    state.execute(state.check_static_owner, lambda: False)
    state.execute(state.tick, lambda: False)
    if across_backoff:
        assert validated == [b] and state.static.saver
        assert state.planner._cursor == 0 and state.current is a
        now[0] = state.retry_at
        state.execute(state.tick, lambda: False)
    assert validated == [b, c, c]
    assert state.current is c and state.planner.history == history
    assert state.planner._cursor == 2 and state.static.forward is None
    assert targets(rendering) == [*urls, urls[1], urls[0], urls[2]]


@pytest.mark.parametrize("automatic", [False, True])
def test_cancelled_ineligible_revalidation_spends_no_attempt(
    catalog, rendering, monkeypatch, automatic
):
    db, _, _, policy = catalog
    urls = tuple(f"https://example.test/{part}" for part in "abc")
    _, source_b, _ = web_sequence(db, urls)
    state = machine_at(db, policy, rendering.surfaces, [0.0])
    for name in ("next", "next", "next", "previous", "previous"):
        assert action(state, name) == Outcome.OK
    history = state.planner.history
    a, b, _ = history
    cancel = Event()
    revalidate = state.planner.revalidate

    def lose_source(step):
        assert step is b
        with db.transaction(write=True) as session:
            domain.get_source(session, source_b).enabled = False
        cancel.set()
        result = revalidate(step)
        assert result.status == "ineligible"
        return result

    monkeypatch.setattr(state.planner, "revalidate", lose_source)
    state.failures = 7
    outcome = state.execute(
        lambda cancelled: state.advance("next", cancelled, automatic=automatic),
        cancel.is_set,
    )
    assert outcome == Outcome.CANCELLED
    assert state.failures == 7 and state.static.forward is None and state.retry_at == 0
    assert state.current is a and state.planner.history == history
    assert state.planner._cursor == 0 and rendering.web.url == urls[0]
    assert targets(rendering) == [*urls, urls[1], urls[0]]


@pytest.mark.parametrize("retry", [False, True])
def test_web_dwell_uses_authority_from_successful_foreground_attempt(
    catalog, rendering, monkeypatch, retry
):
    db, _, _, policy = catalog
    a, b, c = (f"https://example.test/{part}" for part in "abc")
    _, source_b = web_sequence(db, (a, b), dwell=None)
    set_default_scene_dwell(db, 60)
    state = machine_at(db, policy, rendering.surfaces, [0.0])
    assert action(state, "next") == Outcome.OK and state.remaining == 60
    first = state.current
    navigate = rendering.web.navigate

    def save_before_final_read():
        set_default_scene_dwell(db, 180)

    def foreground(url, **kwargs):
        navigate(url, **kwargs)
        if retry and url == b:
            with db.transaction(write=True) as session:
                domain.get_source(session, source_b).configuration = {"url": c}
            rendering.web.on_blank = save_before_final_read
            raise ChromiumError(Failure.NAVIGATION_TIMEOUT)

    if not retry:
        rendering.web.on_blank = save_before_final_read
    monkeypatch.setattr(rendering.web, "navigate", foreground)
    assert action(state, "next") == Outcome.OK
    assert targets(rendering) == ([a, b, c] if retry else [a, b])
    assert state.static.exposure.key == ("web_view", c if retry else b)
    assert state.planner.history == (first, state.current)
    assert state.remaining == 180


def test_guarded_web_history_skips_backward_and_forward_without_appending(
    catalog, rendering
):
    db, _, _, policy = catalog
    urls = tuple(f"https://example.test/{i}" for i in range(4))
    sources = web_sequence(db, urls)
    state = machine_at(db, policy, rendering.surfaces, [0.0])
    for _ in urls:
        assert action(state, "next") == Outcome.OK
    history = state.planner.history
    assert action(state, "previous") == Outcome.OK and state.current is history[2]
    with db.transaction(write=True) as session:
        domain.get_source(session, sources[1]).configuration = {"url": urls[2]}
    assert action(state, "previous") == Outcome.OK and state.current is history[0]
    with db.transaction(write=True) as session:
        domain.get_source(session, sources[1]).configuration = {"url": urls[0]}
    assert action(state, "next") == Outcome.OK and state.current is history[2]
    assert targets(rendering) == [*urls, urls[2], urls[0], urls[2]]
    assert state.planner.history == history and state.static.forward is None


def test_selection_epoch_drops_held_step_without_reauthorizing_expired_key(
    catalog, rendering
):
    db, _, _, policy = catalog
    url = "https://example.test/a"
    web_sequence(db, (url,))
    set_display_power_settings(db, "auto", 5, 300)
    now = [0.0]
    state = machine_at(db, policy, rendering.surfaces, now)
    assert action(state, "next") == Outcome.OK
    sequence = state.current.sequence_id
    assert action(state, "pause") == Outcome.OK
    now[0] = 300
    state.execute(state.tick, lambda: False)
    assert state.static.saver
    with db.transaction(write=True) as session:
        domain.get_sequence(session, sequence).mode = "shuffle"
    now[0] += 5
    state.execute(state.tick, lambda: False)
    assert state.static.saver and state.current is None and state.planner.history == ()
    assert action(state, "next") == Outcome.UNAVAILABLE
    assert targets(rendering) == [url] and state.static.exposure.expired


def test_different_url_can_paint_while_history_is_still_held(
    catalog, browser, tmp_path, monkeypatch
):
    db, _, _, policy = catalog
    trusted, _, _ = browser
    profile = tmp_path / "isolated-web"
    profile.mkdir(mode=0o700)
    web = ChromiumController(
        trusted.session,
        BrowserContext.UNTRUSTED_WEB,
        replace(trusted.spec, profile_root=profile, home=profile),
    )
    surfaces = ContentSurfaces(trusted, web)
    release, waiting = Event(), Event()
    seen = []

    class Page(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == "/hold":
                waiting.set()
                if not release.wait(5):
                    return
                body = b""
            elif self.path == "/b":
                body = b'<style>html { background: lime }</style><p>Provisional B</p><img src="/hold">'
            else:
                body = b"<style>html { background: red }</style><p>Ready A</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            origin = f"http://127.0.0.1:{server.server_port}"
            url_a, url_b = origin + "/a", origin + "/b"
            web_sequence(db, (url_a, url_a, url_b))
            now = [0.0]
            state = machine_at(db, policy, surfaces, now)
            assert action(state, "next") == Outcome.OK
            initial = state.current
            loaded = web._control._loaded

            def on_milestone(method, params, frame, loader, url, milestone):
                if url == url_b and loaded(
                    method, params, frame, loader, url, "DOMContentLoaded"
                ):
                    assert waiting.wait(2)
                    assert pixel(web) == (0, 255, 0)
                    assert (
                        state.planner.history == (initial,) and state.current is initial
                    )
                    assert state.static.exposure.since == 0
                    seen.append(True)
                    release.set()
                return loaded(method, params, frame, loader, url, milestone)

            monkeypatch.setattr(web._control, "_loaded", on_milestone)
            now[0] = 60
            assert action(state, "next") == Outcome.OK
            assert seen == [True] and state.planner.history == (initial, state.current)
            assert (
                state.static.exposure.key == ("web_view", url_b)
                and state.static.exposure.since == 60
            )
        finally:
            release.set()
            surfaces.stop()
            server.shutdown()
            thread.join(3)
