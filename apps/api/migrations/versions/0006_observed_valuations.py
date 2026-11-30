"""Retain actual observed crypto valuations separately from historical closes."""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"


def upgrade():
    op.create_table(
        "account_valuations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("valuation_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("session", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(24, 8)),
        sa.Column("cash", sa.Numeric(24, 8)),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("blocking_reasons", sa.JSON(), nullable=False),
        sa.Column("context_hash", sa.String(64), nullable=False, unique=True),
        sa.CheckConstraint("value IS NULL OR value >= 0"),
    )
    op.create_index("ix_account_valuations_account_id", "account_valuations", ["account_id"])
    op.execute("CREATE TRIGGER immutable_account_valuations BEFORE UPDATE OR DELETE ON account_valuations FOR EACH ROW EXECUTE FUNCTION immutable_record()")


def downgrade():
    raise RuntimeError("Restore a reviewed backup instead of discarding observed valuation evidence.")
