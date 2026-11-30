"""Bounded official-document repair for identity gaps, without another AI call."""

from datetime import timedelta
from hashlib import sha256
from io import BytesIO
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from pypdf import PdfReader
from sqlalchemy import select

from ..core import now, digest, jsonable
from ..models import Observation
from ..providers import public_get
from .citations import canonical_url, match_source
from .evidence_selection import evidence_time


# These source families describe the named sponsor's own ETFs, not arbitrary
# documents returned by a model. Other assets remain UNKNOWN until supported.
SPONSORS = {
    "VFV.TO": ("vanguard", "vanguard.ca", "www.vanguard.ca", "fund-docs.vanguard.com"),
    "VEQT.TO": ("vanguard", "vanguard.ca", "www.vanguard.ca", "fund-docs.vanguard.com"),
    "VTI": ("vanguard", "investor.vanguard.com", "fund-docs.vanguard.com"),
    "VOO": ("vanguard", "investor.vanguard.com", "fund-docs.vanguard.com"),
    "VT": ("vanguard", "investor.vanguard.com", "fund-docs.vanguard.com"),
    "XEQT.TO": ("blackrock", "blackrock.com", "www.blackrock.com"),
}


def supported_listing(instrument):
    if not instrument.get("verified") or instrument.get("asset_class") != "ETF":
        return False
    if instrument["ticker"].endswith(".TO"):
        return instrument.get("currency") == "CAD" and instrument.get("exchange") == "XTSE"
    return instrument.get("currency") == "USD" and instrument.get("exchange") in ("XNYS", "XNAS")


def official_identity_url(instrument, url):
    key = canonical_url(url)
    family = SPONSORS.get(instrument["ticker"])
    if not key or len(key) > 2048 or not family or not supported_listing(instrument):
        return None
    parsed = urlsplit(key)
    return key if parsed.scheme == "https" and parsed.hostname in family[1:] else None


def document_text(body):
    if len(body) > 2_000_000:
        raise ValueError("Document exceeds evidence limit")
    if body.startswith(b"%PDF"):
        reader = PdfReader(BytesIO(body), strict=True)
        if reader.is_encrypted:
            raise ValueError("Encrypted identity document")
        text = []
        for page in reader.pages[:4]:
            contents = page.get_contents()
            if contents is not None and len(contents.get_data()) > 5_000_000:
                raise ValueError("PDF page exceeds extraction limit")
            text.append(page.extract_text() or "")
        return " ".join(" ".join(text).split())[:40000]
    soup = BeautifulSoup(body, "html.parser")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())[:40000]


def verified_identity(instrument, text):
    """Require actual sponsor, ticker, exchange and currency support in content."""
    family = SPONSORS.get(instrument["ticker"])
    if not family or not supported_listing(instrument) or family[0] not in text.lower():
        return None
    symbol = re.escape(instrument["ticker"].split(".", 1)[0])
    ticker = re.search(r"\b(?:ticker(?:\s+symbol)?|trading\s+symbol)\s*[:\-]?\s*" + symbol + r"\b", text, re.I)
    if not ticker:
        return None
    canadian = instrument.get("currency") == "CAD" and instrument.get("exchange") == "XTSE"
    if canadian:
        # Some sponsor PDFs position the initial glyph separately, yielding
        # "T oronto" in extracted text. Require the full named venue while
        # accepting that spacing artifact; never infer TSX from CAD alone.
        exchange = re.search(r"\b(?:exchange\s*[:\-]?\s*TSX|T\s*oronto Stock Exchange)\b", text, re.I)
        currency = re.search(r"\b(?:currency\s*[:\-]?\s*CAD|Canadian dollars)\b", text, re.I)
    else:
        # Most US product pages omit the trading currency/exchange. Do not
        # infer USD merely because a fund is domiciled in the United States.
        venue = r"NASDAQ" if instrument["exchange"] == "XNAS" else r"NYSE(?:\s+Arca)?|New York Stock Exchange"
        exchange = re.search(r"\b(?:" + venue + r")\b", text, re.I)
        currency = re.search(r"\b(?:currency\s*[:\-]?\s*USD|U\.S\. dollars|US dollars)\b", text, re.I)
    if not exchange or not currency:
        return None
    fragments = [text[max(0, m.start()-30):min(len(text),m.end()+45)] for m in (ticker, exchange, currency)]
    return dict(ticker=instrument["ticker"], currency=instrument["currency"],
                exchange=instrument["exchange"], sponsor=family[0],
                supporting_excerpt=" | ".join(fragments)[:480])


