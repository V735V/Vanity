from __future__ import annotations

from dataclasses import dataclass, replace

import aiosqlite


VALID_ACTIONS = {"alert", "timeout", "kick", "ban"}


@dataclass(slots=True)
class AntiRaidConfig:
    guild_id: int
    enabled: bool = False
    join_threshold: int = 5
    join_window_seconds: int = 10
    account_age_hours: int = 24
    action: str = "timeout"
    timeout_minutes: int = 60
    slowmode_seconds: int = 10
    raid_duration_minutes: int = 30
    alert_channel_id: int | None = None
    active: bool = False
    triggered_at: str | None = None


def _from_row(row: tuple) -> AntiRaidConfig:
    return AntiRaidConfig(
        guild_id=int(row[0]),
        enabled=bool(row[1]),
        join_threshold=row[2],
        join_window_seconds=row[3],
        account_age_hours=row[4],
        action=row[5],
        timeout_minutes=row[6],
        slowmode_seconds=row[7],
        raid_duration_minutes=row[8],
        alert_channel_id=int(row[9]) if row[9] else None,
        active=bool(row[10]),
        triggered_at=row[11],
    )


async def load_configs(db: aiosqlite.Connection) -> dict[int, AntiRaidConfig]:
    async with db.execute(
        """
        SELECT guild_id, enabled, join_threshold, join_window_seconds,
               account_age_hours, action, timeout_minutes, slowmode_seconds,
               raid_duration_minutes, alert_channel_id, active, triggered_at
        FROM anti_raid_settings
        """
    ) as cursor:
        return {config.guild_id: config for config in map(_from_row, await cursor.fetchall())}


async def save_config(
    db: aiosqlite.Connection,
    config: AntiRaidConfig,
    updated_by: int,
) -> None:
    if config.action not in VALID_ACTIONS:
        raise ValueError("Invalid anti-raid action.")
    await db.execute(
        """
        INSERT INTO anti_raid_settings (
            guild_id, enabled, join_threshold, join_window_seconds,
            account_age_hours, action, timeout_minutes, slowmode_seconds,
            raid_duration_minutes, alert_channel_id, active, triggered_at, updated_by
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (guild_id) DO UPDATE SET
            enabled = excluded.enabled,
            join_threshold = excluded.join_threshold,
            join_window_seconds = excluded.join_window_seconds,
            account_age_hours = excluded.account_age_hours,
            action = excluded.action,
            timeout_minutes = excluded.timeout_minutes,
            slowmode_seconds = excluded.slowmode_seconds,
            raid_duration_minutes = excluded.raid_duration_minutes,
            alert_channel_id = excluded.alert_channel_id,
            active = excluded.active,
            triggered_at = excluded.triggered_at,
            updated_by = excluded.updated_by,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            str(config.guild_id),
            int(config.enabled),
            config.join_threshold,
            config.join_window_seconds,
            config.account_age_hours,
            config.action,
            config.timeout_minutes,
            config.slowmode_seconds,
            config.raid_duration_minutes,
            str(config.alert_channel_id) if config.alert_channel_id else None,
            int(config.active),
            config.triggered_at,
            str(updated_by),
        ),
    )
    await db.commit()


async def set_active(
    db: aiosqlite.Connection,
    config: AntiRaidConfig,
    active: bool,
    updated_by: int,
    triggered_at: str | None = None,
) -> AntiRaidConfig:
    updated = replace(config, active=active, triggered_at=triggered_at)
    await save_config(db, updated, updated_by)
    return updated


async def save_slowmode_snapshot(
    db: aiosqlite.Connection,
    guild_id: int,
    channel_id: int,
    original_delay: int,
) -> None:
    await db.execute(
        """
        INSERT OR IGNORE INTO anti_raid_slowmode_snapshots (
            guild_id, channel_id, original_delay
        )
        VALUES (?, ?, ?)
        """,
        (str(guild_id), str(channel_id), original_delay),
    )
    await db.commit()


async def get_slowmode_snapshots(
    db: aiosqlite.Connection,
    guild_id: int,
) -> list[tuple[int, int]]:
    async with db.execute(
        """
        SELECT channel_id, original_delay
        FROM anti_raid_slowmode_snapshots
        WHERE guild_id = ?
        """,
        (str(guild_id),),
    ) as cursor:
        return [(int(channel_id), delay) for channel_id, delay in await cursor.fetchall()]


async def delete_slowmode_snapshot(
    db: aiosqlite.Connection,
    guild_id: int,
    channel_id: int,
) -> None:
    await db.execute(
        """
        DELETE FROM anti_raid_slowmode_snapshots
        WHERE guild_id = ? AND channel_id = ?
        """,
        (str(guild_id), str(channel_id)),
    )
