"""Authenticated Display in Chrome with controlled local cache replies."""

import json
from urllib.parse import urlsplit

import pytest
from flask import Response, request
from test_weather import CONFIG, PLACE, observation

from postcardscene import saver
from postcardscene.connections import records

browser = pytest.importorskip("playwright.sync_api")
pytest_plugins = ["test_photo_recovery"]


@pytest.fixture
def display(page, journey):
    client, _, db, *_ = journey
    client.application.config["WEB_BIND_PORT"] = urlsplit(page.url).port
    rows = []
    with db.transaction(write=True) as session:
        for i, (name, code) in enumerate([("Athens", "GR"), ("Berlin", "DE")]):
            place = PLACE | dict(name=name, country_code=code, id=i + 1)
            saved = records.prepare(None, name, True, CONFIG | dict(place=place), b"")
            records.save(session, None, saved)
            rows.append(
                dict(
                    kind="weather",
                    binding=saved.instance + saved.revision,
                    options=dict(
                        units="C", place=False, icon=True, today=True, humidity=False
                    ),
                )
            )
        saver.replace(session, saver.snapshot(session)["revision"], rows)
    page.clock.install(time=1800000000)
    page.goto("/display")
    page.clock.pause_at(1800000010)
    return rows[0]["binding"]


def test_interrupted_sample_body(page, display, journey, monkeypatch):
    attempts = iter(["short", "ok", "invalid", "ok"])

    def sample():
        keys = request.form["bindings"].split()
        assert len(keys) == 2 and keys[0] == display
        body = json.dumps(
            dict(
                packets={
                    key: dict(weather=observation(), fresh=60, remaining=90)
                    for key in keys
                }
            )
        ).encode()
        attempt = next(attempts)
        if attempt == "short":
            response = Response(iter([body[:55]]), mimetype="application/json")
            response.content_length = len(body)
            return response
        return Response(
            b"{" if attempt == "invalid" else body, mimetype="application/json"
        )

    monkeypatch.setitem(
        journey[0].application.view_functions, "connections.command", sample
    )
    cards = page.locator("#motion canvas")
    with page.expect_event("requestfailed") as failure:
        page.evaluate("document.querySelector('#preview').click()")
    assert "ERR_CONTENT_LENGTH_MISMATCH" in failure.value.failure
    for attempt in range(2):
        if attempt:
            page.clock.run_for(1000)
        browser.expect(page.locator("#observation-0")).to_contain_text(
            "cache check failed"
        )
        assert page.is_visible("#projection") and page.is_enabled("#save-saver")
        assert cards.count() == 0
        page.clock.run_for(1000)
        browser.expect(cards).to_have_count(2)
        label = cards.first.get_attribute("aria-label")
        assert label.startswith("Athens, GR")
        assert (
            "Forecast · open-meteo.com · creativecommons.org/licenses/by/4.0/" in label
        )
        assert (
            "adapted · Place · open-meteo.com / GeoNames · geonames.org/export/"
            in label
        )


def test_independent_observations(page, display):
    # Simulate delivery even after abort, so generation checks matter.
    page.evaluate(
        """([athens, weather]) => {
        let round = 0;
        window.fetch = async (_, {body}) => {
            const berlin=body.get("bindings").split(" ").find(k=>k!==athens);
            const ok={weather,fresh:60,remaining:90};
            round++;
            if(round===4) throw new TypeError("Failed to fetch");
            if(round===3) await new Promise(resolve=>setTimeout(resolve,1300));
            return Response.json({packets:{[athens]:ok,[berlin]:round===2?{reason:"auth"}:ok}});
        };
        document.querySelector('#preview').click();
    }""",
        [display, observation()],
    )
    cards = page.locator("#motion canvas")
    assert cards.count() == 2
    page.clock.run_for(1250)
    assert "access refused" in page.inner_text("#observation-1")
    assert cards.count() == 1 and cards.get_attribute("aria-label").startswith(
        "Athens, GR"
    )
    page.clock.run_for(2100)
    assert cards.count() == 0
    assert "cache check failed" in page.inner_text("#observation-0")
    page.clock.run_for(1000)
    page.evaluate("document.querySelector('#rows button:nth-of-type(2)').click()")
    page.clock.run_for(950)
    assert cards.count() == 2 and "Fresh" in page.inner_text("#observation-0")
    page.evaluate("document.querySelector('#close-preview').click()")
    page.clock.run_for(1500)
    assert not cards.count()


@pytest.mark.parametrize("expired", [False, True])
def test_error_focus(page, display, journey, expired):
    assert page.evaluate("document.activeElement.id") != "saver-status"
    if expired:
        page.context.clear_cookies()
    else:
        with journey[2].transaction(write=True) as db:
            saver.replace(db, saver.snapshot(db)["revision"], [])
    page.evaluate("document.querySelector('#preview').click()")
    message = page.locator("#saver-status[role=alert]:focus").inner_text()
    assert "reload" in message.lower()
    assert page.is_hidden("#projection")
    assert page.is_disabled("#save-saver")


def test_save_confirmation(page, display):
    page.clock.resume()
    icon = page.locator("#rows").get_by_label("Icon").first
    confirm = page.locator("#saver-form [name=confirm]")
    icon.press("Space")
    confirm.press("Space")
    with page.expect_navigation():
        page.press("#save-saver", "Enter")
    status = page.locator("#saver-status[role=status]")
    browser.expect(status).to_be_focused()
    browser.expect(status).to_be_in_viewport(ratio=1)
    assert "Output has not been verified" in status.inner_text()
    assert page.get_by_text("Screensaver saved.", exact=False).count() == 1
    assert not icon.is_checked() and not confirm.is_checked()
    confirm.press("Space")
    icon.press("Space")
    assert not confirm.is_checked() and not page.inner_text("#saver-status")
    with page.expect_navigation():
        page.press("#cancel-saver", "Enter")
    assert not icon.is_checked() and not page.inner_text("#saver-status")


def test_weather_only_fallback(page, display):
    assert "If no configured component can display" in page.inner_text("#saver-form")
    page.evaluate(
        """([athens, weather]) => {
            let expired = true;
            window.fetch = async (_, {body}) => {
                const berlin=body.get("bindings").split(" ").find(k=>k!==athens);
                const a=expired?{success:1}:{weather,fresh:60,remaining:90};
                expired=false;
                return Response.json({packets:{[athens]:a,[berlin]:{reason:"auth"}}});
            };
            document.querySelector('#preview').click();
        }""",
        [display, observation()],
    )
    assert "expired" in page.inner_text("#observation-0")
    assert "access refused" in page.inner_text("#observation-1")
    note = page.inner_text("#omissions")
    assert "Row" not in note and note.count("Clock and Date") == 1
    page.clock.run_for(1000)
    assert page.locator("#motion canvas").count() == 1
    assert "Clock and Date" not in page.inner_text("#omissions")
