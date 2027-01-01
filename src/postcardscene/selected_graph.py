"""Protect the active rich graph across Advanced and connection writes."""

from sqlalchemy import select


def guard_dependency(session, model, identity):
    from postcardscene.domain import (
        PhotoAuthorityError,
        Scene,
        ScenePlacement,
        SequenceMembership,
        Source,
        Widget,
        references,
        rich_sequence,
    )
    from postcardscene.settings import read_playback_settings

    selected = read_playback_settings(session).active_sequence_id
    query = select(Scene.id).join(ScenePlacement).join(Widget)
    if model is Widget:
        query = query.where(Widget.id == identity)
        if session.scalar(query.where(Scene.execution != "legacy").limit(1)):
            raise PhotoAuthorityError("Edit a rich copy in Presentations.")
    elif model is Source:
        from postcardscene.connections.records import Component

        if session.scalar(
            select(Component.source_id).where(Component.source_id == identity)
        ):
            raise PhotoAuthorityError(
                "Detach the Source from the screensaver in Display first."
            )
        query = query.where(references(identity))
    else:
        query = query.where(Scene.id == identity)
    if (
        selected
        and rich_sequence(session, selected)
        and session.scalar(
            query.join(SequenceMembership, SequenceMembership.scene_id == Scene.id)
            .where(SequenceMembership.sequence_id == selected)
            .limit(1)
        )
    ):
        raise PhotoAuthorityError(
            "Switch away from the selected rich show or use a copy with a separate Source."
        )
