"""Keep existing singleton and all unrelated state in place."""

from alembic import op

revision = "0017_video_budget"
down_revision = "0016_photo_drafts"


def upgrade():
    op.execute(
        "ALTER TABLE application_settings ADD COLUMN video_budget INTEGER NOT NULL DEFAULT 128 CHECK(typeof(video_budget) = 'integer' AND video_budget IN (64, 128, 256, 512))"
    )


def downgrade():
    op.drop_column("application_settings", "video_budget")
