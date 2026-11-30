"""Account-scoped Decimal accounting. Statements preserve facts without inventing fills."""

from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import select, delete
from ..models import (
    Account,
    Baseline,
    OpeningPosition,
    Ledger,
    Correction,
    Fill,
    BrokerOrder,
    Security,
    Bar,
    Quote,
    FxRate,
    Issue,
    Reconciliation,
    PositionPlan,
    Snapshot,
    AccountStatement,
    StatementPosition,
    Recommendation,
    Decision,
    AuditEvent,
    OrderIntent,
)
from ..core import DomainError, digest, now
from .common import account, security, audit, settings, override_active

ZERO = Decimal(0)
UNIT = Decimal(".00000001")


def replay(opening, entries, cash, opening_costs=None):
    opening_costs = opening_costs or {}
    positions = {
        key: {"quantity": q, "cost": opening_costs[key] if key in opening_costs else None if cost is None else q * cost}
        for key, q, cost in opening
    }
    realized, dividends, contributions, fees = ZERO, ZERO, ZERO, ZERO
    security_flows = False
    for entry in entries:
        key = entry.security_id
        pos = (
            positions.setdefault(key, {"quantity": ZERO, "cost": ZERO}) if key else None
        )
        q, p, f, amount = entry.quantity, entry.price, entry.fee, entry.amount
        change = ZERO
        if entry.kind in ("BUY", "TRANSFER_IN"):
            value = (
                entry.settlement_amount
                if getattr(entry, "settlement_amount", None) is not None
                else q * p + f
            )
            if entry.kind == "TRANSFER_IN":
                value = q * p if p > 0 else None
                security_flows = True
            pos["quantity"] += q
            pos["cost"] = (
                pos["cost"] + value
                if pos["cost"] is not None and value is not None
                else None
            )
            if entry.kind == "BUY":
                change = -value
        elif entry.kind in ("SELL", "TRANSFER_OUT"):
            if q > pos["quantity"]:
                raise DomainError(
                    "Sale/transfer exceeds confirmed shares at its execution time"
                )
            basis = (
                pos["cost"] * q / pos["quantity"] if pos["cost"] is not None else None
            )
            if entry.kind == "SELL":
                proceeds = (
                    entry.settlement_amount
                    if getattr(entry, "settlement_amount", None) is not None
                    else q * p - f
                )
                realized = (
                    None
                    if basis is None or realized is None
                    else realized + proceeds - basis
                )
                change = proceeds
            else:
                security_flows = True
            pos["quantity"] -= q
            if basis is not None:
                pos["cost"] -= basis
            if pos["quantity"] == 0:
                pos["cost"] = ZERO
        elif entry.kind == "SPLIT":
            if not pos["quantity"]:
                raise DomainError("Cannot split a position with no confirmed shares")
            pos["quantity"] *= q
        elif entry.kind == "DIVIDEND":
            dividends += amount
            change = amount
        elif entry.kind == "DEPOSIT":
            contributions += amount
            change = amount
        elif entry.kind == "WITHDRAWAL":
            contributions -= amount
            change = -amount
        elif entry.kind == "FEE":
            fees += amount
            change = -amount
        fees += f
        if cash is not None:
            cash += change
    return dict(
        positions=positions,
        cash=cash,
        realized=realized,
        dividends=dividends,
        net_contributions=contributions,
        fees=fees,
        security_flows=security_flows,
    )


