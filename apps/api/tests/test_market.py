from datetime import datetime, timezone
import numpy as np
import pandas as pd
import pytest
from app.services.market import indicators, validate_bars, completed_session
from app.services.regime import trend_regime
from app.core import DomainError


def bars(n=270):
    close = np.arange(n, dtype=float) + 100
    return pd.DataFrame(
        {
            "Open": close,
            "High": close + 2,
            "Low": close - 2,
            "Close": close,
            "Adj Close": close,
            "Volume": 1000000,
        },
        index=pd.bdate_range("2025-01-01", periods=n),
    )


def test_mathematical_indicators_and_seeded_wilder_atr():
    frame = bars()
    result = indicators(frame, frame)
    assert result["sma20"] == pytest.approx(frame.Close.iloc[-20:].mean())
    assert result["sma50"] == pytest.approx(frame.Close.iloc[-50:].mean())
    assert result["sma200"] == pytest.approx(frame.Close.iloc[-200:].mean())
    assert result["atr"] == pytest.approx(4)
    assert result["rsi14"] == pytest.approx(100)
    assert result["relative_volume"] == pytest.approx(1)
    assert result["relative_strength"] == pytest.approx(0)
    assert result["relative_momentum10"] == pytest.approx(0)
    assert result["relative_momentum21"] == pytest.approx(0)
    assert result["ret63"] == pytest.approx(369 / 306 - 1)
    assert result["volatility"] > 0


def test_market_regime_detects_a_few_week_selloff_before_long_trend_breaks():
    frame = bars()
    prices = np.r_[np.linspace(100, 300, 249), np.linspace(299, 250, 21)]
    frame.loc[:, "Close"] = prices
    frame.loc[:, "Adj Close"] = prices
    result = trend_regime(frame, frame.index[-1].date())
    assert result["regime"] == "RISK-OFF"
    assert result["fast_trend"] == result["intermediate_trend"] == "DOWN"
    assert result["long_trend"] == "UP"
    assert result["momentum21"] == pytest.approx(250 / 300 - 1)
    assert result["previous_regime"] == "NEUTRAL"
    assert result["changed_over_five_sessions"]
    assert result["through"] == frame.index[-1].date().isoformat()
    assert not result["missing"]


def test_market_regime_uses_completed_sessions_without_future_leakage():
    frame = bars()
    expected = frame.index[-2].date()
    frame.loc[frame.index[-1], ["Close", "Adj Close"]] = 1
    result = trend_regime(frame, expected)
    assert result["regime"] == "RISK-ON"
    assert result["through"] == expected.isoformat()
    assert result["close"] == frame.Close.iloc[-2]
    assert not result["changed_over_five_sessions"]


@pytest.mark.parametrize("problem", ["history", "gap", "stale", "invalid"])
def test_market_regime_requires_current_complete_aligned_prices(problem):
    frame = bars()
    expected = frame.index[-1].date()
    if problem == "history":
        frame = frame.iloc[-220:]
    elif problem == "gap":
        frame.loc[frame.index[-30], "Close"] = np.nan
    elif problem == "stale":
        frame = frame.iloc[:-1]
    else:
        frame.loc[frame.index[-1], "Close"] = float("inf")
    result = trend_regime(frame, expected)
    assert result["regime"] == "UNKNOWN"
    assert result["missing"]


def test_flat_market_regime_is_neutral():
    frame = bars()
    frame.loc[:, ["Close", "Adj Close"]] = 100
    result = trend_regime(frame)
    assert result["regime"] == "NEUTRAL"
    assert result["momentum21"] == 0


def test_market_context_aligns_exchange_sessions_and_retains_source(db):
    import exchange_calendars as xc
    from sqlalchemy import select
    from app.models import Bar, Observation
    from app.services.common import security
    from app.services.market import market_context

    at = datetime(2026, 10, 13, 23, tzinfo=timezone.utc)
    benchmark = security(db, "SPY", create=True)
    benchmark.verified = True
    sessions = xc.get_calendar("XNYS").sessions_in_range("2025-01-01", "2026-10-13")[-270:]
    for i, session in enumerate(sessions):
        price = 100 + i
        db.add(Bar(security_id=benchmark.id, session=session.date(), open=price,
                   high=price + 2, low=price - 2, close=price, adjusted_close=price,
                   volume=1000000, source="Test benchmark history"))
    url = "https://example.com/benchmark/history"
    db.add(Observation(security_id=benchmark.id, kind="MARKET_HISTORY",
                       source_url=url, data={}, fingerprint="benchmark-history"))
    db.flush()
    sec = security(db, "AAPL", create=True)
    result = market_context(db, sec, at=at)
    assert result["regime"] == "RISK-ON"
    assert result["expected_session"] == result["through"] == "2026-10-13"
    assert result["source_url"] == url and result["retrieved_at"]
    # A missing completed exchange session is a gap, even with many older bars.
    db.delete(db.scalar(select(Bar).where(
        Bar.security_id == benchmark.id, Bar.session == sessions[-3].date()
    )))
    db.flush()
    result = market_context(db, sec, at=at)
    assert result["regime"] == "UNKNOWN" and result["missing"]


