from decimal import Decimal
import json
import re
from pydantic import Field, HttpUrl
from sqlalchemy import select
from ..core import DomainError, config, jsonable
from ..models import *
from ..schemas import *
from ..services.common import (
    account,
    security,
    strategy,
    audit,
)
from ..services import portfolio as accounting
from ..services import market, recommendations, jobs
from ..providers import YahooProvider, retry, public_https


from fastapi import APIRouter
from ..http import DB, Auth, serialize

router = APIRouter()


@router.get("/securities", dependencies=[Auth])
def securities(db: DB, q: str = ""):
    stmt = select(Security).order_by(Security.symbol)
    if q:
        stmt = stmt.where(
            Security.symbol.ilike("%" + q[:30] + "%")
            | Security.name.ilike("%" + q[:60] + "%")
        )
    return [serialize(s) for s in db.scalars(stmt.limit(300))]


@router.get("/securities/search", dependencies=[Auth])
def search_securities(q: str):
    if not 1 <= len(q) <= 60:
        raise DomainError("Search query must contain 1–60 characters")
    quotes = retry(lambda: YahooProvider().search(q))
    return [
        {
            "symbol": s.get("symbol"),
            "name": s.get("longname") or s.get("shortname"),
            "exchange": s.get("exchange"),
        }
        for s in quotes
        if s.get("quoteType") in ("EQUITY", "ETF", "CRYPTOCURRENCY")
    ]


class SecurityIn(Input):
    symbol: str


@router.post("/securities", dependencies=[Auth])
def add_security(data: SecurityIn, db: DB):
    sec = security(db, data.symbol, create=True)
    sec.watch = True
    audit(db, "security.added", sec.id, symbol=sec.symbol)
    return serialize(sec)


class SourcesIn(Input):
    issuer_feed: HttpUrl | None = None
    cik: str | None = Field(default=None, pattern=r"^\d{1,10}$")


@router.post("/securities/{symbol}/sources", dependencies=[Auth])
def sources(symbol: str, data: SourcesIn, db: DB):
    sec = security(db, symbol)
    if data.issuer_feed:
        public_https(str(data.issuer_feed))
    sec.metadata_json = {
        **sec.metadata_json,
        "issuer_feed": str(data.issuer_feed) if data.issuer_feed else None,
        "cik": data.cik,
    }
    sec.refreshed_at = (
        None  # An explicit source change invalidates the cached collection window.
    )
    audit(db, "security.sources", sec.id)
    return serialize(sec)


@router.get("/research/{symbol}", dependencies=[Auth])
def get_research(symbol: str, db: DB):
    sec = security(db, symbol)
    frame = market.frame_for(db, sec)
    benchmark = market.frame_for(
        db, security(db, market.benchmark_symbol(sec), create=True)
    )
    return jsonable(
        {
            "security": serialize(sec),
            "indicators": market.indicators(frame, benchmark),
            "bars": [
                {
                    "date": stamp.date(),
                    "close": float(row.Close),
                    "volume": float(row.Volume),
                }
                for stamp, row in frame.iloc[-300:].iterrows()
            ],
            "stale": frame.empty
            or frame.index[-1].date() != market.completed_session(sec=sec),
            "observations": [
                serialize(o)
                for o in db.scalars(
                    select(Observation)
                    .where(Observation.security_id == sec.id)
                    .order_by(Observation.retrieved_at.desc())
                    .limit(30)
                )
            ],
            "reports": [
                serialize(r)
                for r in db.scalars(
                    select(ResearchReport)
                    .where(ResearchReport.security_id == sec.id)
                    .order_by(ResearchReport.created_at.desc())
                    .limit(20)
                )
            ],
            "checks": [
                serialize(c)
                for c in db.scalars(
                    select(EvidenceCheck)
                    .where(EvidenceCheck.security_id == sec.id)
                    .order_by(EvidenceCheck.created_at.desc())
                    .limit(5)
                )
            ],
        }
    )


@router.get("/screen", dependencies=[Auth])
def screen_results(db: DB):
    latest = {}
    symbols = {s.id: s.symbol for s in db.scalars(select(Security))}
    for row in db.scalars(
        select(ScreenResult).order_by(ScreenResult.created_at.desc()).limit(2000)
    ):
        if row.security_id not in latest:
            latest[row.security_id] = {
                **serialize(row),
                "symbol": symbols[row.security_id],
            }
    return list(latest.values())


@router.post("/evidence-checks", dependencies=[Auth])
def evidence_check(data: CheckIn, db: DB):
    sec = security(db, data.symbol)
    values = data.model_dump(exclude={"symbol", "source_url"})
    row = EvidenceCheck(security_id=sec.id, source_url=str(data.source_url), **values)
    db.add(row)
    db.flush()
    audit(db, "evidence.user_checked", row.id)
    return serialize(row)


