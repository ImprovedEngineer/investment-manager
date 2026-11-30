from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from sqlalchemy import select, text
import pytest
from app.core import now, DomainError
from app.models import *
from app.schemas import *
from app.services.common import security, account
from app.services.portfolio import set_baseline, record, ledger_state, correct
from app.services.imports import csv_preview, csv_apply


def opening(db, cash="10000"):
    return set_baseline(
        db,
        BaselineIn(
            as_of=now() - timedelta(days=2),
            cash=cash,
            source="Controlled test opening",
            history_complete=True,
        ),
    )


def transaction(db, kind="BUY", **kwargs):
    values = dict(
        kind=kind, executed_at=now() - timedelta(days=1), idempotency_key=str(uuid4())
    )
    if kind in ("BUY", "SELL"):
        values.update(symbol="CP.TO", quantity="10", price="100", fee="1")
    values.update(kwargs)
    return record(db, TransactionIn(**values))


def test_average_cost_cash_partial_sell_dividend_fee_split(db):
    opening(db)
    transaction(db)
    transaction(
        db, quantity="10", price="120", fee="1", executed_at=now() - timedelta(hours=20)
    )
    transaction(
        db,
        "SELL",
        quantity="5",
        price="130",
        fee="1",
        executed_at=now() - timedelta(hours=18),
    )
    transaction(
        db,
        "DIVIDEND",
        symbol="CP.TO",
        amount="12.34",
        executed_at=now() - timedelta(hours=16),
    )
    transaction(db, "FEE", amount="2", executed_at=now() - timedelta(hours=14))
    transaction(
        db,
        "SPLIT",
        symbol="CP.TO",
        quantity="2",
        executed_at=now() - timedelta(hours=12),
    )
    state = ledger_state(db)
    pos = state["positions"][security(db, "CP.TO").id]
    assert pos["quantity"] == 30
    assert pos["cost"] == Decimal("1651.50")
    assert state["cash"] == Decimal("8457.34")
    assert state["realized"] == Decimal("98.50")
    assert state["dividends"] == Decimal("12.34")


def test_idempotency_conflict_and_no_oversell(db):
    opening(db)
    key = str(uuid4())
    stamp = now() - timedelta(hours=4)
    row = transaction(db, idempotency_key=key, executed_at=stamp)
    assert transaction(db, idempotency_key=key, executed_at=stamp).id == row.id
    with pytest.raises(DomainError, match="different transaction data"):
        transaction(db, quantity=11, idempotency_key=key, executed_at=stamp)
    with pytest.raises(DomainError, match="exceeds confirmed"):
        transaction(db, "SELL", quantity=11, executed_at=now())


def test_opening_is_not_fabricated_buy_and_prebaseline_rejected(db):
    set_baseline(
        db,
        BaselineIn(
            as_of=now() - timedelta(days=1),
            cash=None,
            source="Reported source",
            positions=[OpeningIn(symbol="CP.TO", quantity=3, average_cost=None)],
        ),
    )
    assert not list(db.scalars(select(Ledger)))
    state = ledger_state(db)
    assert state["cash"] is None
    assert state["positions"][security(db, "CP.TO").id]["cost"] is None
    with pytest.raises(DomainError, match="opening snapshot"):
        transaction(db, executed_at=now() - timedelta(days=2))


def test_reversals_append_and_validate_later_sales(db):
    opening(db)
    buy = transaction(db)
    transaction(db, "SELL", quantity=10, executed_at=now())
    with pytest.raises(DomainError, match="exceeds confirmed"):
        correct(db, buy.id, "Incorrect execution")


def test_reversal_keeps_original_record(db):
    opening(db)
    buy = transaction(db)
    correct(db, buy.id, "Duplicate manually entered record")
    assert ledger_state(db)["cash"] == 10000
    assert db.get(Ledger, buy.id).quantity == 10
    assert db.scalar(select(Correction).where(Correction.ledger_id == buy.id))


def test_duplicate_csv_preview_and_apply_are_idempotent(db):
    opening(db)
    text = "kind,executed_at,symbol,quantity,price,amount,fee,currency,reference\nBUY,2026-11-01T12:00:00-05:00,CP.TO,2,100,0,0,CAD,fixture-import\n"
    # Use relative fixture date to keep execution after the opening baseline.
    text = text.replace(
        "2026-11-01T12:00:00-05:00", (now() - timedelta(hours=2)).isoformat()
    )
    first = csv_preview(db, text, {})
    assert first.report["rows"][0]["status"] == "READY"
    assert csv_preview(db, text, {}).id == first.id
    csv_apply(db, first)
    csv_apply(db, first)
    assert len(list(db.scalars(select(Ledger)))) == 1
    assert ledger_state(db)["cash"] == 9800
    second = csv_preview(db, text + "\n", {})
    assert second.report["rows"][0]["status"] == "DUPLICATE"


@pytest.mark.parametrize("replacement", ["USD", "UNKNOWN"])
def test_invalid_csv_never_imports(db, replacement):
    opening(db)
    text = (
        "type,date,symbol,quantity,price,currency\nBUY,2026-01-01,CP.TO,2,100,"
        + replacement
    )
    batch = csv_preview(db, text, {})
    assert batch.report["rows"][0]["status"] == "INVALID"
    with pytest.raises(DomainError):
        csv_apply(db, batch)
    assert not list(db.scalars(select(Ledger)))


def test_migration_constraints_and_immutability(db):
    assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0006"
    opening(db)
    row = transaction(db)
    db.commit()
    with pytest.raises(Exception, match="immutable"):
        db.execute(text("UPDATE ledger SET quantity=99 WHERE id=:id"), {"id": row.id})


def test_fee_entered_as_purchase_total_can_be_corrected_without_duplicate_shares(db):
    set_baseline(
        db,
        BaselineIn(
            as_of=now() - timedelta(days=2),
            cash="2191.03",
            positions=[
                OpeningIn(symbol="VFV.TO", quantity="27", average_cost="185.81")
            ],
            source="Controlled opening with existing ETF shares",
        ),
    )
    old = record(
        db,
        TransactionIn(
            kind="BUY",
            symbol="VFV.TO",
            executed_at=now() - timedelta(days=1),
            quantity="11",
            price="182.84",
            fee="2011.24",
            idempotency_key=str(uuid4()),
        ),
    )
    assert ledger_state(db)["cash"] == Decimal("-1831.45")
    correct(db, old.id, "Purchase total was mistakenly entered as a separate fee")
    fixed = record(
        db,
        TransactionIn(
            kind="BUY",
            symbol="VFV.TO",
            executed_at=old.executed_at,
            quantity="11",
            price="182.84",
            fee="0",
            settlement_amount="2011.24",
            idempotency_key=str(uuid4()),
            note="Owner confirmed the total paid; no additional charge",
        ),
    )
    state = ledger_state(db)
    position = state["positions"][security(db, "VFV.TO").id]
    assert state["cash"] == Decimal("179.79")
    assert position["quantity"] == 38 and position["cost"] == Decimal("7028.11")
    assert db.get(Ledger, old.id).fee == Decimal("2011.24")
    assert db.scalar(select(Correction).where(Correction.ledger_id == old.id))
    assert fixed.fee == 0
    assert (
        len(list(db.scalars(select(Fill)))) == 2
    )  # One old, corrected record and one effective fill.
