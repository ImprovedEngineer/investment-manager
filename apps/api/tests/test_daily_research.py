from datetime import datetime, timezone
from decimal import Decimal
import json

import pytest
from sqlalchemy import select

from app.core import DomainError
from app.models import Job, Setting, AuditEvent
from app.schemas import Claim
from app.services import jobs, research
from app.services.common import settings


@pytest.mark.parametrize("stamp,expected", [
    (datetime(2026, 10, 12, 21, tzinfo=timezone.utc), 1),  # Canadian holiday, US open
    (datetime(2026, 11, 7, 23, tzinfo=timezone.utc), 0),
    (datetime(2026, 11, 8, 23, tzinfo=timezone.utc), 0),
    (datetime(2026, 11, 10, 20, tzinfo=timezone.utc), 0),  # Before scheduled hour
])
def test_weekday_schedule_runs_once_including_exchange_holidays(db, monkeypatch, stamp, expected):
    policy = settings(db).model_copy(update={"daily_enabled": True})
    db.get(Setting, "application").value = policy.model_dump(mode="json")
    monkeypatch.setattr(jobs, "now", lambda: stamp)
    jobs.schedule_tick(db)
    jobs.schedule_tick(db)
    assert len(list(db.scalars(select(Job)))) == expected
    assert db.get(Setting, "worker").value.get("heartbeat")


def test_budget_pause_keeps_heartbeat_and_is_audited_once(db, monkeypatch):
    policy = settings(db).model_copy(update={"daily_enabled": True, "automatic_ai": True})
    db.get(Setting, "application").value = policy.model_dump(mode="json")
    monkeypatch.setattr(jobs, "now", lambda: datetime(2026, 11, 10, 23, tzinfo=timezone.utc))
    def exhausted(*args, **kwargs):
        raise DomainError("Daily research budget reached")
    monkeypatch.setattr(jobs, "ensure_capacity", exhausted)
    jobs.schedule_tick(db)
    jobs.schedule_tick(db)
    assert not list(db.scalars(select(Job)))
    assert len(list(db.scalars(select(AuditEvent).where(AuditEvent.event == "schedule.budget_skipped")))) == 1
    assert db.get(Setting, "worker").value.get("heartbeat")


def material_checks(url="https://issuer.example/news"):
    return [research.MaterialCheck(check=name, status="PASS", source_urls=[url],
        note="Current primary disclosure reviewed") for name in sorted(research.MATERIAL_CHECKS)]


def public():
    return research.PublicResearch(
        findings=[Claim(text="Issuer dated news", source_url="https://issuer.example/news", inference=False)],
        gaps=[],
        instrument_coverage=[research.InstrumentCoverage(
            ticker="CP.TO", status="COMPLETE", topics=["DISCLOSURES", "NEWS", "EVENTS"],
            source_urls=["https://issuer.example/news"], gaps=[], checks=material_checks(),
        )],
        market_coverage=[research.MarketCoverage(
            topic=topic, status="COMPLETE", source_urls=["https://issuer.example/news"], gaps=[],
        ) for topic in sorted(research.MARKET_TOPICS)],
    )


def test_coverage_cannot_claim_unretrieved_or_missing_research():
    result = public()
    result.instrument_coverage[0].source_urls = ["https://invented.example/page"]
    for check in result.instrument_coverage[0].checks:
        check.source_urls = ["https://invented.example/page"]
    research.check_public_coverage(result, [{"ticker": "CP.TO"}, {"ticker": "MDA.TO"}], {"https://issuer.example/news"})
    assert [r.status for r in result.instrument_coverage] == ["MISSING", "MISSING"]
    assert not result.instrument_coverage[0].source_urls
    assert all(r.status == "COMPLETE" for r in result.market_coverage)


def test_public_brief_forwards_public_news_leads_without_account_facts(db):
    from app.test_fixtures import seed
    seed(db)
    context = research.build_context(db)
    context["instruments"][0]["research_priority"] = "HELD"
    context["instruments"][1]["research_priority"] = "NEW_ENTRY"
    context["instruments"][0]["sources"] = [dict(
        kind="NEWS_LEAD", source_url="https://issuer.example/news", published_at=None,
        retrieved_at="2026-11-10", data={"title": "New guidance", "summary": "Public fact", "private_account_note": "secret"},
    )]
    brief = research.public_brief(context)
    text = json.dumps(brief)
    assert "New guidance" in text and "secret" not in text
    assert "account_id" not in text and "portfolio" not in brief
    assert "HELD" not in text and "NEW_ENTRY" not in text
    assert brief["instruments"][0]["research_priority"] == brief["instruments"][1]["research_priority"] == "HIGH"


