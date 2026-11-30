from datetime import timedelta
from decimal import Decimal
from typing import Literal
from pydantic import Field
from sqlalchemy import select
from ..core import DomainError, now, jsonable
from ..models import *
from ..schemas import *
from ..services.common import (
    account,
    security,
    audit,
)
from ..services import portfolio as accounting
from ..services import imports


from fastapi import APIRouter
from ..http import DB, Auth, serialize

router = APIRouter()


@router.get("/portfolio", dependencies=[Auth])
def get_portfolio(db: DB, account_id: str | None = None):
    return jsonable(accounting.overview(db, account_id))


@router.post("/baseline", dependencies=[Auth])
def baseline(data: BaselineIn, db: DB):
    return serialize(accounting.set_baseline(db, data))


@router.get("/transactions", dependencies=[Auth])
def transactions(db: DB, account_id: str | None = None):
    corrected = {c.ledger_id: c.reason for c in db.scalars(select(Correction))}
    symbols = {s.id: s.symbol for s in db.scalars(select(Security))}
    return [
        {
            **serialize(r),
            "symbol": symbols.get(r.security_id),
            "reversed": r.id in corrected,
            "correction_reason": corrected.get(r.id),
        }
        for r in db.scalars(
            select(Ledger)
            .where(Ledger.account_id == account_id if account_id else True)
            .order_by(Ledger.executed_at.desc(), Ledger.created_at.desc(), Ledger.id.desc())
            .limit(1000)
        )
    ]


@router.post("/transactions", dependencies=[Auth])
def transaction(data: TransactionIn, db: DB):
    return serialize(accounting.record(db, data))


class ReasonIn(Input):
    reason: str = Field(min_length=5, max_length=2000)


@router.post("/transactions/{identifier}/reverse", dependencies=[Auth])
def reverse(identifier: str, data: ReasonIn, db: DB):
    accounting.correct(db, identifier, data.reason)
    return {
        "status": "reversed",
        "note": "Original entry retained. Record any replacement as a new confirmed transaction.",
    }


@router.post("/reconciliations", dependencies=[Auth])
def reconcile(data: ReconcileIn, db: DB):
    acct = account(db, lock=True, account_id=data.account_id)
    if data.as_of > now() + timedelta(minutes=1):
        raise DomainError("Broker snapshot cannot be in the future")
    row = Reconciliation(account_id=acct.id, **data.model_dump(exclude={"account_id"}))
    db.add(row)
    db.flush()
    audit(db, "account.reconciled", row.id, account_id=acct.id)
    return serialize(row)


@router.post("/issues/{identifier}/resolve", dependencies=[Auth])
def resolve_issue(identifier: str, data: ReasonIn, db: DB):
    issue = db.get(Issue, identifier)
    if not issue or issue.resolved_at:
        raise DomainError("Open issue not found")
    if issue.account_id:
        account(db, lock=True, account_id=issue.account_id)
    else:
        list(db.scalars(select(Account).order_by(Account.id).with_for_update()))
    issue.resolution = data.reason
    issue.resolved_at = now()
    audit(
        db,
        "issue.resolved",
        identifier,
        account_id=issue.account_id,
        reason=data.reason,
    )
    return serialize(issue)


class OverrideIn(Input):
    account_id: str | None = None
    active: bool
    reason: str = Field(min_length=10, max_length=2000)


@router.post("/positions/{symbol}/override", dependencies=[Auth])
def position_override(symbol: str, data: OverrideIn, db: DB):
    acct = account(db, lock=True, account_id=data.account_id)
    sec = security(db, symbol)
    held = next((h for h in accounting.portfolio(db, account_id=acct.id)["holdings"]
        if h["security_id"] == sec.id), None)
    if held and held.get("management_state", {}).get("current_amendment"):
        raise DomainError("Use the management review form to change the current dated policy")
    audit(
        db,
        "position.override",
        sec.id,
        account_id=acct.id,
        active=data.active,
        reason=data.reason,
    )
    return {
        "status": "recorded",
        "note": "Frozen entry terms retained. Broker protection must be recorded separately.",
    }


@router.post("/positions/{symbol}/management", dependencies=[Auth])
def position_management(symbol: str, data: ManagementIn, db: DB):
    from ..services.management import record_amendment, amendment_dict

    sec = security(db, symbol)
    row = record_amendment(db, sec, data)
    return jsonable({"status": "recorded", "amendment": amendment_dict(row),
        "note": "Management decision recorded. No broker order, protective stop or fill was created."})


