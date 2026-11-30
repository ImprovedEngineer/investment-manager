"""Single worker with a database leader lock and durable, non-replayed jobs."""

import logging
import time
import threading
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from ..db import Session, engine
from ..core import now, DomainError, jsonable
from ..models import Job, JobLog, Security, Snapshot, Bar, Setting, Account
from ..services.common import settings, security
from ..services.jobs import schedule_tick
from ..services.market import refresh, refresh_fx, refresh_quotes, screen, completed_session
from ..services.sources import DiscoveryCycle
from ..services.portfolio import portfolio
from ..services.research import run_portfolio
from ..services.recommendations import expire

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def progress(identifier, message):
    with Session.begin() as db:
        db.get(Job, identifier).progress = message
        db.get(Setting, "worker").value = {
            "heartbeat": now().isoformat(),
            "job_id": identifier,
        }
        db.add(JobLog(job_id=identifier, message=message))


def heartbeat(stop, identifier):
    while not stop.wait(15):
        try:
            with Session.begin() as db:
                db.get(Setting, "worker").value = {
                    "heartbeat": now().isoformat(),
                    "job_id": identifier,
                }
        except Exception:
            logging.exception("Heartbeat failed")


def revalue(db):
    import exchange_calendars as xc
    import pandas as pd
    from datetime import datetime, time as daytime, timezone, timedelta

    for acct in db.scalars(select(Account)):
        crypto = acct.strategy_profile == "CRYPTO"
        calendar = "XTSE" if acct.currency == "CAD" else "XNYS"
        benchmark_security = security(db, "VFV.TO" if acct.currency == "CAD" else "SPY", create=True)
        session = now().date() - timedelta(days=1) if crypto else completed_session(sec=benchmark_security)
        cutoff = (
            datetime.combine(session + timedelta(days=1), daytime.min, timezone.utc)
            if crypto
            else xc.get_calendar(calendar)
            .session_close(pd.Timestamp(session))
            .to_pydatetime()
        )
        try:
            view = portfolio(db, at=cutoff, account_id=acct.id)
        except DomainError:
            continue
        symbol = "VFV.TO" if acct.currency == "CAD" else "SPY"
        benchmark = db.scalar(
            select(Bar)
            .join(Security)
            .where(Security.symbol == symbol, Bar.session == session)
        )
        values = dict(
            account_id=acct.id,
            session=session,
            valuation_at=cutoff,
            value=view["market_value"],
            cash=view["cash"],
            net_contributions=view["net_contributions_since_baseline"],
            benchmark=benchmark.adjusted_close if benchmark else None,
            complete=view["market_value"] is not None
            and not any(h["stale"] for h in view["holdings"]),
        )
        db.execute(
            insert(Snapshot)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["account_id", "session"],
                set_={
                    k: v
                    for k, v in values.items()
                    if k not in ("account_id", "session")
                },
            )
        )
    # Actual quote observations are a separate forward series. They never fill
    # gaps in, or overwrite, reconstructed historical UTC-close snapshots.
    from ..services.observed_valuations import capture_observed_valuations
    capture_observed_valuations(db)


