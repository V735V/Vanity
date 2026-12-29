# Vanity

[![CI](https://github.com/V735V/Vanity/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/V735V/Vanity/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush)

Vanity is a multi-server Discord moderation bot built with Python, discord.py,
and SQLite. It combines moderation workflows, numbered cases, categorized event
logs, anti-raid protection, member verification, sticky messages, welcome DMs,
rule management, permission audits, and server lockdown tools in one bot.

Vanity was originally built for a private Discord community. This repository is
a public version of that bot and contains no server data or credentials.

The project is designed as a portfolio-scale deployment for a small number of
servers. Every server configures its own features through Discord, and all
server-owned data is isolated by Discord guild ID.

**Stack:** Python 3.13 | discord.py 2.7 | aiosqlite | SQLite WAL | Docker

## Highlights

| Area | Capabilities |
| --- | --- |
| Moderation | Warn, kick, ban, tempban, timeout, notes, reason presets, and cases |
| Protection | Restricted-channel automod, anti-raid detection, and persistent verification |
| Logging | Separate message, voice, member, channel, role, and server event logs |
| Community | Welcome DMs, sticky messages, and database-backed server rules |
| Administration | Permission audits, lockdown tools, event filters, and in-server setup |
| Multi-server safety | Guild-scoped records, caches, settings, log routing, and destructive queries |

For the system design and multi-server isolation model, read
[Architecture](ARCHITECTURE.md).

Additional data handling and permission docs:

- [Command Permissions](COMMAND_PERMISSIONS.md)
- [Privacy Policy](PRIVACY.md)
- [Security Policy](SECURITY.md)

## Quick Start With Docker

### 1. Create the Discord bot

1. Create an application in the Discord Developer Portal.
2. Create its bot user and copy the bot token.
3. Enable **Message Content Intent** and **Server Members Intent**.
4. Invite the bot with the `bot` and `applications.commands` OAuth scopes.
5. Grant the permissions required by the features you plan to use.

### 2. Configure the token

Copy `.env.example` to `.env`, then replace the placeholder:

```env
DISCORD_TOKEN=your_bot_token_here
```

The token is the only value expected in `.env`. Server channels, appeal links,
and feature settings are configured through slash commands and stored in SQLite.

### 3. Start the bot

```bash
docker compose up --build -d
docker compose logs -f discord-bot
```

Docker stores the SQLite database and logs in the persistent `bot_data` volume.

### 4. Sync and configure the first server

Run the owner-only prefix command:

```text
v!sync
```

Then configure that server:

```text
/createeventlogs
/showsetup
```

Use `/setup` with at least one selected channel or appeal-form setting.
Each additional server must run `/setup` for its own channels and settings.

## Required Permissions

The exact permission set depends on the enabled features. A full deployment may
need:

- View Channels
- Send Messages
- Embed Links
- Read Message History
- Manage Messages
- Moderate Members
- Kick Members
- Ban Members
- Manage Channels
- Manage Roles
- View Audit Log

The bot also checks role hierarchy and channel permissions before sensitive
actions.

For a command-by-command access matrix and invite guidance, read
[Command Permissions](COMMAND_PERMISSIONS.md).

## Server Configuration

`/setup` stores server-specific channels and the ban appeal form URL in SQLite.
It can configure:

- Moderation log channel
- General event log channel
- Message, voice, member, channel, role, and server log channels
- Rules channel
- Ban appeal form URL

`/createeventlogs` creates a private **Vanity Event Logs** category and the six
categorized event log channels. If a category-specific channel is not set, that
server's general event log channel is used.

Use `/resetsetup` to remove settings and `/showsetup` to inspect the current
configuration.

## Command Reference

### Moderation

| Command | Purpose |
| --- | --- |
| `/warn`, `/kick`, `/ban`, `/tempban`, `/unban` | Apply moderation actions with DMs and logs |
| `/mute`, `/unmute` | Apply or remove Discord timeouts |
| `/history` | View warnings, actions, notes, and cases for a member |
| `/removewarning`, `/addnote`, `/removenote` | Manage staff records |
| `/startcase`, `/case`, `/editcase`, `/deletecase` | Open, view, update, or soft-delete cases |
| `/casesearch`, `/opencases` | Find cases and review unresolved case work |
| `/reasonpreset add`, `/reasonpreset list`, `/reasonpreset remove` | Manage reusable reasons |
| `/slowmode enable`, `/slowmode edit`, `/slowmode disable`, `/slowmode list` | Manage channel slow mode |
| `/purge`, `/purgespam` | Remove messages from a channel or across the server |

### Protection

| Command | Purpose |
| --- | --- |
| `/automod restrict` | Restrict a channel and configure its punishment |
| `/automod unrestrict` | Remove a restricted-channel rule |
| `/automod setpunishment` | Edit punishment and DM settings |
| `/automod list` | List restricted channels in the current server |
| `/antiraid configure` | Configure join detection, actions, slow mode, and alerts |
| `/antiraid status` | Show anti-raid configuration and active state |
| `/antiraid release` | End raid mode and restore saved slow mode values |
| `/antiraid disable` | Disable detection and safely release protection |
| `/verification setup` | Configure the verified role and persistent button panel |
| `/verification panel` | Replace the saved verification panel |
| `/verification status` | Show verification configuration |
| `/verification disable` | Disable verification without removing existing roles |

### Community And Administration

| Command | Purpose |
| --- | --- |
| `/setwelcome`, `/editwelcome`, `/showwelcome`, `/removewelcome` | Manage welcome DMs |
| `/addsticky`, `/editsticky`, `/removesticky`, `/stickylist` | Manage sticky messages |
| `/rule`, `/addrule`, `/editrule` | Read and manage server rules |
| `/setrulerole`, `/removerulerole` | Control access to rule commands |
| `/lockdown`, `/lockdownall`, `/unlockdown`, `/unlockdownall` | Lock or unlock channels |
| `/auditchannel`, `/auditrole` | Audit risky permissions |
| `/permissioncheck` | Check bot permissions for this server |
| `/setup`, `/showsetup`, `/resetsetup`, `/createeventlogs` | Configure the current server |
| `/eventlogs enable`, `/eventlogs disable`, `/eventlogs status` | Manage event filters |
| `/help`, `/ping` | View help and bot latency |
| `v!sync`, `v!clear` | Owner-only slash-command maintenance |

Welcome messages support `{member_name}`, `{member_mention}`, `{server_name}`,
and `{member_count}` placeholders.

## Multi-Server Isolation

Vanity uses one SQLite database while keeping server-owned data separate:

- Database records include `guild_id` in their ownership keys and queries.
- Moderation case numbers are unique within each server.
- Destructive warning, note, sticky, and automod queries require the guild ID.
- In-memory settings, filters, anti-raid state, and verification state are keyed
  by guild ID.
- Automod restrictions are cached by `(channel_id, guild_id)`.
- Outbound channels are resolved through the originating Discord guild.
- No server settings are loaded from `.env`.

The test suite includes cross-server regression checks for these boundaries.
See [Architecture](ARCHITECTURE.md) for the detailed model.

## Lockdown Behavior

`/lockdown` and `/lockdownall` save each channel's original permissions in
SQLite before changing them. `/unlockdown` and `/unlockdownall` restore those
values, so a channel that was read-only before a lockdown is read-only again
afterwards, even if the bot restarted in between.

`/unlockdownall` only touches channels that Vanity locked. For a channel locked
by hand, or by a version older than this feature, use `/unlockdown` on that
channel.

## Persistence And Backups

The bot uses SQLite through a shared `aiosqlite` connection. The schema is
created automatically and runs in WAL mode.

- Docker database: `/app/data/warnings.db`
- Docker logs: `/app/data/bot.log`
- Local default database: `data/warnings.db`
- Local default logs: `data/bot.log`
- Custom location: set the process-level `DATA_DIR` environment variable

To back up a Docker deployment, stop the bot and archive the `bot_data` volume.
Keep the database file and its WAL sidecar together if copying while the bot is
running.

## Tests

Install the optional test dependencies and run:

```bash
uv run --extra test python -m pytest
```

If Windows Application Control blocks executables created inside `.venv`, run
the isolated Linux test container:

```bash
docker compose --profile test run --build --rm tests
```

The suite covers schema creation, migrations, server settings, cases, event
filters, anti-raid state, verification records, community records, destructive
queries, and source-level isolation regressions. Behavior tests run the lockdown,
ban, and error-handling code against simulated Discord objects.

GitHub Actions automatically runs Ruff, the pytest suite, and a production
Docker image build for every push and pull request.

## Project Structure

```text
cogs/
  community/       Welcome messages, sticky messages, and rules
  configuration/   Server setup and event logging
  moderation/      Actions, records, cases, purge tools, and shared views
  protection/      Automod, anti-raid, and verification
resources/         YAML presentation and feature configuration
utils/             SQLite schema and reusable persistence helpers
tests/             Multi-server isolation and regression tests
PRIVACY.md          What the bot stores and how to have it removed
ARCHITECTURE.md     System design and multi-server isolation documentation
main.py            Bot startup, database lifecycle, and cog loading
```

## Ban Appeal Pipeline

When a ban appeal URL is configured through `/setup`, ban DMs include a link to
that form. A separate Google Apps Script can forward form submissions to a
Discord webhook.

Read [Ban Appeal Setup](Ban%20Appeal%20Setup.md) for the independent Google
Forms integration.

## Troubleshooting

### Slash commands are not appearing

Run `v!sync` as the bot owner. Global Discord command propagation can take time.

### Bot is online but does not respond

Confirm Message Content Intent and Server Members Intent are enabled in the
Discord Developer Portal, then check the bot's permissions and role position.

### Database errors during startup

Confirm `DATA_DIR` exists and the bot process can write to it. For Docker, check
that the `bot_data` volume is available.

### Docker container exits immediately

Run:

```bash
docker compose logs discord-bot
```

The most common cause is a missing or invalid `DISCORD_TOKEN` in `.env`.

### Windows blocks pytest or virtual-environment Python

Use the Docker test command shown in the [Tests](#tests) section.

## Configuration Files

The files in `resources/` configure presentation text, help pages, colors, and
feature options. YAML changes require a bot restart.

## License

This project is licensed under the terms in [LICENSE](LICENSE).

## Credits

Created by Hassan Nawaz.
