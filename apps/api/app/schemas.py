from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    AwareDatetime,
    HttpUrl,
    model_validator,
)

Currency = Literal["CAD", "USD"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AccountIn(Input):
    name: str = Field(min_length=2, max_length=80)
    account_type: Literal["TFSA", "RRSP", "INVESTMENT", "CRYPTO", "OTHER"] = (
        "INVESTMENT"
    )
    broker: str = Field(default="", max_length=80)
    currency: Currency = "CAD"
    strategy_profile: Literal["CORE_ACTIVE", "TACTICAL", "CRYPTO"] = "CORE_ACTIVE"
    fractional_shares: bool = False
    execution_fee_rate: Decimal = Field(
        default=Decimal(".003"), ge=0, le=Decimal(".05")
    )


class OpeningIn(Input):
    symbol: str
    quantity: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    average_cost: Decimal | None = Field(
        default=None, ge=0, max_digits=24, decimal_places=8
    )


class BaselineIn(Input):
    account_id: str | None = None
    as_of: AwareDatetime
    cash: Decimal | None = Field(default=None, ge=0, max_digits=24, decimal_places=8)
    reported_equity: Decimal | None = Field(
        default=None, ge=0, max_digits=24, decimal_places=8
    )
    positions: list[OpeningIn] = Field(default_factory=list, max_length=100)
    source: str = Field(min_length=5, max_length=2000)
    history_complete: bool = False


class StatementIn(BaselineIn):
    orders_verified: bool
    acknowledge_history_gap: bool = False


class TransactionIn(Input):
    account_id: str | None = None
    kind: Literal[
        "BUY",
        "SELL",
        "DIVIDEND",
        "DEPOSIT",
        "WITHDRAWAL",
        "FEE",
        "SPLIT",
        "TRANSFER_IN",
        "TRANSFER_OUT",
    ]
    symbol: str | None = None
    executed_at: AwareDatetime
    quantity: Decimal = Field(default=Decimal(0), ge=0, max_digits=24, decimal_places=8)
    price: Decimal = Field(default=Decimal(0), ge=0, max_digits=24, decimal_places=8)
    amount: Decimal = Field(default=Decimal(0), ge=0, max_digits=24, decimal_places=8)
    fee: Decimal = Field(default=Decimal(0), ge=0, max_digits=24, decimal_places=8)
    currency: Currency = "CAD"
    fx_rate: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    settlement_amount: Decimal | None = Field(
        default=None, ge=0, max_digits=24, decimal_places=8
    )
    reference: str | None = Field(default=None, max_length=150)
    idempotency_key: str = Field(min_length=8, max_length=150)
    note: str = Field(default="", max_length=2000)
    order_id: str | None = None
    recommendation_id: str | None = None

    @model_validator(mode="after")
    def valid_financial_fields(self):
        if self.kind in ("BUY", "SELL"):
            if not self.symbol or self.quantity <= 0 or self.price <= 0 or self.amount:
                raise ValueError(
                    "Confirmed fills require a symbol, positive quantity and execution price"
                )
        elif self.kind in ("SPLIT", "TRANSFER_IN", "TRANSFER_OUT"):
            if not self.symbol or self.quantity <= 0 or self.amount or self.fee:
                raise ValueError(
                    "Share changes require a symbol and positive quantity, with no cash amount or fee"
                )
            if self.kind != "TRANSFER_IN" and self.price:
                raise ValueError(
                    "Only incoming transfers may supply an explicitly known unit cost"
                )
        elif self.amount <= 0 or self.price or self.quantity or self.fee:
            raise ValueError(
                "Cash entries require a positive amount; record fees separately"
            )
        if self.kind == "DIVIDEND" and not self.symbol:
            raise ValueError("Dividend requires a security")
        if self.kind in ("DEPOSIT", "WITHDRAWAL", "FEE") and self.symbol:
            raise ValueError("Account cash entries do not have a security")
        return self


class ReconcileIn(Input):
    account_id: str | None = None
    as_of: AwareDatetime
    reported_cash: Decimal = Field(ge=0, max_digits=24, decimal_places=8)
    reported_equity: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    positions_match: bool
    orders_verified: bool
    note: str = Field(min_length=5, max_length=2000)


class DecisionIn(Input):
    decision: Literal["APPROVED", "REJECTED", "DEFERRED"]
    reason: str = Field(default="", max_length=2000)


class ManagementIn(Input):
    account_id: str | None = None
    expected_review_id: str = Field(min_length=64, max_length=64)
    decision: Literal["RETAIN", "EXIT_REVIEW", "FOLLOW_FROZEN"]
    purpose: str = Field(min_length=5, max_length=1000)
    horizon: str = Field(min_length=3, max_length=500)
    stop: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    stop_basis: Literal["PRICE", "COMPLETED_CLOSE", "NONE"] = "NONE"
    exit_policy: Literal["REVIEW", "FIXED_TARGET", "FOLLOW_FROZEN"] = "REVIEW"
    target: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    review_at: AwareDatetime
    reason: str = Field(min_length=10, max_length=2000)
    acknowledge_policy_exception: bool = False

    @model_validator(mode="after")
    def coherent_management_terms(self):
        if (self.stop is None) != (self.stop_basis == "NONE"):
            raise ValueError("Supply a positive stop and its trigger basis together, or select NONE")
        if self.exit_policy == "FIXED_TARGET" and self.target is None:
            raise ValueError("A fixed exit requires a positive target")
        if self.stop is not None and self.target is not None and self.target <= self.stop:
            raise ValueError("The exit/review target must exceed the stop for a long position")
        if self.decision != "RETAIN" and (
            self.stop is not None or self.target is not None or self.exit_policy != "FOLLOW_FROZEN"
        ):
            raise ValueError("Following or reviewing an original exit retains the frozen terms")
        if self.exit_policy == "FOLLOW_FROZEN" and self.target is not None:
            raise ValueError("Original exit terms cannot be combined with a replacement target")
        return self


class OrderIn(Input):
    account_id: str | None = None
    symbol: str
    broker_reference: str = Field(min_length=1, max_length=150)
    side: Literal["BUY", "SELL"]
    order_type: Literal["LIMIT", "MARKET", "STOP_MARKET"]
    quantity: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    limit_price: Decimal | None = Field(
        default=None, gt=0, max_digits=24, decimal_places=8
    )
    stop_price: Decimal | None = Field(
        default=None, gt=0, max_digits=24, decimal_places=8
    )
    intent_id: str | None = None
    placed_at: AwareDatetime
    expires_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def prices(self):
        if self.order_type == "LIMIT" and self.limit_price is None:
            raise ValueError("Limit price required")
        if self.order_type == "STOP_MARKET" and (
            self.side != "SELL" or self.stop_price is None
        ):
            raise ValueError("Protective stop orders require SELL and a stop price")
        return self


class JobIn(Input):
    kind: Literal[
        "ADVISOR_RUN",
        "MARKET_DATA_REFRESH",
        "PORTFOLIO_REVALUATION",
        "SCREEN_MARKET",
        "RESEARCH_SECURITY",
        "DAILY_ANALYSIS",
        "WEEKLY_ANALYSIS",
    ] = "ADVISOR_RUN"
    symbol: str | None = None
    account_id: str | None = None
    idempotency_key: str = Field(min_length=8, max_length=150)
    catch_up_session: date | None = None


class CheckIn(Input):
    symbol: str
    session: date
    independent_close: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    source_url: HttpUrl
    news_reviewed: bool
    next_event: date | None = None
    spread_pct: Decimal = Field(ge=0, le=100)
    note: str = Field(min_length=10, max_length=2000)


class SettingsIn(Input):
    model: Literal["gpt-6.1-sol"] = "gpt-6.1-sol"
    reasoning_effort: Literal["high", "xhigh", "max"] = "high"
    monthly_budget: Decimal = Field(default=Decimal(100), ge=0, le=5000)
    per_job_budget: Decimal = Field(default=Decimal(4), ge=0, le=25)
    input_per_million: Decimal = Field(default=Decimal(2), gt=0, le=1000)
    output_per_million: Decimal = Field(default=Decimal(10), gt=0, le=1000)
    max_output_tokens: int = Field(default=32768, ge=25000, le=65536)
    web_search_calls: int = Field(default=12, ge=3, le=20)
    enforce_daily_budget: bool = True
    candidate_limit: int = Field(default=6, ge=1, le=12)
    universe: list[str] = Field(
        default_factory=lambda: [
            "RY.TO",
            "SHOP.TO",
            "AEM.TO",
            "CP.TO",
            "CVE.TO",
            "MSFT",
            "GOOGL",
            "AMZN",
            "NVDA",
            "BTC-CAD",
            "ETH-CAD",
        ],
        max_length=250,
    )
    core_symbols: list[str] = Field(
        default_factory=lambda: ["VFV.TO", "VEQT.TO", "XEQT.TO", "VTI", "VOO", "VT"],
        max_length=50,
    )
    daily_enabled: bool = False
    automatic_ai: bool = False
    post_market_hour: int = Field(default=17, ge=16, le=23)
    post_market_minute: int = Field(default=0, ge=0, le=59)
    growth_weight: Decimal = Field(default=Decimal(".8"), ge=0, le=1)
    active_weight: Decimal = Field(default=Decimal(".2"), ge=0, le=1)
    trade_risk: Decimal = Field(default=Decimal(".01"), gt=0, le=Decimal(".01"))
    aggregate_risk: Decimal = Field(default=Decimal(".04"), gt=0, le=Decimal(".04"))
    company_limit: Decimal = Field(default=Decimal(".15"), gt=0, le=Decimal(".25"))
    theme_limit: Decimal = Field(default=Decimal(".30"), gt=0, le=Decimal(".40"))
    minimum_turnover: Decimal = Field(default=Decimal(1000000), ge=1000000)
    crypto_trade_risk: Decimal = Field(default=Decimal(".005"), gt=0, le=Decimal(".01"))
    crypto_position_limit: Decimal = Field(
        default=Decimal(".25"), gt=0, le=Decimal(".30")
    )
    crypto_portfolio_limit: Decimal = Field(
        default=Decimal(".15"), gt=0, le=Decimal(".30")
    )
    reason: str = Field(
        default="Portfolio workspace strategy", min_length=5, max_length=2000
    )

    @model_validator(mode="after")
    def budget_allocation(self):
        if self.growth_weight + self.active_weight != 1:
            raise ValueError("Core and active references must total 100%")
        if self.per_job_budget > self.monthly_budget:
            raise ValueError("Per-run budget exceeds monthly budget")
        return self


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    source_url: str | None
    inference: bool


class ActionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str
    ticker: str
    action: Literal["BUY", "ADD", "HOLD", "TRIM", "SELL", "WATCH", "NO_TRADE"]
    strategy: Literal["CORE", "ACTIVE", "CRYPTO", "GROWTH"]
    priority: Literal["HIGH", "NORMAL", "LOW"]
    setup: Literal["CORE_ALLOCATION", "BREAKOUT", "PULLBACK", "EXIT", "HOLD", "WATCH"]
    thesis: str
    supporting_evidence: list[Claim]
    counterarguments: list[str]
    risks: list[str]
    entry_conditions: str
    invalidation: str
    profit_management: str
    exit_reason: Literal[
        "STOP_INVALIDATION",
        "TREND_BREAK",
        "THESIS_BREAK",
        "EVENT_RISK",
        "RISK_REDUCTION",
        "PLAN_EXIT",
        "PROFIT_REVIEW",
    ] | None = None
    holding_period: str
    proposed_quantity: str | None
    missing_information: list[str]
    evidence_quality: Literal["LOW", "MEDIUM", "HIGH"]
    research_status: Literal["COMPLETE", "INCOMPLETE"]


class AdvisorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str
    market_assessment: str
    cash_plan: str
    strategy_review: str
    next_review: str
    data_gaps: list[str]
    actions: list[ActionOutput]
    watchlist_notes: list[Claim]
