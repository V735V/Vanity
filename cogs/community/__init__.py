from . import rules, sticky, welcome


async def setup(bot):
    """Load community content and member experience cogs."""
    await welcome.setup(bot)
    await rules.setup(bot)
    await sticky.setup(bot)
