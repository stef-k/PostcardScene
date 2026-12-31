"""Move the utility presentation to an ordered list."""

import re
import secrets

import sqlalchemy as sa
from alembic import op

revision = "0023_saver"
down_revision = "0022_immich"


def upgrade():
    db = op.get_bind()
    old = db.exec_driver_sql(
        "SELECT id, revision, source_id, units FROM utility_weather"
    ).one()
    if (
        old.id != 1
        or old.units not in ("C", "F")
        or not re.fullmatch("[0-9a-f]{32}", old.revision)
    ):
        raise ValueError("Invalid utility settings")
    rows = [
        dict(position=i, kind=k, source_id=None, instance=None, options={})
        for i, k in enumerate(("clock", "date"))
    ]
    if old.source_id is not None:
        instance = db.exec_driver_sql(
            "SELECT instance FROM source JOIN provider_connection ON source_id=source.id WHERE source.id=? AND kind='weather'",
            (old.source_id,),
        ).scalar_one()
        if not re.fullmatch("[0-9a-f]{64}", instance):
            raise ValueError("Invalid Weather instance")
        rows.append(
            dict(
                position=2,
                kind="weather",
                source_id=old.source_id,
                instance=instance,
                options=dict(
                    units=old.units, place=True, icon=True, today=True, humidity=False
                ),
            )
        )
    settings = op.create_table(
        "utility_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("revision", sa.String(32), nullable=False),
        sa.CheckConstraint("id=1", name="singleton"),
    )
    components = op.create_table(
        "utility_component",
        sa.Column("position", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column(
            "source_id",
            sa.Integer,
            sa.ForeignKey("source.id", ondelete="RESTRICT"),
            unique=True,
        ),
        sa.Column("instance", sa.String(64), unique=True),
        sa.Column("options", sa.JSON, nullable=False),
        sa.CheckConstraint("position BETWEEN 0 AND 3", name="position"),
        sa.CheckConstraint(
            "(kind IN ('clock','date') AND source_id IS NULL AND instance IS NULL) OR (kind='weather' AND source_id IS NOT NULL AND instance IS NOT NULL)",
            name="binding",
        ),
    )
    op.bulk_insert(settings, [dict(id=1, revision=secrets.token_hex(16))])
    op.bulk_insert(components, rows)
    op.drop_table("utility_weather")


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
