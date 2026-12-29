import aiosqlite
import discord

from utils.db import delete_temp_ban
from utils.server_settings import get_google_form_link

from . import shared


class AppealView(discord.ui.View):
    """View with a button to submit a ban appeal."""

    def __init__(self, url: str) -> None:
        super().__init__(timeout=None)
        self.add_item(
            discord.ui.Button(
                label="Submit Ban Appeal",
                style=discord.ButtonStyle.link,
                url=url,
            )
        )


def appeal_view(guild_id: int) -> AppealView | None:
    url = get_google_form_link(guild_id)
    return AppealView(url) if url else None


class WarningActionView(discord.ui.View):
    """View that appears when a user hits the warning limit, offering actions."""

    def __init__(
        self,
        member: discord.Member,
        reason: str,
        db: aiosqlite.Connection,
        evidence: str | None = None,
    ) -> None:
        super().__init__(timeout=60)
        self.member = member
        self.reason = reason
        self.db = db
        self.evidence = evidence
        self.message: discord.Message | None = None

    def _disable_all(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

    async def on_timeout(self) -> None:
        self._disable_all()
        if self.message:
            try:
                await self.message.edit(
                    content="This prompt has expired. Run the command again if needed.",
                    view=self,
                )
            except discord.HTTPException:
                pass

    async def _check_hierarchy(self, interaction: discord.Interaction) -> bool:
        err = shared.hierarchy_error(interaction, self.member)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return False
        return True

    async def _check_permission(
        self,
        interaction: discord.Interaction,
        permission: str,
        label: str,
    ) -> bool:
        user = interaction.user
        if not isinstance(user, discord.Member) or not getattr(
            user.guild_permissions,
            permission,
            False,
        ):
            await interaction.response.send_message(
                f"You need {label} permission to use this action.",
                ephemeral=True,
            )
            return False
        return True

    async def _start_action(
        self,
        interaction: discord.Interaction,
        content: str,
    ) -> None:
        self._disable_all()
        await interaction.response.edit_message(content=content, view=self)

    @discord.ui.button(label="Warn Again", style=discord.ButtonStyle.primary)
    async def warn_again(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._check_hierarchy(interaction):
            return

        await self._start_action(interaction, "Applying warning...")

        uid, gid = str(self.member.id), str(interaction.guild_id)
        mod_id = str(interaction.user.id)
        total = await shared.insert_warning(self.db, uid, gid, self.reason, mod_id)
        case_number = await shared.create_mod_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=self.member.id,
            action="Warning",
            reason=self.reason,
            moderator_id=interaction.user.id,
            evidence=self.evidence,
        )

        await shared.send_dm(
            self.member,
            shared.dm_embed(
                "You Have Been Warned",
                shared.COLOUR_WARN,
                interaction.guild.name,
                self.reason,
                "Please follow the server rules to avoid further action.",
                None,
            ),
        )
        await shared.send_log(
            interaction.client,
            shared.log_embed(
                "Warning Issued",
                shared.COLOUR_WARN,
                self.member,
                self.reason,
                interaction.user,
                [("Total Warnings", str(total))],
                case_number,
            ),
            interaction.guild_id,
        )

        await interaction.edit_original_response(
            content=(
                f"{self.member.mention} has been warned again. "
                f"Case `#{case_number}` created. Total warnings: **{total}**"
            ),
            view=self,
        )
        self.stop()

    @discord.ui.button(label="Kick", style=discord.ButtonStyle.danger)
    async def kick_member(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._check_permission(interaction, "kick_members", "Kick Members"):
            return
        if not await self._check_hierarchy(interaction):
            return

        await self._start_action(interaction, "Kicking member...")

        uid, gid = str(self.member.id), str(interaction.guild_id)
        await shared.send_dm(
            self.member,
            shared.dm_embed(
                "You Have Been Kicked",
                shared.COLOUR_KICK,
                interaction.guild.name,
                self.reason,
                "You may rejoin the server but please follow the rules.",
                None,
            ),
        )

        try:
            await self.member.kick(reason=self.reason)
        except discord.Forbidden:
            await interaction.edit_original_response(
                content="I don't have permission to kick that member.",
                view=self,
            )
            return

        await shared.log_mod_action(
            self.db, uid, gid, "Kick", self.reason, str(interaction.user.id)
        )
        case_number = await shared.create_mod_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=self.member.id,
            action="Kick",
            reason=self.reason,
            moderator_id=interaction.user.id,
            evidence=self.evidence,
        )
        await shared.send_log(
            interaction.client,
            shared.log_embed(
                "Member Kicked",
                shared.COLOUR_KICK,
                self.member,
                self.reason,
                interaction.user,
                case_number=case_number,
            ),
            interaction.guild_id,
        )

        await interaction.edit_original_response(
            content=f"{self.member.mention} has been kicked. Case `#{case_number}` created.",
            view=self,
        )
        self.stop()

    @discord.ui.button(label="Ban", style=discord.ButtonStyle.danger)
    async def ban_member(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._check_permission(interaction, "ban_members", "Ban Members"):
            return
        if not await self._check_hierarchy(interaction):
            return

        await self._start_action(interaction, "Banning member...")

        uid, gid = str(self.member.id), str(interaction.guild_id)
        await shared.send_dm(
            self.member,
            shared.dm_embed(
                "You Have Been Banned",
                shared.COLOUR_BAN,
                interaction.guild.name,
                self.reason,
                "If you think this was a mistake, submit an appeal.",
                None,
            ),
            view=appeal_view(interaction.guild_id),
        )

        try:
            await self.member.ban(reason=self.reason)
        except discord.Forbidden:
            await interaction.edit_original_response(
                content="I don't have permission to ban that member.",
                view=self,
            )
            return

        await delete_temp_ban(self.db, interaction.guild_id, self.member.id)
        await shared.log_mod_action(
            self.db, uid, gid, "Ban", self.reason, str(interaction.user.id)
        )
        case_number = await shared.create_mod_case(
            self.db,
            guild_id=interaction.guild_id,
            user_id=self.member.id,
            action="Ban",
            reason=self.reason,
            moderator_id=interaction.user.id,
            evidence=self.evidence,
            appeal_status="eligible",
        )
        await shared.send_log(
            interaction.client,
            shared.log_embed(
                "Member Banned",
                shared.COLOUR_BAN,
                self.member,
                self.reason,
                interaction.user,
                case_number=case_number,
            ),
            interaction.guild_id,
        )

        await interaction.edit_original_response(
            content=f"{self.member.mention} has been banned. Case `#{case_number}` created.",
            view=self,
        )
        self.stop()


class RemoveWarningSelect(discord.ui.Select):
    """Dropdown to select which warning to remove."""

    def __init__(
        self, warnings: list, member: discord.Member, db: aiosqlite.Connection
    ) -> None:
        self.member = member
        self.db = db
        # Keep audit log numbering consistent with the dropdown and /history.
        self.idx_map: dict[int, int] = {}
        options = []
        for idx, (w_id, reason, timestamp) in enumerate(warnings, start=1):
            self.idx_map[w_id] = idx
            options.append(
                discord.SelectOption(
                    label=f"#{idx} — {reason[:80]}",
                    description=f"Issued on {timestamp[:10]}",
                    value=str(w_id),
                )
            )
        super().__init__(
            placeholder="Select a warning to remove...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        self.disabled = True
        await interaction.response.defer(ephemeral=True)
        if interaction.guild_id != self.member.guild.id:
            await interaction.followup.send(
                "This warning belongs to a different server.",
                ephemeral=True,
            )
            return
        warning_id = int(self.values[0])
        uid, gid = str(self.member.id), str(interaction.guild_id)

        display_idx = self.idx_map.get(warning_id, warning_id)

        async with self.db.execute(
            """
            SELECT reason FROM warnings
            WHERE id = ? AND guild_id = ? AND user_id = ?
            """,
            (warning_id, gid, uid),
        ) as cur:
            row = await cur.fetchone()

        if not row:
            await interaction.followup.send("Warning not found.", ephemeral=True)
            return

        await self.db.execute(
            "DELETE FROM warnings WHERE id = ? AND guild_id = ? AND user_id = ?",
            (warning_id, gid, uid),
        )
        await self.db.commit()
        remaining = await shared.get_warning_count(self.db, uid, gid)

        await shared.send_log(
            interaction.client,
            shared.log_embed(
                "Warning Removed",
                shared.COLOUR_REMOVE,
                self.member,
                row[0],
                interaction.user,
                [
                    ("Removed Warning", f"`#{display_idx}` — {row[0]}"),
                    ("Remaining Warnings", str(remaining)),
                ],
            ),
            interaction.guild_id,
        )

        await interaction.followup.send(
            f"Warning removed from {self.member.mention}. "
            f"They now have **{remaining}** warning(s).",
            ephemeral=True,
        )


class RemoveWarningView(discord.ui.View):
    """View containing the remove warning dropdown."""

    def __init__(
        self, warnings: list, member: discord.Member, db: aiosqlite.Connection
    ) -> None:
        super().__init__(timeout=60)
        self.add_item(RemoveWarningSelect(warnings, member, db))

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True


class RemoveNoteSelect(discord.ui.Select):
    """Dropdown to select which note to remove."""

    def __init__(
        self, notes: list, member: discord.Member, db: aiosqlite.Connection
    ) -> None:
        self.member = member
        self.db = db
        # Keep audit log numbering consistent with the dropdown and /history.
        self.idx_map: dict[int, int] = {}
        options = []
        for idx, (n_id, note, timestamp) in enumerate(notes, start=1):
            self.idx_map[n_id] = idx
            options.append(
                discord.SelectOption(
                    label=f"#{idx} — {note[:80]}",
                    description=f"Added on {timestamp[:10]}",
                    value=str(n_id),
                )
            )
        super().__init__(
            placeholder="Select a note to remove...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        self.disabled = True
        await interaction.response.defer(ephemeral=True)
        if interaction.guild_id != self.member.guild.id:
            await interaction.followup.send(
                "This note belongs to a different server.",
                ephemeral=True,
            )
            return
        note_id = int(self.values[0])
        uid, gid = str(self.member.id), str(interaction.guild_id)

        display_idx = self.idx_map.get(note_id, note_id)

        async with self.db.execute(
            """
            SELECT note FROM mod_notes
            WHERE id = ? AND guild_id = ? AND user_id = ?
            """,
            (note_id, gid, uid),
        ) as cur:
            row = await cur.fetchone()

        if not row:
            await interaction.followup.send("Note not found.", ephemeral=True)
            return

        await self.db.execute(
            "DELETE FROM mod_notes WHERE id = ? AND guild_id = ? AND user_id = ?",
            (note_id, gid, uid),
        )
        await self.db.commit()

        async with self.db.execute(
            "SELECT COUNT(*) FROM mod_notes WHERE user_id = ? AND guild_id = ?",
            (uid, gid),
        ) as cur:
            remaining = (await cur.fetchone())[0]

        log_embed = discord.Embed(
            title="Mod Note Removed",
            color=shared.COLOUR_REMOVE,
            timestamp=discord.utils.utcnow(),
        )
        log_embed.add_field(
            name="User", value=f"{self.member.mention} ({self.member.id})", inline=False
        )
        log_embed.add_field(
            name="Removed Note", value=f"`#{display_idx}` — {row[0]}", inline=False
        )
        log_embed.add_field(
            name="Removed by", value=interaction.user.mention, inline=False
        )
        log_embed.add_field(name="Remaining Notes", value=str(remaining), inline=False)
        await shared.send_log(interaction.client, log_embed, interaction.guild_id)

        await interaction.followup.send(
            f"Note removed from {self.member.mention}'s record. "
            f"They now have **{remaining}** note(s).",
            ephemeral=True,
        )


class RemoveNoteView(discord.ui.View):
    """View containing the remove note dropdown."""

    def __init__(
        self, notes: list, member: discord.Member, db: aiosqlite.Connection
    ) -> None:
        super().__init__(timeout=60)
        self.add_item(RemoveNoteSelect(notes, member, db))

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
