import yaml
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands

from utils.colors import SIGNATURE_COLOR_VALUE


class HelpCog(commands.Cog):
    """Cog for the help command and command reference."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.help_data = self._load_help_data()
    
    def _load_help_data(self):
        """Load help pages from YAML file."""
        yaml_path = Path(__file__).parent.parent / "resources" / "help.yaml"
        with open(yaml_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    
    def _create_help_pages(self) -> list[discord.Embed]:
        """Create embeds from YAML data."""
        pages = []
        color = self.help_data.get("color", SIGNATURE_COLOR_VALUE)
        
        for page_data in self.help_data.get("pages", []):
            embed = discord.Embed(
                title=page_data.get("title", ""),
                description=page_data.get("description", ""),
                color=color,
            )
            
            for field in page_data.get("fields", []):
                embed.add_field(
                    name=field.get("name", "\u200b"),
                    value=field.get("value", ""),
                    inline=field.get("inline", False)
                )
            
            if page_data.get("footer"):
                embed.set_footer(text=page_data.get("footer"))
            
            pages.append(embed)
        
        return pages
    
    class HelpView(discord.ui.View):
        """
        Paginated help view with ◀ / ▶ navigation buttons.
        Only the person who ran /help can turn pages.
        Times out after 2 minutes of inactivity.
        """
        
        def __init__(self, pages: list[discord.Embed], author_id: int):
            super().__init__(timeout=120)
            self.pages = pages
            self.author_id = author_id
            self.index = 0
            self._update_buttons()
        
        def _update_buttons(self) -> None:
            """Disable ◀ on page 1 and ▶ on the last page."""
            self.prev_page.disabled = self.index == 0
            self.next_page.disabled = self.index == len(self.pages) - 1
        
        async def _check_author(self, interaction: discord.Interaction) -> bool:
            """Return False and send an error if someone else tries to navigate."""
            if interaction.user.id != self.author_id:
                await interaction.response.send_message(
                    "Only the person who opened this menu can navigate it.",
                    ephemeral=True,
                )
                return False
            return True
        
        @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
        async def prev_page(
            self, interaction: discord.Interaction, button: discord.ui.Button
        ) -> None:
            if not await self._check_author(interaction):
                return
            self.index -= 1
            self._update_buttons()
            await interaction.response.edit_message(
                embed=self.pages[self.index], view=self
            )
        
        @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
        async def next_page(
            self, interaction: discord.Interaction, button: discord.ui.Button
        ) -> None:
            if not await self._check_author(interaction):
                return
            self.index += 1
            self._update_buttons()
            await interaction.response.edit_message(
                embed=self.pages[self.index], view=self
            )
    
    @app_commands.command(name="help", description="View all available commands.")
    @app_commands.default_permissions(moderate_members=True)
    async def help_command(self, interaction: discord.Interaction) -> None:
        """Staff-only paginated command reference."""
        pages = self._create_help_pages()
        await interaction.response.send_message(
            embed=pages[0], view=self.HelpView(pages, interaction.user.id), ephemeral=True
        )


async def setup(bot: commands.Bot):
    """Add the help cog to the bot."""
    await bot.add_cog(HelpCog(bot))
