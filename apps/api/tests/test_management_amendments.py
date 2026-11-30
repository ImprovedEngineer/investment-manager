"""Owner management decisions are durable policy, never executions."""
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, func
from sqlalchemy.exc import DBAPIError

from app.core import DomainError, now
from app.models import (
    AccountStatement, BrokerOrder, Fill, Issue, Ledger, ManagementAmendment,
    PositionPlan, Quote, Reconciliation,
)
from app.schemas import ManagementIn, TransactionIn
from app.services.common import audit
from app.services.management import management_state, record_amendment
from app.services.portfolio import correct, overview, portfolio, record
from app.services.risk import validate
from test_exit_strategy import holding


def terms(db, acct, sec, **changes):
    held = portfolio(db, account_id=acct.id)["holdings"][0]
    values = dict(account_id=acct.id, expected_review_id=held["management_state"]["review_id"],
        decision="RETAIN", purpose="Retain under an explicit owner mandate",
        horizon="Review over the next several weeks", stop=None, stop_basis="NONE",
        exit_policy="REVIEW", target=None, review_at=now() + timedelta(days=7),
        reason="Owner reviewed the current exposure and acknowledges the exception",
        acknowledge_policy_exception=True)
    values.update(changes)
    return ManagementIn.model_validate(values)


def financial_counts(db):
    return {model.__name__: db.scalar(select(func.count()).select_from(model))
        for model in (Ledger, Fill, PositionPlan, BrokerOrder, AccountStatement)}


def test_active_override_is_a_review_obligation_without_forced_sell(db):
    acct, sec, _ = holding(db)
    audit(db, "position.override", sec.id, account_id=acct.id, active=True,
        reason="Original exception remains explicitly active")
    result = validate(db, sec, "HOLD", {}, account_id=acct.id)
    assert result["eligible"]
    assert result["management_state"]["review_required"]
    assert not result["management_state"]["requires_resolution"]
    assert any("override" in x for x in result["management_state"]["reasons"])


def test_acknowledged_retention_closes_review_but_preserves_frozen_history_and_risk(db):
    acct, sec, plan = holding(db, fixed_target=True)
    original = dict(plan.frozen_terms)
    audit(db, "position.override", sec.id, account_id=acct.id, active=True,
        reason="Explicit earlier fixed-exit exception")
    before = financial_counts(db)
    with pytest.raises(DomainError, match="acknowledge"):
        record_amendment(db, sec, terms(db, acct, sec, acknowledge_policy_exception=False))
    amendment = record_amendment(db, sec, terms(db, acct, sec))
    held = portfolio(db, account_id=acct.id)["holdings"][0]
    state = held["management_state"]
    assert state["current_amendment"]["id"] == amendment.id
    assert not state["review_required"] and state["status"] == "MANAGED"
    assert state["overridden"]  # A policy statement is not broker protection.
    assert state["original_target_reached"] and state["frozen_target_is_exit"]
    assert not state["target_is_exit"]
    assert plan.frozen_terms == original and financial_counts(db) == before
    assert validate(db, sec, "HOLD", {}, account_id=acct.id)["eligible"]


def test_new_effective_stop_breach_reopens_review(db):
    acct, sec, _ = holding(db)
    record_amendment(db, sec, terms(db, acct, sec, stop=Decimal("95"), stop_basis="PRICE"))
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert not state["review_required"]
    db.add(Quote(security_id=sec.id, price=80, as_of=now(), source_url="https://example.com/actual-quote"))
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert state["review_required"] and state["stop"] == 95
    assert state["frozen_stop"] == 90
    assert state["requires_resolution"]


def test_review_date_reopens_owner_task(db, monkeypatch):
    import app.services.management as management
    acct, sec, _ = holding(db)
    due = now() + timedelta(hours=1)
    record_amendment(db, sec, terms(db, acct, sec, review_at=due))
    monkeypatch.setattr(management, "now", lambda: due + timedelta(seconds=1))
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert state["review_required"]
    assert any("due" in reason for reason in state["reasons"])


def test_confirmation_and_untriggered_quote_changes_preserve_review_token(db):
    acct, sec, _ = holding(db)
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    token = state["review_id"]
    db.add(Quote(security_id=sec.id, price=101, as_of=now(), source_url="https://example.com/actual-quote"))
    db.add(Reconciliation(account_id=acct.id, as_of=now(), reported_cash=9800,
        reported_equity=None, positions_match=True, orders_verified=True, note="Fresh unchanged current account confirmation"))
    refreshed = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert refreshed["review_id"] == token
    assert refreshed["lifecycle_key"] == state["lifecycle_key"]


def test_stale_form_cannot_overwrite_a_newer_management_decision(db):
    acct, sec, _ = holding(db)
    old = terms(db, acct, sec)
    first = record_amendment(db, sec, old)
    with pytest.raises(DomainError, match="changed"):
        record_amendment(db, sec, old)
    assert db.scalar(select(func.count()).select_from(ManagementAmendment)) == 1
    assert portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]["current_amendment"]["id"] == first.id


