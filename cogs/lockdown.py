from __future__ import annotations

import logging

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import DANGER_COLOR, SIGNATURE_COLOR, SUCCESS_COLOR
from utils.server_settings import get_mod_log_channel_id

log = logging.getLogger(__name__)

DEFAULT_PROTECTED_ROLES = {"Moderator", "Admin"}


async def lock_text_channel(
    channel: discord.TextChannel,
    locked: bool,
    unaffected_role: discord.Role | None,
    guild: discord.Guild,
) -> None:
    overwrite_everyone = channel.overwrites_for(guild.default_role)
    overwrite_everyone.send_messages = not locked
    await channel.set_permissions(guild.default_role, overwrite=overwrite_everyone)

    if unaffected_role:
        overwrite_role = channel.overwrites_for(unaffected_role)
        overwrite_role.send_messages = True
        await channel.set_permissions(unaffected_role, overwrite=overwrite_role)
    else:
        for role in guild.roles:
            if role.name in DEFAULT_PROTECTED_ROLES:
                overwrite_role = channel.overwrites_for(role)
                overwrite_role.send_messages = True
                await channel.set_permissions(role, overwrite=overwrite_role)


async def lock_voice_channel(
    channel: discord.VoiceChannel,
    locked: bool,
    unaffected_role: discord.Role | None,
    guild: discord.Guild,
) -> None:
    overwrite_everyone = channel.overwrites_for(guild.default_role)
    overwrite_everyone.connect = not locked
    await channel.set_permissions(guild.default_role, overwrite=overwrite_everyone)

    if unaffected_role:
        overwrite_role = channel.overwrites_for(unaffected_role)
        overwrite_role.connect = True
        await channel.set_permissions(unaffected_role, overwrite=overwrite_role)
    else:
        for role in guild.roles:
            if role.name in DEFAULT_PROTECTED_ROLES:
                overwrite_role = channel.overwrites_for(role)
                overwrite_role.connect = True
                await channel.set_permissions(role, overwrite=overwrite_role)


async def lock_channel(
    channel: discord.abc.GuildChannel,
    locked: bool,
    unaffected_role: discord.Role | None,
    guild: discord.Guild,
) -> None:
    if isinstance(channel, discord.VoiceChannel):
        await lock_voice_channel(channel, locked, unaffected_role, guild)
    elif isinstance(channel, discord.TextChannel):
        await lock_text_channel(channel, locked, unaffected_role, guild)


async def send_mod_log(
    bot: commands.Bot,
    action: str,
    moderator: discord.Member,
    target: str,
    unaffected_role: discord.Role | None,
    custom_message: str | None,
) -> None:
    log_channel = moderator.guild.get_channel(
        get_mod_log_channel_id(moderator.guild.id)
    )
    if not log_channel:
        return

    color = SUCCESS_COLOR if "Unlocked" in action else DANGER_COLOR
    embed = discord.Embed(
        title=action,
        color=color,
    )
    embed.add_field(name="Moderator", value=moderator.mention, inline=True)
    embed.add_field(name="Target", value=target, inline=True)
    if unaffected_role:
        embed.add_field(name="Unaffected Role", value=unaffected_role.mention, inline=True)
    if custom_message:
        embed.add_field(name="Message", value=custom_message, inline=False)

    await log_channel.send(embed=embed)


async def send_channel_message(
    channel: discord.abc.GuildChannel,
    message: str,
) -> None:
    embed = discord.Embed(
        description=message,
        color=SIGNATURE_COLOR,
    )
    try:
        await channel.send(embed=embed)
    except discord.HTTPException as e:
        log.warning("Could not send message to channel %s: %s", channel.name, e)


