from datetime import datetime, timedelta
from decimal import Decimal
import math
import re
from urllib.parse import quote, urlparse
import numpy as np
import pandas as pd
import exchange_calendars as xc
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from ..models import (
    Bar,
    CorporateAction,
    Observation,
    Security,
    ScreenResult,
    Quote,
    FxRate,
)
from ..core import DomainError, now, digest, jsonable, config
from ..providers import YahooProvider, retry, issuer_feed, sec_submissions
from .common import security, settings, audit
from .indicators import features, PriceHistory, RULES, signal
from .regime import trend_regime
from .feeds import due, health, diagnostic, circuit_open, circuit_result, feed_health
from .sources import discover_sources
from .evidence_selection import evidence_time


def completed_session(at=None, sec=None):
    at = at or now()
    if sec and sec.asset_class == "CRYPTO":
        return at.date() - timedelta(days=1)
    calendar = xc.get_calendar(
        sec.exchange if sec and sec.exchange in ("XTSE", "XNYS", "XNAS") else "XTSE"
    )
    dates = calendar.sessions_in_range(
        pd.Timestamp(at.date() - timedelta(days=15)), pd.Timestamp(at.date())
    )
    complete = [
        s
        for s in dates
        if calendar.session_close(s).to_pydatetime() + timedelta(minutes=20) <= at
    ]
    if not complete:
        raise DomainError("Exchange calendar could not establish a completed session")
    return complete[-1].date()


def validate_bars(frame):
    fields = ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
    if frame.empty or any(f not in frame for f in fields) or frame.index.has_duplicates:
        raise DomainError("Missing or duplicate OHLCV data")
    frame = frame[fields].astype(float)
    if not np.isfinite(frame.to_numpy()).all():
        raise DomainError("Non-finite market observations")
    if (
        (frame[["Open", "High", "Low", "Close", "Adj Close"]] <= 0).any(axis=1)
        | (frame.Volume < 0)
        | (frame.High < frame[["Open", "Close", "Low"]].max(axis=1))
        | (frame.Low > frame[["Open", "Close", "High"]].min(axis=1))
    ).any():
        raise DomainError("Invalid OHLCV bounds")
    return frame


def frame_for(db, sec):
    rows = list(
        db.scalars(select(Bar).where(Bar.security_id == sec.id).order_by(Bar.session))
    )
    return pd.DataFrame(
        [
            {
                "Open": float(b.open),
                "High": float(b.high),
                "Low": float(b.low),
                "Close": float(b.close),
                "Adj Close": float(b.adjusted_close),
                "Volume": float(b.volume),
            }
            for b in rows
        ],
        index=pd.DatetimeIndex([b.session for b in rows]),
    )


