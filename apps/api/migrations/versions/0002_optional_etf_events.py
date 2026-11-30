"""Do not fabricate an earnings event for a broad-market growth ETF."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.alter_column("evidence_checks", "next_event", nullable=True)


def downgrade():
    raise RuntimeError(
        "Financial application downgrades require a reviewed backup restore"
    )
