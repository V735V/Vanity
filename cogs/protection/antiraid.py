from __future__ import annotations

import asyncio
import logging
from collections import defaultdict, deque
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.antiraid import (
    AntiRaidConfig,
    delete_slowmode_snapshot,
    get_slowmode_snapshots,
    load_configs,
    save_config,
    save_slowmode_snapshot,
    set_active,
)
from utils.cases import create_case
from utils.colors import DANGER_COLOR, SIGNATURE_COLOR, SUCCESS_COLOR
from utils.db import delete_temp_ban, log_mod_action
from utils.server_settings import get_mod_log_channel_id

log = logging.getLogger(__name__)

ACTION_CHOICES = [
    app_commands.Choice(name="Alert only", value="alert"),
    app_commands.Choice(name="Timeout suspicious accounts", value="timeout"),
    app_commands.Choice(name="Kick suspicious accounts", value="kick"),
    app_commands.Choice(name="Ban suspicious accounts", value="ban"),
]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc)


class AntiRaid(commands.Cog):
    """Detect join bursts and protect the server from raids."""

    antiraid_group = app_commands.Group(
        name="antiraid",
        description="Configure and manage anti-raid protection.",
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.configs: dict[int, AntiRaidConfig] = {}
        self.joins: dict[int, deque[tuple[datetime, discord.Member]]] = defaultdict(
            deque
        )
        self.activation_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    @property
    def db(self):
        return self.bot.db

    async def cog_load(self) -> None:
        self.configs = await load_configs(self.db)
        self.release_expired_raids.start()

    async def cog_unload(self) -> None:
        self.release_expired_raids.cancel()

    def _config(self, guild_id: int) -> AntiRaidConfig:
        return self.configs.get(guild_id, AntiRaidConfig(guild_id=guild_id))

    def _is_suspicious(self, member: discord.Member, config: AntiRaidConfig) -> bool:
        if member == member.guild.owner or member.guild_permissions.administrator:
            return False
        if config.account_age_hours == 0:
            return True
        return _utcnow() - member.created_at < timedelta(hours=config.account_age_hours)

    def _alert_channel(
        self,
        guild: discord.Guild,
        config: AntiRaidConfig,
    ) -> discord.TextChannel | None:
        channel_id = config.alert_channel_id or get_mod_log_channel_id(guild.id)
        channel = guild.get_channel(channel_id) if channel_id else None
        return channel if isinstance(channel, discord.TextChannel) else None

    async def _send_alert(
        self,
        guild: discord.Guild,
        config: AntiRaidConfig,
        *,
        title: str,
        description: str,
        color: discord.Color,
        fields: list[tuple[str, str]] | None = None,
    ) -> None:
        channel = self._alert_channel(guild, config)
        if channel is None:
            return
        embed = discord.Embed(
            title=title,
            description=description,
            color=color,
            timestamp=discord.utils.utcnow(),
        )
        if fields:
            for name, value in fields:
                embed.add_field(name=name, value=value, inline=False)
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not send anti-raid alert in guild %s: %s", guild.id, exc)

    async def _apply_slowmode(
        self,
        guild: discord.Guild,
        config: AntiRaidConfig,
    ) -> tuple[int, int]:
        if config.slowmode_seconds <= 0:
            return 0, 0
        changed = 0
        failed = 0
        for channel in guild.text_channels:
            if channel.slowmode_delay >= config.slowmode_seconds:
                continue
            try:
                await save_slowmode_snapshot(
                    self.db,
                    guild.id,
                    channel.id,
                    channel.slowmode_delay,
                )
                await channel.edit(
                    slowmode_delay=config.slowmode_seconds,
                    reason="Vanity anti-raid protection activated",
                )
                changed += 1
            except (discord.Forbidden, discord.HTTPException):
                failed += 1
        await self.db.commit()
        return changed, failed

    async def _restore_slowmode(self, guild: discord.Guild) -> tuple[int, int]:
        restored = 0
        failed = 0
        for channel_id, original_delay in await get_slowmode_snapshots(
            self.db, guild.id
        ):
            channel = guild.get_channel(channel_id)
            if not isinstance(channel, discord.TextChannel):
                await delete_slowmode_snapshot(self.db, guild.id, channel_id)
                continue
            try:
                await channel.edit(
                    slowmode_delay=original_delay,
                    reason="Vanity anti-raid protection released",
                )
                restored += 1
                await delete_slowmode_snapshot(self.db, guild.id, channel_id)
            except (discord.Forbidden, discord.HTTPException):
                failed += 1
        await self.db.commit()
        return restored, failed

    async def _apply_action(
        self,
        member: discord.Member,
        config: AntiRaidConfig,
        evidence: str,
    ) -> int | None:
        if config.action == "alert" or not self._is_suspicious(member, config):
            return None

        reason = (
            "Anti-raid protection: account joined during an active join raid"
            if config.account_age_hours == 0
            else (
                "Anti-raid protection: account age is below "
                f"{config.account_age_hours} hour(s) during an active join raid"
            )
        )
        expires_at: datetime | None = None
        try:
            if config.action == "timeout":
                expires_at = _utcnow() + timedelta(minutes=config.timeout_minutes)
                await member.timeout(expires_at, reason=reason)
            elif config.action == "kick":
                await member.kick(reason=reason)
            elif config.action == "ban":
                await member.ban(reason=reason, delete_message_days=0)
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning(
                "Anti-raid action %s failed for member %s in guild %s: %s",
                config.action,
                member.id,
                member.guild.id,
                exc,
            )
            return None

        action = f"Anti-Raid {config.action.title()}"
        try:
            if config.action == "ban":
                await delete_temp_ban(self.db, member.guild.id, member.id)
            await log_mod_action(
                self.db,
                str(member.id),
                str(member.guild.id),
                action,
                reason,
                str(self.bot.user.id),
            )
            return await create_case(
                self.db,
                guild_id=member.guild.id,
                user_id=member.id,
                action=action,
                reason=reason,
                moderator_id=self.bot.user.id,
                evidence=evidence,
                expires_at=expires_at.isoformat() if expires_at else None,
                appeal_status="eligible" if config.action == "ban" else "not_applicable",
            )
        except Exception:
            log.exception(
                "Anti-raid action succeeded but case creation failed for member %s",
                member.id,
            )
            return None

    async def _activate(
        self,
        guild: discord.Guild,
        config: AntiRaidConfig,
        recent_members: list[discord.Member],
    ) -> None:
        if config.active:
            return
        triggered_at = _utcnow().isoformat()
        config = await set_active(
            self.db,
            config,
            True,
            self.bot.user.id,
            triggered_at,
        )
        self.configs[guild.id] = config

        changed, failed = await self._apply_slowmode(guild, config)
        evidence = (
            f"Detected {len(recent_members)} joins within "
            f"{config.join_window_seconds} seconds. Triggered at {triggered_at}."
        )
        case_numbers: list[int] = []
        affected = 0
        unique_members = {member.id: member for member in recent_members}
        for member in unique_members.values():
            case_number = await self._apply_action(member, config, evidence)
            if case_number is not None:
                affected += 1
                case_numbers.append(case_number)

        case_text = (
            ", ".join(f"`#{number}`" for number in case_numbers[:15])
            if case_numbers
            else "*None*"
        )
        await self._send_alert(
            guild,
            config,
            title="Anti-Raid Protection Activated",
            description=(
                f"Detected **{len(recent_members)} joins** within "
                f"**{config.join_window_seconds} seconds**."
            ),
            color=DANGER_COLOR,
            fields=[
                ("Configured Action", config.action.title()),
                ("Suspicious Accounts Actioned", str(affected)),
                ("Slow Mode Channels Updated", f"{changed} updated, {failed} failed"),
                ("Cases Created", case_text),
                (
                    "Automatic Release",
                    f"In {config.raid_duration_minutes} minute(s), unless released early.",
                ),
            ],
        )

    async def _release(
        self,
        guild: discord.Guild,
        config: AntiRaidConfig,
        actor_id: int,
        reason: str,
    ) -> tuple[int, int]:
        restored, failed = await self._restore_slowmode(guild)
        updated = await set_active(self.db, config, False, actor_id, None)
        self.configs[guild.id] = updated
        self.joins.pop(guild.id, None)
        await self._send_alert(
            guild,
            updated,
            title="Anti-Raid Protection Released",
            description=reason,
            color=SUCCESS_COLOR,
            fields=[("Slow Mode Restored", f"{restored} restored, {failed} failed")],
        )
        return restored, failed

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        config = self._config(member.guild.id)
        if not config.enabled:
            return

        if config.active:
            evidence = (
                "Member joined while anti-raid protection was active. "
                f"Account created {member.created_at.isoformat()}."
            )
            case_number = await self._apply_action(member, config, evidence)
            if case_number is not None:
                await self._send_alert(
                    member.guild,
                    config,
                    title="Anti-Raid Action Applied",
                    description=f"Actioned {member.mention} during active raid mode.",
                    color=DANGER_COLOR,
                    fields=[("Case", f"`#{case_number}`")],
                )
            return

        now = _utcnow()
        recent = self.joins[member.guild.id]
        recent.append((now, member))
        cutoff = now - timedelta(seconds=config.join_window_seconds)
        while recent and recent[0][0] < cutoff:
            recent.popleft()
        if len(recent) >= config.join_threshold:
            async with self.activation_locks[member.guild.id]:
                config = self._config(member.guild.id)
                if not config.active:
                    await self._activate(
                        member.guild,
                        config,
                        [recent_member for _, recent_member in recent],
                    )

    @tasks.loop(seconds=60)
    async def release_expired_raids(self) -> None:
        now = _utcnow()
        for guild_id, config in list(self.configs.items()):
            triggered_at = _parse_time(config.triggered_at)
            if not config.active or triggered_at is None:
                continue
            if now < triggered_at + timedelta(minutes=config.raid_duration_minutes):
                continue
            guild = self.bot.get_guild(guild_id)
            if guild is not None:
                await self._release(
                    guild,
                    config,
                    self.bot.user.id,
                    "The configured anti-raid protection period expired.",
                )

    @release_expired_raids.before_loop
    async def before_release_expired_raids(self) -> None:
        await self.bot.wait_until_ready()

    @antiraid_group.command(
        name="configure",
        description="Configure anti-raid join detection and automatic protection.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        enabled="Enable or disable join-raid detection",
        join_threshold="Joins needed to trigger protection",
        join_window_seconds="Time window used to count joins",
        account_age_hours="Minimum account age; use 0 to action all raid joins",
        action="Action for suspicious accounts",
        timeout_minutes="Timeout duration when timeout is selected",
        slowmode_seconds="Slow mode applied during raid mode; use 0 to disable",
        raid_duration_minutes="Minutes before raid mode automatically releases",
        alert_channel="Channel for anti-raid alerts; defaults to moderation logs",
        use_mod_log_channel="Clear the custom alert channel and use moderation logs",
    )
    @app_commands.choices(action=ACTION_CHOICES)
    async def configure(
        self,
        interaction: discord.Interaction,
        enabled: bool | None = None,
        join_threshold: app_commands.Range[int, 3, 50] | None = None,
        join_window_seconds: app_commands.Range[int, 5, 300] | None = None,
        account_age_hours: app_commands.Range[int, 0, 8760] | None = None,
        action: app_commands.Choice[str] | None = None,
        timeout_minutes: app_commands.Range[int, 1, 40320] | None = None,
        slowmode_seconds: app_commands.Range[int, 0, 21600] | None = None,
        raid_duration_minutes: app_commands.Range[int, 1, 1440] | None = None,
        alert_channel: discord.TextChannel | None = None,
        use_mod_log_channel: bool = False,
    ) -> None:
        config = self._config(interaction.guild_id)
        changes = {
            "enabled": enabled,
            "join_threshold": join_threshold,
            "join_window_seconds": join_window_seconds,
            "account_age_hours": account_age_hours,
            "action": action.value if action else None,
            "timeout_minutes": timeout_minutes,
            "slowmode_seconds": slowmode_seconds,
            "raid_duration_minutes": raid_duration_minutes,
        }
        if alert_channel is not None and use_mod_log_channel:
            await interaction.response.send_message(
                "Choose either an alert channel or the moderation log fallback.",
                ephemeral=True,
            )
            return
        if enabled is False:
            await interaction.response.send_message(
                "Use `/antiraid disable` to disable protection and safely restore "
                "any active slow mode.",
                ephemeral=True,
            )
            return
        if alert_channel is not None:
            changes["alert_channel_id"] = alert_channel.id
        elif use_mod_log_channel:
            changes["alert_channel_id"] = None
        updates = {key: value for key, value in changes.items() if value is not None}
        if use_mod_log_channel:
            updates["alert_channel_id"] = None
        if not updates and not use_mod_log_channel:
            await interaction.response.send_message(
                "Choose at least one anti-raid setting to update.",
                ephemeral=True,
            )
            return

        config = replace(config, **updates)
        await save_config(self.db, config, interaction.user.id)
        self.configs[interaction.guild_id] = config
        await interaction.response.send_message(
            "Anti-raid configuration updated. Use `/antiraid status` to review it.",
            ephemeral=True,
        )

    @antiraid_group.command(name="status", description="Show anti-raid configuration.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def status(self, interaction: discord.Interaction) -> None:
        config = self._config(interaction.guild_id)
        channel = self._alert_channel(interaction.guild, config)
        embed = discord.Embed(
            title="Anti-Raid Protection",
            color=DANGER_COLOR if config.active else SIGNATURE_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Detection", value="Enabled" if config.enabled else "Disabled")
        embed.add_field(name="Raid Mode", value="Active" if config.active else "Inactive")
        embed.add_field(name="Action", value=config.action.title())
        embed.add_field(
            name="Join Trigger",
            value=(
                f"{config.join_threshold} joins within "
                f"{config.join_window_seconds} seconds"
            ),
            inline=False,
        )
        embed.add_field(
            name="Minimum Account Age",
            value=f"{config.account_age_hours} hour(s)",
        )
        embed.add_field(name="Timeout", value=f"{config.timeout_minutes} minute(s)")
        embed.add_field(name="Slow Mode", value=f"{config.slowmode_seconds} second(s)")
        embed.add_field(
            name="Automatic Release",
            value=f"{config.raid_duration_minutes} minute(s)",
        )
        embed.add_field(
            name="Alert Channel",
            value=channel.mention if channel else "*Not configured*",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @antiraid_group.command(
        name="release",
        description="Release active raid mode and restore channel slow mode.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def release(self, interaction: discord.Interaction) -> None:
        config = self._config(interaction.guild_id)
        snapshots = await get_slowmode_snapshots(self.db, interaction.guild_id)
        if not config.active and not snapshots:
            await interaction.response.send_message(
                "Anti-raid protection is not currently active.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        restored, failed = await self._release(
            interaction.guild,
            config,
            interaction.user.id,
            f"Released manually by {interaction.user.mention}.",
        )
        await interaction.followup.send(
            f"Anti-raid protection released. Restored {restored} channel(s); "
            f"{failed} failed.",
            ephemeral=True,
        )

    @antiraid_group.command(
        name="disable",
        description="Disable anti-raid detection and release active protection.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def disable(self, interaction: discord.Interaction) -> None:
        config = self._config(interaction.guild_id)
        await interaction.response.defer(ephemeral=True)
        if config.active or await get_slowmode_snapshots(self.db, interaction.guild_id):
            await self._release(
                interaction.guild,
                config,
                interaction.user.id,
                f"Disabled by {interaction.user.mention}.",
            )
            config = self._config(interaction.guild_id)
        config = replace(config, enabled=False)
        await save_config(self.db, config, interaction.user.id)
        self.configs[interaction.guild_id] = config
        await interaction.followup.send(
            "Anti-raid detection disabled.",
            ephemeral=True,
        )

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Administrator permission to manage anti-raid protection."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AntiRaid(bot))
