from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import discord
import yaml
from discord import app_commands
from discord.ext import commands

from utils.colors import SIGNATURE_COLOR, SUCCESS_COLOR
from utils.interactions import report_unexpected_error
from utils.server_settings import get_mod_log_channel_id

log = logging.getLogger(__name__)


def _load_audit_config():
    """Load audit configuration from YAML file."""
    yaml_path = Path(__file__).parent.parent / "resources" / "audit.yaml"
    if yaml_path.exists():
        with open(yaml_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}


_CONFIG = _load_audit_config()

SEVERITY_ORDER = _CONFIG.get("severity_order", ["critical", "high", "medium", "low"])
SEV_LABELS = _CONFIG.get(
    "severity_labels",
    {
        "critical": "Critical",
        "high": "High",
        "medium": "Medium",
        "low": "Low",
    },
)

SEV_ORDER = {sev: idx for idx, sev in enumerate(SEVERITY_ORDER)}


class PermInfo(NamedTuple):
    severity: str
    description: str


def _build_permission_registry():
    """Build permission registry from YAML config."""
    perms_config = _CONFIG.get("permissions", {})
    registry = {}
    for perm_name, perm_data in perms_config.items():
        registry[perm_name] = PermInfo(
            severity=perm_data.get("severity", "low"),
            description=perm_data.get("description", "No description provided."),
        )
    return registry


PERM_REGISTRY = _build_permission_registry()

# Pre-group by severity for faster lookups
_PERMS_BY_SEV: dict[str, list[str]] = {sev: [] for sev in SEVERITY_ORDER}
for perm_name, perm_info in PERM_REGISTRY.items():
    _PERMS_BY_SEV[perm_info.severity].append(perm_name)

MESSAGES = _CONFIG.get("messages", {})
TITLE_FULL_AUDIT = MESSAGES.get("title_full_audit", "Server Permission Audit")
TITLE_CHANNEL_AUDIT = MESSAGES.get("title_channel_audit", "Channel Audit")
TITLE_ROLE_AUDIT = MESSAGES.get("title_role_audit", "Role Audit")
ALL_CLEAR_TEXT = MESSAGES.get("all_clear", "No dangerous permissions were found.")
SEVERITY_GUIDE = MESSAGES.get(
    "severity_guide",
    "Critical - Immediate action required\n"
    "High - Should be reviewed\n"
    "Medium - Review based on needs\n"
    "Low - Minor concern",
)
PROGRESS_MESSAGE = MESSAGES.get(
    "progress_message", "Scanning server permissions... this may take a moment."
)
RATE_LIMIT_MESSAGE = MESSAGES.get(
    "rate_limit_message",
    "Audit commands are rate limited. Try again in {seconds} seconds.",
)
PERMISSION_DENIED = MESSAGES.get(
    "permission_denied", "You need Administrator permission to run this command."
)


@dataclass
class Finding:
    severity: str
    scope: str
    perm: str
    description: str

    @property
    def sev_order(self) -> int:
        return SEV_ORDER.get(self.severity, 999)

    @property
    def sev_label(self) -> str:
        return SEV_LABELS.get(self.severity, self.severity.title())

    def as_line(self) -> str:
        perm_display = self.perm.replace("_", " ").title()
        return f"**{self.scope}** — `{perm_display}`\n  ↳ {self.description}"


def _get_embed_color(findings: list[Finding]) -> discord.Color:
    """Return color based on highest severity finding."""
    if any(f.severity == "critical" for f in findings):
        return discord.Color(0xCC0000)  # Dark red
    if any(f.severity == "high" for f in findings):
        return discord.Color(0xDD6600)  # Orange
    if any(f.severity == "medium" for f in findings):
        return discord.Color(0xDDAA00)  # Gold
    if findings:
        return SIGNATURE_COLOR
    return SUCCESS_COLOR


def _scan_permission_value(
    perm_value: discord.Permissions,
    scope: str,
) -> list[Finding]:
    """Return a Finding for every dangerous permission that is explicitly set."""
    findings: list[Finding] = []
    for perm_name, info in PERM_REGISTRY.items():
        if getattr(perm_value, perm_name, False):
            findings.append(
                Finding(
                    severity=info.severity,
                    scope=scope,
                    perm=perm_name,
                    description=info.description,
                )
            )
    return findings


