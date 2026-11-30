"""Frozen commitments and observed triggers, independent of the AI action."""

from decimal import Decimal, InvalidOperation
from sqlalchemy import select
from ..core import now, digest, DomainError
from datetime import timedelta
from ..models import AccountStatement, AuditEvent, Bar, BrokerOrder, Correction, Decision, PositionPlan, Recommendation, Reconciliation, ManagementAmendment, Ledger, Baseline, Fill
from .market import completed_session


def latest_human_decision(db, account_id, security_id):
    row = db.execute(
        select(Decision, Recommendation).join(Recommendation).where(
            Recommendation.account_id == account_id,
            Recommendation.security_id == security_id,
            Decision.status.in_(["APPROVED", "REJECTED", "DEFERRED"]),
        ).order_by(Decision.created_at.desc(), Decision.id.desc()).limit(1)
    ).first()
    if not row:
        return None
    decision, rec = row
    return dict(
        recommendation_id=rec.id, action=rec.action, status=decision.status,
        reason=decision.reason, decided_at=decision.created_at.isoformat(),
    )


def _positive(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and result > 0 else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def position_lifecycle(db, acct, sec, plan):
    """Confirmations do not start a new position; actual share activity does."""
    trade = db.scalar(select(Ledger).where(
        Ledger.account_id == acct.id, Ledger.security_id == sec.id,
        Ledger.kind.in_(["BUY", "SELL", "TRANSFER_IN", "TRANSFER_OUT", "SPLIT"]),
        Ledger.id.not_in(select(Correction.ledger_id)),
    ).order_by(Ledger.executed_at.desc(), Ledger.created_at.desc(), Ledger.id.desc()).limit(1))
    correction = db.scalar(select(Correction).join(Ledger, Correction.ledger_id == Ledger.id).where(
        Ledger.account_id == acct.id, Ledger.security_id == sec.id,
        Ledger.kind.in_(["BUY", "SELL", "TRANSFER_IN", "TRANSFER_OUT", "SPLIT"]),
    ).order_by(Correction.created_at.desc(), Correction.id.desc()).limit(1))
    gap = db.scalar(select(AccountStatement).where(
        AccountStatement.account_id == acct.id, AccountStatement.history_gap.is_(True),
    ).order_by(AccountStatement.as_of.desc(), AccountStatement.id.desc()).limit(1))
    base = db.scalar(select(Baseline.id).where(Baseline.account_id == acct.id))
    return digest([acct.id, sec.id, plan.id if plan else None,
                   trade.id if trade else None, correction.id if correction else None,
                   gap.id if gap else base])


def amendment_dict(row):
    if row is None:
        return None
    return dict(id=row.id, created_at=row.created_at.isoformat(), decision=row.decision,
        purpose=row.purpose, horizon=row.horizon, stop=row.stop, stop_basis=row.stop_basis,
        exit_policy=row.exit_policy, target=row.target, review_at=row.review_at.isoformat(),
        reason=row.reason, policy_exception=row.policy_exception,
        lifecycle_key=row.lifecycle_key, plan_id=row.plan_id)


def management_state(db, acct, sec, held=None, ref=None):
    """Expose review obligations without creating or inferring a trade.

    ``held`` is a holding from portfolio(); callers provide it to distinguish
    current ownership from historical plans. ``ref`` is an optional reference().
    """
    from .portfolio import reference

    ref = ref or reference(db, sec)
    plan = db.scalar(
        select(PositionPlan).where(
            PositionPlan.account_id == acct.id, PositionPlan.security_id == sec.id,
            PositionPlan.trade_ref.not_in(select(Correction.ledger_id)),
        ).order_by(PositionPlan.created_at.desc(), PositionPlan.id.desc()).limit(1)
    )
    terms = plan.frozen_terms if plan else {}
    lifecycle_key = position_lifecycle(db, acct, sec, plan)
    latest_override = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event == "position.override", AuditEvent.entity_id == sec.id,
            (AuditEvent.account_id == acct.id) | AuditEvent.account_id.is_(None),
        ).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1)
    )
    # A new explicitly linked purchase starts a new plan lifecycle. An older
    # override must not silently carry over from a previous position.
    if latest_override and plan and terms.get("recommendation_id") and latest_override.created_at < plan.created_at:
        latest_override = None
        overridden = bool(plan.override)
    else:
        overridden = bool(latest_override.data.get("active")) if latest_override else bool(
            (plan and plan.override) or "USER OVERRIDE" in str(terms).upper()
        )
    stop_text = str(terms.get("Current stop (type)", terms.get("Initial stop", ""))).lower()
    typed = str(terms.get("stop_trigger", terms.get("stop_basis", ""))).upper()
    basis = (
        "COMPLETED_CLOSE" if typed in ("COMPLETED_CLOSE", "CLOSE") or "close-based" in stop_text or "close <" in stop_text
        else "PRICE" if typed in ("STOP_MARKET", "PRICE", "INTRADAY") or "stop-market" in stop_text or str(terms.get("rule", "")).startswith("POSITION_")
        else "UNKNOWN"
    )
    expected = completed_session(sec=sec)
    completed_close = db.scalar(select(Bar.close).where(Bar.security_id == sec.id, Bar.session == expected))
    stop = plan.stop if plan else None
    stop_price = completed_close if basis == "COMPLETED_CLOSE" else ref.get("price")
    stop_confirmed = bool(
        stop is not None and stop_price is not None and basis != "UNKNOWN"
        and (basis == "COMPLETED_CLOSE" or not ref.get("stale", True))
        and (stop_price < stop if basis == "COMPLETED_CLOSE" else stop_price <= stop)
    )
    fixed = bool(
        terms.get("target_is_exit") is True or terms.get("exit_policy") == "FIXED_TARGET"
        or "CAPTURE" in [mode.strip() for mode in str(terms.get("Role / route / mode", "")).upper().split("/")]
    )
    ticket = terms.get("approved_ticket") or {}
    target = _positive(ticket.get("target", terms.get("target", terms.get("T1"))))
    target_reached = bool(
        fixed and target and ref.get("price") is not None and not ref.get("stale", True)
        and ref["price"] >= target
    )
    frozen = dict(stop=stop, basis=basis, target=target, fixed=fixed,
                  stop_breached=stop_confirmed, target_reached=target_reached)
    amendment = db.scalar(select(ManagementAmendment).where(
        ManagementAmendment.account_id == acct.id,
        ManagementAmendment.security_id == sec.id,
        ManagementAmendment.lifecycle_key == lifecycle_key,
    ).order_by(ManagementAmendment.created_at.desc(), ManagementAmendment.id.desc()).limit(1)) if held else None
    # An explicit subsequent override is a new decision requiring review, not
    # something an earlier amendment can silently defeat.
    if amendment and latest_override and latest_override.created_at > amendment.created_at:
        amendment = None
    prior_lifecycle = db.scalar(select(ManagementAmendment.id).where(
        ManagementAmendment.account_id == acct.id, ManagementAmendment.security_id == sec.id,
        ManagementAmendment.plan_id == (plan.id if plan else None),
        ManagementAmendment.lifecycle_key != lifecycle_key,
    ).limit(1)) if held and not amendment else None
    if amendment:
        if amendment.decision == "RETAIN":
            stop, basis = amendment.stop, amendment.stop_basis
            if amendment.exit_policy != "FOLLOW_FROZEN":
                target, fixed = amendment.target, amendment.exit_policy == "FIXED_TARGET"
            overridden = amendment.policy_exception
        else:
            # FOLLOW_FROZEN / EXIT_REVIEW explicitly end an old continuation
            # exception. A later recommendation and owner approval are separate.
            overridden = False
        stop_price = completed_close if basis == "COMPLETED_CLOSE" else ref.get("price")
        stop_confirmed = bool(stop is not None and stop_price is not None and basis in ("PRICE", "COMPLETED_CLOSE")
            and (basis == "COMPLETED_CLOSE" or not ref.get("stale", True))
            and (stop_price < stop if basis == "COMPLETED_CLOSE" else stop_price <= stop))
        target_reached = bool(fixed and target and ref.get("price") is not None
            and not ref.get("stale", True) and ref["price"] >= target)
    orders = list(db.scalars(select(BrokerOrder).where(
        BrokerOrder.account_id == acct.id, BrokerOrder.security_id == sec.id,
        BrokerOrder.side == "SELL", BrokerOrder.status.in_(["WORKING", "PARTIAL"]),
    )))
    confirmations = [row for row in (
        db.scalar(select(Reconciliation).where(Reconciliation.account_id == acct.id).order_by(Reconciliation.as_of.desc()).limit(1)),
        db.scalar(select(AccountStatement).where(AccountStatement.account_id == acct.id).order_by(AccountStatement.as_of.desc()).limit(1)),
    ) if row]
    confirmation = max(confirmations, key=lambda row: row.as_of) if confirmations else None
    orders_confirmed = bool(
        confirmation and confirmation.orders_verified
        and now() - timedelta(hours=24) <= confirmation.as_of <= now()
    )
    broker_stop = max((o.stop_price for o in orders if o.order_type == "STOP_MARKET" and o.stop_price is not None), default=None)
    broker_stop_reached = bool(
        broker_stop is not None and ref.get("price") is not None and not ref.get("stale", True)
        and ref["price"] <= broker_stop
    )
    if amendment and amendment.decision == "RETAIN" and overridden and stop is not None:
        # Dated policy alone is not broker protection. A confirmed protective
        # order that covers the whole position can restore protection credit.
        def actual_remaining(order):
            filled = sum((row.quantity for row in db.scalars(select(Ledger).join(Fill).where(
                Fill.order_id == order.id, Ledger.kind == "SELL",
                Ledger.id.not_in(select(Correction.ledger_id))))), Decimal(0))
            return max(Decimal(0), order.quantity - filled)

        protected = any(o.status == "WORKING" and o.order_type == "STOP_MARKET"
            and o.stop_price is not None and o.stop_price >= stop
            and actual_remaining(o) >= held["quantity"]
            and confirmation and confirmation.as_of >= o.created_at
            and (not isinstance(confirmation, Reconciliation) or confirmation.positions_match)
            and ref.get("price") is not None and not ref.get("stale", True)
            and ref["price"] > o.stop_price for o in orders)
        if protected and orders_confirmed:
            overridden = False
    ambiguity = []
    if plan and stop is not None and basis == "UNKNOWN":
        ambiguity.append("Frozen stop trigger type is unconfirmed")
    if fixed and target is None:
        ambiguity.append("Frozen fixed exit has no valid target")
    if not amendment and "unknown" in stop_text and not orders_confirmed and not orders:
        ambiguity.append("Legacy broker placement/fill status requires confirmation")
    triggers = []
    if held:
        if stop_confirmed:
            triggers.append("FROZEN_STOP")
        if target_reached:
            triggers.append("FIXED_TARGET")
        if broker_stop_reached:
            triggers.append("BROKER_STOP_REVIEW")
    required = bool(held and triggers and not overridden)
    reasons = []
    if held:
        if amendment:
            if amendment.review_at <= now():
                reasons.append("The dated management review is due")
            if amendment.decision == "EXIT_REVIEW":
                reasons.append("Review the requested exit and any actual broker execution")
            if triggers:
                reasons.append("A current stop or fixed-exit condition requires review")
            if ambiguity:
                reasons.extend(ambiguity)
            if amendment.exit_policy == "REVIEW" and target is not None and ref.get("price") is not None and not ref.get("stale", True) and ref["price"] >= target:
                reasons.append("The approved profit-review level has been reached")
        else:
            if prior_lifecycle:
                reasons.append("Review the management terms after the recorded position or correction change")
            if overridden:
                reasons.append("Record a dated decision for the active position override")
            if triggers:
                reasons.append("Resolve the observed stop or fixed-exit condition")
            reasons.extend(ambiguity)
            if not plan and held.get("sleeve") in ("ACTIVE", "CRYPTO"):
                reasons.append("Record the position purpose, horizon and prospective management terms")
    human = latest_human_decision(db, acct.id, sec.id)
    review_id = digest([acct.id, sec.id, lifecycle_key, amendment.id if amendment else None,
        latest_override.id if latest_override else None, sorted(triggers), sorted(ambiguity),
        str(held.get("quantity")) if held else None,
        (human or {}).get("recommendation_id"), (human or {}).get("decided_at")])
    return dict(
        status=("NO_POSITION" if not held else "MANAGED" if amendment and not reasons else "OVERRIDE_REVIEW" if overridden else "TRIGGER_REVIEW" if required else "PLAN_REVIEW" if ambiguity else "MONITOR"),
        plan_id=plan.id if plan else None, frozen_terms=terms,
        lifecycle_key=lifecycle_key, review_id=review_id,
        current_amendment=amendment_dict(amendment),
        review_required=bool(reasons), reasons=list(dict.fromkeys(reasons)),
        review_at=amendment.review_at.isoformat() if amendment else None,
        frozen_stop=frozen["stop"], frozen_stop_basis=frozen["basis"],
        frozen_target=frozen["target"], frozen_target_is_exit=frozen["fixed"],
        original_stop_breached=frozen["stop_breached"], original_target_reached=frozen["target_reached"],
        stop=stop, stop_trigger_basis=basis, stop_trigger_price=stop_price,
        stop_trigger_session=expected.isoformat() if basis == "COMPLETED_CLOSE" else ref.get("session"),
        frozen_stop_breached=stop_confirmed, broker_stop=broker_stop,
        broker_stop_breached=broker_stop_reached, target=target,
        working_sell_orders=[dict(id=order.id, status=order.status, order_type=order.order_type,
                                  quantity=order.quantity, stop_price=order.stop_price) for order in orders],
        orders_verified=orders_confirmed,
        order_verification_as_of=confirmation.as_of if orders_confirmed else None,
        target_is_exit=fixed, target_reached=target_reached,
        triggers=triggers, requires_resolution=required, ambiguity=ambiguity,
        overridden=overridden,
        override=(dict(active=overridden, reason=amendment.reason, as_of=amendment.created_at.isoformat(),
            source="Current management amendment", amendment_id=amendment.id) if amendment else
            dict(active=bool(latest_override.data.get("active")), reason=latest_override.data.get("reason"), as_of=latest_override.created_at.isoformat()) if latest_override else dict(active=True, source="Frozen legacy terms; date unknown") if overridden else None),
        original_override=(dict(active=bool(latest_override.data.get("active")),
            reason=latest_override.data.get("reason"), as_of=latest_override.created_at.isoformat()) if latest_override else None),
        latest_human_decision=human,
        observed_at=now().isoformat(),
        note="Observed levels require a documented management decision. A touched level never records an order or fill.",
    )