def test_new_share_activity_invalidates_previous_management_lifecycle(db):
    acct, sec, _ = holding(db)
    audit(db, "position.override", sec.id, account_id=acct.id, active=True,
        reason="Original owner continuation exception")
    first = record_amendment(db, sec, terms(db, acct, sec))
    record(db, TransactionIn(account_id=acct.id, kind="BUY", symbol=sec.symbol,
        quantity=1, price=100, executed_at=now() - timedelta(minutes=2), idempotency_key=str(uuid4())))
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert state["lifecycle_key"] != first.lifecycle_key
    assert state["current_amendment"] is None and state["review_required"]


def test_corrected_linked_plan_cannot_keep_its_management_amendment(db):
    acct, sec, _ = holding(db, link_purchase_plan=True)
    first_buy = db.scalar(select(Ledger).where(Ledger.security_id == sec.id))
    old = record_amendment(db, sec, terms(db, acct, sec))
    record(db, TransactionIn(account_id=acct.id, kind="BUY", symbol=sec.symbol,
        quantity=1, price=100, executed_at=now() - timedelta(minutes=2), idempotency_key=str(uuid4())))
    correct(db, first_buy.id, "Corrected duplicate owner execution record")
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert state["plan_id"] is None and state["current_amendment"] is None
    assert state["lifecycle_key"] != old.lifecycle_key
    with pytest.raises(DomainError, match="valid original"):
        record_amendment(db, sec, terms(db, acct, sec, decision="FOLLOW_FROZEN", exit_policy="FOLLOW_FROZEN"))


def test_correcting_earlier_share_activity_invalidates_policy_even_when_latest_trade_is_unchanged(db):
    acct, sec, plan = holding(db)
    earlier = db.scalar(select(Ledger).where(Ledger.security_id == sec.id))
    latest = record(db, TransactionIn(account_id=acct.id, kind="BUY", symbol=sec.symbol,
        quantity=1, price=100, executed_at=now() - timedelta(minutes=2), idempotency_key=str(uuid4())))
    amendment = record_amendment(db, sec, terms(db, acct, sec))
    correct(db, earlier.id, "Earlier duplicate purchase corrected using the broker receipt")
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert state["plan_id"] == plan.id  # The legacy plan itself was not linked to that purchase.
    assert db.scalar(select(Ledger.id).where(Ledger.security_id == sec.id)
        .order_by(Ledger.executed_at.desc()).limit(1)) == latest.id
    assert state["lifecycle_key"] != amendment.lifecycle_key
    assert state["current_amendment"] is None and state["review_required"]
    assert any("correction change" in reason for reason in state["reasons"])


def test_amended_exception_keeps_conservative_reserve_until_broker_protection_exists(db):
    acct, sec, _ = holding(db)
    audit(db, "position.override", sec.id, account_id=acct.id, active=True,
        reason="Explicit current owner exception")
    record_amendment(db, sec, terms(db, acct, sec, stop=Decimal("95"), stop_basis="PRICE"))
    assert portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]["overridden"]
    db.add(BrokerOrder(account_id=acct.id, security_id=sec.id, broker_reference=str(uuid4()),
        side="SELL", order_type="STOP_MARKET", quantity=2, stop_price=95,
        placed_at=now(), status="WORKING"))
    db.flush()
    assert portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]["overridden"]
    db.add(Reconciliation(account_id=acct.id, as_of=now(), reported_cash=9800,
        reported_equity=None, positions_match=True, orders_verified=True,
        note="Owner confirmed the newly recorded full protective order"))
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert not state["overridden"] and not state["review_required"]


@pytest.mark.parametrize("status,stop", [("PARTIAL", 95), ("WORKING", 101)])
def test_partial_or_already_breached_stop_does_not_release_exception_reserve(db, status, stop):
    acct, sec, _ = holding(db)
    audit(db, "position.override", sec.id, account_id=acct.id, active=True,
        reason="Explicit current owner exception")
    record_amendment(db, sec, terms(db, acct, sec, stop=Decimal("95"), stop_basis="PRICE"))
    db.add(BrokerOrder(account_id=acct.id, security_id=sec.id, broker_reference=str(uuid4()),
        side="SELL", order_type="STOP_MARKET", quantity=2, stop_price=stop,
        placed_at=now(), status=status))
    db.flush()
    db.add(Reconciliation(account_id=acct.id, as_of=now(), reported_cash=9800,
        reported_equity=None, positions_match=True, orders_verified=True,
        note="Owner confirmed the actual current protective order state"))
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert state["overridden"]


