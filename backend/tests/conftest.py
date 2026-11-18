import pytest
from motor.motor_asyncio import AsyncIOMotorClient

from app import db as dbmod
from app.config import get_settings
from app.packs.seed import seed


@pytest.fixture(scope="session", autouse=True)
async def test_db():
    # Never spend real tokens or hit real services from tests.
    s = get_settings()
    s.anthropic_api_key = ""
    s.public_base_url = ""
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    name = "implementai_test"
    await client.drop_database(name)
    dbmod.set_db(client[name])
    await seed()
    yield client[name]
    await client.drop_database(name)
