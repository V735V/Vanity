# Overview

Vanity is a Discord moderation bot. It provides a full suite of moderation tools, automated channel enforcement, permission auditing, server lockdown, rule management, event logging, and a personalized welcome system configurable through YAML files and in-server commands.

# Features

Moderation            | warn, kick, ban, unban, mute, unmute with DM notifications and mod log posting.
Automod               | automatically punish members who post in restricted channels.
Anti-raid protection  | detect join bursts, alert staff, apply slow mode, and action suspicious new accounts.
Member verification   | persistent button verification with account-age checks and automatic role assignment.
Permission auditing   | scan server roles, channels, and bot integrations for security issues.
Moderation records    | warning history, mod notes, and action logs per member.
Moderation cases      | numbered cases with evidence, notes, expiration, appeal status, and an audit trail.
Welcome DMs           | personalized server-specific message sent to every new member on join.
Paginated help        | staff-only command reference built entirely from YAML.
Ban appeal pipeline   | Google Form submissions forwarded to Discord via webhook.
Rule management       | store, retrieve, and edit server rules with role-based access control.
Event logging         | categorized logs with audit attribution, rich change details, and per-event filters.
Server lockdown       | lock individual channels or the entire server with optional custom messages.
Sticky messages       | keep a configured message at the bottom of selected channels.
Spam purge            | delete all messages from a member or bot across the server within a selected time range.
Server-configurable   | welcome messages, sticky messages, and rules can be managed from Discord without code changes.
In-server setup       | administrators can configure channels and the ban appeal form with slash commands.

# Requirements

Python 3.13+
Read `pyproject.toml` for a full list of dependencies.
Docker and Docker Compose (recommended for deployment)
A Discord bot token with the following Gateway Intents enabled:

1. Message Content Intent
2. Server Members Intent

The bot requires the following Discord permissions:

1. View Channels
2. Moderate Members
3. Kick Members
4. Ban Members
5. Time out members
6. Manage Messages
7. Send Messages
8. Embed Links
9. Read Message History
10. Manage Channels
11. Manage Roles
12. View Audit Log

# Environment Variables

A `.env.example` file is included in the project. Duplicate it, rename the copy
to `.env`, and set `DISCORD_TOKEN`.

All server settings are stored in SQLite and configured with `/setup`. No server
channels or feature settings are read from `.env`.

# Commands

## Moderation Actions

Command                                       | Description
---                                           | ---
`/warn <member> <reason>`                     | Warn a member. At the warning limit, shows action buttons (Warn Again / Kick / Ban).
`/kick <member> <reason>`                     | Kick a member. Sends a DM before kicking and logs the action.
`/ban <member> <reason>`                      | Ban a member. Sends a DM with a ban appeal button attached.
`/unban <user_id> <reason>`                   | Unban a user by their Discord ID. Sends an unban DM.
`/mute <member> <duration> <reason>`          | Timeout a member. Duration chosen from a preset list (60s to 1 week).
`/unmute <member> <reason>`                   | Remove a member's timeout early.

## Moderation Records

Command                                       | Description
---                                           | ---
`/history <member>`                           | View a member's full warning history, mod actions, and staff notes.
`/removewarning <member>`                     | Select and remove a warning from a member's record via dropdown.
`/addnote <member> <note>`                    | Add a private staff-only note to a member's record.
`/removenote <member>`                        | Select and remove a note from a member's record via dropdown.
`/case <case_number>`                         | View a numbered moderation case.
`/editcase <case_number>`                     | Edit a case's reason, evidence, notes, appeal status, or status.
`/deletecase <case_number> <reason>`          | Soft delete a case while preserving its audit trail.

## Automod

Command                                       | Description
---                                           | ---
`/restrict <channel>`                         | Mark a channel as restricted. Non-staff messages trigger auto-punishment.
`/unrestrict <channel>`                       | Remove a channel from the restricted list.
`/setpunishment <channel>`                    | Update the punishment config for a restricted channel.
`/list`                                       | View all restricted channels and their current configuration.

## Anti-Raid

