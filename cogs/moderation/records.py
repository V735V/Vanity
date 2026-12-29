import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils.interactions import report_unexpected_error

from . import shared, views

log = logging.getLogger(__name__)


class ModerationRecords(commands.Cog):
    """Commands for viewing and managing moderation records."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    async def _perm_error(self, interaction: discord.Interaction, action: str) -> None:
        await interaction.response.send_message(
            f"You don't have permission to {action}!", ephemeral=True
        )

    @app_commands.command(
        name="history", description="View moderation history for a member"
    )
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(member="The member to look up")
    async def history(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        uid, gid = str(member.id), str(interaction.guild_id)

        async with self.db.execute(
            "SELECT id, reason, moderator_id, timestamp FROM warnings"
            " WHERE user_id = ? AND guild_id = ? ORDER BY timestamp DESC",
            (uid, gid),
        ) as cur:
            warnings = await cur.fetchall()

        async with self.db.execute(
            "SELECT action, reason, moderator_id, timestamp FROM mod_actions"
            " WHERE user_id = ? AND guild_id = ? ORDER BY timestamp DESC",
            (uid, gid),
        ) as cur:
            actions = await cur.fetchall()

        async with self.db.execute(
            "SELECT id, note, moderator_id, timestamp FROM mod_notes"
            " WHERE user_id = ? AND guild_id = ? ORDER BY timestamp DESC",
            (uid, gid),
        ) as cur:
            notes = await cur.fetchall()

        async with self.db.execute(
            """
            SELECT case_number, action, reason, status, created_at
            FROM moderation_cases
            WHERE user_id = ? AND guild_id = ? AND status != 'deleted'
            ORDER BY case_number DESC
            """,
            (uid, gid),
        ) as cur:
            cases = await cur.fetchall()

        def _fmt_mod(mod_id: str) -> str:
            m = interaction.guild.get_member(int(mod_id))
            return m.display_name if m else f"<{mod_id}>"

        embed = discord.Embed(
            title=f"Moderation History — {member.display_name}",
            color=shared.COLOUR_HIST,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(text=f"User ID: {member.id} · Mod-only view")

        if cases:
            lines = [
                f"`#{case_number}` **{action}** [{status.title()}]\n"
                f"  {reason}\n  Created {created_at[:10]}"
                for case_number, action, reason, status, created_at in cases[
                    : shared.HISTORY_ROW_LIMIT
                ]
            ]
            suffix = (
                f" (showing {shared.HISTORY_ROW_LIMIT} of {len(cases)})"
                if len(cases) > shared.HISTORY_ROW_LIMIT
                else ""
            )
            embed.add_field(
                name=f"Cases ({len(cases)}){suffix}",
                value=shared.truncate_field(lines),
                inline=False,
            )
        else:
            embed.add_field(name="Cases", value="No cases on record.", inline=False)

        # Warnings - renumbered sequentially
        if warnings:
            lines = []
            for idx, (w_id, reason, mod_id, ts) in enumerate(
                warnings[: shared.HISTORY_ROW_LIMIT], start=1
            ):
                lines.append(
                    f"`#{idx}` **{reason}**\n  ↳ by {_fmt_mod(mod_id)} · {ts[:10]}"
                )
            suffix = (
                f" (showing {shared.HISTORY_ROW_LIMIT} of {len(warnings)})"
                if len(warnings) > shared.HISTORY_ROW_LIMIT
                else ""
            )
            embed.add_field(
                name=f"Warnings ({len(warnings)}){suffix}",
                value=shared.truncate_field(lines),
                inline=False,
            )
        else:
            embed.add_field(
                name="Warnings", value="No warnings on record.", inline=False
            )

        # Actions - keep as is
        if actions:
            lines = [
                f"**{action}** — {reason}\n  ↳ by {_fmt_mod(mod_id)} · {ts[:10]}"
                for action, reason, mod_id, ts in actions[: shared.HISTORY_ROW_LIMIT]
            ]
            suffix = (
                f" (showing {shared.HISTORY_ROW_LIMIT} of {len(actions)})"
                if len(actions) > shared.HISTORY_ROW_LIMIT
                else ""
            )
            embed.add_field(
                name=f"Actions ({len(actions)}){suffix}",
                value=shared.truncate_field(lines),
                inline=False,
            )
        else:
            embed.add_field(
                name="Actions",
                value="No kicks, bans, or mutes on record.",
                inline=False,
            )

        # Notes - renumbered sequentially
        if notes:
            lines = []
            for idx, (n_id, note, mod_id, ts) in enumerate(
                notes[: shared.HISTORY_ROW_LIMIT], start=1
            ):
                lines.append(f"`#{idx}` {note}\n  ↳ by {_fmt_mod(mod_id)} · {ts[:10]}")
            suffix = (
                f" (showing {shared.HISTORY_ROW_LIMIT} of {len(notes)})"
                if len(notes) > shared.HISTORY_ROW_LIMIT
                else ""
            )
            embed.add_field(
                name=f"Mod Notes ({len(notes)}){suffix} — Staff Only",
                value=shared.truncate_field(lines),
                inline=False,
            )
        else:
            embed.add_field(
                name="Mod Notes — Staff Only", value="No notes on record.", inline=False
            )

        log.info(
            "History viewed for %s by %s in guild %s",
            member.id,
            interaction.user.id,
            interaction.guild_id,
        )

        await interaction.followup.send(embed=embed, ephemeral=True)

    @history.error
    async def history_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "view moderation history")
        else:
            await report_unexpected_error(interaction, error, "view moderation history")

    @app_commands.command(
        name="removewarning", description="Remove an active warning from a member"
    )
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(member="The member to remove a warning from")
    async def removewarning(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        async with self.db.execute(
            "SELECT id, reason, timestamp FROM warnings"
            " WHERE user_id = ? AND guild_id = ? ORDER BY timestamp DESC",
            (str(member.id), str(interaction.guild_id)),
        ) as cur:
            warnings = await cur.fetchall()

        if not warnings:
            await interaction.response.send_message(
                f"{member.mention} has no active warnings to remove.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"Select a warning to remove from {member.mention}:",
            view=views.RemoveWarningView(
                warnings[: shared.HISTORY_ROW_LIMIT], member, self.db
            ),
            ephemeral=True,
        )

    @removewarning.error
    async def removewarning_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "remove warnings")
        else:
            await report_unexpected_error(interaction, error, "remove warnings")

    @app_commands.command(
        name="addnote", description="Add a private moderator note to a member's record"
    )
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(
        member="The member to add a note for",
        note="The note (only visible to moderators)",
    )
    async def addnote(
        self, interaction: discord.Interaction, member: discord.Member, note: str
    ) -> None:
        await self.db.execute(
            "INSERT INTO mod_notes (guild_id, user_id, note, moderator_id)"
            " VALUES (?, ?, ?, ?)",
            (str(interaction.guild_id), str(member.id), note, str(interaction.user.id)),
        )
        await self.db.commit()

        log_embed = discord.Embed(
            title="Mod Note Added",
            color=shared.COLOUR_NOTE,
            timestamp=discord.utils.utcnow(),
        )
        log_embed.add_field(
            name="User", value=f"{member.mention} ({member.id})", inline=False
        )
        log_embed.add_field(name="Note", value=note, inline=False)
        log_embed.add_field(
            name="Added by", value=interaction.user.mention, inline=False
        )
        await shared.send_log(self.bot, log_embed, interaction.guild_id)
        await interaction.response.send_message(
            f"Note added to {member.mention}'s record.", ephemeral=True
        )

    @addnote.error
    async def addnote_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "add notes")
        else:
            await report_unexpected_error(interaction, error, "add notes")

    @app_commands.command(
        name="removenote", description="Remove a moderator note from a member's record"
    )
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(member="The member to remove a note from")
    async def removenote(
        self, interaction: discord.Interaction, member: discord.Member
    ) -> None:
        async with self.db.execute(
            "SELECT id, note, timestamp FROM mod_notes"
            " WHERE user_id = ? AND guild_id = ? ORDER BY timestamp DESC",
            (str(member.id), str(interaction.guild_id)),
        ) as cur:
            notes = await cur.fetchall()

        if not notes:
            await interaction.response.send_message(
                f"{member.mention} has no notes to remove.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"Select a note to remove from {member.mention}'s record:",
            view=views.RemoveNoteView(
                notes[: shared.HISTORY_ROW_LIMIT], member, self.db
            ),
            ephemeral=True,
        )

    @removenote.error
    async def removenote_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await self._perm_error(interaction, "remove notes")
        else:
            await report_unexpected_error(interaction, error, "remove notes")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModerationRecords(bot))
