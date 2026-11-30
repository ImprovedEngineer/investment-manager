"""Deterministic account/portfolio limits, independent of the model's confidence."""

from datetime import timedelta
from decimal import Decimal, ROUND_FLOOR
import math
from sqlalchemy import select
import pandas as pd
import exchange_calendars as xc
from ..models import (
    Security,
    Recommendation,
    EvidenceCheck,
    ScreenResult,
    BrokerOrder,
    OrderIntent,
    Fill,
    Ledger,
    Correction,
    Issue,
    Bar,
    AdvisorRun,
)
from ..core import now
from .common import account, settings
from .portfolio import portfolio, overview, fx_rate, reference, sleeve, ZERO
from .market import completed_session, frame_for, benchmark_symbol
from .indicators import risk_bucket
from .management import management_state


def reservations(db, account_id, ignore=None):
    results = []
    for rec in db.scalars(
        select(Recommendation).where(
            Recommendation.account_id == account_id,
            Recommendation.status.in_(["APPROVED", "EXPIRED", "SUPERSEDED"]),
            Recommendation.action.in_(["BUY", "ADD"]),
        )
    ):
        if rec.id == ignore:
            continue
        intent = db.scalar(
            select(OrderIntent).where(OrderIntent.recommendation_id == rec.id)
        )
        if intent and db.scalar(
            select(BrokerOrder.id).where(BrokerOrder.intent_id == intent.id)
        ):
            continue
        total = intent.quantity if intent else ZERO
        filled = sum(
            (
                l.quantity
                for l in db.scalars(
                    select(Ledger)
                    .join(Fill)
                    .where(
                        Fill.recommendation_id == rec.id,
                        Ledger.id.not_in(select(Correction.ledger_id)),
                    )
                )
            ),
            ZERO,
        )
        remaining = max(ZERO, total - filled)
        if not remaining:
            continue
        ratio = remaining / total
        sec = db.get(Security, rec.security_id)
        acct = account(db, account_id=account_id)
        fx = fx_rate(db, sec.currency, acct.currency)
        if fx is None:
            results.append((sec.id, None, None, None))
            continue
        value = remaining * Decimal(str(rec.validation.get("entry") or 0)) * fx
        friction = max(
            acct.execution_fee_rate,
            Decimal(".02") if sec.asset_class == "CRYPTO" else Decimal(".003"),
        )
        results.append(
            (
                rec.security_id,
                max(
                    ratio * Decimal(str(rec.validation.get("capital_required") or 0)),
                    value * (1 + friction),
                ),
                ratio * Decimal(str(rec.validation.get("potential_loss") or 0)),
                value,
            )
        )
    for order in db.scalars(
        select(BrokerOrder).where(
            BrokerOrder.account_id == account_id,
            BrokerOrder.side == "BUY",
            BrokerOrder.status.in_(["WORKING", "PARTIAL"]),
        )
    ):
        filled = sum(
            (
                l.quantity
                for l in db.scalars(
                    select(Ledger)
                    .join(Fill)
                    .where(
                        Fill.order_id == order.id,
                        Ledger.id.not_in(select(Correction.ledger_id)),
                    )
                )
            ),
            ZERO,
        )
        if order.limit_price is None:
            results.append((order.security_id, None, None, None))
            continue
        sec = db.get(Security, order.security_id)
        acct = account(db, account_id=account_id)
        fx = fx_rate(db, sec.currency, acct.currency)
        value = (order.quantity - filled) * order.limit_price * fx if fx else None
        results.append(
            (
                sec.id,
                value * (1 + acct.execution_fee_rate) if value is not None else None,
                (
                    value
                    * (
                        Decimal(".35")
                        if sec.asset_class == "CRYPTO"
                        else Decimal(".20")
                    )
                    if value is not None
                    else None
                ),
                value,
            )
        )
    return results


