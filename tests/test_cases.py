from __future__ import annotations

import pytest

from utils.cases import create_case, delete_case, get_case, list_cases, update_case


@pytest.mark.asyncio
async def test_case_numbers_and_records_are_isolated_per_server(db) -> None:
    first_100 = await create_case(
        db,
        guild_id=100,
        user_id=10,
        action="Warning",
        reason="server 100",
        moderator_id=1,
    )
    first_200 = await create_case(
        db,
        guild_id=200,
        user_id=10,
        action="Warning",
        reason="server 200",
        moderator_id=2,
    )
    second_100 = await create_case(
        db,
        guild_id=100,
        user_id=10,
        action="Kick",
        reason="server 100 second",
        moderator_id=1,
    )

    assert (first_100, first_200, second_100) == (1, 1, 2)
    assert (await get_case(db, 100, 1)).reason == "server 100"
    assert (await get_case(db, 200, 1)).reason == "server 200"
    assert await get_case(db, 300, 1) is None


@pytest.mark.asyncio
async def test_wrong_server_cannot_update_or_delete_a_case(db) -> None:
    case_number = await create_case(
        db,
        guild_id=100,
        user_id=10,
        action="Ban",
        reason="original",
        moderator_id=1,
        appeal_status="eligible",
    )

    assert not await update_case(db, 200, case_number, {"reason": "leaked"})
    assert not await delete_case(db, 200, case_number, 2, "wrong server")

    case = await get_case(db, 100, case_number)
    assert case is not None
    assert case.reason == "original"
    assert case.status == "open"

    assert await update_case(db, 100, case_number, {"reason": "updated"})
    assert await delete_case(db, 100, case_number, 1, "complete")
    assert await get_case(db, 100, case_number) is None

    deleted = await get_case(db, 100, case_number, include_deleted=True)
    assert deleted is not None
    assert deleted.status == "deleted"
    assert deleted.deleted_by == 1
    assert "Deletion reason: complete" in deleted.notes


@pytest.mark.asyncio
async def test_case_listing_filters_are_server_scoped(db) -> None:
    await create_case(
        db,
        guild_id=100,
        user_id=10,
        action="Warning",
        reason="server 100 warning",
        moderator_id=1,
    )
    case_number = await create_case(
        db,
        guild_id=100,
        user_id=11,
        action="Ban",
        reason="server 100 ban",
        moderator_id=1,
    )
    await create_case(
        db,
        guild_id=200,
        user_id=10,
        action="Ban",
        reason="server 200 ban",
        moderator_id=2,
    )
    assert await update_case(db, 100, case_number, {"status": "resolved"})

    member_cases = await list_cases(db, 100, user_id=10)
    ban_cases = await list_cases(db, 100, action="ban", status="resolved")
    open_cases = await list_cases(db, 100, status="open")

    assert [case.reason for case in member_cases] == ["server 100 warning"]
    assert [case.reason for case in ban_cases] == ["server 100 ban"]
    assert [case.reason for case in open_cases] == ["server 100 warning"]


@pytest.mark.asyncio
async def test_cases_reject_invalid_changes(db) -> None:
    with pytest.raises(ValueError):
        await create_case(
            db,
            guild_id=100,
            user_id=10,
            action="Ban",
            reason="invalid",
            moderator_id=1,
            appeal_status="unknown",
        )

    with pytest.raises(ValueError):
        await update_case(db, 100, 1, {"unknown": "value"})

    with pytest.raises(ValueError):
        await update_case(db, 100, 1, {"status": "unknown"})
