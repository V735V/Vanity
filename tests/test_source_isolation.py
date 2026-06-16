from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _normalized(path: str) -> str:
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


def test_cogs_do_not_resolve_channels_globally() -> None:
    forbidden = {
        "self.bot.get_channel(",
        "interaction.client.get_channel(",
        "client.get_channel(",
        "bot.get_channel(",
    }

    for path in (ROOT / "cogs").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for expression in forbidden:
            assert expression not in source, f"{path} uses {expression}"


def test_destructive_command_queries_are_guild_scoped() -> None:
    views = _normalized("cogs/moderation/views.py")
    sticky = _normalized("cogs/community/sticky.py")
    reason_presets = _normalized("utils/reason_presets.py")

    assert (
        "DELETE FROM warnings WHERE id = ? AND guild_id = ? AND user_id = ?" in views
    )
    assert (
        "DELETE FROM mod_notes WHERE id = ? AND guild_id = ? AND user_id = ?" in views
    )
    assert "DELETE FROM sticky_messages WHERE channel_id = ? AND guild_id = ?" in sticky
    assert (
        "UPDATE sticky_messages SET message_id = ?"
        " WHERE channel_id = ? AND guild_id = ?"
    ) in sticky
    assert "DELETE FROM reason_presets WHERE guild_id = ? AND name = ?" in reason_presets


def test_manual_case_command_uses_current_server_and_moderator() -> None:
    cases = _normalized("cogs/moderation/cases.py")

    assert 'name="startcase"' in cases
    assert 'name="casesearch"' in cases
    assert 'name="opencases"' in cases
    assert "guild_id=interaction.guild_id" in cases
    assert "moderator_id=interaction.user.id" in cases


def test_server_setting_environment_fallbacks_do_not_return() -> None:
    assert not (ROOT / "config.py").exists()
    assert (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()[-1] == (
        "DISCORD_TOKEN=your_bot_token_here"
    )

    source = _normalized("utils/server_settings.py")
    for name in {
        "FALLBACK_GUILD_ID",
        "GOOGLE_FORM_LINK",
        "MOD_LOG_CHANNEL_ID",
        "EVENT_LOG_CHANNEL_ID",
        "RULES_CHANNEL_ID",
    }:
        assert name not in source