def exit_checks(db, sec, acct, view, held, proposal, ref):
    """A review threshold cannot independently authorize an exit ticket.

    This checks observable triggers, not the truth of a model's thesis. Public
    factual claims also pass the separate research citation validator.
    """
    reason = proposal.get("exit_reason")
    blockers = []
    state = management_state(db, acct, sec, held=held, ref=ref)
    overridden = state["overridden"]
    result = dict(reason=reason, overridden=overridden, threshold_is_exit=False)
    if reason not in {
        "STOP_INVALIDATION", "TREND_BREAK", "THESIS_BREAK", "EVENT_RISK",
        "RISK_REDUCTION", "PLAN_EXIT", "PROFIT_REVIEW",
    }:
        blockers.append("Explain the observed exit trigger in fresh research before selling.")
        return result, blockers
    if reason == "PROFIT_REVIEW":
        blockers.append(
            "A profit/review threshold alone does not require selling; review the trend, thesis and protection."
        )
    elif reason == "STOP_INVALIDATION":
        basis = state["stop_trigger_basis"]
        result.update(
            stop=state["stop"], trigger_basis=basis, trigger_price=state["stop_trigger_price"],
            trigger_session=state["stop_trigger_session"],
            frozen_stop_breached=state["frozen_stop_breached"], broker_stop=state["broker_stop"],
            broker_stop_breached=state["broker_stop_breached"],
            stop_breached=state["frozen_stop_breached"] or state["broker_stop_breached"],
        )
        if overridden:
            blockers.append("Review the explicit position override before applying a mechanical stop exit.")
        if basis == "UNKNOWN" and state["broker_stop"] is None:
            blockers.append("Confirm the original stop trigger type before applying a mechanical exit.")
        if not result["stop_breached"]:
            blockers.append("Current evidence has not confirmed the recorded stop invalidation; historical breach notes require a management review.")
    elif reason == "TREND_BREAK":
        if held and held["sleeve"] == "CORE":
            blockers.append("Core holdings follow their long-term allocation plan; review that plan before a tactical trend exit.")
        expected = completed_session(sec=sec)
        history = frame_for(db, sec)
        if not history.empty:
            history = history.loc[history.index.date <= expected]
        if not history.empty:
            dates = (
                pd.date_range(history.index[0], pd.Timestamp(expected), freq="D")
                if sec.asset_class == "CRYPTO" else xc.get_calendar(sec.exchange).sessions_in_range(
                    history.index[0], pd.Timestamp(expected),
                )
            )
            history = history.reindex(dates)
        confirmed = False
        valid = not history.empty and history.Close.iloc[-50:].map(
            lambda value: pd.notna(value) and math.isfinite(value) and value > 0
        ).all()
        if len(history) >= 50 and history.index[-1].date() == expected and valid:
            close = history.Close
            sma20 = close.rolling(20).mean()
            sma50 = close.rolling(50).mean()
            confirmed = bool(
                close.iloc[-1] < sma20.iloc[-1]
                and close.iloc[-1] < sma50.iloc[-1]
                and sma20.iloc[-1] < sma20.iloc[-6]
            )
            result.update(
                completed_close=float(close.iloc[-1]), sma20=float(sma20.iloc[-1]),
                sma50=float(sma50.iloc[-1]),
            )
        result["trend_break_confirmed"] = confirmed
        if not confirmed:
            blockers.append("A trend exit requires completed-close weakness below the 20/50-session averages and a falling 20-session trend.")
    elif reason in ("THESIS_BREAK", "EVENT_RISK"):
        facts = [
            claim for claim in proposal.get("supporting_evidence", [])
            if not claim.get("inference", True) and claim.get("source_url")
            and str(claim.get("text", "")).strip()
        ]
        if not facts:
            blockers.append("A company/event exit requires cited factual evidence of the changed thesis or event risk.")
    elif reason == "RISK_REDUCTION":
        equity = view["market_value"]
        policy = settings(db)
        value = held["market_value"] if held else None
        theme_value = sum(
            (h["market_value"] or ZERO for h in view["holdings"]
             if h["sleeve"] == "ACTIVE" and risk_bucket(h["sector"]) == risk_bucket(sec.sector)),
            ZERO,
        )
        limit = policy.crypto_position_limit if sec.asset_class == "CRYPTO" else policy.company_limit
        company_breach = bool(equity and equity > 0 and value is not None and value > limit * equity)
        theme_breach = bool(
            sec.asset_class != "CRYPTO" and equity and equity > 0
            and theme_value > policy.theme_limit * equity
        )
        breached = bool(
            held and held["sleeve"] != "CORE" and (company_breach or theme_breach)
        )
        result.update(concentration_breach=breached, company_breach=company_breach, theme_breach=theme_breach)
        if any(h["stale"] for h in view["holdings"]):
            blockers.append("Refresh all holdings and FX before measuring a concentration exit.")
        if not breached:
            blockers.append("An allocation reference or unrealized gain alone is not a risk-reduction exit; identify a measured company/theme concentration breach or another supported exit reason.")
    elif reason == "PLAN_EXIT":
        # Current POSITION_* tickets label their 2R target as a review. Legacy
        # frozen terms remain unchanged and require an explicit fixed-exit term.
        explicit_exit = state["target_is_exit"]
        reached = state["target_reached"]
        result.update(threshold_is_exit=explicit_exit, target_reached=bool(reached))
        if overridden:
            blockers.append("Review the explicit position override before applying a mechanical plan exit.")
        if not explicit_exit or not reached:
            blockers.append("Confirm an explicit frozen fixed-target exit and a reached target; a 2R review level is not a mandatory exit.")
    return result, blockers


