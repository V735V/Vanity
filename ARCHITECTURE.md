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
flowchart LR
    subgraph Runtime["Bot runtime"]
        direction LR
        Bot["VanityBot<br/>main.py"] --> Cogs["Feature cogs"]
        Cogs --> Utils["Shared utilities"]
        Cogs --> Cache["Guild-scoped caches"]
    end

    Discord["Discord Gateway<br/>and interactions"] --> Bot
    Resources["YAML resources"] --> Cogs
    Utils --> SQLite[("SQLite database<br/>WAL mode")]
    Cogs --> DiscordAPI["Discord REST API"]
```

`main.py` owns the process lifecycle. It creates the Discord bot, opens the
shared SQLite connection, loads the top-level cog packages, and closes the
database when the process stops.

## Startup Lifecycle

Database connection attempts are retried during startup. If any required cog
fails to load, startup is aborted, so the bot never comes online with missing
moderation or protection features.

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
| `utils/reason_presets.py` | Reusable moderation reason persistence |
| `utils/server_settings.py` | Server configuration persistence and cache |
| `utils/event_filters.py` | Per-server event-filter persistence and cache |
| `utils/antiraid.py` | Anti-raid configuration and slow-mode snapshots |
| `utils/lockdown.py` | Pre-lockdown permission snapshots |
| `utils/interactions.py` | Shared reporting for unexpected command errors |
| `utils/verification.py` | Verification configuration and records |
| `resources/` | YAML-controlled presentation text, colors, and feature options |

Top-level cog packages such as `cogs.moderation` load their related sub-cogs.
This keeps `main.py` small while preserving feature boundaries.

## Command And Event Flow

### Slash Command Flow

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
| Guild and member | `warnings`, `mod_actions`, `mod_notes`, `temp_bans`, `verification_records` |
| Guild and case number | `moderation_cases` |
| Guild and preset name | `reason_presets` |
| Guild configuration | `server_settings`, `event_log_filters`, `anti_raid_settings`, `verification_settings`, `welcome_messages` |
| Guild and channel | `automod_restricted_channels`, `anti_raid_slowmode_snapshots` |
| Guild, channel, and role | `lockdown_permission_snapshots` |
| Guild and rule | `rules`, `rule_allowed_roles` |
| Channel with stored guild validation | `sticky_messages` |

Moderation cases use `UNIQUE (guild_id, case_number)`, allowing every server to
have its own case `#1`, `#2`, and so on.

## Multi-Server Isolation

Multi-server safety is enforced in several layers.

```mermaid
flowchart LR
    Bot["One VanityBot process"]

    subgraph GuildA["Guild A lane"]
        direction TB
        HandlerA["Handler<br/>guild_id A"]
        CacheA["Guild A cache"]
        QueryA["Query with<br/>guild_id A"]
        ChannelA["Channel from<br/>Guild A"]

        HandlerA --> CacheA
        HandlerA --> QueryA
        HandlerA --> ChannelA
    end

    subgraph GuildB["Guild B lane"]
        direction TB
        HandlerB["Handler<br/>guild_id B"]
        CacheB["Guild B cache"]
        QueryB["Query with<br/>guild_id B"]
        ChannelB["Channel from<br/>Guild B"]

        HandlerB --> CacheB
        HandlerB --> QueryB
        HandlerB --> ChannelB
    end

    Database[("Shared SQLite database")]

    Bot --> HandlerA
    Bot --> HandlerB
    QueryA --> Database
    QueryB --> Database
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
- Reason preset reads, writes, and deletion require guild ID and preset name.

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

### Lockdown

Original role permissions are stored in SQLite before a channel is locked. The
first saved value is kept if a channel is locked twice, and a snapshot is deleted
only after its permission has been restored, so a failed unlock can be retried.
A per-guild lock stops lock and unlock commands from overlapping.

### Temporary Bans

Expirations are stored in SQLite and checked every minute. Lifting a ban by hand
or issuing a permanent ban cancels the timer, so an old temporary ban cannot lift
a newer permanent one.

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
- Per-server reason preset storage.
- Wrong-guild case edits and deletion attempts.
- Anti-raid, verification, community, and automod record isolation.
- Destructive query scoping.
- Lockdown round trips, temporary-ban cancellation, hierarchy checks, and
  command error reporting, using simulated Discord objects.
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
