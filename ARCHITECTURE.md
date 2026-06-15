# Vanity Architecture

This document explains how Vanity is organized, how events and commands move
through the bot, how SQLite persistence is managed, and how server data remains
isolated.

## Design Goals

Vanity is designed for a portfolio-scale deployment serving a small number of
Discord servers from one bot process. Its main goals are:

- Keep feature ownership clear through Discord cogs.
- Persist important state across restarts.
- Keep each server's data and configuration isolated.
- Avoid unnecessary database reads in high-frequency Discord events.
- Recover safely from missing messages, deleted channels, and restarts.
- Remain simple to deploy with Docker and SQLite.

## System Overview

```mermaid
flowchart TD
    Discord["Discord Gateway and Interactions"] --> Bot["VanityBot in main.py"]
    Bot --> Cogs["Feature Cogs"]
    Cogs --> Utils["Persistence and Shared Utilities"]
    Cogs --> Cache["Guild-Scoped In-Memory Caches"]
    Utils --> SQLite["SQLite Database in WAL Mode"]
    Cogs --> DiscordAPI["Discord REST API"]
    Resources["YAML Resources"] --> Cogs
```

`main.py` owns the process lifecycle. It creates the Discord bot, opens the
shared SQLite connection, loads the top-level cog packages, and closes the
database when the process stops.

## Startup Lifecycle

```mermaid
sequenceDiagram
    participant Process as Python Process
    participant Bot as VanityBot
    participant DB as SQLite
    participant Cogs as Cogs
    participant Discord as Discord

    Process->>Bot: Start with DISCORD_TOKEN
    Bot->>DB: Open shared aiosqlite connection
    DB->>DB: Enable WAL and create or migrate schema
    Bot->>Cogs: Load top-level cog packages
    Cogs->>DB: Load persistent settings and feature state
    Cogs->>Cogs: Populate guild-scoped caches
    Bot->>Discord: Connect and begin handling events
```

Database connection attempts are retried during startup. A failing cog is logged
without preventing other cogs from loading.

## Module Ownership

| Module | Responsibility |
| --- | --- |
| `main.py` | Process startup, Discord intents, database lifecycle, cog loading, and owner commands |
| `cogs/moderation/` | Moderation actions, records, cases, purge tools, views, and shared moderation helpers |
| `cogs/protection/` | Restricted-channel automod, anti-raid protection, and member verification |
| `cogs/configuration/` | Server settings, categorized event logs, and event filters |
| `cogs/community/` | Welcome DMs, sticky messages, and server rules |
| `cogs/audit.py` | Channel and role permission audits |
| `cogs/lockdown.py` | Channel and server lockdown workflows |
| `cogs/help.py` | Paginated command reference loaded from YAML |
| `utils/db.py` | SQLite path, connection setup, schema, migrations, and shared action logging |
| `utils/cases.py` | Numbered moderation case persistence |
| `utils/server_settings.py` | Server configuration persistence and cache |
| `utils/event_filters.py` | Per-server event-filter persistence and cache |
| `utils/antiraid.py` | Anti-raid configuration and slow-mode snapshots |
| `utils/verification.py` | Verification configuration and records |
| `resources/` | YAML-controlled presentation text, colors, and feature options |

Top-level cog packages such as `cogs.moderation` load their related sub-cogs.
This keeps `main.py` small while preserving feature boundaries.

## Command And Event Flow

### Slash Command Flow

```mermaid
sequenceDiagram
    participant User
    participant Discord
    participant Cog
    participant DB as SQLite
    participant Guild as Originating Guild

    User->>Discord: Run slash command
    Discord->>Cog: Interaction with guild_id
    Cog->>Cog: Check permissions and validate input
    Cog->>DB: Read or write using guild_id
    Cog->>Guild: Resolve channels and members inside the guild
    Cog->>Discord: Send response and optional log
```

Commands use Discord permission checks and role hierarchy checks where
appropriate. Server-owned writes include the interaction's `guild_id`.

### Gateway Event Flow

High-frequency listeners such as automod, event logging, and sticky messages use
in-memory state where practical:

1. Discord dispatches an event.
2. The cog rejects direct messages, bots, or irrelevant events.
3. The cog finds configuration using the event's guild ID.
4. The action and any database write remain scoped to that guild.
5. Logs are sent only to a channel resolved through that guild.

## SQLite Persistence

Vanity uses one shared `aiosqlite.Connection`. `utils/db.py` enables:

- SQLite WAL mode for concurrent readers and writes.
- A connection timeout to avoid indefinite lock waits.
- Foreign-key enforcement.
- Automatic schema creation.
- Lightweight migrations for new server-setting columns.
- Composite indexes for common guild and user query patterns.

The default database path is `/app/data/warnings.db`. `DATA_DIR` can change the
runtime directory.

### Table Ownership

| Ownership model | Tables |
| --- | --- |
| Guild and member | `warnings`, `mod_actions`, `mod_notes`, `verification_records` |
| Guild and case number | `moderation_cases` |
| Guild configuration | `server_settings`, `event_log_filters`, `anti_raid_settings`, `verification_settings`, `welcome_messages` |
| Guild and channel | `automod_restricted_channels`, `anti_raid_slowmode_snapshots` |
| Guild and rule | `rules`, `rule_allowed_roles` |
| Channel with stored guild validation | `sticky_messages` |

