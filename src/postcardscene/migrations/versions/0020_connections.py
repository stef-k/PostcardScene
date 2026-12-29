"""One revocable binding per provider Source."""

import sqlalchemy as sa
from alembic import op

revision = "0020_connections"
down_revision = "0019_rich_scenes"


def upgrade():
    op.create_table(
        "provider_connection",
        sa.Column(
            "source_id",
            sa.Integer,
            sa.ForeignKey("source.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("revision", sa.String(32), nullable=False),
        sa.Column("approved", sa.JSON, nullable=False),
        sa.Column("review", sa.Boolean, nullable=False),
        sa.Column("version", sa.Integer),
        sa.Column("nonce", sa.LargeBinary),
        sa.Column("ciphertext", sa.LargeBinary),
        sa.CheckConstraint(
            "length(revision)=32 AND revision NOT GLOB '*[^0-9a-f]*'", name="revision"
        ),
        sa.CheckConstraint(
            """(version IS NULL AND nonce IS NULL AND ciphertext IS NULL)
        OR (version IS 1 AND typeof(nonce)='blob' AND length(nonce)=12
        AND typeof(ciphertext)='blob' AND length(ciphertext) BETWEEN 17 AND 528)""",
            name="envelope",
        ),
    )


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
