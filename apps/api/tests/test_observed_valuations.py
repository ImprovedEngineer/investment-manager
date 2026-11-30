"""Missing historical prices never turn today's quotes into fabricated history."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import exchange_calendars as xc
import pandas as pd
import pytest
from sqlalchemy import select, func

from app.models import AccountValuation, Bar, Baseline, Correction, Fill, Ledger, OpeningPosition, Quote, Snapshot
from app.services.common import account, security
from app.services.observed_valuations import capture_observed_valuations
from app.services.performance import performance, measurement_summary

DAYS = [date(2026, 10, 5), date(2026, 10, 6), date(2026, 10, 7)]


def close(day):
    return xc.get_calendar("XTSE").session_close(pd.Timestamp(day)).to_pydatetime()


def setup(db, *, cash="10", quantity="1000000"):
    acct = account(db)
    acct.strategy_profile, acct.account_type = "CRYPTO", "CRYPTO"
    acct.fractional_shares = True
    sec = security(db, "SHIB-CAD", create=True)
    sec.asset_class, sec.kind, sec.verified = "CRYPTO", "CRYPTOCURRENCY", True
    base = Baseline(account_id=acct.id, as_of=close(DAYS[0])-timedelta(days=1), cash=Decimal(cash), source="Observed opening")
    db.add(base)
    db.flush()
    if Decimal(quantity):
        db.add(OpeningPosition(baseline_id=base.id, security_id=sec.id, quantity=Decimal(quantity), average_cost=None))
    benchmark = security(db, "VFV.TO", create=True)
    for day, price in zip(DAYS, [100, 105, 110]):
        db.add(Bar(security_id=benchmark.id, session=day, open=price, high=price, low=price,
            close=price, adjusted_close=price, volume=100000))
    db.flush()
    return acct, sec


def quote(db, sec, stamp, price=".00001", age=1, retrieved_at=None):
    row = db.scalar(select(Quote).where(Quote.security_id == sec.id))
    values = dict(price=Decimal(price), as_of=stamp-timedelta(minutes=age),
        retrieved_at=retrieved_at or stamp-timedelta(seconds=30), source_url="https://example.test/actual-quote")
    if row:
        for key, value in values.items():
            setattr(row, key, value)
    else:
        db.add(Quote(security_id=sec.id, **values))
    db.flush()


def capture(db, monkeypatch, stamp):
    monkeypatch.setattr("app.services.observed_valuations.now", lambda: stamp)
    result = capture_observed_valuations(db)
    db.flush()
    return result


def flow(db, acct, kind="DEPOSIT", amount="5", stamp=None):
    row = Ledger(account_id=acct.id, kind=kind, amount=Decimal(amount), executed_at=stamp,
        currency=acct.currency, idempotency_key=str(uuid4()), payload_hash="controlled-observed-flow")
    db.add(row)
    db.flush()
    return row


def test_two_real_observed_days_start_a_forward_window_without_shib_history(db, monkeypatch):
    acct, sec = setup(db)
    for day, price in zip(DAYS[:2], [".00001", ".00002"]):
        stamp = close(day)+timedelta(minutes=30)
        quote(db, sec, stamp, price)
        assert capture(db, monkeypatch, stamp)[0]["complete"]
    db.expire_all()
    result = performance(db, acct)
    assert not list(db.scalars(select(Bar).where(Bar.security_id == sec.id)))
    assert not list(db.scalars(select(Snapshot)))
    assert result["valuation_method"] == "OBSERVED_QUOTES"
    assert result["marks"] == 2 and result["twr"] == Decimal(".5")
    assert result["benchmark_value"] == Decimal("21")
    assert result["opportunity_gap"] == Decimal("9")
    assert result["measurement_health"]["missing_history_symbols"] == ["SHIB-CAD"]
    assert result["from_at"] == close(DAYS[0])+timedelta(minutes=30)
    assert "forward window" in " ".join(result["limitations"])


@pytest.mark.parametrize("damage", ["missing", "stale", "future_price", "future_retrieval"])
def test_actual_quote_freshness_is_required_for_every_holding(db, monkeypatch, damage):
    acct, sec = setup(db)
    stamp = close(DAYS[0])+timedelta(minutes=30)
    if damage != "missing":
        quote(db, sec, stamp, age=31 if damage == "stale" else -1 if damage == "future_price" else 1,
            retrieved_at=stamp+timedelta(seconds=1) if damage == "future_retrieval" else None)
    result = capture(db, monkeypatch, stamp)
    assert not result[0]["complete"] and result[0]["value"] is None
    row = db.scalar(select(AccountValuation))
    assert "SHIB-CAD" in row.blocking_reasons[0]
    assert performance(db, acct)["twr"] is None


def test_small_balance_is_never_omitted_to_make_nav_complete(db, monkeypatch):
    acct, sec = setup(db, quantity="1")
    eth = security(db, "ETH-CAD", create=True)
    eth.asset_class, eth.verified = "CRYPTO", True
    base = db.scalar(select(Baseline).where(Baseline.account_id == acct.id))
    db.add(OpeningPosition(baseline_id=base.id, security_id=eth.id, quantity=1, average_cost=None))
    stamp = close(DAYS[0])+timedelta(minutes=30)
    quote(db, eth, stamp, "3000")
    result = capture(db, monkeypatch, stamp)
    assert not result[0]["complete"]
    row = db.scalar(select(AccountValuation))
    assert len(row.evidence["components"]) == 2
    assert any("SHIB-CAD" in reason for reason in row.blocking_reasons)


def test_unverified_listing_cannot_value_the_account_from_a_quote_alone(db, monkeypatch):
    acct, sec = setup(db)
    sec.verified = False
    stamp = close(DAYS[0])+timedelta(minutes=30)
    quote(db, sec, stamp)
    result = capture(db, monkeypatch, stamp)
    assert not result[0]["complete"]
    assert any("listing and quote currency" in reason for reason in result[0]["blockers"])


def test_intraday_crypto_quote_is_not_compared_to_a_stale_etf_close(db, monkeypatch):
    acct, sec = setup(db)
    stamp = close(DAYS[0])-timedelta(hours=2)
    quote(db, sec, stamp)
    assert capture(db, monkeypatch, stamp)[0]["complete"]
    result = performance(db, acct)
    assert result["twr"] is None and result["benchmark_value"] is None
    health = result["measurement_health"]
    assert health["observed_complete_marks"] == 1
    assert health["comparable_observed_marks"] == 0
    assert health["method"] == "OBSERVED_QUOTES"
    assert "Actual delayed quote times" in health["convention"]
    assert "market is closed" in health["convention"]
    assert "market is open" in " ".join(health["blockers"])


def test_duplicate_quote_inputs_do_not_create_new_performance_samples(db, monkeypatch):
    acct, sec = setup(db)
    stamp = close(DAYS[0])+timedelta(minutes=30)
    quote(db, sec, stamp)
    capture(db, monkeypatch, stamp)
    capture(db, monkeypatch, stamp+timedelta(minutes=1))
    assert db.scalar(select(func.count()).select_from(AccountValuation)) == 1
    quote(db, sec, stamp+timedelta(minutes=2), ".00002")
    capture(db, monkeypatch, stamp+timedelta(minutes=2))
    result = performance(db, acct)
    assert result["marks"] == 1 and result["twr"] is None


def test_current_prices_cannot_be_written_as_a_past_observation(db, monkeypatch):
    acct, sec = setup(db)
    stamp = close(DAYS[0])+timedelta(minutes=30)
    monkeypatch.setattr("app.services.observed_valuations.now", lambda: stamp)
    with pytest.raises(ValueError, match="backfilled"):
        capture_observed_valuations(db, at=stamp-timedelta(days=1))
    assert not list(db.scalars(select(AccountValuation)))


def test_intraday_external_flow_does_not_become_invented_time_weighted_return(db, monkeypatch):
    acct, sec = setup(db)
    first = close(DAYS[0])+timedelta(minutes=30)
    quote(db, sec, first)
    capture(db, monkeypatch, first)
    flow(db, acct, stamp=close(DAYS[1])-timedelta(hours=1))
    last = close(DAYS[1])+timedelta(minutes=30)
    quote(db, sec, last, ".00002")
    capture(db, monkeypatch, last)
    result = performance(db, acct)
    assert result["twr"] is None
    assert result["net_external_flows"] == 5
    assert result["benchmark_value"] == 26


def test_corrected_account_facts_invalidate_wrong_observed_marks_without_deleting_them(db, monkeypatch):
    acct, sec = setup(db)
    entry = flow(db, acct, stamp=close(DAYS[0])-timedelta(hours=1))
    first = close(DAYS[0])+timedelta(minutes=30)
    quote(db, sec, first)
    capture(db, monkeypatch, first)
    db.add(Correction(ledger_id=entry.id, reason="Duplicate deposit excluded from account facts"))
    db.flush()
    last = close(DAYS[1])+timedelta(minutes=30)
    quote(db, sec, last, ".00002")
    capture(db, monkeypatch, last)
    result = performance(db, acct)
    assert result["marks"] == 1 and result["twr"] is None
    assert result["measurement_health"]["invalidated_observed_marks"] == 1
    assert db.scalar(select(func.count()).select_from(AccountValuation)) == 2


def test_complete_historical_closes_remain_a_separate_preferred_series(db, monkeypatch):
    acct, sec = setup(db)
    for day, value in zip(DAYS[:2], [100, 110]):
        db.add(Snapshot(account_id=acct.id, session=day, valuation_at=close(day),
            value=value, cash=10, net_contributions=0, complete=True))
        stamp = close(day)+timedelta(minutes=30)
        quote(db, sec, stamp, ".00002")
        capture(db, monkeypatch, stamp)
    result = performance(db, acct)
    assert result["valuation_method"] == "HISTORICAL_CLOSES"
    assert result["twr"] == Decimal(".1")
    assert len(list(db.scalars(select(Snapshot)))) == 2


def test_effective_execution_scorecard_excludes_corrected_fill(db):
    acct = account(db)
    sec = security(db, "CP.TO", create=True)
    entries = []
    for _ in range(2):
        row = Ledger(account_id=acct.id, security_id=sec.id, kind="BUY", quantity=1, price=100,
            amount=0, fee=0, executed_at=__import__("app.core", fromlist=["now"]).now(),
            idempotency_key=str(uuid4()), payload_hash="controlled-fill", currency="CAD")
        db.add(row)
        db.flush()
        db.add(Fill(ledger_id=row.id))
        entries.append(row)
    db.add(Correction(ledger_id=entries[0].id, reason="Original replaced with corrected receipt"))
    db.flush()
    score = measurement_summary(db, [])["decision_scorecard"]
    assert score["fills_recorded"] == 1
    assert score["saved_fill_records"] == 2
    assert score["corrected_fill_records"] == 1