@router.get("/positions/{symbol}/management", dependencies=[Auth])
def management_history(symbol: str, db: DB, account_id: str | None = None):
    from ..services.management import amendment_dict

    acct = account(db, account_id=account_id)
    sec = security(db, symbol)
    return jsonable({"amendments": [amendment_dict(row) for row in db.scalars(
        select(ManagementAmendment).where(ManagementAmendment.account_id == acct.id,
            ManagementAmendment.security_id == sec.id)
        .order_by(ManagementAmendment.created_at.desc(), ManagementAmendment.id.desc()))]})


class CsvIn(Input):
    account_id: str | None = None
    text: str = Field(max_length=2000000)
    mapping: dict[str, str] = Field(default_factory=dict)


@router.post("/imports/preview", dependencies=[Auth])
def csv_preview(data: CsvIn, db: DB):
    return serialize(imports.csv_preview(db, data.text, data.mapping, data.account_id))


@router.get("/imports", dependencies=[Auth])
def import_history(db: DB):
    return [
        serialize(r)
        for r in db.scalars(
            select(ImportBatch).order_by(ImportBatch.created_at.desc()).limit(50)
        )
    ]


@router.post("/imports/{identifier}/apply", dependencies=[Auth])
def apply_import(identifier: str, db: DB):
    batch = db.scalar(
        select(ImportBatch).where(ImportBatch.id == identifier).with_for_update()
    )
    if not batch:
        raise DomainError("Preview not found")
    return serialize(imports.csv_apply(db, batch))


@router.get("/legacy", dependencies=[Auth])
def legacy_records(db: DB):
    return [
        serialize(r)
        for r in db.scalars(
            select(LegacyRecord).order_by(LegacyRecord.section, LegacyRecord.created_at)
        )
    ]


@router.get("/orders", dependencies=[Auth])
def orders(db: DB):
    symbols = {s.id: s.symbol for s in db.scalars(select(Security))}
    return {
        "orders": [
            {**serialize(r), "symbol": symbols[r.security_id], **order_progress(db, r)}
            for r in db.scalars(
                select(BrokerOrder).order_by(BrokerOrder.placed_at.desc())
            )
        ],
        "intents": [
            serialize(r)
            for r in db.scalars(
                select(OrderIntent).order_by(OrderIntent.created_at.desc())
            )
        ],
    }


