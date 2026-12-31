"""Authenticated Display in Chrome with controlled local cache replies."""

from urllib.parse import urlsplit

import pytest
from test_weather import CONFIG, PLACE, observation

from postcardscene import saver
from postcardscene.connections import records

pytest.importorskip("playwright.sync_api")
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


def test_independent_observations(page, display):
    # Simulate delivery even after abort, so generation checks matter.
    page.evaluate(
        """([athens, weather]) => {
        let round = 0;
        window.fetch = async (_, {body}) => {
            if (body.get("binding") === athens) {
                round++;
                if (round === 4) throw new TypeError("Failed to fetch");
                if (round > 1) await new Promise(resolve => setTimeout(resolve,1300));
            } else if (round === 2) return Response.json({reason:"auth"});
            return Response.json({weather, fresh:60, remaining:90});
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
    page.clock.run_for(1100)
    assert "overdue" in page.inner_text("#observation-0")
    assert cards.count() == 1 and cards.get_attribute("aria-label").startswith(
        "Berlin, DE"
    )
    page.clock.run_for(1100)
    assert "cache check failed" in page.inner_text("#observation-0")
    page.clock.run_for(1000)
    page.evaluate("document.querySelector('#rows button:nth-of-type(2)').click()")
    page.clock.run_for(950)
    assert cards.count() == 1 and "Fresh" in page.inner_text("#observation-0")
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
