"""Dated, causal market context; a regime is evidence, never a price forecast."""

import math

import pandas as pd


def trend_regime(frame, expected=None):
    """Compare several horizons using completed benchmark sessions only.

    Callers align the frame to its trading calendar. Gaps are not forward-filled:
    an unavailable current regime must not silently become normal entry risk.
    """
    result = dict(
        regime="UNKNOWN",
        through=None,
        observations=0,
        fast_trend=None,
        intermediate_trend=None,
        long_trend=None,
        previous_regime=None,
        previous_through=None,
        changed_over_five_sessions=None,
        missing=[],
        interpretation="Trend context for risk and research; not a forecast or an automatic exit.",
    )
    if frame.empty or "Close" not in frame or "Adj Close" not in frame:
        result["missing"].append("Benchmark completed daily prices unavailable.")
        return result
    data = frame.loc[frame.index.date <= expected].copy() if expected else frame.copy()
    if data.empty:
        result["missing"].append("No benchmark prices at or before the completed session.")
        return result
    result.update(through=data.index[-1].date().isoformat(), observations=len(data))
    if expected and data.index[-1].date() != expected:
        result["missing"].append("Benchmark does not reach the expected completed session.")
    if len(data) < 221:
        result["missing"].append("At least 221 aligned sessions are required for the 200-session trend and slope.")
    recent = data[["Close", "Adj Close"]].iloc[-221:]
    if not recent.map(lambda x: pd.notna(x) and math.isfinite(x) and x > 0).all().all():
        result["missing"].append("Benchmark has missing or invalid aligned observations.")
    if result["missing"]:
        return result

    close = data.Close
    adjusted = data["Adj Close"]
    measures = pd.DataFrame(index=data.index)
    for window, slope_window in ((20, 5), (50, 10), (200, 21)):
        average = close.rolling(window).mean()
        measures[f"sma{window}"] = average
        measures[f"sma{window}_slope{slope_window}"] = average.pct_change(
            slope_window, fill_method=None
        )
    for window in (10, 21, 63):
        measures[f"momentum{window}"] = adjusted.pct_change(window, fill_method=None)

    def classify(position):
        row = measures.iloc[position]
        price = float(close.iloc[position])
        if row.isna().any():
            return None
        fast = (
            "UP" if price > row.sma20 and row.sma20_slope5 > 0 and row.momentum10 > 0
            else "DOWN" if price < row.sma20 and row.sma20_slope5 < 0 and row.momentum10 < 0
            else "MIXED"
        )
        intermediate = (
            "UP" if price > row.sma50 and row.sma50_slope10 > 0
            else "DOWN" if price < row.sma50 and row.sma50_slope10 < 0
            else "MIXED"
        )
        long = (
            "UP" if price > row.sma200 and row.sma200_slope21 >= 0
            else "DOWN" if price < row.sma200 and row.sma200_slope21 < 0
            else "MIXED"
        )
        regime = (
            "RISK-ON" if fast == intermediate == long == "UP"
            else "RISK-OFF" if long == "DOWN" or fast == intermediate == "DOWN"
            else "NEUTRAL"
        )
        return dict(regime=regime, fast_trend=fast, intermediate_trend=intermediate, long_trend=long)

    result.update(classify(-1))
    result.update({k: float(v) for k, v in measures.iloc[-1].items()})
    result["close"] = float(close.iloc[-1])
    previous = classify(-6) if len(data) >= 226 else None
    if previous:
        result.update(
            previous_regime=previous["regime"],
            previous_through=data.index[-6].date().isoformat(),
            changed_over_five_sessions=previous["regime"] != result["regime"],
        )
    return result