def ledger_state(db, at=None, account_id=None):
    acct = account(db, account_id=account_id)
    at = at or now()
    base = db.scalar(select(Baseline).where(Baseline.account_id == acct.id))
    statements = list(
        db.scalars(
            select(AccountStatement)
            .where(AccountStatement.account_id == acct.id, AccountStatement.as_of <= at)
            .order_by(AccountStatement.as_of)
        )
    )
    opening = []
    if base and base.as_of <= at:
        opening = [
            (p.security_id, p.quantity, p.average_cost)
            for p in db.scalars(
                select(OpeningPosition).where(OpeningPosition.baseline_id == base.id)
            )
        ]
    elif base and not statements:
        raise DomainError("History before the opening snapshot is unavailable")
    entries = list(
        db.scalars(
            select(Ledger)
            .where(
                Ledger.account_id == acct.id,
                Ledger.executed_at <= at,
                Ledger.id.not_in(select(Correction.ledger_id)),
            )
            .order_by(Ledger.executed_at, Ledger.created_at, Ledger.id)
        )
    )
    state = replay(
        opening,
        [],
        (
            base.cash
            if base and base.as_of <= at
            else ZERO if acct.history_complete else None
        ),
    )
    previous = base.as_of if base and base.as_of <= at else None

    def consume(rows):
        nonlocal state
        current = [
            (
                key,
                p["quantity"],
                None,
            )
            for key, p in state["positions"].items()
            if p["quantity"]
        ]
        # Carry known total cost directly across statement boundaries. Turning
        # it into an average and back can lose repeating Decimal precision.
        result = replay(current, rows, state["cash"], opening_costs={
            key: p["cost"] for key, p in state["positions"].items() if p["quantity"]
        })
        result["realized"] = (
            None
            if state["realized"] is None or result["realized"] is None
            else state["realized"] + result["realized"]
        )
        for field in ("dividends", "net_contributions", "fees"):
            result[field] += state[field]
        result["security_flows"] = state["security_flows"] or result["security_flows"]
        state = result

    for statement in statements:
        consume(
            [
                row
                for row in entries
                if (previous is None or row.executed_at > previous)
                and row.executed_at <= statement.as_of
            ]
        )
        confirmed_positions = {}
        for p in db.scalars(select(StatementPosition).where(
            StatementPosition.statement_id == statement.id
        )):
            cost = p.quantity * p.average_cost if p.average_cost is not None else None
            prior = state["positions"].get(p.security_id)
            if (
                not statement.history_gap and prior and prior["quantity"] == p.quantity
                and prior["cost"] is not None and p.average_cost is not None
                and (prior["cost"] / p.quantity).quantize(UNIT, rounding=ROUND_HALF_UP) == p.average_cost
            ):
                # An unchanged confirmation may store a rounded per-share
                # average; it must not replace an exact known total basis.
                cost = prior["cost"]
            confirmed_positions[p.security_id] = {"quantity": p.quantity, "cost": cost}
        state["positions"] = confirmed_positions
        state["cash"] = statement.cash
        previous = statement.as_of
    consume([row for row in entries if previous is None or row.executed_at > previous])
    state.update(
        baseline=base,
        statement=statements[-1] if statements else None,
        history_gap=any(s.history_gap for s in statements),
    )
    return state


def set_baseline(db, data):
    acct = account(db, lock=True, account_id=data.account_id)
    if db.scalar(
        select(Baseline.id).where(Baseline.account_id == acct.id)
    ) or db.scalar(select(Ledger.id).where(Ledger.account_id == acct.id)):
        raise DomainError(
            "Opening baseline already exists. Use a dated account update instead."
        )
    if data.as_of > now():
        raise DomainError("Opening snapshot cannot be in the future")
    canonical = [security(db, p.symbol, create=True).id for p in data.positions]
    if len(canonical) != len(set(canonical)):
        raise DomainError("Duplicate opening security")
    base = Baseline(
        account_id=acct.id,
        as_of=data.as_of,
        cash=data.cash,
        reported_equity=data.reported_equity,
        source=data.source,
    )
    db.add(base)
    db.flush()
    for key, row in zip(canonical, data.positions):
        db.add(
            OpeningPosition(
                baseline_id=base.id,
                security_id=key,
                quantity=row.quantity,
                average_cost=row.average_cost,
            )
        )
    acct.history_complete = data.history_complete
    audit(
        db,
        "account.opened",
        base.id,
        account_id=acct.id,
        source=data.source,
        as_of=data.as_of,
    )
    return base


