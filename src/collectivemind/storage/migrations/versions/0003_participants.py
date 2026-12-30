"""invites, participants"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invites",
        sa.Column("code", sa.String(6), primary_key=True),
        sa.Column("mission_id", sa.String(36), sa.ForeignKey("missions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(64), nullable=False),
    )
    op.create_index("ix_invites_mission_id", "invites", ["mission_id"])
    op.create_table(
        "participants",
        sa.Column("call_sid", sa.String(64), sa.ForeignKey("calls.call_sid"), primary_key=True),
        sa.Column("mission_id", sa.String(36), sa.ForeignKey("missions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(64), nullable=False),
        sa.Column("consent", sa.Boolean(), nullable=False),
        sa.Column("changed_turn", sa.Integer(), nullable=False),
    )
    op.create_index("ix_participants_mission_id", "participants", ["mission_id"])


def downgrade() -> None:
    op.drop_table("participants")
    op.drop_table("invites")
