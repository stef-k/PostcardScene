"""Software paint evidence on the same Chromium Canvas used by playback."""

import base64
import io
from dataclasses import replace
from threading import Event

import pytest
from PIL import Image
from sqlalchemy import select
from test_canvas_video_browser import browser as browser
from test_canvas_video_browser import cdp, wait_for
from test_canvas_video_browser import composition as video_composition
from test_scene_presenter import configure_composition

from postcardscene.catalog import MediaItem
from postcardscene.domain import create_sequence, list_sequence_memberships
from postcardscene.persistence import DatabaseError
from postcardscene.runtime.playback import PlaybackWorker
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import (
    set_active_sequence,
    set_default_scene_dwell,
    set_display_power_settings,
)


def evaluate(controller, expression):
    reply = cdp(
        controller,
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True},
    )
    assert "exceptionDetails" not in reply
    return reply["result"].get("value")


def screenshot(controller):
    shot = cdp(controller, "Page.captureScreenshot", {"format": "png"})
    with Image.open(io.BytesIO(base64.b64decode(shot["data"]))) as image:
        return image.convert("RGB")


def pixel(controller, x=30, y=30):
    return screenshot(controller).getpixel((x, y))


def machine_at(db, policy, surfaces, now):
    worker = PlaybackWorker.for_surfaces(db, policy, surfaces, Event())
    state = worker._machine
    state.clock = state.static.exposure.clock = lambda: now[0]
    state.updated = now[0]
    return state


def action(state, name, cancelled=lambda: False):
    return state.execute(lambda cancel: state.command(name, None, cancel), cancelled)


def fit_pair(catalog):
    db, policy, _, _ = configure_composition(catalog, pair_count=1)
    root = catalog[2]
    for i, color in enumerate(("red", "blue")):
        Image.new("RGB", (40, 100), color).save(root / f"private-{i}.jpg")
    # The catalog's pinned metadata must describe the actual bytes.
    set_display_power_settings(db, "auto", 5, 300)
    with db.transaction(write=True) as db_session:
        for item in db_session.scalars(select(MediaItem)):
            info = (root / item.relative_path).stat()
            item.size_bytes, item.mtime_ns = info.st_size, info.st_mtime_ns
        pair = list_sequence_memberships(db_session, 1)[0].scene_id
    return db, policy, pair


def repeated_pair(catalog):
    db, policy, pair = fit_pair(catalog)
    with db.transaction(write=True) as session:
        sequence = create_sequence(
            session,
            name="Identical pair",
            mode="ordered",
            memberships=[(pair, None)] * 2,
        )
        identity = sequence.id
    set_active_sequence(db, identity)
    return db, policy


