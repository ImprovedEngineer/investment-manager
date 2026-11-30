"""Causal research simulator. Never reads/writes account ledgers or simulates AI knowledge."""

from dataclasses import dataclass, asdict
from hashlib import sha256
import json
import math
from pathlib import Path
import pandas as pd
import numpy as np
from . import indicators
from .indicators import PriceHistory, RULES, signal, risk_bucket


@dataclass(frozen=True)
class Assumptions:
    starting_cash: float = 10000
    fee: float = 0.003
    stop_slippage: float = 0.0025
    core_weight: float = 0.8
    trade_risk: float = 0.01
    aggregate_risk: float = 0.04
    theme_risk: float = 0.02
    company_limit: float = 0.15
    theme_limit: float = 0.30
    minimum_turnover: float = 1000000
    exit_rule: str = "TRAIL_4ATR"
    warmup: int = 252


POLICY_GAPS = (
    ("REGIME", "The simulator uses its original two-state SMA50 regime. Live decisions use additional horizons, transition states and instrument-specific benchmarks."),
    ("SIZING_AND_ACCOUNT", "Historical float sizing is a separate implementation. Live Decimal sizing also checks account restrictions, current confirmations, approved intents, broker orders, FX and unprotected positions."),
    ("EXIT_MANAGEMENT", "Trailing 4ATR and fixed 2R are alternative simulated exits. Live new targets are reviews, and frozen legacy commitments and dated owner decisions govern actual management."),
    ("RESEARCH_AND_EVENTS", "Issuer events, primary-source checks, news, geopolitics and AI vetoes are not simulated. Current model knowledge cannot be treated as historical news evidence."),
    ("ALLOCATION_AND_EXECUTION", "The study assumes monthly core rebalancing and next-session daily-bar fills. These assumptions do not reproduce discretionary owner approvals, actual executions or all live account types."),
    ("UNIVERSE_AND_COSTS", "The study does not reconstruct historical constituents or delistings and excludes API operating costs, taxes, cash interest and actual broker-specific execution costs."),
)

REQUIRED_VALIDATION = (
    "Freeze one shared live/simulator entry, regime, allocation, sizing and management policy before claiming a live-policy backtest.",
    "Predeclare hypotheses and thresholds; reserve untouched time periods or forward observations and record every tested alternative.",
    "Use point-in-time universes including delistings, source versions, corporate actions and observed data availability.",
    "Compare cash-flow-matched S&P 500 total-return wealth, drawdowns and risk with currency, trading friction and API operating costs included.",
    "Stress costs, gaps, missing data and reasonable parameter changes; do not select the best exit after inspecting this study.",
    "Measure technical-only, regime-assisted and AI-assisted decisions prospectively with vetoes, owner decisions and confirmed fills recorded separately.",
)


def research_policy_manifest(assumptions=Assumptions()):
    """Describe the implemented historical hypothesis without relabeling live rules.

    Source digests identify the actual engine and shared indicator implementation.
    They are reproducibility metadata, not an attestation of profitable behavior.
    """
    return dict(
        schema_version=1,
        engine="ORIGINAL_CANADIAN_EQUITY_TECHNICAL_STUDY",
        source_sha256={
            "backtest.py": sha256(Path(__file__).read_bytes()).hexdigest(),
            "indicators.py": sha256(Path(indicators.__file__).read_bytes()).hexdigest(),
        },
        assumptions=asdict(assumptions),
        entry_rule=asdict(RULES["POSITION_100_4ATR"]),
        shared_components=["indicators.features", "indicators.PriceHistory", "indicators.signal", "indicators.risk_bucket"],
        regime="RISK_OFF iff regime-series close <= SMA50 and SMA50 < its value five completed sessions earlier; otherwise normal.",
        ranking="Mean 63/126-session adjusted relative return against the supplied regime series; top 30%, or 20% in risk-off.",
        sizing="Original simulator float sizing with cash, loss, company, theme, liquidity and active-sleeve limits; 0.5% entry loss and two weekly entries in risk-off.",
        allocation="Core weight targeted monthly at the following open; whole shares; residual cash earns no interest.",
        exits=assumptions.exit_rule,
        execution="Next-session one-day limits; adverse stop precedence, gap/slippage assumptions, and terminal liquidation charges.",
        performance_benchmark="Supplied core series adjusted closes with reinvested-distribution proxy and matching assumed entry/exit fees. The CLI supplies VFV.TO.",
        input_identities="Symbols, sectors and immutable data hashes must be retained in the enclosing report; the array-only simulator cannot attest to their provenance.",
    )


