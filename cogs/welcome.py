from __future__ import annotations
import logging
from pathlib import Path
import yaml
import discord
from discord import app_commands
from discord.ext import commands
from config import (
    RULES_CHANNEL_ID, INTRODUCE_CHANNEL_ID,
    STUDYHELP_CHANNEL_ID, CHANNELGUIDE_CHANNEL_ID
)

log = logging.getLogger(__name__)


def _load_welcome_config():
    """Load welcome message configuration from YAML."""
    yaml_path = Path(__file__).parent.parent / "resources" / "welcome.yaml"
    with open(yaml_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.config = _load_welcome_config()

    def _get_color(self):
        color = self.config.get("color", 0xDCC6F7)
        if isinstance(color, str) and color.startswith("0x"):
            return discord.Color(int(color, 16))
        return discord.Color(color)

    def _create_welcome_embed(self, member: discord.Member) -> discord.Embed:
        guild = member.guild

        rules_mention = f"<#{RULES_CHANNEL_ID}>" if RULES_CHANNEL_ID else "#rules"
        introduce_mention = f"<#{INTRODUCE_CHANNEL_ID}>" if INTRODUCE_CHANNEL_ID else "#introduce-yourself"
        studyhelp_mention = f"<#{STUDYHELP_CHANNEL_ID}>" if STUDYHELP_CHANNEL_ID else "#study-help"
        channelguide_mention = f"<#{CHANNELGUIDE_CHANNEL_ID}>" if CHANNELGUIDE_CHANNEL_ID else "#channel-guide"

        title = self.config.get("title", "Welcome!").format(
            server_name=guild.name,
            member_name=member.display_name
        )

        description = self.config.get("description", "").format(
            server_name=guild.name,
            member_name=member.display_name,
            rules_channel=rules_mention,
            introduce_channel=introduce_mention,
            studyhelp_channel=studyhelp_mention,
            channelguide_channel=channelguide_mention
        )

        embed = discord.Embed(
            title=title,
            description=description,
            color=self._get_color(),
            timestamp=discord.utils.utcnow()
        )

        for field in self.config.get("fields", []):
            embed.add_field(
                name=field.get("name", "\u200b"),
                value=field.get("value", ""),
                inline=field.get("inline", False)
            )

        footer = self.config.get("footer", "")
        if footer:
            embed.set_footer(text=footer)

        banner_url = self.config.get("banner_url", "")
        if banner_url:
            embed.set_image(url=banner_url)

        return embed

    async def _send_welcome(self, member: discord.Member) -> bool:
        """Send welcome embed via DM. Returns True on success, False on failure."""
        embed = self._create_welcome_embed(member)
        try:
            await member.send(embed=embed)
            return True
        except discord.Forbidden:
            log.warning("Could not DM welcome message to %s — DMs are closed.", member)
            return False
        except discord.HTTPException as e:
            log.error("Failed to send welcome DM to %s: %s", member, e)
            return False

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self._send_welcome(member)

    @app_commands.command(name="welcome", description="Manually re-send the welcome message to a member.")
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.describe(member="The member to send the welcome message to")
    async def welcome(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await interaction.response.defer(ephemeral=True)
        success = await self._send_welcome(member)
        if success:
            await interaction.followup.send(f"Welcome message sent to {member.mention}.", ephemeral=True)
        else:
            await interaction.followup.send(f"Could not DM {member.mention} — they may have DMs disabled.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Welcome(bot))