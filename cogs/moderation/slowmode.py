from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from . import shared


def _format_delay(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} second(s)"
    minutes, remainder = divmod(seconds, 60)
    if minutes < 60:
        suffix = f" {remainder} second(s)" if remainder else ""
        return f"{minutes} minute(s){suffix}"
    hours, minutes = divmod(minutes, 60)
    suffix = f" {minutes} minute(s)" if minutes else ""
    return f"{hours} hour(s){suffix}"


class Slowmode(commands.Cog):
    """Commands for managing channel slow mode."""

    slowmode_group = app_commands.Group(
        name="slowmode",
        description="Manage channel slow mode.",
        default_permissions=discord.Permissions(manage_channels=True),
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _send_log(
        self,
        interaction: discord.Interaction,
        title: str,
        channel: discord.TextChannel,
        delay: int,
        reason: str,
    ) -> None:
        embed = discord.Embed(
            title=title,
            color=shared.COLOUR_HIST,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Channel", value=channel.mention, inline=False)
        embed.add_field(name="Slow Mode", value=_format_delay(delay), inline=False)
        embed.add_field(name="Moderator", value=interaction.user.mention, inline=False)
        embed.add_field(name="Reason", value=reason, inline=False)
        await shared.send_log(self.bot, embed, interaction.guild_id)

    async def _set_slowmode(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        delay: int,
        reason: str,
        title: str,
        response: str,
    ) -> None:
        try:
            await channel.edit(
                slowmode_delay=delay,
                reason=f"{title} by {interaction.user}: {reason}",
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "I need Manage Channels permission to update that channel.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as exc:
            await interaction.response.send_message(
                f"Slow mode update failed: {exc}",
                ephemeral=True,
            )
            return

        await self._send_log(interaction, title, channel, delay, reason)
        await interaction.response.send_message(response, ephemeral=True)

    @slowmode_group.command(name="enable", description="Enable slow mode in a channel.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.describe(
        channel="The text channel to update",
        seconds="Slow mode delay in seconds, from 1 to 21600",
        reason="Why slow mode is being enabled",
    )
    async def enable(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        seconds: app_commands.Range[int, 1, 21600],
        reason: str,
    ) -> None:
        await self._set_slowmode(
            interaction,
            channel,
            seconds,
            reason,
            "Slow Mode Enabled",
            f"Slow mode enabled in {channel.mention} for **{_format_delay(seconds)}**.",
        )

    @slowmode_group.command(name="edit", description="Edit slow mode in a channel.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.describe(
        channel="The text channel to update",
        seconds="New slow mode delay in seconds, from 1 to 21600",
        reason="Why slow mode is being changed",
    )
    async def edit(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        seconds: app_commands.Range[int, 1, 21600],
        reason: str,
    ) -> None:
        if channel.slowmode_delay <= 0:
            await interaction.response.send_message(
                f"{channel.mention} does not currently have slow mode enabled.",
                ephemeral=True,
            )
            return
        await self._set_slowmode(
            interaction,
            channel,
            seconds,
            reason,
            "Slow Mode Edited",
            f"Slow mode in {channel.mention} changed to **{_format_delay(seconds)}**.",
        )

    @slowmode_group.command(name="disable", description="Disable slow mode in a channel.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.describe(
        channel="The text channel to update",
        reason="Why slow mode is being disabled",
    )
    async def disable(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        reason: str,
    ) -> None:
        if channel.slowmode_delay <= 0:
            await interaction.response.send_message(
                f"{channel.mention} does not currently have slow mode enabled.",
                ephemeral=True,
            )
            return
        await self._set_slowmode(
            interaction,
            channel,
            0,
            reason,
            "Slow Mode Disabled",
            f"Slow mode disabled in {channel.mention}.",
        )

    @slowmode_group.command(name="list", description="List channels with slow mode.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_channels=True)
    async def list_slowmode(self, interaction: discord.Interaction) -> None:
        channels = [
            channel
            for channel in interaction.guild.text_channels
            if channel.slowmode_delay > 0
        ]
        if not channels:
            await interaction.response.send_message(
                "No text channels currently have slow mode enabled.",
                ephemeral=True,
            )
            return

        lines = [
            f"{channel.mention}: {_format_delay(channel.slowmode_delay)}"
            for channel in channels
        ]
        embed = discord.Embed(
            title="Active Slow Mode Channels",
            description="\n".join(lines[:25]),
            color=shared.COLOUR_HIST,
            timestamp=discord.utils.utcnow(),
        )
        if len(lines) > 25:
            embed.set_footer(text=f"Showing 25 of {len(lines)} channel(s)")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Manage Channels permission to manage slow mode."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Slowmode(bot))
