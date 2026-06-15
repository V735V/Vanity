from . import antiraid, automod, verification


async def setup(bot):
    """Load protection and automated enforcement cogs."""
    await automod.setup(bot)
    await antiraid.setup(bot)
    await verification.setup(bot)
