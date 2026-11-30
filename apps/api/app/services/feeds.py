"""Dated source health and bounded public-feed retries, without schema changes."""

from datetime import datetime, timedelta
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from ..core import digest, jsonable, now
from ..models import Observation, Security, Setting
from .evidence_selection import evidence_time


TTL = {
    "fundamentals": timedelta(hours=6),
    "history": timedelta(hours=6),
    "news": timedelta(hours=2),
    "issuer_feed": timedelta(hours=2),
    "sec_filings": timedelta(hours=6),
    "source_discovery": timedelta(days=7),
}


def diagnostic(exc):
    """Persist classifications only: provider messages can contain URLs and secrets."""
    cause = exc.__cause__ or exc
    status = getattr(getattr(cause, "response", None), "status_code", None)
    category = (
        "RATE_LIMITED" if status == 429 else
        "ACCESS_DENIED" if status in (401, 403) else
        "HTTP_ERROR" if status else
        "TIMEOUT" if "timeout" in type(cause).__name__.lower() else
        "INVALID_DATA" if isinstance(cause, ValueError) else "PROVIDER_ERROR"
    )
    return {"type": type(cause).__name__, "category": category,
            **({"http_status": status} if status else {})}


def latest_health(db, sec, feed):
    return db.scalar(select(Observation).where(
        Observation.security_id == sec.id, Observation.kind == "FEED_HEALTH",
        Observation.data["feed"].as_string() == feed,
    ).order_by(Observation.retrieved_at.desc(), Observation.id.desc()).limit(1))


def due(db, sec, feed, force=False):
    previous = latest_health(db, sec, feed)
    return force or not previous or previous.data.get("status") not in ("OK", "EMPTY") or (
        previous.retrieved_at <= now() - TTL[feed]
    )


def health(db, sec, feed, url, status, **details):
    checked = now()
    previous = latest_health(db, sec, feed)
    success = status in ("OK", "EMPTY")
    data = jsonable(dict(
        feed=feed, status=status, checked_at=checked,
        last_success_at=checked if success else (
            previous.data.get("last_success_at") if previous else None
        ),
        evidence_ttl_seconds=int(TTL.get(feed, timedelta(minutes=30)).total_seconds()),
        **details,
    ))
    db.execute(insert(Observation).values(
        security_id=sec.id, kind="FEED_HEALTH", source_url=url, data=data,
        retrieved_at=checked, fingerprint=digest([sec.id, "FEED_HEALTH", data]),
    ).on_conflict_do_nothing(index_elements=["fingerprint"]))
    return {**data, "source_url": url}


def circuit_open(db, name):
    state = db.get(Setting, "feed_breaker:" + name)
    until = state.value.get("open_until") if state else None
    return bool(until and datetime.fromisoformat(until) > now())


def circuit_result(db, name, success):
    key = "feed_breaker:" + name
    state = db.get(Setting, key)
    prior = state.value if state else {}
    failures = 0 if success else int(prior.get("failures", 0)) + 1
    data = dict(failures=failures, checked_at=now().isoformat(), open_until=(
        (now() + timedelta(minutes=15)).isoformat() if failures >= 3 else None
    ))
    if state:
        state.value = data
    else:
        db.add(Setting(key=key, value=data))
    db.flush()


def feed_health(db, security_id=None):
    """Latest health per instrument/feed, with source URL and honest cache age."""
    statement = select(Observation, Security.symbol).join(Security).where(
        Observation.kind == "FEED_HEALTH"
    )
    if security_id:
        statement = statement.where(Observation.security_id == security_id)
    # DISTINCT ON is supported by the application's PostgreSQL database.
    # Reuse this expression so the JSON-key bind parameter is identical in
    # DISTINCT ON and ORDER BY, as PostgreSQL requires.
    feed_key = Observation.data["feed"].as_string()
    statement = statement.distinct(
        Observation.security_id, feed_key
    ).order_by(Observation.security_id, feed_key,
               Observation.retrieved_at.desc(), Observation.id.desc())
    rows = []
    for observation, symbol in db.execute(statement):
        item = dict(observation.data, security_id=observation.security_id,
                    symbol=symbol, source_url=observation.source_url,
                    retrieved_at=observation.retrieved_at.isoformat())
        last = item.get("last_success_at")
        item["stale"] = not last or (
            now() - datetime.fromisoformat(last) > timedelta(
                seconds=item.get("evidence_ttl_seconds", 0)
            )
        )
        published = evidence_time(item.get("latest_published_at"))
        item["publication_age_seconds"] = max(0, int((now() - published).total_seconds())) if published else None
        item["publication_stale"] = (now() - published > timedelta(hours=72)) if published else None
        item["freshness_scope"] = "stale describes retrieval cache age; publication_stale describes the newest dated item, not news clearance"
        rows.append(item)
    counts = {}
    for item in rows:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {"checked_at": now().isoformat(), "counts": counts, "sources": rows}
