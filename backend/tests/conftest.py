import os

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
                  "loki_push_url", "loki_token", "murf_api_key", "customer_bot_pipeline_id",
                  "protoface_api_key"):
        setattr(s, field, "")
    s.ocr_engine = "rapid"          # deterministic OCR in tests (Apple Vision has its own test)
    s.search_embeddings = False     # keyword search, no model download (meaning search has its own tests)
    s.auto_plan = False             # no background planning (agents/plan.py has its own test)
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    name = f"implementai_test_{os.getpid()}"   # own database per run: parallel runs don't wipe each other's data
    await client.drop_database(name)
    dbmod.set_db(client[name])
    await seed()
    yield client[name]
    await client.drop_database(name)
