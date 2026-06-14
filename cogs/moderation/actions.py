import logging
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

from . import shared
from . import views

log = logging.getLogger(__name__)

# Mute duration choices
MUTE_DURATION_CHOICES = [
    app_commands.Choice(name="60 seconds", value=60),
    app_commands.Choice(name="5 minutes",  value=300),
    app_commands.Choice(name="10 minutes", value=600),
    app_commands.Choice(name="30 minutes", value=1_800),
    app_commands.Choice(name="1 hour",     value=3_600),
    app_commands.Choice(name="6 hours",    value=21_600),
    app_commands.Choice(name="12 hours",   value=43_200),
    app_commands.Choice(name="1 day",      value=86_400),
    app_commands.Choice(name="1 week",     value=604_800),
]


class ModerationActions(commands.Cog):
    """Commands for taking moderation actions on members."""
    
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    async def _perm_error(self, interaction: discord.Interaction, action: str) -> None:
        await interaction.response.send_message(
            f"You don't have permission to {action}!", ephemeral=True
        )

    async def _guard(self, interaction: discord.Interaction, member: discord.Member) -> bool:
        err = shared.hierarchy_error(interaction, member)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return False
        return True

    @app_commands.command(name="warn", description="Warn a member")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.cooldown(1, 5)
    @app_commands.describe(
        member="The member to warn",
        reason="The reason for the warning",
        evidence="Optional evidence or context for the case",
    )
    async def warn(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str,
        evidence: str | None = None,
    ) -> None:
        if not await self._guard(interaction, member):
            return
        
        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        existing = await shared.get_warning_count(self.db, uid, gid)
        
        if existing >= shared.WARN_ACTION_LIMIT:
            view = views.WarningActionView(member, reason, self.db, evidence)
            await interaction.response.send_message(
                f"{member.mention} already has **{existing}** warning(s). "
                "What action would you like to take?",
                view=view,
                ephemeral=True,
            )
            view.message = await interaction.original_response()
            return
        
        total = await shared.insert_warning(self.db, uid, gid, reason, mod_id)
        case_number = await shared.create_mod_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=member.id,
            action="Warning",
            reason=reason,
            moderator_id=interaction.user.id,
            evidence=evidence,
        )
        await shared.send_dm(member, shared.dm_embed(
            "You Have Been Warned", shared.COLOUR_WARN,
            interaction.guild.name, reason,
            "Please follow the server rules to avoid further action.",
            None
        ))
        await shared.send_log(
            self.bot,
            shared.log_embed(
                "Warning Issued",
                shared.COLOUR_WARN,
                member,
                reason,
                interaction.user,
                [("Total Warnings", str(total))],
                case_number,
            ),
            interaction.guild_id,
        )
        await interaction.response.send_message(
            f"{member.mention} has been warned. Case `#{case_number}` created. "
            f"Total warnings: **{total}**",
            ephemeral=True,
        )

    @warn.error
    async def warn_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "warn members")
        elif isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(
                f"Slow down! You can use this command again in {error.retry_after:.0f} seconds.",
                ephemeral=True
            )

    @app_commands.command(name="kick", description="Kick a member from the server")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.cooldown(1, 5)
    @app_commands.describe(
        member="The member to kick",
        reason="The reason for the kick",
        evidence="Optional evidence or context for the case",
    )
    async def kick(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str,
        evidence: str | None = None,
    ) -> None:
        if not await self._guard(interaction, member):
            return
        
        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        total = await shared.get_warning_count(self.db, uid, gid)

        await shared.send_dm(member, shared.dm_embed(
            "You Have Been Kicked", shared.COLOUR_KICK,
            interaction.guild.name, reason,
            "You may rejoin the server but please follow the rules.",
            None
        ))
        
        try:
            await member.kick(reason=reason)
        except discord.Forbidden:
            await interaction.response.send_message(
                "I don't have permission to kick that member.", ephemeral=True
            )
            return
        
        await shared.log_mod_action(self.db, uid, gid, "Kick", reason, mod_id)
        case_number = await shared.create_mod_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=member.id,
            action="Kick",
            reason=reason,
            moderator_id=interaction.user.id,
            evidence=evidence,
        )
        await shared.send_log(
            self.bot,
            shared.log_embed(
                "Member Kicked",
                shared.COLOUR_KICK,
                member,
                reason,
                interaction.user,
                [("Total Warnings", str(total))],
                case_number,
            ),
            interaction.guild_id,
        )
        await interaction.response.send_message(
            f"{member.mention} has been kicked. Case `#{case_number}` created.",
            ephemeral=True,
        )

    @kick.error
    async def kick_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "kick members")
        elif isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(
                f"Slow down! You can use this command again in {error.retry_after:.0f} seconds.",
                ephemeral=True
            )

    @app_commands.command(name="ban", description="Ban a member from the server")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.cooldown(1, 5)
    @app_commands.describe(
        member="The member to ban",
        reason="The reason for the ban",
        evidence="Optional evidence or context for the case",
    )
    async def ban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str,
        evidence: str | None = None,
    ) -> None:
        if not await self._guard(interaction, member):
            return
        
        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        total = await shared.get_warning_count(self.db, uid, gid)

        await shared.send_dm(member, shared.dm_embed(
            "You Have Been Banned", shared.COLOUR_BAN,
            interaction.guild.name, reason,
            "If you think this was a mistake, submit an appeal.",
            None
        ), view=views.appeal_view(interaction.guild_id))
        
        try:
            await member.ban(reason=reason)
        except discord.Forbidden:
            await interaction.response.send_message(
                "I don't have permission to ban that member.", ephemeral=True
            )
            return
        except discord.HTTPException as exc:
            if exc.code == 40007:
                await interaction.response.send_message(
                    f"{member.mention} is already banned.", ephemeral=True
                )
            else:
                await interaction.response.send_message(
                    f"Failed to ban member: {exc}", ephemeral=True
                )
            return
        
        await shared.log_mod_action(self.db, uid, gid, "Ban", reason, mod_id)
        case_number = await shared.create_mod_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=member.id,
            action="Ban",
            reason=reason,
            moderator_id=interaction.user.id,
            evidence=evidence,
            appeal_status="eligible",
        )
        await shared.send_log(
            self.bot,
            shared.log_embed(
                "Member Banned",
                shared.COLOUR_BAN,
                member,
                reason,
                interaction.user,
                [("Total Warnings", str(total))],
                case_number,
            ),
            interaction.guild_id,
        )
        await interaction.response.send_message(
            f"{member.mention} has been banned. Case `#{case_number}` created.",
            ephemeral=True,
        )

    @ban.error
    async def ban_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "ban members")
        elif isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(
                f"Slow down! You can use this command again in {error.retry_after:.0f} seconds.",
                ephemeral=True
            )

    @app_commands.command(name="unban", description="Unban a user by their Discord ID")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.describe(
        user_id="The numeric Discord user ID of the banned user",
        reason="The reason for the unban",
    )
    async def unban(
        self, interaction: discord.Interaction, user_id: str, reason: str
    ) -> None:
        try:
            uid_int = int(user_id)
        except ValueError:
            await interaction.response.send_message(
                "Invalid user ID — must be a numeric Discord snowflake.", ephemeral=True
            )
            return
        
        try:
            user = await self.bot.fetch_user(uid_int)
            await interaction.guild.unban(user, reason=reason)
        except discord.NotFound:
            await interaction.response.send_message(
                "That user is not currently banned or does not exist.", ephemeral=True
            )
            return
        except discord.Forbidden:
            await interaction.response.send_message(
                "I don't have permission to unban members.", ephemeral=True
            )
            return
        
        await shared.send_dm(user, shared.dm_embed(
            "You Have Been Unbanned", shared.COLOUR_UNBAN,
            interaction.guild.name, reason,
            "You may rejoin the server using a new invite link."
        ))
        
        await shared.log_mod_action(
            self.db, user_id, str(interaction.guild_id), "Unban", reason, str(interaction.user.id)
        )
        
        log_embed = discord.Embed(
            title="Member Unbanned", color=shared.COLOUR_UNBAN, timestamp=discord.utils.utcnow()
        )
        log_embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
        log_embed.add_field(name="Reason", value=reason, inline=False)
        log_embed.add_field(name="Moderator", value=interaction.user.mention, inline=False)
        await shared.send_log(self.bot, log_embed, interaction.guild_id)
        await interaction.response.send_message(
            f"**{user}** has been unbanned.", ephemeral=True
        )

    @unban.error
    async def unban_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "unban members")

    @app_commands.command(name="mute", description="Timeout (mute) a member for a set duration")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.cooldown(1, 5)
    @app_commands.describe(
        member="The member to mute",
        duration="How long to mute them",
        reason="The reason for the mute",
        evidence="Optional evidence or context for the case",
    )
    @app_commands.choices(duration=MUTE_DURATION_CHOICES)
    async def mute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        duration: app_commands.Choice[int],
        reason: str,
        evidence: str | None = None,
    ) -> None:
        if not await self._guard(interaction, member):
            return
        
        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        
        expires_at = discord.utils.utcnow() + timedelta(seconds=duration.value)
        try:
            await member.timeout(expires_at, reason=reason)
        except discord.Forbidden:
            await interaction.response.send_message(
                "I don't have permission to timeout that member.", ephemeral=True
            )
            return
        except discord.HTTPException as exc:
            await interaction.response.send_message(
                f"Failed to timeout member: {exc}", ephemeral=True
            )
            return
        
        await shared.send_dm(member, shared.dm_embed(
            "You Have Been Muted", shared.COLOUR_MUTE,
            interaction.guild.name, reason,
            "Please follow the server rules to avoid further action.",
            [("Duration", duration.name)],
        ))
        await shared.log_mod_action(self.db, uid, gid, f"Mute ({duration.name})", reason, mod_id)
        case_number = await shared.create_mod_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=member.id,
            action=f"Mute ({duration.name})",
            reason=reason,
            moderator_id=interaction.user.id,
            evidence=evidence,
            expires_at=expires_at.isoformat(),
        )
        await shared.send_log(
            self.bot,
            shared.log_embed(
                "Member Muted",
                shared.COLOUR_MUTE,
                member,
                reason,
                interaction.user,
                [("Duration", duration.name)],
                case_number,
            ),
            interaction.guild_id,
        )
        await interaction.response.send_message(
            f"{member.mention} has been muted for **{duration.name}**. "
            f"Case `#{case_number}` created. Reason: {reason}",
            ephemeral=True,
        )

    @mute.error
    async def mute_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "mute members")
        elif isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(
                f"Slow down! You can use this command again in {error.retry_after:.0f} seconds.",
                ephemeral=True
            )

    @app_commands.command(name="unmute", description="Remove a timeout (unmute) from a member early")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.checks.cooldown(1, 5)
    @app_commands.describe(
        member="The member to unmute",
        reason="The reason for the early unmute",
    )
    async def unmute(
        self, interaction: discord.Interaction, member: discord.Member, reason: str
    ) -> None:
        if not await self._guard(interaction, member):
            return
        
        if not member.is_timed_out():
            await interaction.response.send_message(
                f"{member.mention} is not currently muted.", ephemeral=True
            )
            return
        
        try:
            await member.timeout(None, reason=reason)
        except discord.Forbidden:
            await interaction.response.send_message(
                "I don't have permission to remove that member's timeout.", ephemeral=True
            )
            return
        
        await shared.send_dm(member, shared.dm_embed(
            "Your Mute Has Been Removed", shared.COLOUR_UNMUTE,
            interaction.guild.name, reason,
            "Please continue to follow the server rules."
        ))
        
        await shared.log_mod_action(
            self.db, str(member.id), str(interaction.guild_id), "Unmute", reason, str(interaction.user.id)
        )
        await shared.send_log(
            self.bot,
            shared.log_embed(
                "Member Unmuted",
                shared.COLOUR_UNMUTE,
                member,
                reason,
                interaction.user,
            ),
            interaction.guild_id,
        )
        await interaction.response.send_message(
            f"{member.mention}'s mute has been removed.", ephemeral=True
        )

    @unmute.error
    async def unmute_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "unmute members")
        elif isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(
                f"Slow down! You can use this command again in {error.retry_after:.0f} seconds.",
                ephemeral=True
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModerationActions(bot))
