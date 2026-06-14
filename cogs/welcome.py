from __future__ import annotations

import logging
import sqlite3

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import SIGNATURE_COLOR

log = logging.getLogger(__name__)

WELCOME_MESSAGE_MAX_LENGTH = 2_000
WELCOME_COLOR = SIGNATURE_COLOR
PLACEHOLDER_HELP = (
    "Available placeholders: {member_name}, {member_mention}, "
    "{server_name}, {member_count}"
)


async def get_welcome_message(
    db: aiosqlite.Connection, guild_id: int | str
) -> str | None:
    async with db.execute(
        "SELECT message FROM welcome_messages WHERE guild_id = ?",
        (str(guild_id),),
    ) as cursor:
        row = await cursor.fetchone()
    return row[0] if row else None


def render_welcome_message(template: str, member: discord.Member) -> str:
    """Replace supported placeholders without changing other braces."""
    guild = member.guild
    replacements = {
        "{member_name}": member.display_name,
        "{member_mention}": member.mention,
        "{server_name}": guild.name,
        "{member_count}": str(guild.member_count or len(guild.members)),
    }
    message = template
    for placeholder, value in replacements.items():
        message = message.replace(placeholder, value)
    if len(message) <= WELCOME_MESSAGE_MAX_LENGTH:
        return message
    return f"{message[:WELCOME_MESSAGE_MAX_LENGTH - 3]}..."


def create_preview_embed(template: str, member: discord.Member) -> discord.Embed:
    embed = discord.Embed(
        title="Welcome Message Preview",
        description=render_welcome_message(template, member),
        color=WELCOME_COLOR,
    )
    embed.set_footer(text=PLACEHOLDER_HELP)
    return embed


class WelcomeMessageModal(discord.ui.Modal):
    def __init__(
        self,
        db: aiosqlite.Connection,
        *,
        existing_message: str | None = None,
    ) -> None:
        self.db = db
        self.is_edit = existing_message is not None
        super().__init__(
            title="Edit Welcome Message" if self.is_edit else "Set Welcome Message"
        )

        self.message_input = discord.ui.TextInput(
            label="Welcome message",
            style=discord.TextStyle.paragraph,
            placeholder="Welcome {member_mention} to {server_name}!",
            default=existing_message,
            min_length=1,
            max_length=WELCOME_MESSAGE_MAX_LENGTH,
            required=True,
        )
        self.add_item(self.message_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        message = self.message_input.value.strip()
        if not message:
            await interaction.response.send_message(
                "The welcome message cannot be empty.",
                ephemeral=True,
            )
            return

        guild_id = str(interaction.guild_id)
        user_id = str(interaction.user.id)

        if self.is_edit:
            cursor = await self.db.execute(
                """
                UPDATE welcome_messages
                SET message = ?, updated_by = ?, updated_at = CURRENT_TIMESTAMP
                WHERE guild_id = ?
                """,
                (message, user_id, guild_id),
            )
            await self.db.commit()
            if cursor.rowcount == 0:
                await interaction.response.send_message(
                    "This server no longer has a welcome message. Use /setwelcome.",
                    ephemeral=True,
                )
                return
            success_message = "The welcome message has been updated."
        else:
            try:
                await self.db.execute(
                    """
                    INSERT INTO welcome_messages (guild_id, message, updated_by)
                    VALUES (?, ?, ?)
                    """,
                    (guild_id, message, user_id),
                )
                await self.db.commit()
            except sqlite3.IntegrityError:
                await self.db.rollback()
                await interaction.response.send_message(
                    "This server already has a welcome message. Use /editwelcome.",
                    ephemeral=True,
                )
                return
            success_message = "The welcome message has been set."

        await interaction.response.send_message(
            success_message,
            embed=create_preview_embed(message, interaction.user),
            ephemeral=True,
        )

    async def on_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        log.exception("Failed to save welcome message: %s", error)
        message = "Something went wrong while saving the welcome message."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot, db: aiosqlite.Connection) -> None:
        self.bot = bot
        self.db = db

    async def _send_welcome(self, member: discord.Member) -> None:
        template = await get_welcome_message(self.db, member.guild.id)
        if template is None:
            return

        try:
            await member.send(render_welcome_message(template, member))
        except discord.Forbidden:
            log.warning(
                "Could not DM welcome message to %s because DMs are closed.",
                member,
            )
        except discord.HTTPException as exc:
            log.error("Failed to send welcome DM to %s: %s", member, exc)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self._send_welcome(member)

    @app_commands.command(
        name="setwelcome",
        description="Set the welcome message sent to new members.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setwelcome(self, interaction: discord.Interaction) -> None:
        if await get_welcome_message(self.db, interaction.guild_id) is not None:
            await interaction.response.send_message(
                "This server already has a welcome message. Use /editwelcome.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(WelcomeMessageModal(self.db))

    @app_commands.command(
        name="editwelcome",
        description="Edit this server's welcome message.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def editwelcome(self, interaction: discord.Interaction) -> None:
        message = await get_welcome_message(self.db, interaction.guild_id)
        if message is None:
            await interaction.response.send_message(
                "This server does not have a welcome message. Use /setwelcome.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            WelcomeMessageModal(self.db, existing_message=message)
        )

    @app_commands.command(
        name="showwelcome",
        description="Preview this server's welcome message.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def showwelcome(self, interaction: discord.Interaction) -> None:
        message = await get_welcome_message(self.db, interaction.guild_id)
        if message is None:
            await interaction.response.send_message(
                "This server does not have a welcome message. Use /setwelcome.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=create_preview_embed(message, interaction.user),
            ephemeral=True,
        )

    @app_commands.command(
        name="removewelcome",
        description="Remove this server's welcome message.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def removewelcome(self, interaction: discord.Interaction) -> None:
        cursor = await self.db.execute(
            "DELETE FROM welcome_messages WHERE guild_id = ?",
            (str(interaction.guild_id),),
        )
        await self.db.commit()
        if cursor.rowcount == 0:
            await interaction.response.send_message(
                "This server does not have a welcome message.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            "The welcome message has been removed.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Welcome(bot, bot.db))