class Lockdown(commands.Cog):
    def __init__(self, bot: commands.Bot, db: aiosqlite.Connection) -> None:
        self.bot = bot
        self.db = db

    @app_commands.command(
        name="lockdown",
        description="Lock a specific text or voice channel.",
    )
    @app_commands.describe(
        channel="The channel to lock (text or voice)",
        unaffected_role="Role that can still use the channel during lockdown",
        message="Optional message to send in the channel",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def lockdown(
        self,
        interaction: discord.Interaction,
        channel: discord.abc.GuildChannel,
        unaffected_role: discord.Role = None,
        message: str = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)

        await lock_channel(
            channel,
            locked=True,
            unaffected_role=unaffected_role,
            guild=interaction.guild,
        )

        if message:
            await send_channel_message(channel, message)

        await send_mod_log(
            bot=self.bot,
            action="Channel Locked",
            moderator=interaction.user,
            target=channel.mention,
            unaffected_role=unaffected_role,
            custom_message=message,
        )

        await interaction.followup.send(f"{channel.mention} has been locked.", ephemeral=True)

    @app_commands.command(
        name="lockdownall",
        description="Lock all text and voice channels in the server.",
    )
    @app_commands.describe(
        unaffected_role="Role that can still use channels during lockdown",
        message="Optional message to send in all locked channels",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def lockdownall(
        self,
        interaction: discord.Interaction,
        unaffected_role: discord.Role = None,
        message: str = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)

        for channel in interaction.guild.channels:
            try:
                await lock_channel(
                    channel,
                    locked=True,
                    unaffected_role=unaffected_role,
                    guild=interaction.guild,
                )
                if message:
                    await send_channel_message(channel, message)
            except Exception as e:
                log.warning("Could not lock channel %s: %s", channel.name, e)

        await send_mod_log(
            bot=self.bot,
            action="Server Lockdown",
            moderator=interaction.user,
            target="All Channels",
            unaffected_role=unaffected_role,
            custom_message=message,
        )

        await interaction.followup.send("All channels have been locked.", ephemeral=True)

    @app_commands.command(
        name="unlockdown",
        description="Unlock a specific text or voice channel.",
    )
    @app_commands.describe(
        channel="The channel to unlock (text or voice)",
        unaffected_role="Role to keep unaffected",
        message="Optional message to send in the channel",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def unlockdown(
        self,
        interaction: discord.Interaction,
        channel: discord.abc.GuildChannel,
        unaffected_role: discord.Role = None,
        message: str = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)

        await lock_channel(
            channel,
            locked=False,
            unaffected_role=unaffected_role,
            guild=interaction.guild,
        )

        if message:
            await send_channel_message(channel, message)

        await send_mod_log(
            bot=self.bot,
            action="Channel Unlocked",
            moderator=interaction.user,
            target=channel.mention,
            unaffected_role=unaffected_role,
            custom_message=message,
        )

        await interaction.followup.send(f"{channel.mention} has been unlocked.", ephemeral=True)

    @app_commands.command(
        name="unlockdownall",
        description="Unlock all text and voice channels in the server.",
    )
    @app_commands.describe(
        unaffected_role="Role to keep unaffected",
        message="Optional message to send in all unlocked channels",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def unlockdownall(
        self,
        interaction: discord.Interaction,
        unaffected_role: discord.Role = None,
        message: str = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)

        for channel in interaction.guild.channels:
            try:
                await lock_channel(
                    channel,
                    locked=False,
                    unaffected_role=unaffected_role,
                    guild=interaction.guild,
                )
                if message:
                    await send_channel_message(channel, message)
            except Exception as e:
                log.warning("Could not unlock channel %s: %s", channel.name, e)

        await send_mod_log(
            bot=self.bot,
            action="Server Unlocked",
            moderator=interaction.user,
            target="All Channels",
            unaffected_role=unaffected_role,
            custom_message=message,
        )

        await interaction.followup.send("All channels have been unlocked.", ephemeral=True)

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Administrator permission to manage lockdown."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    db = bot.db
    await bot.add_cog(Lockdown(bot, db))
