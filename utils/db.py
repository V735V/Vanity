from __future__ import annotations

import logging
import os
import stat

import aiosqlite

log = logging.getLogger(__name__)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.getenv("DATA_DIR", os.path.join(BASE_DIR, "data"))
DB = os.path.join(DATA_DIR, "warnings.db")


def _check_db_permissions() -> None:
    """Warn if database file has unsafe permissions."""
    if os.path.exists(DB):
        mode = os.stat(DB).st_mode
        if mode & stat.S_IROTH:
            log.warning("Database file %s is world-readable! Run: chmod 600 %s", DB, DB)
        elif mode & stat.S_IRGRP:
            log.info(
                "Database file %s is group-readable. Consider: chmod 600 %s",
                DB,
                DB,
            )


_DDL: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS warnings (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id       TEXT    NOT NULL,
        guild_id      TEXT    NOT NULL,
        reason        TEXT    NOT NULL,
        moderator_id  TEXT    NOT NULL,
        timestamp     DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mod_actions (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id       TEXT    NOT NULL,
        guild_id      TEXT    NOT NULL,
        action        TEXT    NOT NULL,
        reason        TEXT    NOT NULL,
        moderator_id  TEXT    NOT NULL,
        timestamp     DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mod_notes (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id      TEXT    NOT NULL,
        user_id       TEXT    NOT NULL,
        note          TEXT    NOT NULL,
        moderator_id  TEXT    NOT NULL,
        timestamp     DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS moderation_cases (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        case_number    INTEGER NOT NULL,
        guild_id       TEXT    NOT NULL,
        user_id        TEXT    NOT NULL,
        action         TEXT    NOT NULL,
        reason         TEXT    NOT NULL,
        moderator_id   TEXT    NOT NULL,
        evidence       TEXT,
        notes          TEXT,
        expires_at     DATETIME,
        appeal_status  TEXT    NOT NULL DEFAULT 'not_applicable',
        status         TEXT    NOT NULL DEFAULT 'open',
        created_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at     DATETIME DEFAULT CURRENT_TIMESTAMP,
        deleted_by     TEXT,
        deleted_at     DATETIME,
        UNIQUE (guild_id, case_number)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS temp_bans (
        guild_id      TEXT NOT NULL,
        user_id       TEXT NOT NULL,
        case_number   INTEGER NOT NULL,
        reason        TEXT NOT NULL,
        moderator_id  TEXT NOT NULL,
        expires_at    DATETIME NOT NULL,
        created_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (guild_id, user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reason_presets (
        guild_id    TEXT NOT NULL,
        name        TEXT NOT NULL,
        reason      TEXT NOT NULL,
        created_by  TEXT NOT NULL,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (guild_id, name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS anti_raid_settings (
        guild_id           TEXT PRIMARY KEY,
        enabled            INTEGER NOT NULL DEFAULT 0,
        join_threshold     INTEGER NOT NULL DEFAULT 5,
        join_window_seconds INTEGER NOT NULL DEFAULT 10,
        account_age_hours  INTEGER NOT NULL DEFAULT 24,
        action             TEXT NOT NULL DEFAULT 'timeout',
        timeout_minutes    INTEGER NOT NULL DEFAULT 60,
        slowmode_seconds   INTEGER NOT NULL DEFAULT 10,
        raid_duration_minutes INTEGER NOT NULL DEFAULT 30,
        alert_channel_id   TEXT,
        active             INTEGER NOT NULL DEFAULT 0,
        triggered_at       DATETIME,
        updated_by         TEXT NOT NULL,
        updated_at         DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS anti_raid_slowmode_snapshots (
        guild_id       TEXT NOT NULL,
        channel_id     TEXT NOT NULL,
        original_delay INTEGER NOT NULL,
        PRIMARY KEY (guild_id, channel_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS lockdown_permission_snapshots (
        guild_id       TEXT NOT NULL,
        channel_id     TEXT NOT NULL,
        role_id        TEXT NOT NULL,
        permission     TEXT NOT NULL,
        original_value INTEGER,
        PRIMARY KEY (guild_id, channel_id, role_id, permission)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS verification_settings (
        guild_id                  TEXT PRIMARY KEY,
        enabled                   INTEGER NOT NULL DEFAULT 1,
        channel_id                TEXT NOT NULL,
        role_id                   TEXT NOT NULL,
        panel_message_id          TEXT,
        minimum_account_age_hours INTEGER NOT NULL DEFAULT 0,
        updated_by                TEXT NOT NULL,
        updated_at                DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS verification_records (
        guild_id           TEXT NOT NULL,
        user_id            TEXT NOT NULL,
        role_id            TEXT NOT NULL,
        account_created_at DATETIME NOT NULL,
        verified_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (guild_id, user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS event_log_filters (
        guild_id    TEXT NOT NULL,
        event_key   TEXT NOT NULL,
        enabled     INTEGER NOT NULL DEFAULT 1,
        updated_by  TEXT NOT NULL,
        updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (guild_id, event_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS automod_restricted_channels (
        channel_id    TEXT    NOT NULL,
        guild_id      TEXT    NOT NULL,
        punishment    TEXT    NOT NULL DEFAULT 'kick',
        mute_duration INTEGER,
        dm_message    TEXT,
        added_by      TEXT    NOT NULL,
        timestamp     DATETIME DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY   (channel_id, guild_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rules (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        rule_number   INTEGER NOT NULL,
        rule_text     TEXT    NOT NULL,
        guild_id      TEXT    NOT NULL,
        added_by      TEXT    NOT NULL,
        timestamp     DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (rule_number, guild_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS welcome_messages (
        guild_id      TEXT PRIMARY KEY,
        message       TEXT NOT NULL,
        updated_by    TEXT NOT NULL,
        updated_at    DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sticky_messages (
        channel_id    TEXT PRIMARY KEY,
        guild_id      TEXT NOT NULL,
        message       TEXT NOT NULL,
        message_id    TEXT,
        created_by    TEXT NOT NULL,
        created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS server_settings (
        guild_id              TEXT PRIMARY KEY,
        mod_log_channel_id    TEXT,
        event_log_channel_id  TEXT,
        message_log_channel_id TEXT,
        voice_log_channel_id   TEXT,
        member_log_channel_id  TEXT,
        channel_log_channel_id TEXT,
        role_log_channel_id    TEXT,
        server_log_channel_id  TEXT,
        rules_channel_id      TEXT,
        google_form_link      TEXT,
        updated_by            TEXT NOT NULL,
        updated_at            DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    # Covering indexes for fast queries
    """
    CREATE INDEX IF NOT EXISTS idx_warnings_user_guild_ts
    ON warnings (user_id, guild_id, timestamp DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_mod_actions_user_guild_ts
    ON mod_actions (user_id, guild_id, timestamp DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_mod_notes_user_guild_ts
    ON mod_notes (user_id, guild_id, timestamp DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_moderation_cases_guild_user_created
    ON moderation_cases (guild_id, user_id, created_at DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_temp_bans_expires
    ON temp_bans (expires_at)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_reason_presets_guild
    ON reason_presets (guild_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_verification_records_guild_verified
    ON verification_records (guild_id, verified_at DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_automod_channel_guild
    ON automod_restricted_channels (channel_id, guild_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS rule_allowed_roles (
        guild_id      TEXT    NOT NULL,
        role_id       INTEGER NOT NULL,
        PRIMARY KEY   (guild_id, role_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_rules_number_guild
    ON rules (rule_number, guild_id)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_sticky_messages_guild
    ON sticky_messages (guild_id)
    """,
]

_SERVER_SETTINGS_COLUMNS: dict[str, str] = {
    "message_log_channel_id": "TEXT",
    "voice_log_channel_id": "TEXT",
    "member_log_channel_id": "TEXT",
    "channel_log_channel_id": "TEXT",
    "role_log_channel_id": "TEXT",
    "server_log_channel_id": "TEXT",
}


async def _migrate_server_settings(db: aiosqlite.Connection) -> None:
    """Add newly introduced server setting columns to existing databases."""
    async with db.execute("PRAGMA table_info(server_settings)") as cursor:
        rows = await cursor.fetchall()
    existing = {row[1] for row in rows}
    for column, sql_type in _SERVER_SETTINGS_COLUMNS.items():
        if column not in existing:
            await db.execute(
                f"ALTER TABLE server_settings ADD COLUMN {column} {sql_type}"
            )


async def setup_db() -> aiosqlite.Connection:
    """Open the persistent connection and initialize its schema."""
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    db = await aiosqlite.connect(DB, timeout=10.0)
    await db.execute("PRAGMA journal_mode = WAL")
    await db.execute("PRAGMA cache_size = -64")
    await db.execute("PRAGMA foreign_keys = ON")
    await db.commit()
    for statement in _DDL:
        await db.execute(statement)
    await _migrate_server_settings(db)
    await db.commit()
    _check_db_permissions()
    log.info("Database ready: %s", DB)
    return db


async def close_db(db: aiosqlite.Connection) -> None:
    """Flush pending writes and close connection gracefully."""
    try:
        await db.commit()
        await db.close()
        log.info("Database connection closed.")
    except Exception as exc:
        log.warning("Error closing database: %s", exc)


async def log_mod_action(
    db: aiosqlite.Connection,
    user_id: str,
    guild_id: str,
    action: str,
    reason: str,
    moderator_id: str,
) -> None:
    """Insert a moderation action using the shared persistent connection."""
    await db.execute(
        "INSERT INTO mod_actions (user_id, guild_id, action, reason, moderator_id)"
        " VALUES (?, ?, ?, ?, ?)",
        (user_id, guild_id, action, reason, moderator_id),
    )
    await db.commit()


async def delete_temp_ban(
    db: aiosqlite.Connection,
    guild_id: int,
    user_id: int,
) -> None:
    """Cancel a scheduled unban so it cannot lift a later ban."""
    await db.execute(
        "DELETE FROM temp_bans WHERE guild_id = ? AND user_id = ?",
        (str(guild_id), str(user_id)),
    )
    await db.commit()
