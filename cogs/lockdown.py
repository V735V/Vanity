from __future__ import annotations

import asyncio
import logging
from collections import defaultdict

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import DANGER_COLOR, SIGNATURE_COLOR, SUCCESS_COLOR
from utils.lockdown import (
    delete_channel_snapshots,
    delete_permission_snapshot,
    get_permission_snapshots,
    save_permission_snapshot,
)
from utils.server_settings import get_mod_log_channel_id

log = logging.getLogger(__name__)

DEFAULT_PROTECTED_ROLES = {"Moderator", "Admin"}


def _lock_permission(channel: discord.abc.GuildChannel) -> str | None:
    """Return the permission a lockdown controls, or None if unsupported."""
    if isinstance(channel, discord.VoiceChannel):
        return "connect"
    if isinstance(channel, discord.TextChannel):
        return "send_messages"
    return None


async def _set_role_permission(
    channel: discord.abc.GuildChannel,
    role: discord.Role,
    permission: str,
    value: bool | None,
) -> None:
    # Always send the edit: the cached overwrite can lag behind a recent change,
    # so a matching cached value does not prove that Discord already has it.
    overwrite = channel.overwrites_for(role)
    setattr(overwrite, permission, value)
    if not overwrite.is_empty():
        await channel.set_permissions(role, overwrite=overwrite)
        return
    try:
        await channel.set_permissions(role, overwrite=None)
    except discord.NotFound:
        pass  # The overwrite is already gone, which is the state we want.


async def lock_channel(
    db: aiosqlite.Connection,
    channel: discord.abc.GuildChannel,
    unaffected_role: discord.Role | None,
    guild: discord.Guild,
) -> bool:
    """Lock a channel, saving the original permissions first.

    Returns False if the channel type does not support lockdown.
    """
    permission = _lock_permission(channel)
    if permission is None:
        return False

    allowed_roles = (
        [unaffected_role]
        if unaffected_role
        else [role for role in guild.roles if role.name in DEFAULT_PROTECTED_ROLES]
    )
    changes = [(role, True) for role in allowed_roles]
    changes.append((guild.default_role, False))

    for role, value in changes:
        original = getattr(channel.overwrites_for(role), permission)
        created = await save_permission_snapshot(
            db, guild.id, channel.id, role.id, permission, original
        )
        try:
            await _set_role_permission(channel, role, permission, value)
        except discord.HTTPException:
            if created:
                await delete_permission_snapshot(
                    db, guild.id, channel.id, role.id, permission
                )
            raise
    return True


async def unlock_channel(
    db: aiosqlite.Connection,
    channel: discord.abc.GuildChannel,
    unaffected_role: discord.Role | None,
    guild: discord.Guild,
) -> bool:
    """Restore the permissions saved by lock_channel.

    Returns False if there is no saved lockdown for the channel. A snapshot is
    deleted only after its permission is restored, so a failed unlock can be
    retried.
    """
    snapshots = await get_permission_snapshots(db, guild.id, channel.id)
    for role_id, permission, original in snapshots:
        role = guild.get_role(role_id)
        if role is not None and role != unaffected_role:
            await _set_role_permission(channel, role, permission, original)
        await delete_permission_snapshot(db, guild.id, channel.id, role_id, permission)
    return bool(snapshots)


