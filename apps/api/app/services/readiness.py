"""Separate decision gaps without weakening independent execution checks."""

import re


def gap_category(text):
    value = text.lower()
    if re.search(r"253|turnover|(?:aligned|validated|daily|price|completed).{0,35}(?:histor|bars)|(?:histor|bars).{0,35}(?:align|liquidity)", value):
        return "strategy"
    if re.search(r"histor|original (fill|execution)|frozen execution.cost|average.cost reconciliation|missing (transaction|cash.flow)", value):
        return "history"
    if re.search(r"owner|override|mandate|retention|retain|purpose|horizon|rejected|prospective management|amendment|management decision", value):
        return "management"
    if re.search(r"account|cash|balance|holdings|working order|shares|settlement|reconcil.*equity|\bfx\b|currency", value):
        return "account"
    if re.search(r"capacity|headroom|allocation|aggregate|concentration|risk ceiling|setup|breakout|pullback|registered|crypto platform|investment account|liquidity observations|aligned.*histor|turnover", value):
        return "strategy"
    if re.search(r"executable|independent|bid|ask|spread|depth|minimum|rounding|broker|price|two.session|binary.event", value):
        return "execution"
    return "research"


def readiness_for(action, proposal, validation):
    groups = {key: dict(status="READY", gaps=[]) for key in ("research", "account", "strategy", "execution", "management", "history")}
    for text in dict.fromkeys([*proposal.get("missing_information", []), *validation.get("blockers", [])]):
        groups[gap_category(text)]["gaps"].append(text)
    public = proposal.get("material_research", {})
    research = groups["research"]
    research.update(status=public.get("status") or proposal.get("research_status") or "UNKNOWN",
                    public_coverage=public.get("status", "UNKNOWN"),
                    action_research_status=proposal.get("research_status", "UNKNOWN"),
                    quality=proposal.get("evidence_quality", "UNKNOWN"))
    if research["gaps"]:
        research["status"] = "INCOMPLETE"
    state = validation.get("management_state") or {}
    management = groups["management"]
    management["review_at"] = state.get("review_at")
    for reason in state.get("reasons", []):
        if reason not in management["gaps"]:
            management["gaps"].append(reason)
    if state.get("current_amendment") and not state.get("review_required") and not state.get("requires_resolution"):
        # The original research report is immutable, but a later explicit owner
        # decision can complete its management request without another AI call.
        management["previous_report_gaps"] = management["gaps"]
        management["gaps"] = []
    for key in ("account", "strategy", "execution"):
        groups[key]["status"] = "BLOCKED" if groups[key]["gaps"] else "READY"
    management["status"] = "REVIEW_REQUIRED" if state.get("review_required") or state.get("requires_resolution") else "RECORDED" if state.get("current_amendment") else "READY"
    groups["history"]["status"] = "LIMITED" if groups["history"]["gaps"] else "READY"
    informational = action in ("HOLD", "WATCH", "NO_TRADE")
    overall = ("REVIEW_REQUIRED" if management["status"] == "REVIEW_REQUIRED"
               else "INFORMATIONAL" if informational else "READY" if validation.get("eligible") else "BLOCKED")
    return dict(overall=overall, **groups)
