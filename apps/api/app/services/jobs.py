from zoneinfo import ZoneInfo
from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from ..models import Job, Setting
from ..core import now, DomainError
from .common import settings, symbol_name, audit
from .budgets import ensure_capacity, request_cost


def enqueue(db, data):
    if data.kind == "RESEARCH_SECURITY" and not data.symbol:
        raise DomainError("Security required for research")
    symbol = symbol_name(data.symbol) if data.symbol else None
    # Portfolio-wide jobs share a single resource, preventing concurrent batch research/refresh duplication.
    resource = "security:" + symbol if symbol else "portfolio"
    existing = db.scalar(select(Job).where(Job.idempotency_key == data.idempotency_key))
    if existing:
        if (
            existing.kind != data.kind
            or existing.params.get("symbol") != symbol
            or existing.params.get("account_id") != data.account_id
        ):
            raise DomainError("Job idempotency key has different parameters")
        return existing
    active = db.scalar(
        select(Job).where(
            Job.resource == resource, Job.status.in_(["QUEUED", "RUNNING"])
        )
    )
    if active:
        return active
    policy = settings(db)
    if data.kind in ("ADVISOR_RUN", "RESEARCH_SECURITY") or (
        data.kind in ("DAILY_ANALYSIS", "WEEKLY_ANALYSIS") and policy.automatic_ai
    ):
        ensure_capacity(db, request_cost(policy, 0, web=True) + request_cost(policy, 0))
    statement = (
        insert(Job)
        .values(
            kind=data.kind,
            resource=resource,
            idempotency_key=data.idempotency_key,
            params={
                "account_id": data.account_id,
                "symbol": symbol,
                "ai_requested": data.kind in ("ADVISOR_RUN", "RESEARCH_SECURITY") or (
                    data.kind in ("DAILY_ANALYSIS", "WEEKLY_ANALYSIS") and policy.automatic_ai
                ),
                "catch_up_session": (
                    str(data.catch_up_session) if data.catch_up_session else None
                ),
            },
        )
        .on_conflict_do_nothing()
        .returning(Job.id)
    )
    identifier = db.scalar(statement)
    result = (
        db.get(Job, identifier)
        if identifier
        else db.scalar(
            select(Job).where(
                Job.resource == resource, Job.status.in_(["QUEUED", "RUNNING"])
            )
        )
    )
    audit(db, "job.queued", result.id, kind=data.kind)
    return result


def schedule_status(db):
    policy = settings(db)
    local = now().astimezone(ZoneInfo("America/New_York"))
    latest = local.date()
    if (local.hour, local.minute) < (policy.post_market_hour, policy.post_market_minute):
        latest -= timedelta(days=1)
    days = [latest - timedelta(days=i) for i in reversed(range(10))]
    keys = {
        j.idempotency_key
        for j in db.scalars(select(Job).where(Job.idempotency_key.like("daily:%")))
    }
    missed = [day.isoformat() for day in days if day.weekday() < 5 and f"daily:{day}" not in keys]
    return dict(
        timezone="America/New_York",
        hour=policy.post_market_hour,
        minute=policy.post_market_minute,
        enabled=policy.daily_enabled,
        automatic_ai=policy.automatic_ai,
        weekdays_only=True,
        missed_sessions=missed,
        note="One run Monday–Friday, including exchange holidays, while Docker and this computer are operating. Closed exchanges use their last completed session; crypto still uses completed UTC days. Catch-up uses current evidence and never backdates research.",
    )


def schedule_tick(db):
    from ..schemas import JobIn

    policy = settings(db)
    local = now().astimezone(ZoneInfo("America/New_York"))
    if (
        policy.daily_enabled
        and local.weekday() < 5
        and (local.hour, local.minute)
        >= (policy.post_market_hour, policy.post_market_minute)
    ):
        try:
            enqueue(
                db, JobIn(kind="DAILY_ANALYSIS", idempotency_key=f"daily:{local.date()}")
            )
        except DomainError as exc:
            # An exhausted budget must not prevent the worker heartbeat or flood
            # logs every two seconds. A deliberate budget change can unblock it.
            worker = db.get(Setting, "worker")
            previous = worker.value
            if previous.get("schedule_skip_date") != str(local.date()):
                audit(db, "schedule.budget_skipped", reason=str(exc), date=str(local.date()))
            worker.value = dict(heartbeat=now().isoformat(), schedule_skip_date=str(local.date()), reason=str(exc))
            return
    db.get(Setting, "worker").value = {"heartbeat": now().isoformat()}
