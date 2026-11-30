"""Explicit recovery reuses known paid evidence without replaying web research."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core import DomainError, now
from app.models import (
    AccountStatement,
    AdvisorRun,
    Fill,
    Job,
    Ledger,
    Observation,
    PositionPlan,
    Usage,
)
from app.schemas import AdvisorOutput, Claim, JobIn
from app.services.common import account
from app.services.jobs import enqueue
from app.services.research import PublicResearch, run_portfolio
from app.test_fixtures import seed
from test_workspace import FakeClient, prepare_run


def public_archive(db, *, age=timedelta(), scope=None, usage_status="COMPLETED", actual=".2", trace=True):
    seed(db)
    stamp = now() - age
    response_id = "archived-public-" + str(uuid4())
    original = Job(
        kind="ADVISOR_RUN", resource="archived:" + str(uuid4()),
        idempotency_key=str(uuid4()), status="FAILED", params={"account_id": scope},
        created_at=stamp, started_at=stamp - timedelta(minutes=5), completed_at=stamp,
        error="Controlled private output validation failure",
    )
    db.add(original)
    db.flush()
    usage = Usage(
        job_id=original.id, context_hash=str(uuid4()), model="gpt-6.1-sol",
        created_at=stamp, response_id=response_id, status=usage_status,
        actual_usd=None if actual is None else Decimal(actual), reserved_usd=Decimal(".9"),
        tool_calls=3, pricing={},
    )
    db.add(usage)
    if trace:
        result = PublicResearch(
            findings=[Claim(text="Controlled retrieved issuer disclosure", source_url="https://example.com/primary", inference=False)],
            gaps=["Controlled public coverage gap"],
        )
        db.add(Observation(
            kind="ADVISOR_PUBLIC_RESEARCH", created_at=stamp, retrieved_at=stamp,
            source_url=f"https://api.openai.com/v1/responses/{response_id}",
            fingerprint=str(uuid4()), data=dict(
                job_id=original.id, result=result.model_dump(mode="json"),
                response=dict(id=response_id, status="completed", output=[dict(
                    type="web_search_call", status="completed", action=dict(
                        type="search", sources=[dict(url="https://example.com/primary")],
                    ),
                )]),
            ),
        ))
    db.flush()
    return original, usage


def recovery_job(db):
    job = enqueue(db, JobIn(kind="ADVISOR_RUN", idempotency_key=str(uuid4())))
    db.commit()
    return job.id


def financial_counts(db):
    return {
        model.__name__: len(list(db.scalars(select(model))))
        for model in (Ledger, Fill, PositionPlan, AccountStatement)
    }


def test_explicit_recovery_calls_only_private_stage_and_keeps_original_charge(db):
    original, public_usage = public_archive(db)
    source_job_id, source_usage_id = original.id, public_usage.id
    original_charge = public_usage.actual_usd
    before = financial_counts(db)
    job_id = recovery_job(db)
    client = FakeClient()

    result = run_portfolio(job_id, client=client, public_job_id=source_job_id)

    db.expire_all()
    assert len(client.calls) == 1
    assert client.calls[0]["text_format"].__name__ == "BoundAdvisorOutput"
    assert "tools" not in client.calls[0] and "max_tool_calls" not in client.calls[0]
    assert db.get(Usage, source_usage_id).actual_usd == original_charge
    new_usage = list(db.scalars(select(Usage).where(Usage.job_id == job_id)))
    assert len(new_usage) == 1 and new_usage[0].actual_usd is not None
    assert new_usage[0].tool_calls == 0
    assert len(list(db.scalars(select(Usage)))) == 2
    report = db.get(AdvisorRun, result["run_id"])
    reuse = report.context["public_research_reuse"]
    assert reuse["source_job_id"] == source_job_id
    assert reuse["source_response_id"] == db.get(Usage, source_usage_id).response_id
    assert reuse["retrieved_at"] and reuse["note"]
    assert report.context["public_research"]["findings"][0]["source_url"] == "https://example.com/primary"
    assert financial_counts(db) == before


@pytest.mark.parametrize("damage", ["stale", "scope", "unknown_outcome", "unknown_usage", "missing_actual", "missing_trace"])
def test_unsafe_public_reuse_is_rejected_before_any_paid_request(db, damage):
    values = {}
    if damage == "stale":
        values["age"] = timedelta(hours=2)
    elif damage == "scope":
        values["scope"] = "different-account-scope"
    elif damage == "unknown_outcome":
        values.update(usage_status="UNKNOWN_OUTCOME", actual=None)
    elif damage == "unknown_usage":
        values.update(usage_status="UNKNOWN_USAGE", actual=None)
    elif damage == "missing_actual":
        values["actual"] = None
    else:
        values["trace"] = False
    original, _ = public_archive(db, **values)
    source_job_id = original.id
    job_id = recovery_job(db)
    before = financial_counts(db)
    client = FakeClient()

    with pytest.raises(DomainError):
        run_portfolio(job_id, client=client, public_job_id=source_job_id)

    db.expire_all()
    assert client.calls == []
    assert not list(db.scalars(select(Usage).where(Usage.job_id == job_id)))
    assert not list(db.scalars(select(AdvisorRun).where(AdvisorRun.job_id == job_id)))
    assert financial_counts(db) == before


def test_rejected_private_output_is_archived_with_action_contract_for_diagnosis(db):
    class UnknownActionClient(FakeClient):
        def parse(self, **kwargs):
            response = super().parse(**kwargs)
            if kwargs["text_format"] is not PublicResearch:
                response.output_parsed.actions[0].account_id = "unknown-account"
            return response

    job_id = prepare_run(db)
    client = UnknownActionClient()
    before = financial_counts(db)

    with pytest.raises(DomainError, match="unknown"):
        run_portfolio(job_id, client=client)

    db.expire_all()
    trace = db.scalar(select(Observation).where(Observation.kind == "ADVISOR_VALIDATION_FAILURE"))
    assert trace is not None
    assert trace.data["job_id"] == job_id
    assert "unknown" in trace.data["error"]
    assert trace.data["result"]["actions"][0]["account_id"] == "unknown-account"
    assert account(db).id in trace.data["allowed_account_ids"]
    assert "CP.TO" in trace.data["allowed_tickers"]
    assert "required_holdings" in trace.data
    assert not list(db.scalars(select(AdvisorRun).where(AdvisorRun.job_id == job_id)))
    assert len(list(db.scalars(select(Usage).where(Usage.job_id == job_id)))) == 2
    assert all(u.actual_usd is not None for u in db.scalars(select(Usage).where(Usage.job_id == job_id)))
    assert financial_counts(db) == before
