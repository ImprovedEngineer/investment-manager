from dataclasses import replace
import numpy as np
import pandas as pd
import pytest
from app.services.backtest import (
    Assumptions, policy_fingerprint, report_validation, research_policy_manifest,
    simulate, stop_fill,
)


def frame(n=330, breakout=False):
    close = 100 + np.arange(n) * 0.1
    if breakout:
        close[252:] += 20
    return pd.DataFrame(
        {
            "Open": close,
            "High": close + 0.5,
            "Low": close - 0.5,
            "Close": close,
            "Adj Close": close,
            "Volume": 1000000,
            "Dividends": 0,
        },
        index=pd.bdate_range("2024-01-02", periods=n),
    )


def test_stop_gaps_and_slippage_never_assume_a_stop_price_fill():
    assert stop_fill(80, 78, 90, 0.0025) == pytest.approx(79.8)
    assert stop_fill(100, 89, 90, 0.0025) == pytest.approx(89.775)
    assert stop_fill(100, 95, 90, 0.0025) is None


def test_all_cash_proxy_has_no_invented_return_or_fees():
    core = frame()
    result = simulate({}, core, core, {}, Assumptions(core_weight=0))
    assert result["metrics"]["ending_value"] == 10000
    assert result["metrics"]["fees"] == 0
    assert result["metrics"]["closed_trades"] == 0
    assert result["metrics"]["max_drawdown"] == 0
    assert result["live_policy_supported"] is False
    assert result["policy_fingerprint"] == policy_fingerprint(result["research_policy"])


def test_core_entry_and_terminal_fees_are_included_and_benchmark_starts_at_cash():
    core = frame(260)
    for key in ["Open", "High", "Low", "Close", "Adj Close"]:
        core[key] = 100
    result = simulate({}, core, core, {})
    assert result["metrics"]["ending_value"] == pytest.approx(9952)
    assert result["metrics"]["fees"] == pytest.approx(48)
    assert result["curve"][0]["benchmark"] == 10000
    assert result["benchmark"]["ending_value"] == pytest.approx(10000 / 1.003 * 0.997)


def test_signal_cannot_fill_before_following_session_and_portfolio_stays_funded():
    core = frame()
    active = frame(breakout=True)
    result = simulate({"TEST.TO": active}, core, core, {"TEST.TO": "Technology"})
    assert result["trades"]
    assert min(t["entered"] for t in result["trades"]) > str(active.index[252].date())
    assert all(r["cash"] >= -0.000001 for r in result["curve"])
    assert result["metrics"]["fees"] > 0


def test_future_bars_cannot_change_earlier_decisions_or_values():
    core = frame()
    active = frame(breakout=True)
    full = simulate({"TEST.TO": active}, core, core, {"TEST.TO": "Technology"})
    prefix = simulate(
        {"TEST.TO": active.iloc[:300]},
        core.iloc[:300],
        core.iloc[:300],
        {"TEST.TO": "Technology"},
    )
    assert full["curve"][: len(prefix["curve"]) - 1] == prefix["curve"][:-1]


def test_higher_cost_sensitivity_reduces_flat_core_wealth():
    core = frame(260)
    for key in ["Open", "High", "Low", "Close", "Adj Close"]:
        core[key] = 100
    base = simulate({}, core, core, {})
    stress = simulate({}, core, core, {}, replace(Assumptions(), fee=0.006))
    assert stress["metrics"]["ending_value"] < base["metrics"]["ending_value"]


def test_backtest_report_is_read_only_and_cannot_escape_report_root(
    tmp_path, monkeypatch
):
    from app.routes import workspace
    from app.core import DomainError

    monkeypatch.setattr(workspace, "REPORT_ROOT", tmp_path)
    report = tmp_path / "2026-11-05"
    report.mkdir()
    (report / "report.html").write_text("<h1>Report</h1>")
    response = workspace.backtest_report("2026-11-05")
    assert response.media_type == "text/html"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    with pytest.raises(DomainError):
        workspace.backtest_report("../private")
    with pytest.raises(DomainError):
        workspace.backtest_report("missing")


def test_research_manifest_identifies_original_rules_and_shared_component_boundary():
    manifest = research_policy_manifest()
    assert manifest["engine"] == "ORIGINAL_CANADIAN_EQUITY_TECHNICAL_STUDY"
    assert manifest["entry_rule"]["name"] == "POSITION_100_4ATR"
    assert "SMA50" in manifest["regime"]
    assert "indicators.signal" in manifest["shared_components"]
    assert "risk.validate" not in manifest["shared_components"]
    assert all(len(value) == 64 for value in manifest["source_sha256"].values())


def test_policy_fingerprint_is_stable_and_changes_with_hypothesis_assumptions():
    first = research_policy_manifest()
    assert policy_fingerprint(first) == policy_fingerprint(research_policy_manifest())
    fixed = research_policy_manifest(replace(Assumptions(), exit_rule="FIXED_2R"))
    assert policy_fingerprint(first) != policy_fingerprint(fixed)
    stressed = research_policy_manifest(replace(Assumptions(), fee=.006))
    assert policy_fingerprint(first) != policy_fingerprint(stressed)


def test_identified_research_policy_never_claims_live_fidelity_or_validation():
    manifest = research_policy_manifest()
    result = {"research_policy": manifest, "policy_fingerprint": policy_fingerprint(manifest),
              "live_policy_supported": True}  # A report flag cannot bypass the boundary.
    report = {"scenarios": {"hypothesis": result}, "validation": {"live_policy_supported": True}}
    validation = report_validation(report)
    assert validation["status"] == "RESEARCH_ONLY"
    assert validation["live_policy_supported"] is False
    assert validation["policy_fingerprints"] == [policy_fingerprint(manifest)]
    assert {gap["code"] for gap in validation["policy_gaps"]} >= {"REGIME", "SIZING_AND_ACCOUNT", "EXIT_MANAGEMENT", "RESEARCH_AND_EVENTS", "UNIVERSE_AND_COSTS"}
    assert any("untouched" in requirement for requirement in validation["required_validation"])


@pytest.mark.parametrize("scenarios", [{}, {"old": {"assumptions": {"exit_rule": "TRAIL_4ATR"}}},
                                        {"mixed": {"research_policy": {}, "policy_fingerprint": "incorrect"}},
                                        {"empty": {"research_policy": {}, "policy_fingerprint": policy_fingerprint({})}}])
def test_archived_or_tampered_policy_is_unverified_without_rewriting_report(scenarios):
    import copy

    report = {"scenarios": scenarios}
    original = copy.deepcopy(report)
    validation = report_validation(report)
    assert validation["status"] == "LEGACY_UNVERIFIED"
    assert validation["live_policy_supported"] is False
    assert validation["policy_fingerprints"] == []
    assert report == original


def test_rendered_report_explains_policy_gaps_and_holdout_requirement():
    from app.backtest_cli import render

    metrics = dict(ending_value=11000, total_return=.1, cagr=.05, max_drawdown=-.1,
                   closed_trades=2, fees=15)
    report = dict(period={"start": "2024-01-02", "end": "2025-01-02"}, limitations=[],
                  scenarios={"archived": dict(metrics=metrics, benchmark=metrics,
                                               curve=[dict(date="2024-01-02", value=10000, benchmark=10000)])})
    document = render(report)
    assert "Live policy supported: no" in document
    assert "LEGACY_UNVERIFIED" in document
    assert "untouched time periods" in document
    assert "API operating costs" in document