def record_amendment(db, sec, data):
    """Record policy only. Never infer an order, protection or execution."""
    from .common import account, audit
    from .portfolio import portfolio

    acct = account(db, lock=True, account_id=data.account_id)
    view = portfolio(db, account_id=acct.id)
    held = next((h for h in view["holdings"] if h["security_id"] == sec.id), None)
    if not held:
        raise DomainError("A current confirmed holding is required for a management decision")
    state = held["management_state"]
    if data.expected_review_id != state["review_id"]:
        raise DomainError("Management changed while this form was open. Refresh and review the current terms")
    if not now() < data.review_at <= now() + timedelta(days=366):
        raise DomainError("Choose a future review date within the next year")
    if data.decision == "FOLLOW_FROZEN" and not (
        state["plan_id"] and (
            (state["frozen_stop"] is not None and state["frozen_stop_basis"] in ("PRICE", "COMPLETED_CLOSE"))
            or (state["frozen_target_is_exit"] and state["frozen_target"] is not None)
        ) and not (state["frozen_target_is_exit"] and state["frozen_target"] is None)
    ):
        raise DomainError("A valid original stop or fixed-exit plan is required before following frozen terms")
    old_stop = state["stop"]
    exception = data.decision == "RETAIN" and bool(
        state["overridden"] or state["triggers"]
        or (held.get("sleeve") in ("ACTIVE", "CRYPTO") and data.stop is None)
        or (old_stop is not None and (data.stop is None or data.stop < old_stop))
        or (old_stop is not None and data.stop_basis != state["stop_trigger_basis"])
        or (state["target_is_exit"] and data.exit_policy != "FOLLOW_FROZEN"
            and (data.exit_policy != "FIXED_TARGET" or state["target"] is None or data.target > state["target"]))
    )
    if exception and not data.acknowledge_policy_exception:
        raise DomainError("Explicitly acknowledge the exception to the previous stop or fixed-exit policy")
    row = ManagementAmendment(account_id=acct.id, security_id=sec.id,
        plan_id=state["plan_id"], lifecycle_key=state["lifecycle_key"], decision=data.decision,
        purpose=data.purpose, horizon=data.horizon, stop=data.stop, stop_basis=data.stop_basis,
        exit_policy=data.exit_policy, target=data.target, review_at=data.review_at,
        reason=data.reason, policy_exception=exception, observed_triggers=state["triggers"])
    db.add(row)
    db.flush()
    audit(db, "management.amended", row.id, account_id=acct.id,
          security_id=sec.id, decision=row.decision, lifecycle_key=row.lifecycle_key,
          policy_exception=exception,
          note="Owner management decision only; no order, protection or fill was recorded")
    return row
