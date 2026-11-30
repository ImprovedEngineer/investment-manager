"""Deterministic evidence selection; ingestion order is never news priority."""

from copy import deepcopy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
from .citations import canonical_url

NEWS_KINDS = {"NEWS_LEAD", "ISSUER_RELEASE", "SEC_FILINGS"}
HEALTH_FIELDS = ("feed", "status", "stale", "retrieved_at", "latest_published_at",
                 "publication_age_seconds", "publication_stale", "reason")


def evidence_time(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    if not value:
        return None
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        try:
            result = parsedate_to_datetime(str(value))
        except (ValueError, TypeError, OverflowError):
            return None
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result


def source_rank(item):
    """Primary sources retain a slot; within each class newest published wins."""
    get = item.get if isinstance(item, dict) else lambda key, default=None: getattr(item, key, default)
    data = get("data", {}) or {}
    dates = data.get("filingDate", []) if get("kind") == "SEC_FILINGS" else []
    candidates = [get("published_at"), data.get("published"), data.get("event_at"), *dates]
    stamp = max((parsed for value in candidates if (parsed := evidence_time(value))), default=None)
    materiality = {"HIGH": 2, "MEDIUM": 1}.get(data.get("materiality"), 0)
    primary = get("kind") in ("ISSUER_RELEASE", "SEC_FILINGS", "IDENTITY_DOCUMENT")
    return (int(primary), materiality, stamp.timestamp() if stamp else float("-inf"),
            evidence_time(get("retrieved_at")).timestamp() if evidence_time(get("retrieved_at")) else 0,
            get("source_url", ""))


def select_sources(sources, limit=12):
    """Select distinct latest snapshots, then rank substantive news by its date."""
    unique = {}
    for item in sources:
        get = item.get if isinstance(item, dict) else lambda key, default=None: getattr(item, key, default)
        key = (get("kind"), canonical_url(get("source_url")) or get("source_url"))
        previous = unique.get(key)
        if previous is None:
            unique[key] = item
            continue
        pget = previous.get if isinstance(previous, dict) else lambda key, default=None: getattr(previous, key, default)
        if (evidence_time(get("retrieved_at")) or datetime.min.replace(tzinfo=timezone.utc)) > (evidence_time(pget("retrieved_at")) or datetime.min.replace(tzinfo=timezone.utc)):
            unique[key] = item
    stable = [x for x in unique.values() if (x.get("kind") if isinstance(x, dict) else x.kind) not in NEWS_KINDS]
    news = [x for x in unique.values() if (x.get("kind") if isinstance(x, dict) else x.kind) in NEWS_KINDS]
    # The provider fundamentals and verified identity document should not be
    # crowded out by many repeated commentary links.
    stable = sorted(stable, key=source_rank, reverse=True)[:2]
    return stable + sorted(news, key=source_rank, reverse=True)[:max(0, limit-len(stable))]


def news_leads(sources, limit=4):
    return sorted((s for s in sources if s["kind"] in NEWS_KINDS), key=source_rank, reverse=True)[:limit]


def structural_admission(account, instrument):
    asset = instrument["asset_class"]
    if account["account_type"] == "CRYPTO" and asset != "CRYPTO":
        return False, "This account admits crypto only."
    if account["account_type"] in ("TFSA", "RRSP") and asset == "CRYPTO":
        return False, "Direct crypto is not admitted in this registered account."
    return True, None


def compact_context(context):
    """Send shared facts once while retaining full diagnostics in the archive."""
    result = deepcopy(context)
    result.pop("request_context_summary", None)
    benchmarks = {}
    for instrument in result.get("instruments", []):
        market = instrument.get("market_context") or {}
        if market:
            # Per-instrument mandate mapping remains local; shared observations
            # are keyed by the benchmark, session and exact content.
            shared = {k: v for k, v in market.items() if k != "benchmark_mapping"}
            encoded = json.dumps(shared, sort_keys=True, default=str)
            key = next((k for k, row in benchmarks.items() if json.dumps(row, sort_keys=True, default=str) == encoded), None)
            if key is None:
                key = "b" + str(len(benchmarks))
                benchmarks[key] = shared
            instrument["market_context"] = dict(benchmark_ref=key,
                benchmark=market.get("benchmark"), regime=market.get("regime"),
                benchmark_mapping=market.get("benchmark_mapping"))
        if instrument.get("screen"):
            instrument["screen"].pop("market_context", None)
        instrument.pop("recent_bars", None)
        instrument["price_evidence_note"] = "Completed-bar indicators and setup checks are supplied; full daily bars remain archived."
        instrument["source_health"] = [{k: row.get(k) for k in HEALTH_FIELDS if row.get(k) is not None}
                                        for row in instrument.get("source_health", [])]
        for source in instrument.get("sources", []):
            data = source.get("data", {})
            if source.get("kind") == "IDENTITY_DOCUMENT":
                source["data"] = {k: data.get(k) for k in ("document_sha256", "identity", "supporting_excerpt", "verified_at", "effective_date")}
    result["benchmark_contexts"] = benchmarks
    result["context_format"] = "SHARED_BENCHMARKS_V1"
    return result
