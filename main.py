import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.getenv("DATA_DIR", os.path.join(BASE_DIR, "data"))
os.makedirs(DATA_DIR, exist_ok=True)

from utils.db import close_db, setup_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(
            os.path.join(DATA_DIR, "bot.log"),
            encoding="utf-8",
        ),
    ],
)
log = logging.getLogger(__name__)

DB_MAX_RETRIES = 3
DB_RETRY_COOLDOWN = 2.0

COGS = [
    "cogs.configuration",
    "cogs.help",
    "cogs.moderation",
    "cogs.protection",
    "cogs.audit",
    "cogs.community",
    "cogs.status",
    "cogs.lockdown",
]


class VanityBot(commands.Bot):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.db = None

    async def setup_hook(self):
        """Called automatically after login, before the bot is marked ready."""
        await self._connect_db()
        await self._load_cogs()

    async def _connect_db(self):
        """Try to connect to the database. Retry a few times if it fails."""
        last_exc = None
        for attempt in range(1, DB_MAX_RETRIES + 1):
            try:
                log.info("Connecting to database (attempt %d/%d)...", attempt, DB_MAX_RETRIES)
                self.db = await setup_db()
                log.info("Database connected successfully.")
                return
            except Exception as exc:
                last_exc = exc
                log.warning("DB connection attempt %d failed: %s", attempt, exc)
                if attempt < DB_MAX_RETRIES:
                    await asyncio.sleep(DB_RETRY_COOLDOWN)
        log.critical("All %d DB connection attempts failed. Aborting startup.", DB_MAX_RETRIES)
        raise last_exc

    async def _load_cogs(self):
        """Load all feature modules and abort startup if any fail."""
        failures: list[tuple[str, Exception]] = []
        for cog in COGS:
            try:
                await self.load_extension(cog)
                log.info("Loaded cog: %s", cog)
            except Exception as exc:
                failures.append((cog, exc))
                log.exception("Failed to load cog %s", cog)

        if failures:
            failed = ", ".join(cog for cog, _ in failures)
            raise RuntimeError(f"Failed to load required cog(s): {failed}")

    async def on_error(self, event: str, *args, **kwargs):
        """Catch and log any unhandled errors from event listeners."""
        log.exception("Unhandled exception in event '%s'", event)

    async def on_ready(self):
        log.info("Logged in as %s (ID: %s)", self.user, self.user.id)
        log.info("Loaded %d cog(s): %s", len(self.cogs), ", ".join(self.cogs.keys()))
        log.info("Bot is ready.")


# The bot needs message and member events for automod, sticky messages, welcome,
# and event logging.
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = VanityBot(command_prefix=["v!", "!"], intents=intents, help_command=None)


@bot.command(name="sync")
@commands.is_owner()
async def sync_commands(ctx: commands.Context):
    """Sync slash commands globally. Run this after adding new commands."""
    await ctx.send("Syncing slash commands...")
    try:
        synced = await bot.tree.sync()
        await ctx.send(f"Synced {len(synced)} slash command(s).")
        log.info("Slash commands synced by %s — %d command(s)", ctx.author, len(synced))
    except Exception as exc:
        await ctx.send(f"Sync failed: {exc}")
        log.error("Slash command sync failed: %s", exc)


@bot.command(name="clear")
@commands.is_owner()
async def clear_commands(ctx: commands.Context):
    """Clear all slash commands. Use this if commands get stuck or duplicated."""
    await ctx.send("Clearing all slash commands...")
    try:
        bot.tree.clear_commands(guild=ctx.guild)
        bot.tree.clear_commands(guild=None)
        await bot.tree.sync(guild=ctx.guild)
        await ctx.send(
            "All commands cleared successfully.\nPlease restart the bot for changes to take effect."
        )
        log.info("Commands cleared by %s", ctx.author)
    except Exception as exc:
        await ctx.send(f"Failed: {exc}")
        log.error("Clear commands failed: %s", exc)


@bot.tree.command(name="ping", description="Check bot latency")
@app_commands.default_permissions(moderate_members=True)
async def ping(interaction: discord.Interaction):
    await interaction.response.send_message(f"Pong! {round(bot.latency * 1000)}ms", ephemeral=True)


async def main():
    token = os.getenv("DISCORD_TOKEN")
    if not token or not token.strip():
        log.critical(
            "DISCORD_TOKEN is missing or empty in your .env file. "
            "Copy .env.example to .env and fill in your token."
        )
        return

    async with bot:
        try:
            await bot.start(token)
        finally:
            if bot.db:
                await close_db(bot.db)


if __name__ == "__main__":
    asyncio.run(main())