def indicators(frame, benchmark=None, periods_per_year=252):
    if frame.empty:
        return {}
    out = features(frame)
    close = frame.Close
    out["sma20"] = close.rolling(20).mean()
    delta = close.diff()
    gain, loss = delta.clip(lower=0), -delta.clip(upper=0)

    def wilder(series):
        seeded = series * float("nan")
        if len(series) > 14:
            seeded.iloc[14] = series.iloc[1:15].mean()
            seeded.iloc[15:] = series.iloc[15:]
        return seeded.ewm(alpha=1 / 14, adjust=False).mean()

    g, l = wilder(gain), wilder(loss)
    out["rsi14"] = np.where(l == 0, np.where(g == 0, 50, 100), 100 - 100 / (1 + g / l))
    out["relative_volume"] = frame.Volume / frame.Volume.shift().rolling(20).mean()
    out["volatility"] = close.pct_change(fill_method=None).rolling(63).std() * np.sqrt(
        periods_per_year
    )
    out["recent_low20"] = frame.Low.rolling(20).min()
    out["recent_high20"] = frame.High.rolling(20).max()
    out["momentum21"] = frame["Adj Close"].pct_change(21, fill_method=None)
    row = out.iloc[-1]
    result = {
        key: (
            float(row[key])
            if pd.notna(row[key]) and math.isfinite(float(row[key]))
            else None
        )
        for key in [
            "sma20",
            "sma50",
            "sma200",
            "atr",
            "rsi14",
            "ret63",
            "ret126",
            "ret252",
            "momentum21",
            "relative_volume",
            "volatility",
            "prior_hi100",
            "value20",
            "recent_low20",
            "recent_high20",
        ]
    }
    result["relative_strength"] = None
    result["relative_momentum10"] = None
    result["relative_momentum21"] = None
    if benchmark is not None and len(frame) > 126:
        aligned = frame["Adj Close"].reindex(benchmark.index)
        if (
            len(benchmark) > 126
            and aligned.iloc[-127:].notna().all()
            and benchmark["Adj Close"].iloc[-127:].notna().all()
        ):
            result["relative_strength"] = (
                sum(
                    float(
                        aligned.iloc[-1] / aligned.iloc[-n - 1]
                        - benchmark["Adj Close"].iloc[-1]
                        / benchmark["Adj Close"].iloc[-n - 1]
                    )
                    for n in (63, 126)
                )
                / 2
            )
        for window in (10, 21):
            if (
                len(benchmark) > window
                and aligned.iloc[-window - 1 :].notna().all()
                and benchmark["Adj Close"].iloc[-window - 1 :].notna().all()
            ):
                result[f"relative_momentum{window}"] = float(
                    aligned.iloc[-1] / aligned.iloc[-window - 1]
                    - benchmark["Adj Close"].iloc[-1]
                    / benchmark["Adj Close"].iloc[-window - 1]
                )
    result["breakout"] = bool(
        result["prior_hi100"] and close.iloc[-1] > result["prior_hi100"]
    )
    result["pullback"] = bool(
        result["sma20"]
        and result["sma50"]
        and result["sma200"]
        and result["sma50"] > result["sma200"]
        and abs(close.iloc[-1] / result["sma20"] - 1) < 0.02
    )
    return result


def observe(db, sec, kind, url, data, published=None):
    stamp = digest([sec.id if sec else None, kind, url, data, published])
    statement = insert(Observation).values(
        security_id=sec.id if sec else None,
        kind=kind,
        source_url=url,
        data=jsonable(data),
        published_at=published,
        fingerprint=stamp,
    )
    db.execute(statement.on_conflict_do_nothing(index_elements=["fingerprint"]))


def cache_quote(db, sec, info):
    """Retain a dated public quote independently of history availability."""
    from datetime import timezone

    raw_price, raw_time = info.get("regularMarketPrice"), info.get("regularMarketTime")
    if not raw_price or not raw_time:
        return False
    stamp = datetime.fromtimestamp(float(raw_time), timezone.utc)
    price = Decimal(str(raw_price))
    if (
        not price.is_finite()
        or price <= 0
        or not now() - timedelta(minutes=30) <= stamp <= now() + timedelta(minutes=2)
    ):
        return False
    quote = db.scalar(select(Quote).where(Quote.security_id == sec.id))
    if quote is None:
        db.add(
            Quote(
                security_id=sec.id,
                price=price,
                as_of=stamp,
                source_url=f"https://finance.yahoo.com/quote/{sec.symbol}/",
            )
        )
    elif stamp >= quote.as_of:
        quote.price, quote.as_of, quote.retrieved_at = price, stamp, now()
    db.flush()
    return True


FUNDAMENTAL_KEYS = (
    "marketCap", "financialCurrency", "trailingPE", "forwardPE", "priceToBook",
    "enterpriseToEbitda", "totalRevenue", "revenueGrowth", "earningsGrowth",
    "profitMargins", "operatingMargins", "freeCashflow", "operatingCashflow",
    "totalDebt", "totalCash", "debtToEquity", "returnOnEquity", "sharesOutstanding",
    "floatShares", "heldPercentInsiders", "shortPercentOfFloat", "earningsTimestamp",
    "earningsTimestampStart", "earningsTimestampEnd", "longBusinessSummary", "website",
    "irWebsite", "category", "fundFamily", "circulatingSupply", "totalSupply",
)
LISTING_KEYS = ("currency", "quoteType", "exchange", "longName", "shortName")


