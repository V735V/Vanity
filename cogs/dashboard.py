from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import SIGNATURE_COLOR
from utils.event_filters import (
    EVENT_FILTER_KEYS,
    disabled_event_filters,
    load_event_filters,
    set_event_filter,
)
from utils.server_settings import (
    get_event_category_channel_id,
    get_event_log_channel_id,
    get_google_form_link,
    get_mod_log_channel_id,
    get_rules_channel_id,
    get_server_overrides,
    load_server_settings,
    reset_server_setting,
    set_server_settings,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

log = logging.getLogger(__name__)

PAGE_OPTIONS = [
    ("Overview", "overview", "Configuration health and feature status"),
    ("Channel Routing", "channels", "Assign channels used by the bot"),
    ("Event Filters", "events", "Enable or disable event log types"),
    ("Protection", "protection", "Anti-raid, verification, and AutoMod status"),
    ("Community", "community", "Welcome, sticky, and rules status"),
]

CHANNEL_SETTINGS = [
    ("Moderation Logs", "mod_log_channel_id"),
    ("General Event Fallback", "event_log_channel_id"),
    ("Message Logs", "message_log_channel_id"),
    ("Voice Logs", "voice_log_channel_id"),
    ("Member Logs", "member_log_channel_id"),
    ("Channel Logs", "channel_log_channel_id"),
    ("Role Logs", "role_log_channel_id"),
    ("Server Logs", "server_log_channel_id"),
    ("Rules Channel", "rules_channel_id"),
]

EVENT_LABELS = {
    "message": "Messages",
    "member": "Members",
    "voice": "Voice",
    "channel": "Channels",
    "role": "Roles",
    "invite": "Invites",
    "thread": "Threads",
    "emoji": "Emojis",
    "sticker": "Stickers",
    "server": "Server Changes",
}


def _channel_value(guild: discord.Guild, channel_id: int) -> str:
    if not channel_id:
        return "*Not configured*"
    channel = guild.get_channel(channel_id)
    return channel.mention if channel else f"<#{channel_id}>"


def _setting_label(setting: str) -> str:
    return next(
        (label for label, value in CHANNEL_SETTINGS if value == setting),
        setting,
    )


class DashboardPageSelect(discord.ui.Select):
    def __init__(self, current_page: str) -> None:
        options = [
            discord.SelectOption(
                label=label,
                value=value,
                description=description,
                default=value == current_page,
            )
            for label, value, description in PAGE_OPTIONS
        ]
        super().__init__(
            placeholder="Choose a dashboard page",
            options=options,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, SettingsDashboardView):
            return
        view.page = self.values[0]
        view.selected_setting = None
        view.selected_channel_id = None
        view.selected_events.clear()
        view.notice = None
        view.rebuild()
        await interaction.response.edit_message(
            embed=await view.build_embed(),
            view=view,
        )


class DashboardSettingSelect(discord.ui.Select):
    def __init__(self, selected_setting: str | None) -> None:
        options = [
            discord.SelectOption(
                label=label,
                value=value,
                default=value == selected_setting,
            )
            for label, value in CHANNEL_SETTINGS
        ]
        super().__init__(
            placeholder="Choose a channel setting",
            options=options,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, SettingsDashboardView):
            return
        view.selected_setting = self.values[0]
        view.notice = None
        view.rebuild()
        await interaction.response.edit_message(
            embed=await view.build_embed(),
            view=view,
        )


class DashboardChannelSelect(discord.ui.ChannelSelect):
    def __init__(self) -> None:
        super().__init__(
            placeholder="Choose a text channel",
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            min_values=1,
            max_values=1,
            row=2,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, SettingsDashboardView):
            return
        view.selected_channel_id = self.values[0].id
        view.notice = None
        await interaction.response.edit_message(
            embed=await view.build_embed(),
            view=view,
        )


class DashboardEventSelect(discord.ui.Select):
    def __init__(self, selected_events: set[str]) -> None:
        options = [
            discord.SelectOption(
                label=EVENT_LABELS[event],
                value=event,
                default=event in selected_events,
            )
            for event in sorted(EVENT_FILTER_KEYS, key=lambda item: EVENT_LABELS[item])
        ]
        super().__init__(
            placeholder="Choose one or more event types",
            options=options,
            min_values=1,
            max_values=len(options),
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, SettingsDashboardView):
            return
        view.selected_events = set(self.values)
        view.notice = None
        view.rebuild()
        await interaction.response.edit_message(
            embed=await view.build_embed(),
            view=view,
        )


class DashboardActionButton(discord.ui.Button):
    def __init__(
        self,
        label: str,
        action: str,
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
        row: int,
        disabled: bool = False,
    ) -> None:
        super().__init__(label=label, style=style, row=row, disabled=disabled)
        self.action = action

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if not isinstance(view, SettingsDashboardView):
            return
        await view.handle_action(interaction, self.action)


class SettingsDashboardView(discord.ui.View):
    def __init__(
        self,
        cog: SettingsDashboard,
        guild: discord.Guild,
        owner_id: int,
    ) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.guild = guild
        self.owner_id = owner_id
        self.page = "overview"
        self.selected_setting: str | None = None
        self.selected_channel_id: int | None = None
        self.selected_events: set[str] = set()
        self.notice: str | None = None
        self.original_interaction: discord.Interaction | None = None
        self.rebuild()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        allowed = (
            interaction.user.id == self.owner_id
            and interaction.guild_id == self.guild.id
            and isinstance(interaction.user, discord.Member)
            and interaction.user.guild_permissions.administrator
        )
        if not allowed:
            await interaction.response.send_message(
                "Only the administrator who opened this dashboard can use it.",
                ephemeral=True,
            )
        return allowed

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.original_interaction:
            try:
                await self.original_interaction.edit_original_response(view=self)
            except discord.HTTPException:
                pass

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ) -> None:
        log.exception("Settings dashboard action failed: %s", error)
        try:
            await self.cog.db.rollback()
            await load_server_settings(self.cog.db)
            await load_event_filters(self.cog.db)
        except Exception:
            log.exception("Could not reload settings after dashboard failure.")
        message = "Something went wrong while updating the settings dashboard."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    def rebuild(self) -> None:
        self.clear_items()
        self.add_item(DashboardPageSelect(self.page))
        if self.page == "channels":
            self.add_item(DashboardSettingSelect(self.selected_setting))
            self.add_item(DashboardChannelSelect())
            self.add_item(
                DashboardActionButton(
                    "Save Channel",
                    "save_channel",
                    style=discord.ButtonStyle.primary,
                    row=3,
                    disabled=not self.selected_setting or not self.selected_channel_id,
                )
            )
            self.add_item(
                DashboardActionButton(
                    "Reset Setting",
                    "reset_channel",
                    row=3,
                    disabled=not self.selected_setting,
                )
            )
        elif self.page == "events":
            self.add_item(DashboardEventSelect(self.selected_events))
            self.add_item(
                DashboardActionButton(
                    "Enable Selected",
                    "enable_events",
                    style=discord.ButtonStyle.success,
                    row=2,
                    disabled=not self.selected_events,
                )
            )
            self.add_item(
                DashboardActionButton(
                    "Disable Selected",
                    "disable_events",
                    style=discord.ButtonStyle.danger,
                    row=2,
                    disabled=not self.selected_events,
                )
            )
        self.add_item(
            DashboardActionButton(
                "Refresh",
                "refresh",
                style=discord.ButtonStyle.primary,
                row=4,
            )
        )
        self.add_item(
            DashboardActionButton(
                "Close",
                "close",
                row=4,
            )
        )

    async def build_embed(self) -> discord.Embed:
        if self.page == "channels":
            embed = self.cog.channel_embed(self.guild)
            if self.selected_setting:
                embed.add_field(
                    name="Selected Setting",
                    value=_setting_label(self.selected_setting),
                    inline=True,
                )
            if self.selected_channel_id:
                embed.add_field(
                    name="Selected Channel",
                    value=_channel_value(self.guild, self.selected_channel_id),
                    inline=True,
                )
        elif self.page == "events":
            embed = self.cog.event_embed(self.guild)
            if self.selected_events:
                embed.add_field(
                    name="Selected Events",
                    value=", ".join(
                        EVENT_LABELS[event]
                        for event in sorted(
                            self.selected_events,
                            key=lambda item: EVENT_LABELS[item],
                        )
                    ),
                    inline=False,
                )
        elif self.page == "protection":
            embed = await self.cog.protection_embed(self.guild)
        elif self.page == "community":
            embed = await self.cog.community_embed(self.guild)
        else:
            embed = await self.cog.overview_embed(self.guild)
        if self.notice:
            embed.description = (
                f"{embed.description}\n\n**Last Action:** {self.notice}"
                if embed.description
                else f"**Last Action:** {self.notice}"
            )
        embed.set_footer(text="Dashboard expires after 5 minutes of inactivity")
        return embed

    async def handle_action(
        self,
        interaction: discord.Interaction,
        action: str,
    ) -> None:
        if action == "close":
            self.stop()
            await interaction.response.edit_message(
                content="Settings dashboard closed.",
                embed=None,
                view=None,
            )
            return
        if action == "save_channel":
            await self._save_channel(interaction)
        elif action == "reset_channel":
            await self._reset_channel(interaction)
        elif action in {"enable_events", "disable_events"}:
            await self._update_events(interaction, action == "enable_events")
        else:
            self.notice = "Dashboard refreshed."
        self.rebuild()
        await interaction.response.edit_message(
            embed=await self.build_embed(),
            view=self,
        )

    async def _save_channel(self, interaction: discord.Interaction) -> None:
        if not self.selected_setting or not self.selected_channel_id:
            self.notice = "Choose both a setting and a channel first."
            return
        await set_server_settings(
            self.cog.db,
            self.guild.id,
            {self.selected_setting: str(self.selected_channel_id)},
            interaction.user.id,
        )
        self.notice = (
            f"{_setting_label(self.selected_setting)} now uses "
            f"{_channel_value(self.guild, self.selected_channel_id)}."
        )

    async def _reset_channel(self, interaction: discord.Interaction) -> None:
        if not self.selected_setting:
            self.notice = "Choose a setting to reset first."
            return
        await reset_server_setting(
            self.cog.db,
            self.guild.id,
            self.selected_setting,
            interaction.user.id,
        )
        self.notice = f"{_setting_label(self.selected_setting)} reset to its fallback."

    async def _update_events(
        self,
        interaction: discord.Interaction,
        enabled: bool,
    ) -> None:
        if not self.selected_events:
            self.notice = "Choose at least one event type first."
            return
        for event in self.selected_events:
            await set_event_filter(
                self.cog.db,
                self.guild.id,
                event,
                enabled,
                interaction.user.id,
            )
        action = "Enabled" if enabled else "Disabled"
        self.notice = f"{action} {len(self.selected_events)} event log type(s)."


