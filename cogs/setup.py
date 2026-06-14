from __future__ import annotations

from urllib.parse import urlparse

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from utils.server_settings import (
    get_event_log_channel_id,
    get_google_form_link,
    get_mod_log_channel_id,
    get_rules_channel_id,
    get_server_overrides,
    load_server_settings,
    reset_server_setting,
    set_server_settings,
)

SETTING_CHOICES = [
    app_commands.Choice(name="All settings", value="all"),
    app_commands.Choice(name="Moderation log channel", value="mod_log_channel_id"),
    app_commands.Choice(name="Event log channel", value="event_log_channel_id"),
    app_commands.Choice(name="Rules channel", value="rules_channel_id"),
    app_commands.Choice(name="Ban appeal form", value="google_form_link"),
]


def _valid_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _channel_value(guild: discord.Guild, channel_id: int) -> str:
    if not channel_id:
        return "*Not configured*"
    channel = guild.get_channel(channel_id)
    return channel.mention if channel else f"<#{channel_id}>"


class ServerSetup(commands.Cog):
    """Configure server-specific bot settings from Discord."""

    def __init__(self, bot: commands.Bot, db: aiosqlite.Connection) -> None:
        self.bot = bot
        self.db = db

    async def cog_load(self) -> None:
        await load_server_settings(self.db)

    @app_commands.command(
        name="setup",
        description="Configure this server's bot channels and ban appeal form.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        mod_log_channel="Channel for moderation actions and audit reports",
        event_log_channel="Channel for server event logs",
        rules_channel="Channel linked from rule messages",
        appeal_form_url="Ban appeal form URL",
    )
    async def setup_server(
        self,
        interaction: discord.Interaction,
        mod_log_channel: discord.TextChannel | None = None,
        event_log_channel: discord.TextChannel | None = None,
        rules_channel: discord.TextChannel | None = None,
        appeal_form_url: str | None = None,
    ) -> None:
        changes: list[tuple[str, str, str]] = []
        if mod_log_channel:
            changes.append(
                ("mod_log_channel_id", str(mod_log_channel.id), "Moderation log channel")
            )
        if event_log_channel:
            changes.append(
                ("event_log_channel_id", str(event_log_channel.id), "Event log channel")
            )
        if rules_channel:
            changes.append(
                ("rules_channel_id", str(rules_channel.id), "Rules channel")
            )
        if appeal_form_url:
            appeal_form_url = appeal_form_url.strip()
            if len(appeal_form_url) > 512 or not _valid_url(appeal_form_url):
                await interaction.response.send_message(
                    "The appeal form URL must be a valid HTTP or HTTPS URL.",
                    ephemeral=True,
                )
                return
            changes.append(("google_form_link", appeal_form_url, "Ban appeal form"))

        if not changes:
            await interaction.response.send_message(
                "Choose at least one setting to update.",
                ephemeral=True,
            )
            return

        try:
            await set_server_settings(
                self.db,
                interaction.guild_id,
                {setting: value for setting, value, _ in changes},
                interaction.user.id,
            )
        except Exception:
            await self.db.rollback()
            await load_server_settings(self.db)
            await interaction.response.send_message(
                "Something went wrong while saving the server settings.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Server Setup Updated",
            color=discord.Color(0xDCC6F7),
        )
        for setting, value, label in changes:
            shown = f"<#{value}>" if setting.endswith("_channel_id") else value
            embed.add_field(name=label, value=shown, inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="showsetup",
        description="Show this server's current bot configuration.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def show_setup(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        overrides = get_server_overrides(guild.id)
        embed = discord.Embed(
            title="Server Setup",
            description="Server overrides take priority over `.env` fallback values.",
            color=discord.Color(0xDCC6F7),
        )
        embed.add_field(
            name="Moderation Log Channel",
            value=_channel_value(guild, get_mod_log_channel_id(guild.id)),
            inline=False,
        )
        embed.add_field(
            name="Event Log Channel",
            value=_channel_value(guild, get_event_log_channel_id(guild.id)),
            inline=False,
        )
        embed.add_field(
            name="Rules Channel",
            value=_channel_value(guild, get_rules_channel_id(guild.id)),
            inline=False,
        )
        embed.add_field(
            name="Ban Appeal Form",
            value=get_google_form_link(guild.id) or "*Not configured*",
            inline=False,
        )
        configured = sum(bool(value) for value in overrides.values())
        embed.set_footer(text=f"{configured} server override(s) configured")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="resetsetup",
        description="Reset a server setting to its .env fallback.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(setting=SETTING_CHOICES)
    async def reset_setup(
        self,
        interaction: discord.Interaction,
        setting: app_commands.Choice[str],
    ) -> None:
        selected = None if setting.value == "all" else setting.value
        try:
            await reset_server_setting(
                self.db,
                interaction.guild_id,
                selected,
                interaction.user.id,
            )
        except Exception:
            await self.db.rollback()
            await load_server_settings(self.db)
            await interaction.response.send_message(
                "Something went wrong while resetting the server settings.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            f"{setting.name} reset to its fallback behavior.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ServerSetup(bot, bot.db))
