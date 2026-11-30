"""Prospective account measurement from recorded facts, with explicit data limits.

Broker NAV already includes recorded trading fees. API invoices are a separate
operating expense and never become invented brokerage ledger transactions.
"""

from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import exchange_calendars as xc
import pandas as pd
from sqlalchemy import select

from ..core import now
from ..models import (
    AccountStatement,
    Bar,
    Baseline,
    Correction,
    Decision,
    Fill,
    Job,
    Ledger,
    Recommendation,
    Security,
    Snapshot,
    AccountValuation,
    Usage,
)

ZERO = Decimal(0)
ONE = Decimal(1)
UNIT = Decimal(".00000001")
EXTERNAL = ("DEPOSIT", "WITHDRAWAL", "TRANSFER_IN", "TRANSFER_OUT")


def aware(stamp):
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp


def benchmark_symbol(currency):
    """The owner's S&P 500 objective also applies to the crypto account."""
    return "VFV.TO" if currency == "CAD" else "SPY"


def _cutoff(mark, crypto=False):
    if mark.valuation_at:
        return aware(mark.valuation_at)
    if crypto:
        return datetime.combine(
            mark.session + timedelta(days=1), datetime.min.time(), timezone.utc
        )
    calendar = xc.get_calendar("XTSE")
    day = pd.Timestamp(mark.session)
    if not calendar.is_session(day):
        return None
    return calendar.session_close(day).to_pydatetime()


class BenchmarkPrices:
    def __init__(self, db, symbol):
        self.symbol = symbol
        self.calendar = xc.get_calendar("XTSE" if symbol == "VFV.TO" else "XNYS")
        self.prices = {
            row.session: row.adjusted_close
            for row in db.scalars(
                select(Bar).join(Security).where(Security.symbol == symbol)
            )
        }

    def closes(self, stamp, after=False):
        stamp = aware(stamp)
        day = stamp.date()
        start, end = (
            (day, day + timedelta(days=14))
            if after
            else (day - timedelta(days=14), day)
        )
        return [
            (session.date(), self.calendar.session_close(session).to_pydatetime())
            for session in self.calendar.sessions_in_range(
                pd.Timestamp(start), pd.Timestamp(end)
            )
        ]

    def at(self, stamp):
        """Require the latest completed session, not any convenient old bar."""
        eligible = [(day, close) for day, close in self.closes(stamp) if close <= stamp]
        if not eligible:
            return None, None
        day, _ = eligible[-1]
        price = self.prices.get(day)
        return (price if price and price > ZERO else None), day

    def next_close(self, stamp):
        return next((close for _, close in self.closes(stamp, True) if close >= stamp), None)


def _flow_amount(row):
    if row.kind == "DEPOSIT":
        return row.amount
    if row.kind == "WITHDRAWAL":
        return -row.amount
    # A transfer's book cost is not its independently observed market value.
    return None


def _drawdown(values):
    peak, worst = values[0], ZERO
    for value in values:
        peak = max(peak, value)
        if peak > ZERO:
            worst = min(worst, value / peak - ONE)
    return worst


def _costs(db, account_id, start, end, currency):
    rows = list(
        db.execute(
            select(Usage, Job)
            .outerjoin(Job, Usage.job_id == Job.id)
            .where(Usage.created_at > start, Usage.created_at <= end)
        )
    )
    direct, shared, unknown_direct, unknown_shared = ZERO, ZERO, 0, 0
    for usage, job in rows:
        scope = (job.params or {}).get("account_id") if job else None
        if scope and scope != account_id:
            continue
        if scope:
            if usage.actual_usd is None:
                unknown_direct += 1
            else:
                direct += usage.actual_usd
        elif usage.actual_usd is None:
            unknown_shared += 1
        else:
            shared += usage.actual_usd
    return dict(
        from_at=start,
        through_at=end,
        account_api_usd=direct,
        shared_api_usd=shared,
        account_api_in_account_currency=direct if currency == "USD" else None,
        currency=currency,
        unresolved_account_requests=unknown_direct,
        unresolved_shared_requests=unknown_shared,
        allocation_complete=shared == ZERO and unknown_direct == 0 and unknown_shared == 0,
        reason=(
            "API operating costs are separate from broker NAV and trading fees. "
            "Shared research is shown once as a shared total and is not allocated to accounts. "
            + (
                "Historical USD billing FX is not stored; CAD expense and all-in benefit remain unavailable."
                if currency == "CAD"
                else "USD account expenses need no currency conversion."
            )
        ),
    )