def order_progress(db, row):
    fills = list(
        db.scalars(
            select(Ledger)
            .join(Fill)
            .where(
                Fill.order_id == row.id, Ledger.id.not_in(select(Correction.ledger_id))
            )
        )
    )
    filled = sum((entry.quantity for entry in fills), Decimal(0))
    reviewed = db.scalar(
        select(AuditEvent.created_at)
        .where(
            AuditEvent.event == "broker_order.reviewed", AuditEvent.entity_id == row.id
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(1)
    )
    checked = max(
        [row.created_at]
        + [entry.created_at for entry in fills]
        + ([reviewed] if reviewed else [])
    )
    return dict(
        filled_quantity=str(filled),
        remaining_quantity=str(max(Decimal(0), row.quantity - filled)),
        reviewed_at=checked.isoformat(),
    )


@router.post("/orders/{identifier}/review", dependencies=[Auth])
def review_order(identifier: str, data: ReasonIn, db: DB):
    row = db.get(BrokerOrder, identifier)
    if not row or row.status not in ("WORKING", "PARTIAL"):
        raise DomainError("Working order not found")
    account(db, lock=True, account_id=row.account_id)
    audit(
        db,
        "broker_order.reviewed",
        row.id,
        account_id=row.account_id,
        reason=data.reason,
    )
    return {"status": "reviewed"}


@router.post("/orders", dependencies=[Auth])
def order(data: OrderIn, db: DB):
    acct = account(db, lock=True, account_id=data.account_id)
    sec = security(db, data.symbol)
    if data.placed_at > now() + timedelta(minutes=1):
        raise DomainError(
            "Record orders only after placing them manually at your broker"
        )
    if data.intent_id:
        intent = db.get(OrderIntent, data.intent_id)
        rec = db.get(Recommendation, intent.recommendation_id) if intent else None
        if (
            not rec
            or rec.account_id != acct.id
            or rec.security_id != sec.id
            or intent.side != data.side
            or data.quantity > intent.quantity
        ):
            raise DomainError("Order does not match approved intent")
    if data.side == "SELL":
        state = accounting.ledger_state(db, account_id=acct.id)
        held = state["positions"].get(sec.id, {}).get("quantity", Decimal(0))
        active = list(
            db.scalars(
                select(BrokerOrder).where(
                    BrokerOrder.security_id == sec.id,
                    BrokerOrder.account_id == acct.id,
                    BrokerOrder.side == "SELL",
                    BrokerOrder.status.in_(["WORKING", "PARTIAL"]),
                )
            )
        )
        reserved = Decimal(0)
        for old in active:
            filled = sum(
                (
                    l.quantity
                    for l in db.scalars(
                        select(Ledger)
                        .join(Fill)
                        .where(
                            Fill.order_id == old.id,
                            Ledger.id.not_in(select(Correction.ledger_id)),
                        )
                    )
                ),
                Decimal(0),
            )
            reserved += old.quantity - filled
        if reserved + data.quantity > held:
            raise DomainError(
                "Sell orders exceed confirmed shares; reconcile/cancel conflicting protection first"
            )
    row = BrokerOrder(
        account_id=acct.id,
        security_id=sec.id,
        **data.model_dump(exclude={"symbol", "account_id"}),
    )
    db.add(row)
    db.flush()
    audit(db, "broker_order.manually_recorded", row.id)
    return serialize(row)


class OrderStatusIn(Input):
    status: Literal["CANCELLED", "EXPIRED"]
    reason: str = Field(min_length=5, max_length=2000)


@router.post("/orders/{identifier}/status", dependencies=[Auth])
def order_status(identifier: str, data: OrderStatusIn, db: DB):
    row = db.get(BrokerOrder, identifier)
    if not row or row.status not in ("WORKING", "PARTIAL"):
        raise DomainError("Working order not found")
    account(db, lock=True, account_id=row.account_id)
    row.status = data.status
    audit(db, "broker_order.status", row.id, status=row.status, reason=data.reason)
    return serialize(row)


@router.get("/accounts", dependencies=[Auth])
def accounts(db: DB):
    return [
        serialize(a) for a in db.scalars(select(Account).order_by(Account.created_at))
    ]


@router.post("/accounts", dependencies=[Auth])
def create_account(data: AccountIn, db: DB):
    values = data.model_dump()
    if data.account_type == "CRYPTO":
        values.update(
            strategy_profile="CRYPTO",
            fractional_shares=True,
            execution_fee_rate=max(data.execution_fee_rate, Decimal(".02")),
        )
    row = Account(**values)
    db.add(row)
    db.flush()
    audit(db, "account.created", row.id, account_id=row.id)
    return serialize(row)


@router.post("/accounts/{identifier}", dependencies=[Auth])
def update_account(identifier: str, data: AccountIn, db: DB):
    row = account(db, lock=True, account_id=identifier)
    if row.currency != data.currency and (
        db.scalar(select(Baseline.id).where(Baseline.account_id == identifier))
        or db.scalar(
            select(AccountStatement.id).where(AccountStatement.account_id == identifier)
        )
        or db.scalar(select(Ledger.id).where(Ledger.account_id == identifier))
    ):
        raise DomainError(
            "Settlement currency cannot change after financial records exist. Create another account."
        )
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    audit(db, "account.updated", row.id, account_id=row.id)
    return serialize(row)


@router.post("/statements", dependencies=[Auth])
def statement(data: StatementIn, db: DB):
    return serialize(accounting.record_statement(db, data))


@router.get("/statements", dependencies=[Auth])
def statements(db: DB, account_id: str | None = None):
    return [
        {
            **serialize(s),
            "positions": [
                {**serialize(p), "symbol": db.get(Security, p.security_id).symbol}
                for p in db.scalars(
                    select(StatementPosition).where(
                        StatementPosition.statement_id == s.id
                    )
                )
            ],
        }
        for s in db.scalars(
            select(AccountStatement)
            .where(AccountStatement.account_id == account_id if account_id else True)
            .order_by(AccountStatement.as_of.desc())
            .limit(100)
        )
    ]
