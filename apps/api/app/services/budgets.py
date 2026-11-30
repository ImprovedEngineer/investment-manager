"""Weekday API allowances and conservative reservations, in USD."""

from calendar import monthrange
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from zoneinfo import ZoneInfo
from sqlalchemy import select
from ..core import DomainError, now
from ..models import Usage
from .common import settings

BUDGET_TIMEZONE = ZoneInfo("America/New_York")
LONG_CONTEXT_TOKENS = 272000
SEARCH_INPUT_ALLOWANCE = 180000


def request_cost(policy, input_bound, web=False):
    tokens = input_bound + (SEARCH_INPUT_ALLOWANCE if web else 0)
    long_context = tokens > LONG_CONTEXT_TOKENS
    # Reserve full uncached input plus possible cache-write premium.
    return (
        Decimal(tokens)
        * policy.input_per_million
        * Decimal("1.25")
        * (2 if long_context else 1)
        + Decimal(policy.max_output_tokens)
        * policy.output_per_million
        * (Decimal("1.5") if long_context else 1)
    ) / 1000000 + (Decimal(".01") * policy.web_search_calls if web else 0)


def billed_cost(usage, input_tokens, output_tokens, tool_calls=0, cache_write_tokens=0):
    pricing = usage.pricing
    long_context = input_tokens > int(
        pricing.get("long_context_threshold", LONG_CONTEXT_TOKENS)
    )
    input_rate = Decimal(pricing["input_per_million"]) * (2 if long_context else 1)
    output_rate = Decimal(pricing["output_per_million"]) * (
        Decimal("1.5") if long_context else 1
    )
    return (
        Decimal(input_tokens) * input_rate
        + Decimal(cache_write_tokens) * input_rate * Decimal(".25")
        + Decimal(output_tokens) * output_rate
    ) / 1000000 + Decimal(tool_calls) * Decimal(pricing.get("web_call", ".01"))


def budget_totals(db, at=None):
    stamp = (at or now()).astimezone(BUDGET_TIMEZONE)
    days = monthrange(stamp.year, stamp.month)[1]
    weekdays = sum(
        datetime(stamp.year, stamp.month, day).weekday() < 5
        for day in range(1, days + 1)
    )
    start = datetime(stamp.year, stamp.month, 1, tzinfo=BUDGET_TIMEZONE)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    day_start = stamp.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    rows = list(
        db.scalars(
            select(Usage).where(
                Usage.created_at >= start.astimezone(timezone.utc),
                Usage.created_at < end.astimezone(timezone.utc),
            )
        )
    )
    today = [
        u
        for u in rows
        if day_start <= u.created_at.astimezone(BUDGET_TIMEZONE) < day_end
    ]

    def total(items):
        return (
            sum((u.actual_usd or Decimal(0) for u in items), Decimal(0)),
            sum((u.reserved_usd for u in items if u.actual_usd is None), Decimal(0)),
        )

    spent, reserved = total(rows)
    daily_spent, daily_reserved = total(today)
    policy = settings(db)
    weekday_allowance = (policy.monthly_budget / weekdays).quantize(
        Decimal(".00000001"), rounding=ROUND_DOWN
    )
    is_research_day = stamp.weekday() < 5
    daily = weekday_allowance if is_research_day else Decimal(0)
    monthly_remaining = max(Decimal(0), policy.monthly_budget - spent - reserved)
    next_budget_day = day_end
    while next_budget_day.weekday() >= 5:
        next_budget_day += timedelta(days=1)
    return dict(
        spent=spent,
        reserved=reserved,
        month=stamp.strftime("%Y-%m"),
        requests=len(rows),
        date=stamp.date().isoformat(),
        timezone=str(BUDGET_TIMEZONE),
        days_in_month=days,
        weekdays_in_month=weekdays,
        budget_days="MONDAY_TO_FRIDAY",
        is_research_day=is_research_day,
        weekday_allowance=weekday_allowance,
        monthly_limit=policy.monthly_budget,
        monthly_remaining=monthly_remaining,
        daily_budget_enforced=policy.enforce_daily_budget,
        daily_limit=daily,
        daily_spent=daily_spent,
        daily_reserved=daily_reserved,
        daily_remaining=(max(Decimal(0), daily - daily_spent - daily_reserved)
                         if policy.enforce_daily_budget else monthly_remaining)
                        if is_research_day else Decimal(0),
        next_daily_reset=day_end.astimezone(timezone.utc).isoformat(),
        next_research_day=next_budget_day.date().isoformat(),
        per_run_limit=policy.per_job_budget,
    )


def ensure_capacity(db, amount, job_id=None, at=None):
    policy = settings(db, lock=True)
    total = budget_totals(db, at)
    committed = (
        sum(
            (
                u.actual_usd if u.actual_usd is not None else u.reserved_usd
                for u in db.scalars(select(Usage).where(Usage.job_id == job_id))
            ),
            Decimal(0),
        )
        if job_id
        else Decimal(0)
    )
    if amount + committed > policy.per_job_budget:
        raise DomainError(
            "Per-run research budget reached. Review the budget in Settings."
        )
    if amount > total["monthly_remaining"]:
        raise DomainError(
            "Monthly research budget reached. Review the budget in Settings."
        )
    if amount > total["daily_remaining"]:
        if not total["is_research_day"]:
            raise DomainError(
                f"Paid research runs Monday through Friday. Next research day: {total['next_research_day']} America/New_York."
            )
        raise DomainError(
            f"Daily research budget reached: US${total['daily_remaining']:.2f} remains from US${total['daily_limit']:.2f} today. Resets at midnight America/New_York."
        )
    return total


def reserve(db, context_hash, job_id, input_bound, web=False):
    policy = settings(db, lock=True)
    if db.scalar(select(Usage.id).where(Usage.context_hash == context_hash)):
        raise DomainError(
            "This request has a billed or unknown outcome. Review usage; it will not be replayed automatically."
        )
    amount = request_cost(policy, input_bound, web)
    ensure_capacity(db, amount, job_id)
    usage = Usage(
        context_hash=context_hash,
        job_id=job_id,
        model=policy.model,
        reserved_usd=amount,
        pricing=dict(
            input_per_million=str(policy.input_per_million),
            output_per_million=str(policy.output_per_million),
            web_call=".01",
            web_call_limit=policy.web_search_calls if web else 0,
            long_context_threshold=LONG_CONTEXT_TOKENS,
            cache_write_multiplier="1.25",
        ),
    )
    db.add(usage)
    db.flush()
    return usage
