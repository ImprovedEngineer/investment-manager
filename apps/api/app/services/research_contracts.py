"""Bounded source identities and an output contract that cannot invent positions."""

from hashlib import sha256
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, create_model

from ..core import DomainError
from ..schemas import ActionOutput, AdvisorOutput
from .citations import canonical_url


def source_registry(context, retrieved=()):
    """A returned URL proves provenance only, never factual correctness."""
    entries = {}

    def add(url, provenance):
        # Provider results are untrusted input; an oversized URL must not use up
        # the entire private research context or source-ID enum allowance.
        key = canonical_url(url) if isinstance(url, str) and len(url) <= 4096 else None
        if not key:
            return
        identifier = "s_" + sha256(key.encode()).hexdigest()[:16]
        row = entries.setdefault(identifier, dict(source_id=identifier, source_url=key, provenance=[]))
        if provenance not in row["provenance"]:
            row["provenance"].append(provenance)

    # Dossier facts are prioritized if the web response has an unusually large
    # search-result list. All retained sources have a stable ID in both stages.
    for item in context.get("instruments", []):
        add(item.get("reference", {}).get("source_url"), "MARKET_PROVIDER")
        add(item.get("market_context", {}).get("source_url"), "BENCHMARK_PROVIDER")
        for source in item.get("sources", []):
            add(source.get("source_url"), source.get("kind", "PROVIDER"))
    for claim in context.get("public_research", {}).get("findings", []):
        add(claim.get("source_url"), "PUBLIC_FINDING")
    for url in sorted(url for url in retrieved if isinstance(url, str)):
        add(url, "WEB_RETURNED_URL")
    retained = []
    encoded_bytes = 2  # JSON array brackets.
    for entry in entries.values():
        size = len(json.dumps(entry).encode()) + (2 if retained else 0)
        if len(retained) >= 600 or encoded_bytes + size > 60000:
            continue
        retained.append(entry)
        encoded_bytes += size
    if len(retained) < len(entries):
        context.setdefault("research_warnings", []).append("Some optional search-result sources were omitted from the bounded source registry.")
    return retained


class SourceClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    source_id: str | None
    inference: bool


def advisor_contract(context):
    """Unique decision keys bind account/ticker pairs at generation time.

    The model chooses values in a fixed object, instead of generating UUIDs,
    symbols, duplicate list entries or free-form source URLs.
    """
    accounts = list(dict.fromkeys(a["account_id"] for a in context["portfolio"]["accounts"]))
    tickers = list(dict.fromkeys(i["ticker"] for i in context["instruments"]))
    pairs = [(account, ticker) for account in accounts for ticker in tickers]
    if len(pairs) > 240:
        raise DomainError("Select an account to keep the portfolio decision contract bounded.")
    source_ids = tuple(row["source_id"] for row in context.get("source_registry", []))
    source_type = Literal[source_ids] | None if source_ids else type(None)
    bound_claim = create_model("SourceClaimForRun", __base__=SourceClaim, source_id=(source_type, ...))
    fields = {
        name: (field.annotation, field)
        for name, field in ActionOutput.model_fields.items()
        if name not in ("account_id", "ticker", "supporting_evidence")
    }
    fields["supporting_evidence"] = (list[bound_claim], ...)
    action = create_model("DecisionForRun", __config__=ConfigDict(extra="forbid"), **fields)
    bindings = {f"d{index}": dict(account_id=account, ticker=ticker) for index, (account, ticker) in enumerate(pairs)}
    decisions = create_model(
        "DecisionsForRun", __config__=ConfigDict(extra="forbid"),
        **{key: (action | None, ...) for key in bindings},
    )
    output_fields = {
        name: (field.annotation, field)
        for name, field in AdvisorOutput.model_fields.items()
        if name not in ("actions", "watchlist_notes")
    }
    output_fields.update(actions=(decisions, ...), watchlist_notes=(list[bound_claim], ...))
    schema = create_model("BoundAdvisorOutput", __config__=ConfigDict(extra="forbid"), **output_fields)
    context["decision_bindings"] = bindings
    return schema


def decode_advisor(output, context):
    if isinstance(output, AdvisorOutput):
        # Supports archived responses and deterministic injected test clients.
        return output
    data = output.model_dump(mode="json")
    sources = {row["source_id"]: row["source_url"] for row in context.get("source_registry", [])}

    def claim(value):
        if value.get("source_id") is not None and value["source_id"] not in sources:
            raise DomainError("Research returned an unknown source identifier.")
        return dict(text=value["text"], inference=value["inference"],
                    source_url=sources.get(value.get("source_id")))

    actions = []
    for key, value in data["actions"].items():
        if value is None:
            continue
        binding = context["decision_bindings"].get(key)
        if not binding:
            raise DomainError("Research returned an unknown decision identifier.")
        value = dict(value)
        value.update(binding)
        value["supporting_evidence"] = [claim(c) for c in value["supporting_evidence"]]
        actions.append(value)
    data["actions"] = actions
    data["watchlist_notes"] = [claim(c) for c in data["watchlist_notes"]]
    return AdvisorOutput.model_validate(data)
