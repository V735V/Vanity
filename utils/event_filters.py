from __future__ import annotations

import aiosqlite


EVENT_FILTER_KEYS = {
    "message",
    "member",
    "voice",
    "channel",
    "role",
    "invite",
    "thread",
    "emoji",
    "sticker",
    "server",
}

_disabled: dict[int, set[str]] = {}


async def load_event_filters(db: aiosqlite.Connection) -> None:
    async with db.execute(
        "SELECT guild_id, event_key, enabled FROM event_log_filters"
    ) as cursor:
        rows = await cursor.fetchall()
    _disabled.clear()
    for guild_id, event_key, enabled in rows:
        if not enabled:
            _disabled.setdefault(int(guild_id), set()).add(event_key)


def event_enabled(guild_id: int, event_key: str) -> bool:
    if event_key not in EVENT_FILTER_KEYS:
        raise ValueError(f"Unknown event filter: {event_key}")
    return event_key not in _disabled.get(guild_id, set())


async def set_event_filter(
    db: aiosqlite.Connection,
    guild_id: int,
    event_key: str,
    enabled: bool,
    updated_by: int,
) -> None:
    if event_key not in EVENT_FILTER_KEYS:
        raise ValueError(f"Unknown event filter: {event_key}")
    await db.execute(
        """
        INSERT INTO event_log_filters (guild_id, event_key, enabled, updated_by)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (guild_id, event_key) DO UPDATE SET
            enabled = excluded.enabled,
            updated_by = excluded.updated_by,
            updated_at = CURRENT_TIMESTAMP
        """,
        (str(guild_id), event_key, int(enabled), str(updated_by)),
    )
    await db.commit()
    disabled = _disabled.setdefault(guild_id, set())
    if enabled:
        disabled.discard(event_key)
    else:
        disabled.add(event_key)


def disabled_event_filters(guild_id: int) -> set[str]:
    return set(_disabled.get(guild_id, set()))
