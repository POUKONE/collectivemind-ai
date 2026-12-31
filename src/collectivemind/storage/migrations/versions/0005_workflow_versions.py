"""workflow_versions"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_versions",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("mission_id", sa.String(36), sa.ForeignKey("missions.id"), nullable=False, unique=True),
        sa.Column("workflow_type", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("definition", sa.JSON(none_as_null=True)),
        sa.Column("content_hash", sa.String(64)),
        sa.Column("tests", sa.JSON(), nullable=False),
        sa.Column("decided_by", sa.String(64)),
        sa.Column("call_sid", sa.String(64)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workflow_type", "version"),
    )


def downgrade() -> None:
    op.drop_table("workflow_versions")