def record_statement(db, data):
    acct = account(db, lock=True, account_id=data.account_id)
    if data.as_of > now():
        raise DomainError("Account snapshot cannot be in the future")
    content_hash = digest([acct.id, data.model_dump(mode="json")])
    existing = db.scalar(
        select(AccountStatement).where(AccountStatement.content_hash == content_hash)
    )
    if existing:
        return existing
    previous = db.scalar(
        select(AccountStatement)
        .where(AccountStatement.account_id == acct.id)
        .order_by(AccountStatement.as_of.desc())
        .limit(1)
    )
    base = db.scalar(select(Baseline).where(Baseline.account_id == acct.id))
    if (previous and data.as_of <= previous.as_of) or (
        base and data.as_of <= base.as_of
    ):
        raise DomainError(
            "New statements must follow the last recorded opening/account snapshot"
        )
    has_prior_facts = bool(
        previous
        or base
        or db.scalar(select(Ledger.id).where(Ledger.account_id == acct.id))
    )
    canonical = [security(db, p.symbol, create=True).id for p in data.positions]
    if len(canonical) != len(set(canonical)):
        raise DomainError("Duplicate snapshot security")
    prior_state = ledger_state(db, at=data.as_of, account_id=acct.id)
    prior_positions = {
        key: pos for key, pos in prior_state["positions"].items() if pos["quantity"]
    }
    reported_positions = {
        key: row for key, row in zip(canonical, data.positions) if row.quantity
    }
    matches = data.cash == prior_state["cash"] and set(prior_positions) == set(reported_positions)
    if matches:
        for key, row in reported_positions.items():
            old = prior_positions[key]
            if row.quantity != old["quantity"] or (
                row.average_cost is not None and (
                    old["cost"] is None or row.average_cost * row.quantity != old["cost"]
                )
            ):
                matches = False
                break
    changed = has_prior_facts and not matches
    if changed and not data.acknowledge_history_gap:
        raise DomainError(
            "Confirm that this is a new reported snapshot, not a reconstruction of missing trades"
        )
    statement = AccountStatement(
        account_id=acct.id,
        as_of=data.as_of,
        cash=data.cash,
        reported_equity=data.reported_equity,
        source=data.source,
        orders_verified=data.orders_verified,
        history_gap=changed or (not has_prior_facts and not data.history_complete),
        content_hash=content_hash,
    )
    db.add(statement)
    db.flush()
    for key, row in zip(canonical, data.positions):
        db.add(
            StatementPosition(
                statement_id=statement.id,
                security_id=key,
                quantity=row.quantity,
                average_cost=(
                    prior_positions[key]["cost"] / row.quantity
                    if matches and row.quantity and row.average_cost is None
                    and prior_positions[key]["cost"] is not None
                    else row.average_cost
                ),
            )
        )
    if changed:
        acct.history_complete = False
    elif not has_prior_facts:
        acct.history_complete = data.history_complete
    if not matches:
        db.execute(
            delete(Snapshot).where(
                Snapshot.account_id == acct.id, Snapshot.session >= data.as_of.date()
            )
        )
    audit(
        db,
        "account.statement",
        statement.id,
        account_id=acct.id,
        source=data.source,
        as_of=data.as_of,
        history_gap=statement.history_gap,
    )
    return statement


