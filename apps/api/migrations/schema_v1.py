from datetime import datetime, date
from decimal import Decimal
from uuid import uuid4
from sqlalchemy import (
    String,
    Text,
    ForeignKey,
    Numeric,
    DateTime,
    Date,
    JSON,
    Boolean,
    Integer,
    UniqueConstraint,
    CheckConstraint,
    Index,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from datetime import timezone


def now():
    return datetime.now(timezone.utc)


from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


Money = Numeric(24, 8)


class Record:
    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Account(Record, Base):
    __tablename__ = "accounts"
    name: Mapped[str] = mapped_column(default="Wealthsimple TFSA")
    currency: Mapped[str] = mapped_column(String(3), default="CAD")
    history_complete: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (CheckConstraint("currency = 'CAD'"),)


class Security(Record, Base):
    __tablename__ = "securities"
    symbol: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(default="Unverified security")
    currency: Mapped[str] = mapped_column(String(3), default="CAD")
    exchange: Mapped[str] = mapped_column(default="XTSE")
    sector: Mapped[str] = mapped_column(default="Unknown")
    kind: Mapped[str] = mapped_column(default="UNKNOWN")
    verified: Mapped[bool] = mapped_column(default=False)
    watch: Mapped[bool] = mapped_column(default=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Baseline(Record, Base):
    __tablename__ = "baselines"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), unique=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cash: Mapped[Decimal | None] = mapped_column(Money)
    reported_equity: Mapped[Decimal | None] = mapped_column(Money)
    source: Mapped[str] = mapped_column(Text)


class OpeningPosition(Record, Base):
    __tablename__ = "opening_positions"
    baseline_id: Mapped[str] = mapped_column(ForeignKey("baselines.id"))
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"))
    quantity: Mapped[Decimal] = mapped_column(Money)
    average_cost: Mapped[Decimal | None] = mapped_column(Money)
    __table_args__ = (
        UniqueConstraint("baseline_id", "security_id"),
        CheckConstraint("quantity > 0"),
        CheckConstraint("average_cost IS NULL OR average_cost >= 0"),
    )


class Ledger(Record, Base):
    __tablename__ = "ledger"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    security_id: Mapped[str | None] = mapped_column(ForeignKey("securities.id"))
    kind: Mapped[str] = mapped_column(String(20))
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    quantity: Mapped[Decimal] = mapped_column(Money, default=0)
    price: Mapped[Decimal] = mapped_column(Money, default=0)
    amount: Mapped[Decimal] = mapped_column(Money, default=0)
    fee: Mapped[Decimal] = mapped_column(Money, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="CAD")
    source: Mapped[str] = mapped_column(default="manual confirmed")
    reference: Mapped[str | None] = mapped_column(String(150), unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(150), unique=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    note: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (
        CheckConstraint(
            "kind IN ('BUY','SELL','DIVIDEND','DEPOSIT','WITHDRAWAL','FEE','SPLIT')"
        ),
        CheckConstraint("currency = 'CAD'"),
        CheckConstraint("quantity >= 0 AND price >= 0 AND amount >= 0 AND fee >= 0"),
        CheckConstraint(
            "kind NOT IN ('BUY','SELL') OR (security_id IS NOT NULL AND quantity > 0 AND price > 0)"
        ),
    )


class Correction(Record, Base):
    __tablename__ = "corrections"
    ledger_id: Mapped[str] = mapped_column(ForeignKey("ledger.id"), unique=True)
    reason: Mapped[str] = mapped_column(Text)


class PositionPlan(Record, Base):
    __tablename__ = "position_plans"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"))
    trade_ref: Mapped[str] = mapped_column(unique=True)
    frozen_terms: Mapped[dict] = mapped_column(JSON)
    stop: Mapped[Decimal | None] = mapped_column(Money)
    override: Mapped[bool] = mapped_column(default=False)


class Reconciliation(Record, Base):
    __tablename__ = "reconciliations"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reported_cash: Mapped[Decimal] = mapped_column(Money)
    reported_equity: Mapped[Decimal] = mapped_column(Money)
    positions_match: Mapped[bool]
    orders_verified: Mapped[bool]
    note: Mapped[str] = mapped_column(Text)


class Issue(Record, Base):
    __tablename__ = "issues"
    code: Mapped[str] = mapped_column(unique=True)
    description: Mapped[str] = mapped_column(Text)
    blocking: Mapped[bool] = mapped_column(default=True)
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportBatch(Record, Base):
    __tablename__ = "import_batches"
    content_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str]
    status: Mapped[str] = mapped_column(default="PREVIEW")
    mapping: Mapped[dict] = mapped_column(JSON, default=dict)
    report: Mapped[dict] = mapped_column(JSON)


class LegacyRecord(Record, Base):
    __tablename__ = "legacy_records"
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id"))
    section: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON)


class Bar(Record, Base):
    __tablename__ = "bars"
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"), index=True)
    session: Mapped[date] = mapped_column(Date)
    open: Mapped[Decimal] = mapped_column(Money)
    high: Mapped[Decimal] = mapped_column(Money)
    low: Mapped[Decimal] = mapped_column(Money)
    close: Mapped[Decimal] = mapped_column(Money)
    adjusted_close: Mapped[Decimal] = mapped_column(Money)
    volume: Mapped[Decimal] = mapped_column(Money)
    source: Mapped[str] = mapped_column(default="Yahoo Finance / yfinance")
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        UniqueConstraint("security_id", "session"),
        CheckConstraint(
            "low > 0 AND high >= low AND close >= low AND close <= high AND open >= low AND open <= high AND adjusted_close > 0 AND volume >= 0"
        ),
    )