def policy_fingerprint(manifest):
    return sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _identified_policy(result):
    if not isinstance(result, dict) or not isinstance(manifest := result.get("research_policy"), dict):
        return False
    sources = manifest.get("source_sha256")
    if (manifest.get("schema_version") != 1
            or manifest.get("engine") != "ORIGINAL_CANADIAN_EQUITY_TECHNICAL_STUDY"
            or not isinstance(manifest.get("assumptions"), dict)
            or not isinstance(manifest.get("entry_rule"), dict)
            or not isinstance(sources, dict)):
        return False
    if any(not isinstance(sources.get(name), str) or len(sources[name]) != 64
           or any(char not in "0123456789abcdef" for char in sources[name])
           for name in ("backtest.py", "indicators.py")):
        return False
    try:
        return result.get("policy_fingerprint") == policy_fingerprint(manifest)
    except (TypeError, ValueError):
        return False


def report_validation(report):
    """Read new and archived reports without assigning current rules to old runs."""
    scenarios = list((report.get("scenarios") or {}).values())
    identified = bool(scenarios) and all(_identified_policy(result) for result in scenarios)
    return dict(
        status="RESEARCH_ONLY" if identified else "LEGACY_UNVERIFIED",
        live_policy_supported=False,
        policy_fingerprints=sorted({result["policy_fingerprint"] for result in scenarios}) if identified else [],
        shared_components=["indicators.features", "indicators.PriceHistory", "indicators.signal", "indicators.risk_bucket"] if identified else [],
        policy_gaps=[dict(code=code, description=description) for code, description in POLICY_GAPS],
        required_validation=list(REQUIRED_VALIDATION),
        note=(
            "Technical research simulation only. Its recorded policy differs from the live advisor and has no independent validation of an after-cost S&P 500 advantage."
            if identified else
            "Archived technical research simulation. Its policy fingerprint was not retained or does not match its manifest; a match to the live advisor is unverified. No live-policy or after-cost S&P 500 advantage is established."
        ),
    )


def stop_fill(opening, low, stop, slippage):
    return min(opening, stop) * (1 - slippage) if low <= stop else None


def summarize(curve, key="value"):
    values = np.array([r[key] for r in curve], dtype=float)
    returns = values[1:] / values[:-1] - 1
    years = (
        pd.Timestamp(curve[-1]["date"]) - pd.Timestamp(curve[0]["date"])
    ).days / 365.25
    draw = values / np.maximum.accumulate(values) - 1
    return dict(
        start=curve[0]["date"],
        end=curve[-1]["date"],
        sessions=len(curve) - 1,
        ending_value=float(values[-1]),
        total_return=float(values[-1] / values[0] - 1),
        cagr=float((values[-1] / values[0]) ** (1 / years) - 1) if years > 0 else None,
        max_drawdown=float(draw.min()),
        sharpe=(
            float(returns.mean() / returns.std(ddof=1) * math.sqrt(252))
            if len(returns) > 2 and returns.std(ddof=1) > 0
            else None
        ),
    )