@pytest.mark.parametrize(
    "ending", ["publish", "exact_cutoff", "cancel", "decode_failure", "late_decode"]
)
def test_early_pair_repeat_has_one_paint_boundary(
    catalog, browser, monkeypatch, ending
):
    controller, surfaces, _ = browser
    db, policy = repeated_pair(catalog)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    assert action(state, "next") == Outcome.OK
    initial = state.current
    assert state.static.exposure.since == 0
    assert state.planner.history == (initial,)
    assert evaluate(controller, "document.images.length") == 2
    width, height = evaluate(controller, "[innerWidth, innerHeight]")
    sample = (width // 4, height // 2)
    assert pixel(controller, *sample)[0] > 200
    now[0] = 60
    cancelled = Event()
    observed = []
    navigate = controller.navigate_frame
    publish = controller.publish_frame
    if ending in ("decode_failure", "late_decode"):
        mode = (
            "throw Error('decode failure')"
            if ending == "decode_failure"
            else ("await new Promise(resolve => window.releaseSecond = resolve)")
        )
        cdp(
            controller,
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": f"""
            const decode = HTMLImageElement.prototype.decode;
            HTMLImageElement.prototype.decode = async function() {{
                await decode.call(this);
                if (this.src.endsWith('/1')) {{ {mode}; }}
                else {{ window.firstDecoded = true; }}
            }};
        """
            },
        )

    def inspect_initial(url, **kwargs):
        navigate(url, **kwargs)
        observed.append("prepared")
        assert evaluate(
            controller, "[...document.images].map(i => getComputedStyle(i).opacity)"
        ) == ["0", "0"]
        assert pixel(controller, *sample) == (0, 0, 0)
        if ending == "late_decode":
            wait_for(
                lambda: evaluate(
                    controller, "!!window.firstDecoded && !!window.releaseSecond"
                )
            )
            assert pixel(controller, *sample) == (0, 0, 0)
            now[0] = 300
            evaluate(controller, "window.releaseSecond()")

    def inspect_publication(url, publication, **kwargs):
        observed.append("publication")
        assert evaluate(
            controller, "[...document.images].map(i => getComputedStyle(i).opacity)"
        ) == ["0", "0"]
        if len(observed) == 2:
            assert state.planner.history == (initial,) and state.current is initial
        if ending == "exact_cutoff":
            now[0] = 299.75  # The exposure, not the one-second reveal, expires first.
            evaluate(
                controller,
                """(() => {
                    performance.now = () => 1000;
                    const publish = window.postcardPublish;
                    window.postcardPublish = (nonce, cutoff) => {
                        window.testCutoff = cutoff;
                        performance.now = () => cutoff;
                        return publish(nonce, cutoff);
                    };
                })()""",
            )

        def authorize(end):
            if ending == "cancel":
                cancelled.set()
            publication.authorize(end)

        evaluate_frame = controller._control.evaluate_frame

        def observe_reveal(target, expression, *args, **options):
            if "postcardPublish?." not in expression:
                return evaluate_frame(target, expression, *args, **options)
            assert ending not in ("late_decode", "cancel")
            value = evaluate_frame(target, expression, *args, **options)
            if ending == "exact_cutoff":
                assert value is False
                assert evaluate(controller, "window.testCutoff") == 1249
                assert pixel(controller, *sample) == (0, 0, 0)
            return value

        with monkeypatch.context() as patch:
            patch.setattr(controller._control, "evaluate_frame", observe_reveal)
            return publish(url, replace(publication, authorize=authorize), **kwargs)

    monkeypatch.setattr(controller, "navigate_frame", inspect_initial)
    monkeypatch.setattr(controller, "publish_frame", inspect_publication)
    if ending != "publish":
        state.failures = (
            7  # Exercise rejection in the last slot of the existing window.
        )
    outcome = action(state, "next", cancelled.is_set)
    if ending == "publish":
        assert outcome == Outcome.OK and state.current != initial
        assert state.planner.history == (initial, state.current)
        assert evaluate(
            controller, "[...document.images].map(i => getComputedStyle(i).opacity)"
        ) == ["1", "1"]
        assert observed == ["prepared", "publication"]
        assert pixel(controller, *sample)[0] > 200
        assert pixel(controller, width * 3 // 4, height // 2)[2] > 200
        history = state.planner.history
        assert action(state, "previous") == Outcome.OK
        assert state.current == initial and state.planner.history == history
        now[0] = 90
        assert state.execute(state.tick, lambda: False) == 0
        assert state.current == history[1] and state.planner.history == history
    else:
        assert outcome == (
            Outcome.CANCELLED if ending == "cancel" else Outcome.UNAVAILABLE
        )
        assert state.planner.history == (initial,) and state.current is initial
        assert observed and ("publication" in observed) == (ending != "decode_failure")
        assert state.static.saver or surfaces.active == "none"
    assert state.static.exposure.since == 0


def test_trusted_repeat_dwell_uses_final_authorization_settings(
    catalog, browser, monkeypatch
):
    controller, surfaces, _ = browser
    db, policy = repeated_pair(catalog)
    set_default_scene_dwell(db, 60)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    state.paused = True
    assert action(state, "next") == Outcome.OK and state.remaining == 60
    first = state.current
    publish = controller.publish_frame

    def save_while_hidden(url, publication, **options):
        assert screenshot(controller).getbbox() is None
        set_default_scene_dwell(db, 180)
        publish(url, publication, **options)
        # Settlement observes selection again, but is not the dwell authority.
        set_default_scene_dwell(db, 240)

    monkeypatch.setattr(controller, "publish_frame", save_while_hidden)
    now[0] = 60
    assert action(state, "next") == Outcome.OK
    assert state.current != first and state.planner.history == (first, state.current)
    assert state.paused and state.static.exposure.since == 0
    assert state.remaining == 180


@pytest.mark.parametrize(
    "invalidation", ["expiry", "cancel", "epoch_before", "epoch_after"]
)
def test_guarded_repeat_loses_commit_without_replacing_held_age(
    catalog, browser, monkeypatch, invalidation
):
    controller, surfaces, _ = browser
    db, policy = repeated_pair(catalog)
    with db.transaction(write=True) as session:
        pair = list_sequence_memberships(session, 1)[0].scene_id
        replacement = create_sequence(
            session, name="Replacement", mode="ordered", memberships=[(pair, None)]
        ).id
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    state.paused = True
    assert action(state, "next") == Outcome.OK
    initial = state.current
    now[0] = 60
    inspection = state.planner.inspect(1)
    cancelled = Event()
    show, publish = state.presenter.show, controller.publish_frame
    observed = []

    def before_publication(url, publication, **options):
        assert screenshot(controller).getbbox() is None
        set_active_sequence(db, replacement)
        observed.append("prepared")
        # A stop before authorization must not even send the reveal expression.
        evaluate_frame = controller._control.evaluate_frame

        def guarded_evaluate(target, expression, *args, **kwargs):
            assert "postcardPublish?." not in expression
            return evaluate_frame(target, expression, *args, **kwargs)

        monkeypatch.setattr(controller._control, "evaluate_frame", guarded_evaluate)
        return publish(url, publication, **options)

    def after_ack(*args, **kwargs):
        shown = show(*args, **kwargs)
        assert screenshot(controller).getbbox() is not None
        assert state.planner.history == (initial,) and state.current is initial
        observed.append("acknowledged")
        if invalidation == "expiry":
            now[0] = 300
        elif invalidation == "cancel":
            cancelled.set()
        else:
            set_active_sequence(db, replacement)
        return shown

    if invalidation == "epoch_before":
        monkeypatch.setattr(controller, "publish_frame", before_publication)
    else:
        monkeypatch.setattr(state.presenter, "show", after_ack)
    outcome = state.static.present(
        state, inspection.step, cancelled.is_set, result=inspection
    )
    assert outcome == (
        Outcome.CANCELLED if invalidation == "cancel" else Outcome.UNAVAILABLE
    )
    assert surfaces.active == "none" and controller._process is None
    assert state.paused and state.static.exposure.since == 0 and state.failures == 0
    if invalidation.startswith("epoch"):
        assert state.planner.history == () and state.current is None
    else:
        assert state.planner.history == (initial,) and state.planner._cursor == 0
        assert state.current is initial
    assert observed == [
        "prepared" if invalidation == "epoch_before" else "acknowledged"
    ]


@pytest.mark.parametrize("paused", [False, True])
def test_held_pair_restores_without_drawing_history(
    catalog, browser, monkeypatch, paused
):
    controller, surfaces, urls = browser
    db, policy = repeated_pair(catalog)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    assert action(state, "next") == Outcome.OK
    initial = state.current
    state.paused = paused
    now[0] = 60
    with monkeypatch.context() as patch:
        patch.setattr(controller, "browser_exited", lambda: True)
        state.execute(state.check_static_owner, lambda: False)
    assert surfaces.active == "none" and state.current is initial
    assert state.planner.history == (initial,) and state.static.exposure.since == 0
    if paused:
        path = catalog[2] / "private-0.jpg"
        away = path.with_suffix(".offline")
        path.rename(away)
        state.execute(state.tick, lambda: False)
        assert state.static.saver
        away.rename(path)
        now[0] += 5
    prepared = len(urls)
    state.execute(state.tick, lambda: False)
    assert len(urls) == prepared + 1 and not state.static.saver
    assert state.current is initial and state.planner.history == (initial,)
    assert state.static.exposure.since == 0 and state.paused is paused
    assert evaluate(
        controller, "[...document.images].map(i => getComputedStyle(i).opacity)"
    ) == ["1", "1"]


def single_image(catalog):
    db, policy, _ = fit_pair(catalog)
    with db.transaction(write=True) as session:
        image = list_sequence_memberships(session, 1)[-1].scene_id
        _, second = session.scalars(
            select(MediaItem).order_by(MediaItem.relative_path)
        ).all()
        session.delete(second)
        selection = create_sequence(
            session, name="Single image", mode="ordered", memberships=[(image, None)]
        ).id
    set_active_sequence(db, selection)
    return db, policy


@pytest.mark.parametrize("late", [False, True])
def test_held_single_image_restores_from_verified_black_or_misses_cutoff(
    catalog, browser, monkeypatch, late
):
    controller, surfaces, _ = browser
    db, policy = single_image(catalog)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    state.paused = True
    assert action(state, "next") == Outcome.OK
    initial = state.current
    now[0] = 60
    with monkeypatch.context() as patch:
        patch.setattr(controller, "browser_exited", lambda: True)
        state.execute(state.check_static_owner, lambda: False)
    assert surfaces.active == "none"
    navigate = controller.navigate_frame
    checked = []

    def prepare(url, **kwargs):
        cdp(
            controller,
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": """
            const decode = HTMLImageElement.prototype.decode;
            HTMLImageElement.prototype.decode = async function() {
                await decode.call(this);
                await new Promise(resolve => window.finishDecode = resolve);
            };
        """
            },
        )
        navigate(url, **kwargs)
        wait_for(lambda: evaluate(controller, "!!window.finishDecode"))
        assert (
            evaluate(controller, "getComputedStyle(document.images[0]).opacity") == "0"
        )
        checked.append(True)
        if late:
            now[0] = 300
        evaluate(controller, "window.finishDecode()")

    monkeypatch.setattr(controller, "navigate_frame", prepare)
    state.execute(state.tick, lambda: False)
    assert (
        checked == [True]
        and state.current is initial
        and state.planner.history == (initial,)
    )
    assert state.static.exposure.since == 0 and state.paused
    assert state.static.saver == late
    if late:
        assert evaluate(controller, "document.images.length") == 0
    else:
        assert (
            evaluate(controller, "getComputedStyle(document.images[0]).opacity") == "1"
        )


@pytest.mark.parametrize("late", [False, True])
def test_paused_video_repeat_withholds_the_decoded_frame(
    catalog, browser, monkeypatch, late
):
    controller, surfaces, _ = browser
    db, policy, _ = video_composition(catalog, media="video", repeat=True)
    set_display_power_settings(db, "auto", 5, 300)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    state.paused = True
    assert action(state, "next") == Outcome.OK
    previous = state.current
    now[0] = 60
    publish = controller.publish_frame
    seen = []
    if late:
        navigate = controller.navigate_frame

        def hold_frame(url, **kwargs):
            cdp(
                controller,
                "Page.addScriptToEvaluateOnNewDocument",
                {
                    "source": """
                const readFrame = HTMLVideoElement.prototype.requestVideoFrameCallback;
                HTMLVideoElement.prototype.requestVideoFrameCallback = function (callback) {
                    return readFrame.call(this, (...args) => {
                        if (window.allowedFrame) callback(...args);
                        else window.releaseFrame = () => { window.allowedFrame = true; callback(...args); };
                    });
                };
            """
                },
            )
            navigate(url, **kwargs)
            wait_for(lambda: evaluate(controller, "!!window.releaseFrame"))
            assert (
                evaluate(
                    controller,
                    "getComputedStyle(document.querySelector('video')).opacity",
                )
                == "0"
            )
            now[0] = 300
            evaluate(controller, "window.releaseFrame()")

        monkeypatch.setattr(controller, "navigate_frame", hold_frame)

    def inspect(url, publication, **kwargs):
        assert evaluate(
            controller,
            """
            (() => { const v = document.querySelector('video');
                return v.paused && v.readyState >= 2 && getComputedStyle(v).opacity === '0'; })()
        """,
        )
        assert pixel(controller) == (0, 0, 0)
        seen.append(True)
        return publish(url, publication, **kwargs)

    monkeypatch.setattr(controller, "publish_frame", inspect)
    if late:
        state.failures = 7
    result = action(state, "next")
    assert seen and state.paused and state.static.exposure.since == 0
    if late:
        assert result == Outcome.UNAVAILABLE and state.planner.history == (previous,)
        assert state.static.saver
        assert evaluate(controller, "document.querySelector('video') === null")
    else:
        assert result == Outcome.OK and len(state.planner.history) == 2
        assert (
            evaluate(
                controller, "getComputedStyle(document.querySelector('video')).opacity"
            )
            == "1"
        )


def test_video_pause_without_a_first_valid_policy_retires_output(catalog, browser):
    _, surfaces, _ = browser
    db, policy, _ = video_composition(catalog, media="video")
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    exposure = state.static.exposure
    read_policy = exposure.read

    def unavailable():
        raise DatabaseError("settings unavailable")

    exposure.read = unavailable
    assert action(state, "next") == Outcome.OK
    held = state.current
    assert exposure.policy is None and state.state == "playing"
    assert action(state, "pause") == Outcome.OK
    assert state.paused and state.state == "degraded" and surfaces.active == "none"
    exposure.read = read_policy
    now[0] += 5
    state.execute(state.tick, lambda: False)
    assert state.state == "paused" and state.current is held
    assert state.planner.history == (held,) and exposure.since == 0


def test_clock_uses_offline_local_date_and_stays_inside_responsive_safe_regions(
    browser,
):
    controller, _, _ = browser
    controller.ensure_started()
    cdp(controller, "Network.enable", {})
    cdp(
        controller,
        "Network.emulateNetworkConditions",
        {
            "offline": True,
            "latency": 0,
            "downloadThroughput": 0,
            "uploadThroughput": 0,
        },
    )
    cdp(
        controller,
        "Page.addScriptToEvaluateOnNewDocument",
        {
            "source": """
        const LocalDate = Date;
        window.testTime = LocalDate.parse('2026-03-28T21:59:00Z');
        window.Date = class extends LocalDate { constructor() { super(window.testTime); } };
        window.setInterval = update => { window.refreshTestClock = update; };
    """
        },
    )
    cdp(controller, "Emulation.setLocaleOverride", {"locale": "el_GR"})
    controller.show_utility("Europe/Athens", cancelled=lambda: False)
    labels = "[document.querySelector('time').textContent, document.querySelector('#date').textContent]"
    assert evaluate(controller, labels) == ["23:59", "Saturday, 28 March 2026"]
    for utc, expected in (
        ("2026-03-28T22:00:00Z", ["00:00", "Sunday, 29 March 2026"]),
        ("2026-03-29T00:59:00Z", ["02:59", "Sunday, 29 March 2026"]),
        ("2026-03-29T01:00:00Z", ["04:00", "Sunday, 29 March 2026"]),
        ("2026-10-25T01:00:00Z", ["03:00", "Sunday, 25 October 2026"]),
    ):
        assert (
            evaluate(
                controller,
                f"window.testTime = Date.parse('{utc}'); refreshTestClock(); {labels}",
            )
            == expected
        )
    controller.update_utility("UTC", cancelled=lambda: False)
    assert evaluate(controller, labels) == ["01:00", "Sunday, 25 October 2026"]
    assert evaluate(
        controller,
        f"window.testTime = Date.parse('2026-09-30T20:08:00Z'); refreshTestClock(); {labels}",
    ) == ["20:08", "Wednesday, 30 September 2026"]
    for width, height in ((1920, 1080), (1280, 720), (240, 320), (3840, 2160)):
        cdp(
            controller,
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
        )
        wait_for(
            lambda: evaluate(
                controller,
                f"parseFloat(getComputedStyle(document.querySelector('time')).fontSize) === Math.ceil({min(width, height)}*.024*1.65)",
            )
        )
        if width == 1920:
            clock, date = evaluate(
                controller,
                "['time', '#date'].map(s => parseFloat(getComputedStyle(document.querySelector(s)).fontSize))",
            )
            assert clock >= 42 and date >= 25
        positions = evaluate(
            controller,
            """(() => {
            const group = document.querySelector('section');
            const motion = group.getAnimations()[0];
            motion.pause();
            return [0, 32000, 64000, 96000, 128000, 160000, 192000, 224000].map(t => {
                motion.currentTime = t;
                const r = group.getBoundingClientRect();
                return [r.left, r.top, r.right, r.bottom];
            });
        })()""",
        )
        assert all(
            width * 0.07 - 1 <= left < right <= width * 0.93 + 1
            and height * 0.07 - 1 <= top < bottom <= height * 0.93 + 1
            for left, top, right, bottom in positions
        )
        assert len({tuple(position) for position in positions}) == len(positions)
    assert pixel(controller, 0, 0) == (0, 0, 0)
    assert evaluate(controller, "performance.getEntriesByType('resource').length") == 0
