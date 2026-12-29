from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from pathlib import Path

import aiosqlite
import discord
import yaml
from discord import app_commands
from discord.ext import commands

from utils.cases import create_case
from utils.colors import DANGER_COLOR_VALUE, SUCCESS_COLOR_VALUE
from utils.db import delete_temp_ban, log_mod_action
from utils.server_settings import get_mod_log_channel_id

log = logging.getLogger(__name__)


def _load_automod_config():
    """Load automod configuration from YAML file."""
    yaml_path = Path(__file__).parent.parent.parent / "resources" / "automod.yaml"
    if yaml_path.exists():
        with open(yaml_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}


_CONFIG = _load_automod_config()


def _get_punishment_choices():
    """Load punishment choices from YAML."""
    punishments = _CONFIG.get("punishment_options", [])
    if not punishments:
        return [
            app_commands.Choice(name="Kick", value="kick"),
            app_commands.Choice(name="Ban", value="ban"),
            app_commands.Choice(name="Mute", value="mute"),
        ]
    return [
        app_commands.Choice(
            name=punishment.get("name", punishment.get("value", "Unknown")),
            value=punishment.get("value", ""),
        )
        for punishment in punishments
    ]


def _get_mute_duration_choices():
    """Load mute duration choices from YAML."""
    durations = _CONFIG.get("mute_duration_options", [])
    if not durations:
        return [
            app_commands.Choice(name="5 minutes", value=300),
            app_commands.Choice(name="10 minutes", value=600),
            app_commands.Choice(name="30 minutes", value=1800),
            app_commands.Choice(name="1 hour", value=3600),
            app_commands.Choice(name="6 hours", value=21600),
            app_commands.Choice(name="12 hours", value=43200),
            app_commands.Choice(name="1 day", value=86400),
            app_commands.Choice(name="1 week", value=604800),
        ]
    return [
        app_commands.Choice(
            name=duration.get("name", f"{duration.get('seconds', 0)}s"),
            value=duration.get("seconds", 0),
        )
        for duration in durations
    ]


PUNISHMENT_CHOICES = _get_punishment_choices()
MUTE_DURATION_CHOICES = _get_mute_duration_choices()

_MUTE_LABELS: dict[int, str] = {c.value: c.name for c in MUTE_DURATION_CHOICES}

colors = _CONFIG.get("colors", {})
COLOUR_AUTOMOD = discord.Color(colors.get("automod", DANGER_COLOR_VALUE))
COLOUR_OK = discord.Color(colors.get("success", SUCCESS_COLOR_VALUE))

_dm_config = _CONFIG.get("punishment_dm", {})
PUNISHMENT_TITLES = {
    "kick": _dm_config.get("kick", {}).get("title", "You Have Been Kicked"),
    "ban": _dm_config.get("ban", {}).get("title", "You Have Been Banned"),
    "mute": _dm_config.get("mute", {}).get("title", "You Have Been Muted"),
}
PUNISHMENT_FOOTERS = {
    "kick": _dm_config.get("kick", {}).get(
        "footer", "You may rejoin the server but please follow the rules."
    ),
    "ban": _dm_config.get("ban", {}).get(
        "footer", "If you think this was a mistake, please submit an appeal."
    ),
    "mute": _dm_config.get("mute", {}).get(
        "footer", "Please use the correct channels to avoid further action."
    ),
}
DEFAULT_DM_MESSAGE = _CONFIG.get(
    "default_dm_message",
    "Your message in **{server_name}** was removed because "
    "#{channel_name} is a read-only channel.",
)

LOG_TITLES = _CONFIG.get("log_titles", {})
TITLE_RESTRICTED = LOG_TITLES.get("channel_restricted", "Channel Restricted")
TITLE_UPDATED = LOG_TITLES.get("channel_updated", "Channel Updated")
TITLE_UNRESTRICTED = LOG_TITLES.get("channel_unrestricted", "Channel Unrestricted")
TITLE_AUTOMOD_ACTION = LOG_TITLES.get("automod_action", "Automod Action")

