from __future__ import annotations

import pytest

from utils.antiraid import (
    AntiRaidConfig,
    delete_slowmode_snapshot,
    get_slowmode_snapshots,
    load_configs as load_antiraid_configs,
    save_config as save_antiraid_config,
    save_slowmode_snapshot,
)
from utils.reason_presets import (
    delete_reason_preset,
    list_reason_presets,
    save_reason_preset,
)
from utils.verification import (
    VerificationConfig,
    load_configs as load_verification_configs,
    record_verification,
    save_config as save_verification_config,
)


@pytest.mark.asyncio
async def test_reason_presets_are_isolated_by_server(db) -> None:
    await save_reason_preset(db, 100, "Spam", "server 100 reason", 1)
    await save_reason_preset(db, 200, "Spam", "server 200 reason", 2)

    first_server_presets = await list_reason_presets(db, 100)
    second_server_presets = await list_reason_presets(db, 200)

    assert [preset.reason for preset in first_server_presets] == ["server 100 reason"]
    assert [preset.reason for preset in second_server_presets] == ["server 200 reason"]

    assert not await delete_reason_preset(db, 100, "missing")
    assert await delete_reason_preset(db, 100, "spam")

    assert await list_reason_presets(db, 100) == []
    assert [preset.reason for preset in await list_reason_presets(db, 200)] == [
        "server 200 reason"
    ]


@pytest.mark.asyncio
async def test_community_automod_and_tempban_records_are_isolated(db) -> None:
    for guild_id, suffix in [("100", "a"), ("200", "b")]:
        await db.execute(
            """
            INSERT INTO rules (rule_number, rule_text, guild_id, added_by)
            VALUES (?, ?, ?, ?)
            """,
            (1, f"rule-{suffix}", guild_id, "1"),
        )
        await db.execute(
            """
            INSERT INTO welcome_messages (guild_id, message, updated_by)
            VALUES (?, ?, ?)
            """,
            (guild_id, f"welcome-{suffix}", "1"),
        )
        await db.execute(
            """
            INSERT INTO automod_restricted_channels (
                channel_id, guild_id, punishment, added_by
            )
            VALUES (?, ?, ?, ?)
            """,
            ("50", guild_id, f"action-{suffix}", "1"),
        )
        await db.execute(
            """
            INSERT INTO temp_bans (
                guild_id, user_id, case_number, reason, moderator_id, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (guild_id, "10", 1, f"tempban-{suffix}", "1", "2030-01-01T00:00:00"),
        )
    await db.commit()

    async with db.execute(
        "SELECT rule_text FROM rules WHERE rule_number = ? AND guild_id = ?",
        (1, "100"),
    ) as cursor:
        assert await cursor.fetchone() == ("rule-a",)
    async with db.execute(
        "SELECT message FROM welcome_messages WHERE guild_id = ?",
        ("200",),
    ) as cursor:
        assert await cursor.fetchone() == ("welcome-b",)

    await db.execute(
        """
        DELETE FROM automod_restricted_channels
        WHERE channel_id = ? AND guild_id = ?
        """,
        ("50", "100"),
    )
    await db.execute(
        "DELETE FROM temp_bans WHERE user_id = ? AND guild_id = ?",
        ("10", "100"),
    )
    await db.commit()

    async with db.execute(
        "SELECT punishment FROM automod_restricted_channels WHERE guild_id = ?",
        ("200",),
    ) as cursor:
        assert await cursor.fetchone() == ("action-b",)
    async with db.execute(
        "SELECT reason FROM temp_bans WHERE guild_id = ?",
        ("200",),
    ) as cursor:
        assert await cursor.fetchone() == ("tempban-b",)


@pytest.mark.asyncio
async def test_antiraid_configs_and_snapshots_are_isolated(db) -> None:
    await save_antiraid_config(
        db,
        AntiRaidConfig(guild_id=100, enabled=True, action="kick"),
        updated_by=1,
    )
    await save_antiraid_config(
        db,
        AntiRaidConfig(guild_id=200, enabled=True, action="ban"),
        updated_by=2,
    )
    await save_slowmode_snapshot(db, 100, 50, 5)
    await save_slowmode_snapshot(db, 200, 50, 10)

    configs = await load_antiraid_configs(db)
    assert configs[100].action == "kick"
    assert configs[200].action == "ban"
    assert await get_slowmode_snapshots(db, 100) == [(50, 5)]
    assert await get_slowmode_snapshots(db, 200) == [(50, 10)]

    await delete_slowmode_snapshot(db, 100, 50)
    await db.commit()

    assert await get_slowmode_snapshots(db, 100) == []
    assert await get_slowmode_snapshots(db, 200) == [(50, 10)]


@pytest.mark.asyncio
async def test_verification_settings_and_records_are_isolated(db) -> None:
    await save_verification_config(
        db,
        VerificationConfig(100, True, 110, 120, None, 24),
        updated_by=1,
    )
    await save_verification_config(
        db,
        VerificationConfig(200, True, 210, 220, None, 48),
        updated_by=2,
    )
    await record_verification(db, 100, 10, 120, "2025-01-01T00:00:00+00:00")
    await record_verification(db, 200, 10, 220, "2025-01-02T00:00:00+00:00")

    configs = await load_verification_configs(db)
    assert configs[100].role_id == 120
    assert configs[200].role_id == 220

    async with db.execute(
        """
        SELECT guild_id, role_id
        FROM verification_records
        WHERE user_id = ?
        ORDER BY guild_id
        """,
        ("10",),
    ) as cursor:
        rows = await cursor.fetchall()

    assert rows == [("100", "120"), ("200", "220")]


@pytest.mark.asyncio
async def test_destructive_queries_require_server_and_member(db) -> None:
    for guild_id, suffix in [("100", "a"), ("200", "b")]:
        await db.execute(
            """
            INSERT INTO warnings (user_id, guild_id, reason, moderator_id)
            VALUES (?, ?, ?, ?)
            """,
            ("10", guild_id, f"warning-{suffix}", "1"),
        )
        await db.execute(
            """
            INSERT INTO mod_notes (guild_id, user_id, note, moderator_id)
            VALUES (?, ?, ?, ?)
            """,
            (guild_id, "10", f"note-{suffix}", "1"),
        )
    await db.commit()

    async with db.execute(
        "SELECT id FROM warnings WHERE guild_id = ?",
        ("200",),
    ) as cursor:
        warning_id = (await cursor.fetchone())[0]
    async with db.execute(
        "SELECT id FROM mod_notes WHERE guild_id = ?",
        ("200",),
    ) as cursor:
        note_id = (await cursor.fetchone())[0]

    await db.execute(
        "DELETE FROM warnings WHERE id = ? AND guild_id = ? AND user_id = ?",
        (warning_id, "100", "10"),
    )
    await db.execute(
        "DELETE FROM mod_notes WHERE id = ? AND guild_id = ? AND user_id = ?",
        (note_id, "100", "10"),
    )
    await db.commit()

    async with db.execute(
        "SELECT reason FROM warnings WHERE guild_id = ?",
        ("200",),
    ) as cursor:
        assert await cursor.fetchone() == ("warning-b",)
    async with db.execute(
        "SELECT note FROM mod_notes WHERE guild_id = ?",
        ("200",),
    ) as cursor:
        assert await cursor.fetchone() == ("note-b",)