def validate(db, sec, action, proposal, ignore_recommendation=None, account_id=None):
    from .readiness import readiness_for

    current_proposal = dict(proposal)
    if ignore_recommendation and not current_proposal.get("material_research"):
        recommendation = db.get(Recommendation, ignore_recommendation)
        run = db.get(AdvisorRun, recommendation.run_id) if recommendation and recommendation.run_id else None
        if run:
            coverage = next((row for row in run.context.get("public_research", {}).get("instrument_coverage", [])
                if row.get("ticker") == sec.symbol), None)
            if coverage:
                current_proposal["material_research"] = {
                    "status": coverage.get("status", "UNKNOWN"), "checks": coverage.get("checks", []),
                }
    result = _validate(db, sec, action, current_proposal, ignore_recommendation, account_id)
    result["readiness"] = readiness_for(action, current_proposal, result)
    return result


def _validate(db, sec, action, proposal, ignore_recommendation=None, account_id=None):
    acct = account(db, account_id=account_id)
    policy = settings(db)
    view = portfolio(db, account_id=acct.id)
    blockers = []
    result = dict(
        eligible=False,
        blockers=blockers,
        quantity=0,
        entry=None,
        stop=None,
        target=None,
        capital_required=None,
        potential_loss=None,
        currency=sec.currency,
        account_currency=acct.currency,
        validated_at=now().isoformat(),
        classification=sleeve(sec, policy),
    )
    held = next((h for h in view["holdings"] if h["symbol"] == sec.symbol), None)
    ref = reference(db, sec)
    state = management_state(db, acct, sec, held=held, ref=ref)
    result["management_state"] = state
    if action in ("HOLD", "WATCH", "NO_TRADE"):
        if state["requires_resolution"]:
            blockers.append(
                "Resolve the recorded frozen stop/fixed-target trigger with a documented management decision or explicit position override."
            )
        result["eligible"] = not blockers
        return result
    if not view["cash_verified"]:
        blockers.append(
            "Confirm the current account balances, shares and working orders."
        )
    if ref["stale"] or ref["price"] is None:
        blockers.append("Refresh the current price/market session.")
    conflict = db.scalar(
        select(BrokerOrder.id).where(
            BrokerOrder.account_id == acct.id,
            BrokerOrder.security_id == sec.id,
            BrokerOrder.status.in_(["WORKING", "PARTIAL"]),
        )
    )
    if conflict:
        blockers.append(
            "Review/cancel conflicting working orders or protection before another ticket."
        )
    if action in ("SELL", "TRIM"):
        exit_review, exit_blockers = exit_checks(db, sec, acct, view, held, proposal, ref)
        result["exit_review"] = exit_review
        blockers.extend(exit_blockers)
        if not held:
            blockers.append("No confirmed position to sell.")
        quantity = held["quantity"] if held else ZERO
        for pending in db.scalars(
            select(Recommendation).where(
                Recommendation.account_id == acct.id,
                Recommendation.security_id == sec.id,
                (
                    Recommendation.id != ignore_recommendation
                    if ignore_recommendation
                    else True
                ),
                Recommendation.status.in_(["APPROVED", "EXPIRED", "SUPERSEDED"]),
                Recommendation.action.in_(["SELL", "TRIM"]),
            )
        ):
            intent = db.scalar(
                select(OrderIntent).where(OrderIntent.recommendation_id == pending.id)
            )
            if intent:
                used = sum(
                    (
                        l.quantity
                        for l in db.scalars(
                            select(Ledger)
                            .join(Fill)
                            .where(
                                Fill.recommendation_id == pending.id,
                                Ledger.id.not_in(select(Correction.ledger_id)),
                            )
                        )
                    ),
                    ZERO,
                )
                quantity = max(ZERO, quantity - max(ZERO, intent.quantity - used))
        proposed = proposal.get("proposed_quantity")
        available = quantity
        if proposed:
            try:
                proposed = Decimal(proposed)
                if not proposed.is_finite() or proposed <= 0:
                    raise ValueError()
                quantity = min(quantity, proposed)
            except Exception:
                blockers.append("Model quantity is invalid.")
        if action == "TRIM" and (not proposed or quantity >= available):
            blockers.append("A trim requires an explicit positive quantity below the available holding.")
        if quantity <= 0:
            blockers.append("A positive confirmed quantity is required.")
        result.update(quantity=str(quantity), entry=ref["price"], eligible=not blockers)
        return result
    if action not in ("BUY", "ADD"):
        blockers.append("Unsupported action.")
        return result
    if not sec.verified:
        blockers.append("Verify the instrument listing and quote currency.")
    if acct.account_type == "CRYPTO" and sec.asset_class != "CRYPTO":
        blockers.append(
            "Use an investment account for stocks and ETFs; this account is a crypto platform ledger."
        )
    if sec.asset_class == "CRYPTO" and acct.account_type in ("TFSA", "RRSP"):
        blockers.append(
            "Direct crypto purchases are not admitted in this registered account."
        )
    if db.scalar(
        select(Issue.id).where(
            Issue.resolved_at.is_(None),
            Issue.blocking.is_(True),
            (Issue.account_id == acct.id) | (Issue.account_id.is_(None)),
        )
    ):
        blockers.append(
            "Resolve the account/protection questions before increasing exposure."
        )
    if any(h["stale"] for h in view["holdings"]):
        blockers.append("Refresh all holdings and required FX for exposure checks.")
    check = db.scalar(
        select(EvidenceCheck)
        .where(
            EvidenceCheck.security_id == sec.id,
            EvidenceCheck.session == completed_session(sec=sec),
        )
        .order_by(EvidenceCheck.created_at.desc())
        .limit(1)
    )
    if not check or check.created_at < now() - timedelta(hours=24):
        blockers.append(
            "Verify an independent price, live spread and instrument/issuer news."
        )
    else:
        history = frame_for(db, sec)
        close = Decimal(str(history.Close.iloc[-1])) if not history.empty else None
        if close is None or abs(check.independent_close / close - 1) > Decimal(".005"):
            blockers.append("Independent close differs by more than 0.5%.")
        if "finance.yahoo.com" in check.source_url.lower():
            blockers.append("Use a price source independent of Yahoo.")
        if not check.news_reviewed or check.spread_pct > Decimal(".5"):
            blockers.append(
                "Issuer/instrument review and live spread <=0.50% are required."
            )
        if sec.asset_class == "STOCK":
            upcoming = xc.get_calendar(sec.exchange).sessions_in_range(
                pd.Timestamp(completed_session(sec=sec)) + pd.Timedelta(days=1),
                pd.Timestamp(completed_session(sec=sec)) + pd.Timedelta(days=10),
            )
            if (
                not check.next_event
                or len(upcoming) < 2
                or check.next_event <= upcoming[1].date()
            ):
                blockers.append(
                    "Confirm the next issuer event outside the two-session entry block."
                )
    core = sleeve(sec, policy) == "CORE"
    if held and not core:
        blockers.append(
            "An existing active/crypto position retains its frozen plan; adding requires a separate strategy review."
        )
    order = None
    metrics = {}
    if core:
        history = frame_for(db, sec)
        if len(history) < 20:
            blockers.append("Twenty completed liquidity observations are required.")
        else:
            metrics["value20"] = float(
                (history.Close * history.Volume).iloc[-20:].median()
            )
        entry = ref["price"]
        stop = target = None
    else:
        screen = db.scalar(
            select(ScreenResult)
            .where(ScreenResult.security_id == sec.id)
            .order_by(ScreenResult.created_at.desc())
            .limit(1)
        )
        if (
            not screen
            or screen.status != "QUALIFIED_SETUP"
            or screen.data.get("session") != completed_session(sec=sec).isoformat()
            or not screen.data.get("order")
        ):
            blockers.append(
                "Wait for a fresh confirmed setup. Pullbacks without confirmation remain on watch."
            )
            return result
        order = screen.data["order"]
        metrics = screen.data["indicators"]
        regime = metrics.get("regime")
        market = screen.data.get("market_context")
        benchmark = db.scalar(select(Security).where(Security.symbol == benchmark_symbol(sec)))
        benchmark_session = completed_session(sec=benchmark).isoformat() if benchmark else None
        if regime not in ("RISK-ON", "NEUTRAL", "RISK-OFF") or not market or not benchmark or (
            not benchmark.verified or market.get("benchmark") != benchmark.symbol
            or market.get("currency") != benchmark.currency or market.get("calendar") != benchmark.exchange
            or market.get("missing") or market.get("regime") != regime
            or market.get("through") != benchmark_session
            or market.get("expected_session") != benchmark_session
            or not market.get("source_url") or not market.get("source") or not market.get("retrieved_at")
        ):
            blockers.append("Refresh the completed benchmark trend before increasing active exposure.")
            return result
        entry, stop, target = (
            Decimal(str(order[k])) for k in ("entry", "stop", "target")
        )
        if not ZERO < stop < entry < target:
            blockers.append("Invalid entry/stop/target.")
            return result
        if ref["price"] and ref["price"] > entry + Decimal(
            str(order.get("atr", 0))
        ) * Decimal(".5"):
            blockers.append("Price has moved beyond the entry zone; do not chase.")
    result.update(entry=entry, stop=stop, target=target)
    fx = fx_rate(db, sec.currency, acct.currency)
    if fx is None or entry is None:
        blockers.append("A current settlement FX reference is required.")
        return result
    nav = view["market_value"]
    cash = view["cash"]
    reported = view["confirmed_equity"]
    if nav is None or nav <= 0 or cash is None:
        blockers.append("Current account valuation and verified cash are required.")
        return result
    if reported is not None and abs(nav - reported) > max(
        Decimal(5), reported * Decimal(".02")
    ):
        blockers.append(
            "Reference valuation and reported equity differ by more than 2%; reconcile first."
        )
    # Owner-confirmed cash/quantities plus current reference prices establish NAV.
    # A separately supplied broker total retains its independent discrepancy check.
    equity = min(nav, reported) if reported is not None else nav
    result["equity_basis"] = (
        "BROKER_REPORTED" if reported is not None else "MARKET_REFERENCE"
    )
    friction = max(
        acct.execution_fee_rate,
        (
            Decimal(".02")
            if sec.asset_class == "CRYPTO"
            else (
                Decimal(".0015")
                if check and check.spread_pct <= Decimal(".30")
                else Decimal(".003")
            )
        ),
    )
    unit_cost = entry * fx * (1 + friction)
    unit_loss = (
        (
            entry
            - stop
            + entry * friction
            + stop
            * (
                friction
                + (Decimal(".01") if sec.asset_class == "CRYPTO" else Decimal(".0025"))
            )
        )
        * fx
        if stop is not None
        else ZERO
    )
    exposure = {"CORE": ZERO, "ACTIVE": ZERO, "CRYPTO": ZERO}
    open_risk = ZERO
    themes = {}
    theme_risks = {}
    for holding in view["holdings"]:
        value = holding["market_value"]
        if value is None:
            continue
        exposure[holding["sleeve"]] += value
        if holding["sleeve"] == "CORE":
            continue
        key = risk_bucket(holding["sector"])
        protection = db.scalar(
            select(BrokerOrder).where(
                BrokerOrder.account_id == acct.id,
                BrokerOrder.security_id == holding["security_id"],
                BrokerOrder.side == "SELL",
                BrokerOrder.order_type == "STOP_MARKET",
                BrokerOrder.status == "WORKING",
                BrokerOrder.quantity >= holding["quantity"],
            )
        )
        # portfolio() derives this from the current, uncorrected plan lifecycle.
        # Re-reading raw legacy plans/override events here can resurrect an old
        # override and disagree with the management state already shown to owner.
        protected = protection and not holding["management_state"]["overridden"]
        if protected:
            filled = sum((l.quantity for l in db.scalars(select(Ledger).join(Fill).where(
                Fill.order_id == protection.id, Ledger.kind == "SELL",
                Ledger.id.not_in(select(Correction.ledger_id))))), ZERO)
            protected = bool(
                protection.stop_price is not None and holding["price"] is not None
                and not holding["stale"] and holding["price"] > protection.stop_price
                and protection.quantity - filled >= holding["quantity"]
            )
        holdfx = fx_rate(db, holding["currency"], acct.currency)
        risk = (
            max(
                ZERO,
                (holding["price"] - protection.stop_price)
                * holding["quantity"]
                * holdfx,
            )
            + value * friction
            if protected and holdfx
            else value
            * (Decimal(".35") if holding["asset_class"] == "CRYPTO" else Decimal(".20"))
            + value * friction
        )
        open_risk += risk
        themes[key] = themes.get(key, ZERO) + value
        theme_risks[key] = theme_risks.get(key, ZERO) + risk
    reserved = reservations(db, acct.id, ignore_recommendation)
    for key, capital, risk, value in reserved:
        if capital is None:
            blockers.append("A working order has an unknown cash reservation.")
            continue
        cash -= capital
        reserved_sec = db.get(Security, key)
        role = sleeve(reserved_sec, policy)
        exposure[role] += value
        if role == "CORE":
            continue
        open_risk += risk
        theme = risk_bucket(reserved_sec.sector)
        themes[theme] = themes.get(theme, ZERO) + value
        theme_risks[theme] = theme_risks.get(theme, ZERO) + risk
    limits = [cash / unit_cost]
    turnover = Decimal(str(metrics.get("value20") or 0))
    if turnover <= 0:
        blockers.append("Validated liquidity is unavailable.")
    limits.append(Decimal(".001") * turnover / entry)
    if core:
        target_weight = (
            policy.growth_weight
            if acct.strategy_profile == "CORE_ACTIVE"
            else Decimal(1)
        )
        limits.append(
            max(ZERO, target_weight * equity - exposure["CORE"]) / (entry * fx)
        )
    else:
        rate = (
            policy.crypto_trade_risk
            if sec.asset_class == "CRYPTO"
            else policy.trade_risk
        )
        if metrics.get("regime") in ("RISK-OFF", "NEUTRAL"):
            rate = min(rate, Decimal(".005"))
        theme = risk_bucket(sec.sector)
        limits.extend(
            [
                rate * equity / unit_loss,
                max(ZERO, policy.aggregate_risk * equity - open_risk) / unit_loss,
                max(ZERO, Decimal(".02") * equity - theme_risks.get(theme, ZERO))
                / unit_loss,
                (
                    policy.crypto_position_limit
                    if sec.asset_class == "CRYPTO"
                    else policy.company_limit
                )
                * equity
                / (entry * fx),
                max(ZERO, policy.theme_limit * equity - themes.get(theme, ZERO))
                / (entry * fx),
            ]
        )
        if acct.strategy_profile == "CORE_ACTIVE":
            limits.append(
                max(
                    ZERO,
                    policy.active_weight * equity
                    - exposure["ACTIVE"]
                    - exposure["CRYPTO"],
                )
                / (entry * fx)
            )
        if sec.asset_class == "CRYPTO":
            whole = overview(db)
            total = whole["totals"]["market_value"]
            to_cad = fx_rate(db, acct.currency, "CAD")
            crypto_value = ZERO
            for h in whole["holdings"]:
                if h["asset_class"] == "CRYPTO":
                    hfx = fx_rate(db, h["account_currency"], "CAD")
                    if h["market_value"] is None or hfx is None:
                        total = None
                        break
                    crypto_value += h["market_value"] * hfx
            for a in whole["accounts"]:
                for key, capital, risk, value in reservations(
                    db, a["account_id"], ignore_recommendation
                ):
                    if db.get(Security, key).asset_class == "CRYPTO":
                        afx = fx_rate(db, a["currency"], "CAD")
                        if value is None or afx is None:
                            total = None
                        else:
                            crypto_value += value * afx
            if total is None or to_cad is None:
                blockers.append(
                    "Complete cross-account valuation is needed for the crypto exposure limit."
                )
            else:
                limits.append(
                    max(ZERO, policy.crypto_portfolio_limit * total - crypto_value)
                    / (entry * fx * to_cad)
                )
        if metrics.get("regime") == "RISK-OFF":
            monday = now().date() - timedelta(days=now().weekday())
            entries = {
                l.security_id
                for l in db.scalars(
                    select(Ledger).where(
                        Ledger.account_id == acct.id,
                        Ledger.kind == "BUY",
                        Ledger.executed_at
                        >= pd.Timestamp(monday, tz="America/New_York").to_pydatetime(),
                        Ledger.id.not_in(select(Correction.ledger_id)),
                    )
                )
                if sleeve(db.get(Security, l.security_id), policy) != "CORE"
            }
            if (
                len(entries)
                + sum(
                    1
                    for key, _, _, _ in reserved
                    if sleeve(db.get(Security, key), policy) != "CORE"
                )
                >= 2
            ):
                blockers.append("Risk-off new-entry limit reached for this week.")
    maximum = max(ZERO, min(limits))
    quantum = (
        Decimal(".00000001")
        if acct.fractional_shares or sec.asset_class == "CRYPTO"
        else Decimal(1)
    )
    quantity = maximum.quantize(quantum, rounding=ROUND_FLOOR)
    if proposal.get("proposed_quantity"):
        try:
            proposed = Decimal(proposal["proposed_quantity"])
            if not proposed.is_finite() or proposed <= 0:
                raise ValueError()
            quantity = min(quantity, proposed.quantize(quantum, rounding=ROUND_FLOOR))
        except Exception:
            blockers.append("The proposed quantity is invalid.")
    if quantity <= 0:
        blockers.append(
            "No cash, allocation, liquidity or risk headroom for this entry."
        )
    if (
        proposal.get("research_status") not in (None, "COMPLETE")
        or proposal.get("evidence_quality") not in (None, "HIGH")
        or proposal.get("missing_information")
    ):
        blockers.append(
            "Resolve the research evidence gaps before increasing exposure."
        )
    result.update(
        quantity=str(quantity),
        capital_required=quantity * unit_cost,
        potential_loss=quantity * unit_loss if stop is not None else None,
        eligible=not blockers,
    )
    return result
