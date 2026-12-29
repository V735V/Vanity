from __future__ import annotations

import logging

import discord
from discord import app_commands

log = logging.getLogger(__name__)


async def report_unexpected_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
    action: str,
) -> None:
    """Log an unhandled command error and tell the user that it failed.

    discord.py stays silent about errors in commands that have their own error
    handler, so those handlers must report anything they do not recognise.
    """
    original = getattr(error, "original", error)
    log.error(
        "Unexpected error while trying to %s in guild %s",
        action,
        interaction.guild_id,
        exc_info=original,
    )
    message = f"Something went wrong while trying to {action}. The error has been logged."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException as exc:
        log.warning("Could not report a command error to the user: %s", exc)