def _apply_listing(sec, info):
    if info.get("currency") not in ("CAD", "USD"):
        raise DomainError("A verified CAD or USD quote currency is required before caching prices")
    expected = "CAD" if sec.symbol.endswith((".TO", ".V", ".NE", "-CAD")) else "USD"
    if info["currency"] != expected:
        raise DomainError(f"Provider currency contradicts the {expected} listing; prices were not cached")
    sec.currency = info["currency"]
    sec.kind = info.get("quoteType", "UNKNOWN")
    sec.asset_class = "CRYPTO" if sec.kind == "CRYPTOCURRENCY" else "ETF" if sec.kind == "ETF" else "STOCK"
    exchange = info.get("exchange", "")
    sec.exchange = "24/7" if sec.asset_class == "CRYPTO" else "XTSE" if exchange in ("TOR", "VAN", "NEO") else "XNAS" if exchange in ("NMS", "NGM", "NCM") else "XNYS"
    sec.verified = sec.kind in ("EQUITY", "ETF", "CRYPTOCURRENCY") and (
        sec.asset_class == "CRYPTO" or exchange in ("TOR", "VAN", "NEO", "NYQ", "NMS", "NGM", "NCM", "PCX", "ASE", "BTS", "PNK")
    )
    sec.name = info.get("longName") or info.get("shortName") or sec.symbol
    sec.sector = info.get("sector", "Digital assets" if sec.asset_class == "CRYPTO" else "Unknown")


def _store_history(db, sec, frame):
    history_source = frame.attrs.get("source", "Yahoo Finance / yfinance")
    url = frame.attrs.get("source_url", f"https://finance.yahoo.com/quote/{sec.symbol}/history/")
    end = completed_session(sec=sec)
    frame = frame[[d.date() <= end for d in frame.index]].copy()
    if sec.asset_class == "CRYPTO" and "Adj Close" not in frame:
        frame["Adj Close"] = frame.Close
    validated = validate_bars(frame)
    if sec.asset_class != "CRYPTO":
        valid = {s.date() for s in xc.get_calendar(sec.exchange).sessions_in_range(
            pd.Timestamp(validated.index.min().date()), pd.Timestamp(end)
        )}
        if any(d.date() not in valid for d in validated.index):
            raise DomainError("Provider bars include a non-session date")
    # Keep the provider's full adjusted history: an incremental close-only fetch
    # would miss retroactive dividend/split adjustments and distort total returns.
    for stamp, row in validated.iterrows():
        values = dict(security_id=sec.id, session=stamp.date(), open=Decimal(str(row.Open)),
            high=Decimal(str(row.High)), low=Decimal(str(row.Low)), close=Decimal(str(row.Close)),
            adjusted_close=Decimal(str(row["Adj Close"])), volume=Decimal(str(row.Volume)),
            source=history_source, retrieved_at=now())
        db.execute(insert(Bar).values(**values).on_conflict_do_update(
            index_elements=["security_id", "session"],
            set_={k: v for k, v in values.items() if k not in ("security_id", "session")},
        ))
    through = validated.index[-1].date()
    observe(db, sec, "MARKET_HISTORY", url, dict(source=history_source, through=through,
        volume_unit="asset units" if sec.asset_class == "CRYPTO" else "shares"))
    for stamp, row in frame.iterrows():
        for column, kind in (("Dividends", "DIVIDEND"), ("Stock Splits", "SPLIT")):
            if column in row and pd.notna(row[column]) and row[column] > 0:
                values = dict(security_id=sec.id, session=stamp.date(), kind=kind,
                    value=Decimal(str(row[column])), source_url=url)
                db.execute(insert(CorporateAction).values(**values).on_conflict_do_update(
                    index_elements=["security_id", "session", "kind"], set_={"value": values["value"]}))
    health(db, sec, "history", url, "OK" if through == end else "STALE",
           item_count=len(validated), through=through)
    return len(validated), through


def _news_item(item):
    item = item.get("content", item)
    canonical = item.get("canonicalUrl") or {}
    link = canonical.get("url") if isinstance(canonical, dict) else None
    link = link or item.get("link")
    published = item.get("pubDate") or item.get("published")
    if not published and item.get("providerPublishTime"):
        from datetime import timezone
        published = datetime.fromtimestamp(float(item["providerPublishTime"]), timezone.utc).isoformat()
    provider = item.get("provider") or {}
    publisher = provider.get("displayName") if isinstance(provider, dict) else None
    related = item.get("relatedTickers") or []
    related = [value for value in related[:20] if isinstance(value, str) and len(value) <= 30] if isinstance(related, list) else []
    return link, dict(title=str(item.get("title", ""))[:500],
        summary=str(item.get("summary", ""))[:2000],
        publisher=publisher or item.get("publisher") or "Public news lead; primary status unverified",
        primary_status="UNVERIFIED", related_tickers=related), published