MODAL = _CONFIG.get("modal", {})
MODAL_TITLE_RESTRICT = MODAL.get("title_restrict", "Restrict: #{channel_name}")
MODAL_TITLE_UPDATE = MODAL.get("title_update", "Update: #{channel_name}")
PUNISHMENT_LABEL = MODAL.get("punishment_label", "Punishment")
PUNISHMENT_PLACEHOLDER = MODAL.get("punishment_placeholder", "kick  |  ban  |  mute")
MUTE_DURATION_LABEL = MODAL.get("mute_duration_label", "Mute duration in seconds (only if mute)")
MUTE_DURATION_PLACEHOLDER = MODAL.get(
    "mute_duration_placeholder",
    "e.g. 3600 for 1 hour; leave blank if kick or ban",
)
DM_MESSAGE_LABEL = MODAL.get("dm_message_label", "DM message to send the member")
DM_MESSAGE_PLACEHOLDER = MODAL.get(
    "dm_message_placeholder",
    "e.g. You sent a message in a read-only channel and have been kicked.",
)

RESPONSES = _CONFIG.get("responses", {})
MSG_ALREADY_RESTRICTED = RESPONSES.get(
    "already_restricted",
    "{channel} is already restricted. Use `/automod setpunishment` to update its config.",
)
MSG_NOT_RESTRICTED = RESPONSES.get("not_restricted", "{channel} is not currently restricted.")
MSG_UNRESTRICTED_SUCCESS = RESPONSES.get("unrestricted_success", "{channel} has been unrestricted.")
MSG_RESTRICTED_SUCCESS = RESPONSES.get("restricted_success", "{channel} has been restricted.")
MSG_UPDATED_SUCCESS = RESPONSES.get("updated_success", "{channel} has been updated.")
MSG_INVALID_PUNISHMENT = RESPONSES.get(
    "invalid_punishment",
    "Invalid punishment. Please enter `kick`, `ban`, or `mute`.",
)
MSG_MISSING_MUTE_DURATION = RESPONSES.get(
    "missing_mute_duration",
    "You must provide a mute duration in seconds when punishment is `mute`.",
)
MSG_INVALID_MUTE_DURATION = RESPONSES.get(
    "invalid_mute_duration",
    "Mute duration must be a positive integer (seconds).",
)
MSG_NO_CHANNELS = RESPONSES.get("no_channels", "No channels are currently restricted.")

ERRORS = _CONFIG.get("errors", {})
ERR_DELETE_FAILED = ERRORS.get(
    "delete_failed", "Could not delete message in restricted channel: {error}"
)
ERR_PUNISHMENT_FAILED = ERRORS.get(
    "punishment_failed", "Missing permissions to {punishment} {member}"
)
ERR_LOG_SEND_FAILED = ERRORS.get("log_send_failed", "Failed to send automod log embed: {error}")


class _Cache:
    def __init__(self) -> None:
        self._data: dict[tuple[int, int], dict] = {}

    def load(self, rows: list) -> None:
        self._data.clear()
        for row in rows:
            key = (int(row[0]), int(row[1]))
            self._data[key] = {
                "punishment": row[2],
                "mute_duration": row[3],
                "dm_message": row[4],
            }

    def get(self, channel_id: int, guild_id: int) -> dict | None:
        return self._data.get((channel_id, guild_id))

    def set(self, channel_id: int, guild_id: int, data: dict) -> None:
        self._data[(channel_id, guild_id)] = data

    def remove(self, channel_id: int, guild_id: int) -> None:
        self._data.pop((channel_id, guild_id), None)

    def all_for_guild(self, guild_id: int) -> list[tuple[int, dict]]:
        return [
            (ch_id, data)
            for (ch_id, g_id), data in self._data.items()
            if g_id == guild_id
        ]


_cache = _Cache()


