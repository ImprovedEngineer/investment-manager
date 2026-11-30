from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select

from app.core import now
from app.models import AdvisorRun, Job, Recommendation
from app.routes.advisor import runs, run_detail
from app.services.common import strategy
from app.test_fixtures import seed


def test_run_list_retains_reference_links_and_session_validity_without_private_context(db):
    seed(db)
    job=Job(kind="ADVISOR_RUN",resource="test:"+str(uuid4()),idempotency_key=str(uuid4()),params={})
    db.add(job)
    db.flush()
    identifier="s_1234567890abcdef"
    run=AdvisorRun(job_id=job.id,strategy_id=strategy(db).id,context_hash=str(uuid4()),
        model="FIXTURE",reasoning_effort="high",response_id="no-paid-call",
        context=dict(private_account_note="private context stays off list",source_registry=[
            dict(source_id=identifier,source_url="https://issuer.example/primary"),
            dict(source_id="s_1111111111111111",source_url="https://issuer.example/unused")]),
        result=dict(market_assessment=f"A sourced event [{identifier}]",actions=[]))
    db.add(run)
    db.flush()
    rec=db.scalar(select(Recommendation))
    rec.run_id=run.id
    rec.expires_at=now()+timedelta(days=1)
    db.flush()
    item=runs(db)[0]
    assert "context" not in item and "private_account_note" not in str(item)
    assert item["sources"]==[dict(source_id=identifier,source_url="https://issuer.example/primary")]
    assert item["validity"]["by_account"][rec.account_id]==rec.expires_at.isoformat()
    assert item["validity"]["strategy_current"] is True
    detail=run_detail(run.id,db)
    assert detail["sources"]==item["sources"] and detail["context"]["private_account_note"]