def _issuer_news_query(sec):
    """A name is a search hint, never a mapping to another listed security."""
    name = " ".join((sec.name or "").split())
    if (
        sec.verified and sec.kind == "EQUITY" and sec.asset_class == "STOCK"
        and sec.exchange == "XTSE" and sec.currency == "CAD"
        and sec.symbol.endswith((".TO", ".V", ".NE"))
        and name and len(name) <= 200
        and name.casefold() not in (sec.symbol.casefold(), "unverified security", "unknown")
    ):
        return name
    return None


def _news_relevance(sec, data, query_type):
    """Keep search relevance separate from verified entity identity or truth."""
    name = re.findall(r"[a-z0-9]+", (sec.name or "").casefold())
    while name and name[-1] in {"inc", "incorporated", "ltd", "limited", "corp", "corporation", "plc", "llc", "co", "company"}:
        name.pop()
    if name and name[0] == "the":
        name.pop(0)
    title = " " + " ".join(re.findall(r"[a-z0-9]+", data["title"].casefold())) + " "
    named = bool(name and " ".join(name) not in ("unknown", "unverified security")
                 and (" " + " ".join(name) + " ") in title)
    related = data["related_tickers"]
    tagged = sec.symbol in related
    if tagged:
        return "EXACT_LISTING_TAG"
    if named:
        return "ISSUER_NAME_IN_TITLE"
    # A name query may resolve a different listing. Never infer cross-listing
    # identity by stripping suffixes or treat a broad listicle as issuer news.
    if query_type == "VERIFIED_ISSUER_NAME" or related:
        return None
    return "UNCONFIRMED_PROVIDER_QUERY"