def test_following_frozen_terms_restores_binding_trigger_not_a_fill(db):
    acct, sec, _ = holding(db, fixed_target=True)
    record_amendment(db, sec, terms(db, acct, sec))
    before = financial_counts(db)
    record_amendment(db, sec, terms(db, acct, sec, decision="FOLLOW_FROZEN", exit_policy="FOLLOW_FROZEN"))
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert state["target_is_exit"] and state["target_reached"]
    assert state["requires_resolution"] and state["review_required"]
    assert financial_counts(db) == before


def test_exit_review_is_an_owner_task_without_an_order(db):
    acct, sec, _ = holding(db)
    before = financial_counts(db)
    record_amendment(db, sec, terms(db, acct, sec, decision="EXIT_REVIEW", exit_policy="FOLLOW_FROZEN"))
    state = portfolio(db, account_id=acct.id)["holdings"][0]["management_state"]
    assert state["review_required"] and not state["requires_resolution"]
    assert any("requested exit" in reason for reason in state["reasons"])
    assert financial_counts(db) == before


def test_management_amendments_are_append_only(db):
    acct, sec, _ = holding(db)
    row = record_amendment(db, sec, terms(db, acct, sec))
    original_reason = row.reason
    with pytest.raises(DBAPIError, match="immutable"):
        with db.begin_nested():
            row.reason = "Attempt to erase the original management decision"
            db.flush()
    db.expire_all()
    assert db.get(ManagementAmendment, row.id).reason == original_reason


def test_resolved_dispositions_are_available_without_reopening_current_issues(db):
    acct, sec, _ = holding(db)
    db.add(Issue(account_id=acct.id, code="COST-CONFIRMED", description="Old basis question",
        resolved_at=now(), resolution="Current owner statement is authoritative; history stays unknown"))
    view = overview(db)
    assert not any(i["code"] == "COST-CONFIRMED" for i in view["issues"])
    assert view["resolved_issue_dispositions"][0]["resolution"].startswith("Current owner")


def test_management_endpoint_requires_auth_and_returns_durable_history(db):
    from fastapi.testclient import TestClient
    from app.core import config
    from app.db import session
    from app.main import app

    acct, sec, _ = holding(db)
    payload = terms(db, acct, sec).model_dump(mode="json")
    before = financial_counts(db)

    def controlled_session():
        yield db

    app.dependency_overrides[session] = controlled_session
    try:
        client = TestClient(app)
        url = f"/positions/{sec.symbol}/management"
        assert client.post(url, json=payload).status_code == 403
        response = client.post(url, json=payload, headers={"X-Internal-Token": config().internal_api_token})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "recorded"
        assert "No broker order" in response.json()["note"]
        legacy = client.post(f"/positions/{sec.symbol}/override",
            json=dict(account_id=acct.id, active=False, reason="Attempt to bypass the current dated policy"),
            headers={"X-Internal-Token": config().internal_api_token})
        assert legacy.status_code == 422
        assert "management review form" in legacy.json()["detail"]
        history = client.get(url, params={"account_id": acct.id},
            headers={"X-Internal-Token": config().internal_api_token})
        assert history.status_code == 200
        assert history.json()["amendments"][0]["id"] == response.json()["amendment"]["id"]
        assert financial_counts(db) == before
    finally:
        app.dependency_overrides.clear()


def test_revalidation_enriches_legacy_proposal_with_retained_public_coverage(db):
    from app.models import AdvisorRun, Job, Recommendation

    acct, sec, _ = holding(db)
    rec = db.scalar(select(Recommendation))
    job = Job(kind="ADVISOR_RUN", resource="controlled-management-run", idempotency_key=str(uuid4()), status="COMPLETED")
    db.add(job)
    db.flush()
    run = AdvisorRun(job_id=job.id, strategy_id=rec.strategy_id, context_hash=str(uuid4()),
        model="CONTROLLED FIXTURE", reasoning_effort="high", response_id="no-paid-call",
        context={"public_research": {"instrument_coverage": [{"ticker": sec.symbol, "status": "COMPLETE", "checks": []}]}}, result={})
    db.add(run)
    db.flush()
    rec.run_id = run.id
    proposal = dict(research_status="INCOMPLETE", evidence_quality="MEDIUM",
        missing_information=["Owner management decision remains due"])
    result = validate(db, sec, "HOLD", proposal, ignore_recommendation=rec.id, account_id=acct.id)
    assert result["readiness"]["research"]["public_coverage"] == "COMPLETE"
    assert result["readiness"]["research"]["action_research_status"] == "INCOMPLETE"
    assert "material_research" not in proposal


@pytest.mark.parametrize("review_delta", [timedelta(seconds=-1), timedelta(days=400)])
def test_past_or_indefinite_review_dates_are_rejected(db, review_delta):
    acct, sec, _ = holding(db)
    with pytest.raises(DomainError, match="future review date"):
        record_amendment(db, sec, terms(db, acct, sec, review_at=now() + review_delta))