class RestrictModal(discord.ui.Modal):
    """Popup form shown when restricting a channel or updating its config."""

    punishment_input = discord.ui.TextInput(
        label=PUNISHMENT_LABEL,
        placeholder=PUNISHMENT_PLACEHOLDER,
        min_length=3,
        max_length=4,
        required=True,
    )
    mute_duration_input = discord.ui.TextInput(
        label=MUTE_DURATION_LABEL,
        placeholder=MUTE_DURATION_PLACEHOLDER,
        required=False,
        max_length=7,
    )
    dm_message_input = discord.ui.TextInput(
        label=DM_MESSAGE_LABEL,
        style=discord.TextStyle.paragraph,
        placeholder=DM_MESSAGE_PLACEHOLDER,
        required=True,
        max_length=1_000,
    )

    def __init__(
        self,
        channel: discord.TextChannel,
        db: aiosqlite.Connection,
        *,
        update: bool = False,
        existing: dict | None = None,
    ) -> None:
        title_template = MODAL_TITLE_UPDATE if update else MODAL_TITLE_RESTRICT
        super().__init__(title=title_template.format(channel_name=channel.name))
        self.channel = channel
        self.db = db
        self.update = update

        if existing:
            self.punishment_input.default = existing["punishment"]
            self.dm_message_input.default = existing["dm_message"] or ""
            if existing["mute_duration"]:
                self.mute_duration_input.default = str(existing["mute_duration"])

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if (
            interaction.guild_id != self.channel.guild.id
            or not isinstance(interaction.user, discord.Member)
            or not interaction.user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                "You need Administrator permission in this server to manage automod.",
                ephemeral=True,
            )
            return

        punishment = self.punishment_input.value.strip().lower()
        if punishment not in ("kick", "ban", "mute"):
            await interaction.response.send_message(MSG_INVALID_PUNISHMENT, ephemeral=True)
            return

        mute_duration: int | None = None
        if punishment == "mute":
            raw = self.mute_duration_input.value.strip()
            if not raw:
                await interaction.response.send_message(MSG_MISSING_MUTE_DURATION, ephemeral=True)
                return
            try:
                mute_duration = int(raw)
                if mute_duration <= 0:
                    raise ValueError
            except ValueError:
                await interaction.response.send_message(MSG_INVALID_MUTE_DURATION, ephemeral=True)
                return

        dm_message = self.dm_message_input.value.strip()
        cid = str(self.channel.id)
        gid = str(interaction.guild_id)

        await self.db.execute(
            """
            INSERT INTO automod_restricted_channels
                (channel_id, guild_id, punishment, mute_duration, dm_message, added_by)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (channel_id, guild_id) DO UPDATE SET
                punishment    = excluded.punishment,
                mute_duration = excluded.mute_duration,
                dm_message    = excluded.dm_message,
                added_by      = excluded.added_by
            """,
            (cid, gid, punishment, mute_duration, dm_message, str(interaction.user.id)),
        )
        await self.db.commit()

        data = {
            "punishment":    punishment,
            "mute_duration": mute_duration,
            "dm_message":    dm_message,
        }
        _cache.set(self.channel.id, interaction.guild_id, data)

        log_channel = interaction.guild.get_channel(
            get_mod_log_channel_id(interaction.guild_id)
        )
        if log_channel:
            action_label = TITLE_UPDATED if self.update else TITLE_RESTRICTED
            embed = discord.Embed(
                title=action_label,
                color=COLOUR_AUTOMOD,
                timestamp=discord.utils.utcnow(),
            )
            embed.add_field(name="Channel", value=self.channel.mention, inline=False)
            embed.add_field(name="Punishment", value=punishment.title(), inline=True)
            if mute_duration:
                label = _MUTE_LABELS.get(mute_duration, f"{mute_duration}s")
                embed.add_field(name="Duration", value=label, inline=True)
            embed.add_field(name="DM Message", value=dm_message, inline=False)
            embed.add_field(name="Set by", value=interaction.user.mention, inline=False)
            try:
                await log_channel.send(embed=embed)
            except discord.HTTPException:
                pass

        success_msg = MSG_UPDATED_SUCCESS if self.update else MSG_RESTRICTED_SUCCESS
        await interaction.response.send_message(
            f"{success_msg.format(channel=self.channel.mention)}\n"
            f"**Punishment:** {punishment.title()}"
            + (f" · **Duration:** {_MUTE_LABELS.get(mute_duration, f'{mute_duration}s')}"
               if mute_duration else ""),
            ephemeral=True,
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.exception("RestrictModal error: %s", error)
        await interaction.response.send_message(
            "Something went wrong while saving. Please try again.",
            ephemeral=True,
        )


class Automod(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self) -> aiosqlite.Connection:
        return self.bot.db

    async def cog_load(self) -> None:
        """Load all restricted channels into the in-memory cache on startup."""
        async with self.db.execute(
            "SELECT channel_id, guild_id, punishment, mute_duration, dm_message"
            " FROM automod_restricted_channels"
        ) as cur:
            rows = await cur.fetchall()
        _cache.load(rows)
        log.info("Automod cache loaded: %d restricted channel(s).", len(rows))

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if not message.guild:
            return
        if message.author.bot:
            return
        if message.author.guild_permissions.moderate_members:
            return

        config = _cache.get(message.channel.id, message.guild.id)
        if config is None:
            return

        member = message.guild.get_member(message.author.id)
        if not member:
            return

        guild = message.guild

        try:
            await message.delete()
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning(ERR_DELETE_FAILED.format(error=exc))

        punishment = config["punishment"]
        mute_duration = config["mute_duration"]
        dm_message = config["dm_message"] or DEFAULT_DM_MESSAGE.format(
            server_name=guild.name,
            channel_name=message.channel.name
        )

        try:
            dm_embed = discord.Embed(
                title=PUNISHMENT_TITLES.get(punishment, "Action Taken"),
                description=dm_message,
                color=COLOUR_AUTOMOD,
                timestamp=discord.utils.utcnow(),
            )
            dm_embed.add_field(name="Server", value=guild.name, inline=True)
            dm_embed.add_field(
                name="Channel",
                value=f"#{message.channel.name}",
                inline=True,
            )
            dm_embed.set_footer(
                text=PUNISHMENT_FOOTERS.get(
                    punishment,
                    "Please follow the server rules.",
                )
            )
            await member.send(embed=dm_embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

        reason = f"Sent a message in restricted channel #{message.channel.name}"

        punishment_applied = False
        try:
            if punishment == "kick":
                await member.kick(reason=reason)
                punishment_applied = True
            elif punishment == "ban":
                await member.ban(reason=reason, delete_message_days=0)
                punishment_applied = True
            elif punishment == "mute" and mute_duration:
                await member.timeout(timedelta(seconds=mute_duration), reason=reason)
                punishment_applied = True
        except discord.Forbidden:
            log.warning(
                ERR_PUNISHMENT_FAILED.format(
                    punishment=punishment,
                    member=member,
                )
            )
        except discord.HTTPException as exc:
            log.warning("Failed to apply punishment to %s: %s", member, exc)

        if punishment_applied and punishment in ("kick", "ban"):
            async def _purge_all(target_id: int) -> None:
                for ch in guild.text_channels:
                    try:
                        await ch.purge(
                            limit=100,
                            check=lambda m, tid=target_id: m.author.id == tid,
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        pass

            asyncio.create_task(_purge_all(member.id))

        case_number: int | None = None
        if punishment_applied:
            if punishment == "ban":
                await delete_temp_ban(self.db, guild.id, member.id)
            action = punishment.title()
            expires_at = None
            if punishment == "mute" and mute_duration:
                expires_at = (
                    discord.utils.utcnow() + timedelta(seconds=mute_duration)
                ).isoformat()
            await log_mod_action(
                self.db,
                str(member.id),
                str(guild.id),
                action,
                reason,
                str(self.bot.user.id),
            )
            case_number = await create_case(
                self.db,
                guild_id=guild.id,
                user_id=member.id,
                action=f"AutoMod {action}",
                reason=reason,
                moderator_id=self.bot.user.id,
                evidence=(
                    f"Channel: #{message.channel.name} ({message.channel.id})\n"
                    f"Message: {message.content[:1500] or '[no text content]'}"
                ),
                expires_at=expires_at,
                appeal_status="eligible" if punishment == "ban" else "not_applicable",
            )

        log_channel = guild.get_channel(get_mod_log_channel_id(guild.id))
        if log_channel:
            embed = discord.Embed(
                title=f"{TITLE_AUTOMOD_ACTION} — {punishment.title()}",
                color=COLOUR_AUTOMOD,
                timestamp=discord.utils.utcnow(),
            )
            embed.add_field(
                name="Member",
                value=f"{member.mention} (`{member.id}`)",
                inline=False,
            )
            embed.add_field(
                name="Channel",
                value=f"<#{message.channel.id}>",
                inline=True,
            )
            embed.add_field(
                name="Punishment",
                value=punishment.title()
                + (
                    f" | {_MUTE_LABELS.get(mute_duration, f'{mute_duration}s')}"
                    if mute_duration
                    else ""
                ),
                inline=True,
            )
            embed.add_field(
                name="Message Content",
                value=message.content[:500] or "*[no text content]*",
                inline=False,
            )
            if case_number is not None:
                embed.add_field(name="Case", value=f"`#{case_number}`", inline=False)
            if punishment in ("kick", "ban"):
                embed.add_field(
                    name="Server Purge",
                    value="All messages from this member were deleted across every channel.",
                    inline=False,
                )
            embed.set_footer(text="Automod | Restricted Channel")
            try:
                await log_channel.send(embed=embed)
            except discord.HTTPException:
                pass

    automod_group = app_commands.Group(
        name="automod",
        description="Manage automod restricted channels.",
        default_permissions=discord.Permissions(administrator=True),
    )

    @automod_group.command(
        name="restrict",
        description="Mark a channel as restricted; non-staff messages trigger punishment.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(channel="The channel to restrict")
    async def restrict(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        existing = _cache.get(channel.id, interaction.guild_id)
        if existing:
            await interaction.response.send_message(
                MSG_ALREADY_RESTRICTED.format(channel=channel.mention),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(RestrictModal(channel, self.db, update=False))

    @automod_group.command(
        name="unrestrict",
        description="Remove a channel from the restricted list.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(channel="The channel to unrestrict")
    async def unrestrict(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        existing = _cache.get(channel.id, interaction.guild_id)
        if not existing:
            await interaction.response.send_message(
                MSG_NOT_RESTRICTED.format(channel=channel.mention),
                ephemeral=True,
            )
            return

        await self.db.execute(
            "DELETE FROM automod_restricted_channels WHERE channel_id = ? AND guild_id = ?",
            (str(channel.id), str(interaction.guild_id)),
        )
        await self.db.commit()
        _cache.remove(channel.id, interaction.guild_id)

        log_channel = interaction.guild.get_channel(
            get_mod_log_channel_id(interaction.guild_id)
        )
        if log_channel:
            embed = discord.Embed(
                title=TITLE_UNRESTRICTED,
                color=COLOUR_OK,
                timestamp=discord.utils.utcnow(),
            )
            embed.add_field(name="Channel", value=channel.mention, inline=False)
            embed.add_field(name="Removed by", value=interaction.user.mention, inline=False)
            try:
                await log_channel.send(embed=embed)
            except discord.HTTPException:
                pass

        await interaction.response.send_message(
            MSG_UNRESTRICTED_SUCCESS.format(channel=channel.mention),
            ephemeral=True,
        )

    @automod_group.command(
        name="setpunishment",
        description="Update the punishment and DM message for a restricted channel.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(channel="The restricted channel to update")
    async def setpunishment(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        existing = _cache.get(channel.id, interaction.guild_id)
        if not existing:
            await interaction.response.send_message(
                MSG_NOT_RESTRICTED.format(channel=channel.mention),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            RestrictModal(channel, self.db, update=True, existing=existing)
        )

    @automod_group.command(
        name="list",
        description="View all restricted channels and their current config.",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def list_restricted(self, interaction: discord.Interaction) -> None:
        entries = _cache.all_for_guild(interaction.guild_id)

        if not entries:
            await interaction.response.send_message(MSG_NO_CHANNELS, ephemeral=True)
            return

        embed = discord.Embed(
            title="Restricted Channels",
            description=f"**{len(entries)}** channel(s) are currently restricted.",
            color=COLOUR_AUTOMOD,
            timestamp=discord.utils.utcnow(),
        )

        for channel_id, data in sorted(entries, key=lambda x: x[0]):
            punishment = data["punishment"].title()
            mute_duration = data["mute_duration"]
            dm_message = data["dm_message"] or "*default*"

            duration_str = (
                f" | {_MUTE_LABELS.get(mute_duration, f'{mute_duration}s')}"
                if mute_duration
                else ""
            )
            shortened_dm = dm_message[:120]
            if len(dm_message) > 120:
                shortened_dm += "..."
            embed.add_field(
                name=f"<#{channel_id}>",
                value=(
                    f"**Punishment:** {punishment}{duration_str}\n"
                    f"**DM:** {shortened_dm}"
                ),
                inline=False,
            )

        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Administrator permission to manage automod."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Automod(bot))
