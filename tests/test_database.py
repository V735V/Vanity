from __future__ import annotations

import aiosqlite
import pytest

from utils import db as db_module


@pytest.mark.asyncio
async def test_schema_contains_multi_server_keys_and_indexes(db) -> None:
    async with db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ) as cursor:
        tables = {row[0] for row in await cursor.fetchall()}

    assert {
        "warnings",
        "mod_notes",
        "moderation_cases",
        "temp_bans",
        "reason_presets",
        "anti_raid_settings",
        "verification_settings",
        "verification_records",
        "event_log_filters",
        "automod_restricted_channels",
        "rules",
        "welcome_messages",
        "sticky_messages",
        "server_settings",
    }.issubset(tables)

    async with db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index'"
    ) as cursor:
        indexes = {row[0] for row in await cursor.fetchall()}

    assert "idx_warnings_user_guild_ts" in indexes
    assert "idx_moderation_cases_guild_user_created" in indexes
    assert "idx_temp_bans_expires" in indexes
    assert "idx_reason_presets_guild" in indexes
    assert "idx_verification_records_guild_verified" in indexes


@pytest.mark.asyncio
async def test_server_settings_migration_adds_event_category_columns(tmp_path) -> None:
    connection = await aiosqlite.connect(tmp_path / "legacy.db")
    try:
        await connection.execute(
            """
            CREATE TABLE server_settings (
                guild_id TEXT PRIMARY KEY,
                mod_log_channel_id TEXT,
                event_log_channel_id TEXT,
                rules_channel_id TEXT,
                google_form_link TEXT,
                updated_by TEXT NOT NULL
            )
            """
        )
        await db_module._migrate_server_settings(connection)

        async with connection.execute(
            "PRAGMA table_info(server_settings)"
        ) as cursor:
            columns = {row[1] for row in await cursor.fetchall()}

        assert set(db_module._SERVER_SETTINGS_COLUMNS).issubset(columns)
    finally:
        await connection.close()