def is_blocked_for_everyone(
    channel: discord.abc.GuildChannel,
    guild: discord.Guild,
) -> bool:
    permission = _lock_permission(channel)
    return (
        permission is not None
        and getattr(channel.overwrites_for(guild.default_role), permission) is False
    )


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

    try:
        await log_channel.send(embed=embed)
    except discord.HTTPException as exc:
        log.warning("Failed to send lockdown log: %s", exc)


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
        # Stops a lock and an unlock in the same server from overlapping.
        self.guild_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        await delete_channel_snapshots(self.db, channel.guild.id, channel.id)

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

        try:
            async with self.guild_locks[interaction.guild_id]:
                locked = await lock_channel(
                    self.db, channel, unaffected_role, interaction.guild
                )
        except discord.HTTPException as exc:
            log.warning("Could not lock channel %s: %s", channel.id, exc)
            await interaction.followup.send(
                f"I could not fully lock {channel.mention}. Check my Manage Roles "
                "permission in that channel, then try again.",
                ephemeral=True,
            )
            return
        if not locked:
            await interaction.followup.send(
                "Only text and voice channels can be locked.", ephemeral=True
            )
            return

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

        locked = 0
        failed = 0
        async with self.guild_locks[interaction.guild_id]:
            for channel in interaction.guild.channels:
                try:
                    if not await lock_channel(
                        self.db, channel, unaffected_role, interaction.guild
                    ):
                        continue
                except Exception as exc:
                    failed += 1
                    log.warning("Could not lock channel %s: %s", channel.id, exc)
                    continue
                locked += 1
                if message:
                    await send_channel_message(channel, message)

        result = f"Locked {locked} channel(s)."
        if failed:
            result += f" {failed} failed; check my Manage Roles permission there."

        await send_mod_log(
            bot=self.bot,
            action="Server Lockdown",
            moderator=interaction.user,
            target="All Channels",
            unaffected_role=unaffected_role,
            custom_message=message,
        )

        await interaction.followup.send(result, ephemeral=True)

    @app_commands.command(
        name="unlockdown",
        description="Unlock a specific text or voice channel.",
    )
    @app_commands.describe(
        channel="The channel to unlock (text or voice)",
        unaffected_role="Role that keeps the access it was given during lockdown",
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

        note = ""
        try:
            async with self.guild_locks[interaction.guild_id]:
                unlocked = await unlock_channel(
                    self.db, channel, unaffected_role, interaction.guild
                )
                if not unlocked and is_blocked_for_everyone(channel, interaction.guild):
                    # Locked by hand or by a version without snapshots. The admin
                    # named this channel, so clear the block without granting access.
                    await _set_role_permission(
                        channel,
                        interaction.guild.default_role,
                        _lock_permission(channel),
                        None,
                    )
                    unlocked = True
                    note = (
                        " No saved permissions were found, so I only removed the "
                        "block for everyone."
                    )
        except discord.HTTPException as exc:
            log.warning("Could not unlock channel %s: %s", channel.id, exc)
            await interaction.followup.send(
                f"I could not fully unlock {channel.mention}. Check my Manage Roles "
                "permission in that channel, then try again.",
                ephemeral=True,
            )
            return
        if not unlocked:
            await interaction.followup.send(
                f"{channel.mention} is not locked.", ephemeral=True
            )
            return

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

        await interaction.followup.send(
            f"{channel.mention} has been unlocked.{note}", ephemeral=True
        )

    @app_commands.command(
        name="unlockdownall",
        description="Unlock all text and voice channels in the server.",
    )
    @app_commands.describe(
        unaffected_role="Role that keeps the access it was given during lockdown",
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

        unlocked = 0
        failed = 0
        still_blocked = 0
        async with self.guild_locks[interaction.guild_id]:
            for channel in interaction.guild.channels:
                try:
                    if not await unlock_channel(
                        self.db, channel, unaffected_role, interaction.guild
                    ):
                        if is_blocked_for_everyone(channel, interaction.guild):
                            still_blocked += 1
                        continue
                except Exception as exc:
                    failed += 1
                    log.warning("Could not unlock channel %s: %s", channel.id, exc)
                    continue
                unlocked += 1
                if message:
                    await send_channel_message(channel, message)

        result = f"Unlocked {unlocked} channel(s) and restored their permissions."
        if failed:
            result += f" {failed} failed; run this again after checking my permissions."
        if still_blocked:
            result += (
                f" Left {still_blocked} read-only channel(s) alone because Vanity has "
                "no saved lockdown for them. Use `/unlockdown` to open one."
            )

        await send_mod_log(
            bot=self.bot,
            action="Server Unlocked",
            moderator=interaction.user,
            target="All Channels",
            unaffected_role=unaffected_role,
            custom_message=message,
        )

        await interaction.followup.send(result, ephemeral=True)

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
