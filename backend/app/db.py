from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from .config import get_settings

_client: AsyncIOMotorClient | None = None
_db: AsyncIOMotorDatabase | None = None


def get_db() -> AsyncIOMotorDatabase:
    global _client, _db
    if _db is None:
        s = get_settings()
        _client = AsyncIOMotorClient(s.mongo_url)
        _db = _client[s.mongo_db]
    return _db


def set_db(db) -> None:
    """Used by tests to inject a mock database."""
    global _db
    _db = db


async def ensure_indexes() -> None:
    db = get_db()
    await db.doc_chunks.create_index("pack_id")
    await db.guides.create_index("pack_id")
    await db.sessions.create_index("created_at")
    await db.teach_actions.create_index([("session_id", 1), ("n", 1)])
    await db.lessons.create_index("pack_id")
    await db.agent_runs.create_index("session_id")
    # What customers did in their calls (tabs, clicks, typing): temporary memory, MongoDB deletes it after a day.
    await db.actions.create_index("expire_at", expireAfterSeconds=0)
    await db.actions.create_index([("session_id", 1), ("ts", 1)])
    await db.keyframes.create_index("expire_at", expireAfterSeconds=0)     # screen memory: also a day
    await db.keyframes.create_index([("session_id", 1), ("ts", 1)])
