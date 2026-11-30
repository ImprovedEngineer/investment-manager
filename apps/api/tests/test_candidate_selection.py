"""Discovery must spend its candidate slots on distinct, currently valid setups."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import app.services.research as research
from app.models import ScreenResult
from app.services.common import security


SESSION = date(2026, 11, 10)
STAMP = datetime(2026, 11, 10, 22, tzinfo=timezone.utc)


def result(db, symbol, *, age=0, status="QUALIFIED_SETUP", score=".5", session=SESSION):
    sec = security(db, symbol, create=True)
    row = ScreenResult(
        security_id=sec.id,
        created_at=STAMP - timedelta(minutes=age),
        status=status,
        score=Decimal(score),
        data={
            "session": session.isoformat(),
            "order": dict(entry=100, stop=90, target=120, atr=2),
        },
    )
    db.add(row)
    db.flush()
    return row


def test_duplicate_historical_qualifiers_do_not_consume_candidate_slots(db, monkeypatch):
    monkeypatch.setattr(research, "completed_session", lambda sec=None: SESSION)
    latest = result(db, "MSFT", score=".9")
    for age in range(1, 9):
        result(db, "MSFT", age=age, score=".9")
    other = result(db, "AMZN", age=10, score=".8")

    selected = research.current_candidates(db, 2)

    assert [row.id for row in selected] == [latest.id, other.id]
    assert len({row.security_id for row in selected}) == 2


def test_newest_rejection_and_stale_session_disqualify_old_passes(db, monkeypatch):
    monkeypatch.setattr(research, "completed_session", lambda sec=None: SESSION)
    result(db, "MSFT", age=20, score=".99")
    result(db, "MSFT", status="REJECTED", score=".99")
    result(db, "NVDA", age=10, score=".98", session=SESSION - timedelta(days=1))
    current = result(db, "AMZN", age=5, score=".6")

    selected = research.current_candidates(db, 6)

    assert [row.id for row in selected] == [current.id]


def test_candidate_limit_applies_after_relative_strength_ranking(db, monkeypatch):
    monkeypatch.setattr(research, "completed_session", lambda sec=None: SESSION)
    result(db, "MSFT", score=".1")
    strongest = result(db, "AMZN", age=30, score=".9")

    selected = research.current_candidates(db, 1)

    assert [row.id for row in selected] == [strongest.id]


def test_mandatory_held_or_watch_instruments_leave_room_for_new_candidates(db, monkeypatch):
    monkeypatch.setattr(research, "completed_session", lambda sec=None: SESSION)
    result(db, "MSFT", score=".9")
    new = result(db, "AMZN", score=".8")
    assert [r.id for r in research.current_candidates(db, 1, exclude={"MSFT"})] == [new.id]