class CorporateAction(Record, Base):
    __tablename__ = "corporate_actions"
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"))
    session: Mapped[date] = mapped_column(Date)
    kind: Mapped[str]
    value: Mapped[Decimal] = mapped_column(Money)
    source_url: Mapped[str]
    __table_args__ = (UniqueConstraint("security_id", "session", "kind"),)


class Observation(Record, Base):
    __tablename__ = "observations"
    security_id: Mapped[str | None] = mapped_column(
        ForeignKey("securities.id"), index=True
    )
    kind: Mapped[str]
    source_url: Mapped[str]
    published_at: Mapped[str | None]
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    data: Mapped[dict] = mapped_column(JSON)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)


class EvidenceCheck(Record, Base):
    __tablename__ = "evidence_checks"
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"))
    session: Mapped[date] = mapped_column(Date)
    independent_close: Mapped[Decimal] = mapped_column(Money)
    source_url: Mapped[str]
    news_reviewed: Mapped[bool]
    next_event: Mapped[date] = mapped_column(Date)
    spread_pct: Mapped[Decimal] = mapped_column(Money)
    note: Mapped[str] = mapped_column(Text)


class ScreenResult(Record, Base):
    __tablename__ = "screen_results"
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"))
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"))
    status: Mapped[str]
    score: Mapped[Decimal | None] = mapped_column(Money)
    data: Mapped[dict] = mapped_column(JSON)


class StrategyVersion(Record, Base):
    __tablename__ = "strategy_versions"
    content_hash: Mapped[str] = mapped_column(String(64), unique=True)
    source_text: Mapped[str] = mapped_column(Text)
    parameters: Mapped[dict] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text)


class ResearchReport(Record, Base):
    __tablename__ = "research_reports"
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"))
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"))
    context_hash: Mapped[str] = mapped_column(String(64), unique=True)
    context: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    model: Mapped[str]
    response_id: Mapped[str]


class Recommendation(Record, Base):
    __tablename__ = "recommendations"
    report_id: Mapped[str] = mapped_column(
        ForeignKey("research_reports.id"), unique=True
    )
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"))
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"))
    action: Mapped[str]
    status: Mapped[str]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    proposal: Mapped[dict] = mapped_column(JSON)
    validation: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint(
            "status IN ('VALIDATING','PENDING_REVIEW','APPROVED','REJECTED','DEFERRED','EXPIRED','SUPERSEDED')"
        ),
    )


class Decision(Record, Base):
    __tablename__ = "decisions"
    recommendation_id: Mapped[str] = mapped_column(ForeignKey("recommendations.id"))
    previous_status: Mapped[str]
    status: Mapped[str]
    reason: Mapped[str] = mapped_column(Text, default="")


class OrderIntent(Record, Base):
    __tablename__ = "order_intents"
    recommendation_id: Mapped[str] = mapped_column(
        ForeignKey("recommendations.id"), unique=True
    )
    quantity: Mapped[Decimal] = mapped_column(Money)
    side: Mapped[str]


class BrokerOrder(Record, Base):
    __tablename__ = "broker_orders"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id"))
    intent_id: Mapped[str | None] = mapped_column(ForeignKey("order_intents.id"))
    broker_reference: Mapped[str] = mapped_column(unique=True)
    side: Mapped[str]
    order_type: Mapped[str]
    quantity: Mapped[Decimal] = mapped_column(Money)
    limit_price: Mapped[Decimal | None] = mapped_column(Money)
    stop_price: Mapped[Decimal | None] = mapped_column(Money)
    status: Mapped[str] = mapped_column(default="WORKING")
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("side IN ('BUY','SELL')"),
        CheckConstraint("quantity > 0"),
        CheckConstraint(
            "status IN ('WORKING','PARTIAL','FILLED','CANCELLED','EXPIRED')"
        ),
    )


class Fill(Record, Base):
    __tablename__ = "fills"
    ledger_id: Mapped[str] = mapped_column(ForeignKey("ledger.id"), unique=True)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("broker_orders.id"))


class Snapshot(Record, Base):
    __tablename__ = "snapshots"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    session: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal | None] = mapped_column(Money)
    cash: Mapped[Decimal | None] = mapped_column(Money)
    net_contributions: Mapped[Decimal] = mapped_column(Money)
    benchmark: Mapped[Decimal | None] = mapped_column(Money)
    complete: Mapped[bool]
    __table_args__ = (UniqueConstraint("account_id", "session"),)


class Job(Record, Base):
    __tablename__ = "jobs"
    kind: Mapped[str]
    resource: Mapped[str]
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(default="QUEUED")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    progress: Mapped[str] = mapped_column(default="Waiting for worker")
    attempts: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (
        Index(
            "one_active_job_per_resource",
            "resource",
            unique=True,
            postgresql_where=text("status IN ('QUEUED','RUNNING')"),
        ),
        CheckConstraint(
            "status IN ('QUEUED','RUNNING','COMPLETED','FAILED','CANCELLED')"
        ),
    )


class JobLog(Record, Base):
    __tablename__ = "job_logs"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"))
    message: Mapped[str] = mapped_column(Text)


class Usage(Record, Base):
    __tablename__ = "api_usage"
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"))
    context_hash: Mapped[str] = mapped_column(unique=True)
    model: Mapped[str]
    status: Mapped[str] = mapped_column(default="RESERVED")
    reserved_usd: Mapped[Decimal] = mapped_column(Money)
    actual_usd: Mapped[Decimal | None] = mapped_column(Money)
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    tool_calls: Mapped[int] = mapped_column(default=0)
    response_id: Mapped[str | None]
    pricing: Mapped[dict] = mapped_column(JSON)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class AuditEvent(Record, Base):
    __tablename__ = "audit_events"
    event: Mapped[str]
    entity_id: Mapped[str | None]
    data: Mapped[dict] = mapped_column(JSON, default=dict)
