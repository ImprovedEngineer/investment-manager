from datetime import timedelta
import exchange_calendars as xc
import pandas as pd
from sqlalchemy import select
from ..models import (
    Recommendation,
    Decision,
    Security,
    OrderIntent,
    Account,
    BrokerOrder,
)
from ..core import DomainError, now, jsonable
from .common import account, audit, strategy
from .risk import validate


def expiry_for_review(sec, at=None):
    """Keep advice reviewable through the next available trading session.

    Approval remains a separate durable manual intent; this timestamp limits
    fresh advice and never asserts an order or a fill.
    """
    at = at or now()
    if sec.asset_class == "CRYPTO":
        return at + timedelta(hours=24)
    calendar = xc.get_calendar(
        sec.exchange if sec.exchange in ("XTSE", "XNYS", "XNAS") else "XTSE"
    )
    for session in calendar.sessions_in_range(
        pd.Timestamp(at.date()), pd.Timestamp(at.date() + timedelta(days=15))
    ):
        close = calendar.session_close(session).to_pydatetime()
        if close > at:
            return close
    raise DomainError("Exchange calendar could not establish the next review session")


def expire(db):
    for row in db.scalars(
        select(Recommendation)
        .where(
            Recommendation.status.in_(
                ["PENDING_REVIEW", "DEFERRED", "VALIDATING"]
            ),
            Recommendation.expires_at <= now(),
        )
        .with_for_update()
    ):
        db.add(
            Decision(
                recommendation_id=row.id,
                previous_status=row.status,
                status="EXPIRED",
                reason="Evidence/next-session validity elapsed",
            )
        )
        row.status = "EXPIRED"


def decide(db, identifier, data):
    list(db.scalars(select(Account).order_by(Account.id).with_for_update()))
    expire(db)
    row = db.scalar(
        select(Recommendation).where(Recommendation.id == identifier).with_for_update()
    )
    if not row:
        raise DomainError("Recommendation not found")
    account(db, lock=True, account_id=row.account_id)
    intent = db.scalar(select(OrderIntent).where(OrderIntent.recommendation_id == row.id))
    withdraw = (
        row.status in ("APPROVED", "EXPIRED", "SUPERSEDED")
        and intent is not None and data.decision == "REJECTED"
    )
    if withdraw:
        intent = db.scalar(
            select(OrderIntent).where(OrderIntent.recommendation_id == row.id)
        )
        if intent and db.scalar(
            select(BrokerOrder.id).where(
                BrokerOrder.intent_id == intent.id,
                BrokerOrder.status.in_(["WORKING", "PARTIAL"]),
            )
        ):
            raise DomainError(
                "Update the working broker order before closing this plan"
            )
    if row.status not in ("PENDING_REVIEW", "DEFERRED", "VALIDATING") and not withdraw:
        raise DomainError(f"Cannot decide a {row.status} recommendation")
    if data.decision == "APPROVED":
        if row.strategy_id != strategy(db).id:
            raise DomainError("Strategy changed; request a new analysis")
        displayed = row.validation
        validation = validate(
            db,
            db.get(Security, row.security_id),
            row.action,
            row.proposal,
            ignore_recommendation=row.id,
            account_id=row.account_id,
        )
        if row.action in ("BUY", "ADD") and (
            row.proposal.get("research_status") != "COMPLETE"
            or row.proposal.get("evidence_quality") != "HIGH"
            or row.proposal.get("missing_information")
        ):
            validation["blockers"].append(
                "Complete high-quality AI research with no unresolved evidence gaps required"
            )
            validation["eligible"] = False
        row.validation = jsonable(validation)
        if not validation["eligible"]:
            raise DomainError("; ".join(validation["blockers"]))
        if row.action in ("BUY", "ADD", "SELL", "TRIM"):
            from decimal import Decimal

            shown = Decimal(str(displayed.get("quantity") or 0))
            allowed = Decimal(str(validation["quantity"]))
            if shown <= 0 or allowed < shown:
                raise DomainError(
                    "Position capacity changed; revalidate and review the updated ticket before approving"
                )
            for price in ("entry", "stop", "target"):
                old, new = displayed.get(price), validation.get(price)
                if (old is None) != (new is None) or (
                    old is not None and Decimal(str(old)) != Decimal(str(new))
                ):
                    raise DomainError(
                        "Ticket prices changed; revalidate and review before approving"
                    )
            for amount in ("capital_required", "potential_loss"):
                if validation.get(amount) is not None:
                    validation[amount] = (
                        Decimal(str(validation[amount])) * shown / allowed
                    )
            validation["quantity"] = str(shown)
            row.validation = jsonable(validation)
        if row.action in ("BUY", "ADD", "SELL", "TRIM"):
            db.add(
                OrderIntent(
                    recommendation_id=row.id,
                    quantity=validation["quantity"],
                    side="BUY" if row.action in ("BUY", "ADD") else "SELL",
                )
            )
    db.add(
        Decision(
            recommendation_id=row.id,
            previous_status=row.status,
            status=data.decision,
            reason=data.reason,
        )
    )
    row.status = data.decision
    audit(
        db,
        "recommendation.decision",
        row.id,
        account_id=row.account_id,
        status=row.status,
        reason=data.reason,
    )
    return row


def revalidate(db, row):
    if row.status not in ("VALIDATING", "PENDING_REVIEW", "DEFERRED"):
        raise DomainError("Current undecided recommendation required")
    if row.strategy_id != strategy(db).id:
        raise DomainError("Strategy changed; request new research")
    validation = validate(
        db,
        db.get(Security, row.security_id),
        row.action,
        row.proposal,
        ignore_recommendation=row.id,
        account_id=row.account_id,
    )
    if row.action in ("BUY", "ADD") and (
        row.proposal.get("research_status") != "COMPLETE"
        or row.proposal.get("evidence_quality") != "HIGH"
        or row.proposal.get("missing_information")
    ):
        validation["blockers"].append(
            "Complete high-quality AI research with no unresolved evidence gaps required"
        )
        validation["eligible"] = False
    row.validation = jsonable(validation)
    status = "PENDING_REVIEW" if validation["eligible"] else "VALIDATING"
    if row.status != status:
        db.add(
            Decision(
                recommendation_id=row.id,
                previous_status=row.status,
                status=status,
                reason="Account/evidence checks updated",
            )
        )
        row.status = status
    audit(db, "recommendation.revalidated", row.id, account_id=row.account_id)
    return row


def revalidate_pending(db):
    list(db.scalars(select(Account).order_by(Account.id).with_for_update()))
    expire(db)
    current = strategy(db).id
    rows = list(
        db.scalars(
            select(Recommendation).where(
                Recommendation.status.in_(["VALIDATING", "PENDING_REVIEW", "DEFERRED"]),
                Recommendation.strategy_id == current,
            )
        )
    )
    for row in rows:
        revalidate(db, row)
    return rows
