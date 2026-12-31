"""Integration checks for moving utility output."""

from test_canvas_video_browser import browser as browser
from test_static_canvas import action, machine_at, repeated_pair

from postcardscene import domain as d
from postcardscene.settings import select_sequence


def test_change_running_selection_to_unavailable(catalog, browser):
    controller, surfaces, _ = browser
    db, policy = repeated_pair(catalog)
    now = [0]
    state = machine_at(db, policy, surfaces, now)
    action(state, "next")
    assert state.content
    with db.transaction(write=True) as session:
        widget = d.create_widget(
            session,
            name="Missing",
            kind="image",
            configuration={},
            enabled=False,
            source_id=catalog[1],
        )
        scene = d.create_scene(
            session, name="Missing", layout="single", placements=[("main", widget.id)]
        )
        seq = d.create_sequence(
            session, name="Missing", mode="ordered", memberships=[(scene.id, None)]
        )
        select_sequence(session, seq.id)
    now[0] += state.remaining + 1
    state.execute(state.tick, lambda: False)
    assert state.static.saver
