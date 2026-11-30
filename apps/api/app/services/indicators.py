"""Causal features and position-trend signals shared by live and historical runs."""

from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_HALF_UP
import math

import pandas as pd


@dataclass(frozen=True)
class Rule:
    name: str
    lookback: int
    trail_atr: float


ACTIVE_RULES = tuple(
    Rule(f"POSITION_{n}_{k:g}ATR", n, k) for n in (55, 100) for k in (3.0, 4.0)
)
RULES = {r.name: r for r in ACTIVE_RULES}


def price(value, precision=2):
    return float(
        Decimal(str(value)).quantize(Decimal(10) ** -precision, rounding=ROUND_HALF_UP)
    )


def risk_bucket(sector):
    """Conservative sector umbrellas avoid splitting one theme across labels.

    In particular Consumer/Cyclical/Defensive must share one cap. Energy and
    utilities/telecom share an umbrella because pipelines cross vendor sectors.
    Final issuer research may assign narrower primary themes, never looser caps.
    """
    text = str(sector).lower()
    if "consumer" in text:
        return "consumer & retail"
    if any(k in text for k in ("energy", "utilities", "communication")):
        return "energy/pipelines/utilities/telecom umbrella"
    if "material" in text:
        return "materials umbrella"
    if "financial" in text:
        return "banks/insurance"
    if "industrial" in text:
        return "industrials/transport/defence umbrella"
    if "technolog" in text or "software" in text:
        return "software/tech"
    return "other/unknown umbrella"


def rule_manifest():
    return [asdict(r) for r in ACTIVE_RULES]


def features(df):
    out = df.copy()
    c, h, l = (out[k] for k in ("Close", "High", "Low"))
    for n in (50, 200):
        out[f"sma{n}"] = c.rolling(n).mean()
    for n in (63, 126, 252):
        out[f"ret{n}"] = out["Adj Close"].pct_change(n, fill_method=None)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(
        axis=1
    )
    seeded = tr.copy() * float("nan")
    if len(tr) > 14:
        seeded.iloc[14] = tr.iloc[1:15].mean()
        seeded.iloc[15:] = tr.iloc[15:]
    out["atr"] = seeded.ewm(alpha=1 / 14, adjust=False, ignore_na=False).mean()
    out["value20"] = (c * out["Volume"]).rolling(20).median()
    out["aligned252"] = c.rolling(253).count() == 253
    for n in (55, 100):
        out[f"prior_hi{n}"] = h.shift().rolling(n).max()
    return out


class PriceHistory:
    def __init__(self, frame):
        self.frame = features(frame)
        self.columns = {c: self.frame[c].to_numpy(dtype=float) for c in self.frame}
        self.index = self.frame.index

    def v(self, key, i):
        values = self.columns.get(key)
        return float(values[i]) if values is not None else float("nan")

    def eligible(self, i):
        return (
            i >= 252
            and self.v("aligned252", i) == 1
            and math.isfinite(self.v("ret126", i))
            and math.isfinite(self.v("ret252", i))
            and self.v("value20", i) > 0
            and self.v("atr", i) > 0
            and all(
                math.isfinite(self.v(k, i)) and self.v(k, i) > 0
                for k in ("Open", "High", "Low", "Close")
            )
        )


def signal(history, i, rule, top_percent, risk_off=False, precision=2):
    """Use completed close i; the order can first execute in session i+1."""
    h = history
    if not h.eligible(i) or top_percent > (20 if risk_off else 30):
        return None
    c, atr = h.v("Close", i), h.v("atr", i)
    if not (
        c > h.v(f"prior_hi{rule.lookback}", i)
        and c > h.v("sma50", i) > h.v("sma200", i)
    ):
        return None
    entry = price(c + 0.25 * atr, precision)
    stop = price(entry - rule.trail_atr * atr, precision)
    if stop <= 0:
        return None
    return {
        "route": "PT",
        "entry": entry,
        "stop": stop,
        "target": price(entry + 2 * (entry - stop), precision),
        "order": "limit",
        "atr": atr,
    }


def fill_price(order, opening, high, low):
    return min(opening, order["entry"]) if low <= order["entry"] else None
