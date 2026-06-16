from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import SIGNATURE_COLOR
from utils.reason_presets import (
    MAX_PRESET_NAME_LENGTH,
    MAX_REASON_LENGTH,
    delete_reason_preset,
    list_reason_presets,
    normalize_preset_name,
    save_reason_preset,
)


def _clip(value: str, limit: int = 350) -> str:
    return value if len(value) <= limit else f"{value[: limit - 3]}..."


class ReasonPresets(commands.Cog):
    """Manage reusable moderation reason presets."""

    reasonpreset_group = app_commands.Group(
        name="reasonpreset",
        description="Manage saved moderation reasons.",
        default_permissions=discord.Permissions(moderate_members=True),
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self):
        return self.bot.db

    @reasonpreset_group.command(name="add", description="Add or update a reason preset.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(
        name=f"Preset name, up to {MAX_PRESET_NAME_LENGTH} characters",
        reason=f"Saved moderation reason, up to {MAX_REASON_LENGTH} characters",
    )
    async def add_reason_preset(
        self,
        interaction: discord.Interaction,
        name: str,
        reason: str,
    ) -> None:
        try:
            saved_name = await save_reason_preset(
                self.db,
                interaction.guild_id,
                name,
                reason,
                interaction.user.id,
            )
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return

        await interaction.response.send_message(
            f"Reason preset `{saved_name}` saved for this server.",
            ephemeral=True,
        )

    @reasonpreset_group.command(name="list", description="List saved reason presets.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    async def list_reason_presets_command(
        self,
        interaction: discord.Interaction,
    ) -> None:
        presets = await list_reason_presets(self.db, interaction.guild_id)
        if not presets:
            await interaction.response.send_message(
                "No reason presets are saved for this server.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Reason Presets",
            description=f"{len(presets)} saved preset(s) for this server.",
            color=SIGNATURE_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        for preset in presets[:15]:
            embed.add_field(
                name=f"`{preset.name}`",
                value=_clip(preset.reason),
                inline=False,
            )
        if len(presets) > 15:
            embed.set_footer(text=f"Showing 15 of {len(presets)} preset(s)")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @reasonpreset_group.command(name="remove", description="Remove a reason preset.")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(name="The preset name to remove")
    async def remove_reason_preset(
        self,
        interaction: discord.Interaction,
        name: str,
    ) -> None:
        try:
            normalized_name = normalize_preset_name(name)
            removed = await delete_reason_preset(
                self.db,
                interaction.guild_id,
                normalized_name,
            )
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return

        if not removed:
            await interaction.response.send_message(
                f"Reason preset `{normalized_name}` was not found in this server.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"Reason preset `{normalized_name}` removed from this server.",
            ephemeral=True,
        )

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            message = "You need Moderate Members permission to manage reason presets."
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ReasonPresets(bot))
