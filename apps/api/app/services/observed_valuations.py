"""Append actual quote-time marks; never repair past prices with today's quote."""

from datetime import timedelta, timezone
from decimal import Decimal

import exchange_calendars as xc
import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..core import digest, jsonable, now
from ..models import Account, AccountValuation, Bar, FxRate, Quote, Reconciliation, Security

ZERO = Decimal(0)
METHOD = "OBSERVED_QUOTES"


def state_fingerprint(state):
    """Only actual quantities/cash affect NAV; book-cost changes do not."""
    def number(value):
        return None if value is None else format(Decimal(value).normalize(), "f")
    return digest(dict(cash=number(state["cash"]), positions={
        key: number(value["quantity"]) for key, value in sorted(state["positions"].items())
        if value["quantity"]
    }))


def benchmark_boundary(db, currency, stamp):
    """A daily ETF close is comparable only while its market is closed.

    An intraday crypto mark cannot quietly substitute yesterday's ETF close for
    a simultaneous benchmark observation. The after-market weekday run creates
    comparable anchors without needing a fabricated intraday total-return index.
    """
    symbol = "VFV.TO" if currency == "CAD" else "SPY"
    calendar = xc.get_calendar("XTSE" if currency == "CAD" else "XNYS")
    sessions = calendar.sessions_in_range(
        pd.Timestamp(stamp.date() - timedelta(days=15)), pd.Timestamp(stamp.date())
    )
    completed = []
    for day in sessions:
        opening = calendar.session_open(day).to_pydatetime()
        closing = calendar.session_close(day).to_pydatetime()
        if opening <= stamp < closing:
            return dict(symbol=symbol, comparable=False, session=None,
                reason="The benchmark market is open; a simultaneous ETF total-return mark is unavailable. Capture a new observed mark after its close.")
        if closing <= stamp:
            completed.append(day.date())
    session = completed[-1] if completed else None
    bar = db.scalar(select(Bar).join(Security).where(
        Security.symbol == symbol, Bar.session == session
    )) if session else None
    if not bar or bar.adjusted_close is None or bar.adjusted_close <= ZERO:
        return dict(symbol=symbol, comparable=False, session=session,
            reason="The latest completed S&P 500 ETF close is missing.")
    return dict(symbol=symbol, comparable=True, session=session,
        reason="Latest completed ETF total-return close carried while its market is closed.",
        source_url=f"https://finance.yahoo.com/quote/{symbol}/history/")


def capture_observed_valuations(db, *, at=None, job_id=None):
    """Save every crypto holding at actual fresh quote times, including dust.

    This is a marked valuation of recorded holdings, not a new broker statement,
    execution or affirmation of broker verification. Account confirmation age and
    source timestamps are explicit evidence. Missing/stale quotes remain failures.
    """
    from .portfolio import ledger_state, fx_rate

    clock = now()
    stamp = at or clock
    if stamp.tzinfo is None:
        raise ValueError("Observed valuations require an aware timestamp")
    stamp = stamp.astimezone(timezone.utc)
    if not clock - timedelta(minutes=5) <= stamp <= clock:
        raise ValueError("Observed valuations cannot be backfilled or future-dated")
    results = []
    for acct in db.scalars(select(Account).where(Account.strategy_profile == "CRYPTO")):
        state = ledger_state(db, at=stamp, account_id=acct.id)
        source = state["statement"] or state["baseline"]
        blockers, components = [], []
        value = state["cash"]
        if source is None or value is None:
            blockers.append("A dated opening or account statement with known cash is required.")
        if value is not None and value < ZERO:
            blockers.append("Recorded cash is negative; reconcile funding before establishing an observed valuation.")
        confirmation = db.scalar(select(Reconciliation).where(
            Reconciliation.account_id == acct.id, Reconciliation.as_of <= stamp
        ).order_by(Reconciliation.as_of.desc()).limit(1))
        confirmed_at = max((row.as_of for row in (source, confirmation) if row), default=None)
        for key, position in state["positions"].items():
            if not position["quantity"]:
                continue
            sec = db.get(Security, key)
            quote = db.scalar(select(Quote).where(Quote.security_id == key))
            valid_quote = bool(quote and quote.price > ZERO and stamp - timedelta(minutes=30) <= quote.as_of <= stamp
                and quote.retrieved_at <= stamp)
            rate = fx_rate(db, sec.currency, acct.currency, stamp)
            valid_fx = rate is not None and rate > ZERO
            valid_listing = bool(sec.verified)
            component = dict(symbol=sec.symbol, security_id=key, quantity=position["quantity"],
                quote_currency=sec.currency, account_currency=acct.currency,
                price=quote.price if quote else None, quote_at=quote.as_of if quote else None,
                retrieved_at=quote.retrieved_at if quote else None,
                source_url=quote.source_url if quote else None, fx_rate=rate,
                listing_verified=valid_listing, usable=valid_quote and valid_fx and valid_listing)
            if sec.currency != acct.currency:
                fx = db.scalar(select(FxRate).where(FxRate.base == sec.currency, FxRate.quote == acct.currency,
                    FxRate.as_of >= stamp-timedelta(days=5), FxRate.as_of <= stamp))
                if fx is None:
                    fx = db.scalar(select(FxRate).where(FxRate.base == acct.currency, FxRate.quote == sec.currency,
                        FxRate.as_of >= stamp-timedelta(days=5), FxRate.as_of <= stamp))
                component["fx_observation"] = dict(base=fx.base,quote=fx.quote,as_of=fx.as_of,source_url=fx.source_url) if fx else None
            components.append(component)
            if not valid_listing:
                blockers.append(f"{sec.symbol}: verify the instrument listing and quote currency before using its quote in account valuation.")
            if not valid_quote:
                blockers.append(f"{sec.symbol}: obtain a genuine quote no more than 30 minutes old; historical bars or today's fetch time cannot supply a missing quote timestamp.")
            if not valid_fx:
                blockers.append(f"{sec.symbol}: a dated {sec.currency}/{acct.currency} FX observation is missing.")
            if valid_quote and valid_fx and valid_listing and value is not None:
                value += position["quantity"] * quote.price * rate
        complete = not blockers and value is not None and value >= ZERO
        if value is not None and value < ZERO:
            blockers.append("Recorded cash and holdings imply a negative account value.")
        evidence = jsonable(dict(
            account_state_as_of=source.as_of if source else None,
            latest_owner_confirmation_at=confirmed_at,
            owner_confirmation_current=bool(confirmed_at and confirmed_at >= stamp-timedelta(hours=24)),
            state_fingerprint=state_fingerprint(state),
            components=components, benchmark=benchmark_boundary(db, acct.currency, stamp),
            convention="Fresh delayed quotes on recorded quantities and cash at the actual capture time; not a reconstructed UTC close or broker statement.",
        ))
        fingerprint = digest([acct.id, stamp.date(), evidence, blockers, value if complete else None])
        if job_id:
            evidence["source_job_id"] = job_id
        payload = dict(account_id=acct.id, session=stamp.date(), valuation_at=stamp,
            value=value if complete else None, cash=state["cash"], complete=complete,
            method=METHOD, evidence=evidence, blocking_reasons=blockers, context_hash=fingerprint)
        db.execute(insert(AccountValuation).values(**payload).on_conflict_do_nothing(index_elements=["context_hash"]))
        results.append(dict(account_id=acct.id, complete=complete, value=payload["value"],
            benchmark_comparable=evidence["benchmark"]["comparable"], blockers=blockers))
    return results
