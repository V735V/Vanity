import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils.interactions import report_unexpected_error

from . import shared

log = logging.getLogger(__name__)


class ModerationPurge(commands.Cog):
    """Commands for purging messages."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    async def _perm_error(self, interaction: discord.Interaction, action: str) -> None:
        await interaction.response.send_message(
            f"You don't have permission to {action}!", ephemeral=True
        )

    @app_commands.command(
        name="purge",
        description="Delete messages. Optionally filter by member, channel, or bots.",
    )
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.describe(
        amount="Number of messages to delete (1-100)",
        member="Only delete messages from this member",
        channel="Channel to purge messages from (defaults to current channel)",
        include_bots="Also delete messages from other bots (Vanity always cleans itself)",
    )
    async def purge(
        self,
        interaction: discord.Interaction,
        amount: int,
        member: discord.Member | None = None,
        channel: discord.TextChannel | None = None,
        include_bots: bool = False,
    ) -> None:
        if not 1 <= amount <= 100:
            await interaction.response.send_message(
                "Please provide a number between 1 and 100.", ephemeral=True
            )
            return

        target_channel = channel or interaction.channel

        await interaction.response.defer(ephemeral=True)

        def check(message: discord.Message) -> bool:
            if message.pinned:
                return False

            if member is not None and message.author != member:
                return False

            if message.author.bot:
                if message.author == interaction.client.user:
                    return True
                return include_bots

            return True

        try:
            deleted = await target_channel.purge(limit=amount, check=check)
        except discord.Forbidden:
            await interaction.followup.send(
                "I don't have permission to delete messages in that channel.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as exc:
            await interaction.followup.send(f"Purge failed: {exc}", ephemeral=True)
            return

        log_embed = discord.Embed(
            title="Messages Purged",
            color=shared.COLOUR_PURGE,
            timestamp=discord.utils.utcnow(),
        )
        log_embed.add_field(name="Channel", value=target_channel.mention, inline=False)
        log_embed.add_field(name="Moderator", value=interaction.user.mention, inline=False)
        log_embed.add_field(name="Messages Deleted", value=str(len(deleted)), inline=True)
        if member:
            log_embed.add_field(name="Filtered to", value=member.mention, inline=True)
        if include_bots:
            log_embed.add_field(name="Bots Included", value="Yes", inline=True)
        await shared.send_log(self.bot, log_embed, interaction.guild_id)

        target = f"from {member.mention} " if member else ""
        bot_note = " (including bot messages)" if include_bots else ""
        await interaction.followup.send(
            f"Deleted {len(deleted)} message(s) {target}in {target_channel.mention}{bot_note}.",
            ephemeral=True,
        )

    @purge.error
    async def purge_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "purge messages")
        else:
            await report_unexpected_error(interaction, error, "purge messages")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModerationPurge(bot))