def refresh(db, symbol, force=False, provider=None, discovery_cycle=None):
    """Refresh each evidence feed independently; a history gap cannot hide news."""
    sec = security(db, symbol, create=True)
    symbol, provider = sec.symbol, provider or YahooProvider()
    quote_url = f"https://finance.yahoo.com/quote/{symbol}/"
    missing, bars, through = [], 0, None
    info = dict((sec.metadata_json or {}).get("provider_info", {}))
    if force or not info or due(db, sec, "fundamentals"):
        try:
            fetched = retry(lambda: provider.information(symbol))
        except Exception as exc:
            health(db, sec, "fundamentals", quote_url + "key-statistics/", "ERROR", error=diagnostic(exc))
            missing.append("Fundamentals unavailable; retained facts may be stale")
        else:
            # Currency contradictions are fatal; never write mislabeled prices.
            _apply_listing(sec, fetched)
            info = {k: fetched[k] for k in FUNDAMENTAL_KEYS + LISTING_KEYS + ("sector",)
                if fetched.get(k) is not None and not (
                    isinstance(fetched[k], float) and not math.isfinite(fetched[k]))}
            metadata = {k: v for k, v in (sec.metadata_json or {}).items() if k not in FUNDAMENTAL_KEYS}
            metadata.update({k: v for k, v in info.items() if k in FUNDAMENTAL_KEYS})
            metadata["provider_info"] = info
            sec.metadata_json = jsonable(metadata)
            cache_quote(db, sec, fetched)
            url = quote_url + "key-statistics/"
            observe(db, sec, "FUNDAMENTALS", url, {k: v for k, v in info.items() if k in FUNDAMENTAL_KEYS})
            health(db, sec, "fundamentals", url, "OK", item_count=sum(k in info for k in FUNDAMENTAL_KEYS))
    if info:
        _apply_listing(sec, info)
    latest = db.scalar(select(Bar).where(Bar.security_id == sec.id).order_by(Bar.session.desc()).limit(1))
    history_failed = False
    if sec.verified and (force or not latest or latest.session < completed_session(sec=sec) or due(db, sec, "history")):
        history_url = quote_url + "history/"
        try:
            frame = retry(lambda: provider.crypto_history(symbol)) if sec.asset_class == "CRYPTO" and hasattr(provider, "crypto_history") else retry(lambda: provider.history(symbol))
            bars, through = _store_history(db, sec, frame)
            sec.metadata_json = {k: v for k, v in sec.metadata_json.items() if k != "market_history_gap"}
        except Exception as exc:
            history_failed = True
            message = "Daily history unavailable; historical setup and liquidity checks remain incomplete."
            missing.append(message)
            sec.metadata_json = {**sec.metadata_json, "market_history_gap": message}
            observe(db, sec, "MARKET_HISTORY_GAP", history_url, dict(missing=[message], reference_only=True))
            health(db, sec, "history", history_url, "ERROR", error=diagnostic(exc))
    elif latest:
        through = latest.session
    else:
        missing.append("Listing is not verified; historical prices were not cached")
        health(db, sec, "history", quote_url + "history/", "DISABLED", reason="UNVERIFIED_LISTING")
    if hasattr(provider, "news") and due(db, sec, "news", force):
        if circuit_open(db, "yahoo_news"):
            health(db, sec, "news", quote_url + "news/", "CIRCUIT_OPEN", reason="Repeated feed failures; next probe within 15 minutes")
            missing.append("Public news feed paused after repeated failures; news is not cleared")
        else:
            queries = []

            def query_news(query, query_type):
                attempt = dict(query=query, query_type=query_type,
                    source_url="https://finance.yahoo.com/lookup/?s=" + quote(query, safe=""))
                queries.append(attempt)
                try:
                    result = provider.news(query)  # At most two requests, without retries.
                    if not isinstance(result, list):
                        raise ValueError("News search returned an invalid result list")
                except Exception as exc:
                    attempt.update(status="ERROR", error=diagnostic(exc))
                    circuit_result(db, "yahoo_news", False)
                    raise
                circuit_result(db, "yahoo_news", True)
                attempt.update(status="OK" if result else "EMPTY", result_count=len(result))
                return result[:8]

            try:
                query, query_type = symbol, "EXACT_LISTING"
                items = query_news(query, query_type)
                issuer_query = _issuer_news_query(sec)
                if not items and issuer_query:
                    query, query_type = issuer_query, "VERIFIED_ISSUER_NAME"
                    items = query_news(query, query_type)
                count, dates, filtered_relevance = 0, [], 0
                for item in items:
                    link, data, published = _news_item(item)
                    if link and link.startswith("https://"):
                        relevance = _news_relevance(sec, data, query_type)
                        if relevance is None:
                            filtered_relevance += 1
                            continue
                        data.update(search_query=query, search_query_type=query_type,
                            requested_symbol=symbol, issuer_identity_status="UNVERIFIED",
                            relevance_basis=relevance)
                        observe(db, sec, "NEWS_LEAD", link, data, published)
                        count += 1
                        if published:
                            dates.append(str(published))
                health(db, sec, "news", quote_url + "news/", "OK" if count else "EMPTY",
                    item_count=count, latest_published_at=max((stamp for value in dates if (stamp := evidence_time(value))), default=None),
                    queries=queries,
                    filtered_relevance_count=filtered_relevance,
                    interpretation="Leads require primary verification; empty results are not a clean-news check")
                if not count:
                    missing.append("Public news search returned no leads; this is not a clean-news check")
            except Exception as exc:
                health(db, sec, "news", quote_url + "news/", "ERROR", error=diagnostic(exc), queries=queries)
                missing.append("Public news feed unavailable; this is not a clean-news check")
    discover_sources(db, sec, info, discovery_cycle)
    for key, feed in (("issuer_feed", "issuer_feed"), ("cik", "sec_filings")):
        value = sec.metadata_json.get(key)
        if not value:
            health(db, sec, feed, "https://www.sec.gov/edgar/search/" if key == "cik" else quote_url,
                   "UNCONFIGURED", reason="Verified issuer source required" if key != "cik" else "SEC coverage optional; exact CIK and real contact User-Agent required")
            continue
        if not due(db, sec, feed, force):
            continue
        if key == "cik" and not str(value).isdigit():
            health(db, sec, feed, "https://www.sec.gov/edgar/search/", "ERROR", reason="INVALID_CIK")
            missing.append("Configured CIK is invalid; issuer coverage is incomplete")
            continue
        url = value if key == "issuer_feed" else f"https://data.sec.gov/submissions/CIK{int(value):010d}.json"
        breaker = "issuer_feed:" + str(urlparse(url).hostname) if key == "issuer_feed" else feed
        if key == "cik" and "example.invalid" in config().sec_user_agent:
            health(db, sec, feed, url, "DISABLED", reason="SEC_CONTACT_REQUIRED")
            continue
        if circuit_open(db, breaker):
            health(db, sec, feed, url, "CIRCUIT_OPEN")
            missing.append(f"{feed} paused after repeated feed failures")
            continue
        try:
            if key == "issuer_feed":
                items = issuer_feed(value)
                for item in items:
                    observe(db, sec, "ISSUER_RELEASE", item["url"], item, item.get("published"))
                dates = [item["published"] for item in items if item.get("published")]
                count = len(items)
            else:
                url, data = sec_submissions(value)
                recent = data.get("filings", {}).get("recent", {})
                bounded = {k: v[:8] for k, v in recent.items() if isinstance(v, list)}
                observe(db, sec, "SEC_FILINGS", url, bounded)
                dates, count = bounded.get("filingDate", []), len(bounded.get("accessionNumber", []))
            circuit_result(db, breaker, True)
            health(db, sec, feed, url, "OK" if count else "EMPTY", item_count=count,
                   latest_published_at=max((stamp for value in dates if (stamp := evidence_time(value))), default=None))
        except Exception as exc:
            circuit_result(db, breaker, False)
            health(db, sec, feed, url, "ERROR", error=diagnostic(exc))
            missing.append(f"{feed} unavailable; issuer coverage is incomplete")
    if not sec.metadata_json.get("issuer_feed") and not sec.metadata_json.get("cik"):
        missing.append("Primary issuer evidence requires public research or explicit source verification")
    sec.refreshed_at = now()
    audit(db, "market.refreshed", sec.id, through=through, missing=missing)
    return dict(symbol=symbol, bars=bars, through=through, reference_only=history_failed,
        missing=missing, source_health=feed_health(db, sec.id)["sources"])


