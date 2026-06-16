from __future__ import annotations

from dataclasses import dataclass

import aiosqlite


MAX_PRESET_NAME_LENGTH = 32
MAX_REASON_LENGTH = 1000


@dataclass(slots=True)
class ReasonPreset:
    name: str
    reason: str
    created_by: int
    created_at: str


def normalize_preset_name(name: str) -> str:
    normalized = " ".join(name.strip().lower().split())
    if not normalized:
        raise ValueError("Preset name cannot be empty.")
    if len(normalized) > MAX_PRESET_NAME_LENGTH:
        raise ValueError(f"Preset name must be {MAX_PRESET_NAME_LENGTH} characters or fewer.")
    return normalized


def _normalize_reason(reason: str) -> str:
    normalized = reason.strip()
    if not normalized:
        raise ValueError("Reason cannot be empty.")
    if len(normalized) > MAX_REASON_LENGTH:
        raise ValueError(f"Reason must be {MAX_REASON_LENGTH} characters or fewer.")
    return normalized


def _from_row(row: tuple[str, str, str, str]) -> ReasonPreset:
    return ReasonPreset(
        name=row[0],
        reason=row[1],
        created_by=int(row[2]),
        created_at=row[3],
    )


async def save_reason_preset(
    db: aiosqlite.Connection,
    guild_id: int,
    name: str,
    reason: str,
    created_by: int,
) -> str:
    normalized_name = normalize_preset_name(name)
    normalized_reason = _normalize_reason(reason)
    await db.execute(
        """
        INSERT INTO reason_presets (guild_id, name, reason, created_by)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (guild_id, name) DO UPDATE SET
            reason = excluded.reason,
            created_by = excluded.created_by,
            created_at = CURRENT_TIMESTAMP
        """,
        (str(guild_id), normalized_name, normalized_reason, str(created_by)),
    )
    await db.commit()
    return normalized_name


async def list_reason_presets(
    db: aiosqlite.Connection,
    guild_id: int,
) -> list[ReasonPreset]:
    async with db.execute(
        """
        SELECT name, reason, created_by, created_at
        FROM reason_presets
        WHERE guild_id = ?
        ORDER BY name COLLATE NOCASE
        """,
        (str(guild_id),),
    ) as cursor:
        rows = await cursor.fetchall()
    return [_from_row(row) for row in rows]


async def delete_reason_preset(
    db: aiosqlite.Connection,
    guild_id: int,
    name: str,
) -> bool:
    normalized_name = normalize_preset_name(name)
    cursor = await db.execute(
        "DELETE FROM reason_presets WHERE guild_id = ? AND name = ?",
        (str(guild_id), normalized_name),
    )
    await db.commit()
    return cursor.rowcount > 0
