from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.interactions import report_unexpected_error

from . import shared

log = logging.getLogger(__name__)

TIME_RANGES = {
    "1 hour": timedelta(hours=1),
    "6 hours": timedelta(hours=6),
    "12 hours": timedelta(hours=12),
    "1 day": timedelta(days=1),
    "3 days": timedelta(days=3),
    "7 days": timedelta(days=7),
}


class TimeRangeChoice(app_commands.Transformer):
    async def transform(self, interaction: discord.Interaction, value: str) -> timedelta:
        return TIME_RANGES[value]

    async def autocomplete(self, interaction: discord.Interaction, current: str):
        return [
            app_commands.Choice(name=label, value=label)
            for label in TIME_RANGES
            if current.lower() in label.lower()
        ]


class ModerationPurgeSpam(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    @app_commands.command(
        name="purgespam",
        description=(
            "Delete messages from a member or bot across the server within a time range."
        ),
    )
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.describe(
        member="The member or bot to purge messages from",
        time_range="How far back to search for messages",
    )
    async def purgespam(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        time_range: app_commands.Transform[timedelta, TimeRangeChoice],
    ) -> None:
        await interaction.response.defer(ephemeral=True)

        after = datetime.now(timezone.utc) - time_range
        total_deleted = 0
        channels_affected = []

        for channel in interaction.guild.text_channels:
            try:

                def check(message: discord.Message) -> bool:
                    return message.author == member and not message.pinned

                deleted = await channel.purge(limit=None, check=check, after=after)
                if deleted:
                    total_deleted += len(deleted)
                    channels_affected.append(channel.mention)
            except discord.Forbidden:
                log.warning("No permission to purge channel %s", channel.name)
            except discord.HTTPException as exc:
                log.warning("Failed to purge channel %s: %s", channel.name, exc)

        log_embed = discord.Embed(
            title="Spam Purge",
            color=shared.COLOUR_PURGE,
            timestamp=discord.utils.utcnow(),
        )
        log_embed.add_field(
            name="Moderator",
            value=interaction.user.mention,
            inline=False,
        )
        log_embed.add_field(name="Member", value=member.mention, inline=False)
        log_embed.add_field(
            name="Messages Deleted",
            value=str(total_deleted),
            inline=True,
        )

        await shared.send_log(self.bot, log_embed, interaction.guild_id)

        await interaction.followup.send(
            f"Deleted {total_deleted} message(s) from {member.mention} across "
            f"{len(channels_affected)} channel(s).",
            ephemeral=True,
        )

    @purgespam.error
    async def purgespam_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message(
                "You don't have permission to purge messages!", ephemeral=True
            )
        else:
            await report_unexpected_error(interaction, error, "purge messages")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModerationPurgeSpam(bot))
