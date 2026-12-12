"""Allow explicit HDMI signal sleep with directed CEC wake."""

import sqlalchemy as sa
from alembic import op

revision = "0014_signal_cec"
down_revision = "0013_override_revision"


def upgrade():
    with op.batch_alter_table("application_settings") as batch:
        batch.add_column(
            sa.Column(
                "compatibility_handoff",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )
        batch.create_check_constraint(
            "compatibility_handoff_bool",
            "typeof(compatibility_handoff) = 'integer' AND compatibility_handoff IN (0, 1)",
        )
        batch.drop_constraint("display_power_backend_choice", type_="check")
        batch.alter_column("display_power_backend", type_=sa.String(10))
        batch.create_check_constraint(
            "display_power_backend_choice",
            "display_power_backend IN ('auto', 'cec', 'ddc', 'signal', 'signal_cec')",
        )


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
