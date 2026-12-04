"""Cooldown ownership with the real planner and a deterministic playback clock."""

from types import SimpleNamespace

import pytest

from postcardscene import domain as d
from postcardscene.display_planner import DisplayPlanner
from postcardscene.playback_configuration import resolve_active_sequence
from postcardscene.runtime.playback_state import PlaybackState
from postcardscene.runtime.presentation import (
    ContentSnapshot,
    Outcome,
    PresentationError,
    PresentedStep,
)
from postcardscene.settings import set_active_sequence


def create_sequences(db):
    with db.transaction(write=True) as session:
        source = d.create_source(
            session,
            name="Web",
            kind="web_url",
            configuration={"url": "https://example.test"},
        )
        widget = d.create_widget(
            session, name="Web", kind="web_view", source_id=source.id, configuration={}
        )
        scene = d.create_scene(
            session, name="Web", layout="single", placements=[("main", widget.id)]
        )
        original = d.create_sequence(
            session, name="Original", mode="ordered", memberships=[(scene.id, None)] * 9
        ).id
        replacement = d.create_sequence(
            session, name="Replacement", mode="ordered", memberships=[(scene.id, None)]
        ).id
    set_active_sequence(db, original)
    return original, replacement


@pytest.mark.parametrize(
    "change",
    ["idle", "disable", "replace", "exhaust", "replace_active", "replace_exhausted"],
)
def test_previous_backoff_distinguishes_fresh_epoch_from_exhaustion(catalog, change):
    db, *_ = catalog
    original, replacement = create_sequences(db)
    planner = DisplayPlanner(db)
    now, shown, statuses = 0.0, [], []
    unavailable = False

    def show(step, **kwargs):
        shown.append(step)
        if unavailable:
            raise PresentationError(Outcome.UNAVAILABLE)
        return PresentedStep(
            ContentSnapshot(),
            resolve_active_sequence(db, membership_id=step.membership_id),
        )

    presenter = SimpleNamespace(show=show, clear=lambda **kw: None, stop=lambda: None)
    state = PlaybackState(
        planner, planner.configuration, presenter, lambda: now, statuses.append
    )

    def command(name, value=None):
        return state.execute(
            lambda cancel: state.command(name, value, cancel), lambda: False
        )

    def tick():
        return state.execute(state.tick, lambda: False)

    for _ in range(9):
        assert command("next") == Outcome.OK
    unavailable = True
    assert command("previous") == Outcome.UNAVAILABLE
    assert shown[9:] == shown[7::-1] and tick() == 5

    if change == "replace_exhausted":
        now = 5.0
        assert tick() == 0 and tick() == 5
    if change.startswith("replace_"):
        now += 1
        assert command("previous") == Outcome.UNAVAILABLE
        assert tick() == 4 and len(shown) == 17
    if change.startswith("replace"):
        set_active_sequence(db, replacement)
    elif change == "idle":
        set_active_sequence(db, None)
    elif change == "disable":
        with db.transaction(write=True) as session:
            d.get_sequence(session, original).enabled = False
    else:
        command("set_output_suppressed", True)
        assert tick() is None
        command("set_output_suppressed", False)
        assert tick() == 5

    unavailable = False
    if change.startswith("replace_"):
        # A transport read observes B while the old deadline is still in the future.
        assert command("previous") == Outcome.UNAVAILABLE
        assert planner.history == ()
    else:
        now = 5.0
        assert tick() == 0
    if change in {"idle", "disable"}:
        assert tick() == 0
        assert statuses[-1].state == ("idle" if change == "idle" else "degraded")
        assert planner.history == () and tick() == 5
        with db.transaction(write=True) as session:
            d.get_sequence(session, original).enabled = True
        set_active_sequence(db, original)
        now = 10.0
    elif change == "exhaust":
        assert statuses[-1].state != "playing" and tick() == 5
        now = 10.0
    assert tick() == 0 and statuses[-1].state == "playing"
    assert shown[-1].sequence_id == (
        replacement if change.startswith("replace") else original
    )
    if change != "exhaust":
        assert planner.history == (shown[-1],)
