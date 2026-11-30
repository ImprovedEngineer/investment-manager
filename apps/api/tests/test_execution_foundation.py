"""Advice expiry cannot erase the attribution of confirmed broker facts."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core import DomainError, jsonable, now
from app.models import BrokerOrder, Fill, OrderIntent, PositionPlan, Recommendation, Security
from app.schemas import DecisionIn, OrderIn, TransactionIn
from app.routes.accounts import order
from app.services.common import audit
from app.services.portfolio import correct, record
from app.services.recommendations import decide, expire, expiry_for_review
from app.services.risk import reservations, validate
from app.test_fixtures import seed


def approved(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    rec.proposal = {**rec.proposal, "proposed_quantity": "2"}
    rec.validation = jsonable(validate(db, db.get(Security, rec.security_id), "BUY", rec.proposal))
    decide(db, rec.id, DecisionIn(decision="APPROVED"))
    db.flush()
    return rec, db.scalar(select(OrderIntent))


def fill(db, rec, **changes):
    values = dict(account_id=rec.account_id, kind="BUY", symbol="CP.TO", price="100",
                  quantity="1", executed_at=now(), idempotency_key=str(uuid4()), recommendation_id=rec.id)
    values.update(changes)
    return record(db, TransactionIn(**values))


@pytest.mark.parametrize("exchange,stamp,expected", [
    ("XNYS", "2026-11-06T22:00:00+00:00", "2026-11-09T21:00:00+00:00"),
    ("XNYS", "2026-11-25T22:00:00+00:00", "2026-11-27T18:00:00+00:00"),
    ("XTSE", "2026-11-09T13:00:00+00:00", "2026-11-09T21:00:00+00:00"),
])
def test_review_expiry_includes_next_session_weekends_holidays_and_short_days(exchange, stamp, expected):
    sec = SimpleNamespace(asset_class="STOCK", exchange=exchange)
    assert expiry_for_review(sec, datetime.fromisoformat(stamp)) == datetime.fromisoformat(expected)


def test_crypto_review_has_24_hour_validity():
    at = datetime(2026, 11, 7, 16, tzinfo=timezone.utc)
    assert expiry_for_review(SimpleNamespace(asset_class="CRYPTO"), at) == at + timedelta(hours=24)


def test_expiry_keeps_approved_manual_capacity_until_owner_withdraws(db):
    rec, _ = approved(db)
    rec.expires_at = now() - timedelta(hours=1)
    expire(db)
    assert rec.status == "APPROVED"
    assert reservations(db, rec.account_id)
    decide(db, rec.id, DecisionIn(decision="REJECTED", reason="Owner cancelled unplaced intent"))
    assert reservations(db, rec.account_id) == []


@pytest.mark.parametrize("status", ["EXPIRED", "SUPERSEDED"])
def test_old_approved_intent_stays_linked_to_actual_later_fill(db, status):
    rec, _ = approved(db)
    rec.status = status
    rec.expires_at = now() - timedelta(hours=1)
    row = fill(db, rec)
    link = db.scalar(select(Fill).where(Fill.ledger_id == row.id))
    plan = db.scalar(select(PositionPlan).where(PositionPlan.trade_ref == row.id))
    assert link.recommendation_id == rec.id
    assert plan.frozen_terms["recommendation_id"] == rec.id
    assert Decimal(plan.frozen_terms["approved_ticket"]["stop"]) == 90
    assert reservations(db, rec.account_id)
    with pytest.raises(DomainError, match="remaining approved quantity"):
        fill(db, rec, quantity=2)


def test_order_only_fill_recovers_frozen_plan_and_correction_keeps_quantity_guard(db):
    rec, intent = approved(db)
    result = order(OrderIn(account_id=rec.account_id, symbol="CP.TO", side="BUY", order_type="LIMIT",
                          quantity=2, limit_price=100, intent_id=intent.id,
                          placed_at=now() - timedelta(minutes=5), broker_reference=str(uuid4())), db)
    rec.status = "SUPERSEDED"
    row = fill(db, rec, recommendation_id=None, order_id=result["id"])
    assert db.scalar(select(Fill).where(Fill.ledger_id == row.id)).recommendation_id == rec.id
    assert db.scalar(select(PositionPlan).where(PositionPlan.trade_ref == row.id))
    assert db.get(BrokerOrder, result["id"]).status == "PARTIAL"
    correct(db, row.id, "Incorrect execution quantity; replace with confirmed fill")
    replacement = fill(db, rec, recommendation_id=None, order_id=result["id"], quantity=2)
    assert replacement.quantity == 2
    assert db.get(BrokerOrder, result["id"]).status == "FILLED"


def test_withdrawn_intent_rejects_new_execution(db):
    rec, _ = approved(db)
    decide(db, rec.id, DecisionIn(decision="REJECTED", reason="Owner withdrew the unused intent"))
    db.flush()
    with pytest.raises(DomainError, match="withdrawal"):
        fill(db, rec)


def test_late_recorded_preclosure_fill_keeps_cancelled_remainder_closed(db):
    rec, intent = approved(db)
    result = order(OrderIn(account_id=rec.account_id, symbol="CP.TO", side="BUY", order_type="LIMIT",
                          quantity=2, limit_price=100, intent_id=intent.id,
                          placed_at=now() - timedelta(minutes=10), broker_reference=str(uuid4())), db)
    broker_order = db.get(BrokerOrder, result["id"])
    broker_order.status = "CANCELLED"
    audit(db, "broker_order.status", broker_order.id, status="CANCELLED", reason="Owner checked cancelled remainder")
    db.flush()
    row = fill(db, rec, recommendation_id=None, order_id=broker_order.id,
               executed_at=now() - timedelta(minutes=5))
    assert broker_order.status == "CANCELLED"
    assert db.scalar(select(Fill).where(Fill.ledger_id == row.id)).recommendation_id == rec.id
    assert reservations(db, rec.account_id) == []
    with pytest.raises(DomainError, match="closure"):
        fill(db, rec, recommendation_id=None, order_id=broker_order.id)
