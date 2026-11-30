"""Broker-neutral CSV preview followed by atomic, account-scoped application."""

import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import select
from ..core import DomainError, digest
from ..models import ImportBatch, Ledger
from ..schemas import TransactionIn
from .common import account, audit
from .portfolio import record

FIELDS = (
    "kind",
    "symbol",
    "executed_at",
    "quantity",
    "price",
    "fee",
    "amount",
    "currency",
    "reference",
    "fx_rate",
    "settlement_amount",
)


def csv_preview(db, text, mapping, account_id=None):
    acct = account(db, account_id=account_id)
    if len(text.encode()) > 2000000:
        raise DomainError("CSV exceeds 2 MB")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    headers = reader.fieldnames or []
    if len(headers) != len(set(headers)):
        raise DomainError("Duplicate CSV headers")
    selected = {key: mapping.get(key, key if key in headers else "") for key in FIELDS}
    if any(h and h not in headers for h in selected.values()):
        raise DomainError("Mapped header does not exist")
    fingerprint = digest([acct.id, text, selected])
    old = db.scalar(select(ImportBatch).where(ImportBatch.content_hash == fingerprint))
    if old:
        return old
    rows = []
    seen = set()
    for index, raw in enumerate(reader, start=2):
        if index > 5001:
            raise DomainError("CSV exceeds 5,000 records")
        try:
            values = {
                key: raw.get(header, "").strip()
                for key, header in selected.items()
                if header and raw.get(header, "").strip()
            }
            values["kind"] = values.get("kind", "").upper()
            values["executed_at"] = datetime.fromisoformat(
                values["executed_at"].replace("Z", "+00:00")
            )
            if values["executed_at"].tzinfo is None:
                values["executed_at"] = values["executed_at"].replace(
                    tzinfo=ZoneInfo("America/New_York")
                )
            values["account_id"] = acct.id
            signature = digest(values)
            values["idempotency_key"] = "csv:" + signature
            data = TransactionIn.model_validate(values)
            if data.currency != acct.currency:
                raise DomainError(
                    "CSV cash currency must equal the account settlement currency"
                )
            duplicate = (
                signature in seen
                or db.scalar(
                    select(Ledger.id).where(
                        Ledger.idempotency_key == data.idempotency_key
                    )
                )
                or (
                    data.reference
                    and db.scalar(
                        select(Ledger.id).where(
                            Ledger.account_id == acct.id,
                            Ledger.reference == data.reference,
                        )
                    )
                )
            )
            seen.add(signature)
            rows.append(
                dict(
                    row=index,
                    status="DUPLICATE" if duplicate else "READY",
                    data=data.model_dump(mode="json"),
                )
            )
        except (ValueError, KeyError, TypeError) as exc:
            rows.append(dict(row=index, status="INVALID", error=str(exc)[:500]))
    batch = ImportBatch(
        account_id=acct.id,
        content_hash=fingerprint,
        kind="CSV",
        mapping=selected,
        report=dict(
            headers=headers,
            rows=rows,
            timezone="Dates without timezone use America/New_York. Prices are execution quote currency; fees/settlement use account currency. Use exact Yahoo symbols, including BTC-CAD or US tickers.",
        ),
    )
    db.add(batch)
    db.flush()
    audit(db, "csv.previewed", batch.id, account_id=acct.id)
    return batch


def csv_apply(db, batch):
    if batch.kind != "CSV":
        raise DomainError("Archived migrations are read-only")
    account(db, lock=True, account_id=batch.account_id)
    if batch.status == "APPLIED":
        return batch
    rows = batch.report["rows"]
    if any(r["status"] == "INVALID" for r in rows):
        raise DomainError("Correct invalid records and preview again; nothing imported")
    for row in sorted(
        (r for r in rows if r["status"] == "READY"),
        key=lambda r: r["data"]["executed_at"],
    ):
        record(
            db,
            TransactionIn.model_validate(row["data"]),
            source=f'CSV {batch.id}, row {row["row"]}',
        )
    batch.status = "APPLIED"
    audit(db, "csv.applied", batch.id, account_id=batch.account_id)
    return batch