class SettingsDashboard(commands.Cog):
    """Interactive overview and controls for server configuration."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self) -> aiosqlite.Connection:
        return self.bot.db

    async def cog_load(self) -> None:
        await load_server_settings(self.db)
        await load_event_filters(self.db)

    async def _scalar(
        self,
        query: str,
        guild_id: int,
        default: int = 0,
    ) -> int:
        async with self.db.execute(query, (str(guild_id),)) as cursor:
            row = await cursor.fetchone()
        return int(row[0]) if row and row[0] is not None else default

    async def _row(
        self,
        query: str,
        *parameters: int,
    ) -> tuple | None:
        async with self.db.execute(
            query,
            tuple(str(parameter) for parameter in parameters),
        ) as cursor:
            return await cursor.fetchone()

    def _effective_channel_id(self, guild_id: int, setting: str) -> int:
        if setting == "mod_log_channel_id":
            return get_mod_log_channel_id(guild_id)
        if setting == "event_log_channel_id":
            return get_event_log_channel_id(guild_id)
        if setting == "rules_channel_id":
            return get_rules_channel_id(guild_id)
        category = setting.removesuffix("_log_channel_id")
        return get_event_category_channel_id(guild_id, category)

    async def overview_embed(self, guild: discord.Guild) -> discord.Embed:
        overrides = get_server_overrides(guild.id)
        disabled_events = disabled_event_filters(guild.id)
        welcome, sticky_count, rule_count = await self._row(
            """
            SELECT
                EXISTS(SELECT 1 FROM welcome_messages WHERE guild_id = ?),
                (SELECT COUNT(*) FROM sticky_messages WHERE guild_id = ?),
                (SELECT COUNT(*) FROM rules WHERE guild_id = ?)
            """,
            guild.id,
            guild.id,
            guild.id,
        )
        protection = await self._row(
            """
            SELECT
                COALESCE((SELECT enabled FROM anti_raid_settings WHERE guild_id = ?), 0),
                COALESCE((SELECT enabled FROM verification_settings WHERE guild_id = ?), 0),
                (SELECT COUNT(*) FROM automod_restricted_channels WHERE guild_id = ?)
            """,
            guild.id,
            guild.id,
            guild.id,
        )
        anti_raid, verification, restricted_count = protection
        embed = discord.Embed(
            title="Server Settings Dashboard",
            description=(
                "Use the menu below to inspect and update the bot configuration "
                "for this server."
            ),
            color=SIGNATURE_COLOR,
        )
        embed.add_field(
            name="Channel Routing",
            value=(
                f"{sum(bool(overrides.get(setting)) for _, setting in CHANNEL_SETTINGS)} "
                "override(s)"
            ),
        )
        embed.add_field(
            name="Event Logging",
            value=f"{len(EVENT_FILTER_KEYS) - len(disabled_events)} enabled, "
            f"{len(disabled_events)} disabled",
        )
        embed.add_field(
            name="Protection",
            value=(
                f"Anti-raid: {'On' if anti_raid else 'Off'}\n"
                f"Verification: {'On' if verification else 'Off'}\n"
                f"Restricted channels: {restricted_count}"
            ),
        )
        embed.add_field(
            name="Community",
            value=(
                f"Welcome message: {'Set' if welcome else 'Not set'}\n"
                f"Sticky messages: {sticky_count}\n"
                f"Rules: {rule_count}"
            ),
        )
        embed.add_field(
            name="Appeal Form",
            value=get_google_form_link(guild.id) or "*Not configured*",
            inline=False,
        )
        return embed

    def channel_embed(self, guild: discord.Guild) -> discord.Embed:
        overrides = get_server_overrides(guild.id)
        embed = discord.Embed(
            title="Channel Routing",
            description=(
                "Choose a setting and channel, then save it. Resetting a setting "
                "restores its fallback behavior."
            ),
            color=SIGNATURE_COLOR,
        )
        for label, setting in CHANNEL_SETTINGS:
            source = "Override" if overrides.get(setting) else "Fallback"
            embed.add_field(
                name=label,
                value=(
                    f"{_channel_value(guild, self._effective_channel_id(guild.id, setting))}\n"
                    f"*{source}*"
                ),
                inline=True,
            )
        return embed

    def event_embed(self, guild: discord.Guild) -> discord.Embed:
        disabled = disabled_event_filters(guild.id)
        enabled = EVENT_FILTER_KEYS - disabled

        def labels(events: Iterable[str]) -> str:
            return ", ".join(
                EVENT_LABELS[event]
                for event in sorted(events, key=lambda item: EVENT_LABELS[item])
            ) or "*None*"

        embed = discord.Embed(
            title="Event Log Filters",
            description="Select event types, then enable or disable them.",
            color=SIGNATURE_COLOR,
        )
        embed.add_field(name="Enabled", value=labels(enabled), inline=False)
        embed.add_field(name="Disabled", value=labels(disabled), inline=False)
        return embed

    async def protection_embed(self, guild: discord.Guild) -> discord.Embed:
        anti_raid = await self._row(
            """
            SELECT enabled, active, action, join_threshold, join_window_seconds,
                   alert_channel_id
            FROM anti_raid_settings
            WHERE guild_id = ?
            """,
            guild.id,
        )
        verification = await self._row(
            """
            SELECT enabled, channel_id, role_id, minimum_account_age_hours
            FROM verification_settings
            WHERE guild_id = ?
            """,
            guild.id,
        )
        restricted_count = await self._scalar(
            "SELECT COUNT(*) FROM automod_restricted_channels WHERE guild_id = ?",
            guild.id,
        )
        embed = discord.Embed(
            title="Protection Settings",
            description=(
                "Detailed protection changes remain in their dedicated commands."
            ),
            color=SIGNATURE_COLOR,
        )
        if anti_raid:
            enabled, active, action, threshold, window, alert_channel_id = anti_raid
            embed.add_field(
                name="Anti-Raid",
                value=(
                    f"Detection: {'Enabled' if enabled else 'Disabled'}\n"
                    f"Raid mode: {'Active' if active else 'Inactive'}\n"
                    f"Trigger: {threshold} joins in {window}s\n"
                    f"Action: {action.title()}\n"
                    f"Alerts: {_channel_value(guild, int(alert_channel_id or 0))}"
                ),
                inline=False,
            )
        else:
            embed.add_field(
                name="Anti-Raid",
                value="Not configured. Use `/antiraid configure`.",
                inline=False,
            )
        if verification:
            enabled, channel_id, role_id, minimum_age = verification
            role = guild.get_role(int(role_id))
            embed.add_field(
                name="Verification",
                value=(
                    f"Status: {'Enabled' if enabled else 'Disabled'}\n"
                    f"Channel: {_channel_value(guild, int(channel_id))}\n"
                    f"Role: {role.mention if role else f'<@&{role_id}>'}\n"
                    f"Minimum account age: {minimum_age} hour(s)"
                ),
                inline=False,
            )
        else:
            embed.add_field(
                name="Verification",
                value="Not configured. Use `/verification setup`.",
                inline=False,
            )
        embed.add_field(
            name="AutoMod",
            value=(
                f"{restricted_count} restricted channel(s).\n"
                "Use `/automod list` to inspect them."
            ),
            inline=False,
        )
        return embed

    async def community_embed(self, guild: discord.Guild) -> discord.Embed:
        welcome = await self._row(
            "SELECT message, updated_at FROM welcome_messages WHERE guild_id = ?",
            guild.id,
        )
        sticky_count = await self._scalar(
            "SELECT COUNT(*) FROM sticky_messages WHERE guild_id = ?",
            guild.id,
        )
        rule_count = await self._scalar(
            "SELECT COUNT(*) FROM rules WHERE guild_id = ?",
            guild.id,
        )
        rule_role_count = await self._scalar(
            "SELECT COUNT(*) FROM rule_allowed_roles WHERE guild_id = ?",
            guild.id,
        )
        embed = discord.Embed(
            title="Community Settings",
            description="Status for member-facing and channel content features.",
            color=SIGNATURE_COLOR,
        )
        embed.add_field(
            name="Welcome Message",
            value=(
                f"Configured, last updated {welcome[1]}"
                if welcome
                else "Not configured. Use `/setwelcome`."
            ),
            inline=False,
        )
        embed.add_field(
            name="Sticky Messages",
            value=f"{sticky_count} active. Use `/stickylist` to inspect them.",
            inline=False,
        )
        embed.add_field(
            name="Rules",
            value=f"{rule_count} rule(s), {rule_role_count} allowed role(s).",
            inline=False,
        )
        embed.add_field(
            name="Ban Appeal Form",
            value=get_google_form_link(guild.id) or "*Not configured*",
            inline=False,
        )
        return embed

    @app_commands.command(
        name="dashboard",
        description="Open the interactive server settings dashboard.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def dashboard(self, interaction: discord.Interaction) -> None:
        view = SettingsDashboardView(self, interaction.guild, interaction.user.id)
        await interaction.response.send_message(
            embed=await view.build_embed(),
            view=view,
            ephemeral=True,
        )
        view.original_interaction = interaction

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message(
                "You need Administrator permission to open the settings dashboard.",
                ephemeral=True,
            )
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SettingsDashboard(bot))
