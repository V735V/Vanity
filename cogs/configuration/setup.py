from __future__ import annotations

from urllib.parse import urlparse

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import SIGNATURE_COLOR
from utils.server_settings import (
    get_event_log_channel_id,
    get_event_category_channel_id,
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
    app_commands.Choice(
        name="General event fallback channel",
        value="event_log_channel_id",
    ),
    app_commands.Choice(name="Message log channel", value="message_log_channel_id"),
    app_commands.Choice(name="Voice log channel", value="voice_log_channel_id"),
    app_commands.Choice(name="Member log channel", value="member_log_channel_id"),
    app_commands.Choice(name="Channel log channel", value="channel_log_channel_id"),
    app_commands.Choice(name="Role log channel", value="role_log_channel_id"),
    app_commands.Choice(name="Server log channel", value="server_log_channel_id"),
    app_commands.Choice(name="Rules channel", value="rules_channel_id"),
    app_commands.Choice(name="Ban appeal form", value="google_form_link"),
]

EVENT_LOG_CHANNELS = {
    "message-logs": "message_log_channel_id",
    "voice-logs": "voice_log_channel_id",
    "member-logs": "member_log_channel_id",
    "channel-logs": "channel_log_channel_id",
    "role-logs": "role_log_channel_id",
    "server-logs": "server_log_channel_id",
}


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
        event_log_channel="Fallback channel for unconfigured event categories",
        message_log_channel="Channel for message edit and deletion logs",
        voice_log_channel="Channel for voice activity logs",
        member_log_channel="Channel for member activity logs",
        channel_log_channel="Channel for channel creation and change logs",
        role_log_channel="Channel for role creation and change logs",
        server_log_channel="Channel for invites, threads, emoji, and server changes",
        rules_channel="Channel linked from rule messages",
        appeal_form_url="Ban appeal form URL",
    )
    async def setup_server(
        self,
        interaction: discord.Interaction,
        mod_log_channel: discord.TextChannel | None = None,
        event_log_channel: discord.TextChannel | None = None,
        message_log_channel: discord.TextChannel | None = None,
        voice_log_channel: discord.TextChannel | None = None,
        member_log_channel: discord.TextChannel | None = None,
        channel_log_channel: discord.TextChannel | None = None,
        role_log_channel: discord.TextChannel | None = None,
        server_log_channel: discord.TextChannel | None = None,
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
                (
                    "event_log_channel_id",
                    str(event_log_channel.id),
                    "General event fallback channel",
                )
            )
        category_channels = [
            ("message_log_channel_id", message_log_channel, "Message log channel"),
            ("voice_log_channel_id", voice_log_channel, "Voice log channel"),
            ("member_log_channel_id", member_log_channel, "Member log channel"),
            ("channel_log_channel_id", channel_log_channel, "Channel log channel"),
            ("role_log_channel_id", role_log_channel, "Role log channel"),
            ("server_log_channel_id", server_log_channel, "Server log channel"),
        ]
        for setting, channel, label in category_channels:
            if channel:
                changes.append((setting, str(channel.id), label))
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
            color=SIGNATURE_COLOR,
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
            description=(
                "Server overrides take priority over `.env` fallback values. "
                "Environment fallbacks only apply to the configured fallback server."
            ),
            color=SIGNATURE_COLOR,
        )
        embed.add_field(
            name="Moderation Log Channel",
            value=_channel_value(guild, get_mod_log_channel_id(guild.id)),
            inline=False,
        )
        embed.add_field(
            name="General Event Fallback",
            value=_channel_value(guild, get_event_log_channel_id(guild.id)),
            inline=False,
        )
        for category, label in [
            ("message", "Message Logs"),
            ("voice", "Voice Logs"),
            ("member", "Member Logs"),
            ("channel", "Channel Logs"),
            ("role", "Role Logs"),
            ("server", "Server Logs"),
        ]:
            embed.add_field(
                name=label,
                value=_channel_value(
                    guild,
                    get_event_category_channel_id(guild.id, category),
                ),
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
        name="createeventlogs",
        description="Create and configure separate event log channels.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def create_event_logs(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        category = discord.utils.get(guild.categories, name="Vanity Event Logs")

        try:
            if category is None:
                bot_member = guild.me
                if bot_member is None:
                    await interaction.followup.send(
                        "I could not resolve my server permissions. Please try again.",
                        ephemeral=True,
                    )
                    return
                overwrites = {
                    guild.default_role: discord.PermissionOverwrite(view_channel=False),
                    bot_member: discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=True,
                        read_message_history=True,
                        embed_links=True,
                    ),
                }
                category = await guild.create_category(
                    "Vanity Event Logs",
                    overwrites=overwrites,
                    reason=f"Event logs configured by {interaction.user}",
                )

            settings: dict[str, str] = {}
            channels: list[discord.TextChannel] = []
            for channel_name, setting in EVENT_LOG_CHANNELS.items():
                channel = discord.utils.get(category.text_channels, name=channel_name)
                if channel is None:
                    channel = await guild.create_text_channel(
                        channel_name,
                        category=category,
                        reason=f"Event logs configured by {interaction.user}",
                    )
                channels.append(channel)
                settings[setting] = str(channel.id)

            await set_server_settings(
                self.db,
                guild.id,
                settings,
                interaction.user.id,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "I need Manage Channels permission to create the event log category.",
                ephemeral=True,
            )
            return
        except Exception:
            await self.db.rollback()
            await load_server_settings(self.db)
            await interaction.followup.send(
                "Something went wrong while creating the event log channels.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            "Event log channels created and configured:\n"
            + "\n".join(channel.mention for channel in channels),
            ephemeral=True,
        )

    @app_commands.command(
        name="resetsetup",
        description="Remove a server-specific setting override.",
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
