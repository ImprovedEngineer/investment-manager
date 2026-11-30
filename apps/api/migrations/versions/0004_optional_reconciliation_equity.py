"""A current balance check need not repeat a historical broker equity total."""

from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"


def upgrade():
    op.alter_column("reconciliations", "reported_equity", existing_type=sa.Numeric(24, 8), nullable=True)


def downgrade():
    # Historical confirmations with no asserted broker total must not be invented.
    raise RuntimeError("Restore a backup to downgrade optional equity confirmations safely.")
