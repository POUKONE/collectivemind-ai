"""missions, claims, resolutions"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("mission_id", sa.String(36)))
    op.create_index("ix_events_mission_id", "events", ["mission_id"])
    op.create_table(
        "missions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("call_sid", sa.String(64), sa.ForeignKey("calls.call_sid"), nullable=False),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("contract", sa.JSON(), nullable=False),
        sa.Column("plan", sa.JSON()),
        sa.Column("plan_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_missions_call_sid", "missions", ["call_sid"])
    op.create_index("ix_missions_status", "missions", ["status"])
    op.create_table(
        "claims",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("mission_id", sa.String(36), sa.ForeignKey("missions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject", sa.String(160), nullable=False),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.Column("unit", sa.String(16), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("human", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_claims_mission_id", "claims", ["mission_id"])
    op.create_table(
        "resolutions",
        sa.Column("mission_id", sa.String(36), sa.ForeignKey("missions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("subject", sa.String(160), primary_key=True),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.Column("decided_by", sa.String(64), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("resolutions")
    op.drop_table("claims")
    op.drop_table("missions")
    op.drop_index("ix_events_mission_id", "events")
    op.drop_column("events", "mission_id")
