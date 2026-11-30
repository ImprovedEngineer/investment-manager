"""Every proposed action must acknowledge frozen position commitments."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core import now
from app.models import (
    AuditEvent, Bar, BrokerOrder, Decision, EvidenceCheck, Fill, Ledger,
    Recommendation, Reconciliation, ResearchReport, ScreenResult, Setting,
)
from app.schemas import TransactionIn
from app.services.common import audit, security
from app.services.management import latest_human_decision, management_state
from app.services.portfolio import correct, portfolio, record
from app.services.risk import validate
from test_exit_strategy import holding


@pytest.mark.parametrize("action", ["HOLD", "WATCH", "NO_TRADE"])
def test_ai_cannot_hide_triggered_capture_commitment_by_selecting_hold(db, action):
    acct, sec, plan = holding(db, frozen_terms={
        "approved_ticket": {}, "Role / route / mode": "SWING / DB / CAPTURE", "T1": "100",
    })
    result = validate(db, sec, action, {"exit_reason": "PROFIT_REVIEW"}, account_id=acct.id)
    assert not result["eligible"]
    assert result["management_state"]["target_is_exit"]
    assert result["management_state"]["triggers"] == ["FIXED_TARGET"]
    assert plan.frozen_terms["T1"] == "100"
    assert len(list(db.scalars(select(Fill)))) == len(list(db.scalars(select(Ledger)))) == 1


def test_review_target_can_be_held_and_dated_override_is_visible(db):
    acct, sec, _ = holding(db)
    assert validate(db, sec, "HOLD", {}, account_id=acct.id)["eligible"]
    audit(db, "position.override", sec.id, account_id=acct.id, active=True,
          reason="Owner explicitly deferred the original commitment")
    state = management_state(db, acct, sec, held={"quantity": 2})
    assert state["overridden"]
    assert state["override"]["as_of"] and "explicitly" in state["override"]["reason"]


def test_completed_close_stop_state_is_present_before_ai_selects_exit(db):
    acct, sec, _ = holding(db, frozen_terms={"Current stop (type)": "close < 90 (close-based)"})
    bar = db.scalar(select(Bar).where(Bar.security_id == sec.id))
    bar.close = bar.adjusted_close = Decimal("80")
    bar.low = Decimal("75")
    result = validate(db, sec, "HOLD", {}, account_id=acct.id)
    assert not result["eligible"]
    assert result["management_state"]["stop_trigger_basis"] == "COMPLETED_CLOSE"
    assert result["management_state"]["frozen_stop_breached"]


def test_current_order_confirmation_resolves_legacy_unknown_placement(db):
    acct, sec, _ = holding(db, frozen_terms={
        "Current stop (type)": "90 stop-market (placement/fill UNKNOWN; level breached)",
    })
    result = validate(db, sec, "HOLD", {}, account_id=acct.id)
    assert result["management_state"]["orders_verified"]
    assert not result["management_state"]["ambiguity"]
    assert result["eligible"]


def test_human_decision_survives_later_ai_rows(db):
    acct, sec, _ = holding(db)
    old = db.scalar(select(Recommendation))
    db.add(Decision(recommendation_id=old.id, previous_status="PENDING_REVIEW", status="REJECTED",
                    reason="Keep original management until the owner approves conversion"))
    db.flush()
    report = ResearchReport(security_id=sec.id, context_hash="new-model-review", context={}, result={}, model="CONTROLLED FIXTURE", response_id="no-api-call")
    db.add(report)
    db.flush()
    db.add(Recommendation(report_id=report.id, account_id=acct.id, strategy_id=old.strategy_id,
                          security_id=sec.id, action="HOLD", status="PENDING_REVIEW",
                          expires_at=old.expires_at, proposal={}, validation={}))
    db.flush()
    assert latest_human_decision(db, acct.id, sec.id)["reason"].startswith("Keep original")
    assert latest_human_decision(db, acct.id, sec.id)["recommendation_id"] == old.id


def test_corrected_purchase_plan_is_not_exported_as_current_management(db):
    acct, sec, plan = holding(db, link_purchase_plan=True)
    first = db.scalar(select(Ledger).where(Ledger.security_id == sec.id))
    record(db, TransactionIn(account_id=acct.id, kind="BUY", symbol=sec.symbol,
                             quantity=1, price=100, executed_at=now() - timedelta(minutes=4),
                             idempotency_key=str(uuid4())))
    correct(db, first.id, "Duplicate purchase removed after checking the broker")
    held = portfolio(db, account_id=acct.id)["holdings"][0]
    assert held["quantity"] == 1
    assert held["plan"] is None
    assert held["management_state"]["plan_id"] is None


def test_prior_position_override_does_not_label_new_approved_plan_as_overridden(db):
    acct, sec, _ = holding(db, frozen_terms={"recommendation_id": "new-approved-position"})
    db.add(AuditEvent(event="position.override", entity_id=sec.id, account_id=acct.id,
                      data={"active": True, "reason": "Override for an earlier position"},
                      created_at=now() - timedelta(hours=1)))
    db.flush()
    held = portfolio(db, account_id=acct.id)["holdings"][0]
    assert not held["management_state"]["overridden"]
    assert held["risk_status"] != "User override"


@pytest.mark.parametrize("legacy_case", ["PREVIOUS_POSITION_OVERRIDE", "CORRECTED_PLAN"])
def test_aggregate_protection_uses_current_management_lifecycle(db, legacy_case):
    """A stale override must not consume the capacity of a protected new position."""
    if legacy_case == "PREVIOUS_POSITION_OVERRIDE":
        acct, held_sec, _ = holding(db, quantity=10, frozen_terms={"recommendation_id": "new-approved-position"})
        db.add(AuditEvent(event="position.override", entity_id=held_sec.id, account_id=acct.id,
                          data={"active": True, "reason": "Earlier position override"},
                          created_at=now() - timedelta(hours=1)))
    else:
        acct, held_sec, _ = holding(db, quantity=1, link_purchase_plan=True,
                                    frozen_terms={"Notes": "USER OVERRIDE for corrected purchase"})
        original = db.scalar(select(Ledger).where(Ledger.security_id == held_sec.id))
        record(db, TransactionIn(account_id=acct.id, kind="BUY", symbol=held_sec.symbol,
                                 quantity=10, price=100, executed_at=now() - timedelta(minutes=4),
                                 idempotency_key=str(uuid4())))
        correct(db, original.id, "Duplicate purchase removed using confirmed broker records")
        db.add(Reconciliation(account_id=acct.id, as_of=now(), reported_cash=9000,
                              reported_equity=10000, positions_match=True, orders_verified=True,
                              note="Confirmed remaining ten shares and cash"))
    db.add(BrokerOrder(account_id=acct.id, security_id=held_sec.id, broker_reference=str(uuid4()),
                       side="SELL", order_type="STOP_MARKET", quantity=10, stop_price=99,
                       placed_at=now() - timedelta(minutes=1), status="WORKING"))
    candidate = security(db, "CNR.TO", create=True)
    candidate.name, candidate.kind, candidate.sector, candidate.verified = "Controlled candidate", "EQUITY", "Industrials", True
    source_bar = db.scalar(select(Bar).where(Bar.security_id == held_sec.id))
    db.add(Bar(security_id=candidate.id, session=source_bar.session, open=100, high=102,
               low=99, close=100, adjusted_close=100, volume=1000000, source="CONTROLLED FIXTURE"))
    screen = db.scalar(select(ScreenResult).where(ScreenResult.security_id == held_sec.id))
    db.add(ScreenResult(security_id=candidate.id, status=screen.status, score=screen.score, data=screen.data))
    check = db.scalar(select(EvidenceCheck).where(EvidenceCheck.security_id == held_sec.id))
    db.add(EvidenceCheck(security_id=candidate.id, session=check.session, independent_close=100,
                         source_url=check.source_url, news_reviewed=True, next_event=check.next_event,
                         spread_pct=check.spread_pct, note="Controlled independent candidate checks"))
    setting = db.get(Setting, "application")
    setting.value = {**setting.value, "aggregate_risk": ".01"}
    db.flush()
    held = portfolio(db, account_id=acct.id)["holdings"][0]
    assert not held["management_state"]["overridden"]
    if legacy_case == "CORRECTED_PLAN":
        assert held["management_state"]["plan_id"] is None
    result = validate(db, candidate, "BUY", {}, account_id=acct.id)
    assert result["eligible"], result["blockers"]
    assert Decimal(result["quantity"]) > 0
    # An override for this actual lifecycle still requires the conservative
    # unprotected reserve, exhausting the 1% aggregate ceiling for this case.
    audit(db, "position.override", held_sec.id, account_id=acct.id, active=True,
          reason="Owner override of current position protection")
    db.flush()
    overridden = validate(db, candidate, "BUY", {}, account_id=acct.id)
    assert not overridden["eligible"]
    assert Decimal(overridden["quantity"]) == 0
