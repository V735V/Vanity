from __future__ import annotations

import aiosqlite


async def save_permission_snapshot(
    db: aiosqlite.Connection,
    guild_id: int,
    channel_id: int,
    role_id: int,
    permission: str,
    original_value: bool | None,
) -> bool:
    """Store a role's pre-lockdown value. Returns False if one is already saved.

    Keeping the first value means locking a channel twice cannot overwrite the
    original permissions with the locked ones.
    """
    cursor = await db.execute(
        """
        INSERT OR IGNORE INTO lockdown_permission_snapshots (
            guild_id, channel_id, role_id, permission, original_value
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            str(guild_id),
            str(channel_id),
            str(role_id),
            permission,
            None if original_value is None else int(original_value),
        ),
    )
    await db.commit()
    return cursor.rowcount > 0


async def get_permission_snapshots(
    db: aiosqlite.Connection,
    guild_id: int,
    channel_id: int,
) -> list[tuple[int, str, bool | None]]:
    async with db.execute(
        """
        SELECT role_id, permission, original_value
        FROM lockdown_permission_snapshots
        WHERE guild_id = ? AND channel_id = ?
        """,
        (str(guild_id), str(channel_id)),
    ) as cursor:
        rows = await cursor.fetchall()
    return [
        (int(role_id), permission, None if value is None else bool(value))
        for role_id, permission, value in rows
    ]


async def delete_permission_snapshot(
    db: aiosqlite.Connection,
    guild_id: int,
    channel_id: int,
    role_id: int,
    permission: str,
) -> None:
    await db.execute(
        """
        DELETE FROM lockdown_permission_snapshots
        WHERE guild_id = ? AND channel_id = ? AND role_id = ? AND permission = ?
        """,
        (str(guild_id), str(channel_id), str(role_id), permission),
    )
    await db.commit()


async def delete_channel_snapshots(
    db: aiosqlite.Connection,
    guild_id: int,
    channel_id: int,
) -> None:
    await db.execute(
        "DELETE FROM lockdown_permission_snapshots WHERE guild_id = ? AND channel_id = ?",
        (str(guild_id), str(channel_id)),
    )
    await db.commit()
