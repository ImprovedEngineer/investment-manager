"""Research targets affordable legal entries and current, supported evidence."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from types import SimpleNamespace
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core import now
from app.models import Observation, Setting
from app.services import research
from app.services.common import settings, security
from app.services.evidence_selection import structural_admission, select_sources, news_leads, compact_context
from app.services.identity_evidence import repair_identity_checks, verified_identity
from app.services.feeds import health, feed_health
from app.services.readiness import readiness_for


@pytest.mark.parametrize("account_type,asset,allowed", [
    ("CRYPTO", "ETF", False), ("CRYPTO", "STOCK", False),
    ("TFSA", "CRYPTO", False), ("RRSP", "CRYPTO", False),
    ("TAXABLE", "ETF", True), ("TFSA", "ETF", True), ("CRYPTO", "CRYPTO", True),
])
def test_structural_account_compatibility(account_type, asset, allowed):
    assert structural_admission(dict(account_type=account_type), dict(asset_class=asset))[0] is allowed


def test_impossible_crypto_fractional_equity_capacity_does_not_get_paid_research(db, monkeypatch):
    from app.test_fixtures import seed
    seed(db)
    fake_view = dict(accounts=[dict(account_id="invest",account_type="TFSA"),dict(account_id="coins",account_type="CRYPTO")],holdings=[],issues=[])
    monkeypatch.setattr(research,"overview",lambda *args:fake_view)
    monkeypatch.setattr(research,"feed_health",lambda db:dict(sources=[],counts={}))
    monkeypatch.setattr(research,"current_candidates",lambda *args,**kwargs:[])
    monkeypatch.setattr(research,"dossier",lambda db,sec:dict(ticker=sec.symbol,classification="CORE",asset_class="ETF",screen=None))
    monkeypatch.setattr(research,"validate",lambda db,sec,action,proposal,account_id:dict(quantity="0" if account_id=="invest" else ".01",blockers=["Use investment account"] if account_id=="coins" else []))
    p=settings(db).model_copy(update=dict(core_symbols=["VTI"],universe=[]))
    db.get(Setting,"application").value=p.model_dump(mode="json")
    ctx=research.build_context(db)
    item=next(i for i in ctx["instruments"] if i["ticker"]=="VTI")
    assert item["research_priority"]=="OPTIONAL_WATCH"
    assert item["admission_checks"][1]["structurally_eligible"] is False


def test_newest_publication_wins_despite_reverse_insertion_and_primary_retains_slot():
    sources=[dict(kind="NEWS_LEAD",source_url=f"https://example.com/{n}",published_at=f"2026-11-{n:02d}T12:00:00Z",retrieved_at=f"2026-11-12T12:{13-n:02d}:00Z",data={}) for n in range(5,13)]
    sources.append(dict(kind="ISSUER_RELEASE",source_url="https://issuer.example/material",published_at="Tue, 10 Nov 2026 10:00:00 GMT",retrieved_at="2026-11-10T10:00:00Z",data={}))
    selected=news_leads(select_sources(sources))
    reversed_selected=news_leads(select_sources(list(reversed(sources))))
    assert [s["source_url"] for s in selected]==[s["source_url"] for s in reversed_selected]
    assert selected[0]["kind"]=="ISSUER_RELEASE"
    assert [s["published_at"] for s in selected[1:]]==[f"2026-11-{n:02d}T12:00:00Z" for n in (12,11,10)]


def test_fresh_retrieval_does_not_mislabel_old_publication_as_current_news(db):
    sec=security(db,"VT",create=True)
    health(db,sec,"news","https://issuer.example/news","OK",latest_published_at=(now()-timedelta(days=20)).isoformat())
    row=feed_health(db,sec.id)["sources"][0]
    assert row["stale"] is False and row["publication_stale"] is True
    assert row["publication_age_seconds"]>=19*86400


def instrument(sec_id=None):
    return dict(ticker="VFV.TO",security_id=sec_id,verified=True,asset_class="ETF",currency="CAD",exchange="XTSE",research_priority="HELD")


def public_with_identity(url):
    return research.PublicResearch(findings=[],gaps=[],instrument_coverage=[research.InstrumentCoverage(
        ticker="VFV.TO",status="PARTIAL",topics=["DISCLOSURES","NEWS","EVENTS"],source_urls=[url],gaps=[],checks=[
            research.MaterialCheck(check="IDENTITY",status="UNKNOWN",source_urls=[url],note="Source retrieval missing")])],market_coverage=[])


def test_identity_gap_repair_requires_content_and_archives_hash_without_ai(db):
    sec=security(db,"VFV.TO",create=True)
    url="https://fund-docs.vanguard.com/VFV.pdf"
    public=public_with_identity(url)
    urls=set()
    body=b"<html>Vanguard ETF Facts. Ticker symbol VFV. Exchange TSX. Currency CAD.</html>"
    repairs=repair_identity_checks(db,public,[instrument(sec.id)],urls,fetcher=lambda url:body)
    assert repairs[0]["status"]=="IDENTITY_SUPPORTED"
    assert public.instrument_coverage[0].checks[0].status=="PASS" and url in urls
    saved=db.scalar(select(Observation).where(Observation.kind=="IDENTITY_DOCUMENT"))
    assert saved.data["document_sha256"]==__import__("hashlib").sha256(body).hexdigest()
    assert saved.data["identity"]["ticker"]=="VFV.TO"
    # A subsequent repair uses the actual archived document and no HTTP call.
    again=public_with_identity(url)
    repair_identity_checks(db,again,[instrument(sec.id)],set(),fetcher=lambda _:(_ for _ in ()).throw(AssertionError("No refetch")))
    assert again.instrument_coverage[0].checks[0].status=="PASS"


def test_actual_pdf_text_extraction_supports_explicit_listing_fields():
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    from app.services.identity_evidence import document_text
    writer=PdfWriter()
    page=writer.add_blank_page(width=612,height=792)
    font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
    page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):writer._add_object(font)})})
    content=DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 50 750 Td (Vanguard ETF Facts. Ticker symbol VFV. Exchange TSX. Currency CAD.) Tj ET")
    page[NameObject("/Contents")]=writer._add_object(content)
    target=BytesIO()
    writer.write(target)
    assert verified_identity(instrument(),document_text(target.getvalue()))["ticker"]=="VFV.TO"


@pytest.mark.parametrize("currency,exchange", [("CAD","XNYS"),("USD","XTSE"),("EUR","XNYS")])
def test_canadian_fund_identity_never_relabels_a_mismatched_listing(currency,exchange):
    listing=instrument() | dict(currency=currency,exchange=exchange)
    text="Vanguard Ticker symbol VFV Exchange TSX Currency CAD. NYSE Arca Currency USD."
    assert verified_identity(listing,text) is None


def test_us_identity_requires_the_actual_exchange_and_usd_currency():
    listing=instrument() | dict(ticker="VTI",currency="USD",exchange="XNYS")
    text="Vanguard Ticker symbol VTI NYSE Arca Currency USD."
    assert verified_identity(listing,text)["currency"]=="USD"
    assert verified_identity(listing | dict(currency="CAD"),text) is None
    assert verified_identity(listing | dict(exchange="XNAS"),text) is None


def test_official_pdf_venue_kerning_is_accepted_without_inference():
    listing=instrument() | dict(ticker="XEQT.TO")
    text="BlackRock ETF Facts. Ticker symbol XEQT Exchange T oronto Stock Exchange Currency Canadian dollars"
    assert verified_identity(listing,text)["exchange"]=="XTSE"
    assert verified_identity(listing,text.replace("T oronto Stock Exchange","Canadian investment market")) is None
    assert verified_identity(listing,text.replace("Canadian dollars","currency not stated")) is None


def test_previously_unsupported_identity_is_refetched_not_promoted_from_cache(db):
    sec=security(db,"XEQT.TO",create=True)
    listing=instrument(sec.id) | dict(ticker="XEQT.TO")
    url="https://www.blackrock.com/ca/investors/en/literature/etf-summary/xeqt-facts-en-ca.pdf"
    db.add(Observation(security_id=sec.id,kind="IDENTITY_DOCUMENT",source_url=url,
        data=dict(identity=None,document_sha256="unsupported-old-parser"),fingerprint="old-unsupported-identity"))
    db.flush()
    public=public_with_identity(url)
    public.instrument_coverage[0].ticker="XEQT.TO"
    calls=[]
    body=b"<html>BlackRock Ticker symbol XEQT Exchange T oronto Stock Exchange Currency Canadian dollars</html>"
    repairs=repair_identity_checks(db,public,[listing],set(),fetcher=lambda u:calls.append(u) or body)
    assert calls==[url] and repairs[0]["status"]=="IDENTITY_SUPPORTED"
    assert len(list(db.scalars(select(Observation).where(Observation.security_id==sec.id))))==2


@pytest.mark.parametrize("body", [b"<html>Vanguard Ticker symbol VEQT Exchange TSX Currency CAD</html>",b"<html>Vanguard Ticker symbol VFV Currency CAD</html>",b"<html>Vanguard Ticker symbol VFV Exchange TSX</html>"])
def test_identity_repairs_never_pass_from_a_url_or_partial_identity(db,body):
    url="https://fund-docs.vanguard.com/VFV.pdf"
    public=public_with_identity(url)
    urls=set()
    result=repair_identity_checks(db,public,[instrument()],urls,fetcher=lambda _:body)
    assert result[0]["status"]=="UNSUPPORTED_CONTENT"
    assert public.instrument_coverage[0].checks[0].status=="UNKNOWN" and not urls


def test_identity_repair_rejects_untrusted_host_and_is_bounded(db):
    public=public_with_identity("https://attacker.example/VFV.pdf")
    calls=[]
    assert repair_identity_checks(db,public,[instrument()],set(),fetcher=lambda url:calls.append(url))==[]
    assert calls==[]
    public.instrument_coverage[0].checks[0].source_urls=[f"https://fund-docs.vanguard.com/doc{n}.pdf" for n in range(8)]
    repair_identity_checks(db,public,[instrument()],set(),fetcher=lambda url:calls.append(url) or b"No listing content")
    assert len(calls)==3


def test_narrative_references_are_checked_without_discarding_holding_review(db):
    from app.test_fixtures import seed
    from test_workspace import FakeClient
    seed(db)
    ctx=research.build_context(db)
    ctx["source_registry"]=[dict(source_id="s_1111111111111111",source_url="https://example.com/primary")]
    ctx["public_research"]={"source_urls":["https://example.com/primary"]}
    out=FakeClient().parse(text_format=research.AdvisorOutput,input=json.dumps(ctx)).output_parsed
    out.market_assessment="A cited observation [s_1111111111111111] and unavailable [s_2222222222222222]."
    research.validate_output(out,ctx)
    assert "s_1111111111111111" in out.market_assessment and "s_2222222222222222" not in out.market_assessment
    assert "source unavailable" in out.market_assessment and len(out.actions)==1
    assert any("unknown narrative source" in gap for gap in out.data_gaps)


def test_compact_paid_context_deduplicates_without_mutating_archive():
    market=dict(benchmark="SPY",regime="RISK-OFF",source_url="https://example.com/benchmark",momentum21=.1)
    ctx=dict(instruments=[dict(ticker=t,market_context=market.copy(),recent_bars=[dict(close=100)]*30,screen=dict(market_context=market.copy()),source_health=[dict(feed="news",status="OK",queries=["verbose"]*100)]) for t in ["VFV.TO","VOO"]])
    compact=compact_context(ctx)
    assert len(compact["benchmark_contexts"])==1
    assert all("recent_bars" not in i and "market_context" not in i["screen"] and "queries" not in i["source_health"][0] for i in compact["instruments"])
    assert "recent_bars" in ctx["instruments"][0] and len(json.dumps(compact))<len(json.dumps(ctx))


def test_readiness_separates_complete_public_research_from_owner_and_execution_work():
    proposal=dict(research_status="INCOMPLETE",evidence_quality="MEDIUM",material_research=dict(status="COMPLETE"),missing_information=["Dated owner retention mandate.","Independent executable quote and spread.","Historical fill facts remain unknown."])
    state=dict(review_required=True,reasons=["Review the active override"],review_at=None)
    result=readiness_for("HOLD",proposal,dict(eligible=True,blockers=[],management_state=state))
    assert result["overall"]=="REVIEW_REQUIRED"
    assert result["research"]["status"]=="COMPLETE" and result["research"]["action_research_status"]=="INCOMPLETE"
    assert result["management"]["status"]=="REVIEW_REQUIRED" and result["execution"]["status"]=="BLOCKED" and result["history"]["status"]=="LIMITED"


def test_missing_aligned_price_history_is_strategy_not_unknown_transaction_history():
    from app.services.readiness import gap_category
    assert gap_category("Validate 253 aligned completed sessions and median turnover.")=="strategy"
    assert gap_category("Validated historical price bars and liquidity are unavailable.")=="strategy"
    assert gap_category("Historical fills and unknown cash-flow boundaries remain incomplete.")=="history"


def test_current_owner_amendment_completes_prior_report_management_request():
    proposal=dict(missing_information=["Record an owner retention mandate."],research_status="INCOMPLETE")
    state=dict(current_amendment=dict(id="dated-policy"),review_required=False,requires_resolution=False,reasons=[],review_at="2026-11-20T12:00:00Z")
    result=readiness_for("HOLD",proposal,dict(eligible=True,blockers=[],management_state=state))
    assert result["management"]["status"]=="RECORDED" and result["management"]["gaps"]==[]
    assert result["management"]["previous_report_gaps"]==proposal["missing_information"]
    assert result["overall"]=="INFORMATIONAL"
    state.update(review_required=True,reasons=["New stop condition requires review"])
    assert readiness_for("HOLD",proposal,dict(eligible=False,blockers=[],management_state=state))["management"]["status"]=="REVIEW_REQUIRED"
