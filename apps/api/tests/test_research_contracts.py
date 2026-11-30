"""Generated account/source identities and pre-generation token reservations."""

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core import DomainError
from app.services.research_contracts import (
    advisor_contract,
    decode_advisor,
    source_registry,
)
from app.services.token_budget import estimate_tokens


def context(accounts=("account-a", "account-b"), tickers=("CP.TO", "VFV.TO")):
    return {
        "portfolio": {"accounts": [{"account_id": key} for key in accounts]},
        "instruments": [{"ticker": ticker} for ticker in tickers],
        "source_registry": [{"source_id": "s_verified", "source_url": "https://issuer.example/news?document=1"}],
    }


def action(**overrides):
    fields = dict(
        action="HOLD", strategy="ACTIVE", priority="NORMAL", setup="HOLD",
        thesis="Retain the observed position while reviewing new evidence.",
        supporting_evidence=[dict(text="Observed issuer release", source_id="s_verified", inference=False)],
        counterarguments=["The thesis could fail"], risks=["Market risk"],
        entry_conditions="No new entry", invalidation="Frozen protection applies",
        profit_management="Follow the approved plan", exit_reason=None,
        holding_period="Weeks", proposed_quantity=None, missing_information=[],
        evidence_quality="HIGH", research_status="COMPLETE",
    )
    return fields | overrides


def payload(ctx, **action_overrides):
    actions = {key: None for key in ctx["decision_bindings"]}
    actions["d0"] = action(**action_overrides)
    return dict(
        summary="Controlled review", market_assessment="Observe the market",
        cash_plan="Keep cash available", strategy_review="No rule change",
        next_review="Next weekday", data_gaps=[], actions=actions,
        watchlist_notes=[dict(text="A bounded source", source_id="s_verified", inference=False)],
    )


def test_decision_object_has_one_fixed_slot_per_account_and_instrument():
    ctx = context()
    contract = advisor_contract(ctx)
    assert ctx["decision_bindings"] == {
        "d0": {"account_id": "account-a", "ticker": "CP.TO"},
        "d1": {"account_id": "account-a", "ticker": "VFV.TO"},
        "d2": {"account_id": "account-b", "ticker": "CP.TO"},
        "d3": {"account_id": "account-b", "ticker": "VFV.TO"},
    }
    assert len({tuple(binding.values()) for binding in ctx["decision_bindings"].values()}) == 4
    wire = payload(ctx)
    contract.model_validate(wire)
    wire["actions"]["d999"] = action()
    with pytest.raises(ValidationError):
        contract.model_validate(wire)


@pytest.mark.parametrize("field,value", [("account_id", "unknown-account"), ("ticker", "INVENTED")])
def test_action_cannot_generate_or_override_bound_identity(field, value):
    ctx = context()
    contract = advisor_contract(ctx)
    wire = payload(ctx)
    wire["actions"]["d0"][field] = value
    with pytest.raises(ValidationError):
        contract.model_validate(wire)


def test_list_of_duplicate_actions_cannot_satisfy_fixed_decision_object():
    ctx = context()
    contract = advisor_contract(ctx)
    wire = payload(ctx)
    wire["actions"] = [action(), action()]
    with pytest.raises(ValidationError):
        contract.model_validate(wire)
    wire = payload(ctx)
    del wire["actions"]["d1"]
    with pytest.raises(ValidationError):
        contract.model_validate(wire)  # Each slot must be an action or explicit null.


def test_unlisted_source_id_and_raw_url_are_rejected_by_generation_schema():
    ctx = context()
    contract = advisor_contract(ctx)
    wire = payload(ctx)
    wire["actions"]["d0"]["supporting_evidence"][0]["source_id"] = "s_invented"
    with pytest.raises(ValidationError):
        contract.model_validate(wire)
    wire = payload(ctx)
    wire["actions"]["d0"]["supporting_evidence"][0]["source_url"] = "https://invented.example"
    with pytest.raises(ValidationError):
        contract.model_validate(wire)


def test_decode_restores_exact_account_ticker_and_source_urls():
    ctx = context()
    contract = advisor_contract(ctx)
    result = decode_advisor(contract.model_validate(payload(ctx)), ctx)
    assert len(result.actions) == 1
    assert result.actions[0].account_id == "account-a"
    assert result.actions[0].ticker == "CP.TO"
    assert result.actions[0].supporting_evidence[0].source_url == "https://issuer.example/news?document=1"
    assert result.watchlist_notes[0].source_url == "https://issuer.example/news?document=1"
    assert "source_id" not in result.actions[0].model_dump()["supporting_evidence"][0]


def test_duplicate_input_identities_still_have_only_one_decision_slot():
    ctx = context(accounts=("a", "a"), tickers=("CP.TO", "CP.TO"))
    advisor_contract(ctx)
    assert ctx["decision_bindings"] == {"d0": {"account_id": "a", "ticker": "CP.TO"}}


def test_inferences_decode_without_becoming_factual_citations():
    ctx = context()
    contract = advisor_contract(ctx)
    wire = payload(ctx)
    claim = wire["actions"]["d0"]["supporting_evidence"][0]
    claim.update(source_id=None, inference=True)
    result = decode_advisor(contract.model_validate(wire), ctx)
    assert result.actions[0].supporting_evidence[0].inference is True
    assert result.actions[0].supporting_evidence[0].source_url is None


