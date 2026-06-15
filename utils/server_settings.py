from __future__ import annotations

import aiosqlite

from config import (
    EVENT_LOG_CHANNEL_ID,
    FALLBACK_GUILD_ID,
    GOOGLE_FORM_LINK,
    MOD_LOG_CHANNEL_ID,
    RULES_CHANNEL_ID,
)

SETTING_COLUMNS = {
    "mod_log_channel_id",
    "event_log_channel_id",
    "message_log_channel_id",
    "voice_log_channel_id",
    "member_log_channel_id",
    "channel_log_channel_id",
    "role_log_channel_id",
    "server_log_channel_id",
    "rules_channel_id",
    "google_form_link",
}

EVENT_CATEGORY_SETTINGS = {
    "message": "message_log_channel_id",
    "voice": "voice_log_channel_id",
    "member": "member_log_channel_id",
    "channel": "channel_log_channel_id",
    "role": "role_log_channel_id",
    "server": "server_log_channel_id",
}

_cache: dict[int, dict[str, str | None]] = {}


async def load_server_settings(db: aiosqlite.Connection) -> None:
    async with db.execute(
        """
        SELECT guild_id, mod_log_channel_id, event_log_channel_id,
               message_log_channel_id, voice_log_channel_id,
               member_log_channel_id, channel_log_channel_id,
               role_log_channel_id, server_log_channel_id,
               rules_channel_id, google_form_link
        FROM server_settings
        """
    ) as cursor:
        rows = await cursor.fetchall()

    _cache.clear()
    for (
        guild_id,
        mod_log,
        event_log,
        message_log,
        voice_log,
        member_log,
        channel_log,
        role_log,
        server_log,
        rules,
        appeal,
    ) in rows:
        _cache[int(guild_id)] = {
            "mod_log_channel_id": mod_log,
            "event_log_channel_id": event_log,
            "message_log_channel_id": message_log,
            "voice_log_channel_id": voice_log,
            "member_log_channel_id": member_log,
            "channel_log_channel_id": channel_log,
            "role_log_channel_id": role_log,
            "server_log_channel_id": server_log,
            "rules_channel_id": rules,
            "google_form_link": appeal,
        }


async def set_server_settings(
    db: aiosqlite.Connection,
    guild_id: int,
    settings: dict[str, str],
    updated_by: int,
) -> None:
    if not settings or not set(settings).issubset(SETTING_COLUMNS):
        raise ValueError("Unknown or missing server settings.")

    columns = list(settings)
    insert_columns = ", ".join(["guild_id", *columns, "updated_by"])
    placeholders = ", ".join("?" for _ in range(len(columns) + 2))
    updates = ", ".join(f"{column} = excluded.{column}" for column in columns)
    await db.execute(
        f"""
        INSERT INTO server_settings ({insert_columns})
        VALUES ({placeholders})
        ON CONFLICT (guild_id) DO UPDATE SET
            {updates},
            updated_by = excluded.updated_by,
            updated_at = CURRENT_TIMESTAMP
        """,
        (str(guild_id), *(settings[column] for column in columns), str(updated_by)),
    )
    await db.commit()
    _cache.setdefault(guild_id, {}).update(settings)


async def reset_server_setting(
    db: aiosqlite.Connection,
    guild_id: int,
    setting: str | None,
    updated_by: int,
) -> None:
    if setting is None:
        await db.execute(
            "DELETE FROM server_settings WHERE guild_id = ?",
            (str(guild_id),),
        )
        await db.commit()
        _cache.pop(guild_id, None)
        return

    if setting not in SETTING_COLUMNS:
        raise ValueError(f"Unknown server setting: {setting}")

    await db.execute(
        f"""
        UPDATE server_settings
        SET {setting} = NULL, updated_by = ?, updated_at = CURRENT_TIMESTAMP
        WHERE guild_id = ?
        """,
        (str(updated_by), str(guild_id)),
    )
    await db.commit()
    if guild_id in _cache:
        _cache[guild_id][setting] = None


def get_server_overrides(guild_id: int) -> dict[str, str | None]:
    return dict(_cache.get(guild_id, {}))


def _uses_env_fallbacks(guild_id: int) -> bool:
    return FALLBACK_GUILD_ID != 0 and guild_id == FALLBACK_GUILD_ID


def _channel_id(guild_id: int, setting: str, fallback: int) -> int:
    value = _cache.get(guild_id, {}).get(setting)
    if value:
        return int(value)
    return fallback if _uses_env_fallbacks(guild_id) else 0


def get_mod_log_channel_id(guild_id: int) -> int:
    return _channel_id(guild_id, "mod_log_channel_id", MOD_LOG_CHANNEL_ID)


def get_event_log_channel_id(guild_id: int) -> int:
    overrides = _cache.get(guild_id, {})
    if overrides.get("event_log_channel_id"):
        return int(overrides["event_log_channel_id"])
    if overrides.get("mod_log_channel_id"):
        return int(overrides["mod_log_channel_id"])
    return EVENT_LOG_CHANNEL_ID if _uses_env_fallbacks(guild_id) else 0


def get_event_category_channel_id(guild_id: int, category: str) -> int:
    setting = EVENT_CATEGORY_SETTINGS.get(category)
    if setting is None:
        raise ValueError(f"Unknown event log category: {category}")
    value = _cache.get(guild_id, {}).get(setting)
    return int(value) if value else get_event_log_channel_id(guild_id)


def get_event_log_channel_ids(guild_id: int) -> set[int]:
    channel_ids = {get_event_log_channel_id(guild_id)}
    channel_ids.update(
        get_event_category_channel_id(guild_id, category)
        for category in EVENT_CATEGORY_SETTINGS
    )
    return {channel_id for channel_id in channel_ids if channel_id}


def get_rules_channel_id(guild_id: int) -> int:
    return _channel_id(guild_id, "rules_channel_id", RULES_CHANNEL_ID)


def get_google_form_link(guild_id: int) -> str:
    override = _cache.get(guild_id, {}).get("google_form_link")
    if override:
        return override
    return GOOGLE_FORM_LINK if _uses_env_fallbacks(guild_id) else ""