def _benchmark_wealth(prices, first, last, flows, limitations):
    """ETF total-return units, with deposits idle until the next market close.

    Intraday withdrawals require an execution valuation; assuming a close fill
    after cash has already left would quietly introduce borrowing/look-ahead.
    """
    start, start_value = first
    end, _ = last
    initial_price, _ = prices.at(start)
    terminal_price, _ = prices.at(end)
    if initial_price is None or terminal_price is None:
        limitations.append("The latest completed S&P 500 ETF close is missing at a measurement boundary.")
        return None
    units, cash = start_value / initial_price, ZERO
    pending = {}
    for flow in flows:
        amount = _flow_amount(flow)
        stamp = aware(flow.executed_at)
        if amount is None:
            limitations.append("A security transfer lacks an independently valued external-flow boundary.")
            return None
        execution = prices.next_close(stamp)
        if amount < ZERO and execution != stamp:
            limitations.append("An intraday withdrawal needs a benchmark execution mark; its S&P comparison is withheld.")
            return None
        if execution is None:
            limitations.append("A benchmark cash-flow execution session could not be established.")
            return None
        pending[execution] = pending.get(execution, ZERO) + amount
    for execution, amount in sorted(pending.items()):
        if execution > end:
            cash += amount
            continue
        price, _ = prices.at(execution)
        if price is None:
            limitations.append("A closing price is missing for an external-flow benchmark purchase or sale.")
            return None
        units += amount / price
        if units < ZERO:
            limitations.append("A withdrawal exceeds the funded S&P 500 comparator; no leveraged comparator is invented.")
            return None
    # Division into fractional ETF units can produce repeating Decimals. Match
    # stored account monetary precision at this output boundary, without
    # rounding intermediate units or daily returns.
    return (units * terminal_price + cash).quantize(UNIT)


