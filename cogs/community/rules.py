from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands
import aiosqlite

from utils.colors import SIGNATURE_COLOR
from utils.server_settings import get_rules_channel_id

async def get_allowed_roles(db: aiosqlite.Connection, guild_id: str) -> set[int]:
    async with db.execute(
        "SELECT role_id FROM rule_allowed_roles WHERE guild_id = ?",
        (guild_id,),
    ) as cursor:
        rows = await cursor.fetchall()
    return {row[0] for row in rows}


async def has_rule_permission(db: aiosqlite.Connection, member: discord.Member) -> bool:
    guild_id = str(member.guild.id)
    allowed = await get_allowed_roles(db, guild_id)
    if not allowed:
        return member.guild_permissions.administrator
    return any(r.id in allowed for r in member.roles)


class Rules(commands.Cog):
    def __init__(self, bot: commands.Bot, db: aiosqlite.Connection) -> None:
        self.bot = bot
        self.db = db

    @app_commands.command(name="rule", description="Fetch and send a server rule.")
    @app_commands.describe(number="Rule number")
    @app_commands.guild_only()
    async def rule(self, interaction: discord.Interaction, number: int) -> None:
        if not await has_rule_permission(self.db, interaction.user):
            await interaction.response.send_message(
                "You do not have permission to use this command.", ephemeral=True
            )
            return
        guild_id = str(interaction.guild.id)
        async with self.db.execute(
            "SELECT rule_number, rule_text FROM rules WHERE rule_number = ? AND guild_id = ?",
            (number, guild_id),
        ) as cursor:
            row = await cursor.fetchone()
        if not row:
            await interaction.response.send_message(
                f"Rule {number} does not exist.", ephemeral=True
            )
            return

        embed = discord.Embed(
            title="Server Rules",
            description=f"{row[0]}. {row[1]}",
            color=SIGNATURE_COLOR,
        )
        rules_channel_id = get_rules_channel_id(interaction.guild.id)
        if rules_channel_id and interaction.guild.get_channel(rules_channel_id):
            embed.url = (
                f"https://discord.com/channels/{interaction.guild.id}/{rules_channel_id}"
            )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="addrule", description="Add a new server rule.")
    @app_commands.describe(number="Rule number", text="The rule text")
    @app_commands.guild_only()
    async def addrule(
        self,
        interaction: discord.Interaction,
        number: int,
        text: str,
    ) -> None:
        if not await has_rule_permission(self.db, interaction.user):
            await interaction.response.send_message("You do not have permission.", ephemeral=True)
            return
        guild_id = str(interaction.guild.id)
        added_by = str(interaction.user.id)
        try:
            await self.db.execute(
                "INSERT INTO rules (rule_number, rule_text, guild_id, added_by)"
                " VALUES (?, ?, ?, ?)",
                (number, text, guild_id, added_by),
            )
            await self.db.commit()
            await interaction.response.send_message(
                f"Rule {number} has been added.", ephemeral=True
            )
        except Exception:
            await interaction.response.send_message(
                f"Rule {number} already exists. Use /editrule to update it.", ephemeral=True
            )

    @app_commands.command(name="editrule", description="Edit an existing server rule.")
    @app_commands.describe(number="Rule number to edit", text="The new rule text")
    @app_commands.guild_only()
    async def editrule(
        self,
        interaction: discord.Interaction,
        number: int,
        text: str,
    ) -> None:
        if not await has_rule_permission(self.db, interaction.user):
            await interaction.response.send_message("You do not have permission.", ephemeral=True)
            return
        guild_id = str(interaction.guild.id)
        async with self.db.execute(
            "SELECT id FROM rules WHERE rule_number = ? AND guild_id = ?",
            (number, guild_id),
        ) as cursor:
            row = await cursor.fetchone()
        if not row:
            await interaction.response.send_message(
                f"Rule {number} does not exist. Use /addrule to create it.", ephemeral=True
            )
            return
        await self.db.execute(
            "UPDATE rules SET rule_text = ? WHERE rule_number = ? AND guild_id = ?",
            (text, number, guild_id),
        )
        await self.db.commit()
        await interaction.response.send_message(
            f"Rule {number} has been updated.", ephemeral=True
        )

    @app_commands.command(
        name="setrulerole",
        description="Set a role that is allowed to use rule commands.",
    )
    @app_commands.describe(role="The role to allow")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def setrulerole(
        self,
        interaction: discord.Interaction,
        role: discord.Role,
    ) -> None:
        guild_id = str(interaction.guild.id)
        await self.db.execute(
            "INSERT OR IGNORE INTO rule_allowed_roles (guild_id, role_id) VALUES (?, ?)",
            (guild_id, role.id),
        )
        await self.db.commit()
        await interaction.response.send_message(
            f"{role.name} can now use rule commands.", ephemeral=True
        )

    @app_commands.command(
        name="removerulerole",
        description="Remove a role from rule command access.",
    )
    @app_commands.describe(role="The role to remove")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def removerulerole(
        self,
        interaction: discord.Interaction,
        role: discord.Role,
    ) -> None:
        guild_id = str(interaction.guild.id)
        await self.db.execute(
            "DELETE FROM rule_allowed_roles WHERE guild_id = ? AND role_id = ?",
            (guild_id, role.id),
        )
        await self.db.commit()
        await interaction.response.send_message(
            f"{role.name} has been removed from rule command access.", ephemeral=True
        )

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Administrator permission to manage rule roles."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    db = bot.db
    await bot.add_cog(Rules(bot, db))
