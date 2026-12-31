"""known callers and typed codes"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "known_callers",
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("role", sa.String(64), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("calls", sa.Column("known_as", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("participants", sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("participants", "verified")
    op.drop_column("calls", "known_as")
    op.drop_table("known_callers")
