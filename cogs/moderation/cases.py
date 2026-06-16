from __future__ import annotations

from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.cases import (
    ModerationCase,
    create_case,
    delete_case,
    get_case,
    list_cases,
    update_case,
)
from utils.colors import DANGER_COLOR, SIGNATURE_COLOR

from . import shared


APPEAL_STATUS_CHOICES = [
    app_commands.Choice(name="Not applicable", value="not_applicable"),
    app_commands.Choice(name="Eligible", value="eligible"),
    app_commands.Choice(name="Pending", value="pending"),
    app_commands.Choice(name="Approved", value="approved"),
    app_commands.Choice(name="Denied", value="denied"),
]

CASE_STATUS_CHOICES = [
    app_commands.Choice(name="Open", value="open"),
    app_commands.Choice(name="Resolved", value="resolved"),
]

CASE_SEARCH_STATUS_CHOICES = [
    *CASE_STATUS_CHOICES,
    app_commands.Choice(name="Deleted", value="deleted"),
]


def _clip(value: str | None, limit: int = 1024) -> str:
    if not value:
        return "*None*"
    return value if len(value) <= limit else f"{value[: limit - 3]}..."


def _discord_time(value: str | None) -> str:
    if not value:
        return "*None*"
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return discord.utils.format_dt(parsed, style="F")


def _status_label(value: str) -> str:
    return value.replace("_", " ").title()


def _add_case_fields(embed: discord.Embed, records: list[ModerationCase]) -> None:
    for record in records:
        embed.add_field(
            name=f"#{record.case_number} | {record.action}",
            value=(
                f"Member: <@{record.user_id}> (`{record.user_id}`)\n"
                f"Status: {_status_label(record.status)}\n"
                f"Reason: {_clip(record.reason, 280)}\n"
                f"Created: {_discord_time(record.created_at)}"
            ),
            inline=False,
        )