def refresh_quotes(db, symbols, provider=None):
    """A small final freshness pass; never re-fetch history, fundamentals, or news."""
    provider, results = provider or YahooProvider(), []
    for symbol in dict.fromkeys(symbols):
        sec = security(db, symbol)
        if not sec or not sec.verified:
            continue
        url = f"https://finance.yahoo.com/quote/{symbol}/"
        try:
            accepted = cache_quote(db, sec, provider.quote(symbol))
            results.append(health(db, sec, "quote", url, "OK" if accepted else "STALE",
                reason=None if accepted else "Provider quote timestamp is outside the accepted window"))
        except Exception as exc:
            results.append(health(db, sec, "quote", url, "ERROR", error=diagnostic(exc)))
    return results


def refresh_fx(db, provider=None):
    provider = provider or YahooProvider()
    raw = retry(lambda: provider.fx("USD", "CAD"))
    rate = Decimal(str(raw))
    if not rate.is_finite() or not Decimal(".1") < rate < Decimal(10):
        raise DomainError("FX reference outside validated bounds")
    row = db.scalar(select(FxRate).where(FxRate.base == "USD", FxRate.quote == "CAD"))
    if row:
        row.rate = rate
        row.as_of = now()
    else:
        db.add(
            FxRate(
                base="USD",
                quote="CAD",
                rate=rate,
                as_of=now(),
                source_url="https://finance.yahoo.com/quote/USDCAD=X/",
            )
        )


# Each URL describes the instrument being mapped, not another fund that happens
# to share its market exposure. Official source contents checked 2026-11-13.
MANDATE_SOURCES = {
    "VFV.TO": "https://fund-docs.vanguard.com/VFV_SnP_500_Index_ETF_ETF_9563_EN_FACTS.pdf",
    "VSP.TO": "https://fund-docs.vanguard.com/VSP_SandP_500_Index_ETF_CAD_hedged_ETF_9562_EN_FACTS.pdf",
    "VOO": "https://advisors.vanguard.com/investments/products/voo/vanguard-sp-500-etf",
    "SPY": "https://www.ssga.com/library-content/products/factsheets/etfs/us/factsheet-us-en-spy.pdf",
    "VUN.TO": "https://www.vanguard.ca/en/product/etf/equity/9557/vanguard-us-total-market-index-etf",
    "VTI": "https://advisors.vanguard.com/investments/products/vti/vanguard-total-stock-market-etf",
    "XUU.TO": "https://www.blackrock.com/ca/individual/en/literature/fact-sheet/xuu-ishares-core-s-p-u-s-total-market-index-etf-fund-fact-sheet-en-ca.pdf",
    "VEQT.TO": "https://fund-docs.vanguard.com/VEQT_All_Equity_ETF_Portfolio_ETF_9692_EN_FACTS.pdf",
    "XEQT.TO": "https://www.blackrock.com/ca/investors/en/products/309480/ishares-core-equity-etf-portfolio/",
    "VT": "https://advisors.vanguard.com/investments/products/vt/vanguard-total-world-stock-etf",
}


