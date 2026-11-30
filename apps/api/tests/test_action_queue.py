from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func

from app.core import config, now, DomainError, jsonable
from app.db import session
from app.main import app
from app.models import (
    Recommendation,
    Reconciliation,
    Ledger,
    Fill,
    Security,
    OrderIntent,
    AuditEvent,
    BrokerOrder,
    ResearchReport,
)
from app.schemas import DecisionIn, OrderIn, TransactionIn
from app.services.common import account
from app.services.recommendations import decide
from app.services.portfolio import record, ledger_state
from app.services.risk import validate, reservations
from app.routes.accounts import order
from app.test_fixtures import seed


@pytest.fixture
def client(db):
    def override():
        yield db

    app.dependency_overrides[session] = override
    try:
        yield TestClient(app, headers={"X-Internal-Token": config().internal_api_token})
    finally:
        app.dependency_overrides.clear()


def test_shared_account_confirmation_revalidates_all_pending_tickets_without_execution(
    db, client
):
    seed(db)
    first = db.scalar(select(Recommendation))
    report = ResearchReport(security_id=first.security_id, context_hash=str(uuid4()), context={},
                            result=first.proposal, model='CONTROLLED TEST FIXTURE', response_id='no-api-call')
    db.add(report)
    db.flush()
    second = Recommendation(
        report_id=report.id,
        account_id=first.account_id,
        strategy_id=first.strategy_id,
        security_id=first.security_id,
        action=first.action,
        status="PENDING_REVIEW",
        expires_at=first.expires_at,
        proposal=first.proposal,
        validation=first.validation,
    )
    db.add(second)
    db.scalar(select(Reconciliation)).positions_match = False
    db.flush()
    assert (
        TestClient(app).post("/recommendations/revalidate", json={}).status_code == 403
    )
    response = client.post("/recommendations/revalidate", json={})
    assert response.status_code == 200, response.text
    assert len(response.json()) == 2
    assert all(
        r["status"] == "VALIDATING" and not r["validation"]["eligible"]
        for r in response.json()
    )
    confirmed = client.post(
        "/reconciliations",
        json=dict(
            account_id=first.account_id,
            as_of=now().isoformat(),
            reported_cash="10000",
            reported_equity="10000",
            positions_match=True,
            orders_verified=True,
            note="Owner checked actual broker figures",
        ),
    )
    assert confirmed.status_code == 200, confirmed.text
    response = client.post("/recommendations/revalidate", json={})
    assert response.status_code == 200, response.text
    assert all(
        r["status"] == "PENDING_REVIEW" and r["validation"]["eligible"]
        for r in response.json()
    )
    assert db.scalar(select(func.count()).select_from(Ledger)) == 0
    assert db.scalar(select(func.count()).select_from(Fill)) == 0
    assert db.scalar(select(func.count()).select_from(OrderIntent)) == 0
    assert ledger_state(db)["cash"] == 10000


def approve_two(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    rec.proposal = {**rec.proposal, "proposed_quantity": "2"}
    rec.validation = jsonable(
        validate(
            db,
            db.get(Security, rec.security_id),
            "BUY",
            rec.proposal,
            account_id=rec.account_id,
        )
    )
    decide(db, rec.id, DecisionIn(decision="APPROVED"))
    db.flush()
    return rec, db.scalar(select(OrderIntent))


def test_withdraw_releases_only_unexecuted_plan_and_keeps_partial_fill(db):
    rec, intent = approve_two(db)
    row = record(
        db,
        TransactionIn(
            account_id=rec.account_id,
            kind="BUY",
            symbol="CP.TO",
            executed_at=now() - timedelta(minutes=5),
            quantity=1,
            price=100,
            currency="CAD",
            idempotency_key=str(uuid4()),
            recommendation_id=rec.id,
        ),
    )
    assert reservations(db, rec.account_id)
    decide(
        db,
        rec.id,
        DecisionIn(
            decision="REJECTED", reason="Owner will not place the remaining unit"
        ),
    )
    db.flush()
    assert reservations(db, rec.account_id) == []
    assert db.get(Ledger, row.id) is not None
    assert db.scalar(select(Fill).where(Fill.ledger_id == row.id)) is not None
    assert ledger_state(db)["cash"] == 9900
    assert db.get(OrderIntent, intent.id) is not None


def test_working_broker_order_cannot_be_silently_closed_with_plan(db):
    rec, intent = approve_two(db)
    order(
        OrderIn(
            account_id=rec.account_id,
            symbol="CP.TO",
            side="BUY",
            order_type="LIMIT",
            quantity=2,
            limit_price=100,
            intent_id=intent.id,
            placed_at=now() - timedelta(minutes=10),
            broker_reference="Controlled working order",
        ),
        db,
    )
    with pytest.raises(DomainError, match="working broker order"):
        decide(
            db, rec.id, DecisionIn(decision="REJECTED", reason="Not placing remainder")
        )
    assert db.scalar(select(BrokerOrder)).status == "WORKING"
    assert not list(db.scalars(select(Ledger)))


def test_order_review_records_actual_check_without_a_fill_or_status_change(db, client):
    rec, intent = approve_two(db)
    result = order(
        OrderIn(
            account_id=rec.account_id,
            symbol="CP.TO",
            side="BUY",
            order_type="LIMIT",
            quantity=2,
            limit_price=100,
            intent_id=intent.id,
            placed_at=now() - timedelta(minutes=10),
            broker_reference="Controlled partial order",
        ),
        db,
    )
    row = db.get(BrokerOrder, result["id"])
    record(
        db,
        TransactionIn(
            account_id=rec.account_id,
            kind="BUY",
            symbol="CP.TO",
            executed_at=now() - timedelta(minutes=5),
            quantity=1,
            price=100,
            currency="CAD",
            idempotency_key=str(uuid4()),
            recommendation_id=rec.id,
            order_id=row.id,
        ),
    )
    response = client.post(
        f"/orders/{row.id}/review",
        json={"reason": "Checked broker: one unit remains working"},
    )
    assert response.status_code == 200, response.text
    details = next(
        o for o in client.get("/orders").json()["orders"] if o["id"] == row.id
    )
    assert Decimal(details["filled_quantity"]) == 1
    assert Decimal(details["remaining_quantity"]) == 1
    assert row.status == "PARTIAL"
    assert db.scalar(select(func.count()).select_from(Fill)) == 1
    assert ledger_state(db)["cash"] == 9900
    audit = db.scalar(
        select(AuditEvent).where(AuditEvent.event == "broker_order.reviewed")
    )
    assert audit.account_id == rec.account_id
    row.status = "CANCELLED"
    db.flush()
    assert (
        client.post(
            f"/orders/{row.id}/review", json={"reason": "Already cancelled at broker"}
        ).status_code
        == 422
    )