def test_decoding_rejects_source_removed_after_schema_was_built():
    ctx = context()
    contract = advisor_contract(ctx)
    wire = contract.model_validate(payload(ctx))
    ctx["source_registry"] = []
    with pytest.raises(DomainError, match="source identifier"):
        decode_advisor(wire, ctx)


def test_registry_retains_retrieved_url_absent_from_curated_public_findings():
    optional = "https://fund.example/distributions?document=october"
    ctx = {"instruments": [], "public_research": {"findings": [{"source_url": "https://issuer.example/results"}]}}
    rows = source_registry(ctx, {optional, "https://issuer.example/results#section"})
    by_url = {row["source_url"]: row for row in rows}
    assert optional in by_url
    assert by_url[optional]["provenance"] == ["WEB_RETURNED_URL"]
    assert len(rows) == 2
    assert set(by_url["https://issuer.example/results"]["provenance"]) == {"PUBLIC_FINDING", "WEB_RETURNED_URL"}
    # Stable identities are independent of retrieval ordering and tracking.
    reordered = source_registry({"instruments": []}, {optional + "&utm_source=chatgpt", "https://issuer.example/results"})
    assert {row["source_url"]: row["source_id"] for row in rows} == {row["source_url"]: row["source_id"] for row in reordered}


@pytest.mark.parametrize("url_suffix", ["", "?document=" + "x" * 2000])
def test_registry_is_bounded_by_source_count_and_serialized_bytes(url_suffix):
    priority = "https://issuer.example/held-position-results"
    ctx = {"instruments": [{"reference": {"source_url": priority}}]}
    urls = {f"https://research.example/result/{index}{url_suffix}" for index in range(1000)}
    rows = source_registry(ctx, urls)
    assert rows[0]["source_url"] == priority
    assert len(rows) <= 600
    assert len(json.dumps(rows).encode()) <= 60000
    assert ctx["research_warnings"]


def test_registry_rejects_invalid_or_oversized_urls():
    rows = source_registry({"instruments": []}, {
        None, "javascript:alert(1)", "https://name:password@example.com/",
        "https://issuer.example/" + "x" * 5000, "https://issuer.example/valid",
    })
    assert [row["source_url"] for row in rows] == ["https://issuer.example/valid"]


def test_no_sources_only_allows_uncited_claim_ids_and_bounded_context():
    ctx = context()
    ctx["source_registry"] = []
    contract = advisor_contract(ctx)
    wire = payload(ctx)
    wire["actions"]["d0"]["supporting_evidence"][0]["source_id"] = None
    wire["watchlist_notes"][0]["source_id"] = None
    result = decode_advisor(contract.model_validate(wire), ctx)
    assert result.actions[0].supporting_evidence[0].source_url is None
    large = context(accounts=("a",), tickers=tuple(f"T{i}" for i in range(241)))
    with pytest.raises(DomainError, match="bounded"):
        advisor_contract(large)


def test_provider_token_count_plus_margin_reserves_far_less_than_raw_bytes():
    ctx = context()
    schema = advisor_contract(ctx)
    calls = []

    def count(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(input_tokens=10000)

    client = SimpleNamespace(responses=SimpleNamespace(input_tokens=SimpleNamespace(count=count)))
    policy = SimpleNamespace(model="gpt-6.1-sol", reasoning_effort="high")
    size, method = estimate_tokens("x" * 200000, schema, "Review evidence", policy, client, web=True)
    assert size == 13048
    assert method == "PROVIDER_COUNT_PLUS_MARGIN"
    assert len(calls) == 1
    assert calls[0]["model"] == policy.model
    assert calls[0]["reasoning"] == {"effort": "high"}
    assert calls[0]["tools"] == [{"type": "web_search", "search_context_size": "medium"}]
    assert calls[0]["text"]["format"]["type"] == "json_schema"
    assert calls[0]["truncation"] == "disabled"


@pytest.mark.parametrize("mode", ["missing", "failure", "invalid", "zero", "fraction", "boolean"])
def test_counter_unavailable_falls_back_before_any_paid_generation(mode):
    ctx = context()
    schema = advisor_contract(ctx)
    paid_calls = []

    def generation(**kwargs):
        paid_calls.append(kwargs)
        raise AssertionError("Reservation must never generate text")

    def count(**kwargs):
        if mode == "failure":
            raise RuntimeError("Counting endpoint unavailable")
        return SimpleNamespace(input_tokens={"invalid": -1, "zero": 0, "fraction": 1.5, "boolean": True}[mode])

    response_api = SimpleNamespace(parse=generation, create=generation)
    if mode != "missing":
        response_api.input_tokens = SimpleNamespace(count=count)
    client = SimpleNamespace(responses=response_api)
    policy = SimpleNamespace(model="gpt-6.1-sol", reasoning_effort="high")
    body, instructions = "Données à vérifier", "Review the sources"
    size, method = estimate_tokens(body, schema, instructions, policy, client)
    expected = len(body.encode()) + len(instructions.encode()) + len(json.dumps(schema.model_json_schema()).encode()) + 4096
    assert size == expected
    assert method == "BYTE_UPPER_BOUND"
    assert paid_calls == []