def _scan_channel_overwrites(
    channel: discord.abc.GuildChannel,
    target: discord.Role | discord.Member | None = None,
) -> list[Finding]:
    """Scan a single channel's permission overwrites."""
    findings: list[Finding] = []
    overwrites = (
        {target: channel.overwrites_for(target)} if target else channel.overwrites
    )
    for entity, overwrite in overwrites.items():
        allow, _ = overwrite.pair()
        if not allow.value:
            continue
        label = (
            f"@everyone in #{channel.name}"
            if isinstance(entity, discord.Role) and entity.is_default()
            else f"#{channel.name} → {getattr(entity, 'name', str(entity))}"
        )
        findings.extend(_scan_permission_value(allow, label))
    return findings


def _scan_guild_everyone(guild: discord.Guild) -> list[Finding]:
    """Check the @everyone role's server-level permissions."""
    return _scan_permission_value(
        guild.default_role.permissions,
        "Server @everyone (base role)",
    )


def _scan_all_roles(guild: discord.Guild) -> list[Finding]:
    """Check every non-default role for dangerous permissions."""
    findings: list[Finding] = []
    for role in guild.roles:
        if role.is_default() or role.managed:
            continue
        findings.extend(_scan_permission_value(role.permissions, f"Role: {role.name}"))
    return findings


def _scan_bot_admins(guild: discord.Guild) -> list[Finding]:
    """Flag any bot/integration role that has administrator."""
    findings: list[Finding] = []
    for role in guild.roles:
        if role.managed and role.permissions.administrator:
            findings.append(
                Finding(
                    severity="critical",
                    scope=f"Bot role: {role.name}",
                    perm="administrator",
                    description=(
                        "A bot integration has full server control. "
                        "Verify this is intentional."
                    ),
                )
            )
    return findings


def _scan_all_channels(guild: discord.Guild) -> list[Finding]:
    """Scan every channel's overwrites."""
    findings: list[Finding] = []
    for channel in guild.channels:
        findings.extend(_scan_channel_overwrites(channel))
    return findings


def _build_report_embed(
    findings: list[Finding],
    title: str,
    scanned_desc: str,
    auditor: discord.Member,
    execution_time: float,
) -> discord.Embed:
    """Build a structured report embed from findings."""
    has_issues = bool(findings)

    description = (
        f"{scanned_desc}\n"
        f"Found **{len(findings)}** issue(s) in {execution_time:.2f} seconds.\n\n"
        f"**Severity guide:**\n{SEVERITY_GUIDE}"
    )

    embed = discord.Embed(
        title=title,
        description=description,
        color=_get_embed_color(findings),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text=f"Audit run by {auditor.display_name} • ID: {auditor.id}")

    if not has_issues:
        embed.add_field(
            name="All Clear",
            value=ALL_CLEAR_TEXT,
            inline=False,
        )
        return embed

    # Group findings by severity
    grouped: dict[str, list[Finding]] = {sev: [] for sev in SEVERITY_ORDER}
    for f in findings:
        grouped[f.severity].append(f)

    for sev_key in SEVERITY_ORDER:
        group = grouped[sev_key]
        if not group:
            continue

        sev_label = SEV_LABELS.get(sev_key, sev_key.title())
        chunk = ""
        part = 1

        for finding in group:
            line = finding.as_line() + "\n"
            if len(chunk) + len(line) > 1000:
                embed.add_field(
                    name=f"{sev_label}" if part == 1 else f"{sev_label} (continued)",
                    value=chunk.strip(),
                    inline=False,
                )
                chunk = line
                part += 1
            else:
                chunk += line

        if chunk:
            embed.add_field(
                name=f"{sev_label}" if part == 1 else f"{sev_label} (continued)",
                value=chunk.strip(),
                inline=False,
            )

    return embed


