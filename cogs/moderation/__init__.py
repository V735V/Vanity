from . import actions, cases, records, purge, purgespam, slowmode


async def setup(bot):
    """Load all moderation sub-cogs."""
    await bot.add_cog(actions.ModerationActions(bot))
    await bot.add_cog(cases.ModerationCases(bot))
    await bot.add_cog(records.ModerationRecords(bot))
    await bot.add_cog(purge.ModerationPurge(bot))
    await bot.add_cog(purgespam.ModerationPurgeSpam(bot))
    await bot.add_cog(slowmode.Slowmode(bot))
