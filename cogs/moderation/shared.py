import logging
from pathlib import Path

import aiosqlite
import discord
import yaml

from utils.cases import create_case
from utils.colors import SIGNATURE_COLOR, SIGNATURE_COLOR_VALUE
from utils.server_settings import get_mod_log_channel_id

log = logging.getLogger(__name__)


def _load_mod_config():
    yaml_path = Path(__file__).parent.parent.parent / "resources" / "moderation.yaml"
    if yaml_path.exists():
        with open(yaml_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}


_CONFIG = _load_mod_config()

FIELD_VALUE_LIMIT = _CONFIG.get("field_value_limit", 1024)
HISTORY_ROW_LIMIT = _CONFIG.get("history_row_limit", 15)
WARN_ACTION_LIMIT = _CONFIG.get("warning_action_limit", 3)


def _get_color(hex_value):
    """Convert a hexadecimal color string to a Discord color."""
    if isinstance(hex_value, str) and hex_value.startswith("0x"):
        return discord.Color(int(hex_value, 16))
    return discord.Color(hex_value) if hex_value else SIGNATURE_COLOR


color_config = _CONFIG.get("colors", {})
COLOUR_WARN = _get_color(color_config.get("warn", 0xFFA500))
COLOUR_KICK = _get_color(color_config.get("kick", 0xFF0000))
COLOUR_BAN = _get_color(color_config.get("ban", 0xFF0000))
COLOUR_MUTE = _get_color(color_config.get("mute", 0xFFA500))
COLOUR_PURGE = _get_color(color_config.get("purge", 0xFF0000))
COLOUR_UNBAN = _get_color(color_config.get("unban", 0x2ECC71))
COLOUR_UNMUTE = _get_color(color_config.get("unmute", 0x2ECC71))
COLOUR_REMOVE = _get_color(color_config.get("remove", 0x2ECC71))
COLOUR_NOTE = _get_color(color_config.get("note", SIGNATURE_COLOR_VALUE))
COLOUR_HIST = _get_color(color_config.get("history", SIGNATURE_COLOR_VALUE))


def hierarchy_error(interaction: discord.Interaction, member: discord.Member) -> str | None:
    """Check if moderator can act on member. Returns error message or None."""
    if member == interaction.user:
        return "You cannot use this action on yourself."
    if member == interaction.guild.me:
        return "You cannot use this action on me."
    if member.id == interaction.guild.owner_id:
        return "You cannot use this action on the server owner."
    # The owner outranks everyone in Discord, whatever roles they hold.
    if interaction.user.id == interaction.guild.owner_id:
        return None
    if member.top_role >= interaction.user.top_role:
        return "You cannot use this action on a member with an equal or higher role than yours."
    return None


async def get_warning_count(db: aiosqlite.Connection, user_id: str, guild_id: str) -> int:
    """Get total number of warnings for a user."""
    async with db.execute(
        "SELECT COUNT(*) FROM warnings WHERE user_id = ? AND guild_id = ?",
        (user_id, guild_id),
    ) as cur:
        row = await cur.fetchone()
        return row[0] if row else 0


async def insert_warning(
    db: aiosqlite.Connection,
    user_id: str,
    guild_id: str,
    reason: str,
    mod_id: str,
) -> int:
    """Insert a warning and return new total count."""
    await db.execute(
        "INSERT INTO warnings (user_id, guild_id, reason, moderator_id) VALUES (?, ?, ?, ?)",
        (user_id, guild_id, reason, mod_id),
    )
    await db.commit()
    return await get_warning_count(db, user_id, guild_id)


async def log_mod_action(
    db: aiosqlite.Connection,
    user_id: str,
    guild_id: str,
    action: str,
    reason: str,
    mod_id: str,
) -> None:
    """Log a moderation action to the database."""
    await db.execute(
        "INSERT INTO mod_actions (user_id, guild_id, action, reason, moderator_id)"
        " VALUES (?, ?, ?, ?, ?)",
        (user_id, guild_id, action, reason, mod_id),
    )
    await db.commit()


async def create_mod_case(
    db: aiosqlite.Connection,
    *,
    guild_id: int,
    user_id: int,
    action: str,
    reason: str,
    moderator_id: int,
    evidence: str | None = None,
    notes: str | None = None,
    expires_at: str | None = None,
    appeal_status: str = "not_applicable",
) -> int:
    """Create a numbered moderation case for a completed action."""
    return await create_case(
        db,
        guild_id=guild_id,
        user_id=user_id,
        action=action,
        reason=reason,
        moderator_id=moderator_id,
        evidence=evidence,
        notes=notes,
        expires_at=expires_at,
        appeal_status=appeal_status,
    )


def dm_embed(
    title: str,
    colour: discord.Color,
    guild_name: str,
    reason: str,
    footer: str,
    extra_fields: list[tuple[str, str]] | None = None,
) -> discord.Embed:
    """Create an embed for DMing a member about a moderation action."""
    embed = discord.Embed(title=title, color=colour, timestamp=discord.utils.utcnow())
    embed.add_field(name="Server", value=guild_name, inline=False)
    embed.add_field(name="Reason", value=reason, inline=False)
    if extra_fields:
        for name, value in extra_fields:
            embed.add_field(name=name, value=value, inline=False)
    embed.set_footer(text=footer)
    return embed


def log_embed(
    title: str,
    colour: discord.Color,
    member: discord.Member,
    reason: str,
    moderator: discord.Member,
    extra_fields: list[tuple[str, str]] | None = None,
    case_number: int | None = None,
) -> discord.Embed:
    """Create an embed for logging a moderation action to mod log channel."""
    embed = discord.Embed(title=title, color=colour, timestamp=discord.utils.utcnow())
    embed.add_field(name="User", value=f"{member.mention} ({member.id})", inline=False)
    embed.add_field(name="Reason", value=reason, inline=False)
    embed.add_field(name="Moderator", value=moderator.mention, inline=False)
    if case_number is not None:
        embed.add_field(name="Case", value=f"`#{case_number}`", inline=False)
    if extra_fields:
        for name, value in extra_fields:
            embed.add_field(name=name, value=value, inline=False)
    return embed


async def send_dm(
    member: discord.Member,
    embed: discord.Embed,
    view: discord.ui.View | None = None,
) -> None:
    """Send a DM embed. Silently fails if DMs are closed."""
    try:
        if view:
            await member.send(embed=embed, view=view)
        else:
            await member.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        pass


async def send_log(
    client: discord.Client,
    embed: discord.Embed,
    guild_id: int,
) -> None:
    """Send an embed to the mod log channel."""
    guild = client.get_guild(guild_id)
    channel = guild.get_channel(get_mod_log_channel_id(guild_id)) if guild else None
    if channel:
        try:
            await channel.send(embed=embed)
        except discord.HTTPException as exc:
            log.warning("Failed to send mod-log embed: %s", exc)


def truncate_field(lines: list[str], limit: int = FIELD_VALUE_LIMIT) -> str:
    """Truncate a list of lines to fit within Discord's field value limit."""
    result = ""
    for i, line in enumerate(lines):
        candidate = result + ("\n" if result else "") + line
        if len(candidate) > limit - 30:
            remaining = len(lines) - i
            result += f"\n*… and {remaining} more*"
            break
        result = candidate
    return result or "—"