def record(db, data, source="manual confirmed"):
    acct = account(db, lock=True, account_id=data.account_id)
    if data.currency != acct.currency:
        raise DomainError("Transaction cash currency must match the selected account")
    values = data.model_dump(exclude={"idempotency_key"})
    values["account_id"] = acct.id
    payload_hash = digest(values)
    existing = db.scalar(
        select(Ledger).where(Ledger.idempotency_key == data.idempotency_key)
    )
    if existing:
        if existing.payload_hash != payload_hash:
            raise DomainError(
                "Idempotency key already used with different transaction data"
            )
        return existing
    base = db.scalar(select(Baseline).where(Baseline.account_id == acct.id))
    first_statement = db.scalar(
        select(AccountStatement)
        .where(AccountStatement.account_id == acct.id)
        .order_by(AccountStatement.as_of)
        .limit(1)
    )
    origin = base or first_statement
    if origin and data.executed_at <= origin.as_of:
        raise DomainError(
            "Transaction overlaps the opening snapshot; do not count earlier records twice"
        )
    if data.executed_at > now() + timedelta(seconds=5):
        raise DomainError("Record executions only after they actually occurred")
    if data.reference and db.scalar(
        select(Ledger.id).where(
            Ledger.account_id == acct.id, Ledger.reference == data.reference
        )
    ):
        raise DomainError("Duplicate broker reference in this account")
    sec = security(db, data.symbol, create=True) if data.symbol else None
    if (data.recommendation_id or data.order_id) and (not sec or data.kind not in ("BUY", "SELL")):
        raise DomainError("Only an actual buy/sell fill can link an approved action")
    order = db.get(BrokerOrder, data.order_id) if data.order_id else None
    linked_intent = db.get(OrderIntent, order.intent_id) if order and order.intent_id else None
    recommendation_id = data.recommendation_id or (
        linked_intent.recommendation_id if linked_intent else None
    )
    rec = (
        db.get(Recommendation, recommendation_id)
        if recommendation_id
        else None
    )
    if recommendation_id:
        intent = db.scalar(
            select(OrderIntent).where(
                OrderIntent.recommendation_id == recommendation_id
            )
        )
        if (
            not rec
            or not intent
            or rec.account_id != acct.id
            or rec.security_id != sec.id
            or intent.side != data.kind
        ):
            raise DomainError("Fill must match an approved action in this account")
        withdrawn = db.scalar(
            select(Decision).where(
                Decision.recommendation_id == rec.id, Decision.status == "REJECTED"
            ).order_by(Decision.created_at.desc()).limit(1)
        )
        if rec.status == "REJECTED" and (
            not withdrawn or data.executed_at > withdrawn.created_at
        ):
            raise DomainError("Fill execution follows withdrawal of the approved action")
        filled = sum(
            (
                l.quantity
                for l in db.scalars(
                    select(Ledger)
                    .join(Fill)
                    .where(
                        Fill.recommendation_id == rec.id,
                        Ledger.id.not_in(select(Correction.ledger_id)),
                    )
                )
            ),
            ZERO,
        )
        if filled + data.quantity > intent.quantity:
            raise DomainError("Fill exceeds remaining approved quantity")
    if data.order_id:
        if (
            not order
            or order.account_id != acct.id
            or not sec
            or order.security_id != sec.id
            or order.side != data.kind
        ):
            raise DomainError("Fill does not match this account/order/security")
        if rec and order.intent_id:
            linked_intent = db.get(OrderIntent, order.intent_id)
            if linked_intent.recommendation_id != rec.id:
                raise DomainError("Order and fill link different approved actions")
        if order.status not in ("WORKING", "PARTIAL"):
            closed = db.scalar(select(AuditEvent).where(
                AuditEvent.event == "broker_order.status", AuditEvent.entity_id == order.id,
                AuditEvent.data["status"].as_string().in_(["CANCELLED", "EXPIRED"]),
            ).order_by(AuditEvent.created_at.desc()).limit(1))
            boundaries = ([closed.created_at] if closed else []) + (
                [order.expires_at] if order.status == "EXPIRED" and order.expires_at else []
            )
            if order.status not in ("CANCELLED", "EXPIRED") or not boundaries or data.executed_at > min(boundaries):
                raise DomainError("Order is not open for another fill; a late-recorded fill needs execution before its recorded closure")
        if data.executed_at < order.placed_at:
            raise DomainError("Fill execution precedes order placement")
        filled = sum(
            (
                row.quantity
                for row in db.scalars(
                    select(Ledger)
                    .join(Fill)
                    .where(
                        Fill.order_id == order.id,
                        Ledger.id.not_in(select(Correction.ledger_id)),
                    )
                )
            ),
            ZERO,
        )
        if filled + data.quantity > order.quantity:
            raise DomainError("Fill exceeds the remaining order quantity")
    fx = data.fx_rate or Decimal(1)
    if (
        sec
        and data.kind in ("BUY", "SELL")
        and sec.currency != acct.currency
        and data.fx_rate is None
    ):
        raise DomainError(
            f"Enter the actual {sec.currency}/{acct.currency} execution FX rate from your statement"
        )
    if sec and sec.currency == acct.currency and fx != 1:
        raise DomainError("Same-currency fills use FX rate 1")
    settled_price = (data.price * fx).quantize(UNIT, rounding=ROUND_HALF_UP)
    if data.settlement_amount is not None:
        expected = data.quantity * settled_price + (
            data.fee if data.kind == "BUY" else -data.fee
        )
        if data.kind not in ("BUY", "SELL") or abs(
            data.settlement_amount - expected
        ) > Decimal(".02"):
            raise DomainError(
                "Net settlement is inconsistent with quantity, execution price, actual FX and fees"
            )
    row = Ledger(
        account_id=acct.id,
        security_id=sec.id if sec else None,
        kind=data.kind,
        executed_at=data.executed_at,
        quantity=data.quantity,
        price=settled_price,
        execution_price=data.price if sec else None,
        execution_currency=sec.currency if sec else None,
        fx_rate=fx if sec else None,
        settlement_amount=data.settlement_amount,
        amount=data.amount,
        fee=data.fee,
        currency=acct.currency,
        source=source,
        reference=data.reference,
        idempotency_key=data.idempotency_key,
        payload_hash=payload_hash,
        note=data.note,
    )
    db.add(row)
    db.flush()
    ledger_state(db, account_id=acct.id)
    db.execute(
        delete(Snapshot).where(
            Snapshot.account_id == acct.id, Snapshot.session >= data.executed_at.date()
        )
    )
    if data.kind in ("BUY", "SELL"):
        db.add(
            Fill(
                ledger_id=row.id,
                order_id=order.id if order else None,
                recommendation_id=rec.id if rec else None,
            )
        )
        db.flush()
    if rec and data.kind == "BUY" and rec.validation.get("stop") is not None:
        db.add(
            PositionPlan(
                account_id=acct.id,
                security_id=sec.id,
                trade_ref=row.id,
                stop=Decimal(str(rec.validation["stop"])),
                override=False,
                frozen_terms=dict(
                    recommendation_id=rec.id,
                    run_id=rec.run_id,
                    strategy_id=rec.strategy_id,
                    approved_ticket=rec.validation,
                    actual_execution=dict(
                        quantity=str(row.quantity),
                        price=str(data.price),
                        currency=sec.currency,
                        fx_rate=str(fx),
                        fee=str(row.fee),
                    ),
                    rule="POSITION_100_4ATR",
                ),
            )
        )
    if order:
        total = sum(
            (
                r.quantity
                for r in db.scalars(
                    select(Ledger)
                    .join(Fill)
                    .where(
                        Fill.order_id == order.id,
                        Ledger.id.not_in(select(Correction.ledger_id)),
                    )
                )
            ),
            ZERO,
        )
        order.status = "FILLED" if total == order.quantity else (
            order.status if order.status in ("CANCELLED", "EXPIRED") else "PARTIAL"
        )
    audit(
        db,
        "transaction.recorded",
        row.id,
        account_id=acct.id,
        kind=row.kind,
        source=source,
    )
    return row


