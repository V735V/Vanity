from __future__ import annotations

import pytest

from utils import server_settings


def test_unconfigured_server_has_no_environment_fallbacks(monkeypatch) -> None:
    monkeypatch.setenv("MOD_LOG_CHANNEL_ID", "999")
    monkeypatch.setenv("EVENT_LOG_CHANNEL_ID", "998")
    monkeypatch.setenv("RULES_CHANNEL_ID", "997")
    monkeypatch.setenv("GOOGLE_FORM_LINK", "https://example.com/leak")

    server_settings._cache.clear()

    assert server_settings.get_mod_log_channel_id(100) == 0
    assert server_settings.get_event_log_channel_id(100) == 0
    assert server_settings.get_event_category_channel_id(100, "message") == 0
    assert server_settings.get_rules_channel_id(100) == 0
    assert server_settings.get_google_form_link(100) == ""


@pytest.mark.asyncio
async def test_server_settings_are_isolated_and_reload_from_sqlite(db) -> None:
    await server_settings.set_server_settings(
        db,
        100,
        {
            "mod_log_channel_id": "110",
            "message_log_channel_id": "111",
            "rules_channel_id": "112",
            "google_form_link": "https://example.com/100",
        },
        1,
    )
    await server_settings.set_server_settings(
        db,
        200,
        {
            "mod_log_channel_id": "210",
            "event_log_channel_id": "211",
            "rules_channel_id": "212",
            "google_form_link": "https://example.com/200",
        },
        2,
    )

    server_settings._cache.clear()
    await server_settings.load_server_settings(db)

    assert server_settings.get_mod_log_channel_id(100) == 110
    assert server_settings.get_event_log_channel_id(100) == 110
    assert server_settings.get_event_category_channel_id(100, "message") == 111
    assert server_settings.get_event_category_channel_id(100, "voice") == 110
    assert server_settings.get_rules_channel_id(100) == 112
    assert server_settings.get_google_form_link(100) == "https://example.com/100"

    assert server_settings.get_mod_log_channel_id(200) == 210
    assert server_settings.get_event_log_channel_id(200) == 211
    assert server_settings.get_event_category_channel_id(200, "message") == 211
    assert server_settings.get_rules_channel_id(200) == 212
    assert server_settings.get_google_form_link(200) == "https://example.com/200"

    assert server_settings.get_mod_log_channel_id(300) == 0
    assert server_settings.get_google_form_link(300) == ""


@pytest.mark.asyncio
async def test_resetting_settings_only_changes_the_target_server(db) -> None:
    for guild_id, channel_id in [(100, "110"), (200, "210")]:
        await server_settings.set_server_settings(
            db,
            guild_id,
            {
                "mod_log_channel_id": channel_id,
                "rules_channel_id": str(int(channel_id) + 1),
            },
            1,
        )

    await server_settings.reset_server_setting(db, 100, "mod_log_channel_id", 1)

    assert server_settings.get_mod_log_channel_id(100) == 0
    assert server_settings.get_rules_channel_id(100) == 111
    assert server_settings.get_mod_log_channel_id(200) == 210

    await server_settings.reset_server_setting(db, 100, None, 1)

    assert server_settings.get_server_settings(100) == {}
    assert server_settings.get_mod_log_channel_id(200) == 210


@pytest.mark.asyncio
async def test_server_settings_reject_unknown_fields(db) -> None:
    with pytest.raises(ValueError):
        await server_settings.set_server_settings(db, 100, {"unknown": "1"}, 1)

    with pytest.raises(ValueError):
        await server_settings.reset_server_setting(db, 100, "unknown", 1)

    with pytest.raises(ValueError):
        server_settings.get_event_category_channel_id(100, "unknown")
