# Command Permissions

This page summarizes who should be able to use each command group. Discord
server owners can still customize application command permissions in their
server settings, but Vanity also performs runtime permission checks for
sensitive commands.

## Owner-Only Prefix Commands

| Command | Access | Purpose |
| --- | --- | --- |
| `v!sync` | Bot owner | Sync global slash commands |
| `v!clear` | Bot owner | Clear slash commands during maintenance |

## Moderation

| Command | Required Permission | Notes |
| --- | --- | --- |
| `/warn` | Moderate Members | Creates warnings and cases |
| `/kick` | Kick Members | Also checks role hierarchy |
| `/ban` | Ban Members | Also checks role hierarchy |
| `/tempban` | Ban Members | Stores expiration for automatic unban |
| `/unban` | Ban Members | Uses a numeric Discord user ID |
| `/mute`, `/unmute` | Moderate Members | Uses Discord timeouts |
| `/history` | Moderate Members | Shows warnings, notes, actions, and cases |
| `/removewarning` | Moderate Members | Deletes a warning scoped to the current server |
| `/addnote`, `/removenote` | Moderate Members | Manages private staff notes |
| `/startcase`, `/case`, `/editcase`, `/casesearch`, `/opencases` | Moderate Members | Manages moderation case workflow |
| `/deletecase` | Administrator | Soft-deletes a case while preserving audit data |
| `/reasonpreset` | Moderate Members | Manages reusable reason text |
| `/purge`, `/purgespam` | Manage Messages | Deletes messages in one or more channels |
| `/slowmode` | Manage Channels | Manages channel slow mode |

## Protection

| Command Group | Required Permission | Notes |
| --- | --- | --- |
| `/automod` | Administrator | Restricts channels and configures punishments |
| `/antiraid` | Administrator | Configures join-raid detection and release |
| `/verification` | Administrator | Configures verification roles and panels |

## Community

| Command | Required Permission | Notes |
| --- | --- | --- |
| `/setwelcome`, `/editwelcome`, `/showwelcome`, `/removewelcome` | Administrator | Manages welcome DMs |
| `/addsticky`, `/editsticky`, `/removesticky`, `/stickylist` | Manage Messages | Also checks permission in the selected channel |
| `/rule`, `/addrule`, `/editrule` | Configured rule role, or Administrator if none set | Sends or edits server rules |
| `/setrulerole`, `/removerulerole` | Administrator | Controls who may use rule commands |

## Configuration And Administration

| Command | Required Permission | Notes |
| --- | --- | --- |
| `/setup`, `/showsetup`, `/resetsetup`, `/createeventlogs` | Administrator | Configures server-specific channels and appeal URL |
| `/eventlogs` | Administrator | Enables or disables event categories |
| `/auditchannel`, `/auditrole` | Administrator | Sends full audit reports to the mod log |
| `/permissioncheck` | Administrator | Checks bot permissions in the server |
| `/lockdown`, `/lockdownall`, `/unlockdown`, `/unlockdownall` | Administrator | Changes channel overwrites and restores them on unlock |
| `/ping` | Moderate Members | Basic latency check |
| `/help` | Moderate Members | Shows command help |

## Invite Permission Guidance

Use the smallest bot permission set that matches the enabled features. A full
deployment may need:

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

Avoid granting Administrator by default for public installs. Server owners can
add permissions later if they enable features that need them.