def benchmark_mapping(sec):
    """Risk context follows underlying markets; quote currency is not exposure."""
    if sec.asset_class == "CRYPTO":
        return dict(symbol="BTC-" + sec.currency, exposure="CRYPTO", method="asset_class",
                    note="BTC is a crypto risk proxy; portfolio performance is compared with the S&P 500.")
    if sec.symbol in ("VFV.TO", "VSP.TO", "VOO", "SPY"):
        return dict(symbol="SPY", exposure="US_LARGE_CAP", method="issuer_index_mandate",
            source_url=MANDATE_SOURCES[sec.symbol])
    if sec.symbol in ("VUN.TO", "VTI", "XUU.TO"):
        return dict(symbol="VTI", exposure="US_TOTAL_MARKET", method="issuer_index_mandate",
            source_url=MANDATE_SOURCES[sec.symbol])
    if sec.symbol in ("VEQT.TO", "XEQT.TO", "VT"):
        return dict(symbol="VT", exposure="GLOBAL_EQUITY", method="global_equity_proxy",
            source_url=MANDATE_SOURCES[sec.symbol],
            note="VT supplies global market direction; Canadian home bias and fund allocations differ.")
    return dict(symbol="XIU.TO" if sec.currency == "CAD" else "SPY",
        exposure="CANADIAN_EQUITY" if sec.currency == "CAD" else "US_EQUITY",
        method="listing_market_proxy", note="Broad listing-market proxy; issuer-specific and geographic exposure still require research.")


def benchmark_symbol(sec):
    return benchmark_mapping(sec)["symbol"]


def market_context(db, sec, at=None):
    """Current benchmark context for every holding, including core allocations."""
    benchmark = security(db, benchmark_symbol(sec), create=True)
    expected = completed_session(at=at, sec=benchmark)
    frame = frame_for(db, benchmark)
    if not frame.empty:
        frame = frame.loc[frame.index.date <= expected]
    if not frame.empty:
        sessions = (
            pd.date_range(frame.index[0], pd.Timestamp(expected), freq="D")
            if benchmark.asset_class == "CRYPTO"
            else xc.get_calendar(benchmark.exchange).sessions_in_range(
                frame.index[0], pd.Timestamp(expected)
            )
        )
        frame = frame.reindex(sessions)
    result = trend_regime(frame, expected)
    latest = db.scalar(
        select(Bar)
        .where(Bar.security_id == benchmark.id, Bar.session <= expected)
        .order_by(Bar.session.desc())
        .limit(1)
    )
    source = db.scalar(
        select(Observation)
        .where(Observation.security_id == benchmark.id, Observation.kind == "MARKET_HISTORY")
        .order_by(Observation.retrieved_at.desc())
        .limit(1)
    )
    result.update(
        benchmark=benchmark.symbol,
        benchmark_mapping=benchmark_mapping(sec),
        currency=benchmark.currency,
        calendar=benchmark.exchange,
        expected_session=expected.isoformat(),
        source_url=(
            source.source_url if source
            else f"https://finance.yahoo.com/quote/{benchmark.symbol}/history/"
            if latest and latest.source == "Yahoo Finance / yfinance" else None
        ),
        source=latest.source if latest else None,
        retrieved_at=latest.retrieved_at.isoformat() if latest else None,
    )
    if not benchmark.verified:
        result["missing"].append("Benchmark listing and quote currency are not verified.")
        result["regime"] = "UNKNOWN"
    return result


