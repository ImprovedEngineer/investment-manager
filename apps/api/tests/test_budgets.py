from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
import pytest
from sqlalchemy import select
from app.core import DomainError
from app.models import Usage
from app.services.budgets import (
    budget_totals,
    reserve,
    request_cost,
    billed_cost,
    ensure_capacity,
)
from app.services.common import settings

UTC = timezone.utc


def usage(db, at, actual=None, reserved="0", status="COMPLETED"):
    row = Usage(
        context_hash=str(uuid4()),
        model="gpt-6.1-sol",
        created_at=at,
        status=status,
        actual_usd=None if actual is None else Decimal(actual),
        reserved_usd=Decimal(reserved),
        pricing={},
    )
    db.add(row)
    db.flush()
    return row


@pytest.mark.parametrize(
    "date,days,weekdays,limit",
    [
        (datetime(2026, 11, 5, 17, tzinfo=UTC), 30, 21, "4.76190476"),
        (datetime(2026, 12, 4, 17, tzinfo=UTC), 31, 23, "4.34782608"),
        (datetime(2027, 2, 5, 17, tzinfo=UTC), 28, 20, "5"),
        (datetime(2028, 2, 4, 17, tzinfo=UTC), 29, 21, "4.76190476"),
    ],
)
def test_equal_daily_allowance_counts_weekdays_in_calendar_month(
    db, date, days, weekdays, limit
):
    result = budget_totals(db, date)
    assert result["days_in_month"] == days and result["daily_limit"] == Decimal(limit)
    assert result["weekdays_in_month"] == weekdays
    assert result["daily_limit"] * weekdays <= 100


def test_day_and_month_boundaries_use_new_york_not_utc(db):
    usage(db, datetime(2026, 11, 1, 3, 59, tzinfo=UTC), actual=".5")  # October 31 EDT
    usage(db, datetime(2026, 11, 1, 4, 1, tzinfo=UTC), actual=".2")
    result = budget_totals(
        db, datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
    )  # DST fall back
    assert result["month"] == "2026-11" and result["daily_spent"] == Decimal(".2")
    assert result["spent"] == Decimal(".2")
    assert result["next_daily_reset"] == "2026-11-02T05:00:00+00:00"


def test_unknown_outcomes_remain_reserved_and_a_known_call_releases_its_unused_reservation(
    db,
):
    at = datetime(2026, 11, 5, 17, tzinfo=UTC)
    usage(db, at, actual=".2", reserved="1")
    usage(db, at, reserved=".7", status="UNKNOWN_OUTCOME")
    total = budget_totals(db, at)
    assert total["daily_spent"] == Decimal(".2") and total["daily_reserved"] == Decimal(
        ".7"
    )
    assert total["daily_remaining"] == Decimal("3.86190476")
    assert total["monthly_remaining"] == Decimal("99.1")


def test_daily_budget_blocks_new_reservation_including_unknown_outcome(db, monkeypatch):
    at = datetime(2026, 11, 5, 17, tzinfo=UTC)
    monkeypatch.setattr("app.services.budgets.now", lambda: at)
    usage(db, at, actual="4.3")
    usage(db, at, reserved=".3", status="UNKNOWN_OUTCOME")
    with pytest.raises(DomainError, match="Daily research budget reached"):
        reserve(db, "blocked-today", None, 10000)
    assert not db.scalar(select(Usage).where(Usage.context_hash == "blocked-today"))
    total = ensure_capacity(db, Decimal(".2"), at=datetime(2026, 11, 6, 17, tzinfo=UTC))
    assert total["daily_remaining"] == Decimal("4.76190476")
    assert total["monthly_remaining"] == Decimal("95.4")


def test_monthly_budget_still_blocks_with_daily_allowance_available(db):
    usage(db, datetime(2026, 11, 4, 17, tzinfo=UTC), actual="99.9")
    with pytest.raises(DomainError, match="Monthly research budget reached"):
        ensure_capacity(db, Decimal(".2"), at=datetime(2026, 11, 5, 17, tzinfo=UTC))


def test_long_context_and_cache_write_costs_use_provider_usage_not_byte_estimate(db):
    policy = settings(db)
    assert request_cost(policy, 300000) > request_cost(policy, 200000)
    row = Usage(
        pricing=dict(input_per_million="2", output_per_million="10", web_call=".01")
    )
    assert billed_cost(row, 100000, 1000, 3) == Decimal(".24")
    assert billed_cost(row, 300000, 1000, 0) == Decimal("1.215")
    assert billed_cost(row, 100000, 1000, 0, cache_write_tokens=10000) == Decimal(
        ".215"
    )
    # A conservative long-context reservation does not inflate actual cost for a short response.
    assert billed_cost(row, 100, 200) == Decimal(".0022")


def test_budget_guard_preserves_existing_job_idempotency_before_blocking_new_jobs(
    db, monkeypatch
):
    from app.services.jobs import enqueue
    from app.schemas import JobIn

    at = datetime(2026, 11, 5, 17, tzinfo=UTC)
    monkeypatch.setattr("app.services.budgets.now", lambda: at)
    key = str(uuid4())
    job = enqueue(db, JobIn(idempotency_key=key))
    usage(db, at, actual="4.75")
    assert enqueue(db, JobIn(idempotency_key=key)).id == job.id
    assert enqueue(db, JobIn(idempotency_key=str(uuid4()))).id == job.id
    job.status = "COMPLETED"
    db.flush()
    with pytest.raises(DomainError, match="Daily research budget reached"):
        enqueue(db, JobIn(idempotency_key=str(uuid4())))