@router.get("/recommendations", dependencies=[Auth])
def list_recommendations(db: DB):
    list(db.scalars(select(Account).order_by(Account.id).with_for_update()))
    recommendations.expire(db)
    symbols = {s.id: s.symbol for s in db.scalars(select(Security))}
    result = []
    for row in db.scalars(
        select(Recommendation).order_by(Recommendation.created_at.desc()).limit(300)
    ):
        report = db.get(ResearchReport, row.report_id)
        intent = db.scalar(
            select(OrderIntent).where(OrderIntent.recommendation_id == row.id)
        )
        filled = sum(
            (
                l.quantity
                for l in db.scalars(
                    select(Ledger)
                    .join(Fill)
                    .where(
                        Fill.recommendation_id == row.id,
                        Ledger.id.not_in(select(Correction.ledger_id)),
                    )
                )
            ),
            Decimal(0),
        )
        result.append(
            {
                **serialize(row),
                "symbol": symbols[row.security_id],
                "remaining_quantity": (
                    str(max(Decimal(0), intent.quantity - filled)) if intent else None
                ),
                "research": serialize(report),
                "decisions": [
                    serialize(d)
                    for d in db.scalars(
                        select(Decision)
                        .where(Decision.recommendation_id == row.id)
                        .order_by(Decision.created_at)
                    )
                ],
            }
        )
    return result


@router.post("/recommendations/{identifier}/decision", dependencies=[Auth])
def decide(identifier: str, data: DecisionIn, db: DB):
    return serialize(recommendations.decide(db, identifier, data))


@router.post("/recommendations/{identifier}/validate", dependencies=[Auth])
def revalidate(identifier: str, db: DB):
    list(db.scalars(select(Account).order_by(Account.id).with_for_update()))
    recommendations.expire(db)
    row = db.get(Recommendation, identifier)
    if not row:
        raise DomainError("Recommendation not found")
    return serialize(recommendations.revalidate(db, row))


@router.post("/recommendations/revalidate", dependencies=[Auth])
def revalidate_pending(db: DB):
    return [serialize(row) for row in recommendations.revalidate_pending(db)]


@router.get("/runs", dependencies=[Auth])
def runs(db: DB):
    current_strategy = strategy(db).id
    return [
        run_summary(db, r, current_strategy)
        for r in db.scalars(
            select(AdvisorRun).order_by(AdvisorRun.created_at.desc()).limit(30)
        )
    ]


def run_summary(db, row, current_strategy):
    # Send only referenced public source identities, not the full private
    # research context on every poll of the review list.
    data = {column.name: getattr(row, column.name) for column in row.__table__.columns if column.name != "context"}
    referenced = set(re.findall(r"\bs_[0-9a-f]{16}\b", json.dumps(row.result)))
    data["sources"] = [dict(source_id=source["source_id"], source_url=source["source_url"])
        for source in row.context.get("source_registry", []) if source.get("source_id") in referenced]
    by_account = {}
    for account_id, expiry in db.execute(select(Recommendation.account_id, Recommendation.expires_at).where(Recommendation.run_id == row.id)):
        by_account[account_id] = min(expiry, by_account.get(account_id, expiry))
    data["validity"] = dict(by_account=by_account, strategy_current=row.strategy_id == current_strategy)
    return jsonable(data)


@router.get("/runs/{identifier}", dependencies=[Auth])
def run_detail(identifier: str, db: DB):
    row = db.get(AdvisorRun, identifier)
    if not row:
        raise DomainError("Run not found")
    return {**serialize(row), **{k: v for k, v in run_summary(db, row, strategy(db).id).items() if k in ("sources", "validity")}}


@router.post("/runs", dependencies=[Auth])
def run_advisor(data: JobIn, db: DB):
    if data.account_id:
        account(db, account_id=data.account_id)
    if not config().openai_api_key:
        raise DomainError(
            "Set OPENAI_API_KEY in .env and restart API/worker before running the advisor."
        )
    data.kind = "ADVISOR_RUN"
    return serialize(jobs.enqueue(db, data))


class WatchIn(Input):
    symbol: str
    watch: bool = True


@router.post("/watchlist", dependencies=[Auth])
def set_watch(data: WatchIn, db: DB):
    sec = security(db, data.symbol, create=True)
    sec.watch = data.watch
    audit(db, "watchlist.updated", sec.id, watch=sec.watch)
    return serialize(sec)


@router.get("/watchlist", dependencies=[Auth])
def watchlist(db: DB):
    rows = []
    for sec in db.scalars(
        select(Security).where(Security.watch.is_(True)).order_by(Security.symbol)
    ):
        result = db.scalar(
            select(ScreenResult)
            .where(ScreenResult.security_id == sec.id)
            .order_by(ScreenResult.created_at.desc())
            .limit(1)
        )
        rows.append(
            {
                **serialize(sec),
                "reference": jsonable(accounting.reference(db, sec)),
                "setup": serialize(result) if result else None,
            }
        )
    return rows
