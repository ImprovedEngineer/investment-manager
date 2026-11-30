from datetime import timedelta, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
import json
import pytest
from sqlalchemy import select
from app.core import now, DomainError, config
from app.models import *
from app.schemas import *
from app.services.common import account, security, settings, strategy
from app.services.portfolio import (
    record,
    ledger_state,
    set_baseline,
    record_statement,
    overview,
    correct,
    portfolio,
)
from app.services.recommendations import decide
from app.services.risk import validate, reservations
from app.services.research import (
    run_portfolio,
    PublicResearch,
    validate_output,
)
from app.services.jobs import enqueue
from app.services.market import completed_session
from app.test_fixtures import seed
from app.services.budgets import reserve


def entry(db, acct, kind="BUY", **values):
    return record(
        db,
        TransactionIn(
            account_id=acct.id,
            kind=kind,
            executed_at=now() - timedelta(minutes=5),
            currency=acct.currency,
            idempotency_key=str(uuid4()),
            **values,
        ),
    )


def test_multi_account_fx_and_fractional_crypto_are_separate(db):
    first = account(db)
    second = Account(
        name="Crypto",
        account_type="CRYPTO",
        strategy_profile="CRYPTO",
        fractional_shares=True,
        currency="USD",
    )
    db.add(second)
    db.flush()
    for acct in (first, second):
        set_baseline(
            db,
            BaselineIn(
                account_id=acct.id,
                as_of=now() - timedelta(days=2),
                cash=10000,
                history_complete=True,
                source="Controlled account opening",
            ),
        )
    entry(
        db,
        first,
        symbol="MSFT",
        quantity="2",
        price="100",
        fx_rate="1.4",
        fee="1",
        reference="same-broker-ref",
    )
    entry(
        db,
        second,
        symbol="BTC-USD",
        quantity=".00123456",
        price="80000",
        fee="2",
        reference="same-broker-ref",
    )
    assert ledger_state(db, account_id=first.id)["cash"] == 9719
    assert ledger_state(db, account_id=second.id)["cash"] == Decimal("9899.2352")
    with pytest.raises(DomainError, match="FX rate"):
        entry(db, first, symbol="MSFT", quantity=1, price=100)
    # Unknown cross-account FX never silently becomes 1 or zero.
    assert overview(db)["totals"]["market_value"] is None


def test_snapshot_preserves_previous_state_without_fabricating_trades(db):
    acct = account(db)
    old = now() - timedelta(days=2)
    set_baseline(
        db,
        BaselineIn(
            as_of=old,
            cash=1000,
            positions=[OpeningIn(symbol="CP.TO", quantity=3, average_cost=100)],
            source="Old dated source",
        ),
    )
    data = StatementIn(
        account_id=acct.id,
        as_of=now() - timedelta(hours=1),
        cash=500,
        positions=[OpeningIn(symbol="CP.TO", quantity=5, average_cost=110)],
        source="New supplied statement",
        orders_verified=True,
        acknowledge_history_gap=True,
    )
    statement = record_statement(db, data)
    assert record_statement(db, data).id == statement.id
    assert ledger_state(db, at=old + timedelta(hours=1))["cash"] == 1000
    assert ledger_state(db)["cash"] == 500
    assert ledger_state(db)["history_gap"]
    assert not list(db.scalars(select(Ledger)))
    assert len(list(db.scalars(select(Baseline)))) == 1
    assert len(list(db.scalars(select(AccountStatement)))) == 1


def test_replacement_snapshot_requires_explicit_gap_acknowledgement(db):
    set_baseline(
        db,
        BaselineIn(
            as_of=now() - timedelta(days=2), cash=1000, source="Controlled opening"
        ),
    )
    with pytest.raises(DomainError, match="reconstruction"):
        record_statement(
            db,
            StatementIn(
                as_of=now(),
                cash=1200,
                positions=[],
                source="Updated source",
                orders_verified=True,
            ),
        )


def test_unknown_transfer_cost_and_reversal_preserve_history(db):
    acct = account(db)
    set_baseline(
        db,
        BaselineIn(
            as_of=now() - timedelta(days=2),
            cash=0,
            source="Controlled opening",
            history_complete=True,
        ),
    )
    transfer = entry(db, acct, "TRANSFER_IN", symbol="BTC-CAD", quantity=".01", price=0)
    state = ledger_state(db)
    assert (
        state["cash"] == 0 and state["positions"][transfer.security_id]["cost"] is None
    )
    correct(db, transfer.id, "Wrong transferred quantity")
    assert ledger_state(db)["positions"] == {}
    assert db.get(Ledger, transfer.id)