@pytest.mark.parametrize(
    "at",
    [datetime(2026, 11, 7, 17, tzinfo=UTC), datetime(2026, 11, 8, 17, tzinfo=UTC)],
)
def test_weekend_research_pauses_until_monday_without_spending_budget(db, at):
    total = budget_totals(db, at)
    assert total["daily_limit"] == total["daily_remaining"] == 0
    assert total["weekday_allowance"] == Decimal("4.76190476")
    assert total["next_research_day"] == "2026-11-09"
    assert total["monthly_remaining"] == 100
    with pytest.raises(DomainError, match="Monday through Friday"):
        ensure_capacity(db, Decimal(".01"), at=at)
    assert not list(db.scalars(select(Usage)))


def test_friday_budget_resets_without_carrying_allowance_into_monday(db):
    friday = datetime(2026, 3, 6, 17, tzinfo=UTC)
    monday = datetime(2026, 3, 9, 17, tzinfo=UTC)
    usage(db, friday, actual=".5")
    friday_total = budget_totals(db, friday)
    monday_total = budget_totals(db, monday)
    assert friday_total["next_research_day"] == "2026-03-09"
    assert monday_total["daily_remaining"] == monday_total["weekday_allowance"]
    assert monday_total["monthly_remaining"] == Decimal("99.5")
    assert monday_total["next_daily_reset"] == "2026-03-10T04:00:00+00:00"


def test_more_web_calls_reserve_the_configured_tool_fees(db):
    policy = settings(db)
    baseline = policy.model_copy(update={"web_search_calls": 3})
    assert policy.web_search_calls == 12
    assert (
        request_cost(policy, 10000, web=True)
        - request_cost(baseline, 10000, web=True)
    ) == Decimal(".09")
    assert request_cost(policy, 10000) == request_cost(baseline, 10000)


def test_existing_saved_settings_keep_budgets_and_gain_research_limit(db):
    from app.models import Setting

    row = db.get(Setting, "application")
    previous = dict(row.value)
    previous.pop("web_search_calls")
    previous.update(monthly_budget="90", per_job_budget="2")
    row.value = previous
    db.flush()
    policy = settings(db)
    assert policy.monthly_budget == 90 and policy.per_job_budget == 2
    assert policy.web_search_calls == 12


def test_job_limit_counts_both_completed_and_unresolved_calls(db, monkeypatch):
    from app.schemas import JobIn
    from app.services.jobs import enqueue

    at = datetime(2026, 11, 5, 17, tzinfo=UTC)
    monkeypatch.setattr("app.services.budgets.now", lambda: at)
    job = enqueue(db, JobIn(idempotency_key=str(uuid4())))
    completed = usage(db, at, actual="2", reserved="3")
    completed.job_id = job.id
    unknown = usage(db, at, reserved="2.5", status="UNKNOWN_OUTCOME")
    unknown.job_id = job.id
    db.flush()
    with pytest.raises(DomainError, match="Per-run research budget reached"):
        ensure_capacity(db, Decimal(".6"), job.id, at=at)


def advisory_pacing(db):
    from app.models import Setting

    row = db.get(Setting, "application")
    row.value = {**row.value, "enforce_daily_budget": False, "per_job_budget": "4"}
    db.flush()


def test_advisory_daily_pacing_allows_testing_beyond_suggested_weekday_allowance(db):
    advisory_pacing(db)
    at = datetime(2026, 11, 5, 17, tzinfo=UTC)
    usage(db, at, actual="7")
    usage(db, at, reserved="2", status="UNKNOWN_OUTCOME")
    total = ensure_capacity(db, Decimal("3"), at=at)
    assert total["daily_budget_enforced"] is False
    assert total["daily_spent"] == 7
    assert total["daily_limit"] == Decimal("4.76190476")
    assert total["monthly_remaining"] == total["daily_remaining"] == 91


def test_advisory_pacing_preserves_monthly_cap_including_unknown_requests(db):
    advisory_pacing(db)
    at = datetime(2026, 11, 5, 17, tzinfo=UTC)
    usage(db, at, actual="96")
    usage(db, at, reserved="3", status="UNKNOWN_OUTCOME")
    assert ensure_capacity(db, Decimal("1"), at=at)["monthly_remaining"] == 1
    with pytest.raises(DomainError, match="Monthly research budget reached"):
        ensure_capacity(db, Decimal("1.01"), at=at)


def test_advisory_pacing_preserves_per_job_cap_for_multi_stage_requests(db, monkeypatch):
    from app.schemas import JobIn
    from app.services.jobs import enqueue

    advisory_pacing(db)
    at = datetime(2026, 11, 5, 17, tzinfo=UTC)
    monkeypatch.setattr("app.services.budgets.now", lambda: at)
    job = enqueue(db, JobIn(idempotency_key=str(uuid4())))
    first = usage(db, at, actual="1.2")
    first.job_id = job.id
    unresolved = usage(db, at, reserved="2.5", status="UNKNOWN_OUTCOME")
    unresolved.job_id = job.id
    db.flush()
    assert ensure_capacity(db, Decimal(".3"), job.id, at=at)
    with pytest.raises(DomainError, match="Per-run research budget reached"):
        ensure_capacity(db, Decimal(".31"), job.id, at=at)


def test_advisory_pacing_still_pauses_paid_requests_on_weekends(db):
    advisory_pacing(db)
    at = datetime(2026, 11, 7, 17, tzinfo=UTC)
    result = budget_totals(db, at)
    assert result["daily_remaining"] == 0
    assert result["monthly_remaining"] == 100
    with pytest.raises(DomainError, match="Monday through Friday"):
        ensure_capacity(db, Decimal(".01"), at=at)
