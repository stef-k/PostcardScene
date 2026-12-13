"""Recovery of the last ready web page after confirmed browser exit."""

import pytest
from test_scene_presenter import rendering as rendering
from test_static_canvas import action, machine_at
from test_static_playback import targets, web_sequence

from postcardscene import domain
from postcardscene.graphics.chromium import ChromiumError, Failure
from postcardscene.persistence import DatabaseError
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import set_display_power_settings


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


@pytest.mark.parametrize(
    "edit", ["change_url", "disable", "replace_source", "read_failure"]
)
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
    transaction = db.transaction
    reads = 0
    edit_at = None

    def change_source(session):
        if edit == "replace_source":
            replacement = domain.create_source(
                session, name="Replacement", kind="web_url", configuration={"url": url}
            )
            domain.get_widget(session, held.widget_id).source_id = replacement.id
            return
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

    def before_snapshot(**kwargs):
        nonlocal reads
        if rendering.web.url == url and state.content is None:
            reads += 1
            if reads == edit_at:
                if edit == "read_failure":
                    raise DatabaseError("failed recovery read")
                with transaction(write=True) as session:
                    change_source(session)
        return transaction(**kwargs)

    def recover(at):
        rendering.web.dead = True
        now[0] = at
        state.execute(state.check_static_owner, lambda: False)
        state.execute(state.tick, lambda: False)

    # Locate the last post-navigation read on a healthy recovery. Repeat
    # with the edit committed immediately before that same snapshot opens.
    monkeypatch.setattr(db, "transaction", before_snapshot)
    recover(5)
    assert state.content.active and rendering.web.url == url
    assert state.current is held and state.planner.history == (held,)
    assert state.static.exposure.deadline == deadline
    edit_at, reads = reads, 0
    recover(10)
    web_calls = [
        call for context, call in rendering.calls if context == rendering.web.context
    ]
    assert web_calls[-2:] == [url, "stop"]
    assert rendering.web.url is None and state.content is None
    assert state.static.saver and state.retry_at == 15
    assert state.current is held and state.planner.history == (held,)
    assert (
        state.static.exposure.since == 0 and state.static.exposure.deadline == deadline
    )
    assert edit_at == 1
    now[0] = 14.99
    state.execute(state.tick, lambda: False)
    assert targets(rendering) == [url] * 3