def execute(identifier):
    with Session.begin() as db:
        job = db.get(Job, identifier)
        kind, params = job.kind, job.params
        policy = settings(db)
        from ..services.portfolio import overview

        held = [h["symbol"] for h in overview(db, params.get("account_id"))["holdings"]]
        universe = list(
            dict.fromkeys(
                held
                + policy.universe
                + policy.core_symbols
                + ["VFV.TO", "XIU.TO", "SPY", "VTI", "VT", "BTC-CAD", "BTC-USD"]
                + [
                    s.symbol
                    for s in db.scalars(
                        select(Security).where(Security.watch.is_(True))
                    )
                ]
            )
        )
        for symbol in universe:
            security(db, symbol, create=True)
    failures = []
    if kind != "PORTFOLIO_REVALUATION" and not params.get("public_research_job_id"):
        symbols = [params["symbol"]] if params.get("symbol") else universe
        discovery_cycle = DiscoveryCycle()
        for index, symbol in enumerate(symbols):
            progress(identifier, f"Updating {symbol} ({index+1}/{len(symbols)})")
            try:
                with Session.begin() as db:
                    refreshed = refresh(db, symbol, discovery_cycle=discovery_cycle)
                    if refreshed.get("missing"):
                        failures.append(
                            dict(symbol=symbol, error="; ".join(refreshed["missing"]))
                        )
            except Exception as exc:
                failures.append(
                    dict(
                        symbol=symbol,
                        error=(
                            str(exc)[:200]
                            if isinstance(exc, DomainError)
                            else type(exc).__name__
                        ),
                    )
                )
        try:
            with Session.begin() as db:
                refresh_fx(db)
        except Exception as exc:
            failures.append(dict(symbol="USD/CAD", error=type(exc).__name__))
        with Session.begin() as db:
            if failures:
                db.add(
                    JobLog(job_id=identifier, message="Source gaps: " + str(failures))
                )
            screen(db, identifier)
    with Session.begin() as db:
        # Long sequential public refreshes must not leave held crypto references
        # older than the accepted quote window before portfolio review begins.
        refresh_quotes(db, [symbol for symbol in held if symbol.endswith(("-CAD", "-USD"))])
        revalue(db)
    result = dict(source_gaps=failures)
    if (
        kind in ("ADVISOR_RUN", "RESEARCH_SECURITY")
        or kind in ("DAILY_ANALYSIS", "WEEKLY_ANALYSIS")
        and policy.automatic_ai
    ):
        progress(
            identifier,
            "Reviewing your portfolio with completed public research"
            if params.get("public_research_job_id")
            else "Researching public disclosures, then reviewing your portfolio with GPT-6.1 Sol",
        )
        result.update(run_portfolio(
            identifier, params.get("account_id"),
            public_job_id=params.get("public_research_job_id"),
        ))
    return result


def main():
    while True:
        try:
            with engine.connect() as leader:
                if not leader.scalar(text("SELECT pg_try_advisory_lock(82476321)")):
                    time.sleep(2)
                    continue
                try:
                    with Session.begin() as db:
                        for old in db.scalars(
                            select(Job).where(Job.status == "RUNNING")
                        ):
                            old.status = "FAILED"
                            old.completed_at = now()
                            old.error = "Worker interrupted. Review API usage before retrying; paid calls are never replayed automatically."
                        schedule_tick(db)
                        expire(db)
                        job = db.scalar(
                            select(Job)
                            .where(Job.status == "QUEUED")
                            .order_by(Job.created_at)
                            .with_for_update(skip_locked=True)
                            .limit(1)
                        )
                        identifier = job.id if job else None
                        if job:
                            job.status = "RUNNING"
                            job.started_at = now()
                            job.attempts += 1
                    if identifier:
                        stop = threading.Event()
                        thread = threading.Thread(
                            target=heartbeat, args=(stop, identifier), daemon=True
                        )
                        thread.start()
                        try:
                            result = execute(identifier)
                            with Session.begin() as db:
                                job = db.get(Job, identifier)
                                job.status = "COMPLETED"
                                job.progress = "Completed"
                                job.result = jsonable(result)
                                job.completed_at = now()
                        except Exception as exc:
                            logging.exception("Job %s failed", identifier)
                            with Session.begin() as db:
                                job = db.get(Job, identifier)
                                job.status = "FAILED"
                                job.error = (
                                    str(exc)[:1500]
                                    if isinstance(exc, DomainError)
                                    else f"Internal error ({type(exc).__name__}); inspect worker logs"
                                )
                                job.completed_at = now()
                        finally:
                            stop.set()
                            thread.join(timeout=2)
                finally:
                    leader.execute(text("SELECT pg_advisory_unlock(82476321)"))
        except Exception:
            logging.exception("Worker loop failed")
        time.sleep(2)


if __name__ == "__main__":
    main()
