from __future__ import annotations

import aiosqlite
import pytest_asyncio

from utils import db as db_module
from utils import event_filters, server_settings


@pytest_asyncio.fixture
async def db(tmp_path, monkeypatch) -> aiosqlite.Connection:
    database_path = tmp_path / "vanity-test.db"
    monkeypatch.setattr(db_module, "DB", str(database_path))
    server_settings._cache.clear()
    event_filters._disabled.clear()

    connection = await db_module.setup_db()
    try:
        yield connection
    finally:
        server_settings._cache.clear()
        event_filters._disabled.clear()
        await db_module.close_db(connection)