def correct(db, identifier, reason):
    row = db.get(Ledger, identifier)
    if not row or len(reason.strip()) < 5:
        raise DomainError("Existing transaction and a correction reason required")
    account(db, lock=True, account_id=row.account_id)
    if db.scalar(select(Correction.id).where(Correction.ledger_id == identifier)):
        raise DomainError("Transaction is already reversed")
    db.add(Correction(ledger_id=identifier, reason=reason))
    db.flush()
    ledger_state(db, account_id=row.account_id)
    db.execute(
        delete(Snapshot).where(
            Snapshot.account_id == row.account_id,
            Snapshot.session >= row.executed_at.date(),
        )
    )
    fill = db.scalar(select(Fill).where(Fill.ledger_id == identifier))
    if fill and fill.order_id:
        linked = db.get(BrokerOrder, fill.order_id)
        if linked.status not in ("CANCELLED", "EXPIRED"):
            linked.status = (
                "PARTIAL"
                if db.scalar(
                    select(Fill.id)
                    .join(Ledger)
                    .where(
                        Fill.order_id == linked.id,
                        Ledger.id.not_in(select(Correction.ledger_id)),
                    )
                )
                else "WORKING"
            )
    audit(
        db, "transaction.reversed", identifier, account_id=row.account_id, reason=reason
    )


