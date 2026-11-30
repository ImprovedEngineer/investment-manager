"""Public issuer-source discovery with explicit provenance and strict work bounds."""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin
from ..core import config, now
from ..models import Setting
from ..providers import public_get
from .feeds import circuit_open, circuit_result, diagnostic, health, latest_health


# These exact official endpoints were retrieved and parsed on 2026-11-11.
VERIFIED_ISSUER_FEEDS = {
    "AAPL": "https://www.apple.com/newsroom/rss-feed.rss",
    "NVDA": "https://nvidianews.nvidia.com/releases.xml",
}
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"


@dataclass
class DiscoveryCycle:
    # Homepage discovery is optional enrichment, bounded across the whole run.
    remaining: int = 3


class FeedLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        item = dict(attrs)
        if tag == "link" and "alternate" in item.get("rel", "").lower().split() and (
            item.get("type", "").lower() in ("application/rss+xml", "application/atom+xml")
        ) and item.get("href"):
            self.links.append(item["href"])


def discover_sources(db, sec, info, cycle=None):
    metadata = dict(sec.metadata_json or {})
    provenance = dict(metadata.get("source_provenance", {}))
    if sec.verified and not metadata.get("issuer_feed"):
        if sec.symbol in VERIFIED_ISSUER_FEEDS:
            metadata["issuer_feed"] = VERIFIED_ISSUER_FEEDS[sec.symbol]
            provenance["issuer_feed"] = dict(method="verified_official_feed",
                verified_at="2026-11-11", source_url=metadata["issuer_feed"])
        elif cycle and cycle.remaining > 0 and sec.asset_class == "STOCK":
            website = info.get("irWebsite") or info.get("website")
            previous = latest_health(db, sec, "source_discovery")
            recent = previous and previous.retrieved_at > now() - timedelta(days=7)
            if not recent and website and website.startswith("https://"):
                cycle.remaining -= 1
                try:
                    parser = FeedLinks()
                    parser.feed(public_get(website).decode("utf-8", errors="replace"))
                    if parser.links:
                        candidate = urljoin(website, parser.links[0])
                        # The feed still passes public HTTPS validation when fetched.
                        if candidate.startswith("https://"):
                            metadata["issuer_feed"] = candidate
                            provenance["issuer_feed"] = dict(
                                method="official_website_feed_link", source_url=website,
                                discovered_at=now().isoformat(),
                            )
                    health(db, sec, "source_discovery", website,
                           "OK" if parser.links else "EMPTY", item_count=len(parser.links))
                except Exception as exc:
                    health(db, sec, "source_discovery", website, "ERROR", error=diagnostic(exc))
    if sec.verified and sec.asset_class == "STOCK" and not metadata.get("cik"):
        if "example.invalid" not in config().sec_user_agent:
            # The SEC's own ticker-to-CIK mapping is the authority. Never infer CIKs
            # from a company name, or map .TO listings by simply stripping suffixes.
            cached = db.get(Setting, "sec_ticker_map")
            value = cached.value if cached else {}
            stamp = value.get("retrieved_at")
            fresh = stamp and datetime.fromisoformat(stamp) > now() - timedelta(days=7)
            if not fresh and not circuit_open(db, "sec_ticker_map"):
                try:
                    payload = json.loads(public_get(SEC_TICKERS, {
                        "User-Agent": config().sec_user_agent,
                    }))
                    mapping = {str(item["ticker"]): str(item["cik_str"])
                        for item in payload.values()
                        if isinstance(item, dict) and item.get("ticker") and str(item.get("cik_str", "")).isdigit()}
                    value = dict(retrieved_at=now().isoformat(), tickers=mapping)
                    if cached:
                        cached.value = value
                    else:
                        db.add(Setting(key="sec_ticker_map", value=value))
                    db.flush()
                    circuit_result(db, "sec_ticker_map", True)
                except Exception:
                    circuit_result(db, "sec_ticker_map", False)
            cik = value.get("tickers", {}).get(sec.symbol)
            if cik:
                metadata["cik"] = cik
                provenance["cik"] = dict(method="sec_exact_ticker_mapping",
                    source_url=SEC_TICKERS, retrieved_at=value["retrieved_at"])
    if provenance:
        metadata["source_provenance"] = provenance
    sec.metadata_json = metadata
