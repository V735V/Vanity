from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord import app_commands

from cogs import lockdown
from cogs.moderation import shared
from cogs.moderation.actions import ModerationActions
from utils.lockdown import get_permission_snapshots

GUILD_ID = 1
MEMBER_ID = 42
MODERATOR_ID = 7
OWNER_ID = 99


class FakeRole:
    def __init__(self, role_id: int, name: str) -> None:
        self.id = role_id
        self.name = name


def make_channel(kind: type, channel_id: int, overwrites: dict) -> MagicMock:
    channel = MagicMock(spec=kind)
    channel.id = channel_id

    def overwrites_for(role):
        allow, deny = overwrites.get(role, discord.PermissionOverwrite()).pair()
        return discord.PermissionOverwrite.from_pair(allow, deny)

    async def set_permissions(role, *, overwrite):
        if overwrite is None:
            overwrites.pop(role, None)
        else:
            overwrites[role] = overwrite

    channel.overwrites_for.side_effect = overwrites_for
    channel.set_permissions = AsyncMock(side_effect=set_permissions)
    return channel


@pytest.fixture
def server():
    everyone = FakeRole(GUILD_ID, "@everyone")
    moderator = FakeRole(2, "Moderator")
    roles = [everyone, moderator]
    return SimpleNamespace(
        id=GUILD_ID,
        default_role=everyone,
        moderator=moderator,
        roles=roles,
        get_role=lambda role_id: next((r for r in roles if r.id == role_id), None),
    )


@pytest.mark.parametrize("original", [False, None, True])
@pytest.mark.parametrize(
    ("kind", "permission"),
    [(discord.TextChannel, "send_messages"), (discord.VoiceChannel, "connect")],
)
async def test_unlock_restores_original_permissions(
    db, server, kind, permission, original
) -> None:
    overwrites = {
        server.default_role: discord.PermissionOverwrite(
            view_channel=True, **{permission: original}
        )
    }
    channel = make_channel(kind, 10, overwrites)

    assert await lockdown.lock_channel(db, channel, None, server)
    assert getattr(overwrites[server.default_role], permission) is False
    assert getattr(overwrites[server.moderator], permission) is True

    # Locking again must not replace the saved original with the locked value.
    assert await lockdown.lock_channel(db, channel, None, server)
    assert await lockdown.unlock_channel(db, channel, None, server)

    assert getattr(overwrites[server.default_role], permission) is original
    assert overwrites[server.default_role].view_channel is True
    assert server.moderator not in overwrites
    assert await get_permission_snapshots(db, GUILD_ID, 10) == []


async def test_unlock_ignores_channels_that_were_never_locked(db, server) -> None:
    overwrites = {server.default_role: discord.PermissionOverwrite(send_messages=False)}
    channel = make_channel(discord.TextChannel, 11, overwrites)

    assert not await lockdown.unlock_channel(db, channel, None, server)
    channel.set_permissions.assert_not_awaited()


async def test_failed_unlock_can_be_retried(db, server) -> None:
    overwrites = {server.default_role: discord.PermissionOverwrite(send_messages=False)}
    channel = make_channel(discord.TextChannel, 12, overwrites)
    await lockdown.lock_channel(db, channel, None, server)

    working = channel.set_permissions
    response = MagicMock(status=403, reason="Forbidden")
    channel.set_permissions = AsyncMock(side_effect=discord.Forbidden(response, "no"))
    with pytest.raises(discord.Forbidden):
        await lockdown.unlock_channel(db, channel, None, server)
    assert await get_permission_snapshots(db, GUILD_ID, 12)

    channel.set_permissions = working
    assert await lockdown.unlock_channel(db, channel, None, server)
    assert overwrites[server.default_role].send_messages is False


async def test_unlock_works_before_the_cache_catches_up(db, server) -> None:
    channel = make_channel(discord.TextChannel, 13, {})
    channel.set_permissions = AsyncMock()  # The cached overwrites never change.
    await lockdown.lock_channel(db, channel, None, server)
    channel.set_permissions.reset_mock()

    await lockdown.unlock_channel(db, channel, None, server)
    channel.set_permissions.assert_any_await(server.default_role, overwrite=None)


