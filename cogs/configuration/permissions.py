from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import DANGER_COLOR, SIGNATURE_COLOR
from utils.server_settings import get_server_settings


SERVER_PERMISSION_CHECKS = [
    ("View Channels", "view_channel"),
    ("Send Messages", "send_messages"),
    ("Embed Links", "embed_links"),
    ("Read Message History", "read_message_history"),
    ("Manage Messages", "manage_messages"),
    ("Moderate Members", "moderate_members"),
    ("Kick Members", "kick_members"),
    ("Ban Members", "ban_members"),
    ("Manage Channels", "manage_channels"),
    ("Manage Roles", "manage_roles"),
    ("View Audit Log", "view_audit_log"),
]

CHANNEL_PERMISSION_CHECKS = [
    ("View Channel", "view_channel"),
    ("Send Messages", "send_messages"),
    ("Embed Links", "embed_links"),
    ("Read Message History", "read_message_history"),
]

CHANNEL_SETTINGS = [
    ("mod_log_channel_id", "Moderation Log"),
    ("event_log_channel_id", "General Event Log"),
    ("message_log_channel_id", "Message Logs"),
    ("voice_log_channel_id", "Voice Logs"),
    ("member_log_channel_id", "Member Logs"),
    ("channel_log_channel_id", "Channel Logs"),
    ("role_log_channel_id", "Role Logs"),
    ("server_log_channel_id", "Server Logs"),
    ("rules_channel_id", "Rules Channel"),
]


def _split_permissions(
    permissions: discord.Permissions,
    checks: list[tuple[str, str]],
) -> tuple[list[str], list[str]]:
    available: list[str] = []
    missing: list[str] = []
    for label, attribute in checks:
        target = available if getattr(permissions, attribute, False) else missing
        target.append(label)
    return available, missing


def _join_field_lines(lines: list[str], limit: int = 1024) -> str:
    value = ""
    for index, line in enumerate(lines):
        candidate = f"{value}\n{line}" if value else line
        if len(candidate) > limit - 30:
            remaining = len(lines) - index
            return f"{value}\n... and {remaining} more" if value else line[:limit]
        value = candidate
    return value or "None"


def _configured_channel_lines(
    guild: discord.Guild,
    bot_member: discord.Member,
) -> tuple[list[str], bool]:
    settings = get_server_settings(guild.id)
    lines: list[str] = []
    has_issues = False

    for setting, label in CHANNEL_SETTINGS:
        raw_channel_id = settings.get(setting)
        if not raw_channel_id:
            continue
        try:
            channel_id = int(raw_channel_id)
        except ValueError:
            lines.append(f"{label}: invalid channel ID `{raw_channel_id}`")
            has_issues = True
            continue

        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            lines.append(f"{label}: channel `<#{channel_id}>` was not found")
            has_issues = True
            continue

        _, missing = _split_permissions(
            channel.permissions_for(bot_member),
            CHANNEL_PERMISSION_CHECKS,
        )
        if missing:
            lines.append(f"{label}: {channel.mention} | missing {', '.join(missing)}")
            has_issues = True
        else:
            lines.append(f"{label}: {channel.mention} | ready")

    return lines or ["No configured server channels to check yet."], has_issues


class PermissionCheck(commands.Cog):
    """Check the bot permissions needed by configured features."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="permissioncheck",
        description="Check my permissions for this server and configured channels.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def permission_check(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "This command can only be used inside a server.",
                ephemeral=True,
            )
            return

        bot_member = guild.me
        if bot_member is None:
            await interaction.response.send_message(
                "I could not resolve my server member record. Please try again.",
                ephemeral=True,
            )
            return

        available, missing = _split_permissions(
            bot_member.guild_permissions,
            SERVER_PERMISSION_CHECKS,
        )
        channel_lines, has_channel_issues = _configured_channel_lines(guild, bot_member)
        color = DANGER_COLOR if missing or has_channel_issues else SIGNATURE_COLOR

        embed = discord.Embed(
            title="Bot Permission Check",
            description="Checks server permissions and configured log or rule channels.",
            color=color,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(
            name="Missing Server Permissions",
            value=_join_field_lines(missing),
            inline=False,
        )
        embed.add_field(
            name="Available Server Permissions",
            value=_join_field_lines(available),
            inline=False,
        )
        embed.add_field(
            name="Configured Channels",
            value=_join_field_lines(channel_lines),
            inline=False,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Administrator permission to check bot permissions."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(PermissionCheck(bot))