Moderation cases use `UNIQUE (guild_id, case_number)`, allowing every server to
have its own case `#1`, `#2`, and so on.

## Multi-Server Isolation

Multi-server safety is enforced in several layers.

```mermaid
flowchart TB
    Bot["One VanityBot process"] --> HandlerA["Guild A handler with guild_id A"]
    Bot --> HandlerB["Guild B handler with guild_id B"]

    HandlerA --> CacheA["Cache entry keyed by Guild A"]
    HandlerB --> CacheB["Cache entry keyed by Guild B"]

    HandlerA --> QueryA["SQLite query scoped to guild_id A"]
    HandlerB --> QueryB["SQLite query scoped to guild_id B"]

    QueryA --> RowsA["Guild A rows"]
    QueryB --> RowsB["Guild B rows"]
    Database[("One shared SQLite database")] --- RowsA
    Database --- RowsB

    HandlerA --> ChannelA["Channel resolved through Guild A"]
    HandlerB --> ChannelB["Channel resolved through Guild B"]

    Guard["Isolation rule: guild_id travels with every server-owned operation"]
    Guard --> HandlerA
    Guard --> HandlerB
```

Both servers share one bot process and one SQLite database, but the guild ID
travels with every server-owned interaction, event, cache lookup, database
query, and outbound channel resolution.

### Database Queries

- Server-owned records include `guild_id`.
- Reads use the current guild ID.
- Warning and note deletion requires record ID, guild ID, and user ID.
- Sticky updates and deletion require channel ID and guild ID.
- Automod restriction deletion requires channel ID and guild ID.
- Moderation case reads, edits, and deletion require guild ID and case number.

### In-Memory State

| Feature | Cache key |
| --- | --- |
| Server settings | `guild_id` |
| Event filters | `guild_id` |
| Anti-raid settings, join windows, and locks | `guild_id` |
| Verification configuration | `guild_id` |
| Automod restrictions | `(channel_id, guild_id)` |
| Sticky messages | `channel_id`, with stored `guild_id` validated before use |

### Discord Channel Resolution

Outbound channels are resolved through the originating `discord.Guild` with
`guild.get_channel(...)`. The bot does not use a global channel lookup for
server-owned logs or actions. This prevents a channel ID configured for one
server from being used while handling another server.

### Environment Boundary

`.env` contains only `DISCORD_TOKEN`. Server channels, rules links, and ban
appeal links come from the `server_settings` table and `/setup`.

## Concurrency And Recovery

### Moderation Cases

Case creation uses an async process lock while finding and inserting the next
guild-local case number. The database unique constraint is the final integrity
guard.

### Sticky Messages

Sticky messages use per-channel async locks, repost cooldowns, and tracked
background tasks. On startup, saved sticky messages are checked and reposted
when needed. Updates are persisted before the previous sticky message is
deleted.

### Anti-Raid Protection

Anti-raid join windows and activation locks are guild-scoped. Original channel
slow-mode values are stored in SQLite so they can be restored after a restart or
manual release.

### Verification

The verification button uses a persistent Discord view with a fixed custom ID.
Configuration and successful verification records survive restarts.

### Cached Features

Server settings, event filters, automod restrictions, anti-raid settings,
verification settings, and sticky messages load from SQLite when their cogs
start. Writes update both SQLite and the relevant cache.

## Event Logging

Event logging is divided into message, voice, member, channel, role, and server
categories. Each category can have its own channel. An unconfigured category
uses the current server's general event log channel, which can itself use the
current server's moderation log channel.

Filters are stored per guild for message, member, voice, channel, role, invite,
thread, emoji, sticker, and server events.

When Discord exposes a matching audit-log entry, event logs include the
responsible actor and audit reason.

## Presentation Configuration

The YAML files in `resources/` configure help pages, colors, response text, and
feature options. They are read when the related cog starts. YAML files do not
own server-specific runtime settings.

## Testing Strategy

The pytest suite uses temporary SQLite databases and covers:

- Schema creation and migrations.
- Guild-scoped server settings and event filters.
- Per-server moderation case numbering.
- Wrong-guild case edits and deletion attempts.
- Anti-raid, verification, community, and automod record isolation.
- Destructive query scoping.
- Source-level guards against global channel lookup.
- Source-level guards against server-setting environment fallbacks.

The test container runs the suite in Linux when Windows Application Control
blocks local virtual-environment executables.

## Deployment Model And Limits

The current architecture is intentionally optimized for one bot process and a
small number of servers.

- SQLite is appropriate for the intended portfolio deployment.
- In-memory caches are local to one process.
- Async locks are process-local.
- The bot is not designed for multiple replicas or horizontal scaling.
- Global slash-command sync can take time to propagate.

Moving to multiple bot replicas would require a shared database such as
PostgreSQL, distributed coordination for locks and caches, and a deliberate
sharding strategy.
