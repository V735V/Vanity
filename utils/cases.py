from __future__ import annotations

import asyncio
from dataclasses import dataclass

import aiosqlite


_CREATE_LOCK = asyncio.Lock()

VALID_APPEAL_STATUSES = {
    "not_applicable",
    "eligible",
    "pending",
    "approved",
    "denied",
}
VALID_CASE_STATUSES = {"open", "resolved", "deleted"}


@dataclass(slots=True)
class ModerationCase:
    case_number: int
    guild_id: int
    user_id: int
    action: str
    reason: str
    moderator_id: int
    evidence: str | None
    notes: str | None
    expires_at: str | None
    appeal_status: str
    status: str
    created_at: str
    updated_at: str
    deleted_by: int | None
    deleted_at: str | None


def _from_row(row: tuple) -> ModerationCase:
    return ModerationCase(
        case_number=row[0],
        guild_id=int(row[1]),
        user_id=int(row[2]),
        action=row[3],
        reason=row[4],
        moderator_id=int(row[5]),
        evidence=row[6],
        notes=row[7],
        expires_at=row[8],
        appeal_status=row[9],
        status=row[10],
        created_at=row[11],
        updated_at=row[12],
        deleted_by=int(row[13]) if row[13] else None,
        deleted_at=row[14],
    )


async def create_case(
    db: aiosqlite.Connection,
    *,
    guild_id: int,
    user_id: int,
    action: str,
    reason: str,
    moderator_id: int,
    evidence: str | None = None,
    notes: str | None = None,
    expires_at: str | None = None,
    appeal_status: str = "not_applicable",
) -> int:
    if appeal_status not in VALID_APPEAL_STATUSES:
        raise ValueError("Invalid appeal status.")

    async with _CREATE_LOCK:
        try:
            async with db.execute(
                """
                SELECT COALESCE(MAX(case_number), 0) + 1
                FROM moderation_cases
                WHERE guild_id = ?
                """,
                (str(guild_id),),
            ) as cursor:
                case_number = (await cursor.fetchone())[0]
            await db.execute(
                """
                INSERT INTO moderation_cases (
                    case_number, guild_id, user_id, action, reason, moderator_id,
                    evidence, notes, expires_at, appeal_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    case_number,
                    str(guild_id),
                    str(user_id),
                    action,
                    reason,
                    str(moderator_id),
                    evidence,
                    notes,
                    expires_at,
                    appeal_status,
                ),
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise
    return case_number


async def get_case(
    db: aiosqlite.Connection,
    guild_id: int,
    case_number: int,
    *,
    include_deleted: bool = False,
) -> ModerationCase | None:
    query = """
        SELECT case_number, guild_id, user_id, action, reason, moderator_id,
               evidence, notes, expires_at, appeal_status, status, created_at,
               updated_at, deleted_by, deleted_at
        FROM moderation_cases
        WHERE guild_id = ? AND case_number = ?
    """
    params: tuple[str | int, ...] = (str(guild_id), case_number)
    if not include_deleted:
        query += " AND status != 'deleted'"
    async with db.execute(query, params) as cursor:
        row = await cursor.fetchone()
    return _from_row(row) if row else None


async def list_cases(
    db: aiosqlite.Connection,
    guild_id: int,
    *,
    user_id: int | None = None,
    status: str | None = None,
    action: str | None = None,
    include_deleted: bool = False,
    limit: int = 15,
) -> list[ModerationCase]:
    if status is not None and status not in VALID_CASE_STATUSES:
        raise ValueError("Invalid case status.")
    if limit < 1 or limit > 25:
        raise ValueError("Case list limit must be between 1 and 25.")

    query = """
        SELECT case_number, guild_id, user_id, action, reason, moderator_id,
               evidence, notes, expires_at, appeal_status, status, created_at,
               updated_at, deleted_by, deleted_at
        FROM moderation_cases
        WHERE guild_id = ?
    """
    params: list[str | int] = [str(guild_id)]

    if user_id is not None:
        query += " AND user_id = ?"
        params.append(str(user_id))
    if status is not None:
        query += " AND status = ?"
        params.append(status)
    elif not include_deleted:
        query += " AND status != 'deleted'"

    normalized_action = action.strip().lower() if action else ""
    if normalized_action:
        query += " AND LOWER(action) LIKE ?"
        params.append(f"%{normalized_action}%")

    query += " ORDER BY case_number DESC LIMIT ?"
    params.append(limit)

    async with db.execute(query, tuple(params)) as cursor:
        rows = await cursor.fetchall()
    return [_from_row(row) for row in rows]


async def update_case(
    db: aiosqlite.Connection,
    guild_id: int,
    case_number: int,
    changes: dict[str, str | None],
) -> bool:
    allowed = {"reason", "evidence", "notes", "appeal_status", "status"}
    if not changes or not set(changes).issubset(allowed):
        raise ValueError("Unknown or missing case fields.")
    if (
        "appeal_status" in changes
        and changes["appeal_status"] not in VALID_APPEAL_STATUSES
    ):
        raise ValueError("Invalid appeal status.")
    if "status" in changes and changes["status"] not in VALID_CASE_STATUSES:
        raise ValueError("Invalid case status.")

    assignments = ", ".join(f"{column} = ?" for column in changes)
    cursor = await db.execute(
        f"""
        UPDATE moderation_cases
        SET {assignments}, updated_at = CURRENT_TIMESTAMP
        WHERE guild_id = ? AND case_number = ? AND status != 'deleted'
        """,
        (*changes.values(), str(guild_id), case_number),
    )
    await db.commit()
    return cursor.rowcount > 0


async def delete_case(
    db: aiosqlite.Connection,
    guild_id: int,
    case_number: int,
    deleted_by: int,
    deletion_reason: str,
) -> bool:
    cursor = await db.execute(
        """
        UPDATE moderation_cases
        SET status = 'deleted',
            notes = CASE
                WHEN notes IS NULL OR notes = '' THEN ?
                ELSE notes || CHAR(10) || ?
            END,
            deleted_by = ?,
            deleted_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE guild_id = ? AND case_number = ? AND status != 'deleted'
        """,
        (
            f"Deletion reason: {deletion_reason}",
            f"Deletion reason: {deletion_reason}",
            str(deleted_by),
            str(guild_id),
            case_number,
        ),
    )
    await db.commit()
    return cursor.rowcount > 0
