from __future__ import annotations

from dataclasses import dataclass, replace

import aiosqlite


@dataclass(slots=True)
class VerificationConfig:
    guild_id: int
    enabled: bool
    channel_id: int
    role_id: int
    panel_message_id: int | None
    minimum_account_age_hours: int


def _from_row(row: tuple) -> VerificationConfig:
    return VerificationConfig(
        guild_id=int(row[0]),
        enabled=bool(row[1]),
        channel_id=int(row[2]),
        role_id=int(row[3]),
        panel_message_id=int(row[4]) if row[4] else None,
        minimum_account_age_hours=row[5],
    )


async def load_configs(
    db: aiosqlite.Connection,
) -> dict[int, VerificationConfig]:
    async with db.execute(
        """
        SELECT guild_id, enabled, channel_id, role_id, panel_message_id,
               minimum_account_age_hours
        FROM verification_settings
        """
    ) as cursor:
        rows = await cursor.fetchall()
    return {config.guild_id: config for config in map(_from_row, rows)}


async def save_config(
    db: aiosqlite.Connection,
    config: VerificationConfig,
    updated_by: int,
) -> None:
    await db.execute(
        """
        INSERT INTO verification_settings (
            guild_id, enabled, channel_id, role_id, panel_message_id,
            minimum_account_age_hours, updated_by
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (guild_id) DO UPDATE SET
            enabled = excluded.enabled,
            channel_id = excluded.channel_id,
            role_id = excluded.role_id,
            panel_message_id = excluded.panel_message_id,
            minimum_account_age_hours = excluded.minimum_account_age_hours,
            updated_by = excluded.updated_by,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            str(config.guild_id),
            int(config.enabled),
            str(config.channel_id),
            str(config.role_id),
            str(config.panel_message_id) if config.panel_message_id else None,
            config.minimum_account_age_hours,
            str(updated_by),
        ),
    )
    await db.commit()


async def set_panel_message(
    db: aiosqlite.Connection,
    config: VerificationConfig,
    message_id: int,
    updated_by: int,
) -> VerificationConfig:
    updated = replace(config, panel_message_id=message_id)
    await save_config(db, updated, updated_by)
    return updated


async def record_verification(
    db: aiosqlite.Connection,
    guild_id: int,
    user_id: int,
    role_id: int,
    account_created_at: str,
) -> None:
    await db.execute(
        """
        INSERT INTO verification_records (
            guild_id, user_id, role_id, account_created_at
        )
        VALUES (?, ?, ?, ?)
        ON CONFLICT (guild_id, user_id) DO UPDATE SET
            role_id = excluded.role_id,
            account_created_at = excluded.account_created_at,
            verified_at = CURRENT_TIMESTAMP
        """,
        (str(guild_id), str(user_id), str(role_id), account_created_at),
    )
    await db.commit()