def _build_summary(findings: list[Finding], scanned: str) -> str:
    """Build a short summary for ephemeral response."""
    if not findings:
        return f"Audit complete — **{scanned}** looks clean. {ALL_CLEAR_TEXT}"

    counts = {
        sev: sum(1 for f in findings if f.severity == sev) for sev in SEVERITY_ORDER
    }
    lines = [
        f"**{SEV_LABELS.get(sev, sev.title())}:** {counts[sev]}"
        for sev in SEVERITY_ORDER
        if counts[sev]
    ]
    return (
        f"Audit complete — **{len(findings)} issue(s)** found.\n\n"
        + "\n".join(lines)
        + "\n\nFull report sent to the mod log."
    )


class Audit(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _post_log(self, guild_id: int, embed: discord.Embed) -> None:
        """Send embed to mod log channel."""
        guild = self.bot.get_guild(guild_id)
        channel = guild.get_channel(get_mod_log_channel_id(guild_id)) if guild else None
        if channel:
            try:
                await channel.send(embed=embed)
            except discord.HTTPException as exc:
                log.warning("Failed to send audit embed: %s", exc)

    @app_commands.command(
        name="auditchannel",
        description="Scan a single channel's permission overwrites.",
    )
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.cooldown(1, 10)
    @app_commands.describe(channel="The channel to inspect")
    async def auditchannel(
        self,
        interaction: discord.Interaction,
        channel: discord.abc.GuildChannel,
    ) -> None:
        start_time = time.time()

        await interaction.response.defer(ephemeral=True)

        log.info(
            "Channel audit run by %s on channel #%s in guild %s",
            interaction.user.id,
            channel.name,
            interaction.guild.id,
        )

        findings = await asyncio.to_thread(_scan_channel_overwrites, channel)
        findings.sort(key=lambda f: f.sev_order)

        execution_time = time.time() - start_time

        embed = _build_report_embed(
            findings,
            f"{TITLE_CHANNEL_AUDIT} — #{channel.name}",
            f"Scanned all permission overwrites on **#{channel.name}**.",
            interaction.user,
            execution_time,
        )

        await self._post_log(interaction.guild_id, embed)
        await interaction.followup.send(
            _build_summary(findings, f"#{channel.name}"), ephemeral=True
        )

    @auditchannel.error
    async def auditchannel_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message(PERMISSION_DENIED, ephemeral=True)
        elif isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(
                RATE_LIMIT_MESSAGE.format(seconds=error.retry_after),
                ephemeral=True,
            )
        else:
            await report_unexpected_error(interaction, error, "run the permission audit")

    @app_commands.command(
        name="auditrole",
        description="Inspect a role's server-wide permissions and channel overwrites.",
    )
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.cooldown(1, 10)
    @app_commands.describe(role="The role to inspect")
    async def auditrole(
        self,
        interaction: discord.Interaction,
        role: discord.Role,
    ) -> None:
        start_time = time.time()

        await interaction.response.defer(ephemeral=True)

        log.info(
            "Role audit run by %s on role %s in guild %s",
            interaction.user.id,
            role.name,
            interaction.guild.id,
        )

        guild = interaction.guild

        def _scan() -> list[Finding]:
            findings = _scan_permission_value(
                role.permissions, f"Role: {role.name} (server-wide)"
            )
            for channel in guild.channels:
                overwrite = channel.overwrites_for(role)
                allow, _ = overwrite.pair()
                if allow.value:
                    findings.extend(
                        _scan_permission_value(allow, f"#{channel.name} → {role.name}")
                    )
            return findings

        findings = await asyncio.to_thread(_scan)
        findings.sort(key=lambda f: f.sev_order)

        execution_time = time.time() - start_time

        embed = _build_report_embed(
            findings,
            f"{TITLE_ROLE_AUDIT} — {role.name}",
            f"Scanned server-level permissions and all channel overwrites for **{role.name}**.",
            interaction.user,
            execution_time,
        )

        await self._post_log(interaction.guild_id, embed)
        await interaction.followup.send(
            _build_summary(findings, f"role: {role.name}"), ephemeral=True
        )

    @auditrole.error
    async def auditrole_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message(PERMISSION_DENIED, ephemeral=True)
        elif isinstance(error, app_commands.CommandOnCooldown):
            await interaction.response.send_message(
                RATE_LIMIT_MESSAGE.format(seconds=error.retry_after),
                ephemeral=True,
            )
        else:
            await report_unexpected_error(interaction, error, "run the permission audit")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Audit(bot))
