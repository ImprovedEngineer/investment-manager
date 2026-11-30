from datetime import timedelta
from types import SimpleNamespace
import pandas as pd
import pytest
from sqlalchemy import select
from app.core import DomainError, now
from app.models import Observation, Quote, Setting
from app.services.common import security
from app.services.market import refresh, refresh_quotes, benchmark_mapping
from app.services.feeds import feed_health, health


def test_health_returns_only_latest_observation_per_security_and_feed(db):
    sec = security(db, "BTC-CAD", create=True)
    health(db, sec, "news", "https://example.com/news", "OK")
    health(db, sec, "news", "https://example.com/news", "ERROR")
    health(db, sec, "fundamentals", "https://example.com/facts", "EMPTY")
    result = feed_health(db, sec.id)
    assert len(result["sources"]) == 2
    assert result["counts"] == {"ERROR": 1, "EMPTY": 1}
    by_feed = {row["feed"]: row for row in result["sources"]}
    assert by_feed["news"]["last_success_at"] is not None
    assert by_feed["news"]["status"] == "ERROR"


def provider_with_missing_history(news=None):
    def unavailable(symbol):
        raise DomainError("History unavailable")

    return SimpleNamespace(
        information=lambda symbol: dict(currency="CAD", quoteType="CRYPTOCURRENCY",
            longName="Test asset", regularMarketPrice=12,
            regularMarketTime=now().timestamp(), totalSupply=1000),
        crypto_history=unavailable,
        news=news or (lambda symbol: []),
    )


def test_yahoo_news_uses_working_get_search_contract(monkeypatch):
    import app.providers as providers
    calls = []
    monkeypatch.setattr(providers.yf, "Search", lambda *a, **kw: (
        calls.append((a, kw)) or SimpleNamespace(news=[{"title": "A release"}])
    ))
    monkeypatch.setattr(providers.yf, "Ticker", lambda *a, **kw: (
        (_ for _ in ()).throw(AssertionError("Broken POST feed must not be called"))
    ))
    assert providers.YahooProvider().news("MSFT") == [{"title": "A release"}]
    assert calls == [(("MSFT",), dict(max_results=0, news_count=8, timeout=12))]


def stock_provider(news, *, name="Shopify Inc.", exchange="TOR", kind="EQUITY", currency="CAD"):
    def unavailable(symbol):
        raise DomainError("History unavailable")
    return SimpleNamespace(
        information=lambda symbol: dict(currency=currency, quoteType=kind,
            exchange=exchange, longName=name),
        history=unavailable, crypto_history=unavailable, news=news,
    )