def simulate(frames, core, benchmark, sectors, assumptions=Assumptions()):
    a = assumptions
    if a.exit_rule not in ("TRAIL_4ATR", "FIXED_2R"):
        raise ValueError("Unknown exit assumption")
    dates = core.index
    if len(dates) <= a.warmup + 2:
        raise ValueError("Insufficient completed history after warmup")
    frames = {s: f.reindex(dates) for s, f in frames.items()}
    histories = {s: PriceHistory(f) for s, f in frames.items()}
    benchmark = benchmark.reindex(dates)
    benchmark50 = benchmark.Close.rolling(50).mean()
    relative = {
        s: (
            (
                f["Adj Close"] / f["Adj Close"].shift(63)
                - benchmark["Adj Close"] / benchmark["Adj Close"].shift(63)
            )
            + (
                f["Adj Close"] / f["Adj Close"].shift(126)
                - benchmark["Adj Close"] / benchmark["Adj Close"].shift(126)
            )
        )
        / 2
        for s, f in frames.items()
    }
    cash = a.starting_cash
    core_qty = 0
    positions = {}
    trades = []
    curve = []
    fees = 0
    gaps = set()
    planned = []
    core_order = 0
    weekly = {}
    signals_seen = 0
    last_prices = {}

    def mark(i):
        for s, p in positions.items():
            price = frames[s].Close.iloc[i]
            if pd.notna(price):
                last_prices[s] = float(price)
            else:
                gaps.add((s, str(dates[i].date())))
        return (
            cash
            + core_qty * float(core.Close.iloc[i])
            + sum(p["quantity"] * last_prices[s] for s, p in positions.items())
        )

    def close_position(s, px, i, reason):
        nonlocal cash, fees
        p = positions.pop(s)
        gross = p["quantity"] * px
        cost = gross * a.fee
        fees += cost
        cash += gross - cost
        trades.append(
            dict(
                symbol=s,
                entered=p["entered"],
                exited=str(dates[i].date()),
                quantity=p["quantity"],
                entry=p["entry"],
                exit=px,
                reason=reason,
                net_pnl=gross - cost + p["dividends"] - p["cost"],
                holding_sessions=i - p["entry_index"],
            )
        )

    for i in range(a.warmup, len(dates)):
        if i > a.warmup:
            cash += core_qty * float(
                core["Dividends"].iloc[i] if "Dividends" in core else 0
            )
            for s, p in list(positions.items()):
                div = frames[s]["Dividends"].iloc[i] if "Dividends" in frames[s] else 0
                if pd.notna(div):
                    cash += p["quantity"] * float(div)
                    p["dividends"] += p["quantity"] * float(div)
                row = frames[s].iloc[i]
                if not all(pd.notna(row[k]) for k in ("Open", "High", "Low", "Close")):
                    continue
                px = stop_fill(
                    float(row.Open), float(row.Low), p["stop"], a.stop_slippage
                )
                if px is not None:
                    close_position(s, px, i, "STOP")
                    continue
                if a.exit_rule == "FIXED_2R" and row.High >= p["target"]:
                    close_position(s, max(float(row.Open), p["target"]), i, "TARGET")
            # Core rebalance orders were fixed at the previous close, not today's close.
            if core_order:
                px = float(core.Open.iloc[i])
                q = (
                    core_order
                    if core_order < 0
                    else min(core_order, math.floor(max(0, cash) / (px * (1 + a.fee))))
                )
                q = max(q, -core_qty)
                charge = abs(q) * px * a.fee
                fees += charge
                cash -= q * px + charge
                core_qty += q
            for ticket in planned:
                s = ticket["symbol"]
                row = frames[s].iloc[i]
                if s in positions or not all(
                    pd.notna(row[k]) for k in ("Open", "High", "Low", "Close")
                ):
                    continue
                if row.Low > ticket["entry"]:
                    continue
                px = min(float(row.Open), ticket["entry"])
                q = min(
                    ticket["quantity"], math.floor(max(0, cash) / (px * (1 + a.fee)))
                )
                if q <= 0:
                    continue
                charge = q * px * a.fee
                fees += charge
                cash -= q * px + charge
                positions[s] = dict(
                    quantity=q,
                    entry=px,
                    cost=q * px + charge,
                    entered=str(dates[i].date()),
                    entry_index=i,
                    stop=ticket["stop"],
                    target=ticket["target"],
                    peak=px,
                    dividends=0,
                )
                last_prices[s] = px
                week = str(dates[i].isocalendar()[:2])
                weekly[week] = weekly.get(week, 0) + 1
                # Daily-bar ambiguity is adverse: a stop may occur after the limit fills.
                stopped = stop_fill(
                    float(row.Open) if row.Open <= ticket["entry"] else ticket["entry"],
                    float(row.Low),
                    ticket["stop"],
                    a.stop_slippage,
                )
                if stopped is not None:
                    close_position(s, stopped, i, "ENTRY_DAY_STOP")
                elif (
                    a.exit_rule == "FIXED_2R"
                    and row.Open <= ticket["entry"]
                    and row.High >= ticket["target"]
                ):
                    close_position(s, ticket["target"], i, "TARGET")
        nav = mark(i)
        for s, p in positions.items():
            row = frames[s].iloc[i]
            atr = histories[s].v("atr", i)
            if pd.notna(row.Close) and math.isfinite(atr):
                p["peak"] = max(p["peak"], float(row.Close))
                if a.exit_rule == "TRAIL_4ATR":
                    p["stop"] = max(p["stop"], p["peak"] - 4 * atr)
        benchmark_value = (
            a.starting_cash
            if i == a.warmup
            else a.starting_cash
            / (1 + a.fee)
            * float(core["Adj Close"].iloc[i] / core["Adj Close"].iloc[a.warmup])
        )
        curve.append(
            dict(
                date=str(dates[i].date()),
                value=nav,
                benchmark=benchmark_value,
                cash=cash,
                core_value=core_qty * float(core.Close.iloc[i]),
                active_value=sum(
                    p["quantity"] * last_prices[s] for s, p in positions.items()
                ),
            )
        )
        if i == len(dates) - 1:
            break
        core_order = 0
        if i == a.warmup or dates[i + 1].month != dates[i].month:
            target = math.floor(a.core_weight * nav / float(core.Close.iloc[i]))
            core_order = target - core_qty
            if core_order > 0:
                core_order = min(
                    core_order,
                    math.floor(
                        max(0, cash) / (float(core.Close.iloc[i]) * (1 + a.fee))
                    ),
                )
        available = cash - max(0, core_order) * float(core.Close.iloc[i]) * (1 + a.fee)
        exposure = sum(p["quantity"] * last_prices[s] for s, p in positions.items())
        openrisk = 0
        themes = {}
        theme_risks = {}
        for s, p in positions.items():
            value = p["quantity"] * last_prices[s]
            theme = risk_bucket(sectors.get(s, "Unknown"))
            risk = (
                max(0, last_prices[s] - p["stop"]) * p["quantity"]
                + value * a.fee
                + p["quantity"] * p["stop"] * (a.fee + a.stop_slippage)
            )
            themes[theme] = themes.get(theme, 0) + value
            theme_risks[theme] = theme_risks.get(theme, 0) + risk
            openrisk += risk
        sma = benchmark50.iloc[i]
        riskoff = (
            pd.notna(sma)
            and benchmark.Close.iloc[i] <= sma
            and sma < benchmark50.iloc[i - 5]
        )
        qualified = [
            s
            for s, h in histories.items()
            if h.eligible(i)
            and h.v("value20", i) >= a.minimum_turnover
            and pd.notna(relative[s].iloc[i])
        ]
        qualified.sort(key=lambda s: relative[s].iloc[i], reverse=True)
        planned = []
        week = str(dates[i + 1].isocalendar()[:2])
        new_entries = weekly.get(week, 0)
        for rank, s in enumerate(qualified):
            if s in positions:
                continue
            order = signal(
                histories[s],
                i,
                RULES["POSITION_100_4ATR"],
                100 * rank / max(1, len(qualified) - 1),
                riskoff,
            )
            if not order:
                continue
            signals_seen += 1
            if riskoff and new_entries >= 2:
                continue
            e, stop = order["entry"], order["stop"]
            loss = e - stop + e * a.fee + stop * (a.fee + a.stop_slippage)
            theme = risk_bucket(sectors.get(s, "Unknown"))
            limits = [
                available / (e * (1 + a.fee)),
                (0.005 if riskoff else a.trade_risk) * nav / loss,
                max(0, a.aggregate_risk * nav - openrisk) / loss,
                max(0, a.theme_risk * nav - theme_risks.get(theme, 0)) / loss,
                a.company_limit * nav / e,
                max(0, a.theme_limit * nav - themes.get(theme, 0)) / e,
                max(0, (1 - a.core_weight) * nav - exposure) / e,
                0.001 * histories[s].v("value20", i) / e,
            ]
            q = math.floor(max(0, min(limits)))
            if q <= 0:
                continue
            planned.append(dict(symbol=s, quantity=q, **order))
            available -= q * e * (1 + a.fee)
            exposure += q * e
            openrisk += q * loss
            themes[theme] = themes.get(theme, 0) + q * e
            theme_risks[theme] = theme_risks.get(theme, 0) + q * loss
            new_entries += 1
    # Comparable terminal liquidation costs are included for both portfolio and benchmark.
    for s in list(positions):
        close_position(s, last_prices[s], len(dates) - 1, "END_OF_TEST")
    gross = core_qty * float(core.Close.iloc[-1])
    fees += gross * a.fee
    cash += gross * (1 - a.fee)
    curve[-1].update(value=cash, cash=cash, core_value=0, active_value=0)
    curve[-1]["benchmark"] *= 1 - a.fee
    metrics = summarize(curve)
    metrics.update(
        fees=fees,
        closed_trades=len(trades),
        signals=signals_seen,
        win_rate=(
            sum(t["net_pnl"] > 0 for t in trades) / len(trades) if trades else None
        ),
        profit_factor=(
            sum(max(0, t["net_pnl"]) for t in trades)
            / (-sum(min(0, t["net_pnl"]) for t in trades))
            if any(t["net_pnl"] < 0 for t in trades)
            else None
        ),
    )
    yearly = []
    for year in sorted({r["date"][:4] for r in curve}):
        indices = [n for n, r in enumerate(curve) if r["date"][:4] == year]
        first, last = curve[max(0, indices[0] - 1)], curve[indices[-1]]
        yearly.append(
            dict(
                year=year,
                portfolio=last["value"] / first["value"] - 1,
                benchmark=last["benchmark"] / first["benchmark"] - 1,
            )
        )
    manifest = research_policy_manifest(a)
    return dict(
        assumptions=asdict(a),
        research_policy=manifest,
        policy_fingerprint=policy_fingerprint(manifest),
        live_policy_supported=False,
        metrics=metrics,
        benchmark=summarize(curve, "benchmark"),
        curve=curve,
        trades=trades,
        data_gaps=[dict(symbol=s, date=d) for s, d in sorted(gaps)],
        yearly=yearly,
    )
