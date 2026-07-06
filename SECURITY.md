# Security Policy

## Reporting A Vulnerability

Please report suspected security issues privately when possible. If private
reporting is not available yet, open a GitHub issue at
https://github.com/V735V/Vanity/issues with a minimal description and ask for a
private contact path. Do not post bot tokens, database files, exploit payloads,
or private server data in a public issue.

Useful reports include:

- The affected command or feature.
- The impact and who can trigger it.
- Steps to reproduce in a test server.
- Whether a bot token, database, or server configuration may have been exposed.

## Supported Versions

Until the project publishes stable releases, only the current `main` branch is
supported for security fixes.

## Operator Security Checklist

- Keep `DISCORD_TOKEN` in `.env` or the deployment secret store. Never commit it.
- Rotate the bot token immediately if it is pasted into chat, committed, logged,
  or exposed through screenshots.
- Give the bot only the Discord permissions needed for the features enabled in a
  server.
- Keep the bot role below owner/admin roles that it should never moderate.
- Restrict host access to the SQLite database, log files, and backups.
- Back up `warnings.db`, `warnings.db-wal`, and `warnings.db-shm` together when
  backing up a live SQLite database.
- Review the privacy policy before enabling message content logs or automod
  evidence collection in public servers.

## Deployment Notes

The production Docker deployment stores runtime data in `/app/data`. Local runs
store data in `data/` unless `DATA_DIR` is set. The bot creates this directory
on startup.

If any required cog fails to load, Vanity aborts startup instead of coming
online with missing moderation or protection features.
