import pytest
from motor.motor_asyncio import AsyncIOMotorClient

from app import db as dbmod
from app.config import get_settings
from app.packs.seed import seed


@pytest.fixture(scope="session", autouse=True)
async def test_db():
    # Never spend real tokens or hit real services from tests.
    s = get_settings()
    for field in ("anthropic_api_key", "public_base_url", "slack_bot_token", "slack_channel_id", "jira_base_url",
                  "jira_api_token", "gmail_address", "gmail_app_password", "teams_webhook_url", "github_token",
                  "agora_phone_number_id", "frontend_public_url", "sentry_auth_token", "sentry_dsn", "grafana_token",
                  "loki_push_url", "loki_token", "murf_api_key", "customer_bot_pipeline_id"):
        setattr(s, field, "")
    s.ocr_engine = "rapid"          # deterministic OCR in tests (Apple Vision has its own test)
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    name = "implementai_test"
    await client.drop_database(name)
    dbmod.set_db(client[name])
    await seed()
    yield client[name]
    await client.drop_database(name)