def screen(db, job_id=None):
    from .portfolio import fx_rate

    policy = settings(db)
    results = []
    eligible = {}
    contexts = {}
    symbols = list(
        dict.fromkeys(
            policy.universe
            + [
                s.symbol
                for s in db.scalars(select(Security).where(Security.watch.is_(True)))
            ]
        )
    )
    for symbol in symbols:
        sec = security(db, symbol, create=True)
        frame = frame_for(db, sec)
        bench = frame_for(db, security(db, benchmark_symbol(sec), create=True))
        expected = completed_session(sec=sec)
        if not bench.empty:
            index = (
                pd.date_range(bench.index[0], pd.Timestamp(expected), freq="D")
                if sec.asset_class == "CRYPTO"
                else xc.get_calendar(sec.exchange).sessions_in_range(
                    bench.index[0], pd.Timestamp(expected)
                )
            )
            bench = bench.reindex(index)
        metrics = indicators(frame, bench, 365 if sec.asset_class == "CRYPTO" else 252)
        reason = "Current verified prices, benchmark, FX and at least 253 aligned completed sessions required"
        status = "INSUFFICIENT_EVIDENCE"
        benchmark = benchmark_symbol(sec)
        if benchmark not in contexts:
            contexts[benchmark] = market_context(db, sec)
        context = contexts[benchmark]
        regime = context["regime"]
        metrics.update(regime=regime, session=expected.isoformat())
        fx = fx_rate(db, sec.currency, "CAD")
        if (
            sec.verified
            and sec.kind in ("EQUITY", "CRYPTOCURRENCY")
            and not frame.empty
            and not bench.empty
            and frame.index[-1].date() == expected
            and bench.index[-1].date() == expected
            and metrics.get("relative_strength") is not None
            and regime != "UNKNOWN"
            and fx is not None
        ):
            hist = PriceHistory(frame.reindex(bench.index))
            if hist.eligible(len(hist.index) - 1):
                if Decimal(str(metrics["value20"])) * fx < policy.minimum_turnover:
                    status, reason = (
                        "REJECTED",
                        "Liquidity below the configured CAD-equivalent threshold",
                    )
                else:
                    eligible.setdefault((sec.asset_class, sec.currency), []).append(
                        (sec, hist, metrics, regime)
                    )
                    continue
            else:
                status, reason = (
                    "REJECTED",
                    "Insufficient aligned history, liquidity or valid ATR",
                )
        results.append((sec, status, metrics, reason, None))
    for group in eligible.values():
        group.sort(key=lambda r: r[2]["relative_strength"], reverse=True)
        for rank, (sec, hist, metrics, regime) in enumerate(group):
            percentile = 100 * rank / max(1, len(group) - 1)
            order = signal(
                hist,
                len(hist.index) - 1,
                RULES["POSITION_100_4ATR"],
                percentile,
                regime == "RISK-OFF",
                precision=8 if sec.asset_class == "CRYPTO" else 2,
            )
            metrics.update(percentile=percentile, pool_size=len(group))
            if order:
                status, reason = (
                    "QUALIFIED_SETUP",
                    "Confirmed breakout; account, issuer/event and execution gates still apply",
                )
                order["setup"] = "BREAKOUT"
            elif metrics.get("pullback"):
                status, reason = (
                    "WATCHLIST",
                    "Pullback under review; wait for a fresh reclaim/breakout confirmation",
                )
            elif (
                metrics.get("sma200")
                and hist.v("Close", len(hist.index) - 1) > metrics["sma200"]
            ):
                status, reason = (
                    "WATCHLIST",
                    "Trend exists; entry confirmation or relative-strength qualification missing",
                )
            else:
                status, reason = "REJECTED", "Trend/momentum criteria failed"
            results.append((sec, status, metrics, reason, order))
    output = []
    for sec, status, metrics, reason, order in results:
        data = jsonable(
            {
                "indicators": metrics,
                "reason": reason,
                "order": order,
                "session": completed_session(sec=sec),
                "regime": metrics["regime"],
                "benchmark": benchmark_symbol(sec),
                "market_context": contexts[benchmark_symbol(sec)],
            }
        )
        db.add(
            ScreenResult(
                security_id=sec.id,
                job_id=job_id,
                status=status,
                score=(
                    Decimal(str(metrics["relative_strength"]))
                    if metrics.get("relative_strength") is not None
                    else None
                ),
                data=data,
            )
        )
        output.append({"symbol": sec.symbol, "status": status, **data})
    return output
