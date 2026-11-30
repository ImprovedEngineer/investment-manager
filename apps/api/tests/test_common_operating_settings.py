"""Research operating changes preserve the owner's investment approvals."""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, func

from app.models import (
    AuditEvent, Baseline, BrokerOrder, Decision, Fill, Ledger, OpeningPosition,
    OrderIntent, PositionPlan, Recommendation, ResearchReport, StrategyVersion,
)
from app.services.common import save_policy, settings, strategy
from app.test_fixtures import seed


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def financial_facts(db):
    return {
        model.__name__: count(db, model)
        for model in (Baseline, OpeningPosition, Ledger, Fill, BrokerOrder, PositionPlan)
    }


def recommendations(db):
    seed(db)
    original = db.scalar(select(Recommendation))
    original.status = "APPROVED"
    db.add(OrderIntent(recommendation_id=original.id, quantity=1, side="BUY"))
    rows = [original]
    for status in ("VALIDATING", "PENDING_REVIEW", "DEFERRED", "REJECTED", "EXPIRED"):
        report = ResearchReport(security_id=original.security_id, context_hash=str(uuid4()), context={}, result=original.proposal, model="FIXTURE", response_id="no-paid-call")
        db.add(report)
        db.flush()
        row = Recommendation(report_id=report.id, account_id=original.account_id, strategy_id=original.strategy_id, security_id=original.security_id, action=original.action, status=status, expires_at=original.expires_at, proposal=original.proposal, validation=original.validation)
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


@pytest.mark.parametrize("changes", [
    {"monthly_budget": Decimal("100"), "per_job_budget": Decimal("4")},
    {"reasoning_effort": "max"},
    {"enforce_daily_budget": False, "automatic_ai": True, "daily_enabled": True, "post_market_hour": 16, "post_market_minute": 45},
    {"web_search_calls": 20, "candidate_limit": 12, "max_output_tokens": 40000},
])
def test_operating_settings_preserve_version_approvals_intents_and_financial_facts(db, changes):
    rows = recommendations(db)
    original_statuses = {row.id: row.status for row in rows}
    original_strategy = strategy(db)
    version_count = count(db, StrategyVersion)
    original_intent = db.scalar(select(OrderIntent))
    facts = financial_facts(db)
    updated = settings(db).model_copy(update={**changes, "reason": "Improve research operations during testing"})
    returned = save_policy(db, updated)
    db.flush()
    assert returned.id == original_strategy.id
    assert count(db, StrategyVersion) == version_count
    assert {row.id: row.status for row in rows} == original_statuses
    assert db.get(OrderIntent, original_intent.id).recommendation_id == rows[0].id
    assert count(db, Decision) == 0
    assert financial_facts(db) == facts
    assert db.scalar(select(AuditEvent).where(AuditEvent.event == "settings.updated")) is not None
    for key, value in changes.items():
        assert getattr(settings(db), key) == value


def test_investment_rule_change_versions_only_undecided_recommendations(db):
    rows = recommendations(db)
    previous = strategy(db)
    version_count = count(db, StrategyVersion)
    intent = db.scalar(select(OrderIntent))
    facts = financial_facts(db)
    updated = settings(db).model_copy(update={"company_limit": Decimal(".14"), "reason": "Tighten investment concentration after review"})
    returned = save_policy(db, updated)
    db.flush()
    assert returned.id != previous.id
    assert count(db, StrategyVersion) == version_count + 1
    assert [row.status for row in rows] == ["APPROVED", "SUPERSEDED", "SUPERSEDED", "SUPERSEDED", "REJECTED", "EXPIRED"]
    assert rows[0].strategy_id == previous.id
    assert db.get(OrderIntent, intent.id).quantity == 1
    assert count(db, Decision) == 3
    assert financial_facts(db) == facts
    assert db.scalar(select(AuditEvent).where(AuditEvent.event == "strategy.updated")) is not None
