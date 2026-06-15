from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timezone

import aiosqlite
import discord
from discord import app_commands, ui
from discord.ext import commands

from utils.colors import SIGNATURE_COLOR_VALUE

log = logging.getLogger(__name__)

STICKY_COOLDOWN = 4.0
STICKY_COLOR = SIGNATURE_COLOR_VALUE
STICKY_FOOTER = "Keep the conversation relevant to this channel"
STICKY_MAX_LENGTH = 4_000


def can_manage_channel(
    user: discord.User | discord.Member,
    channel: discord.TextChannel,
) -> bool:
    return (
        isinstance(user, discord.Member)
        and channel.permissions_for(user).manage_messages
    )


class Sticky(commands.Cog):
    """Manage one automatically reposted sticky message per text channel."""

    def __init__(self, bot: commands.Bot, db: aiosqlite.Connection) -> None:
        self.bot = bot
        self.db = db
        self.sticky_cache: dict[int, dict] = {}
        self.locks: dict[int, asyncio.Lock] = {}
        self.last_sticky_time: dict[int, float] = {}
        self._pending_repost: set[int] = set()
        self._bg_tasks: set[asyncio.Task] = set()
        self._permission_notified: set[int] = set()
        self._startup_verified = False

    def _now(self) -> float:
        return datetime.now(timezone.utc).timestamp()

    def _build_embed(self, content: str) -> discord.Embed:
        embed = discord.Embed(
            description=content,
            color=STICKY_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text=STICKY_FOOTER)
        return embed

    def _get_lock(self, channel_id: int) -> asyncio.Lock:
        if channel_id not in self.locks:
            self.locks[channel_id] = asyncio.Lock()
        return self.locks[channel_id]

    def _clear_channel_state(self, channel_id: int) -> None:
        self.sticky_cache.pop(channel_id, None)
        self.last_sticky_time.pop(channel_id, None)
        self.locks.pop(channel_id, None)
        self._pending_repost.discard(channel_id)
        self._permission_notified.discard(channel_id)

    async def cog_load(self) -> None:
        """Load all sticky messages from SQLite into memory."""
        async with self.db.execute(
            "SELECT channel_id, guild_id, message, message_id FROM sticky_messages"
        ) as cursor:
            rows = await cursor.fetchall()

        self.sticky_cache.clear()
        for channel_id, guild_id, message, message_id in rows:
            self.sticky_cache[int(channel_id)] = {
                "guild_id": int(guild_id),
                "message": message,
                "message_id": int(message_id) if message_id else None,
            }
        log.info("Loaded %d sticky message(s).", len(self.sticky_cache))

    async def cog_unload(self) -> None:
        """Cancel pending reposts when the cog is unloaded."""
        for task in self._bg_tasks:
            if not task.done():
                task.cancel()
        self._bg_tasks.clear()

    async def _notify_owner_permission_error(
        self, guild: discord.Guild, channel_id: int
    ) -> None:
        if channel_id in self._permission_notified:
            return
        self._permission_notified.add(channel_id)
        try:
            owner = guild.owner or await guild.fetch_member(guild.owner_id)
            await owner.send(
                "I do not have the required permissions to manage the sticky message "
                f"in <#{channel_id}> on **{guild.name}**. Please check my Send "
                "Messages, Embed Links, and Manage Messages permissions in that channel."
            )
        except (discord.Forbidden, discord.HTTPException):
            log.warning(
                "Could not DM the owner of guild %s about sticky permissions in "
                "channel %s.",
                guild.id,
                channel_id,
            )

    async def _delete_message(
        self,
        channel: discord.TextChannel,
        message_id: int,
    ) -> None:
        try:
            old_message = await channel.fetch_message(message_id)
            await old_message.delete()
        except discord.Forbidden:
            log.error(
                "Missing Manage Messages permission to delete sticky in channel %s "
                "(guild %s).",
                channel.id,
                channel.guild.id,
            )
            await self._notify_owner_permission_error(channel.guild, channel.id)
        except (discord.NotFound, discord.HTTPException):
            pass

    async def _send_sticky(
        self,
        channel: discord.TextChannel,
        content: str,
        old_message_id: int | None = None,
    ) -> int | None:
        try:
            sent = await channel.send(embed=self._build_embed(content))
        except discord.Forbidden:
            log.error(
                "Missing permission to send a sticky in channel %s (guild %s).",
                channel.id,
                channel.guild.id,
            )
            await self._notify_owner_permission_error(channel.guild, channel.id)
            return None
        except discord.HTTPException:
            log.exception("Failed to send sticky in channel %s.", channel.id)
            return None

        try:
            cursor = await self.db.execute(
                """
                UPDATE sticky_messages
                SET message_id = ?
                WHERE channel_id = ? AND guild_id = ?
                """,
                (str(sent.id), str(channel.id), str(channel.guild.id)),
            )
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            log.exception("Failed to persist sticky message ID for channel %s.", channel.id)
            try:
                await sent.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            return None

        if cursor.rowcount == 0:
            try:
                await sent.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            return None

        sticky = self.sticky_cache.get(channel.id)
        if sticky and sticky["guild_id"] == channel.guild.id:
            sticky["message_id"] = sent.id
        self.last_sticky_time[channel.id] = self._now()

        if old_message_id and old_message_id != sent.id:
            await self._delete_message(channel, old_message_id)
        return sent.id

    async def _edit_sticky(
        self,
        channel: discord.TextChannel,
        content: str,
        old_message_id: int | None,
    ) -> bool:
        """Post and persist an edited sticky before deleting the old message."""
        sticky = self.sticky_cache.get(channel.id)
        if sticky is None or sticky["guild_id"] != channel.guild.id:
            return False

        try:
            sent = await channel.send(embed=self._build_embed(content))
        except discord.Forbidden:
            log.error(
                "Missing permission to edit the sticky in channel %s (guild %s).",
                channel.id,
                channel.guild.id,
            )
            await self._notify_owner_permission_error(channel.guild, channel.id)
            return False
        except discord.HTTPException:
            log.exception("Failed to post edited sticky in channel %s.", channel.id)
            return False

        try:
            cursor = await self.db.execute(
                """
                UPDATE sticky_messages
                SET message = ?, message_id = ?
                WHERE channel_id = ? AND guild_id = ?
                """,
                (content, str(sent.id), str(channel.id), str(channel.guild.id)),
            )
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            log.exception("Failed to persist edited sticky in channel %s.", channel.id)
            try:
                await sent.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            return False

        if cursor.rowcount == 0:
            try:
                await sent.delete()
            except (discord.Forbidden, discord.HTTPException):
                pass
            return False

        sticky["message"] = content
        sticky["message_id"] = sent.id
        self.last_sticky_time[channel.id] = self._now()

        if old_message_id and old_message_id != sent.id:
            await self._delete_message(channel, old_message_id)
        return True

    async def _verify_stickies(self) -> None:
        """Repost sticky messages that were deleted while the bot was offline."""
        for channel_id, sticky in list(self.sticky_cache.items()):
            guild = self.bot.get_guild(sticky["guild_id"])
            channel = guild.get_channel(channel_id) if guild else None
            if not isinstance(channel, discord.TextChannel):
                if guild is not None:
                    await self._delete_sticky_record(channel_id, sticky["guild_id"])
                continue

            message_id = sticky.get("message_id")
            if message_id:
                try:
                    await channel.fetch_message(message_id)
                    continue
                except discord.NotFound:
                    pass
                except (discord.Forbidden, discord.HTTPException):
                    log.warning("Could not verify sticky in channel %s.", channel_id)
                    continue

            async with self._get_lock(channel_id):
                await self._send_sticky(channel, sticky["message"])

    async def _delete_sticky_record(self, channel_id: int, guild_id: int) -> bool:
        try:
            cursor = await self.db.execute(
                "DELETE FROM sticky_messages WHERE channel_id = ? AND guild_id = ?",
                (str(channel_id), str(guild_id)),
            )
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            log.exception("Failed to remove sticky record for channel %s.", channel_id)
            return False
        if cursor.rowcount == 0:
            return False
        self._clear_channel_state(channel_id)
        return True

    async def _schedule_repost(self, channel: discord.TextChannel) -> None:
        """Wait for the channel cooldown, then post the latest sticky."""
        channel_id = channel.id
        if channel_id in self._pending_repost:
            return

        self._pending_repost.add(channel_id)
        try:
            elapsed = self._now() - self.last_sticky_time.get(channel_id, 0)
            await asyncio.sleep(max(0.0, STICKY_COOLDOWN - elapsed))

            async with self._get_lock(channel_id):
                sticky = self.sticky_cache.get(channel_id)
                if sticky and sticky["guild_id"] == channel.guild.id:
                    await self._send_sticky(
                        channel,
                        sticky["message"],
                        sticky.get("message_id"),
                    )
        finally:
            self._pending_repost.discard(channel_id)

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self._startup_verified:
            return
        self._startup_verified = True
        await self._verify_stickies()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if not message.guild or message.author.bot:
            return
        if not isinstance(message.channel, discord.TextChannel):
            return

        channel_id = message.channel.id
        sticky = self.sticky_cache.get(channel_id)
        if not sticky or sticky["guild_id"] != message.guild.id:
            return

        lock = self._get_lock(channel_id)
        elapsed = self._now() - self.last_sticky_time.get(channel_id, 0)
        if lock.locked() or elapsed < STICKY_COOLDOWN:
            task = asyncio.create_task(self._schedule_repost(message.channel))
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
            return

        async with lock:
            sticky = self.sticky_cache.get(channel_id)
            if sticky:
                await self._send_sticky(
                    message.channel,
                    sticky["message"],
                    sticky.get("message_id"),
                )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        sticky = self.sticky_cache.get(channel.id)
        if not sticky or sticky["guild_id"] != channel.guild.id:
            return
        async with self._get_lock(channel.id):
            await self._delete_sticky_record(channel.id, channel.guild.id)

    class StickyModal(ui.Modal, title="Set Sticky Message"):
        message_input = ui.TextInput(
            label="Sticky Message",
            style=discord.TextStyle.paragraph,
            placeholder="You can use **bold**, *italic*, new lines, and bullet lists.",
            required=True,
            min_length=1,
            max_length=STICKY_MAX_LENGTH,
        )

        def __init__(self, cog: Sticky, channel: discord.TextChannel) -> None:
            super().__init__()
            self.cog = cog
            self.channel = channel

        async def on_submit(self, interaction: discord.Interaction) -> None:
            await interaction.response.defer(ephemeral=True)
            if not can_manage_channel(interaction.user, self.channel):
                await interaction.followup.send(
                    "You need Manage Messages permission in the selected channel.",
                    ephemeral=True,
                )
                return

            content = self.message_input.value.strip()
            if not content:
                await interaction.followup.send(
                    "The sticky message cannot be empty.",
                    ephemeral=True,
                )
                return

            try:
                await self.cog.db.execute(
                    """
                    INSERT INTO sticky_messages
                        (channel_id, guild_id, message, created_by)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        str(self.channel.id),
                        str(interaction.guild_id),
                        content,
                        str(interaction.user.id),
                    ),
                )
                await self.cog.db.commit()
            except sqlite3.IntegrityError:
                await self.cog.db.rollback()
                await interaction.followup.send(
                    f"A sticky message already exists in {self.channel.mention}. "
                    "Use /editsticky or /removesticky.",
                    ephemeral=True,
                )
                return
            except Exception:
                await self.cog.db.rollback()
                log.exception("Failed to create sticky in channel %s.", self.channel.id)
                await interaction.followup.send(
                    "A database error occurred. Please try again.",
                    ephemeral=True,
                )
                return

            self.cog.sticky_cache[self.channel.id] = {
                "guild_id": interaction.guild_id,
                "message": content,
                "message_id": None,
            }
            message_id = await self.cog._send_sticky(self.channel, content)
            if message_id is None:
                try:
                    await self.cog.db.execute(
                        """
                        DELETE FROM sticky_messages
                        WHERE channel_id = ? AND guild_id = ?
                        """,
                        (str(self.channel.id), str(interaction.guild_id)),
                    )
                    await self.cog.db.commit()
                except Exception:
                    await self.cog.db.rollback()
                    log.exception(
                        "Failed to clean up sticky in channel %s.",
                        self.channel.id,
                    )
                self.cog._clear_channel_state(self.channel.id)
                await interaction.followup.send(
                    "I could not post the sticky message. Check my channel permissions.",
                    ephemeral=True,
                )
                return

            await interaction.followup.send(
                f"Sticky message set in {self.channel.mention}.",
                ephemeral=True,
            )

        async def on_error(
            self, interaction: discord.Interaction, error: Exception
        ) -> None:
            log.exception("Sticky modal failed: %s", error)
            message = "Something went wrong while setting the sticky message."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)

    class EditStickyModal(ui.Modal):
        def __init__(
            self,
            cog: Sticky,
            channel: discord.TextChannel,
            existing_message: str,
        ) -> None:
            super().__init__(title="Edit Sticky Message")
            self.cog = cog
            self.channel = channel
            self.message_input = ui.TextInput(
                label="Sticky Message",
                style=discord.TextStyle.paragraph,
                placeholder="You can use **bold**, *italic*, new lines, and bullet lists.",
                default=existing_message,
                required=True,
                min_length=1,
                max_length=STICKY_MAX_LENGTH,
            )
            self.add_item(self.message_input)

        async def on_submit(self, interaction: discord.Interaction) -> None:
            await interaction.response.defer(ephemeral=True)
            if not can_manage_channel(interaction.user, self.channel):
                await interaction.followup.send(
                    "You need Manage Messages permission in the selected channel.",
                    ephemeral=True,
                )
                return

            content = self.message_input.value.strip()
            if not content:
                await interaction.followup.send(
                    "The sticky message cannot be empty.",
                    ephemeral=True,
                )
                return

            async with self.cog._get_lock(self.channel.id):
                sticky = self.cog.sticky_cache.get(self.channel.id)
                if not sticky or sticky["guild_id"] != interaction.guild_id:
                    await interaction.followup.send(
                        f"No sticky message found in {self.channel.mention}.",
                        ephemeral=True,
                    )
                    return
                if content == sticky["message"]:
                    await interaction.followup.send(
                        "The sticky message was not changed.",
                        ephemeral=True,
                    )
                    return

                success = await self.cog._edit_sticky(
                    self.channel,
                    content,
                    sticky.get("message_id"),
                )

            if not success:
                await interaction.followup.send(
                    "I could not update the sticky message. The existing sticky was kept.",
                    ephemeral=True,
                )
                return
            await interaction.followup.send(
                f"Sticky message updated in {self.channel.mention}.",
                ephemeral=True,
            )

        async def on_error(
            self, interaction: discord.Interaction, error: Exception
        ) -> None:
            log.exception("Edit sticky modal failed: %s", error)
            message = "Something went wrong while editing the sticky message."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)

    @app_commands.command(
        name="addsticky",
        description="Set a sticky message in a channel.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.describe(channel="The channel where the sticky will be set")
    async def sticky_set(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        if not can_manage_channel(interaction.user, channel):
            await interaction.response.send_message(
                "You need Manage Messages permission in the selected channel.",
                ephemeral=True,
            )
            return
        sticky = self.sticky_cache.get(channel.id)
        if sticky and sticky["guild_id"] == interaction.guild_id:
            await interaction.response.send_message(
                f"A sticky message already exists in {channel.mention}. "
                "Use /editsticky or /removesticky.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(self.StickyModal(self, channel))

    @app_commands.command(
        name="editsticky",
        description="Edit a channel's sticky message.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.describe(channel="The channel whose sticky will be edited")
    async def sticky_edit(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        if not can_manage_channel(interaction.user, channel):
            await interaction.response.send_message(
                "You need Manage Messages permission in the selected channel.",
                ephemeral=True,
            )
            return
        sticky = self.sticky_cache.get(channel.id)
        if not sticky or sticky["guild_id"] != interaction.guild_id:
            await interaction.response.send_message(
                f"No sticky message found in {channel.mention}. Use /addsticky first.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            self.EditStickyModal(self, channel, sticky["message"])
        )

    @app_commands.command(
        name="removesticky",
        description="Remove a sticky message from a channel.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    @app_commands.describe(channel="The channel to remove the sticky from")
    async def sticky_remove(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        if not can_manage_channel(interaction.user, channel):
            await interaction.response.send_message(
                "You need Manage Messages permission in the selected channel.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        async with self._get_lock(channel.id):
            sticky = self.sticky_cache.get(channel.id)
            if not sticky or sticky["guild_id"] != interaction.guild_id:
                await interaction.followup.send(
                    f"No sticky message found in {channel.mention}.",
                    ephemeral=True,
                )
                return
            if not await self._delete_sticky_record(channel.id, interaction.guild_id):
                await interaction.followup.send(
                    "A database error occurred. Please try again.",
                    ephemeral=True,
                )
                return
            if sticky.get("message_id"):
                await self._delete_message(channel, sticky["message_id"])
        await interaction.followup.send(
            f"Sticky message removed from {channel.mention}.",
            ephemeral=True,
        )

    @app_commands.command(
        name="stickylist",
        description="List all active sticky messages in this server.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def sticky_list(self, interaction: discord.Interaction) -> None:
        stickies = [
            f"- <#{channel_id}>"
            for channel_id, data in self.sticky_cache.items()
            if data["guild_id"] == interaction.guild_id
        ]
        if not stickies:
            await interaction.response.send_message(
                "No active sticky messages in this server.",
                ephemeral=True,
            )
            return

        description = "\n".join(stickies)
        if len(description) > 4_096:
            description = f"{description[:4_090]}\n..."
        embed = discord.Embed(
            title="Active Sticky Messages",
            description=description,
            color=STICKY_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text=f"Total: {len(stickies)}")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Sticky(bot, bot.db))
