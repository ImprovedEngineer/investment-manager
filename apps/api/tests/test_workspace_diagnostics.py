from app.routes.workspace import get_settings, system
from app.services.common import security, settings
from app.services.feeds import health


def test_settings_explains_saved_budget_authority_without_exposing_config(db):
    result = get_settings(db)
    assert result["settings_source"] == "SAVED_DATABASE_SETTINGS"
    assert result["settings"]["monthly_budget"] == str(settings(db).monthly_budget)
    assert set(result["environment_budget_defaults"]) == {"monthly_budget", "per_job_budget"}
    assert "openai_api_key" not in result
    assert isinstance(result["budget_defaults_differ"], bool)


def test_system_exposes_feed_failures_and_empty_results_separately(db):
    sec = security(db, "MSFT", create=True)
    health(db, sec, "news", "https://example.com/news", "EMPTY")
    health(db, sec, "issuer_feed", "https://example.com/releases", "ERROR",
           error={"type": "TimeoutError", "category": "TIMEOUT"})
    result = system(db)["source_health"]
    assert result["counts"] == {"EMPTY": 1, "ERROR": 1}
    rows = {row["feed"]: row for row in result["sources"]}
    assert rows["news"]["last_success_at"] and not rows["news"]["stale"]
    assert rows["issuer_feed"]["stale"]
    assert rows["issuer_feed"]["error"]["category"] == "TIMEOUT"