def test_approval_never_fills_and_partial_fills_release_only_used_reservations(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    acct = account(db)
    rec.proposal = {**rec.proposal, "proposed_quantity": "2"}
    rec.validation = __import__("app.core", fromlist=["jsonable"]).jsonable(
        validate(
            db,
            db.get(Security, rec.security_id),
            "BUY",
            rec.proposal,
            account_id=acct.id,
        )
    )
    decide(db, rec.id, DecisionIn(decision="APPROVED"))
    assert ledger_state(db)["cash"] == 10000
    assert not list(db.scalars(select(Fill)))
    assert reservations(db, acct.id)[0][1] == Decimal("200.6")
    row = entry(
        db, acct, symbol="CP.TO", quantity=1, price=100, fee=0, recommendation_id=rec.id
    )
    assert ledger_state(db)["cash"] == 9900
    assert reservations(db, acct.id)[0][1] == Decimal("100.3")
    entry(db, acct, symbol="CP.TO", quantity=1, price=101, recommendation_id=rec.id)
    assert reservations(db, acct.id) == []
    with pytest.raises(DomainError, match="remaining approved"):
        entry(db, acct, symbol="CP.TO", quantity=1, price=100, recommendation_id=rec.id)
    correct(db, row.id, "Wrong execution recorded")
    assert reservations(db, acct.id)[0][1] == Decimal("100.3")


def test_stale_broker_verification_blocks_trade_but_allows_hold(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    sec = db.get(Security, rec.security_id)
    for r in db.scalars(select(Reconciliation)):
        r.as_of = now() - timedelta(days=2)
    assert not validate(db, sec, "BUY", rec.proposal)["eligible"]
    assert validate(db, sec, "HOLD", rec.proposal)["eligible"]


def test_strategy_change_blocks_old_approval(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    db.add(
        StrategyVersion(
            content_hash=str(uuid4()),
            source_text="Reviewed change",
            parameters={},
            reason="Test change",
        )
    )
    db.flush()
    with pytest.raises(DomainError, match="Strategy changed"):
        decide(db, rec.id, DecisionIn(decision="APPROVED"))


def test_jobs_deduplicate_active_run_and_reject_reused_key_across_accounts(db):
    key = str(uuid4())
    job = enqueue(db, JobIn(idempotency_key=key))
    assert enqueue(db, JobIn(idempotency_key=str(uuid4()))).id == job.id
    with pytest.raises(DomainError, match="different parameters"):
        enqueue(db, JobIn(idempotency_key=key, account_id="different"))


def test_budget_reservation_is_conservative_and_not_replayed(db):
    usage = reserve(db, "same-request", None, 10000)
    assert usage.reserved_usd >= Decimal(".32768")
    with pytest.raises(DomainError, match="outcome"):
        reserve(db, "same-request", None, 10000)
    with pytest.raises(DomainError, match="budget"):
        reserve(db, "huge-request", None, 2000000)


class FakeClient:
    def __init__(self, invalid=False, incomplete=False):
        self.calls = []
        self.invalid = invalid
        self.incomplete = incomplete
        self.responses = self

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["text_format"] is PublicResearch:
            result = PublicResearch(
                findings=[
                    Claim(
                        text="Controlled source",
                        source_url="https://example.com/primary",
                        inference=False,
                    )
                ],
                gaps=["Controlled coverage gap"],
            )
        else:
            ctx = json.loads(kwargs["input"])
            a = ctx["portfolio"]["accounts"][0]["account_id"]
            action = ActionOutput(
                account_id=a,
                ticker="CP.TO",
                action="HOLD",
                strategy="ACTIVE",
                priority="NORMAL",
                setup="HOLD",
                thesis="Controlled hold after reviewing portfolio.",
                supporting_evidence=[
                    Claim(
                        text="Controlled price",
                        source_url=(
                            "https://unknown.invalid"
                            if self.invalid
                            else "https://example.com/primary"
                        ),
                        inference=False,
                    )
                ],
                counterarguments=["May underperform"],
                risks=["Market decline"],
                entry_conditions="No new entry",
                invalidation="Review if thesis changes",
                profit_management="Follow existing plan",
                holding_period="Weeks",
                proposed_quantity=None,
                missing_information=["Controlled source gap"],
                evidence_quality="MEDIUM",
                research_status="INCOMPLETE",
            )
            result = AdvisorOutput(
                summary="Keep your current plan.",
                market_assessment="Controlled assessment",
                cash_plan="Preserve cash.",
                strategy_review="Review only with more evidence.",
                next_review="Next completed session",
                data_gaps=["Controlled gap"],
                actions=[action],
                watchlist_notes=[],
            )
        return SimpleNamespace(
            id="test-" + str(len(self.calls)),
            status="incomplete" if self.incomplete else "completed",
            output_parsed=result,
            usage=SimpleNamespace(
                input_tokens=100,
                output_tokens=200,
                output_tokens_details=SimpleNamespace(reasoning_tokens=150),
            ),
            output=[],
            model_dump=lambda: {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "annotations": [
                                    {
                                        "type": "url_citation",
                                        "url": "https://example.com/primary",
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
        )


def prepare_run(db):
    seed(db)
    job = enqueue(db, JobIn(idempotency_key=str(uuid4())))
    db.commit()
    return job.id


def test_portfolio_research_uses_sol_high_in_both_stages_and_keeps_search_public(db):
    job_id = prepare_run(db)
    client = FakeClient()
    result = run_portfolio(job_id, client=client)
    db.expire_all()
    assert len(client.calls) == 2
    assert all(
        c["model"] == "gpt-6.1-sol"
        and c["reasoning"] == {"effort": "high"}
        and c["max_output_tokens"] >= 25000
        for c in client.calls
    )
    assert (
        "account_id" not in client.calls[0]["input"]
        and "10000" not in client.calls[0]["input"]
    )
    assert client.calls[0]["max_tool_calls"] == 12 and "tools" not in client.calls[1]
    assert client.calls[0]["tool_choice"] == "required"
    assert (
        db.get(AdvisorRun, result["run_id"]).context["portfolio"]["accounts"][0]["cash"]
        == "10000.00000000"
    )
    assert len(list(db.scalars(select(Usage)))) == 2
    assert all(u.reasoning_tokens == 150 for u in db.scalars(select(Usage)))
    assert not list(db.scalars(select(Ledger)))


@pytest.mark.parametrize("failure", ["citation", "incomplete"])
def test_paid_invalid_output_never_publishes_partial_actions(db, failure):
    job_id = prepare_run(db)
    client = FakeClient(
        invalid=failure == "citation", incomplete=failure == "incomplete"
    )
    with pytest.raises(DomainError):
        run_portfolio(job_id, client=client)
    db.expire_all()
    assert not list(db.scalars(select(AdvisorRun)))
    assert all(u.actual_usd is not None for u in db.scalars(select(Usage)))


def test_output_cannot_omit_a_held_account_position(db):
    context = {
        "portfolio": {
            "accounts": [{"account_id": "a"}],
            "holdings": [{"account_id": "a", "symbol": "CP.TO"}],
        },
        "instruments": [],
    }
    output = AdvisorOutput(
        summary="Hold",
        market_assessment="Unknown",
        cash_plan="Hold",
        strategy_review="Hold",
        next_review="Later",
        data_gaps=[],
        actions=[],
        watchlist_notes=[],
    )
    with pytest.raises(DomainError, match="omitted"):
        validate_output(output, context)


def test_crypto_calendar_includes_weekends():
    sec = SimpleNamespace(asset_class="CRYPTO")
    assert (
        completed_session(
            datetime(2026, 11, 2, 12, tzinfo=timezone.utc), sec
        ).isoformat()
        == "2026-11-01"
    )


def test_unsupported_model_or_low_reasoning_is_rejected():
    with pytest.raises(ValueError):
        SettingsIn(model="gpt-5.4-mini")
    with pytest.raises(ValueError):
        SettingsIn(reasoning_effort="low")


def test_foreign_approved_reservation_is_in_account_currency(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    sec = db.get(Security, rec.security_id)
    sec.currency = "USD"
    db.add(
        FxRate(
            base="USD",
            quote="CAD",
            rate="1.4",
            as_of=now(),
            source_url="https://example.com/fx",
        )
    )
    rec.status = "APPROVED"
    rec.validation = {
        **rec.validation,
        "quantity": "2",
        "entry": "100",
        "capital_required": "280.84",
    }
    db.add(OrderIntent(recommendation_id=rec.id, quantity=2, side="BUY"))
    db.flush()
    reserved = reservations(db, account(db).id)
    assert reserved[0][3] == Decimal("280")
    assert reserved[0][1] >= Decimal("280.84")


def test_two_approved_exits_cannot_reserve_the_same_shares(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    acct = account(db)
    entry(db, acct, symbol="CP.TO", quantity=2, price=100)
    db.add(
        Reconciliation(
            account_id=acct.id,
            as_of=now(),
            reported_cash=9800,
            reported_equity=10000,
            positions_match=True,
            orders_verified=True,
            note="Current controlled shares",
        )
    )
    rec.action = "SELL"
    rec.status = "APPROVED"
    db.add(OrderIntent(recommendation_id=rec.id, quantity=2, side="SELL"))
    db.flush()
    result = validate(
        db, db.get(Security, rec.security_id), "SELL", {}, account_id=acct.id
    )
    assert not result["eligible"] and Decimal(result["quantity"]) == 0


def test_http_revalidation_keeps_account_scope_and_authentication(db):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import session

    seed(db)
    rec = db.scalar(select(Recommendation))

    def override_session():
        yield db

    app.dependency_overrides[session] = override_session
    try:
        client = TestClient(app)
        assert client.get("/accounts").status_code == 403
        result = client.post(
            f"/recommendations/{rec.id}/validate",
            headers={"X-Internal-Token": config().internal_api_token},
            json={},
        )
        assert result.status_code == 200, result.text
        assert result.json()["account_id"] == rec.account_id
        assert result.json()["validation"]["eligible"]
    finally:
        app.dependency_overrides.clear()


def test_existing_model_settings_upgrade_once_without_rewriting_financial_history(db):
    from app.services.common import initialize
    from sqlalchemy import delete

    seed(db)
    opening_id = db.scalar(select(Baseline.id))
    plan_count = len(list(db.scalars(select(PositionPlan))))
    db.execute(delete(Setting).where(Setting.key == "workspace_version"))
    old = dict(db.get(Setting, "application").value)
    old.update(model="gpt-5.4-mini", max_output_tokens=4000, per_job_budget=".35")
    old.pop("reasoning_effort", None)
    db.get(Setting, "application").value = old
    db.flush()
    initialize(db)
    assert settings(db).model == "gpt-6.1-sol"
    assert settings(db).reasoning_effort == "high"
    assert settings(db).max_output_tokens == 32768
    assert settings(db).per_job_budget == 2
    first = strategy(db).id
    initialize(db)
    assert strategy(db).id == first
    assert db.scalar(select(Baseline.id)) == opening_id
    assert len(list(db.scalars(select(PositionPlan)))) == plan_count
    assert not list(db.scalars(select(Ledger)))


def test_verified_snapshot_uses_current_reference_nav_when_broker_total_is_omitted(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    acct = account(db)
    statement = record_statement(
        db,
        StatementIn(
            account_id=acct.id,
            as_of=now(),
            cash="10000",
            positions=[],
            orders_verified=True,
            acknowledge_history_gap=True,
            source="Owner confirmed current cash, holdings and no working orders; value from public prices",
        ),
    )
    sec = db.get(Security, rec.security_id)
    result = validate(db, sec, "BUY", rec.proposal, account_id=acct.id)
    assert result["eligible"] and result["equity_basis"] == "MARKET_REFERENCE"
    assert portfolio(db, account_id=acct.id)["confirmed_equity"] is None
    assert statement.reported_equity is None
    record_statement(
        db,
        StatementIn(
            account_id=acct.id,
            as_of=now(),
            cash="10000",
            positions=[],
            orders_verified=False,
            acknowledge_history_gap=True,
            source="New dated snapshot without confirmed working-order status",
        ),
    )
    result = validate(db, sec, "BUY", rec.proposal, account_id=acct.id)
    assert not result["eligible"] and any(
        "working orders" in b for b in result["blockers"]
    )
    assert not list(db.scalars(select(Fill)))


def test_supplied_broker_total_still_enforces_discrepancy_guard(db):
    seed(db)
    rec = db.scalar(select(Recommendation))
    db.scalar(select(Reconciliation)).reported_equity = 20000
    db.flush()
    result = validate(
        db,
        db.get(Security, rec.security_id),
        "BUY",
        rec.proposal,
        account_id=rec.account_id,
    )
    assert not result["eligible"]
    assert any("differ by more than 2%" in b for b in result["blockers"])


def test_all_account_context_keeps_every_holding_and_only_latest_source_snapshots(db):
    from app.services.research import build_context
    from app.core import digest

    seed(db)
    first = account(db)
    second = Account(
        name="Controlled crypto account",
        account_type="CRYPTO",
        currency="CAD",
        strategy_profile="CRYPTO",
        fractional_shares=True,
    )
    db.add(second)
    db.flush()
    stocks = ["CP.TO", "CVE.TO", "MDA.TO", "VFV.TO"]
    coins = ["ETH-CAD", "SHIB-CAD", "SOL-CAD", "XRP-CAD"]
    for acct, symbols in [(first, stocks), (second, coins)]:
        record_statement(
            db,
            StatementIn(
                account_id=acct.id,
                as_of=now(),
                cash="1000",
                orders_verified=True,
                acknowledge_history_gap=True,
                positions=[
                    dict(symbol=s, quantity="1", average_cost="100") for s in symbols
                ],
                source="Controlled current account snapshot",
            ),
        )
        for symbol in symbols:
            sec = security(db, symbol)
            if symbol == "VFV.TO":
                sec.asset_class = "ETF"
                sec.kind = "ETF"
            for n in range(20):
                db.add(
                    Observation(
                        security_id=sec.id,
                        kind="FUNDAMENTALS",
                        source_url=f"https://example.com/{symbol}",
                        retrieved_at=now() - timedelta(minutes=20 - n),
                        data={"version": n, "longBusinessSummary": "x" * 6000},
                        fingerprint=digest([symbol, n]),
                    )
                )
    db.flush()
    context = build_context(db)
    assert len(context["portfolio"]["accounts"]) == 2
    assert len(context["portfolio"]["holdings"]) == 8
    assert all("holdings" not in a for a in context["portfolio"]["accounts"])
    for symbol in stocks + coins:
        dossier = next(i for i in context["instruments"] if i["ticker"] == symbol)
        sources = [s for s in dossier["sources"] if s["kind"] == "FUNDAMENTALS"]
        assert len(sources) == 1 and sources[0]["data"]["version"] == 19
    assert len(json.dumps(context).encode()) < 240000
    assert len(list(db.scalars(select(Observation)))) == 160
    job = enqueue(db, JobIn(idempotency_key=str(uuid4())))
    db.commit()

    class CompleteClient(FakeClient):
        def parse(self, **kwargs):
            response = super().parse(**kwargs)
            if kwargs["text_format"] is not PublicResearch:
                c = json.loads(kwargs["input"])
                by_symbol = {i["ticker"]: i for i in c["instruments"]}
                template = response.output_parsed.actions[0]
                response.output_parsed.actions = [
                    template.model_copy(
                        update=dict(
                            account_id=h["account_id"],
                            ticker=h["symbol"],
                            strategy=by_symbol[h["symbol"]]["classification"],
                        )
                    )
                    for h in c["portfolio"]["holdings"]
                ]
            return response

    client = CompleteClient()
    result = run_portfolio(job.id, client=client)
    db.expire_all()
    report = db.get(AdvisorRun, result["run_id"])
    assert result["actions"] == 8
    assert {a["account_id"] for a in report.result["actions"]} == {first.id, second.id}
    assert len(client.calls) == 2 and client.calls[1]["truncation"] == "disabled"
    assert not list(db.scalars(select(Ledger)))


@pytest.mark.parametrize("failure", ["context", "daily_budget"])
def test_full_cycle_preflight_rejects_before_any_model_call(db, monkeypatch, failure):
    from app.services.research import build_context, MAX_CONTEXT_BYTES

    job_id = prepare_run(db)
    if failure == "context":
        context = build_context(db)
        context["oversized_optional_evidence"] = "x" * MAX_CONTEXT_BYTES
        monkeypatch.setattr(
            "app.services.research.build_context", lambda *a, **k: context
        )
    else:
        db.add(
            Usage(
                context_hash=str(uuid4()),
                model="gpt-6.1-sol",
                actual_usd=Decimal("4.5"),
                reserved_usd=0,
                status="COMPLETED",
                pricing={},
            )
        )
        db.commit()
    client = FakeClient()
    with pytest.raises(
        DomainError,
        match=(
            "before any API call" if failure == "context" else "Daily research budget"
        ),
    ):
        run_portfolio(job_id, client=client)
    assert client.calls == []
    db.expire_all()
    assert not list(db.scalars(select(Usage).where(Usage.job_id == job_id)))
    assert not list(db.scalars(select(AdvisorRun)))