def cached_identity_sources(context):
    urls = set()
    for instrument in context.get("instruments", []):
        for source in instrument.get("sources", []):
            data = source.get("data") or {}
            identity = data.get("identity") or {}
            verified_at = evidence_time(data.get("verified_at"))
            if (source.get("kind") == "IDENTITY_DOCUMENT" and identity.get("ticker") == instrument["ticker"]
                    and identity.get("currency") == instrument.get("currency") and identity.get("exchange") == instrument.get("exchange")
                    and verified_at and now()-timedelta(days=30) <= verified_at <= now()
                    and official_identity_url(instrument, source.get("source_url"))):
                urls.add(source["source_url"])
    return urls


def repair_identity_checks(db, public, instruments, retrieved_urls, fetcher=None, limit=3):
    """Retrieve at most three exact official URLs; never follow or invent links.

    Only identity can be repaired deterministically. News/disclosure/event
    completeness remains independently fallible and is never cleared here.
    """
    fetcher = fetcher or public_get
    by_ticker = {item["ticker"]: item for item in instruments}
    repairs, attempted = [], set()
    remaining = max(0, min(3, limit))
    for coverage in sorted(public.instrument_coverage, key=lambda c: (by_ticker.get(c.ticker, {}).get("research_priority") != "HELD", c.ticker)):
        instrument = by_ticker.get(coverage.ticker)
        if not instrument or instrument.get("research_priority") == "OPTIONAL_WATCH":
            continue
        checks = [c for c in coverage.checks if c.check == "IDENTITY" and c.status != "FAIL"]
        if len(checks) != 1:
            continue
        check = checks[0]
        if check.status == "PASS" and any(match_source(url, retrieved_urls) for url in check.source_urls):
            continue
        candidates = list(dict.fromkeys(check.source_urls + coverage.source_urls))
        for candidate in candidates:
            url = official_identity_url(instrument, candidate)
            if not url or url in attempted or remaining <= 0:
                continue
            attempted.add(url)
            cached = db.scalar(select(Observation).where(
                Observation.security_id == instrument.get("security_id"),
                Observation.kind == "IDENTITY_DOCUMENT", Observation.source_url == url,
                Observation.retrieved_at >= now()-timedelta(days=30),
            ).order_by(Observation.retrieved_at.desc()).limit(1)) if instrument.get("security_id") else None
            try:
                identity = (cached.data.get("identity") or {}) if cached else {}
                if cached and all(identity.get(key) == instrument.get(key) for key in ("ticker", "currency", "exchange")):
                    data = cached.data
                else:
                    remaining -= 1
                    body = fetcher(url)
                    text = document_text(body)
                    identity = verified_identity(instrument, text)
                    data = dict(document_sha256=sha256(body).hexdigest(), text_excerpt=text[:12000],
                                verified_at=now().isoformat(), identity=identity,
                                supporting_excerpt=identity["supporting_excerpt"] if identity else None,
                                effective_date=None, retrieval_method="DIRECT_OFFICIAL_DOCUMENT",
                                note="Content supports listing identity only, not current news or trade eligibility.")
                    if instrument.get("security_id"):
                        with db.begin_nested():
                            db.add(Observation(security_id=instrument["security_id"], kind="IDENTITY_DOCUMENT", source_url=url,
                                data=jsonable(data), fingerprint=digest(["identity-document", instrument["ticker"], url, data["document_sha256"], data["verified_at"]])))
                            db.flush()
                if not data.get("identity"):
                    repairs.append(dict(ticker=coverage.ticker,source_url=url,status="UNSUPPORTED_CONTENT"))
                    continue
                retrieved_urls.add(url)
                check.status = "PASS"
                check.source_urls = [url]
                check.note = "Official document content confirms ticker, exchange and trading currency. " + data["supporting_excerpt"]
                coverage.source_urls = list(dict.fromkeys(coverage.source_urls+[url]))
                repairs.append(dict(ticker=coverage.ticker,source_url=url,status="IDENTITY_SUPPORTED",
                                    document_sha256=data["document_sha256"], identity=data["identity"],
                                    supporting_excerpt=data["supporting_excerpt"], verified_at=data["verified_at"]))
                break
            except Exception as exc:
                # Unknown remains unknown. Persist a type, not provider bodies or
                # credentials. Failed repairs never trigger a paid replay.
                repairs.append(dict(ticker=coverage.ticker,source_url=url,status="RETRIEVAL_FAILED",error_type=type(exc).__name__))
    return repairs