def fx_rate(db, base, quote, at=None):
    if base == quote:
        return Decimal(1)
    row = db.scalar(select(FxRate).where(FxRate.base == base, FxRate.quote == quote))
    stamp = at or now()
    if row and stamp - timedelta(days=5) <= row.as_of <= stamp:
        return row.rate
    inverse = db.scalar(
        select(FxRate).where(FxRate.base == quote, FxRate.quote == base)
    )
    return (
        Decimal(1) / inverse.rate
        if inverse and stamp - timedelta(days=5) <= inverse.as_of <= stamp
        else None
    )


def reference(db, sec, at=None):
    from .market import completed_session

    bar_query = select(Bar).where(Bar.security_id == sec.id)
    expected = completed_session(sec=sec)
    if at:
        if sec.asset_class == "CRYPTO":
            expected = at.date() - timedelta(days=1)
        else:
            import exchange_calendars as xc
            import pandas as pd

            cal = xc.get_calendar(
                sec.exchange if sec.exchange in ("XTSE", "XNYS", "XNAS") else "XTSE"
            )
            dates = cal.sessions_in_range(
                pd.Timestamp(at.date() - timedelta(days=15)), pd.Timestamp(at.date())
            )
            expected = [
                d.date() for d in dates if cal.session_close(d).to_pydatetime() <= at
            ][-1]
        bar_query = bar_query.where(Bar.session <= expected)
    bar = db.scalar(bar_query.order_by(Bar.session.desc()).limit(1))
    quote = (
        db.scalar(select(Quote).where(Quote.security_id == sec.id)) if not at else None
    )
    if quote and now() - timedelta(minutes=30) <= quote.as_of <= now() + timedelta(
        minutes=2
    ):
        return dict(
            price=quote.price,
            as_of=quote.as_of,
            session=bar.session if bar else None,
            stale=False,
            source="Delayed Yahoo reference",
            source_url=quote.source_url,
        )
    return dict(
        price=bar.close if bar else None,
        as_of=bar.session if bar else None,
        session=bar.session if bar else None,
        stale=not bar or bar.session != expected,
        source=bar.source if bar else "Missing daily close",
        source_url=(
            f"https://api.kraken.com/0/public/OHLC?pair={('XBT' if sec.symbol.split('-')[0]=='BTC' else sec.symbol.split('-')[0])+sec.currency}&interval=1440"
            if bar and bar.source.startswith("Kraken")
            else f"https://finance.yahoo.com/quote/{sec.symbol}/history/"
        ),
    )


def sleeve(sec, policy):
    return (
        "CRYPTO"
        if sec.asset_class == "CRYPTO"
        else (
            "CORE"
            if sec.asset_class == "ETF" and sec.symbol in policy.core_symbols
            else "ACTIVE"
        )
    )