def test_unsupported_optional_notes_do_not_discard_valid_holding_review(db):
    from app.test_fixtures import seed
    from test_workspace import FakeClient
    seed(db)
    ctx = research.build_context(db)
    ctx["public_research"] = {"source_urls": ["https://example.com/primary"]}
    output = FakeClient().parse(text_format=research.AdvisorOutput, input=json.dumps(ctx)).output_parsed
    output.watchlist_notes = [
        Claim(text="Unsourced optional fact", source_url=None, inference=False),
        Claim(text="Invented optional citation", source_url="https://invented.example/watch", inference=False),
        Claim(text="Clearly labeled optional inference", source_url=None, inference=True),
    ]
    research.validate_output(output, ctx)
    assert len(output.actions) == 1 and output.actions[0].ticker == "CP.TO"
    assert [claim.text for claim in output.watchlist_notes] == ["Clearly labeled optional inference"]
    assert any("2 optional watchlist notes were excluded" in gap for gap in output.data_gaps)


def test_unsupported_holding_fact_still_rejects_the_review(db):
    from app.test_fixtures import seed
    from test_workspace import FakeClient
    seed(db)
    ctx = research.build_context(db)
    output = FakeClient(invalid=True).parse(text_format=research.AdvisorOutput, input=json.dumps(ctx)).output_parsed
    with pytest.raises(DomainError, match="unsupported factual citation"):
        research.validate_output(output, ctx)


def test_missing_public_coverage_downgrades_entries_without_suppressing_holdings(db):
    from app.test_fixtures import seed
    from test_workspace import FakeClient
    seed(db)
    context = research.build_context(db)
    context["public_research"] = {"source_urls": ["https://example.com/primary"]}
    output = FakeClient().parse(text_format=research.AdvisorOutput, input=json.dumps(context)).output_parsed
    action = output.actions[0]
    action.action = "BUY"
    action.research_status = "COMPLETE"
    research.validate_output(output, context)
    assert action.research_status == "INCOMPLETE"
    assert any("disclosure" in gap for gap in action.missing_information)
    assert not any("geopolitical" in gap for gap in action.missing_information)


def test_public_evidence_fits_preflight_allowance_without_cutting_claims(monkeypatch):
    result = public()
    result.findings += [Claim(text="x" * 500, source_url="https://issuer.example/news", inference=False) for _ in range(10)]
    monkeypatch.setattr(research, "PUBLIC_EVIDENCE_ALLOWANCE", 2500)
    envelope = research.bounded_public_evidence(result, [{"ticker": "CP.TO"}], {"https://issuer.example/news"}, "response-test")
    assert len(json.dumps(envelope, ensure_ascii=False).encode()) <= 2500
    assert any("archived" in gap for gap in envelope["gaps"])
    assert all(claim["text"] == "x" * 500 or claim["text"] == "Issuer dated news" for claim in envelope["findings"])


def test_material_checks_allow_known_limits_but_never_unsourced_passes():
    result = public()
    row = result.instrument_coverage[0]
    row.gaps = ["General geopolitical effects remain uncertain."]
    row.checks = [research.MaterialCheck(check=name, status="PASS",
        source_urls=["https://issuer.example/news"], note="Current primary disclosure reviewed")
        for name in ["IDENTITY", "LATEST_DISCLOSURES", "MATERIAL_NEWS", "UPCOMING_EVENTS"]]
    research.check_public_coverage(result, [{"ticker": "CP.TO"}], {"https://issuer.example/news"})
    assert row.status == "COMPLETE" and row.gaps
    row.checks[-1].source_urls = ["https://invented.example/event"]
    research.check_public_coverage(result, [{"ticker": "CP.TO"}], {"https://issuer.example/news"})
    assert row.status == "PARTIAL" and row.checks[-1].status == "UNKNOWN"


def test_complete_label_without_typed_checks_is_downgraded_including_legacy_evidence():
    result = public()
    row = result.instrument_coverage[0]
    row.checks = []
    research.check_public_coverage(result, [{"ticker": "CP.TO", "asset_class": "STOCK"}],
                                   {"https://issuer.example/news"})
    assert row.status == "PARTIAL"
    assert any("Four sourced" in gap for gap in row.gaps)


@pytest.mark.parametrize("asset_class,expected", [("STOCK", "PARTIAL"), ("ETF", "COMPLETE"), ("CRYPTO", "COMPLETE")])
def test_event_not_applicable_is_limited_to_supported_assets_with_source_and_reason(asset_class, expected):
    result = public()
    row = result.instrument_coverage[0]
    event = next(check for check in row.checks if check.check == "UPCOMING_EVENTS")
    event.status = "NOT_APPLICABLE"
    event.note = "The reviewed issuer calendar has no applicable corporate earnings event for this instrument."
    instruments = [{"ticker": "CP.TO", "asset_class": asset_class}]
    research.check_public_coverage(result, instruments, {"https://issuer.example/news"})
    assert row.status == expected
    if asset_class != "STOCK":
        event.source_urls = []
        research.check_public_coverage(result, instruments, {"https://issuer.example/news"})
        assert row.status == "PARTIAL" and event.status == "UNKNOWN"


