from __future__ import annotations

import pytest

from utils import event_filters


@pytest.mark.asyncio
async def test_event_filters_are_isolated_and_reload_from_sqlite(db) -> None:
    await event_filters.set_event_filter(db, 100, "message", False, 1)
    await event_filters.set_event_filter(db, 200, "voice", False, 2)

    assert not event_filters.event_enabled(100, "message")
    assert event_filters.event_enabled(100, "voice")
    assert event_filters.event_enabled(200, "message")
    assert not event_filters.event_enabled(200, "voice")

    event_filters._disabled.clear()
    await event_filters.load_event_filters(db)

    assert event_filters.disabled_event_filters(100) == {"message"}
    assert event_filters.disabled_event_filters(200) == {"voice"}

    await event_filters.set_event_filter(db, 100, "message", True, 1)
    assert event_filters.event_enabled(100, "message")
    assert not event_filters.event_enabled(200, "voice")


@pytest.mark.asyncio
async def test_event_filters_reject_unknown_keys(db) -> None:
    with pytest.raises(ValueError):
        event_filters.event_enabled(100, "unknown")

    with pytest.raises(ValueError):
        await event_filters.set_event_filter(db, 100, "unknown", False, 1)
