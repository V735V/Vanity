# Privacy Policy

This page describes what Vanity stores. Whoever hosts a Vanity instance (the
operator) controls its database and log channels and is responsible for the data.

## What Is Stored In The Database

| Data | Why |
| --- | --- |
| Discord user IDs of moderated members and of the moderators who acted | Warnings, moderation actions, notes, cases, and temporary bans |
| Reasons, staff notes, and evidence entered by moderators | Moderation history |
| Up to 1,500 characters of a message that triggered automod | Evidence for the case |
| User ID, account creation date, and verification time | Member verification |
| Server settings, rules, sticky messages, and welcome messages | Running the configured features |

Ordinary messages are not saved in the database.

## What Is Sent To Log Channels

If a server's administrators set up log channels, Vanity posts events there,
including the content of deleted and edited messages, joins and leaves, voice
activity, and role or channel changes. These posts are Discord messages: they
stay until someone in that server deletes them. Administrators can turn event
categories off with `/eventlogs disable`.

The bot also writes a technical log file, which can contain user names or IDs
when an action fails.

## Ban Appeals

If a server links an appeal form, that form is a separate service. Answers are
handled by the form provider and the server's staff, not stored by Vanity.

## Sharing

Vanity does not sell data and sends it to no service other than Discord. Each
server's records are kept separate, and commands can only read records of the
server they are used in.

## How Long Data Is Kept

Records are kept until they are removed. There is no automatic expiry, and
removing the bot from a server does not delete that server's records. Deleting a
case with `/deletecase` hides it but keeps it in the database for auditing.

## Access And Deletion

To see, correct, or delete your data, contact the staff of the server where the
bot is used, or the operator of the bot. The operator can remove records directly
from the database.

For questions about the software, open an issue at
https://github.com/V735V/Vanity/issues. Do not include personal data in a public
issue.
