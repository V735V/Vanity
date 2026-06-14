from __future__ import annotations

import logging
from pathlib import Path

import discord
import yaml
from discord.ext import commands

from utils.colors import (
    DANGER_COLOR_VALUE,
    SIGNATURE_COLOR_VALUE,
    SUCCESS_COLOR_VALUE,
)
from utils.server_settings import (
    get_event_category_channel_id,
    get_event_log_channel_ids,
)

log = logging.getLogger(__name__)

_STICKY_FOOTER = "Keep the conversation relevant to this channel"


def _load_config() -> dict:
    path = Path(__file__).parent.parent / "resources" / "logging.yaml"
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


_CONFIG = _load_config()
_COLORS = _CONFIG.get("colors", {})
_TITLES = _CONFIG.get("titles", {})


def _color(name: str, default: int) -> discord.Color:
    value = _COLORS.get(name, default)
    if isinstance(value, str):
        value = int(value, 16)
    return discord.Color(value)


def _title(name: str, default: str) -> str:
    return _TITLES.get(name, default)


def _clip(value: object, limit: int = 1024) -> str:
    text = str(value).strip() or "*None*"
    if len(text) <= limit:
        return text
    return f"{text[: limit - 3]}..."


def _roles(member: discord.Member) -> str:
    roles = [role.mention for role in member.roles if not role.is_default()]
    return _clip(", ".join(roles) if roles else "*None*")


def _member_name(member: discord.Member | discord.User) -> str:
    return f"{member} (`{member.id}`)"


def _is_sticky_message(message: discord.Message) -> bool:
    return any(
        getattr(embed.footer, "text", None) == _STICKY_FOOTER
        for embed in message.embeds
    )