@pytest.fixture
def moderation(db):
    guild = MagicMock(id=GUILD_ID, owner_id=OWNER_ID)
    guild.unban = AsyncMock()
    guild.get_channel.return_value = None
    user = MagicMock(id=MEMBER_ID, send=AsyncMock())
    bot = MagicMock(db=db, fetch_user=AsyncMock(return_value=user))
    bot.get_guild.return_value = guild
    bot.user.id = 5
    member = MagicMock(id=MEMBER_ID, top_role=1, ban=AsyncMock(), send=AsyncMock())
    return SimpleNamespace(cog=ModerationActions(bot), guild=guild, user=user, member=member)


def make_interaction(guild, user_id: int = MODERATOR_ID, top_role: int = 10) -> MagicMock:
    interaction = MagicMock(guild=guild, guild_id=GUILD_ID)
    interaction.user = MagicMock(id=user_id, top_role=top_role)
    interaction.response.is_done.return_value = True
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    return interaction


async def _tempban(moderation) -> None:
    await ModerationActions.tempban.callback(
        moderation.cog,
        make_interaction(moderation.guild),
        moderation.member,
        app_commands.Choice(name="1 hour", value=3_600),
        "reason",
    )


async def _run_expiry_after_deadline(db, moderation) -> None:
    await db.execute("UPDATE temp_bans SET expires_at = '2000-01-01T00:00:00+00:00'")
    await db.commit()
    moderation.guild.unban.reset_mock()
    await ModerationActions.expire_temp_bans.coro(moderation.cog)


async def test_expired_tempban_is_lifted(db, moderation) -> None:
    await _tempban(moderation)
    await _run_expiry_after_deadline(db, moderation)
    moderation.guild.unban.assert_awaited_once()


async def test_permanent_ban_cancels_an_old_tempban(db, moderation) -> None:
    await _tempban(moderation)
    await ModerationActions.ban.callback(
        moderation.cog, make_interaction(moderation.guild), moderation.member, "permanent"
    )
    await _run_expiry_after_deadline(db, moderation)
    moderation.guild.unban.assert_not_awaited()


async def test_unban_command_cancels_tempban(db, moderation) -> None:
    await _tempban(moderation)
    await ModerationActions.unban.callback(
        moderation.cog, make_interaction(moderation.guild), str(MEMBER_ID), "forgiven"
    )
    await _run_expiry_after_deadline(db, moderation)
    moderation.guild.unban.assert_not_awaited()


async def test_unban_outside_the_bot_cancels_tempban(db, moderation) -> None:
    await _tempban(moderation)
    await moderation.cog.on_member_unban(moderation.guild, moderation.user)
    await _run_expiry_after_deadline(db, moderation)
    moderation.guild.unban.assert_not_awaited()


def test_hierarchy_rules_respect_server_ownership(moderation) -> None:
    guild, member = moderation.guild, moderation.member

    owner = make_interaction(guild, user_id=OWNER_ID, top_role=0)
    assert shared.hierarchy_error(owner, member) is None

    low_moderator = make_interaction(guild, top_role=1)
    assert "equal or higher role" in shared.hierarchy_error(low_moderator, member)

    owner_member = MagicMock(id=OWNER_ID, top_role=0)
    assert "server owner" in shared.hierarchy_error(make_interaction(guild), owner_member)


async def test_unexpected_command_errors_are_logged_and_reported(moderation, caplog) -> None:
    interaction = make_interaction(moderation.guild)
    error = app_commands.CommandInvokeError(ModerationActions.kick, RuntimeError("boom"))

    with caplog.at_level(logging.ERROR):
        await moderation.cog._handle_command_error(interaction, error, "kick members")

    assert "boom" in caplog.text
    interaction.followup.send.assert_awaited_once()
