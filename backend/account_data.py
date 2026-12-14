"""Account profile and training journal. Confirmed chat memory has its own lifecycle."""
import sqlite3
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from .schemas import AccountData, JournalEntry, UserProfile


class AccountDataStore:
    def __init__(self, connection: sqlite3.Connection, user_id: str):
        self.db = connection
        self.user_id = user_id

    def profile(self) -> tuple[UserProfile | None, int]:
        row = self.db.execute(
            "SELECT profile_payload, revision FROM account_data WHERE user_id = ?", (self.user_id,)
        ).fetchone()
        if row is None:
            return None, 0
        payload, revision = row
        return UserProfile.model_validate_json(payload) if payload else None, revision

    def journal(self, limit: int = -1) -> list[JournalEntry]:
        rows = self.db.execute(
            """SELECT payload FROM training_journal WHERE user_id = ?
               ORDER BY date DESC, rowid DESC LIMIT ?""",
            (self.user_id, limit),
        )
        return [JournalEntry.model_validate_json(payload) for payload, in rows]

    def read(self) -> AccountData:
        profile, _ = self.profile()
        return AccountData(profile=profile, journal=self.journal())

    def save_profile(self, profile: UserProfile):
        with self.db:
            self.db.execute(
                """INSERT INTO account_data (user_id, profile_payload, revision) VALUES (?, ?, 1)
                   ON CONFLICT(user_id) DO UPDATE SET profile_payload = excluded.profile_payload,
                       revision = account_data.revision + 1
                   WHERE account_data.profile_payload IS NOT excluded.profile_payload""",
                (self.user_id, profile.model_dump_json()),
            )

    def _insert_journal(self, entry: JournalEntry) -> bool:
        return bool(self.db.execute(
            """INSERT INTO training_journal (user_id, id, date, payload)
               SELECT ?, ?, ?, ? WHERE NOT EXISTS (
                   SELECT 1 FROM deleted_journal_entries WHERE user_id = ? AND id = ?
               )
               ON CONFLICT(user_id, id) DO NOTHING""",
            (self.user_id, str(entry.id), entry.date.isoformat(), entry.model_dump_json(),
             self.user_id, str(entry.id)),
        ).rowcount)

    def _journal_changed(self):
        self.db.execute(
            """INSERT INTO account_data (user_id, revision) VALUES (?, 1)
               ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1""",
            (self.user_id,),
        )

    def add_entry(self, entry: JournalEntry) -> JournalEntry:
        with self.db:
            if self._insert_journal(entry):
                self._journal_changed()
                return entry
            row = self.db.execute(
                "SELECT payload FROM training_journal WHERE user_id = ? AND id = ?",
                (self.user_id, str(entry.id)),
            ).fetchone()
            if row is None:
                raise HTTPException(409, "Эта запись уже удалена")
            saved = JournalEntry.model_validate_json(row[0])
            if entry != saved:
                raise HTTPException(409, "Запись с таким идентификатором уже существует")
            return saved

    def remove_entry(self, entry_id: UUID):
        with self.db:
            if self.db.execute(
                "DELETE FROM training_journal WHERE user_id = ? AND id = ?",
                (self.user_id, str(entry_id)),
            ).rowcount:
                self.db.execute("INSERT INTO deleted_journal_entries (user_id, id) VALUES (?, ?)",
                                (self.user_id, str(entry_id)))
                self._journal_changed()

    def import_data(self, data: AccountData):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if data.profile is not None:
                self.db.execute(
                    """INSERT INTO account_data (user_id, profile_payload, revision) VALUES (?, ?, 1)
                       ON CONFLICT(user_id) DO UPDATE SET profile_payload = excluded.profile_payload,
                           revision = account_data.revision + 1
                       WHERE account_data.profile_payload IS NULL""",
                    (self.user_id, data.profile.model_dump_json()),
                )
            inserted = sum(self._insert_journal(entry) for entry in reversed(data.journal))
            if inserted:
                self._journal_changed()


async def get_account_data(request: Request) -> AccountDataStore:
    return AccountDataStore(request.app.state.db, request.state.user_id)


Store = Annotated[AccountDataStore, Depends(get_account_data)]
router = APIRouter(prefix="/api/account-data", tags=["Профиль и прогресс"])


@router.get("")
async def read_data(store: Store) -> AccountData:
    return store.read()


@router.post("/import")
async def import_data(body: AccountData, store: Store) -> AccountData:
    store.import_data(body)
    return store.read()


@router.put("/profile")
async def save_profile(body: UserProfile, store: Store) -> UserProfile:
    store.save_profile(body)
    return body


@router.put("/journal")
async def add_entry(body: JournalEntry, store: Store) -> JournalEntry:
    return store.add_entry(body)


@router.delete("/journal/{entry_id}", status_code=204)
async def remove_entry(entry_id: UUID, store: Store):
    store.remove_entry(entry_id)
