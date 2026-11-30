"""Performance claims require observed cash-flow and currency boundaries."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import exchange_calendars as xc
import pandas as pd
import pytest
from sqlalchemy import select

from app.core import now
from app.models import (
    Account,
    AccountStatement,
    Bar,
    Baseline,
    Correction,
    FxRate,
    Job,
    Ledger,
    Snapshot,
    Usage,
)
from app.services.common import account, security
from app.services.performance import performance, measurement_summary


DAYS = [date(2026, 10, 5), date(2026, 10, 6), date(2026, 10, 7)]


def close(day):
    return xc.get_calendar("XTSE").session_close(pd.Timestamp(day)).to_pydatetime()


def setup(db, values=(10000, 11000), prices=(100, 105), currency="CAD", crypto=False):
    acct = account(db)
    acct.currency = currency
    acct.strategy_profile = "CRYPTO" if crypto else "CORE_ACTIVE"
    db.add(Baseline(account_id=acct.id, as_of=close(DAYS[0]) - timedelta(days=1), cash=10000, source="Observed opening"))
    symbol = "VFV.TO" if currency == "CAD" else "SPY"
    sec = security(db, symbol, create=True)
    for day, value, price in zip(DAYS, values, prices):
        db.add(Snapshot(account_id=acct.id, session=day, valuation_at=close(day), value=value, cash=value, net_contributions=0, complete=True, benchmark=999))
        db.add(Bar(security_id=sec.id, session=day, open=price, high=price, low=price, close=price, adjusted_close=price, volume=100000))
    db.flush()
    return acct


def flow(db, acct, kind, amount=0, stamp=None, **kwargs):
    entry = Ledger(account_id=acct.id, kind=kind, amount=amount, executed_at=stamp or close(DAYS[1]), currency=acct.currency, idempotency_key=str(uuid4()), payload_hash="test", **kwargs)
    db.add(entry)
    db.flush()
    return entry


def charge(db, amount, stamp, account_id=None, unresolved=False):
    job = Job(kind="ADVISOR", resource=str(uuid4()), idempotency_key=str(uuid4()), params={"account_id": account_id})
    db.add(job)
    db.flush()
    db.add(Usage(job_id=job.id, context_hash=str(uuid4()), model="fixture", status="UNKNOWN" if unresolved else "COMPLETE", reserved_usd=amount, actual_usd=None if unresolved else amount, created_at=stamp, pricing={}))
    db.flush()


def test_actual_sp500_benchmark_and_broker_fee_not_subtracted_twice(db):
    acct = setup(db)
    flow(db, acct, "FEE", amount=10, stamp=close(DAYS[1]) - timedelta(hours=1))
    result = performance(db, acct, 500000)
    assert result["benchmark_symbol"] == "VFV.TO"
    assert result["twr"] == Decimal(".1")
    assert result["benchmark_return"] == Decimal(".05")
    assert result["benchmark_value"] == Decimal("10500")
    assert result["broker_gain"] == Decimal("1000")
    assert result["opportunity_gap"] == Decimal("500")
    assert result["ending_value"] == 11000  # Live NAV and fees do not rewrite a stored mark.


def test_deposit_at_observed_boundary_links_true_twr_and_funded_benchmark(db):
    acct = setup(db, values=(10000, 16000, 17600), prices=(100, 110, 121))
    flow(db, acct, "DEPOSIT", amount=5000, stamp=close(DAYS[1]))
    result = performance(db, acct)
    assert result["twr"] == Decimal(".21")  # 10% then 10%, not a 76% first/last claim.
    assert result["net_external_flows"] == 5000
    assert result["broker_gain"] == 2600
    assert result["benchmark_value"] == 17600
    assert result["opportunity_gap"] == 0


def test_intraday_deposit_withholds_twr_but_has_investable_closing_benchmark(db):
    acct = setup(db, values=(10000, 16000), prices=(100, 110))
    flow(db, acct, "DEPOSIT", amount=5000, stamp=close(DAYS[1]) - timedelta(hours=2))
    result = performance(db, acct)
    assert result["twr"] is None
    assert result["observed_max_drawdown"] is None
    assert result["broker_gain"] == 1000
    assert result["benchmark_value"] == 16000
    assert "next market close" in result["benchmark_method"]


def test_intraday_withdrawal_does_not_invent_executable_close_or_leverage(db):
    acct = setup(db, values=(10000, 6000), prices=(100, 110))
    flow(db, acct, "WITHDRAWAL", amount=5000, stamp=close(DAYS[1]) - timedelta(hours=2))
    result = performance(db, acct)
    assert result["twr"] is None
    assert result["benchmark_value"] is None
    assert result["opportunity_gap"] is None
    assert result["broker_gain"] == 1000


def test_unknown_statement_gap_restarts_prospective_window(db):
    acct = setup(db, values=(10000, 16000, 17600), prices=(100, 110, 121))
    db.add(AccountStatement(account_id=acct.id, as_of=close(DAYS[1]) - timedelta(hours=1), cash=16000, reported_equity=16000, source="New facts, missing activity", orders_verified=True, history_gap=True, content_hash=str(uuid4())))
    result = performance(db, acct)
    assert result["from_date"] == DAYS[1]
    assert result["twr"] == Decimal(".1")
    assert result["benchmark_value"] == 17600
    assert not result["history"][0]["in_measurement_window"]
    assert result["marks"] == 2


def test_new_gap_after_last_mark_requires_new_marks(db):
    acct = setup(db)
    db.add(AccountStatement(account_id=acct.id, as_of=close(DAYS[2]), cash=20000, source="Unexplained newer balance", orders_verified=True, history_gap=True, content_hash=str(uuid4())))
    result = performance(db, acct)
    assert result["marks"] == 0
    assert result["twr"] is None
    assert result["benchmark_value"] is None


def test_security_transfer_book_cost_is_not_assumed_market_value(db):
    acct = setup(db, values=(10000, 16000))
    sec = security(db, "CP.TO", create=True)
    flow(db, acct, "TRANSFER_IN", quantity=5, price=100, security_id=sec.id)
    result = performance(db, acct)
    assert result["twr"] is None
    assert result["broker_gain"] is None
    assert result["benchmark_value"] is None


def test_corrected_deposit_is_not_external_flow(db):
    acct = setup(db)
    entry = flow(db, acct, "DEPOSIT", amount=5000, stamp=close(DAYS[1]) - timedelta(hours=1))
    db.add(Correction(ledger_id=entry.id, reason="Duplicate deposit"))
    result = performance(db, acct)
    assert result["twr"] == Decimal(".1")
    assert result["net_external_flows"] == 0


def test_latest_completed_benchmark_session_must_exist(db):
    acct = setup(db)
    sec = security(db, "VFV.TO")
    missing = db.scalar(select(Bar).where(Bar.security_id == sec.id, Bar.session == DAYS[1]))
    db.delete(missing)
    result = performance(db, acct)
    assert result["twr"] == Decimal(".1")
    assert result["benchmark_return"] is None
    assert result["benchmark_value"] is None  # Neither old bar nor legacy snapshot 999 fills the gap.


def test_crypto_also_measures_against_sp500_not_bitcoin(db):
    acct = setup(db, crypto=True)
    result = performance(db, acct)
    assert result["benchmark_symbol"] == "VFV.TO"
    assert result["benchmark_return"] == Decimal(".05")


def test_usd_direct_api_cost_is_separate_and_net_gap_requires_shared_allocation(db):
    acct = setup(db, currency="USD")
    charge(db, Decimal("2"), close(DAYS[1]) - timedelta(hours=2), account_id=acct.id)
    result = performance(db, acct)
    assert result["broker_gain"] == 1000
    assert result["after_direct_api_gap"] == 498
    assert result["all_in_opportunity_gap"] == 498
    charge(db, Decimal("3"), close(DAYS[1]) - timedelta(hours=1))
    result = performance(db, acct)
    assert result["costs"]["account_api_usd"] == 2
    assert result["costs"]["shared_api_usd"] == 3
    assert result["after_direct_api_gap"] == 498
    assert result["all_in_opportunity_gap"] is None


def test_current_fx_is_not_used_to_invent_historical_cad_api_expense(db):
    acct = setup(db)
    charge(db, Decimal("2"), close(DAYS[1]) - timedelta(hours=2), account_id=acct.id)
    db.add(FxRate(base="USD", quote="CAD", rate=Decimal("1.40"), as_of=now(), source_url="https://example.test/current-fx"))
    result = performance(db, acct)
    assert result["costs"]["account_api_usd"] == 2
    assert result["costs"]["account_api_in_account_currency"] is None
    assert result["all_in_opportunity_gap"] is None


def test_unknown_api_cost_blocks_all_in_claim(db):
    acct = setup(db, currency="USD")
    charge(db, Decimal("2"), close(DAYS[1]) - timedelta(hours=2), account_id=acct.id, unresolved=True)
    result = performance(db, acct)
    assert result["costs"]["unresolved_account_requests"] == 1
    assert result["all_in_opportunity_gap"] is None


def test_return_drawdown_removes_deposit_growth(db):
    acct = setup(db, values=(10000, 18000, 16200), prices=(100, 90, 81))
    flow(db, acct, "DEPOSIT", amount=9000, stamp=close(DAYS[1]))
    result = performance(db, acct)
    assert result["twr"] == Decimal("-.19")
    assert result["observed_max_drawdown"] == Decimal("-.19")
    assert result["benchmark_observed_max_drawdown"] == Decimal("-.19")


def test_consolidated_does_not_invent_return_or_fx_and_costs_shown_once(db):
    acct = account(db)
    charge(db, Decimal("2"), now() - timedelta(minutes=2), account_id=acct.id)
    charge(db, Decimal("3"), now() - timedelta(minutes=1))
    summary = measurement_summary(db, [])
    assert summary["consolidated_return"] is None
    assert summary["api_cost_usd"] == 5
    assert summary["api_cost_cad"] is None
    assert summary["decision_scorecard"]["simulated_profit"] is None
