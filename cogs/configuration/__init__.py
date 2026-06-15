from . import logging as event_logging
from . import setup as server_setup


async def setup(bot):
    """Load server configuration and event logging cogs."""
    await server_setup.setup(bot)
    await event_logging.setup(bot)
