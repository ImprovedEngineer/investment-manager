from datetime import datetime, timedelta
from sqlalchemy import select
from ..core import DomainError, config, now, jsonable
from ..models import *
from ..schemas import *
from ..services.common import (
    settings,
    strategy,
    audit,
    save_policy,
)
from ..services import market, jobs
from ..services.budgets import budget_totals
from ..services.feeds import feed_health
from ..services.backtest import report_validation


from fastapi import APIRouter
from fastapi.responses import FileResponse
from pathlib import Path
import json
import re
from ..http import DB, Auth, serialize

router = APIRouter()
REPORT_ROOT = Path("/data/backtests")


@router.get("/backtests", dependencies=[Auth])
def backtests():
    root = REPORT_ROOT.resolve()
    if not root.exists():
        return []
    results = []
    for folder in sorted(root.iterdir(), reverse=True):
        if not re.fullmatch(
            r"[A-Za-z0-9_-]{1,80}", folder.name
        ) or not folder.resolve().is_relative_to(root.resolve()):
            continue
        metadata = folder / "results.json"
        if not metadata.is_file() or not (folder / "report.html").is_file():
            continue
        try:
            report = json.loads(metadata.read_text(encoding="utf-8"))
            results.append(
                dict(
                    id=folder.name,
                    created_at=report["created_at"],
                    period=report["period"],
                    universe_size=len(report["universe"]),
                    scenarios={
                        name: data["metrics"]
                        for name, data in report["scenarios"].items()
                    },
                    validation=report_validation(report),
                )
            )
        except (ValueError, KeyError, OSError):
            continue
    return results


@router.get("/backtests/{identifier}/report", dependencies=[Auth])
def backtest_report(identifier: str):
    root = REPORT_ROOT.resolve()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", identifier):
        raise DomainError("Invalid report identifier")
    path = (root / identifier / "report.html").resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise DomainError("Report not found")
    return FileResponse(
        path,
        media_type="text/html",
        headers={
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'self'",
            "Cache-Control": "no-store",
        },
    )


@router.get("/jobs", dependencies=[Auth])
def get_jobs(db: DB):
    return [
        {
            **serialize(j),
            "logs": [
                serialize(l)
                for l in db.scalars(
                    select(JobLog)
                    .where(JobLog.job_id == j.id)
                    .order_by(JobLog.created_at)
                )
            ],
        }
        for j in db.scalars(select(Job).order_by(Job.created_at.desc()).limit(100))
    ]


@router.post("/jobs", dependencies=[Auth])
def create_job(data: JobIn, db: DB):
    if data.catch_up_session:
        data.idempotency_key = f"daily:{data.catch_up_session}"
        if (
            data.kind != "DAILY_ANALYSIS"
            or data.catch_up_session > market.completed_session()
        ):
            raise DomainError("Catch-up must reference a completed daily session")
    return serialize(jobs.enqueue(db, data))


@router.post("/jobs/{identifier}/cancel", dependencies=[Auth])
def cancel_job(identifier: str, db: DB):
    row = db.scalar(select(Job).where(Job.id == identifier).with_for_update())
    if not row or row.status != "QUEUED":
        raise DomainError("Only queued jobs can be safely cancelled")
    row.status = "CANCELLED"
    row.completed_at = now()
    audit(db, "job.cancelled", row.id)
    return serialize(row)


@router.get("/settings", dependencies=[Auth])
def get_settings(db: DB):
    policy = settings(db)
    defaults = config()
    return {
        "settings": policy.model_dump(mode="json"),
        "settings_source": "SAVED_DATABASE_SETTINGS",
        "environment_budget_defaults": {
            "monthly_budget": str(defaults.openai_monthly_budget_usd),
            "per_job_budget": str(defaults.openai_per_job_budget_usd),
        },
        "budget_defaults_differ": (
            policy.monthly_budget != defaults.openai_monthly_budget_usd
            or policy.per_job_budget != defaults.openai_per_job_budget_usd
        ),
        "openai_configured": bool(config().openai_api_key),
        "strategy_id": strategy(db).id,
        "versions": [
            serialize(v)
            for v in db.scalars(
                select(StrategyVersion)
                .order_by(StrategyVersion.created_at.desc())
                .limit(20)
            )
        ],
    }


@router.post("/settings", dependencies=[Auth])
def save_settings(data: SettingsIn, db: DB):
    return serialize(save_policy(db, data))


@router.get("/activity", dependencies=[Auth])
def activity(db: DB):
    return {
        "events": [
            serialize(a)
            for a in db.scalars(
                select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(500)
            )
        ],
        "issues": [
            serialize(i) for i in db.scalars(select(Issue).order_by(Issue.created_at))
        ],
        "reconciliations": [
            serialize(r)
            for r in db.scalars(
                select(Reconciliation).order_by(Reconciliation.as_of.desc()).limit(30)
            )
        ],
    }


@router.get("/system", dependencies=[Auth])
def system(db: DB):
    totals = budget_totals(db)
    heartbeat = db.get(Setting, "worker").value
    return jsonable(
        {
            "health": "ok",
            "worker": heartbeat,
            "worker_online": bool(
                heartbeat.get("heartbeat")
                and datetime.fromisoformat(heartbeat["heartbeat"])
                > now() - timedelta(minutes=4)
            ),
            "usage": totals,
            "source_health": feed_health(db),
            "budget": settings(db).monthly_budget,
            "openai_configured": bool(config().openai_api_key),
            "schedule": jobs.schedule_status(db),
            "last_market_refresh": db.scalar(
                select(Security.refreshed_at)
                .where(Security.refreshed_at.is_not(None))
                .order_by(Security.refreshed_at.desc())
                .limit(1)
            ),
            "usage_history": [
                serialize(u)
                for u in db.scalars(
                    select(Usage).order_by(Usage.created_at.desc()).limit(100)
                )
            ],
            "latest_research": (
                serialize(r)
                if (
                    r := db.scalar(
                        select(ResearchReport)
                        .order_by(ResearchReport.created_at.desc())
                        .limit(1)
                    )
                )
                else None
            ),
        }
    )