def portfolio(db, at=None, account_id=None):
    from .management import management_state

    acct = account(db, account_id=account_id)
    state = ledger_state(db, at=at, account_id=acct.id)
    policy = settings(db)
    plans = {
        p.security_id: p
        for p in db.scalars(
            select(PositionPlan)
            .where(
                PositionPlan.account_id == acct.id,
                PositionPlan.trade_ref.not_in(select(Correction.ledger_id)),
            )
            .order_by(PositionPlan.created_at)
        )
    }
    holdings = []
    invested = ZERO
    unrealized = ZERO
    complete = True
    for key, pos in state["positions"].items():
        if not pos["quantity"]:
            continue
        sec = db.get(Security, key)
        ref = reference(db, sec, at)
        fx = fx_rate(db, sec.currency, acct.currency, at)
        px = ref["price"] * fx if ref["price"] is not None and fx is not None else None
        value = pos["quantity"] * px if px is not None else None
        gain = (
            value - pos["cost"]
            if value is not None and pos["cost"] is not None
            else None
        )
        complete = complete and value is not None
        if value is not None:
            invested += value
        unrealized = None if gain is None or unrealized is None else unrealized + gain
        plan = plans.get(key)
        overridden = override_active(
            db, key, plan.frozen_terms if plan else None, acct.id
        )
        holdings.append(
            dict(
                account_id=acct.id,
                account_name=acct.name,
                security_id=key,
                symbol=sec.symbol,
                name=sec.name,
                quantity=pos["quantity"],
                average_cost=(
                    pos["cost"] / pos["quantity"] if pos["cost"] is not None else None
                ),
                cost_basis=pos["cost"],
                price=ref["price"],
                price_in_account_currency=px,
                price_session=ref["session"],
                price_as_of=ref["as_of"],
                price_source=ref["source"],
                source_url=ref["source_url"],
                currency=sec.currency,
                account_currency=acct.currency,
                market_value=value,
                unrealized=gain,
                stale=ref["stale"] or fx is None,
                sleeve=sleeve(sec, policy),
                sector=sec.sector,
                asset_class=sec.asset_class,
                risk_status=(
                    "User override"
                    if overridden
                    else (
                        "Long-term allocation"
                        if sleeve(sec, policy) == "CORE"
                        else "Verify protection"
                    )
                ),
                plan=plan.frozen_terms if plan else None,
            )
        )
        if not at:
            management = management_state(db, acct, sec, held=holdings[-1], ref=ref)
            holdings[-1]["management_state"] = management
            holdings[-1]["risk_status"] = (
                "Management review required" if management["review_required"]
                else "User override" if management["overridden"]
                else "Long-term allocation" if sleeve(sec, policy) == "CORE"
                else "Verify protection"
            )
    baseline = state["baseline"]
    statement = state["statement"]
    source = statement or baseline
    verification = db.scalar(
        select(Reconciliation)
        .where(Reconciliation.account_id == acct.id, Reconciliation.as_of <= (at or now()))
        .order_by(Reconciliation.as_of.desc())
        .limit(1)
    )
    as_of = source.as_of if source else None
    reported_equity = source.reported_equity if source else None
    orders_checked = bool(statement and statement.orders_verified)
    verified = bool(
        statement
        and statement.orders_verified
        and statement.as_of >= now() - timedelta(hours=24)
        and statement.cash == state["cash"]
    )
    if verification and (as_of is None or verification.as_of > as_of):
        as_of = verification.as_of
        reported_equity = verification.reported_equity
        orders_checked = verification.orders_verified
        verified = (
            verification.positions_match
            and verification.orders_verified
            and verification.as_of >= now() - timedelta(hours=24)
            and verification.reported_cash == state["cash"]
        )
    if verified and db.scalar(
        select(Ledger.id).where(
            Ledger.account_id == acct.id,
            Ledger.executed_at > as_of,
            Ledger.id.not_in(select(Correction.ledger_id)),
        )
    ):
        verified = False
    orders_verified = bool(orders_checked and as_of and as_of >= now() - timedelta(hours=24))
    prior_total_statement = db.scalar(select(AccountStatement).where(
        AccountStatement.account_id == acct.id, AccountStatement.as_of <= (at or now()),
        AccountStatement.reported_equity.is_not(None),
    ).order_by(AccountStatement.as_of.desc()).limit(1))
    prior_total_verification = db.scalar(select(Reconciliation).where(
        Reconciliation.account_id == acct.id, Reconciliation.as_of <= (at or now()),
        Reconciliation.reported_equity.is_not(None),
    ).order_by(Reconciliation.as_of.desc()).limit(1))
    reported_candidates = [row for row in (baseline, prior_total_statement, prior_total_verification) if row and row.reported_equity is not None]
    previous_total = max(reported_candidates, key=lambda row: row.as_of) if reported_candidates else None
    nav = invested + state["cash"] if complete and state["cash"] is not None else None
    for holding in holdings:
        holding["allocation"] = (
            holding["market_value"] / nav
            if nav and holding["market_value"] is not None
            else None
        )
    warnings = []
    if state["cash"] is None:
        warnings.append("Opening cash is unknown; add a dated account snapshot.")
    elif state["cash"] < 0:
        warnings.append(
            "Cash is negative. Reconcile funding and confirmed transactions."
        )
    if not verified:
        warnings.append(
            "Update the account snapshot or verification before approving a new trade."
        )
    if any(h["stale"] for h in holdings):
        warnings.append("Some reference prices or FX observations are missing/stale.")
    if any(h.get("management_state", {}).get("requires_resolution") for h in holdings):
        warnings.append("A frozen position commitment has triggered. Record a management decision or explicit override; observed levels do not imply a broker fill.")
    if not acct.history_complete or state["history_gap"]:
        warnings.append(
            "Historical cash flows are incomplete. Returns across unknown flows remain unavailable."
        )
    return dict(
        account_id=acct.id,
        account_name=acct.name,
        account_type=acct.account_type,
        broker=acct.broker,
        strategy_profile=acct.strategy_profile,
        fractional_shares=acct.fractional_shares,
        execution_fee_rate=acct.execution_fee_rate,
        currency=acct.currency,
        cash=state["cash"],
        cash_verified=verified,
        orders_verified=orders_verified,
        order_verification_as_of=as_of if orders_checked else None,
        market_value=nav,
        invested=invested if complete else None,
        unrealized=unrealized,
        realized_since_baseline=state["realized"],
        dividends_since_baseline=state["dividends"],
        fees=state["fees"],
        net_contributions_since_baseline=state["net_contributions"],
        confirmed_equity=reported_equity,
        confirmed_equity_as_of=as_of if reported_equity is not None else None,
        last_reported_equity=previous_total.reported_equity if previous_total else None,
        last_reported_equity_as_of=previous_total.as_of if previous_total else None,
        confirmed_at=as_of,
        holdings=holdings,
        warnings=warnings,
        history_complete=acct.history_complete and not state["history_gap"],
        source=source.source if source else None,
        performance=performance(db, acct, nav),
    )