def test_canadian_stock_empty_exact_news_uses_one_verified_issuer_query(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    calls = []
    def news(query):
        calls.append(query)
        return [] if query == "SHOP.TO" else [{
            "title": "Shopify company report", "link": "https://example.com/report",
            "providerPublishTime": int(now().timestamp()),
        }]
    sec = security(db, "SHOP.TO", create=True)
    sec.metadata_json = {"cik": "invalid-preserved-mapping"}
    result = refresh(db, sec.symbol, provider=stock_provider(news))
    assert calls == ["SHOP.TO", "Shopify Inc."]
    lead = db.scalar(select(Observation).where(Observation.kind == "NEWS_LEAD"))
    assert lead.security_id == sec.id and sec.symbol == "SHOP.TO"
    assert sec.metadata_json["cik"] == "invalid-preserved-mapping"
    assert lead.data["primary_status"] == lead.data["issuer_identity_status"] == "UNVERIFIED"
    assert lead.data["search_query"] == "Shopify Inc."
    assert lead.data["search_query_type"] == "VERIFIED_ISSUER_NAME"
    assert lead.data["requested_symbol"] == "SHOP.TO"
    assert lead.data["relevance_basis"] == "ISSUER_NAME_IN_TITLE"
    state = next(row for row in result["source_health"] if row["feed"] == "news")
    assert state["status"] == "OK" and state["item_count"] == 1
    assert [(q["query"], q["status"]) for q in state["queries"]] == [
        ("SHOP.TO", "EMPTY"), ("Shopify Inc.", "OK")]


@pytest.mark.parametrize("symbol,values", [
    ("SHOP.TO", dict(kind="ETF")),
    ("SHOP.TO", dict(exchange="UNKNOWN")),
    ("SHOP.TO", dict(name="SHOP.TO")),
    ("SHOP.TO", dict(name="Unverified security")),
    ("MSFT", dict(currency="USD", exchange="NMS")),
    ("BTC-CAD", dict(kind="CRYPTOCURRENCY")),
])
def test_issuer_fallback_never_changes_other_listing_types(db, monkeypatch, symbol, values):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    calls = []
    result = refresh(db, symbol, provider=stock_provider(lambda query: calls.append(query) or [], **values))
    assert calls == [symbol]
    state = next(row for row in result["source_health"] if row["feed"] == "news")
    assert state["status"] == "EMPTY" and len(state["queries"]) == 1


def test_exact_listing_news_success_does_not_fetch_name(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    calls = []
    refresh(db, "SHOP.TO", provider=stock_provider(lambda query: calls.append(query) or [{
        "title": "Existing news", "link": "https://example.com/exact",
    }]))
    assert calls == ["SHOP.TO"]
    lead = db.scalar(select(Observation).where(Observation.kind == "NEWS_LEAD"))
    assert lead.data["search_query_type"] == "EXACT_LISTING"


def test_empty_issuer_result_is_bounded_and_not_a_clean_news_check(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    calls = []
    result = refresh(db, "SHOP.TO", provider=stock_provider(lambda query: calls.append(query) or []))
    assert calls == ["SHOP.TO", "Shopify Inc."]
    state = next(row for row in result["source_health"] if row["feed"] == "news")
    assert state["status"] == "EMPTY" and all(row["status"] == "EMPTY" for row in state["queries"])
    assert "not a clean-news check" in state["interpretation"]


def test_failed_issuer_query_counts_one_failure_without_retry_or_error_leak(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    calls = []
    def news(query):
        calls.append(query)
        if query == "SHOP.TO":
            return []
        raise RuntimeError("secret provider body")
    result = refresh(db, "SHOP.TO", provider=stock_provider(news))
    assert calls == ["SHOP.TO", "Shopify Inc."]
    assert db.get(Setting, "feed_breaker:yahoo_news").value["failures"] == 1
    state = next(row for row in result["source_health"] if row["feed"] == "news")
    assert state["status"] == "ERROR" and state["queries"][-1]["status"] == "ERROR"
    assert "secret provider body" not in str(state)


def test_exact_query_failure_does_not_expand_to_issuer_query(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    calls = []
    def news(query):
        calls.append(query)
        raise RuntimeError("News unavailable")
    result = refresh(db, "SHOP.TO", provider=stock_provider(news))
    assert calls == ["SHOP.TO"]
    assert db.get(Setting, "feed_breaker:yahoo_news").value["failures"] == 1
    state = next(row for row in result["source_health"] if row["feed"] == "news")
    assert state["status"] == "ERROR" and len(state["queries"]) == 1


def test_issuer_fallback_filters_listicles_without_guessing_cross_listing_tags(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    def news(query):
        return [] if query == "SHOP.TO" else [
            {"title": "Shopify earnings report", "link": "https://example.com/issuer", "relatedTickers": ["SHOP"]},
            {"title": "Why PayPal holders should watch this number", "link": "https://example.com/other", "relatedTickers": ["PYPL", "SHOP"]},
            {"title": "Three stocks to buy", "link": "https://example.com/listicle", "relatedTickers": ["SHOP"]},
            {"title": "Company sector developments", "link": "https://example.com/exact", "relatedTickers": ["SHOP.TO"]},
        ]
    result = refresh(db, "SHOP.TO", provider=stock_provider(news))
    leads = list(db.scalars(select(Observation).where(Observation.kind == "NEWS_LEAD")))
    assert {row.source_url for row in leads} == {"https://example.com/issuer", "https://example.com/exact"}
    assert {row.data["relevance_basis"] for row in leads} == {"ISSUER_NAME_IN_TITLE", "EXACT_LISTING_TAG"}
    assert all(row.data["issuer_identity_status"] == "UNVERIFIED" for row in leads)
    state = next(row for row in result["source_health"] if row["feed"] == "news")
    assert state["queries"][-1]["result_count"] == 4
    assert state["item_count"] == 2 and state["filtered_relevance_count"] == 2


def test_exact_news_retains_tagged_competitor_context_and_drops_wrong_entity_tags(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    result = refresh(db, "MSFT", provider=stock_provider(lambda query: [
        {"title": "Alphabet AI report", "link": "https://example.com/sector", "relatedTickers": ["GOOG", "MSFT"]},
        {"title": "Alphabet earnings report", "link": "https://example.com/unrelated", "relatedTickers": ["GOOG"]},
    ], name="Microsoft Corporation", currency="USD", exchange="NMS"))
    lead = db.scalar(select(Observation).where(Observation.kind == "NEWS_LEAD"))
    assert lead.source_url == "https://example.com/sector"
    assert lead.data["related_tickers"] == ["GOOG", "MSFT"]
    assert lead.data["relevance_basis"] == "EXACT_LISTING_TAG"
    state = next(row for row in result["source_health"] if row["feed"] == "news")
    assert state["item_count"] == state["filtered_relevance_count"] == 1


def test_issuer_name_guard_handles_corporate_suffixes_and_punctuation(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    result = refresh(db, "ATD.TO", provider=stock_provider(lambda query: [] if query == "ATD.TO" else [
        {"title": "Alimentation Couche-Tard announces results", "link": "https://example.com/atd"},
    ], name="Alimentation Couche-Tard Inc."))
    state = next(row for row in result["source_health"] if row["feed"] == "news")
    assert state["item_count"] == 1


def test_history_gap_retains_fundamentals_and_dated_news(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    stamp = int(now().timestamp())
    provider = provider_with_missing_history(lambda symbol: [{
        "title": "New company disclosure", "link": "https://example.com/disclosure",
        "publisher": "Example newsroom", "providerPublishTime": stamp,
    }])
    result = refresh(db, "SHIB-CAD", provider=provider)
    assert result["reference_only"]
    observations = list(db.scalars(select(Observation)))
    assert {"MARKET_HISTORY_GAP", "FUNDAMENTALS", "NEWS_LEAD", "FEED_HEALTH"} <= {
        item.kind for item in observations
    }
    article = next(item for item in observations if item.kind == "NEWS_LEAD")
    assert article.published_at and article.data["publisher"] == "Example newsroom"
    assert article.data["primary_status"] == "UNVERIFIED"
    states = {item["feed"]: item for item in result["source_health"]}
    assert states["history"]["status"] == "ERROR"
    assert states["news"]["status"] == "OK" and states["news"]["latest_published_at"]
    assert states["news"]["source_url"].startswith("https://")


def test_global_news_outage_stops_after_three_requests_and_sanitizes_errors(db, monkeypatch):
    monkeypatch.setattr("app.services.market.retry", lambda call: call())
    calls = []

    def failed(symbol):
        calls.append(symbol)
        raise RuntimeError("https://private.invalid?api_key=SECRET financial payload")

    provider = provider_with_missing_history(failed)
    for symbol in ("BTC-CAD", "ETH-CAD", "SOL-CAD", "SHIB-CAD", "DOGE-CAD"):
        refresh(db, symbol, provider=provider)
    assert len(calls) == 3
    result = feed_health(db)
    assert result["counts"]["CIRCUIT_OPEN"] == 2
    assert "SECRET" not in str(result) and "financial payload" not in str(result)
    errors = [item for item in result["sources"] if item["feed"] == "news" and item["status"] == "ERROR"]
    assert all(item["error"] == {"type": "RuntimeError", "category": "PROVIDER_ERROR"} for item in errors)


def test_news_and_fundamentals_use_independent_ttl_and_force_refresh(db, monkeypatch):
    import app.services.feeds as feeds
    import app.services.market as market
    monkeypatch.setattr(market, "retry", lambda call: call())
    original_now = now()
    calls = {"fundamentals": 0, "news": 0}
    provider = provider_with_missing_history()
    original_information = provider.information

    def information(symbol):
        calls["fundamentals"] += 1
        return original_information(symbol)

    def news(symbol):
        calls["news"] += 1
        return []

    provider.information, provider.news = information, news
    refresh(db, "BTC-CAD", provider=provider)
    refresh(db, "BTC-CAD", provider=provider)
    assert calls == {"fundamentals": 1, "news": 1}
    monkeypatch.setattr(feeds, "now", lambda: original_now + timedelta(hours=3))
    refresh(db, "BTC-CAD", provider=provider)
    assert calls == {"fundamentals": 1, "news": 2}
    refresh(db, "BTC-CAD", provider=provider, force=True)
    assert calls == {"fundamentals": 2, "news": 3}


def test_lightweight_quote_pass_never_fetches_history_or_invents_recency(db):
    sec = security(db, "BTC-CAD", create=True)
    sec.verified = True
    provider = SimpleNamespace(quote=lambda symbol: dict(
        regularMarketPrice=100, regularMarketTime=(now() - timedelta(hours=1)).timestamp()
    ))
    result = refresh_quotes(db, ["BTC-CAD", "BTC-CAD"], provider=provider)
    assert len(result) == 1 and result[0]["status"] == "STALE"
    assert db.scalar(select(Quote)) is None
    provider.quote = lambda symbol: dict(regularMarketPrice=100, regularMarketTime=now().timestamp())
    assert refresh_quotes(db, ["BTC-CAD"], provider=provider)[0]["status"] == "OK"
    assert db.scalar(select(Quote)).price == 100


def test_source_discovery_is_bounded_and_requires_official_feed_link(db, monkeypatch):
    from app.services.sources import DiscoveryCycle, discover_sources
    calls = []
    monkeypatch.setattr("app.services.sources.public_get", lambda url: calls.append(url) or (
        b'<link rel="alternate" type="application/rss+xml" href="/releases.xml">'
    ))
    cycle = DiscoveryCycle(remaining=1)
    sec = security(db, "MSFT", create=True)
    sec.verified = True
    discover_sources(db, sec, {"website": "https://official.example"}, cycle)
    other = security(db, "AMZN", create=True)
    other.verified = True
    discover_sources(db, other, {"website": "https://another.example"}, cycle)
    assert calls == ["https://official.example"] and cycle.remaining == 0
    assert sec.metadata_json["issuer_feed"] == "https://official.example/releases.xml"
    assert sec.metadata_json["source_provenance"]["issuer_feed"]["source_url"] == "https://official.example"
    assert not other.metadata_json.get("issuer_feed")
    assert not sec.metadata_json.get("cik")  # Never fabricate a SEC contact or mapping.


def test_risk_context_follows_underlying_exposure_and_keeps_snp_separate(db):
    for symbol, expected in (("VFV.TO", "SPY"), ("VEQT.TO", "VT"), ("XEQT.TO", "VT"),
        ("VUN.TO", "VTI"), ("CP.TO", "XIU.TO"), ("MSFT", "SPY"), ("ETH-CAD", "BTC-CAD")):
        sec = security(db, symbol, create=True)
        assert benchmark_mapping(sec)["symbol"] == expected
    from urllib.parse import urlsplit
    veqt, xeqt, vt = [benchmark_mapping(security(db, symbol, create=True)) for symbol in ("VEQT.TO", "XEQT.TO", "VT")]
    # Sharing a global risk proxy must not attribute Vanguard's fund mandate to
    # BlackRock. The source must identify the actual fund, not just its proxy.
    assert urlsplit(veqt["source_url"]).hostname == "fund-docs.vanguard.com"
    assert "VEQT_All_Equity" in urlsplit(veqt["source_url"]).path
    assert urlsplit(xeqt["source_url"]).hostname == "www.blackrock.com"
    assert urlsplit(vt["source_url"]).hostname == "advisors.vanguard.com" and "/vt/" in urlsplit(vt["source_url"]).path
    assert len({item["source_url"] for item in (veqt, xeqt, vt)}) == 3
    assert all(item["symbol"] == "VT" for item in (veqt, xeqt, vt))
    assert "Canadian home bias" in veqt["note"]