class EventLogging(commands.Cog):
    """Log important server events to a configured Discord channel."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _send(
        self,
        guild: discord.Guild,
        category: str,
        embed: discord.Embed,
    ) -> None:
        channel_id = get_event_category_channel_id(guild.id, category)
        if not channel_id:
            return
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("Could not send event log to channel %s: %s", channel.id, exc)

    def _embed(self, title: str, color: discord.Color) -> discord.Embed:
        return discord.Embed(
            title=title,
            color=color,
            timestamp=discord.utils.utcnow(),
        )

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if (
            not message.guild
            or message.channel.id in get_event_log_channel_ids(message.guild.id)
            or _is_sticky_message(message)
        ):
            return
        embed = self._embed(
            _title("message_deleted", "Message Deleted"),
            _color("message", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Author", value=_member_name(message.author), inline=False)
        embed.add_field(name="Channel", value=message.channel.mention, inline=False)
        embed.add_field(name="Content", value=_clip(message.content), inline=False)
        if message.attachments:
            embed.add_field(
                name="Attachments",
                value=_clip("\n".join(item.url for item in message.attachments)),
                inline=False,
            )
        await self._send(message.guild, "message", embed)

    @commands.Cog.listener()
    async def on_message_edit(
        self,
        before: discord.Message,
        after: discord.Message,
    ) -> None:
        if (
            not after.guild
            or after.channel.id in get_event_log_channel_ids(after.guild.id)
            or before.content == after.content
        ):
            return
        embed = self._embed(
            _title("message_edited", "Message Edited"),
            _color("message", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Author", value=_member_name(after.author), inline=False)
        embed.add_field(name="Channel", value=after.channel.mention, inline=False)
        embed.add_field(name="Before", value=_clip(before.content), inline=False)
        embed.add_field(name="After", value=_clip(after.content), inline=False)
        embed.add_field(name="Message", value=f"[Jump to message]({after.jump_url})")
        await self._send(after.guild, "message", embed)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        embed = self._embed(
            _title("member_joined", "Member Joined"),
            _color("member_join", SUCCESS_COLOR_VALUE),
        )
        embed.description = member.mention
        embed.add_field(name="Account", value=_member_name(member), inline=False)
        embed.add_field(
            name="Account Created",
            value=discord.utils.format_dt(member.created_at, style="R"),
        )
        embed.add_field(name="Member Count", value=str(member.guild.member_count))
        embed.set_thumbnail(url=member.display_avatar.url)
        await self._send(member.guild, "member", embed)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        embed = self._embed(
            _title("member_left", "Member Left"),
            _color("member_leave", DANGER_COLOR_VALUE),
        )
        embed.add_field(name="Account", value=_member_name(member), inline=False)
        embed.add_field(name="Roles", value=_roles(member), inline=False)
        if member.joined_at:
            embed.add_field(
                name="Joined Server",
                value=discord.utils.format_dt(member.joined_at, style="R"),
            )
        embed.add_field(name="Member Count", value=str(member.guild.member_count))
        embed.set_thumbnail(url=member.display_avatar.url)
        await self._send(member.guild, "member", embed)

    @commands.Cog.listener()
    async def on_member_update(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        changes: list[tuple[str, str]] = []
        if before.display_name != after.display_name:
            changes.append(
                ("Display Name", f"{before.display_name} -> {after.display_name}")
            )
        if before.roles != after.roles:
            before_ids = {role.id for role in before.roles}
            after_ids = {role.id for role in after.roles}
            added = [role.mention for role in after.roles if role.id not in before_ids]
            removed = [role.mention for role in before.roles if role.id not in after_ids]
            if added:
                changes.append(("Roles Added", ", ".join(added)))
            if removed:
                changes.append(("Roles Removed", ", ".join(removed)))
        if before.timed_out_until != after.timed_out_until:
            timeout = (
                discord.utils.format_dt(after.timed_out_until, style="R")
                if after.timed_out_until
                else "Removed"
            )
            changes.append(("Timeout", timeout))
        if not changes:
            return

        embed = self._embed(
            _title("member_updated", "Member Updated"),
            _color("member_update", SIGNATURE_COLOR_VALUE),
        )
        embed.description = _member_name(after)
        for name, value in changes:
            embed.add_field(name=name, value=_clip(value), inline=False)
        await self._send(after.guild, "member", embed)

    @commands.Cog.listener()
    async def on_member_ban(
        self,
        guild: discord.Guild,
        user: discord.User | discord.Member,
    ) -> None:
        embed = self._embed(
            _title("member_banned", "Member Banned"),
            _color("moderation", DANGER_COLOR_VALUE),
        )
        embed.description = _member_name(user)
        embed.set_thumbnail(url=user.display_avatar.url)
        await self._send(guild, "member", embed)

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        embed = self._embed(
            _title("member_unbanned", "Member Unbanned"),
            _color("success", SUCCESS_COLOR_VALUE),
        )
        embed.description = _member_name(user)
        embed.set_thumbnail(url=user.display_avatar.url)
        await self._send(guild, "member", embed)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        changes: list[str] = []
        if before.channel != after.channel:
            if before.channel is None and after.channel is not None:
                changes.append(f"Joined {after.channel.mention}")
            elif before.channel is not None and after.channel is None:
                changes.append(f"Left {before.channel.mention}")
            elif before.channel is not None and after.channel is not None:
                changes.append(
                    f"Moved from {before.channel.mention} to {after.channel.mention}"
                )
        for attribute, label in [
            ("mute", "Server muted"),
            ("deaf", "Server deafened"),
            ("self_mute", "Self muted"),
            ("self_deaf", "Self deafened"),
            ("self_stream", "Streaming"),
            ("self_video", "Camera"),
        ]:
            old_value = getattr(before, attribute, False)
            new_value = getattr(after, attribute, False)
            if old_value != new_value:
                changes.append(f"{label}: {'On' if new_value else 'Off'}")
        if not changes:
            return

        embed = self._embed(
            _title("voice_state_updated", "Voice Activity"),
            _color("voice", SIGNATURE_COLOR_VALUE),
        )
        embed.description = _member_name(member)
        embed.add_field(name="Changes", value=_clip("\n".join(changes)), inline=False)
        await self._send(member.guild, "voice", embed)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        embed = self._embed(
            _title("channel_created", "Channel Created"),
            _color("channel", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Channel", value=f"{channel.mention} (`{channel.id}`)")
        embed.add_field(name="Type", value=str(channel.type))
        await self._send(channel.guild, "channel", embed)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        embed = self._embed(
            _title("channel_deleted", "Channel Deleted"),
            _color("channel", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Channel", value=f"{channel.name} (`{channel.id}`)")
        embed.add_field(name="Type", value=str(channel.type))
        await self._send(channel.guild, "channel", embed)

    @commands.Cog.listener()
    async def on_guild_channel_update(
        self,
        before: discord.abc.GuildChannel,
        after: discord.abc.GuildChannel,
    ) -> None:
        changes: list[str] = []
        if before.name != after.name:
            changes.append(f"Name: `{before.name}` -> `{after.name}`")
        if before.category != after.category:
            changes.append(
                f"Category: `{getattr(before.category, 'name', None)}` -> "
                f"`{getattr(after.category, 'name', None)}`"
            )
        if before.overwrites != after.overwrites:
            changes.append("Permission overwrites updated")
        if hasattr(before, "topic") and before.topic != after.topic:
            changes.append("Topic updated")
        if hasattr(before, "slowmode_delay") and before.slowmode_delay != after.slowmode_delay:
            changes.append(
                f"Slowmode: `{before.slowmode_delay}s` -> `{after.slowmode_delay}s`"
            )
        if not changes:
            return
        embed = self._embed(
            _title("channel_updated", "Channel Updated"),
            _color("channel", SIGNATURE_COLOR_VALUE),
        )
        embed.description = f"{after.mention} (`{after.id}`)"
        embed.add_field(name="Changes", value=_clip("\n".join(changes)), inline=False)
        await self._send(after.guild, "channel", embed)

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        embed = self._embed(
            _title("role_created", "Role Created"),
            _color("role", SIGNATURE_COLOR_VALUE),
        )
        embed.description = f"{role.mention} (`{role.id}`)"
        await self._send(role.guild, "role", embed)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        embed = self._embed(
            _title("role_deleted", "Role Deleted"),
            _color("role", SIGNATURE_COLOR_VALUE),
        )
        embed.description = f"{role.name} (`{role.id}`)"
        await self._send(role.guild, "role", embed)

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role) -> None:
        changes: list[str] = []
        if before.name != after.name:
            changes.append(f"Name: `{before.name}` -> `{after.name}`")
        if before.color != after.color:
            changes.append(f"Color: `{before.color}` -> `{after.color}`")
        if before.hoist != after.hoist:
            changes.append(f"Displayed separately: `{before.hoist}` -> `{after.hoist}`")
        if before.mentionable != after.mentionable:
            changes.append(f"Mentionable: `{before.mentionable}` -> `{after.mentionable}`")
        if before.permissions != after.permissions:
            changes.append("Permissions updated")
        if not changes:
            return
        embed = self._embed(
            _title("role_updated", "Role Updated"),
            _color("role", SIGNATURE_COLOR_VALUE),
        )
        embed.description = f"{after.mention} (`{after.id}`)"
        embed.add_field(name="Changes", value=_clip("\n".join(changes)), inline=False)
        await self._send(after.guild, "role", embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(EventLogging(bot))