def performance(db, acct, nav=None):
    """Return an honest comparable epoch; current live NAV is not a closing mark."""
    rows = list(
        db.scalars(
            select(Snapshot)
            .where(Snapshot.account_id == acct.id)
            .order_by(Snapshot.session)
        )
    )
    baseline = db.scalar(select(Baseline).where(Baseline.account_id == acct.id))
    gap = db.scalar(
        select(AccountStatement)
        .where(AccountStatement.account_id == acct.id, AccountStatement.history_gap.is_(True))
        .order_by(AccountStatement.as_of.desc())
        .limit(1)
    )
    boundaries = [aware(source.as_of) for source in (baseline, gap) if source]
    epoch = max(boundaries) if boundaries else None
    crypto = acct.strategy_profile == "CRYPTO"
    marks = [
        (row, stamp)
        for row in rows
        if (stamp := _cutoff(row, crypto)) is not None
        and row.complete
        and row.value is not None
        and (epoch is None or stamp >= epoch)
    ]
    historical_marks = len(marks)
    observed_rows = list(db.scalars(select(AccountValuation).where(
        AccountValuation.account_id == acct.id
    ).order_by(AccountValuation.valuation_at, AccountValuation.id))) if crypto else []
    observed_complete, observed_comparable, invalidated = [], [], 0
    if observed_rows:
        from .observed_valuations import state_fingerprint
        from .portfolio import ledger_state
        first_recorded = observed_rows[0].created_at
        late_facts = list(db.execute(select(Ledger.executed_at, Ledger.created_at).where(
            Ledger.account_id == acct.id, Ledger.created_at > first_recorded)))
        late_facts += list(db.execute(select(Ledger.executed_at, Correction.created_at).join(
            Correction, Correction.ledger_id == Ledger.id).where(
                Ledger.account_id == acct.id, Correction.created_at > first_recorded)))
        late_facts += list(db.execute(select(AccountStatement.as_of, AccountStatement.created_at).where(
            AccountStatement.account_id == acct.id, AccountStatement.created_at > first_recorded)))
        for row in observed_rows:
            if not row.complete or row.value is None or (epoch and aware(row.valuation_at) < epoch):
                continue
            # Late-recorded/corrected transactions must not leave earlier quote
            # marks based on quantities/cash we now know were wrong.
            needs_replay = any(aware(effect) <= aware(row.valuation_at) and aware(recorded) > aware(row.created_at)
                for effect, recorded in late_facts)
            recorded_fingerprint = row.evidence.get("state_fingerprint")
            current_fingerprint = state_fingerprint(ledger_state(db, at=aware(row.valuation_at), account_id=acct.id)) if needs_replay else recorded_fingerprint
            if not recorded_fingerprint or recorded_fingerprint != current_fingerprint:
                invalidated += 1
                continue
            observed_complete.append(row)
            if row.evidence.get("benchmark", {}).get("comparable"):
                observed_comparable.append(row)
    method = "HISTORICAL_CLOSES"
    # Never splice a current observed quote into a historical midnight series.
    # First complete comparable observation per UTC day gives stable daily
    # boundaries, while subsequent quotes remain available in the evidence log.
    if crypto and historical_marks < 2 and observed_comparable:
        by_day = {}
        for row in observed_comparable:
            by_day.setdefault(row.session, row)
        marks = [(row, aware(row.valuation_at)) for row in by_day.values()]
        method = "OBSERVED_QUOTES"
    missing_history = []
    if crypto:
        from .portfolio import ledger_state
        state = ledger_state(db, account_id=acct.id)
        for key, position in state["positions"].items():
            if position["quantity"] and not db.scalar(select(Bar.id).where(Bar.security_id == key).limit(1)):
                sec = db.get(Security, key)
                missing_history.append(sec.symbol)
    latest_observed = observed_rows[-1] if observed_rows else None
    health_blockers = list(latest_observed.blocking_reasons) if latest_observed else []
    if latest_observed and not latest_observed.evidence.get("benchmark", {}).get("comparable"):
        health_blockers.append(latest_observed.evidence.get("benchmark", {}).get("reason", "Benchmark boundary unavailable."))
    historical_notes = [f"{invalidated} observations no longer match corrected or late-recorded account facts and were excluded."] if invalidated else []
    if len(marks) >= 2:
        measurement_status = "READY_WITH_GAPS" if health_blockers else "READY"
    elif crypto and observed_complete:
        measurement_status = "COLLECTING_OBSERVED_MARKS"
    else:
        measurement_status = "NEEDS_OBSERVED_MARK" if crypto else "NEEDS_CLOSING_MARKS"
    # Collection describes the series we are building even before its first
    # comparable boundary exists. Return marks keep their separate admission
    # rules above; an intraday observation never becomes a historical close.
    health_method = "OBSERVED_QUOTES" if crypto and historical_marks < 2 else method
    health = dict(status=measurement_status, method=health_method,
        historical_complete_marks=historical_marks,
        observed_complete_marks=len(observed_complete), comparable_observed_marks=len({row.session for row in observed_comparable}),
        invalidated_observed_marks=invalidated, missing_history_symbols=missing_history,
        latest_observed_at=latest_observed.valuation_at if latest_observed else None,
        latest_observation=(dict(at=latest_observed.valuation_at, value=latest_observed.value,
            complete=latest_observed.complete, benchmark=latest_observed.evidence.get("benchmark"),
            account_state_as_of=latest_observed.evidence.get("account_state_as_of"),
            owner_confirmation_current=latest_observed.evidence.get("owner_confirmation_current"),
            components=latest_observed.evidence.get("components", [])) if latest_observed else None),
        blockers=health_blockers, historical_notes=historical_notes,
        next_step=("Continue daily recorded valuations; retain the source timestamps and flow boundaries."
            if len(marks) >= 2 else
            "Capture fresh prices for every crypto holding, including small balances. After-market weekday runs retain an observed S&P-comparable boundary; a second valid day establishes the forward window."
            if crypto else "Record a second complete closing valuation after the latest opening or history gap."),
        convention=("Actual delayed quote times on recorded holdings; comparable boundaries require the latest completed ETF close while its market is closed."
            if health_method == "OBSERVED_QUOTES" else "Historical completed-session account valuations."))
    symbol = benchmark_symbol(acct.currency)
    result = dict(
        history=[
            dict(
                date=row.session,
                value=row.value,
                complete=row.complete,
                in_measurement_window=method == "HISTORICAL_CLOSES" and any(mark.id == row.id for mark, _ in marks),
            )
            for row in rows
        ],
        observed_history=[dict(date=row.session, at=row.valuation_at, value=row.value,
            complete=row.complete, comparable=row.evidence.get("benchmark", {}).get("comparable", False),
            in_measurement_window=method == "OBSERVED_QUOTES" and any(mark.id == row.id for mark, _ in marks),
            blocking_reasons=row.blocking_reasons) for row in observed_rows[-60:]],
        measurement_health=health,
        valuation_method=method,
        currency=acct.currency,
        benchmark_symbol=symbol,
        benchmark_name="S&P 500 total-return ETF proxy",
        measurement_epoch=epoch,
        from_date=None,
        through_date=None,
        from_at=None,
        through_at=None,
        marks=len(marks),
        twr=None,
        benchmark_return=None,
        excess_return=None,
        starting_value=None,
        ending_value=None,
        net_external_flows=None,
        broker_gain=None,
        benchmark_value=None,
        opportunity_gap=None,
        after_direct_api_gap=None,
        all_in_opportunity_gap=None,
        observed_max_drawdown=None,
        benchmark_observed_max_drawdown=None,
        daily_pnl=None,
        monthly_pnl=None,
        costs=None,
        limitations=[],
        reason="Two complete account valuations after the latest opening or history gap are required.",
        benchmark_method=(
            f"{symbol} adjusted closes proxy reinvested distributions in {acct.currency}. "
            "Start with the same account capital; match recorded external cash flows. "
            "Deposits remain cash until the next market close. Fractional reinvestment is assumed; "
            "benchmark transaction charges and taxes are excluded. Closed markets carry the last completed close."
        ),
    )
    limitations = result["limitations"]
    limitations.extend(historical_notes)
    if gap:
        limitations.append("The comparison restarts after the latest statement with an unknown history gap; earlier returns are not reconstructed.")
    if method == "OBSERVED_QUOTES":
        limitations.append("This is a new forward window using actual delayed quote observations on recorded holdings. It does not reconstruct missing UTC closes or certify the broker's NAV. The S&P comparator carries the latest completed ETF close while its market is closed.")
    if len(marks) < 2:
        return result
    first, start = marks[0]
    last, end = marks[-1]
    result.update(
        from_date=first.session,
        through_date=last.session,
        from_at=start,
        through_at=end,
        starting_value=first.value,
        ending_value=last.value,
        costs=_costs(db, acct.id, start, end, acct.currency),
    )
    if first.value <= ZERO or end <= start:
        result["reason"] = "A positive starting valuation and advancing measurement times are required."
        return result
    flows = list(
        db.scalars(
            select(Ledger)
            .where(
                Ledger.account_id == acct.id,
                Ledger.kind.in_(EXTERNAL),
                Ledger.executed_at > start,
                Ledger.executed_at <= end,
                Ledger.id.not_in(select(Correction.ledger_id)),
            )
            .order_by(Ledger.executed_at, Ledger.id)
        )
    )
    amounts = [_flow_amount(row) for row in flows]
    if all(amount is not None for amount in amounts):
        result["net_external_flows"] = sum(amounts, ZERO)
        result["broker_gain"] = last.value - first.value - result["net_external_flows"]
    growth, index, exact = ONE, [ONE], True
    for (previous, before), (current, stamp) in zip(marks, marks[1:]):
        interval = [flow for flow in flows if before < aware(flow.executed_at) <= stamp]
        if any(aware(flow.executed_at) != stamp or _flow_amount(flow) is None for flow in interval):
            exact = False
            break
        external = sum((_flow_amount(flow) for flow in interval), ZERO)
        if previous.value <= ZERO or current.value - external < ZERO:
            exact = False
            break
        growth *= (current.value - external) / previous.value
        index.append(growth)
    if exact:
        result["twr"] = growth - ONE
        result["observed_max_drawdown"] = _drawdown(index)
        result["reason"] = (
            "Time-weighted return on recorded holdings at actual observed quote boundaries; external flows are removed only at observed valuation boundaries."
            if method == "OBSERVED_QUOTES" else
            "Time-weighted broker return over recorded valuations; external flows are removed only at observed valuation boundaries."
        )
    else:
        result["reason"] = "Time-weighted return is unavailable: a cash flow lacks a valuation immediately at its boundary."
        limitations.append("A first-to-last value change across deposits or withdrawals is not reported as a return.")
    prices = BenchmarkPrices(db, symbol)
    price_start, start_session = prices.at(start)
    price_end, end_session = prices.at(end)
    result["benchmark_from_session"] = start_session
    result["benchmark_through_session"] = end_session
    if price_start and price_end:
        result["benchmark_return"] = price_end / price_start - ONE
        if result["twr"] is not None:
            result["excess_return"] = result["twr"] - result["benchmark_return"]
        benchmark_marks = [prices.at(stamp)[0] for _, stamp in marks]
        if all(price is not None for price in benchmark_marks):
            result["benchmark_observed_max_drawdown"] = _drawdown(benchmark_marks)
    wealth = _benchmark_wealth(prices, (start, first.value), (end, last.value), flows, limitations)
    result["benchmark_value"] = wealth
    if wealth is not None:
        result["opportunity_gap"] = last.value - wealth
        costs = result["costs"]
        direct_cost = costs["account_api_in_account_currency"]
        if direct_cost is not None and costs["unresolved_account_requests"] == 0:
            result["after_direct_api_gap"] = result["opportunity_gap"] - direct_cost
            if costs["allocation_complete"]:
                result["all_in_opportunity_gap"] = result["after_direct_api_gap"]
    limitations.append("Drawdown uses recorded closing valuations and can miss losses between observations. A short window does not establish a durable trading edge.")
    if result["all_in_opportunity_gap"] is None:
        limitations.append("All-in benefit is unavailable until API costs have historical account-currency FX and any shared costs have an explicit allocation.")
    return result


