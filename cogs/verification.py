from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import SIGNATURE_COLOR, SUCCESS_COLOR
from utils.server_settings import get_mod_log_channel_id
from utils.verification import (
    VerificationConfig,
    load_configs,
    record_verification,
    save_config,
    set_panel_message,
)

log = logging.getLogger(__name__)

VERIFY_BUTTON_CUSTOM_ID = "vanity:verification:verify"
DANGEROUS_ROLE_PERMISSIONS = {
    "administrator",
    "manage_guild",
    "manage_roles",
    "manage_channels",
    "manage_webhooks",
    "manage_messages",
    "manage_nicknames",
    "manage_threads",
    "manage_events",
    "manage_emojis_and_stickers",
    "ban_members",
    "kick_members",
    "moderate_members",
    "mute_members",
    "deafen_members",
    "move_members",
    "mention_everyone",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _panel_embed(config: VerificationConfig) -> discord.Embed:
    embed = discord.Embed(
        title="Server Verification",
        description=(
            "Click the button below to verify your account and receive access "
            "to the server."
        ),
        color=SIGNATURE_COLOR,
    )
    if config.minimum_account_age_hours:
        embed.add_field(
            name="Account Age Requirement",
            value=f"Your Discord account must be at least "
            f"{config.minimum_account_age_hours} hour(s) old.",
            inline=False,
        )
    embed.set_footer(text="Verification is automatic after the account-age check.")
    return embed


class VerificationView(discord.ui.View):
    """Persistent verification button shared by every configured server."""

    def __init__(self, cog: Verification) -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="Verify",
        style=discord.ButtonStyle.primary,
        custom_id=VERIFY_BUTTON_CUSTOM_ID,
    )
    async def verify(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self.cog.verify_member(interaction)


class Verification(commands.Cog):
    """Button-based member verification with optional account-age checks."""

    verification_group = app_commands.Group(
        name="verification",
        description="Configure and manage member verification.",
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.configs: dict[int, VerificationConfig] = {}
        self.view = VerificationView(self)

    @property
    def db(self):
        return self.bot.db

    async def cog_load(self) -> None:
        self.configs = await load_configs(self.db)
        self.bot.add_view(self.view)

    def _config(self, guild_id: int) -> VerificationConfig | None:
        return self.configs.get(guild_id)

    def _validate_role(
        self,
        guild: discord.Guild,
        role: discord.Role,
    ) -> str | None:
        bot_member = guild.me
        if role.is_default():
            return "The default @everyone role cannot be used for verification."
        if role.managed:
            return "Managed integration roles cannot be assigned by the bot."
        dangerous = [
            permission.replace("_", " ").title()
            for permission in DANGEROUS_ROLE_PERMISSIONS
            if getattr(role.permissions, permission, False)
        ]
        if dangerous:
            return (
                "The verification role has unsafe permissions: "
                + ", ".join(sorted(dangerous))
                + "."
            )
        if bot_member is None or not bot_member.guild_permissions.manage_roles:
            return "I need Manage Roles permission to assign the verification role."
        if role >= bot_member.top_role:
            return "Move my highest role above the verification role."
        return None

    async def _send_log(
        self,
        guild: discord.Guild,
        member: discord.Member,
        role: discord.Role,
    ) -> None:
        channel = guild.get_channel(get_mod_log_channel_id(guild.id))
        if not isinstance(channel, discord.TextChannel):
            return
        embed = discord.Embed(
            title="Member Verified",
            color=SUCCESS_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Member", value=f"{member.mention} (`{member.id}`)")
        embed.add_field(name="Role", value=role.mention)
        embed.add_field(
            name="Account Created",
            value=discord.utils.format_dt(member.created_at, style="F"),
            inline=False,
        )
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not send verification log in guild %s: %s", guild.id, exc)

    async def verify_member(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "Verification can only be used inside a server.",
                ephemeral=True,
            )
            return

        config = self._config(interaction.guild_id)
        if config is None or not config.enabled:
            await interaction.response.send_message(
                "Verification is not currently enabled in this server.",
                ephemeral=True,
            )
            return

        role = interaction.guild.get_role(config.role_id)
        if role is None:
            await interaction.response.send_message(
                "The configured verification role no longer exists. "
                "Please contact a server administrator.",
                ephemeral=True,
            )
            return
        role_error = self._validate_role(interaction.guild, role)
        if role_error:
            await interaction.response.send_message(
                f"Verification cannot be completed: {role_error}",
                ephemeral=True,
            )
            return
        if role in interaction.user.roles:
            await interaction.response.send_message(
                "You are already verified.",
                ephemeral=True,
            )
            return

        eligible_at = interaction.user.created_at + timedelta(
            hours=config.minimum_account_age_hours
        )
        if _utcnow() < eligible_at:
            await interaction.response.send_message(
                "Your Discord account is too new to verify. You can verify "
                f"{discord.utils.format_dt(eligible_at, style='R')}.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        try:
            await interaction.user.add_roles(
                role,
                reason="Member completed Vanity button verification",
            )
            await record_verification(
                self.db,
                interaction.guild_id,
                interaction.user.id,
                role.id,
                interaction.user.created_at.isoformat(),
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "I could not assign the verification role. "
                "Please contact a server administrator.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            await interaction.followup.send(
                "Discord could not complete verification. Please try again.",
                ephemeral=True,
            )
            return
        except Exception:
            await self.db.rollback()
            log.exception(
                "Failed to store verification for member %s in guild %s",
                interaction.user.id,
                interaction.guild_id,
            )
            await interaction.followup.send(
                "The role was assigned, but the verification record could not be saved. "
                "Please contact a server administrator.",
                ephemeral=True,
            )
            return

        await self._send_log(interaction.guild, interaction.user, role)
        await interaction.followup.send(
            f"You are verified and now have the {role.mention} role.",
            ephemeral=True,
        )

    async def _delete_old_panel(
        self,
        guild: discord.Guild,
        config: VerificationConfig | None,
    ) -> None:
        if config is None or config.panel_message_id is None:
            return
        channel = guild.get_channel(config.channel_id)
        if not isinstance(channel, discord.TextChannel):
            return
        try:
            old_panel = await channel.fetch_message(config.panel_message_id)
            await old_panel.delete()
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

    async def _send_panel(
        self,
        channel: discord.TextChannel,
        config: VerificationConfig,
        updated_by: int,
    ) -> VerificationConfig:
        message = await channel.send(
            embed=_panel_embed(config),
            view=self.view,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        try:
            return await set_panel_message(self.db, config, message.id, updated_by)
        except Exception:
            await self.db.rollback()
            try:
                await message.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            raise

    @verification_group.command(
        name="setup",
        description="Configure verification and send the verification panel.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        channel="Channel where the verification panel will be sent",
        role="Role assigned after successful verification",
        minimum_account_age_hours="Required Discord account age; use 0 to disable",
    )
    async def setup_verification(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        role: discord.Role,
        minimum_account_age_hours: app_commands.Range[int, 0, 8760] = 0,
    ) -> None:
        role_error = self._validate_role(interaction.guild, role)
        if role_error:
            await interaction.response.send_message(role_error, ephemeral=True)
            return
        permissions = channel.permissions_for(interaction.guild.me)
        if not (
            permissions.view_channel
            and permissions.send_messages
            and permissions.embed_links
        ):
            await interaction.response.send_message(
                "I need View Channel, Send Messages, and Embed Links permissions "
                "in the verification channel.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        previous = self._config(interaction.guild_id)
        config = VerificationConfig(
            guild_id=interaction.guild_id,
            enabled=True,
            channel_id=channel.id,
            role_id=role.id,
            panel_message_id=None,
            minimum_account_age_hours=minimum_account_age_hours,
        )
        try:
            config = await self._send_panel(channel, config, interaction.user.id)
        except (discord.Forbidden, discord.HTTPException):
            await interaction.followup.send(
                "I could not send the verification panel in that channel.",
                ephemeral=True,
            )
            return
        except Exception:
            await self.db.rollback()
            log.exception("Failed to configure verification in guild %s", interaction.guild_id)
            await interaction.followup.send(
                "Something went wrong while saving the verification setup.",
                ephemeral=True,
            )
            return

        self.configs[interaction.guild_id] = config
        await self._delete_old_panel(interaction.guild, previous)
        await interaction.followup.send(
            f"Verification enabled in {channel.mention}. Successful members will "
            f"receive {role.mention}.",
            ephemeral=True,
        )

    @verification_group.command(
        name="panel",
        description="Send a fresh verification panel using the saved configuration.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def send_panel(self, interaction: discord.Interaction) -> None:
        config = self._config(interaction.guild_id)
        if config is None or not config.enabled:
            await interaction.response.send_message(
                "Verification is not configured. Use `/verification setup`.",
                ephemeral=True,
            )
            return
        channel = interaction.guild.get_channel(config.channel_id)
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "The configured verification channel no longer exists. "
                "Use `/verification setup`.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        previous = config
        try:
            config = await self._send_panel(channel, config, interaction.user.id)
        except (discord.Forbidden, discord.HTTPException):
            await interaction.followup.send(
                "I could not send a panel in the configured verification channel.",
                ephemeral=True,
            )
            return
        except Exception:
            await self.db.rollback()
            log.exception("Failed to send verification panel in guild %s", interaction.guild_id)
            await interaction.followup.send(
                "Something went wrong while saving the new verification panel.",
                ephemeral=True,
            )
            return

        self.configs[interaction.guild_id] = config
        await self._delete_old_panel(interaction.guild, previous)
        await interaction.followup.send(
            f"A fresh verification panel was sent in {channel.mention}.",
            ephemeral=True,
        )

    @verification_group.command(
        name="status",
        description="Show the current verification configuration.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def status(self, interaction: discord.Interaction) -> None:
        config = self._config(interaction.guild_id)
        if config is None:
            await interaction.response.send_message(
                "Verification is not configured.",
                ephemeral=True,
            )
            return
        embed = discord.Embed(
            title="Verification Configuration",
            color=SIGNATURE_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Enabled", value="Yes" if config.enabled else "No")
        embed.add_field(name="Channel", value=f"<#{config.channel_id}>")
        embed.add_field(name="Verified Role", value=f"<@&{config.role_id}>")
        embed.add_field(
            name="Minimum Account Age",
            value=f"{config.minimum_account_age_hours} hour(s)",
        )
        panel = (
            f"https://discord.com/channels/{config.guild_id}/{config.channel_id}/"
            f"{config.panel_message_id}"
            if config.panel_message_id
            else "*No saved panel*"
        )
        embed.add_field(name="Panel", value=panel, inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @verification_group.command(
        name="disable",
        description="Disable verification and remove the saved panel button.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def disable(self, interaction: discord.Interaction) -> None:
        config = self._config(interaction.guild_id)
        if config is None or not config.enabled:
            await interaction.response.send_message(
                "Verification is not currently enabled.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        channel = interaction.guild.get_channel(config.channel_id)
        config = replace(config, enabled=False)
        try:
            await save_config(self.db, config, interaction.user.id)
        except Exception:
            await self.db.rollback()
            await interaction.followup.send(
                "Something went wrong while disabling verification.",
                ephemeral=True,
            )
            return
        self.configs[interaction.guild_id] = config
        if isinstance(channel, discord.TextChannel) and config.panel_message_id:
            try:
                panel = await channel.fetch_message(config.panel_message_id)
                await panel.edit(view=None)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass
        await interaction.followup.send(
            "Verification disabled. Existing verified roles were not removed.",
            ephemeral=True,
        )

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Administrator permission to manage verification."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Verification(bot))