def overview(db, account_id=None):
    from .performance import measurement_summary

    rows = list(db.scalars(select(Account).order_by(Account.created_at)))
    views = [
        portfolio(db, account_id=a.id)
        for a in rows
        if not account_id or a.id == account_id
    ]
    if account_id and not views:
        raise DomainError("Account not found")
    totals = {
        key: ZERO
        for key in (
            "market_value",
            "cash",
            "invested",
            "unrealized",
            "realized_since_baseline",
            "dividends_since_baseline",
        )
    }
    for view in views:
        rate = fx_rate(db, view["currency"], "CAD")
        view["reporting_value"] = (
            view["market_value"] * rate
            if rate is not None and view["market_value"] is not None
            else None
        )
        for key in totals:
            if totals[key] is None:
                continue
            value = view[key]
            totals[key] = (
                totals[key] + value * rate
                if value is not None and rate is not None
                else None
            )
    issues = list(db.scalars(select(Issue).where(Issue.resolved_at.is_(None))))
    resolved = list(db.scalars(select(Issue).where(Issue.resolved_at.is_not(None))
        .order_by(Issue.resolved_at.desc()).limit(50)))
    return dict(
        accounts=views,
        holdings=[h for v in views for h in v["holdings"]],
        totals=totals,
        reporting_currency="CAD",
        performance_summary=measurement_summary(db, views),
        issues=[
            dict(
                id=i.id, account_id=i.account_id, code=i.code, description=i.description
            )
            for i in issues
            if not account_id or i.account_id in (None, account_id)
        ],
        resolved_issue_dispositions=[dict(id=i.id, account_id=i.account_id, code=i.code,
            resolution=i.resolution, resolved_at=i.resolved_at,
            scope="Dated current-state disposition; historical unknowns are not invented or erased")
            for i in resolved if not account_id or i.account_id in (None, account_id)],
        needs_attention=sum(len(v["warnings"]) for v in views) + len(issues)
            + sum(bool(h.get("management_state", {}).get("review_required")) for v in views for h in v["holdings"]),
    )


def performance(db, acct, nav):
    from .performance import performance as measure

    return measure(db, acct, nav)