@pytest.mark.parametrize("defect", ["empty", "missing", "duplicate", "invented", "stock_event_na", "blank_reason"])
def test_entry_validation_independently_rejects_incomplete_typed_checks(db, defect):
    from app.test_fixtures import seed
    from test_workspace import FakeClient
    seed(db)
    ctx = research.build_context(db)
    checks = [check.model_dump() for check in material_checks("https://example.com/primary")]
    if defect == "empty":
        checks = []
    elif defect == "missing":
        checks.pop()
    elif defect == "duplicate":
        checks[-1] = checks[0].copy()
    elif defect == "invented":
        checks[0]["source_urls"] = ["https://invented.example/disclosure"]
    elif defect == "stock_event_na":
        next(check for check in checks if check["check"] == "UPCOMING_EVENTS")["status"] = "NOT_APPLICABLE"
    else:
        checks[0]["note"] = " "
    ctx["public_research"] = dict(source_urls=["https://example.com/primary"],
        instrument_coverage=[dict(ticker="CP.TO", status="COMPLETE", checks=checks)], market_coverage=[])
    output = FakeClient().parse(text_format=research.AdvisorOutput, input=json.dumps(ctx)).output_parsed
    action = output.actions[0]
    action.action, action.research_status, action.missing_information = "BUY", "COMPLETE", []
    research.validate_output(output, ctx)
    assert action.research_status == "INCOMPLETE"
    assert any("research is incomplete" in gap for gap in action.missing_information)


def test_macro_uncertainty_does_not_independently_veto_complete_instrument_research(db):
    from app.test_fixtures import seed
    from test_workspace import FakeClient
    seed(db)
    ctx = research.build_context(db)
    ctx["public_research"] = dict(source_urls=["https://example.com/primary"],
        instrument_coverage=[dict(ticker="CP.TO", status="COMPLETE",
            checks=[check.model_dump() for check in material_checks("https://example.com/primary")])], market_coverage=[])
    output = FakeClient().parse(text_format=research.AdvisorOutput, input=json.dumps(ctx)).output_parsed
    action = output.actions[0]
    action.action, action.research_status, action.missing_information = "BUY", "COMPLETE", []
    research.validate_output(output, ctx)
    assert action.research_status == "COMPLETE" and action.missing_information == []


def test_generated_decision_contract_survives_full_research_pipeline(db):
    from test_workspace import FakeClient, prepare_run
    from app.models import AdvisorRun, Usage
    from app.services.citations import canonical_url

    class BoundClient(FakeClient):
        def parse(self, **kwargs):
            response = super().parse(**kwargs)
            if kwargs["text_format"] is research.PublicResearch:
                return response
            ctx = json.loads(kwargs["input"])
            values = response.output_parsed.model_dump(mode="json")
            ids = {canonical_url(s["source_url"]): s["source_id"] for s in ctx["source_registry"]}
            decisions = {key: None for key in ctx["decision_bindings"]}
            for action in values["actions"]:
                binding = dict(account_id=action.pop("account_id"), ticker=action.pop("ticker"))
                key = next(k for k, v in ctx["decision_bindings"].items() if v == binding)
                action["supporting_evidence"] = [dict(text=c["text"], inference=c["inference"],
                    source_id=ids[canonical_url(c["source_url"])]) for c in action["supporting_evidence"]]
                decisions[key] = action
            values["actions"] = decisions
            response.output_parsed = kwargs["text_format"].model_validate(values)
            return response

    job_id = prepare_run(db)
    result = research.run_portfolio(job_id, client=BoundClient())
    db.expire_all()
    run = db.get(AdvisorRun, result["run_id"])
    assert run.result["actions"][0]["ticker"] == "CP.TO"
    assert run.result["actions"][0]["supporting_evidence"][0]["source_url"] == "https://example.com/primary"
    assert run.context["decision_bindings"] and run.context["source_registry"]
    assert all(u.pricing["input_estimate_method"] == "BYTE_UPPER_BOUND"
               for u in db.scalars(select(Usage).where(Usage.job_id == job_id)))


def test_uncited_optional_watch_does_not_discard_required_holding_review(db):
    from app.test_fixtures import seed
    from test_workspace import FakeClient
    seed(db)
    ctx = research.build_context(db)
    ctx["public_research"] = dict(source_urls=["https://example.com/primary"])
    out = FakeClient().parse(text_format=research.AdvisorOutput, input=json.dumps(ctx)).output_parsed
    held_action = out.actions[0]
    ctx["portfolio"]["holdings"] = [dict(account_id=held_action.account_id, symbol="CP.TO")]
    ctx["instruments"].append(dict(ticker="OPTIONAL.TO", classification="ACTIVE", reference=dict(source_url="https://example.com/optional"), sources=[]))
    optional = held_action.model_copy(deep=True, update=dict(ticker="OPTIONAL.TO", action="WATCH"))
    optional.supporting_evidence[0].source_url = None
    out.actions.append(optional)
    research.validate_output(out, ctx)
    assert len(out.actions) == 1 and out.actions[0].ticker == "CP.TO"
    assert any("optional watch ideas were excluded" in gap for gap in out.data_gaps)
    out.actions[0].supporting_evidence[0].source_url = None
    with pytest.raises(DomainError, match="unsupported factual"):
        research.validate_output(out, ctx)
