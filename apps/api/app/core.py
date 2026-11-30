from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")
    database_url: str = "postgresql+psycopg://stock_app@postgres/stock_advisor"
    internal_api_token: str = ""
    openai_api_key: str = ""
    openai_model: str = "gpt-6.1-sol"
    openai_reasoning_effort: str = "high"
    openai_monthly_budget_usd: Decimal = Decimal("100")
    openai_per_job_budget_usd: Decimal = Decimal("4")
    sec_user_agent: str = "StockAdvisor personal-research contact@example.invalid"
    allow_test_fixtures: bool = False


@lru_cache
def config():
    return Config()


def now():
    return datetime.now(timezone.utc)


def jsonable(value):
    return json.loads(
        json.dumps(
            value, default=lambda x: str(x) if isinstance(x, Decimal) else x.isoformat()
        )
    )


def digest(value):
    return hashlib.sha256(
        json.dumps(jsonable(value), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class DomainError(ValueError):
    pass
