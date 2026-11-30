"""Controlled fixture data, usable only in the isolated test database."""

from datetime import timedelta
from decimal import Decimal
from sqlalchemy import select
from .core import now, config, digest, jsonable
from .models import *
from .schemas import BaselineIn, ActionOutput
from .services.common import initialize, security, account, strategy
from .services.portfolio import set_baseline
from .services.market import completed_session
from .services.risk import validate


def seed(db):
    if (
        not config().allow_test_fixtures
        or "/stock_advisor_test" not in config().database_url
    ):
        raise RuntimeError("Fixtures require isolated test database")
    initialize(db)
    if db.scalar(select(Recommendation.id)):
        return
    acct = account(db)
    if not db.scalar(select(Baseline.id)):
        set_baseline(
            db,
            BaselineIn(
                cash="10000",
                as_of=now() - timedelta(days=3),
                source="CONTROLLED TEST OPENING",
                history_complete=True,
            ),
        )
    sec = security(db, "CP.TO", create=True)
    sec.name = "Controlled Canadian Pacific"
    sec.kind = "EQUITY"
    sec.verified = True
    sec.sector = "Industrials"
    sec.watch = True
    sec.refreshed_at = now()
    session = completed_session()
    benchmark = security(db, "XIU.TO")
    benchmark.verified = True
    benchmark.kind = benchmark.asset_class = "ETF"
    db.add(
        Bar(
            security_id=sec.id,
            session=session,
            open=100,
            high=102,
            low=99,
            close=100,
            adjusted_close=100,
            volume=1000000,
            source="CONTROLLED TEST FIXTURE",
        )
    )
    db.add(
        ScreenResult(
            security_id=sec.id,
            status="QUALIFIED_SETUP",
            score=1,
            data=dict(
                session=session.isoformat(),
                order=dict(entry=100, stop=90, target=120, atr=2),
                indicators=dict(value20=100000000, regime="RISK-ON", percentile=0),
                market_context=dict(
                    benchmark=benchmark.symbol, currency=benchmark.currency,
                    calendar=benchmark.exchange, regime="RISK-ON",
                    through=session.isoformat(), expected_session=session.isoformat(),
                    source="CONTROLLED TEST FIXTURE", source_url="https://example.com/benchmark",
                    retrieved_at=now().isoformat(), missing=[],
                ),
            ),
        )
    )
    db.add(
        EvidenceCheck(
            security_id=sec.id,
            session=session,
            independent_close=100,
            source_url="https://example.com/fixture",
            news_reviewed=True,
            next_event=session + timedelta(days=45),
            spread_pct=Decimal(".1"),
            note="CONTROLLED TEST EVIDENCE",
        )
    )
    db.add(
        Reconciliation(
            account_id=acct.id,
            as_of=now(),
            reported_cash=10000,
            reported_equity=10000,
            positions_match=True,
            orders_verified=True,
            note="CONTROLLED TEST VERIFICATION",
        )
    )
    db.flush()
    proposal = ActionOutput(
        account_id=acct.id,
        ticker=sec.symbol,
        action="BUY",
        strategy="ACTIVE",
        priority="NORMAL",
        setup="BREAKOUT",
        thesis="Controlled entry for approval and actual-fill testing.",
        supporting_evidence=[
            dict(
                text="Controlled close",
                source_url="https://example.com/fixture",
                inference=False,
            )
        ],
        counterarguments=["Controlled counterargument"],
        risks=["Gap risk"],
        entry_conditions="Confirmed breakout; do not chase.",
        invalidation="Below the recorded stop.",
        profit_management="Review at 2R; no guaranteed return.",
        holding_period="Weeks",
        proposed_quantity="1",
        missing_information=[],
        evidence_quality="HIGH",
        research_status="COMPLETE",
    ).model_dump(mode="json")
    report = ResearchReport(
        security_id=sec.id,
        context_hash=digest(["fixture", now()]),
        context={},
        result=proposal,
        model="CONTROLLED TEST FIXTURE",
        response_id="no-api-call",
    )
    db.add(report)
    db.flush()
    db.add(
        Recommendation(
            report_id=report.id,
            account_id=acct.id,
            strategy_id=strategy(db).id,
            security_id=sec.id,
            action="BUY",
            status="PENDING_REVIEW",
            expires_at=now() + timedelta(hours=2),
            proposal=proposal,
            validation=jsonable(validate(db, sec, "BUY", proposal, account_id=acct.id)),
        )
    )
