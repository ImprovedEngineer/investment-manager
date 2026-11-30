from pathlib import Path
from decimal import Decimal
import re
from sqlalchemy import select
from ..models import (
    Account,
    Security,
    Setting,
    StrategyVersion,
    AuditEvent,
    Recommendation,
    Decision,
)
from ..schemas import SettingsIn
from ..core import DomainError, config, digest, jsonable, now


def audit(db, event, entity=None, account_id=None, **data):
    db.add(
        AuditEvent(
            event=event, entity_id=entity, account_id=account_id, data=jsonable(data)
        )
    )


def account(db, lock=False, account_id=None):
    stmt = select(Account).order_by(Account.created_at).limit(1)
    if account_id:
        stmt = select(Account).where(Account.id == account_id)
    if lock:
        stmt = stmt.with_for_update()
    result = db.scalar(stmt)
    if result is None:
        raise DomainError("Account not found")
    return result


def symbol_name(value):
    value = value.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-=^]{0,29}", value):
        raise DomainError("Use an exact Yahoo symbol, such as VFV.TO, MSFT or BTC-CAD")
    if value.endswith((".TO", ".V", ".NE")):
        base, exchange = value.rsplit(".", 1)
        value = base.replace(".", "-") + "." + exchange
    return value


def security(db, symbol, create=False):
    symbol = symbol_name(symbol)
    result = db.scalar(select(Security).where(Security.symbol == symbol))
    if result is None and create:
        crypto = bool(re.fullmatch(r"[A-Z0-9]+-(CAD|USD)", symbol))
        result = Security(
            symbol=symbol,
            asset_class="CRYPTO" if crypto else "STOCK",
            exchange=(
                "24/7"
                if crypto
                else "XTSE" if symbol.endswith((".TO", ".V", ".NE")) else "XNYS"
            ),
            currency=(
                symbol.rsplit("-", 1)[-1]
                if crypto
                else "CAD" if symbol.endswith((".TO", ".V", ".NE")) else "USD"
            ),
        )
        db.add(result)
        db.flush()
    if result is None:
        raise DomainError(f"Add {symbol} to the watchlist or an account first")
    return result


def settings(db, lock=False):
    stmt = select(Setting).where(Setting.key == "application")
    if lock:
        stmt = stmt.with_for_update()
    return SettingsIn.model_validate(db.scalar(stmt).value)


def strategy(db):
    return db.scalar(
        select(StrategyVersion).order_by(StrategyVersion.created_at.desc()).limit(1)
    )


def save_policy(db, data):
    previous = settings(db, lock=True)
    data.universe = list(dict.fromkeys(symbol_name(s) for s in data.universe))
    data.core_symbols = list(dict.fromkeys(symbol_name(s) for s in data.core_symbols))
    db.get(Setting, "application").value = data.model_dump(mode="json")
    source = Path("/app/strategy.md").read_text(encoding="utf-8")
    operating = {
        "model", "reasoning_effort", "monthly_budget", "per_job_budget",
        "input_per_million", "output_per_million", "max_output_tokens",
        "web_search_calls", "enforce_daily_budget", "candidate_limit",
        "daily_enabled", "automatic_ai", "post_market_hour", "post_market_minute", "reason",
    }
    current_version = strategy(db)
    changed = [k for k, value in data.model_dump().items() if value != getattr(previous, k)]
    if current_version and current_version.source_text == source and all(k in operating for k in changed):
        audit(db, "settings.updated", reason=data.reason, changed_fields=changed,
              note="Operating settings do not invalidate investment approvals or create a strategy version.")
        return current_version
    version = StrategyVersion(
        content_hash=digest([source, data.model_dump(mode="json"), now()]),
        source_text=source,
        parameters=data.model_dump(mode="json"),
        reason=data.reason,
    )
    db.add(version)
    for rec in db.scalars(
        select(Recommendation).where(
            Recommendation.status.in_(
                ["VALIDATING", "PENDING_REVIEW", "DEFERRED"]
            )
        )
    ):
        db.add(
            Decision(
                recommendation_id=rec.id,
                previous_status=rec.status,
                status="SUPERSEDED",
                reason="Strategy version changed",
            )
        )
        rec.status = "SUPERSEDED"
    audit(db, "strategy.updated", reason=data.reason)
    return version


def override_active(db, security_id, frozen_terms=None, account_id=None):
    stmt = select(AuditEvent).where(
        AuditEvent.event == "position.override", AuditEvent.entity_id == security_id
    )
    if account_id:
        stmt = stmt.where(
            (AuditEvent.account_id == account_id) | (AuditEvent.account_id.is_(None))
        )
    latest = db.scalar(stmt.order_by(AuditEvent.created_at.desc()).limit(1))
    return (
        bool(latest.data["active"])
        if latest
        else "USER OVERRIDE" in str(frozen_terms or {}).upper()
    )


def initialize(db):
    current = db.get(Setting, "application")
    if current:
        if db.get(Setting, "workspace_version"):
            return
        previous = dict(current.value)
        previous.update(
            model="gpt-6.1-sol",
            reasoning_effort="high",
            input_per_million="2",
            output_per_million="10",
            max_output_tokens=32768,
            reason="Simplified multi-account advisor with GPT-6.1 Sol high reasoning",
        )
        previous["per_job_budget"] = str(
            min(Decimal(str(previous.get("monthly_budget", 25))), Decimal("2"))
        )
        previous["candidate_limit"] = 6
        previous["universe"] = list(
            dict.fromkeys(
                previous.get("universe", [])
                + ["MSFT", "GOOGL", "AMZN", "BTC-CAD", "ETH-CAD"]
            )
        )
        previous["automatic_ai"] = False
        data = SettingsIn.model_validate(previous)
        # Normalize the old row before save_policy acquires/validates its lock.
        current.value = data.model_dump(mode="json")
        save_policy(db, data)
    else:
        db.add(
            Account(
                name="Investment account",
                account_type="INVESTMENT",
                broker="",
                currency="CAD",
            )
        )
        data = SettingsIn(
            monthly_budget=config().openai_monthly_budget_usd,
            per_job_budget=min(
                config().openai_per_job_budget_usd, config().openai_monthly_budget_usd
            ),
        )
        db.add(Setting(key="application", value=data.model_dump(mode="json")))
        db.add(Setting(key="worker", value={}))
        source = Path("/app/strategy.md").read_text(encoding="utf-8")
        db.add(
            StrategyVersion(
                content_hash=digest([source, data.model_dump(mode="json")]),
                source_text=source,
                parameters=data.model_dump(mode="json"),
                reason=data.reason,
            )
        )
    # Version marker is stored separately; SettingsIn intentionally rejects arbitrary fields.
    if not db.get(Setting, "workspace_version"):
        db.add(Setting(key="workspace_version", value={"version": 3}))
    for symbol in data.universe + data.core_symbols + ["XIU.TO", "SPY"]:
        security(db, symbol, create=True)
    audit(db, "workspace.ready")
