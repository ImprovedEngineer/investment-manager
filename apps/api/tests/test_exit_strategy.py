"""Exit advice requires a current cause; a profit-review price is not an order."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pandas as pd
import pytest
import exchange_calendars as xc
from sqlalchemy import select

from app.core import now
from app.models import Bar, PositionPlan, Quote, Reconciliation, ScreenResult, Security
from app.schemas import TransactionIn
from app.services.common import account, audit
from app.services.portfolio import record
from app.services.risk import validate, exit_checks
from app.services.market import completed_session
from app.test_fixtures import seed


def holding(db, quantity=2, fixed_target=False, frozen_terms=None, link_purchase_plan=False):
    seed(db)
    acct = account(db)
    sec = db.scalar(select(Security).where(Security.symbol == "CP.TO"))
    purchase = record(db, TransactionIn(
        account_id=acct.id, kind="BUY", symbol=sec.symbol, quantity=quantity,
        price=100, executed_at=now() - timedelta(minutes=5),
        idempotency_key=str(uuid4()),
    ))
    db.add(Reconciliation(
        account_id=acct.id, as_of=now(), reported_cash=10000 - quantity * 100,
        reported_equity=10000, positions_match=True, orders_verified=True,
        note="Controlled current holdings",
    ))
    terms = {"rule": "POSITION_100_4ATR", "approved_ticket": {"target": "100"}}
    if fixed_target:
        terms["exit_policy"] = "FIXED_TARGET"
    if frozen_terms:
        terms.update(frozen_terms)
    plan = PositionPlan(
        account_id=acct.id, security_id=sec.id, trade_ref=purchase.id if link_purchase_plan else str(uuid4()),
        stop=90, frozen_terms=terms,
    )
    db.add(plan)
    db.flush()
    return acct, sec, plan


@pytest.mark.parametrize("reason", [None, "PROFIT_REVIEW", "PLAN_EXIT"])
def test_reaching_profit_review_does_not_authorize_sale(db, reason):
    acct, sec, plan = holding(db)
    original = dict(plan.frozen_terms)
    result = validate(db, sec, "SELL", {"exit_reason": reason}, account_id=acct.id)
    assert not result["eligible"]
    assert any("review" in b.lower() or "trigger" in b.lower() for b in result["blockers"])
    assert plan.frozen_terms == original


def test_explicit_original_fixed_exit_remains_available(db):
    acct, sec, _ = holding(db, fixed_target=True)
    result = validate(db, sec, "SELL", {"exit_reason": "PLAN_EXIT"}, account_id=acct.id)
    assert result["eligible"]
    assert result["exit_review"]["threshold_is_exit"]


def test_stop_exit_needs_observed_breach_and_respects_override(db):
    acct, sec, _ = holding(db)
    proposal = {"exit_reason": "STOP_INVALIDATION"}
    assert not validate(db, sec, "SELL", proposal, account_id=acct.id)["eligible"]
    db.add(Quote(security_id=sec.id, price=80, as_of=now(), source_url="https://example.com/quote"))
    assert validate(db, sec, "SELL", proposal, account_id=acct.id)["eligible"]
    audit(db, "position.override", sec.id, account_id=acct.id, active=True,
          reason="Controlled explicit override")
    result = validate(db, sec, "SELL", proposal, account_id=acct.id)
    assert not result["eligible"] and result["exit_review"]["overridden"]


@pytest.mark.parametrize("reason", ["THESIS_BREAK", "EVENT_RISK"])
def test_company_exit_needs_factual_cited_evidence(db, reason):
    acct, sec, _ = holding(db)
    proposal = {"exit_reason": reason, "supporting_evidence": [
        {"text": "An unverified concern", "source_url": None, "inference": True},
    ]}
    assert not validate(db, sec, "SELL", proposal, account_id=acct.id)["eligible"]
    proposal["supporting_evidence"] = [
        {"text": "Issuer confirmed event", "source_url": "https://example.com/issuer", "inference": False},
    ]
    assert validate(db, sec, "SELL", proposal, account_id=acct.id)["eligible"]


def test_healthy_trend_cannot_be_labeled_as_trend_break(db, monkeypatch):
    import app.services.risk as risk
    acct, sec, _ = holding(db)
    proposal = {"exit_reason": "TREND_BREAK"}
    expected = completed_session(sec=sec)
    dates = xc.get_calendar(sec.exchange).sessions_in_range(
        pd.Timestamp(expected) - pd.Timedelta(days=100), pd.Timestamp(expected),
    )[-60:]
    monkeypatch.setattr(risk, "frame_for", lambda *_: pd.DataFrame({"Close": range(50, 110)}, index=dates))
    assert not validate(db, sec, "SELL", proposal, account_id=acct.id)["eligible"]
    monkeypatch.setattr(risk, "frame_for", lambda *_: pd.DataFrame({"Close": range(110, 50, -1)}, index=dates))
    assert validate(db, sec, "SELL", proposal, account_id=acct.id)["eligible"]
    monkeypatch.setattr(risk, "frame_for", lambda *_: pd.DataFrame({"Close": range(111, 50, -1)}, index=dates.append(pd.DatetimeIndex([dates[-1] + pd.Timedelta(days=20)]))))
    assert validate(db, sec, "SELL", proposal, account_id=acct.id)["eligible"]
    monkeypatch.setattr(risk, "frame_for", lambda *_: pd.DataFrame({"Close": range(110, 51, -1)}, index=dates[:-1]))
    assert not validate(db, sec, "SELL", proposal, account_id=acct.id)["eligible"]


def test_allocation_reference_alone_cannot_authorize_exit(db):
    acct, sec, _ = holding(db)
    result = validate(db, sec, "SELL", {"exit_reason": "RISK_REDUCTION"}, account_id=acct.id)
    assert not result["eligible"]
    assert not result["exit_review"]["concentration_breach"]


def test_measured_company_concentration_can_support_risk_reduction(db):
    acct, sec, _ = holding(db, quantity=20)
    result = validate(db, sec, "TRIM", {
        "exit_reason": "RISK_REDUCTION", "proposed_quantity": "5",
    }, account_id=acct.id)
    assert result["eligible"] and result["exit_review"]["concentration_breach"]
    assert Decimal(result["quantity"]) == 5


@pytest.mark.parametrize("quantity", [None, "2", "NaN", "-1"])
def test_trim_cannot_silently_sell_entire_position_or_invalid_quantity(db, quantity):
    acct, sec, _ = holding(db, fixed_target=True)
    result = validate(db, sec, "TRIM", {
        "exit_reason": "PLAN_EXIT", "proposed_quantity": quantity,
    }, account_id=acct.id)
    assert not result["eligible"]


@pytest.mark.parametrize("close, breached", [(100, False), (90, False), (80, True)])
def test_legacy_close_stop_uses_completed_close_not_intraday_quote(db, close, breached):
    acct, sec, _ = holding(db, frozen_terms={
        "Current stop (type)": "close < 90 (close-based); conversion not approved",
    })
    bar = db.scalar(select(Bar).where(Bar.security_id == sec.id))
    bar.close = bar.adjusted_close = Decimal(close)
    bar.low = min(Decimal(close), Decimal(80))
    db.add(Quote(security_id=sec.id, price=85, as_of=now(), source_url="https://example.com/quote"))
    result = validate(db, sec, "SELL", {"exit_reason": "STOP_INVALIDATION"}, account_id=acct.id)
    assert result["eligible"] is breached
    assert result["exit_review"]["trigger_basis"] == "COMPLETED_CLOSE"
    assert result["exit_review"]["frozen_stop_breached"] is breached
    assert not result["exit_review"]["broker_stop_breached"]


def test_historical_stop_breach_prose_does_not_assert_current_trigger_or_fill(db):
    acct, sec, _ = holding(db, frozen_terms={
        "Current stop (type)": "90 stop-market (placement/fill UNKNOWN; level breached)",
    })
    result = validate(db, sec, "SELL", {"exit_reason": "STOP_INVALIDATION"}, account_id=acct.id)
    assert not result["eligible"]
    assert not result["exit_review"]["stop_breached"]
    assert result["exit_review"]["broker_stop"] is None
    assert Decimal(result["quantity"]) == 2


def test_untyped_legacy_stop_needs_review(db):
    acct, sec, _ = holding(db, frozen_terms={"rule": "LEGACY"})
    db.add(Quote(security_id=sec.id, price=80, as_of=now(), source_url="https://example.com/quote"))
    result = validate(db, sec, "SELL", {"exit_reason": "STOP_INVALIDATION"}, account_id=acct.id)
    assert not result["eligible"]
    assert result["exit_review"]["trigger_basis"] == "UNKNOWN"


def test_explicit_legacy_capture_target_is_preserved(db):
    acct, sec, _ = holding(db, frozen_terms={
        "approved_ticket": {}, "Role / route / mode": "SWING / DB / CAPTURE", "T1": "100",
    })
    result = validate(db, sec, "SELL", {"exit_reason": "PLAN_EXIT"}, account_id=acct.id)
    assert result["eligible"] and result["exit_review"]["threshold_is_exit"]


@pytest.mark.parametrize("damage", ["absent", "stale", "mismatch", "source", "benchmark", "unverified"])
def test_active_entry_requires_current_sourced_matching_benchmark_context(db, damage):
    seed(db)
    sec = db.scalar(select(Security).where(Security.symbol == "CP.TO"))
    screen = db.scalar(select(ScreenResult).where(ScreenResult.security_id == sec.id))
    assert validate(db, sec, "BUY", {})["eligible"]
    context = dict(screen.data["market_context"])
    if damage == "absent":
        context = None
    elif damage == "stale":
        context["through"] = context["expected_session"] = "2000-01-03"
    elif damage == "mismatch":
        context["regime"] = "NEUTRAL"
    elif damage == "source":
        context["source_url"] = None
    elif damage == "benchmark":
        context["benchmark"] = "SPY"
    else:
        db.scalar(select(Security).where(Security.symbol == "XIU.TO")).verified = False
    screen.data = {**screen.data, "market_context": context}
    result = validate(db, sec, "BUY", {})
    assert not result["eligible"]
    assert any("benchmark" in b for b in result["blockers"])


def test_neutral_market_halves_active_entry_risk(db):
    seed(db)
    sec = db.scalar(select(Security).where(Security.symbol == "CP.TO"))
    screen = db.scalar(select(ScreenResult).where(ScreenResult.security_id == sec.id))
    normal = validate(db, sec, "BUY", {})
    screen.data = {
        **screen.data, "indicators": {**screen.data["indicators"], "regime": "NEUTRAL"},
        "market_context": {**screen.data["market_context"], "regime": "NEUTRAL"},
    }
    reduced = validate(db, sec, "BUY", {})
    assert normal["eligible"] and reduced["eligible"]
    assert reduced["potential_loss"] <= Decimal("50")
    assert Decimal(reduced["quantity"]) < Decimal(normal["quantity"])


def test_crypto_sector_total_is_not_a_stock_theme_exit_trigger(db):
    seed(db)
    acct = account(db)
    sec = db.scalar(select(Security).where(Security.symbol == "BTC-CAD"))
    sec.sector = "Digital assets"
    positions = [dict(
        market_value=Decimal("2000"), sleeve="CRYPTO", sector="Digital assets", stale=False,
    ) for _ in range(5)]
    result, blockers = exit_checks(
        db, sec, acct, {"market_value": Decimal("10000"), "holdings": positions},
        positions[0], {"exit_reason": "RISK_REDUCTION"}, {"price": Decimal("100")},
    )
    assert not result["company_breach"] and not result["theme_breach"]
    assert not result["concentration_breach"] and blockers
