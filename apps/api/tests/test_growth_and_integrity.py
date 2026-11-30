from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
import pandas as pd
import exchange_calendars as xc
import pytest
from sqlalchemy import select
from app.core import now, DomainError
from app.models import Bar, EvidenceCheck, Reconciliation, Snapshot, Ledger
from app.schemas import BaselineIn, TransactionIn
from app.services.common import security, account, audit, override_active
from app.services.portfolio import set_baseline, portfolio, record
from app.services.risk import validate
from app.services.market import completed_session, refresh
from app.workers.runner import revalue


def test_growth_replenishment_uses_allocation_and_no_technical_stop(db):
    sec = security(db, "VFV.TO")
    sec.verified = True
    sec.kind = "ETF"
    sec.asset_class = "ETF"
    expected = completed_session()
    dates = xc.get_calendar("XTSE").sessions_in_range(
        pd.Timestamp(expected) - pd.Timedelta(days=40), pd.Timestamp(expected)
    )[-20:]
    for day in dates:
        db.add(
            Bar(
                security_id=sec.id,
                session=day.date(),
                open=100,
                high=101,
                low=99,
                close=100,
                adjusted_close=100,
                volume=1000000,
                source="TEST",
            )
        )
    set_baseline(
        db,
        BaselineIn(
            as_of=now() - timedelta(days=1),
            cash=10000,
            source="Controlled test snapshot",
        ),
    )
    db.add(
        Reconciliation(
            account_id=account(db).id,
            as_of=now(),
            reported_cash=10000,
            reported_equity=10000,
            positions_match=True,
            orders_verified=True,
            note="Controlled verification",
        )
    )
    db.add(
        EvidenceCheck(
            security_id=sec.id,
            session=expected,
            independent_close=100,
            source_url="https://example.com/independent",
            news_reviewed=True,
            next_event=None,
            spread_pct=".1",
            note="ETF evidence review; earnings not applicable",
        )
    )
    result = validate(db, sec, "BUY", {})
    assert result["eligible"] and Decimal(result["quantity"]) == 80
    assert (
        result["stop"] is None
        and result["target"] is None
        and result["potential_loss"] is None
    )
    assert result["capital_required"] == Decimal("8024")
    assert not list(db.scalars(select(Ledger)))


def test_override_decisions_preserve_frozen_source_terms(db):
    sec = security(db, "CP.TO")
    assert not override_active(db, sec.id, {"Notes": "Protection unresolved"})
    frozen = {"Notes": "USER OVERRIDE since original date"}
    assert override_active(db, sec.id, frozen)
    audit(
        db,
        "position.override",
        sec.id,
        active=False,
        reason="Explicit reviewed ending of override",
    )
    assert not override_active(db, sec.id, frozen)
    assert frozen["Notes"] == "USER OVERRIDE since original date"


def test_share_class_aliases_do_not_create_two_securities(db):
    first = security(db, "BBD.B.TO", create=True)
    assert first.symbol == "BBD-B.TO"
    assert security(db, "BBD-B.TO", create=True).id == first.id


def test_currency_is_verified_before_caching_prices(db, monkeypatch):
    import app.services.market as market

    monkeypatch.setattr(market, "retry", lambda call: call())
    provider = SimpleNamespace(
        information=lambda symbol: {"currency": "USD"},
        history=lambda symbol: pytest.fail("Must not fetch mislabeled CAD prices"),
    )
    with pytest.raises(DomainError, match="CAD"):
        refresh(db, "CP.TO", provider=provider)
    assert not list(db.scalars(select(Bar)))


def test_completed_mark_does_not_backdate_new_opening_snapshot(db):
    set_baseline(
        db,
        BaselineIn(
            as_of=now(), cash=10000, source="Opening after last completed close"
        ),
    )
    revalue(db)
    assert not list(db.scalars(select(Snapshot)))


def test_financial_precision_rejects_silent_rounding():
    with pytest.raises(ValueError):
        TransactionIn(
            kind="BUY",
            symbol="CP.TO",
            quantity="1.000000001",
            price=100,
            executed_at=now(),
            idempotency_key="precision-fixture",
        )


def test_nonadjacent_marks_do_not_claim_daily_or_monthly_profit(db):
    from app.services.portfolio import performance

    acct = account(db)
    last = completed_session()
    first = xc.get_calendar("XTSE").previous_session(pd.Timestamp(last))
    first = xc.get_calendar("XTSE").previous_session(first).date()
    for day, value in [(first, 10000), (last, 11000)]:
        db.add(
            Snapshot(
                account_id=acct.id,
                session=day,
                value=value,
                cash=value,
                net_contributions=0,
                benchmark=value / 100,
                complete=True,
            )
        )
    result = performance(db, acct, Decimal(11000))
    assert result["daily_pnl"] is None
    assert result["monthly_pnl"] is None
    assert result["twr"] == Decimal(".1")