class ModerationCases(commands.Cog):
    """View and maintain numbered moderation cases."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    @app_commands.command(
        name="startcase",
        description="Open a manual moderation case for a member.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(
        member="The member this case concerns",
        action="The action or issue being documented",
        reason="Why this case is being opened",
        evidence="Optional evidence or context",
        notes="Optional private staff notes",
        appeal_status="Set whether the case can be appealed",
    )
    @app_commands.choices(appeal_status=APPEAL_STATUS_CHOICES)
    async def start_case(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        action: str,
        reason: str,
        evidence: str | None = None,
        notes: str | None = None,
        appeal_status: app_commands.Choice[str] | None = None,
    ) -> None:
        action = action.strip()
        reason = reason.strip()
        if not action or not reason:
            await interaction.response.send_message(
                "Action and reason cannot be empty.",
                ephemeral=True,
            )
            return

        case_number = await create_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=member.id,
            action=action,
            reason=reason,
            moderator_id=interaction.user.id,
            evidence=evidence.strip() if evidence else None,
            notes=notes.strip() if notes else None,
            appeal_status=(
                appeal_status.value if appeal_status is not None else "not_applicable"
            ),
        )

        embed = discord.Embed(
            title="Moderation Case Opened",
            description=f"Case `#{case_number}` was opened for {member.mention}.",
            color=SIGNATURE_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Action", value=_clip(action), inline=False)
        embed.add_field(name="Reason", value=_clip(reason), inline=False)
        embed.add_field(name="Opened By", value=interaction.user.mention, inline=False)
        await shared.send_log(self.bot, embed, interaction.guild_id)
        await interaction.response.send_message(
            f"Case `#{case_number}` opened for {member.mention}.",
            ephemeral=True,
        )

    @app_commands.command(name="case", description="View a moderation case.")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(case_number="The server case number to view")
    async def view_case(
        self,
        interaction: discord.Interaction,
        case_number: app_commands.Range[int, 1],
    ) -> None:
        record = await get_case(self.db, interaction.guild_id, case_number)
        if record is None:
            await interaction.response.send_message(
                f"Case `#{case_number}` was not found.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title=f"Moderation Case #{record.case_number}",
            color=SIGNATURE_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Member", value=f"<@{record.user_id}> (`{record.user_id}`)")
        embed.add_field(name="Moderator", value=f"<@{record.moderator_id}>")
        embed.add_field(name="Action", value=record.action)
        embed.add_field(name="Status", value=record.status.replace("_", " ").title())
        embed.add_field(
            name="Appeal",
            value=record.appeal_status.replace("_", " ").title(),
        )
        embed.add_field(name="Expires", value=_discord_time(record.expires_at))
        embed.add_field(name="Reason", value=_clip(record.reason), inline=False)
        embed.add_field(name="Evidence", value=_clip(record.evidence), inline=False)
        embed.add_field(name="Notes", value=_clip(record.notes), inline=False)
        embed.add_field(name="Created", value=_discord_time(record.created_at))
        embed.add_field(name="Last Updated", value=_discord_time(record.updated_at))
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="casesearch",
        description="Search moderation cases by member, status, or action.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(
        member="Only show cases for this member",
        status="Only show cases with this status",
        action="Only show cases matching this action text",
    )
    @app_commands.choices(status=CASE_SEARCH_STATUS_CHOICES)
    async def case_search(
        self,
        interaction: discord.Interaction,
        member: discord.Member | None = None,
        status: app_commands.Choice[str] | None = None,
        action: str | None = None,
    ) -> None:
        action_filter = action.strip() if action else ""
        if member is None and status is None and not action_filter:
            await interaction.response.send_message(
                "Choose at least one filter: member, status, or action.",
                ephemeral=True,
            )
            return

        records = await list_cases(
            self.db,
            interaction.guild_id,
            user_id=member.id if member else None,
            status=status.value if status else None,
            action=action_filter,
        )
        if not records:
            await interaction.response.send_message(
                "No matching cases were found in this server.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Case Search Results",
            description=f"Showing {len(records)} matching case(s).",
            color=SIGNATURE_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        _add_case_fields(embed, records)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="opencases", description="Show open moderation cases.")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    async def open_cases(self, interaction: discord.Interaction) -> None:
        records = await list_cases(self.db, interaction.guild_id, status="open")
        if not records:
            await interaction.response.send_message(
                "No open moderation cases were found in this server.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Open Moderation Cases",
            description=f"Showing {len(records)} open case(s).",
            color=SIGNATURE_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        _add_case_fields(embed, records)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="editcase", description="Edit a moderation case.")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(
        case_number="The server case number to edit",
        reason="Replace the recorded reason",
        evidence="Replace the evidence or context",
        notes="Replace the private staff notes",
        appeal_status="Update the appeal status",
        status="Mark the case open or resolved",
        clear_evidence="Remove existing evidence",
        clear_notes="Remove existing notes",
    )
    @app_commands.choices(
        appeal_status=APPEAL_STATUS_CHOICES,
        status=CASE_STATUS_CHOICES,
    )
    async def edit_case(
        self,
        interaction: discord.Interaction,
        case_number: app_commands.Range[int, 1],
        reason: str | None = None,
        evidence: str | None = None,
        notes: str | None = None,
        appeal_status: app_commands.Choice[str] | None = None,
        status: app_commands.Choice[str] | None = None,
        clear_evidence: bool = False,
        clear_notes: bool = False,
    ) -> None:
        if evidence is not None and clear_evidence:
            await interaction.response.send_message(
                "Choose either new evidence or clear evidence, not both.",
                ephemeral=True,
            )
            return
        if notes is not None and clear_notes:
            await interaction.response.send_message(
                "Choose either new notes or clear notes, not both.",
                ephemeral=True,
            )
            return

        changes: dict[str, str | None] = {}
        if reason is not None:
            changes["reason"] = reason
        if evidence is not None or clear_evidence:
            changes["evidence"] = evidence
        if notes is not None or clear_notes:
            changes["notes"] = notes
        if appeal_status is not None:
            changes["appeal_status"] = appeal_status.value
        if status is not None:
            changes["status"] = status.value
        if not changes:
            await interaction.response.send_message(
                "Choose at least one field to update.",
                ephemeral=True,
            )
            return

        updated = await update_case(
            self.db,
            interaction.guild_id,
            case_number,
            changes,
        )
        if not updated:
            await interaction.response.send_message(
                f"Case `#{case_number}` was not found.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Moderation Case Updated",
            description=f"Case `#{case_number}` was updated by {interaction.user.mention}.",
            color=SIGNATURE_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(
            name="Changed Fields",
            value=", ".join(field.replace("_", " ").title() for field in changes),
            inline=False,
        )
        await shared.send_log(self.bot, embed, interaction.guild_id)
        await interaction.response.send_message(
            f"Case `#{case_number}` updated.",
            ephemeral=True,
        )

    @app_commands.command(
        name="deletecase",
        description="Soft delete a moderation case while preserving its audit trail.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(
        case_number="The server case number to delete",
        reason="Why this case is being deleted",
    )
    async def delete_case_command(
        self,
        interaction: discord.Interaction,
        case_number: app_commands.Range[int, 1],
        reason: str,
    ) -> None:
        deleted = await delete_case(
            self.db,
            interaction.guild_id,
            case_number,
            interaction.user.id,
            reason,
        )
        if not deleted:
            await interaction.response.send_message(
                f"Case `#{case_number}` was not found.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Moderation Case Deleted",
            description=f"Case `#{case_number}` was soft deleted.",
            color=DANGER_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Reason", value=_clip(reason), inline=False)
        embed.add_field(name="Deleted By", value=interaction.user.mention, inline=False)
        await shared.send_log(self.bot, embed, interaction.guild_id)
        await interaction.response.send_message(
            f"Case `#{case_number}` deleted. Its audit trail was preserved.",
            ephemeral=True,
        )

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You do not have permission to manage moderation cases."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModerationCases(bot))
