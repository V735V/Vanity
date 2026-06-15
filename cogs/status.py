import discord
from discord.ext import commands


class StatusCog(commands.Cog):
    """Cog for managing bot status."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self):
        """Set the bot's status once when it's ready."""
        await self.bot.change_presence(
            status=discord.Status.online,
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name="Watching my last brain cell clock out",
            ),
        )


async def setup(bot: commands.Bot):
    """Add the status cog to the bot."""
    await bot.add_cog(StatusCog(bot))
