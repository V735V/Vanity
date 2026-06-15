from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import timedelta
from pathlib import Path

import discord
import yaml
from discord import app_commands
from discord.ext import commands

from utils.colors import (
    DANGER_COLOR_VALUE,
    SIGNATURE_COLOR,
    SIGNATURE_COLOR_VALUE,
    SUCCESS_COLOR_VALUE,
)
from utils.event_filters import (
    EVENT_FILTER_KEYS,
    disabled_event_filters,
    event_enabled,
    load_event_filters,
    set_event_filter,
)
from utils.server_settings import (
    get_event_category_channel_id,
    get_event_log_channel_ids,
)

log = logging.getLogger(__name__)

_STICKY_FOOTER = "Keep the conversation relevant to this channel"
_AUDIT_WINDOW_SECONDS = 20

FILTER_CHOICES = [
    app_commands.Choice(name="Messages", value="message"),
    app_commands.Choice(name="Members", value="member"),
    app_commands.Choice(name="Voice", value="voice"),
    app_commands.Choice(name="Channels", value="channel"),
    app_commands.Choice(name="Roles", value="role"),
    app_commands.Choice(name="Invites", value="invite"),
    app_commands.Choice(name="Threads", value="thread"),
    app_commands.Choice(name="Emojis", value="emoji"),
    app_commands.Choice(name="Stickers", value="sticker"),
    app_commands.Choice(name="Server changes", value="server"),
]


def _load_config() -> dict:
    path = Path(__file__).parent.parent.parent / "resources" / "logging.yaml"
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


def _channel_name(channel: discord.abc.GuildChannel | None) -> str:
    if channel is None:
        return "*None*"
    return f"{getattr(channel, 'mention', channel.name)} (`{channel.id}`)"


def _is_sticky_message(message: discord.Message) -> bool:
    return any(
        getattr(embed.footer, "text", None) == _STICKY_FOOTER
        for embed in message.embeds
    )


def _audit_actions(*names: str) -> list[discord.AuditLogAction]:
    return [
        action
        for name in names
        if (action := getattr(discord.AuditLogAction, name, None)) is not None
    ]


def _permissions_changed(before: discord.Permissions, after: discord.Permissions) -> str:
    before_values = dict(before)
    after_values = dict(after)
    changes = [
        f"{name.replace('_', ' ').title()}: {before_values[name]} -> {after_values[name]}"
        for name in before_values
        if before_values[name] != after_values[name]
    ]
    return _clip("\n".join(changes) if changes else "Permissions updated")


