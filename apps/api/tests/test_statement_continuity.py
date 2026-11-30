"""Repeated confirmations preserve known history without filling unknown gaps."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core import DomainError, now
from app.models import Ledger, Reconciliation
from app.schemas import BaselineIn, OpeningIn, StatementIn, TransactionIn
from app.services.common import account, security
from app.services.portfolio import ledger_state, portfolio, record, record_statement, set_baseline


def opening(db, complete=True):
    return set_baseline(db, BaselineIn(
        as_of=now() - timedelta(days=3), cash="1000", history_complete=complete,
        reported_equity="1200", source="Controlled original statement",
        positions=[OpeningIn(symbol="CP.TO", quantity=2, average_cost="90")],
    ))


def statement(db, **changes):
    values = dict(as_of=now(), cash="1000", orders_verified=True,
                  positions=[dict(symbol="CP.TO", quantity=2)], source="Owner checked unchanged broker facts")
    values.update(changes)
    return record_statement(db, StatementIn(**values))


def test_unchanged_statement_does_not_create_false_history_gap_or_discard_basis(db):
    opening(db)
    row = statement(db)
    state = ledger_state(db)
    assert not row.history_gap and account(db).history_complete
    assert state["positions"][security(db, "CP.TO").id]["cost"] == Decimal("180")
    assert not list(db.scalars(select(Ledger)))


def test_unchanged_statement_keeps_preexisting_unknown_history_unknown(db):
    opening(db, complete=False)
    row = statement(db, history_complete=True)
    assert not row.history_gap and not account(db).history_complete


def test_changed_statement_requires_acknowledgement_and_retains_real_gap(db):
    opening(db)
    with pytest.raises(DomainError, match="reconstruction"):
        statement(db, cash="1100")
    row = statement(db, cash="1100", acknowledge_history_gap=True, history_complete=True)
    assert row.history_gap and not account(db).history_complete
    assert not list(db.scalars(select(Ledger)))


def test_statement_matching_confirmed_ledger_keeps_continuity(db):
    opening(db)
    record(db, TransactionIn(kind="BUY", symbol="CP.TO", price="100", quantity="1",
                            executed_at=now() - timedelta(days=1), idempotency_key=str(uuid4())))
    row = statement(db, cash="900", positions=[dict(symbol="CP.TO", quantity=3)])
    assert not row.history_gap and account(db).history_complete
    assert ledger_state(db)["positions"][security(db, "CP.TO").id]["cost"] == 280
    # Repeated per-share averages cannot erode the original exact total cost.
    row = statement(db, cash="900", positions=[dict(symbol="CP.TO", quantity=3)])
    assert not row.history_gap
    assert ledger_state(db)["positions"][security(db, "CP.TO").id]["cost"] == 280


def test_confirmation_without_total_does_not_reassert_old_broker_equity(db):
    base = opening(db)
    acct = account(db)
    db.add(Reconciliation(account_id=acct.id, as_of=now(), reported_cash=1000,
                          reported_equity=None, positions_match=True, orders_verified=True,
                          note="Owner checked cash, shares, and no working orders"))
    db.flush()
    view = portfolio(db)
    assert view["cash_verified"] and view["orders_verified"]
    assert view["order_verification_as_of"] is not None
    assert view["confirmed_equity"] is None and view["confirmed_equity_as_of"] is None
    assert view["last_reported_equity"] == 1200
    assert view["last_reported_equity_as_of"] == base.as_of