Command                                       | Description
---                                           | ---
`/antiraid configure`                         | Configure join thresholds, account-age checks, actions, slow mode, alerts, and automatic release.
`/antiraid status`                            | Show the current anti-raid configuration and active raid state.
`/antiraid release`                           | Release active raid mode and restore saved channel slow-mode values.
`/antiraid disable`                           | Disable detection and safely release active protection.

Anti-raid protection detects rapid join bursts. When triggered, it alerts staff,
optionally applies slow mode across text channels, and can timeout, kick, or ban
accounts below the configured minimum age. Automatic punishments create numbered
moderation cases. Raid mode automatically releases after its configured duration.

## Verification

Command                                       | Description
---                                           | ---
`/verification setup`                         | Configure the channel, verified role, account-age requirement, and send the button panel.
`/verification panel`                         | Replace a missing verification panel using saved settings.
`/verification status`                        | Show the current verification configuration and saved panel.
`/verification disable`                       | Disable verification without removing existing verified roles.

The verification button remains functional after bot restarts. Successful
verification assigns the configured role and stores an audit record. The bot
rejects managed, unreachable, administrator, and moderation-capable verified
roles.

## Audit

Command                                       | Description
---                                           | ---
`/auditchannel <channel>`                     | Scan a single channel's permission overwrites.
`/auditrole <role>`                           | Scan a role's server-wide permissions and all channel overwrites.

## Rules

Command                                       | Description
---                                           | ---
`/rule <number>`                              | Fetch and send a specific rule.
`/addrule <number> <text>`                    | Add a new server rule.
`/editrule <number> <text>`                   | Edit an existing server rule.
`/setrulerole <role>`                         | Grant a role access to rule commands.
`/removerulerole <role>`                      | Remove a role's access to rule commands.

## Lockdown

Command                                       | Description
---                                           | ---
`/lockdown <channel>`                         | Lock a specific text or voice channel. Optionally select an unaffected role and a custom message.
`/lockdownall`                                | Lock every text and voice channel in the server. Optionally select an unaffected role and a custom message.
`/unlockdown <channel>`                       | Unlock a specific text or voice channel. Optionally select an unaffected role and a custom message.
`/unlockdownall`                              | Unlock every text and voice channel in the server. Optionally select an unaffected role and a custom message.

## Purge

Command                                       | Description
---                                           | ---
`/purge <amount>`                             | Delete messages in a channel. Optionally filter by member, channel, or bots.
`/purgespam <target> <time_range>`            | Delete all messages from a member or bot across the entire server within a time range (1h to 7d).

## Other

Command                                       | Description
---                                           | ---
`/help`                                       | Open the paginated staff command reference.
`/ping`                                       | Check the bot's current latency.
`v!sync`                                      | Sync slash commands globally (prefix command).
`v!clear`                                     | Clear all slash commands if they get stuck or duplicated.

## Welcome Messages

Command                                       | Description
---                                           | ---
`/setwelcome`                                 | Set the server's welcome DM using a form.
`/editwelcome`                                | Edit the current welcome DM using a form.
`/showwelcome`                                | Preview the current welcome DM.
`/removewelcome`                              | Remove the current welcome DM.

Welcome messages support `{member_name}`, `{member_mention}`, `{server_name}`, and `{member_count}` placeholders.

## Sticky Messages

Command                                       | Description
---                                           | ---
`/addsticky <channel>`                        | Set a sticky message using a form.
`/editsticky <channel>`                       | Edit a sticky message using a pre-filled form.
`/removesticky <channel>`                     | Remove a channel's sticky message.
`/stickylist`                                 | List active sticky messages in the server.

## Server Setup

Command                                       | Description
---                                           | ---
`/setup`                                      | Configure categorized event logs, rules channel, and ban appeal form.
`/createeventlogs`                            | Create and configure separate event log channels.
`/eventlogs enable <event>`                   | Enable an event log type.
`/eventlogs disable <event>`                  | Disable a noisy event log type.
`/eventlogs status`                           | Show enabled and disabled event log types.
`/showsetup`                                  | Show this server's configured settings.
`/resetsetup <setting>`                       | Remove a setting from this server.