class EventLogging(commands.Cog):
    """Log important server events to categorized channels."""

    eventlogs_group = app_commands.Group(
        name="eventlogs",
        description="Manage event logging filters.",
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._used_audit_entries: deque[int] = deque(maxlen=250)

    @property
    def db(self):
        return self.bot.db

    async def cog_load(self) -> None:
        await load_event_filters(self.db)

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

    async def _audit_entry(
        self,
        guild: discord.Guild,
        actions: list[discord.AuditLogAction],
        *,
        target_id: int | None = None,
        target_code: str | None = None,
        channel_id: int | None = None,
    ) -> discord.AuditLogEntry | None:
        if not actions or not guild.me or not guild.me.guild_permissions.view_audit_log:
            return None
        await asyncio.sleep(0.75)
        after = discord.utils.utcnow() - timedelta(seconds=_AUDIT_WINDOW_SECONDS)
        for action in actions:
            try:
                async for entry in guild.audit_logs(limit=6, action=action, after=after):
                    if entry.id in self._used_audit_entries:
                        continue
                    target = entry.target
                    if target_id is not None and getattr(target, "id", None) != target_id:
                        continue
                    if target_code is not None and getattr(target, "code", None) != target_code:
                        continue
                    extra_channel = getattr(entry.extra, "channel", None)
                    if channel_id is not None and getattr(extra_channel, "id", None) != channel_id:
                        continue
                    self._used_audit_entries.append(entry.id)
                    return entry
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.debug("Could not read audit logs in guild %s: %s", guild.id, exc)
                return None
        return None

    async def _add_audit(
        self,
        embed: discord.Embed,
        guild: discord.Guild,
        actions: list[discord.AuditLogAction],
        *,
        target_id: int | None = None,
        target_code: str | None = None,
        channel_id: int | None = None,
    ) -> discord.AuditLogEntry | None:
        entry = await self._audit_entry(
            guild,
            actions,
            target_id=target_id,
            target_code=target_code,
            channel_id=channel_id,
        )
        if entry is None:
            return None
        actor = _member_name(entry.user) if entry.user else "*Unknown*"
        embed.add_field(name="Performed By", value=actor, inline=False)
        if entry.reason:
            embed.add_field(name="Audit Reason", value=_clip(entry.reason), inline=False)
        return entry

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if (
            not message.guild
            or not event_enabled(message.guild.id, "message")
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
        await self._add_audit(
            embed,
            message.guild,
            _audit_actions("message_delete"),
            target_id=message.author.id,
            channel_id=message.channel.id,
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
            or not event_enabled(after.guild.id, "message")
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
        if not event_enabled(member.guild.id, "member"):
            return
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
        if not event_enabled(member.guild.id, "member"):
            return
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
        entry = await self._add_audit(
            embed,
            member.guild,
            _audit_actions("kick"),
            target_id=member.id,
        )
        embed.add_field(
            name="Departure",
            value="Kicked" if entry else "Left or removed without audit attribution",
            inline=False,
        )
        await self._send(member.guild, "member", embed)

    @commands.Cog.listener()
    async def on_member_update(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        if not event_enabled(after.guild.id, "member"):
            return
        changes: list[tuple[str, str]] = []
        audit_names: set[str] = set()
        if before.nick != after.nick:
            changes.append(("Nickname", f"{before.nick or '*None*'} -> {after.nick or '*None*'}"))
            audit_names.add("member_update")
        if before.roles != after.roles:
            before_ids = {role.id for role in before.roles}
            after_ids = {role.id for role in after.roles}
            added = [role.mention for role in after.roles if role.id not in before_ids]
            removed = [role.mention for role in before.roles if role.id not in after_ids]
            if added:
                changes.append(("Roles Added", ", ".join(added)))
            if removed:
                changes.append(("Roles Removed", ", ".join(removed)))
            audit_names.add("member_role_update")
        if before.timed_out_until != after.timed_out_until:
            timeout = (
                discord.utils.format_dt(after.timed_out_until, style="R")
                if after.timed_out_until
                else "Removed"
            )
            changes.append(("Timeout", timeout))
            audit_names.add("member_update")
        if before.pending != after.pending:
            changes.append(("Membership Screening Pending", f"{before.pending} -> {after.pending}"))
        if not changes:
            return

        embed = self._embed(
            _title("member_updated", "Member Updated"),
            _color("member_update", SIGNATURE_COLOR_VALUE),
        )
        embed.description = _member_name(after)
        for name, value in changes:
            embed.add_field(name=name, value=_clip(value), inline=False)
        await self._add_audit(
            embed,
            after.guild,
            _audit_actions(*audit_names),
            target_id=after.id,
        )
        await self._send(after.guild, "member", embed)

    @commands.Cog.listener()
    async def on_member_ban(
        self,
        guild: discord.Guild,
        user: discord.User | discord.Member,
    ) -> None:
        if not event_enabled(guild.id, "member"):
            return
        embed = self._embed(
            _title("member_banned", "Member Banned"),
            _color("moderation", DANGER_COLOR_VALUE),
        )
        embed.description = _member_name(user)
        embed.set_thumbnail(url=user.display_avatar.url)
        await self._add_audit(embed, guild, _audit_actions("ban"), target_id=user.id)
        await self._send(guild, "member", embed)

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        if not event_enabled(guild.id, "member"):
            return
        embed = self._embed(
            _title("member_unbanned", "Member Unbanned"),
            _color("success", SUCCESS_COLOR_VALUE),
        )
        embed.description = _member_name(user)
        embed.set_thumbnail(url=user.display_avatar.url)
        await self._add_audit(embed, guild, _audit_actions("unban"), target_id=user.id)
        await self._send(guild, "member", embed)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if not event_enabled(member.guild.id, "voice"):
            return
        changes: list[str] = []
        server_change = False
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
                server_change = server_change or attribute in {"mute", "deaf"}
        if not changes:
            return

        embed = self._embed(
            _title("voice_state_updated", "Voice Activity"),
            _color("voice", SIGNATURE_COLOR_VALUE),
        )
        embed.description = _member_name(member)
        embed.add_field(name="Changes", value=_clip("\n".join(changes)), inline=False)
        if server_change:
            await self._add_audit(
                embed,
                member.guild,
                _audit_actions("member_update"),
                target_id=member.id,
            )
        await self._send(member.guild, "voice", embed)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        if not event_enabled(channel.guild.id, "channel"):
            return
        embed = self._embed(
            _title("channel_created", "Channel Created"),
            _color("channel", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Channel", value=_channel_name(channel))
        embed.add_field(name="Type", value=str(channel.type))
        embed.add_field(name="Category", value=_channel_name(channel.category))
        await self._add_audit(
            embed,
            channel.guild,
            _audit_actions("channel_create"),
            target_id=channel.id,
        )
        await self._send(channel.guild, "channel", embed)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if not event_enabled(channel.guild.id, "channel"):
            return
        embed = self._embed(
            _title("channel_deleted", "Channel Deleted"),
            _color("channel", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Channel", value=f"{channel.name} (`{channel.id}`)")
        embed.add_field(name="Type", value=str(channel.type))
        embed.add_field(name="Category", value=_channel_name(channel.category))
        await self._add_audit(
            embed,
            channel.guild,
            _audit_actions("channel_delete"),
            target_id=channel.id,
        )
        await self._send(channel.guild, "channel", embed)

    @commands.Cog.listener()
    async def on_guild_channel_update(
        self,
        before: discord.abc.GuildChannel,
        after: discord.abc.GuildChannel,
    ) -> None:
        if not event_enabled(after.guild.id, "channel"):
            return
        changes: list[str] = []
        if before.name != after.name:
            changes.append(f"Name: `{before.name}` -> `{after.name}`")
        if before.category != after.category:
            changes.append(
                f"Category: {_channel_name(before.category)} -> "
                f"{_channel_name(after.category)}"
            )
        if before.overwrites != after.overwrites:
            changes.append("Permission overwrites updated")
        for attribute, label, suffix in [
            ("topic", "Topic", ""),
            ("slowmode_delay", "Slow Mode", "s"),
            ("nsfw", "NSFW", ""),
            ("bitrate", "Bitrate", ""),
            ("user_limit", "User Limit", ""),
            ("default_auto_archive_duration", "Auto Archive", "m"),
        ]:
            old_value = getattr(before, attribute, None)
            new_value = getattr(after, attribute, None)
            if old_value != new_value:
                changes.append(f"{label}: `{old_value}{suffix}` -> `{new_value}{suffix}`")
        if not changes:
            return
        embed = self._embed(
            _title("channel_updated", "Channel Updated"),
            _color("channel", SIGNATURE_COLOR_VALUE),
        )
        embed.description = _channel_name(after)
        embed.add_field(name="Changes", value=_clip("\n".join(changes)), inline=False)
        await self._add_audit(
            embed,
            after.guild,
            _audit_actions("channel_update"),
            target_id=after.id,
        )
        await self._send(after.guild, "channel", embed)

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        if not event_enabled(role.guild.id, "role"):
            return
        embed = self._embed(
            _title("role_created", "Role Created"),
            _color("role", SIGNATURE_COLOR_VALUE),
        )
        embed.description = f"{role.mention} (`{role.id}`)"
        embed.add_field(
            name="Permissions",
            value=_clip(", ".join(name for name, enabled in role.permissions if enabled)),
        )
        await self._add_audit(embed, role.guild, _audit_actions("role_create"), target_id=role.id)
        await self._send(role.guild, "role", embed)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        if not event_enabled(role.guild.id, "role"):
            return
        embed = self._embed(
            _title("role_deleted", "Role Deleted"),
            _color("role", SIGNATURE_COLOR_VALUE),
        )
        embed.description = f"{role.name} (`{role.id}`)"
        await self._add_audit(embed, role.guild, _audit_actions("role_delete"), target_id=role.id)
        await self._send(role.guild, "role", embed)

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role) -> None:
        if not event_enabled(after.guild.id, "role"):
            return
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
            changes.append(_permissions_changed(before.permissions, after.permissions))
        if not changes:
            return
        embed = self._embed(
            _title("role_updated", "Role Updated"),
            _color("role", SIGNATURE_COLOR_VALUE),
        )
        embed.description = f"{after.mention} (`{after.id}`)"
        embed.add_field(name="Changes", value=_clip("\n".join(changes)), inline=False)
        await self._add_audit(embed, after.guild, _audit_actions("role_update"), target_id=after.id)
        await self._send(after.guild, "role", embed)

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite) -> None:
        guild = invite.guild
        if not isinstance(guild, discord.Guild) or not event_enabled(guild.id, "invite"):
            return
        embed = self._embed(
            _title("invite_created", "Invite Created"),
            _color("server", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Code", value=f"`{invite.code}`")
        embed.add_field(
            name="Channel",
            value=getattr(invite.channel, "mention", str(invite.channel)),
        )
        embed.add_field(
            name="Expires",
            value=(
                discord.utils.format_dt(invite.expires_at, style="R")
                if invite.expires_at
                else "Never"
            ),
        )
        embed.add_field(name="Maximum Uses", value=str(invite.max_uses or "Unlimited"))
        await self._add_audit(
            embed,
            guild,
            _audit_actions("invite_create"),
            target_code=invite.code,
        )
        await self._send(guild, "server", embed)

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite) -> None:
        guild = invite.guild
        if not isinstance(guild, discord.Guild) or not event_enabled(guild.id, "invite"):
            return
        embed = self._embed(
            _title("invite_deleted", "Invite Deleted"),
            _color("server", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Code", value=f"`{invite.code}`")
        embed.add_field(
            name="Channel",
            value=getattr(invite.channel, "mention", str(invite.channel)),
        )
        await self._add_audit(
            embed,
            guild,
            _audit_actions("invite_delete"),
            target_code=invite.code,
        )
        await self._send(guild, "server", embed)

    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread) -> None:
        if not event_enabled(thread.guild.id, "thread"):
            return
        if (
            thread.created_at
            and discord.utils.utcnow() - thread.created_at > timedelta(seconds=30)
        ):
            return
        embed = self._embed(
            _title("thread_created", "Thread Created"),
            _color("server", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Thread", value=_channel_name(thread))
        embed.add_field(name="Parent", value=_channel_name(thread.parent))
        embed.add_field(name="Owner", value=f"<@{thread.owner_id}>")
        await self._add_audit(
            embed,
            thread.guild,
            _audit_actions("thread_create"),
            target_id=thread.id,
        )
        await self._send(thread.guild, "server", embed)

    @commands.Cog.listener()
    async def on_thread_delete(self, thread: discord.Thread) -> None:
        if not event_enabled(thread.guild.id, "thread"):
            return
        embed = self._embed(
            _title("thread_deleted", "Thread Deleted"),
            _color("server", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Thread", value=f"{thread.name} (`{thread.id}`)")
        embed.add_field(name="Parent", value=_channel_name(thread.parent))
        await self._add_audit(
            embed,
            thread.guild,
            _audit_actions("thread_delete"),
            target_id=thread.id,
        )
        await self._send(thread.guild, "server", embed)

    @commands.Cog.listener()
    async def on_thread_update(self, before: discord.Thread, after: discord.Thread) -> None:
        if not event_enabled(after.guild.id, "thread"):
            return
        changes = []
        for attribute, label in [
            ("name", "Name"),
            ("archived", "Archived"),
            ("locked", "Locked"),
            ("slowmode_delay", "Slow Mode"),
            ("auto_archive_duration", "Auto Archive"),
        ]:
            old_value = getattr(before, attribute, None)
            new_value = getattr(after, attribute, None)
            if old_value != new_value:
                changes.append(f"{label}: `{old_value}` -> `{new_value}`")
        if not changes:
            return
        embed = self._embed(
            _title("thread_updated", "Thread Updated"),
            _color("server", SIGNATURE_COLOR_VALUE),
        )
        embed.description = _channel_name(after)
        embed.add_field(name="Changes", value=_clip("\n".join(changes)), inline=False)
        await self._add_audit(
            embed,
            after.guild,
            _audit_actions("thread_update"),
            target_id=after.id,
        )
        await self._send(after.guild, "server", embed)

    async def _asset_update(
        self,
        guild: discord.Guild,
        before: tuple[discord.Emoji | discord.GuildSticker, ...],
        after: tuple[discord.Emoji | discord.GuildSticker, ...],
        *,
        event_key: str,
        label: str,
        title_key: str,
        audit_prefix: str,
    ) -> None:
        if not event_enabled(guild.id, event_key):
            return
        before_by_id = {item.id: item for item in before}
        after_by_id = {item.id: item for item in after}
        added = [item for item_id, item in after_by_id.items() if item_id not in before_by_id]
        removed = [item for item_id, item in before_by_id.items() if item_id not in after_by_id]
        updated = [
            item
            for item_id, item in after_by_id.items()
            if item_id in before_by_id and item.name != before_by_id[item_id].name
        ]
        if not (added or removed or updated):
            return
        embed = self._embed(
            _title(title_key, f"{label} Updated"),
            _color("server", SIGNATURE_COLOR_VALUE),
        )
        if added:
            embed.add_field(
                name="Added",
                value=_clip(", ".join(f"{item.name} (`{item.id}`)" for item in added)),
                inline=False,
            )
        if removed:
            embed.add_field(
                name="Removed",
                value=_clip(", ".join(f"{item.name} (`{item.id}`)" for item in removed)),
                inline=False,
            )
        if updated:
            embed.add_field(
                name="Renamed",
                value=_clip(
                    ", ".join(
                        f"{before_by_id[item.id].name} -> {item.name}"
                        for item in updated
                    )
                ),
                inline=False,
            )
        action_name = f"{audit_prefix}_{'create' if added else 'delete' if removed else 'update'}"
        target = (added or removed or updated)[0]
        await self._add_audit(embed, guild, _audit_actions(action_name), target_id=target.id)
        await self._send(guild, "server", embed)

    @commands.Cog.listener()
    async def on_guild_emojis_update(
        self,
        guild: discord.Guild,
        before: tuple[discord.Emoji, ...],
        after: tuple[discord.Emoji, ...],
    ) -> None:
        await self._asset_update(
            guild,
            before,
            after,
            event_key="emoji",
            label="Emoji",
            title_key="emojis_updated",
            audit_prefix="emoji",
        )

    @commands.Cog.listener()
    async def on_guild_stickers_update(
        self,
        guild: discord.Guild,
        before: tuple[discord.GuildSticker, ...],
        after: tuple[discord.GuildSticker, ...],
    ) -> None:
        await self._asset_update(
            guild,
            before,
            after,
            event_key="sticker",
            label="Sticker",
            title_key="stickers_updated",
            audit_prefix="sticker",
        )

    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild) -> None:
        if not event_enabled(after.id, "server"):
            return
        changes: list[str] = []
        for attribute, label in [
            ("name", "Name"),
            ("description", "Description"),
            ("verification_level", "Verification Level"),
            ("explicit_content_filter", "Content Filter"),
            ("default_notifications", "Default Notifications"),
            ("preferred_locale", "Preferred Locale"),
            ("afk_timeout", "AFK Timeout"),
        ]:
            old_value = getattr(before, attribute, None)
            new_value = getattr(after, attribute, None)
            if old_value != new_value:
                changes.append(f"{label}: `{old_value}` -> `{new_value}`")
        for attribute, label in [
            ("rules_channel", "Rules Channel"),
            ("system_channel", "System Channel"),
            ("afk_channel", "AFK Channel"),
        ]:
            old_value = getattr(before, attribute, None)
            new_value = getattr(after, attribute, None)
            if old_value != new_value:
                changes.append(f"{label}: {_channel_name(old_value)} -> {_channel_name(new_value)}")
        if before.icon != after.icon:
            changes.append("Server icon updated")
        if before.banner != after.banner:
            changes.append("Server banner updated")
        if not changes:
            return
        embed = self._embed(
            _title("server_updated", "Server Updated"),
            _color("server", SIGNATURE_COLOR_VALUE),
        )
        embed.add_field(name="Changes", value=_clip("\n".join(changes)), inline=False)
        await self._add_audit(embed, after, _audit_actions("guild_update"), target_id=after.id)
        await self._send(after, "server", embed)

    @eventlogs_group.command(name="disable", description="Disable a noisy event log type.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(event=FILTER_CHOICES)
    async def disable_event(
        self,
        interaction: discord.Interaction,
        event: app_commands.Choice[str],
    ) -> None:
        await set_event_filter(
            self.db,
            interaction.guild_id,
            event.value,
            False,
            interaction.user.id,
        )
        await interaction.response.send_message(
            f"{event.name} event logs disabled.",
            ephemeral=True,
        )

    @eventlogs_group.command(name="enable", description="Enable an event log type.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(event=FILTER_CHOICES)
    async def enable_event(
        self,
        interaction: discord.Interaction,
        event: app_commands.Choice[str],
    ) -> None:
        await set_event_filter(
            self.db,
            interaction.guild_id,
            event.value,
            True,
            interaction.user.id,
        )
        await interaction.response.send_message(f"{event.name} event logs enabled.", ephemeral=True)

    @eventlogs_group.command(name="status", description="Show enabled and disabled event logs.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def event_status(self, interaction: discord.Interaction) -> None:
        disabled = disabled_event_filters(interaction.guild_id)
        embed = discord.Embed(title="Event Log Filters", color=SIGNATURE_COLOR)
        embed.add_field(
            name="Enabled",
            value=", ".join(sorted(EVENT_FILTER_KEYS - disabled)) or "*None*",
            inline=False,
        )
        embed.add_field(
            name="Disabled",
            value=", ".join(sorted(disabled)) or "*None*",
            inline=False,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Administrator permission to manage event log filters."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(EventLogging(bot))
