"""Append-only owner management decisions without changing original plans."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"


def upgrade():
    op.create_table(
        "management_amendments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("security_id", sa.String(36), sa.ForeignKey("securities.id"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("position_plans.id")),
        sa.Column("lifecycle_key", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("horizon", sa.Text(), nullable=False),
        sa.Column("stop", sa.Numeric(24, 8)),
        sa.Column("stop_basis", sa.String(20), nullable=False),
        sa.Column("exit_policy", sa.String(20), nullable=False),
        sa.Column("target", sa.Numeric(24, 8)),
        sa.Column("review_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("policy_exception", sa.Boolean(), nullable=False),
        sa.Column("observed_triggers", sa.JSON(), nullable=False),
        sa.CheckConstraint("decision IN ('RETAIN','EXIT_REVIEW','FOLLOW_FROZEN')"),
        sa.CheckConstraint("stop_basis IN ('PRICE','COMPLETED_CLOSE','NONE')"),
        sa.CheckConstraint("exit_policy IN ('REVIEW','FIXED_TARGET','FOLLOW_FROZEN')"),
        sa.CheckConstraint("stop IS NULL OR stop > 0"),
        sa.CheckConstraint("target IS NULL OR target > 0"),
    )
    op.create_index("ix_management_amendments_account_id", "management_amendments", ["account_id"])
    op.create_index("ix_management_amendments_security_id", "management_amendments", ["security_id"])
    op.execute("CREATE TRIGGER immutable_management_amendments BEFORE UPDATE OR DELETE ON management_amendments FOR EACH ROW EXECUTE FUNCTION immutable_record()")


def downgrade():
    raise RuntimeError("Restore a reviewed backup into a separate database; management history is immutable")
