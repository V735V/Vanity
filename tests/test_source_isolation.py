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


def test_startup_loads_environment_before_runtime_paths() -> None:
    main = _normalized("main.py")
    db = _normalized("utils/db.py")

    assert main.index("load_dotenv()") < main.index("from utils.db import close_db")
    assert "os.makedirs(DATA_DIR, exist_ok=True)" in main
    assert "os.makedirs(os.path.dirname(DB), exist_ok=True)" in db


def test_kick_and_ban_require_specific_permissions() -> None:
    actions = _normalized("cogs/moderation/actions.py")
    views = _normalized("cogs/moderation/views.py")

    assert "@app_commands.default_permissions(kick_members=True)" in actions
    assert "@app_commands.checks.has_permissions(kick_members=True)" in actions
    assert "@app_commands.default_permissions(ban_members=True)" in actions
    assert "@app_commands.checks.has_permissions(ban_members=True)" in actions
    assert '_check_permission(interaction, "kick_members", "Kick Members")' in views
    assert '_check_permission(interaction, "ban_members", "Ban Members")' in views


def test_admin_tools_have_runtime_permission_checks() -> None:
    automod = _normalized("cogs/protection/automod.py")
    lockdown = _normalized("cogs/lockdown.py")
    rules = _normalized("cogs/community/rules.py")

    assert automod.count("@app_commands.checks.has_permissions(administrator=True)") >= 4
    assert lockdown.count("@app_commands.checks.has_permissions(administrator=True)") >= 4
    assert rules.count("@app_commands.checks.has_permissions(administrator=True)") >= 2
