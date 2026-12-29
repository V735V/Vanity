import logging
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.db import delete_temp_ban
from utils.interactions import report_unexpected_error

from . import shared, views

log = logging.getLogger(__name__)

MUTE_DURATION_CHOICES = [
    app_commands.Choice(name="60 seconds", value=60),
    app_commands.Choice(name="5 minutes", value=300),
    app_commands.Choice(name="10 minutes", value=600),
    app_commands.Choice(name="30 minutes", value=1_800),
    app_commands.Choice(name="1 hour", value=3_600),
    app_commands.Choice(name="6 hours", value=21_600),
    app_commands.Choice(name="12 hours", value=43_200),
    app_commands.Choice(name="1 day", value=86_400),
    app_commands.Choice(name="1 week", value=604_800),
]

TEMPBAN_DURATION_CHOICES = [
    app_commands.Choice(name="1 hour", value=3_600),
    app_commands.Choice(name="6 hours", value=21_600),
    app_commands.Choice(name="12 hours", value=43_200),
    app_commands.Choice(name="1 day", value=86_400),
    app_commands.Choice(name="3 days", value=259_200),
    app_commands.Choice(name="7 days", value=604_800),
    app_commands.Choice(name="30 days", value=2_592_000),
]


class ModerationActions(commands.Cog):
    """Commands for taking moderation actions on members."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.expire_temp_bans.start()

    def cog_unload(self) -> None:
        self.expire_temp_bans.cancel()

    @property
    def db(self):
        return self.bot.db

    async def _reply(
        self,
        interaction: discord.Interaction,
        *args,
        **kwargs,
    ) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(*args, **kwargs)
        else:
            await interaction.response.send_message(*args, **kwargs)

    async def _perm_error(self, interaction: discord.Interaction, action: str) -> None:
        await self._reply(interaction, f"You don't have permission to {action}!", ephemeral=True)

    async def _guard(self, interaction: discord.Interaction, member: discord.Member) -> bool:
        err = shared.hierarchy_error(interaction, member)
        if err:
            await self._reply(interaction, err, ephemeral=True)
            return False
        return True

    async def _handle_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
        action: str,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, action)
        elif isinstance(error, app_commands.CommandOnCooldown):
            await self._reply(
                interaction,
                "Slow down! You can use this command again in "
                f"{error.retry_after:.0f} seconds.",
                ephemeral=True,
            )
        else:
            await report_unexpected_error(interaction, error, action)

    async def _save_temp_ban(
        self,
        *,
        guild_id: int,
        user_id: int,
        case_number: int,
        reason: str,
        moderator_id: int,
        expires_at: str,
    ) -> None:
        await self.db.execute(
            """
            INSERT INTO temp_bans (
                guild_id, user_id, case_number, reason, moderator_id, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                case_number = excluded.case_number,
                reason = excluded.reason,
                moderator_id = excluded.moderator_id,
                expires_at = excluded.expires_at
            """,
            (
                str(guild_id),
                str(user_id),
                case_number,
                reason,
                str(moderator_id),
                expires_at,
            ),
        )
        await self.db.commit()

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        """Cancel the timer when a ban is lifted by hand, including outside the bot."""
        await delete_temp_ban(self.db, guild.id, user.id)

    @tasks.loop(minutes=1)
    async def expire_temp_bans(self) -> None:
        now = discord.utils.utcnow().isoformat()
        async with self.db.execute(
            """
            SELECT guild_id, user_id, case_number, reason, expires_at
            FROM temp_bans
            WHERE expires_at <= ?
            ORDER BY expires_at ASC
            """,
            (now,),
        ) as cursor:
            rows = await cursor.fetchall()

        for guild_id, user_id, case_number, reason, expires_at in rows:
            guild = self.bot.get_guild(int(guild_id))
            if guild is None:
                continue

            should_clear = False
            try:
                user = await self.bot.fetch_user(int(user_id))
                await guild.unban(
                    user,
                    reason=f"Temporary ban expired. Case #{case_number}",
                )
                should_clear = True
            except discord.NotFound:
                should_clear = True
                user = f"<@{user_id}>"
            except discord.Forbidden:
                log.warning(
                    "Missing permission to expire temp ban for user %s in guild %s",
                    user_id,
                    guild_id,
                )
                continue
            except discord.HTTPException as exc:
                log.warning(
                    "Failed to expire temp ban for user %s in guild %s: %s",
                    user_id,
                    guild_id,
                    exc,
                )
                continue

            if should_clear:
                await delete_temp_ban(self.db, int(guild_id), int(user_id))
                await shared.log_mod_action(
                    self.db,
                    str(user_id),
                    str(guild_id),
                    "Tempban Expired",
                    reason,
                    str(self.bot.user.id if self.bot.user else 0),
                )
                embed = discord.Embed(
                    title="Temporary Ban Expired",
                    color=shared.COLOUR_UNBAN,
                    timestamp=discord.utils.utcnow(),
                )
                embed.add_field(name="User", value=f"{user} (`{user_id}`)", inline=False)
                embed.add_field(name="Case", value=f"`#{case_number}`", inline=False)
                embed.add_field(name="Expired", value=expires_at, inline=False)
                await shared.send_log(self.bot, embed, int(guild_id))

    @expire_temp_bans.before_loop
    async def before_expire_temp_bans(self) -> None:
        await self.bot.wait_until_ready()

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

        await interaction.response.defer(ephemeral=True)

        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        existing = await shared.get_warning_count(self.db, uid, gid)

        if existing >= shared.WARN_ACTION_LIMIT:
            view = views.WarningActionView(member, reason, self.db, evidence)
            await interaction.edit_original_response(
                content=(
                    f"{member.mention} already has **{existing}** warning(s). "
                    "What action would you like to take?"
                ),
                view=view,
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
        await shared.send_dm(
            member,
            shared.dm_embed(
                "You Have Been Warned",
                shared.COLOUR_WARN,
                interaction.guild.name,
                reason,
                "Please follow the server rules to avoid further action.",
                None,
            ),
        )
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
        await self._reply(
            interaction,
            f"{member.mention} has been warned. Case `#{case_number}` created. "
            f"Total warnings: **{total}**",
            ephemeral=True,
        )

    @warn.error
    async def warn_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        await self._handle_command_error(interaction, error, "warn members")

    @app_commands.command(name="kick", description="Kick a member from the server")
    @app_commands.default_permissions(kick_members=True)
    @app_commands.checks.has_permissions(kick_members=True)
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

        await interaction.response.defer(ephemeral=True)

        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        total = await shared.get_warning_count(self.db, uid, gid)

        await shared.send_dm(
            member,
            shared.dm_embed(
                "You Have Been Kicked",
                shared.COLOUR_KICK,
                interaction.guild.name,
                reason,
                "You may rejoin the server but please follow the rules.",
                None,
            ),
        )

        try:
            await member.kick(reason=reason)
        except discord.Forbidden:
            await self._reply(
                interaction,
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
        await self._reply(
            interaction,
            f"{member.mention} has been kicked. Case `#{case_number}` created.",
            ephemeral=True,
        )

    @kick.error
    async def kick_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        await self._handle_command_error(interaction, error, "kick members")

    @app_commands.command(name="ban", description="Ban a member from the server")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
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

        await interaction.response.defer(ephemeral=True)

        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        total = await shared.get_warning_count(self.db, uid, gid)

        await shared.send_dm(
            member,
            shared.dm_embed(
                "You Have Been Banned",
                shared.COLOUR_BAN,
                interaction.guild.name,
                reason,
                "If you think this was a mistake, submit an appeal.",
                None,
            ),
            view=views.appeal_view(interaction.guild_id),
        )

        try:
            await member.ban(reason=reason)
        except discord.Forbidden:
            await self._reply(
                interaction,
                "I don't have permission to ban that member.", ephemeral=True
            )
            return
        except discord.HTTPException as exc:
            if exc.code == 40007:
                await self._reply(
                    interaction,
                    f"{member.mention} is already banned.", ephemeral=True
                )
            else:
                await self._reply(
                    interaction,
                    f"Failed to ban member: {exc}", ephemeral=True
                )
            return

        await delete_temp_ban(self.db, interaction.guild_id, member.id)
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
        await self._reply(
            interaction,
            f"{member.mention} has been banned. Case `#{case_number}` created.",
            ephemeral=True,
        )

    @ban.error
    async def ban_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        await self._handle_command_error(interaction, error, "ban members")

    @app_commands.command(name="tempban", description="Temporarily ban a member")
    @app_commands.default_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.checks.cooldown(1, 5)
    @app_commands.describe(
        member="The member to temporarily ban",
        duration="How long the ban should last",
        reason="The reason for the temporary ban",
        evidence="Optional evidence or context for the case",
    )
    @app_commands.choices(duration=TEMPBAN_DURATION_CHOICES)
    async def tempban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        duration: app_commands.Choice[int],
        reason: str,
        evidence: str | None = None,
    ) -> None:
        if not await self._guard(interaction, member):
            return

        await interaction.response.defer(ephemeral=True)

        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        expires_at = discord.utils.utcnow() + timedelta(seconds=duration.value)
        expiry_text = discord.utils.format_dt(expires_at, style="R")

        await shared.send_dm(
            member,
            shared.dm_embed(
                "You Have Been Temporarily Banned",
                shared.COLOUR_BAN,
                interaction.guild.name,
                reason,
                "You may rejoin after the temporary ban expires.",
                [("Duration", duration.name), ("Expires", expiry_text)],
            ),
            view=views.appeal_view(interaction.guild_id),
        )

        try:
            await member.ban(reason=f"Temporary ban ({duration.name}): {reason}")
        except discord.Forbidden:
            await self._reply(
                interaction,
                "I don't have permission to ban that member.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as exc:
            if exc.code == 40007:
                await self._reply(
                    interaction,
                    f"{member.mention} is already banned.",
                    ephemeral=True,
                )
            else:
                await self._reply(
                    interaction,
                    f"Failed to temporarily ban member: {exc}",
                    ephemeral=True,
                )
            return

        await shared.log_mod_action(
            self.db,
            uid,
            gid,
            f"Tempban ({duration.name})",
            reason,
            mod_id,
        )
        case_number = await shared.create_mod_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=member.id,
            action=f"Tempban ({duration.name})",
            reason=reason,
            moderator_id=interaction.user.id,
            evidence=evidence,
            expires_at=expires_at.isoformat(),
            appeal_status="eligible",
        )
        await self._save_temp_ban(
            guild_id=interaction.guild_id,
            user_id=member.id,
            case_number=case_number,
            reason=reason,
            moderator_id=interaction.user.id,
            expires_at=expires_at.isoformat(),
        )
        await shared.send_log(
            self.bot,
            shared.log_embed(
                "Member Temporarily Banned",
                shared.COLOUR_BAN,
                member,
                reason,
                interaction.user,
                [("Duration", duration.name), ("Expires", expiry_text)],
                case_number,
            ),
            interaction.guild_id,
        )
        await self._reply(
            interaction,
            f"{member.mention} has been banned for **{duration.name}**. "
            f"Case `#{case_number}` created. Expires {expiry_text}.",
            ephemeral=True,
        )

    @tempban.error
    async def tempban_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        await self._handle_command_error(interaction, error, "temporarily ban members")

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
            await self._reply(
                interaction,
                "Invalid user ID. It must be a numeric Discord snowflake.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            user = await self.bot.fetch_user(uid_int)
            await interaction.guild.unban(user, reason=reason)
        except discord.NotFound:
            await self._reply(
                interaction,
                "That user is not currently banned or does not exist.", ephemeral=True
            )
            return
        except discord.Forbidden:
            await self._reply(
                interaction,
                "I don't have permission to unban members.", ephemeral=True
            )
            return

        await delete_temp_ban(self.db, interaction.guild_id, user.id)
        await shared.send_dm(
            user,
            shared.dm_embed(
                "You Have Been Unbanned",
                shared.COLOUR_UNBAN,
                interaction.guild.name,
                reason,
                "You may rejoin the server using a new invite link.",
            ),
        )

        await shared.log_mod_action(
            self.db,
            user_id,
            str(interaction.guild_id),
            "Unban",
            reason,
            str(interaction.user.id),
        )

        log_embed = discord.Embed(
            title="Member Unbanned",
            color=shared.COLOUR_UNBAN,
            timestamp=discord.utils.utcnow(),
        )
        log_embed.add_field(name="User", value=f"{user} ({user.id})", inline=False)
        log_embed.add_field(name="Reason", value=reason, inline=False)
        log_embed.add_field(name="Moderator", value=interaction.user.mention, inline=False)
        await shared.send_log(self.bot, log_embed, interaction.guild_id)
        await self._reply(interaction, f"**{user}** has been unbanned.", ephemeral=True)

    @unban.error
    async def unban_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        await self._handle_command_error(interaction, error, "unban members")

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

        await interaction.response.defer(ephemeral=True)

        uid, gid = str(member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)

        expires_at = discord.utils.utcnow() + timedelta(seconds=duration.value)
        try:
            await member.timeout(expires_at, reason=reason)
        except discord.Forbidden:
            await self._reply(
                interaction,
                "I don't have permission to timeout that member.", ephemeral=True
            )
            return
        except discord.HTTPException as exc:
            await self._reply(
                interaction,
                f"Failed to timeout member: {exc}", ephemeral=True
            )
            return

        await shared.send_dm(
            member,
            shared.dm_embed(
                "You Have Been Muted",
                shared.COLOUR_MUTE,
                interaction.guild.name,
                reason,
                "Please follow the server rules to avoid further action.",
                [("Duration", duration.name)],
            ),
        )
        await shared.log_mod_action(
            self.db,
            uid,
            gid,
            f"Mute ({duration.name})",
            reason,
            mod_id,
        )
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
        await self._reply(
            interaction,
            f"{member.mention} has been muted for **{duration.name}**. "
            f"Case `#{case_number}` created. Reason: {reason}",
            ephemeral=True,
        )

    @mute.error
    async def mute_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        await self._handle_command_error(interaction, error, "mute members")

    @app_commands.command(
        name="unmute", description="Remove a timeout (unmute) from a member early"
    )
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
            await self._reply(
                interaction,
                f"{member.mention} is not currently muted.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            await member.timeout(None, reason=reason)
        except discord.Forbidden:
            await self._reply(
                interaction,
                "I don't have permission to remove that member's timeout.", ephemeral=True
            )
            return

        await shared.send_dm(
            member,
            shared.dm_embed(
                "Your Mute Has Been Removed",
                shared.COLOUR_UNMUTE,
                interaction.guild.name,
                reason,
                "Please continue to follow the server rules.",
            ),
        )

        await shared.log_mod_action(
            self.db,
            str(member.id),
            str(interaction.guild_id),
            "Unmute",
            reason,
            str(interaction.user.id),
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
        await self._reply(
            interaction,
            f"{member.mention}'s mute has been removed.", ephemeral=True
        )

    @unmute.error
    async def unmute_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        await self._handle_command_error(interaction, error, "unmute members")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModerationActions(bot))