@pytest.mark.parametrize(
    "column,value",
    [
        ("Close", float("nan")),
        ("High", 1),
        ("Low", -1),
        ("Volume", -1),
        ("Adj Close", 0),
    ],
)
def test_market_validation_rejects_corrupt_values(column, value):
    frame = bars()
    frame.loc[frame.index[-1], column] = value
    with pytest.raises(DomainError):
        validate_bars(frame)


def test_flat_rsi_and_completed_exchange_holiday():
    frame = bars()
    frame.loc[:, "Close"] = 100
    frame.loc[:, "Adj Close"] = 100
    assert indicators(frame)["rsi14"] == 50
    # Canadian Thanksgiving 2026 is not a trading session.
    assert (
        completed_session(datetime(2026, 10, 12, 23, tzinfo=timezone.utc)).isoformat()
        == "2026-10-09"
    )


def test_crypto_provider_uses_venue_candles_and_asset_volume(monkeypatch):
    import json
    import app.providers as providers

    payload = {
        "error": [],
        "result": {
            "XXBTZCAD": [
                [1793491200, "100", "110", "90", "105", "101", "2.5", 20],
                [1793577600, "105", "115", "100", "110", "108", "3", 30],
            ],
            "last": 1793577600,
        },
    }
    calls = []
    monkeypatch.setattr(
        providers,
        "public_get",
        lambda url: calls.append(url) or json.dumps(payload).encode(),
    )
    frame = providers.YahooProvider().crypto_history("BTC-CAD")
    valid = validate_bars(frame)
    assert list(valid.Volume) == [2.5, 3]
    assert valid.Close.iloc[0] == 105
    assert "pair=XBTCAD" in calls[0]
    assert frame.attrs["source"] == "Kraken public daily OHLC"


def test_crypto_refresh_excludes_unfinished_candle_and_preserves_source(
    db, monkeypatch
):
    from datetime import timedelta
    from types import SimpleNamespace
    from sqlalchemy import select
    from app.core import now
    from app.models import Bar
    from app.services.common import security
    from app.services.market import refresh

    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    dates = pd.date_range(now().date() - timedelta(days=2), periods=3, tz="UTC")
    frame = pd.DataFrame(
        {
            "Open": 100,
            "High": 110,
            "Low": 90,
            "Close": 105,
            "Adj Close": 105,
            "Volume": 10,
        },
        index=dates,
    )
    frame.attrs = {
        "source": "Kraken public daily OHLC",
        "source_url": "https://api.kraken.com/0/public/OHLC?pair=XBTCAD&interval=1440",
    }
    provider = SimpleNamespace(
        information=lambda symbol: dict(
            currency="CAD", quoteType="CRYPTOCURRENCY", longName="Bitcoin"
        ),
        crypto_history=lambda symbol: frame,
        history=lambda symbol: pytest.fail("Do not use ambiguous Yahoo crypto volume"),
        news=lambda symbol: [],
    )
    result = refresh(db, "BTC-CAD", provider=provider)
    rows = list(
        db.scalars(select(Bar).where(Bar.security_id == security(db, "BTC-CAD").id))
    )
    assert len(rows) == 2 and max(r.session for r in rows) == now().date() - timedelta(
        days=1
    )
    assert all(r.source == "Kraken public daily OHLC" and r.volume == 10 for r in rows)


@pytest.mark.parametrize("age_minutes", [0, 60])
def test_crypto_history_gap_only_accepts_current_quote_without_inventing_bars(
    db, monkeypatch, age_minutes
):
    from datetime import timedelta
    from types import SimpleNamespace
    from decimal import Decimal
    from sqlalchemy import select, func
    from app.core import now
    from app.models import Bar, Quote, Observation
    from app.services.common import security
    from app.services.market import refresh
    from app.services.portfolio import reference

    monkeypatch.setattr("app.services.market.retry", lambda call: call())

    def missing(symbol):
        raise DomainError("Venue does not list this CAD pair")

    provider = SimpleNamespace(
        information=lambda symbol: dict(
            currency="CAD",
            quoteType="CRYPTOCURRENCY",
            longName="Shiba Inu",
            regularMarketPrice="0.00001342",
            regularMarketTime=(now() - timedelta(minutes=age_minutes)).timestamp(),
        ),
        crypto_history=missing,
    )
    if age_minutes:
        result = refresh(db, "SHIB-CAD", provider=provider)
        assert result["reference_only"] and result["missing"]
        assert not list(db.scalars(select(Quote)))
        # Missing history/quote must not roll back independently fetched facts.
        assert db.scalar(select(Observation).where(Observation.kind == "FUNDAMENTALS"))
        return
    result = refresh(db, "SHIB-CAD", provider=provider)
    assert result["reference_only"] and result["bars"] == 0 and result["missing"]
    sec = security(db, "SHIB-CAD")
    ref = reference(db, sec)
    assert ref["price"] == Decimal("0.00001342") and not ref["stale"]
    assert sec.currency == "CAD" and sec.verified
    assert db.scalar(select(func.count()).select_from(Bar)) == 0
    gap = db.scalar(select(Observation).where(Observation.kind == "MARKET_HISTORY_GAP"))
    assert gap.data["reference_only"]
