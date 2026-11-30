"""Multi-account portfolio workspace, without rewriting any financial records."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in ("accounts", "ledger"):
        for constraint in inspector.get_check_constraints(table):
            sql = constraint["sqltext"]
            if "currency" in sql or (
                table == "ledger"
                and "kind" in sql
                and "BUY" in sql
                and "DIVIDEND" in sql
            ):
                op.drop_constraint(constraint["name"], table, type_="check")
    for name, default in [
        ("account_type", "INVESTMENT"),
        ("broker", ""),
        ("strategy_profile", "CORE_ACTIVE"),
    ]:
        op.add_column(
            "accounts",
            sa.Column(name, sa.String(), nullable=False, server_default=default),
        )
    op.add_column(
        "accounts",
        sa.Column(
            "fractional_shares", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "accounts",
        sa.Column(
            "execution_fee_rate",
            sa.Numeric(24, 8),
            nullable=False,
            server_default="0.003",
        ),
    )
    op.create_check_constraint(
        "account_currency_supported", "accounts", "currency IN ('CAD','USD')"
    )
    op.execute(
        "UPDATE accounts SET account_type='TFSA',broker='Wealthsimple' WHERE name='Wealthsimple TFSA'"
    )
    op.add_column(
        "securities",
        sa.Column("asset_class", sa.String(), nullable=False, server_default="STOCK"),
    )
    op.execute("UPDATE securities SET asset_class='ETF' WHERE kind='ETF'")
    # Securities metadata is mutable. Financial transactions and frozen plans remain untouched.
    op.execute(
        "UPDATE securities SET watch=false WHERE symbol NOT IN ('SHOP.TO','AEM.TO','SU.TO','FTG.TO','MATR.TO','SOIL.TO','TOT.TO','PD.TO','CEU.TO','DSG.TO')"
    )
    for name in ("execution_price", "fx_rate", "settlement_amount"):
        op.add_column("ledger", sa.Column(name, sa.Numeric(24, 8)))
    op.add_column("ledger", sa.Column("execution_currency", sa.String(3)))
    for constraint in inspector.get_unique_constraints("ledger"):
        if constraint["column_names"] == ["reference"]:
            op.drop_constraint(constraint["name"], "ledger", type_="unique")
    op.create_unique_constraint(
        "ledger_account_reference_unique", "ledger", ["account_id", "reference"]
    )
    op.create_check_constraint(
        "ledger_currency_supported", "ledger", "currency IN ('CAD','USD')"
    )
    op.create_check_constraint(
        "ledger_kind_supported",
        "ledger",
        "kind IN ('BUY','SELL','DIVIDEND','DEPOSIT','WITHDRAWAL','FEE','SPLIT','TRANSFER_IN','TRANSFER_OUT')",
    )
    for table in ("issues", "import_batches", "audit_events"):
        op.add_column(
            table, sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"))
        )
    op.execute(
        "UPDATE issues SET account_id=(SELECT id FROM accounts ORDER BY created_at LIMIT 1)"
    )
    op.add_column("api_usage", sa.Column("reasoning_tokens", sa.Integer()))
    op.add_column("snapshots", sa.Column("valuation_at", sa.DateTime(timezone=True)))

    # New tables have no historical rows. Freeze their definitions in this revision.
    def columns():
        return [
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        ]

    op.create_table(
        "account_statements",
        *columns(),
        sa.Column(
            "account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cash", sa.Numeric(24, 8)),
        sa.Column("reported_equity", sa.Numeric(24, 8)),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("orders_verified", sa.Boolean(), nullable=False),
        sa.Column("history_gap", sa.Boolean(), nullable=False),
        sa.Column("content_hash", sa.String(), nullable=False, unique=True),
        sa.UniqueConstraint("account_id", "as_of"),
    )
    op.create_table(
        "statement_positions",
        *columns(),
        sa.Column(
            "statement_id",
            sa.String(36),
            sa.ForeignKey("account_statements.id"),
            nullable=False,
        ),
        sa.Column(
            "security_id", sa.String(36), sa.ForeignKey("securities.id"), nullable=False
        ),
        sa.Column("quantity", sa.Numeric(24, 8), nullable=False),
        sa.Column("average_cost", sa.Numeric(24, 8)),
        sa.UniqueConstraint("statement_id", "security_id"),
        sa.CheckConstraint("quantity > 0"),
    )
    op.create_table(
        "quotes",
        *columns(),
        sa.Column(
            "security_id",
            sa.String(36),
            sa.ForeignKey("securities.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("price", sa.Numeric(24, 8), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_url", sa.String(), nullable=False),
        sa.CheckConstraint("price > 0"),
    )
    op.create_table(
        "fx_rates",
        *columns(),
        sa.Column("base", sa.String(3), nullable=False),
        sa.Column("quote", sa.String(3), nullable=False),
        sa.Column("rate", sa.Numeric(24, 8), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_url", sa.String(), nullable=False),
        sa.UniqueConstraint("base", "quote"),
        sa.CheckConstraint("rate > 0"),
    )
    op.create_table(
        "advisor_runs",
        *columns(),
        sa.Column(
            "job_id",
            sa.String(36),
            sa.ForeignKey("jobs.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "strategy_id",
            sa.String(36),
            sa.ForeignKey("strategy_versions.id"),
            nullable=False,
        ),
        sa.Column("context_hash", sa.String(), nullable=False, unique=True),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("reasoning_effort", sa.String(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("response_id", sa.String(), nullable=False),
    )
    op.add_column(
        "recommendations",
        sa.Column("run_id", sa.String(36), sa.ForeignKey("advisor_runs.id")),
    )
    op.create_index("ix_recommendations_run_id", "recommendations", ["run_id"])
    op.add_column(
        "fills",
        sa.Column(
            "recommendation_id", sa.String(36), sa.ForeignKey("recommendations.id")
        ),
    )
    for table in ("account_statements", "statement_positions", "advisor_runs"):
        op.execute(
            f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION immutable_record()"
        )


def downgrade():
    raise RuntimeError(
        "Restore a reviewed backup into a separate database; do not discard account history"
    )