def measurement_summary(db, accounts):
    """Show operating costs once, without pretending separate epochs consolidate."""
    end = now()
    eastern = end.astimezone(ZoneInfo("America/New_York"))
    start = eastern.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    usages = list(db.scalars(select(Usage).where(Usage.created_at >= start, Usage.created_at <= end)))
    recs = list(db.scalars(select(Recommendation).where(Recommendation.created_at >= start, Recommendation.created_at <= end)))
    decisions = list(db.scalars(select(Decision).where(Decision.created_at >= start, Decision.created_at <= end)))
    saved_fills = list(db.scalars(select(Fill).where(Fill.created_at >= start, Fill.created_at <= end)))
    corrected = set(db.scalars(select(Correction.ledger_id)))
    fills = [fill for fill in saved_fills if fill.ledger_id not in corrected]
    buys = [rec for rec in recs if rec.action in ("BUY", "ADD")]
    return dict(
        consolidated_return=None,
        consolidated_opportunity_gap=None,
        reason="Use each account's valid measurement window. A combined S&P 500 comparison requires aligned account valuations, reconciled external flows and historical reporting-currency FX; it is not inferred from current balances.",
        cost_from_at=start,
        cost_through_at=end,
        api_cost_usd=sum((usage.actual_usd or ZERO for usage in usages), ZERO),
        unresolved_api_requests=sum(usage.actual_usd is None for usage in usages),
        api_cost_cad=None,
        cost_reason="Known API charges for this month, including failed billed requests; reservations with unknown final cost are counted separately. Historical USD billing FX is unavailable. These expenses are not deducted from broker cash.",
        decision_scorecard=dict(
            from_at=start,
            through_at=end,
            proposed_buy_actions=len(buys),
            eligible_buy_actions=sum(bool(rec.validation.get("eligible")) for rec in buys),
            blocked_buy_actions=sum(not bool(rec.validation.get("eligible")) for rec in buys),
            review_decisions=dict(Counter(decision.status for decision in decisions)),
            fills_recorded=len(fills),
            saved_fill_records=len(saved_fills),
            corrected_fill_records=len(saved_fills) - len(fills),
            fills_linked_to_recommendation=sum(fill.recommendation_id is not None for fill in fills),
            ai_veto_effect=None,
            simulated_profit=None,
            reason="Counts use record-creation times for saved recommendations, reviews and fills, including repeated daily ideas, not independent trades. Effective fills exclude corrected originals; saved and corrected fill records are reported separately. These process counts do not measure AI alpha or hypothetical profits.",
        ),
    )