Event logs can be separated into message, voice, member, channel, role, and
server log channels. Unconfigured categories use that server's general event log
channel.
Server logs cover invites, threads, emoji, stickers, and server-setting changes.
Channel, role, member, invite, thread, and server changes include the responsible
actor and audit reason when Discord exposes a matching audit-log entry.

# YAML Configuration

Several feature-specific messages, colors, and settings live in the `resources/` directory.

File Name        | Used By        | Configures
---              | ---            | ---
automod.yaml     | Automod cog    | Punishment options, mute durations, DM templates, log titles, response messages
audit.yaml       | Audit cog      | Severity levels, permission registry, all audit message strings and labels
moderation.yaml  | Moderation cog | Action colors, warning limit, history row limit, field value limit
help.yaml        | Help cog       | All help pages — title, description, fields per page, and embed color
logging.yaml     | Logging cog    | Event log titles and colors

Note: YAML files are loaded at cog startup. Changes require a bot restart to take effect.

# Database

Vanity uses SQLite via aiosqlite. The database is stored at `/app/data/warnings.db` (configurable via DATA_DIR). The schema is created automatically on first startup, no manual migration needed.

# Tests

Install the test dependencies and run the pytest suite:

```bash
uv run --extra test python -m pytest
```

The suite uses temporary SQLite databases and checks that settings, moderation
cases, event filters, verification records, anti-raid state, and destructive
queries remain isolated between servers.

If Windows Application Control blocks executables created inside `.venv`, run
the suite inside Docker instead:

```bash
docker compose --profile test run --build --rm tests
```

## Tables

Table                         | Purpose
---                           | ---
warnings                      | One row per warning issued to a member.
mod_actions                   | Logs every kick, ban, mute, unban, and unmute.
mod_notes                     | Private staff-only notes per member.
moderation_cases              | Numbered moderation cases with evidence, notes, status, and appeal details.
anti_raid_settings            | Stores anti-raid detection, action, alert, and active-state configuration.
anti_raid_slowmode_snapshots  | Stores channel slow-mode values for restoration after raid mode.
verification_settings         | Stores verification channel, role, panel, and account-age requirements.
verification_records          | Stores successful member verification records.
event_log_filters             | Stores disabled event log types per server.
automod_restricted_channels   | Persists restricted channel configs with punishment settings.
rules                         | Stores server rules with rule number, text, and author.
rule_allowed_roles            | Stores roles that are permitted to use rule commands.
welcome_messages              | Stores one welcome message template per server.
sticky_messages               | Stores one sticky message configuration per channel.
server_settings               | Stores per-server channel and ban appeal settings.

The database runs in WAL mode for concurrent read/write performance, with covering indexes on all (user_id, guild_id, timestamp) query patterns.

## Multi-Server Isolation

Server-owned records, caches, moderation cases, configuration, and feature
settings are isolated by Discord `guild_id`. Outbound log channels are resolved
inside the originating server. Every server must configure its own settings
with `/setup`.

# Ban Appeal Pipeline

Banned members receive a DM with a button linking to a Google Form. Submissions are automatically forwarded to a Discord channel via a separate Google Apps Script webhook.

## Setup Steps

1. Create a Discord webhook in your appeals channel.
2. Create a Google Form with the required field names.
3. Link the form to a Google Sheet.
4. Add the provided Apps Script via Extensions → Apps Script.
5. Paste your webhook URL into the `DISCORD_WEBHOOK_URL` constant in the script.
6. Set up an `onFormSubmit` trigger in Apps Script.
7. Set the form URL with `/setup`.

# Troubleshooting

## Slash commands not appearing
Run `v!sync` in your server. Discord can take up to 1 hour to propagate globally sometimes.

**Bot online but not responding
Ensure Message Content Intent and Server Members Intent are enabled in the
Discord Developer Portal under your application → Bot → Privileged Gateway Intents.

## Database errors on startup**
Ensure DATA_DIR exists and the bot process has write permission to it.

## Docker container exits immediately
Run `docker compose logs` to see the error. Most commonly a missing or
invalid DISCORD_TOKEN in your .env file.

# Credits

Vanitas — Project owner & developer.
