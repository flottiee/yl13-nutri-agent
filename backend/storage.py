import re
import sqlite3
from datetime import UTC, datetime
from uuid import UUID, uuid4

from .baskets import MealPlanState
from .memory import fact_text, memory_key
from .schemas import ActionProposal, Dialog, HistoryMessage, JournalEntry, MemoryItem, MessageExchange, StoredExchange


def migrate(connection: sqlite3.Connection):
    with connection:
        connection.executescript("""
            PRAGMA foreign_keys = ON;
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY, yandex_id TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
                expires_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires_at);
            CREATE TABLE IF NOT EXISTS oauth_states (
                state_hash TEXT PRIMARY KEY, verifier_hash TEXT NOT NULL, expires_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS used_codes (
                fingerprint BLOB PRIMARY KEY, expires_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS live_chat_usage (
                day TEXT PRIMARY KEY, requests INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS profile (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS account_data (
                user_id TEXT PRIMARY KEY NOT NULL REFERENCES users(id),
                profile_payload TEXT,
                revision INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS training_journal (
                user_id TEXT NOT NULL REFERENCES users(id),
                id TEXT NOT NULL, date TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY (user_id, id)
            );
            CREATE INDEX IF NOT EXISTS training_journal_recent ON training_journal (user_id, date DESC);
            CREATE TABLE IF NOT EXISTS deleted_journal_entries (
                user_id TEXT NOT NULL REFERENCES users(id), id TEXT NOT NULL,
                PRIMARY KEY (user_id, id)
            );
            CREATE TABLE IF NOT EXISTS dialogs (
                id TEXT PRIMARY KEY, payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meal_plans (
                dialog_id TEXT PRIMARY KEY REFERENCES dialogs(id),
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS exchanges (
                dialog_id TEXT NOT NULL REFERENCES dialogs(id),
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS exchanges_dialog ON exchanges(dialog_id);
            CREATE TABLE IF NOT EXISTS memory (
                id TEXT PRIMARY KEY, dialog_id TEXT NOT NULL REFERENCES dialogs(id),
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS memory_dialog ON memory(dialog_id);
            CREATE TABLE IF NOT EXISTS actions (
                id TEXT PRIMARY KEY, dialog_id TEXT NOT NULL REFERENCES dialogs(id),
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS actions_dialog ON actions(dialog_id);
        """)
        # Legacy owner hashes cannot establish ownership of an account.
        for table in ("dialogs", "profile"):
            columns = {r[1] for r in connection.execute(f"PRAGMA table_info({table})")}
            if "user_id" not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN user_id TEXT REFERENCES users(id)")
            connection.execute(f"CREATE INDEX IF NOT EXISTS {table}_user ON {table}(user_id)")
        if "superseded" not in {row[1] for row in connection.execute("PRAGMA table_info(profile)")}:
            connection.execute("ALTER TABLE profile ADD COLUMN superseded INTEGER NOT NULL DEFAULT 0")
        if "account_revision" not in {row[1] for row in connection.execute("PRAGMA table_info(exchanges)")}:
            connection.execute("ALTER TABLE exchanges ADD COLUMN account_revision INTEGER")
        connection.execute("""
            UPDATE actions SET payload=json_set(payload,'$.status','unknown')
            WHERE dialog_id IN (SELECT id FROM dialogs WHERE user_id IS NOT NULL)
              AND json_extract(payload,'$.status')='processing'
        """)


def touch_account_revision(connection: sqlite3.Connection, user_id: str) -> None:
    connection.execute(
        """INSERT INTO account_data (user_id, revision) VALUES (?, 1)
           ON CONFLICT(user_id) DO UPDATE SET revision = revision + 1""",
        (user_id,),
    )


def insert_journal_entry(connection, user_id, entry):
    return bool(connection.execute(
        """INSERT INTO training_journal (user_id, id, date, payload)
           SELECT ?, ?, ?, ? WHERE NOT EXISTS (
               SELECT 1 FROM deleted_journal_entries WHERE user_id = ? AND id = ?
           )
           ON CONFLICT(user_id, id) DO NOTHING""",
        (user_id, str(entry.id), entry.date.isoformat(), entry.model_dump_json(), user_id, str(entry.id)),
    ).rowcount)


def same_workout(left, right):
    def key(entry):
        name = fact_text(entry.name)
        if entry.kind == "strength" and name == "жим лежа":
            name = "жим штанги лежа"
        details = re.sub(r"(?<=\d)\s*[xх×]\s*(?=\d)", " × ", entry.secondary, flags=re.I)
        return entry.date, entry.kind, name, entry.value, fact_text(details)

    return key(left) == key(right)


def reserve_live_chat(connection: sqlite3.Connection, day: str, limit: int) -> bool:
    with connection:
        return connection.execute(
            """INSERT INTO live_chat_usage (day, requests) VALUES (?, 1)
               ON CONFLICT(day) DO UPDATE SET requests=requests+1 WHERE requests<?""",
            (day, limit),
        ).rowcount == 1


class DialogStore:
    """A fresh view per request. Never change identity on the shared connection."""

    def __init__(self, connection: sqlite3.Connection, user_id: str):
        self.connection = connection
        self.user_id = user_id

    def create_dialog(
        self, dialog: Dialog, memory: list[MemoryItem], actions: list[ActionProposal]
    ) -> None:
        dialog_id = str(dialog.id)
        with self.connection:
            self.connection.execute(
                "INSERT INTO dialogs (id, payload, user_id) VALUES (?, ?, ?)",
                (dialog_id, dialog.model_dump_json(), self.user_id),
            )
            self.connection.executemany(
                "INSERT INTO memory (id, dialog_id, payload) VALUES (?, ?, ?)",
                [(str(item.id), dialog_id, item.model_dump_json()) for item in memory],
            )
            self.connection.executemany(
                "INSERT INTO actions (id, dialog_id, payload) VALUES (?, ?, ?)",
                [(str(item.id), dialog_id, item.model_dump_json()) for item in actions],
            )

    def get_dialog(self, dialog_id: UUID) -> Dialog | None:
        row = self.connection.execute(
            "SELECT payload FROM dialogs WHERE id = ? AND user_id = ?", (str(dialog_id), self.user_id)
        ).fetchone()
        return Dialog.model_validate_json(row[0]) if row else None

    def list_dialogs(self, persona: str | None = None) -> list[Dialog]:
        rows = self.connection.execute("SELECT payload FROM dialogs WHERE user_id=? ORDER BY rowid DESC", (self.user_id,))
        dialogs = [Dialog.model_validate_json(payload) for payload, in rows]
        if persona is not None:
            dialogs = [dialog for dialog in dialogs if (dialog.persona or "combined") == persona]
        return dialogs

    def append_exchange(self, dialog_id: UUID, exchange: MessageExchange, action=None,
                        *, account_revision: int | None = None, meal_state: MealPlanState | None = None,
                        replaces_basket: UUID | None = None) -> None:
        with self.connection:
            self.connection.execute(
                """INSERT INTO exchanges (dialog_id, payload, account_revision)
                   SELECT id, ?, ? FROM dialogs WHERE id=? AND user_id=?""",
                (exchange.model_dump_json(), account_revision, str(dialog_id), self.user_id),
            )

            if meal_state:
                self.connection.execute(
                    """INSERT INTO meal_plans (dialog_id, payload)
                       SELECT id, ? FROM dialogs WHERE id=? AND user_id=?
                       ON CONFLICT(dialog_id) DO UPDATE SET payload=excluded.payload""",
                    (meal_state.model_dump_json(), str(dialog_id), self.user_id),
                )
            proposal_version = action.basket_plan_version if action and action.kind == "create_basket" else None
            if meal_state or proposal_version is not None:
                self.connection.execute(
                    """UPDATE actions SET payload=json_set(payload,'$.status','stale','$.description',?)
                       WHERE dialog_id=(SELECT id FROM dialogs WHERE id=? AND user_id=?)
                         AND json_extract(payload,'$.kind')='create_basket'
                         AND json_extract(payload,'$.status')='pending'
                         AND json_extract(payload,'$.basket_plan_version') IS NOT NULL
                         AND (? IS NOT NULL OR json_extract(payload,'$.basket_plan_version') <> ?)""",
                    ("Состав корзины устарел. Проверьте новый подбор.", str(dialog_id), self.user_id,
                     proposal_version, meal_state.version if meal_state else None),
                )
            if action and replaces_basket:
                self.connection.execute(
                    """UPDATE actions SET payload=json_set(payload,'$.status','stale','$.description',?)
                       WHERE id=? AND dialog_id=(SELECT id FROM dialogs WHERE id=? AND user_id=?)
                         AND json_extract(payload,'$.kind')='create_basket'
                         AND json_extract(payload,'$.status')='pending'""",
                    ("Количество в корзине изменилось. Проверьте новый состав.",
                     str(replaces_basket), str(dialog_id), self.user_id),
                )
            if action:
                self.insert_action(dialog_id, action)

    def insert_action(self, dialog_id, action):
        self.connection.execute("INSERT INTO actions SELECT ?, id, ? FROM dialogs WHERE id=? AND user_id=?",
                                (str(action.id), action.model_dump_json(), str(dialog_id), self.user_id))

    def list_messages(self, dialog_id: UUID) -> list[HistoryMessage]:
        rows = self.connection.execute(
            "SELECT payload FROM exchanges WHERE dialog_id = (SELECT id FROM dialogs WHERE id=? AND user_id=?) ORDER BY rowid", (str(dialog_id), self.user_id)
        )
        history = []
        for payload, in rows:
            exchange = MessageExchange.model_validate_json(payload)
            history.extend((exchange.user_message, exchange.assistant_message))
        return history

    def list_memory(self, dialog_id: UUID) -> list[MemoryItem]:
        rows = self.connection.execute(
            "SELECT payload FROM memory WHERE dialog_id = (SELECT id FROM dialogs WHERE id=? AND user_id=?) ORDER BY rowid", (str(dialog_id), self.user_id)
        )
        return [MemoryItem.model_validate_json(payload) for payload, in rows]

    def get_memory(self, dialog_id: UUID, memory_id: UUID) -> MemoryItem | None:
        row = self.connection.execute(
            "SELECT payload FROM memory WHERE id = ? AND dialog_id = (SELECT id FROM dialogs WHERE id=? AND user_id=?)",
            (str(memory_id), str(dialog_id), self.user_id),
        ).fetchone()
        return MemoryItem.model_validate_json(row[0]) if row else None

    def update_memory(self, dialog_id: UUID, item: MemoryItem) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE memory SET payload = ? WHERE id = ? AND dialog_id = (SELECT id FROM dialogs WHERE id=? AND user_id=?)",
                (item.model_dump_json(), str(item.id), str(dialog_id), self.user_id),
            )

    def delete_memory(self, dialog_id: UUID, memory_id: UUID) -> bool:
        with self.connection:
            result = self.connection.execute(
                "DELETE FROM memory WHERE id = ? AND dialog_id = (SELECT id FROM dialogs WHERE id=? AND user_id=?)",
                (str(memory_id), str(dialog_id), self.user_id),
            )
        return result.rowcount == 1

    def list_actions(self, dialog_id: UUID) -> list[ActionProposal]:
        rows = self.connection.execute(
            "SELECT payload FROM actions WHERE dialog_id = (SELECT id FROM dialogs WHERE id=? AND user_id=?) ORDER BY rowid", (str(dialog_id), self.user_id)
        )
        return [ActionProposal.model_validate_json(payload) for payload, in rows]

    def get_action(self, dialog_id: UUID, action_id: UUID) -> ActionProposal | None:
        row = self.connection.execute(
            "SELECT payload FROM actions WHERE id = ? AND dialog_id = (SELECT id FROM dialogs WHERE id=? AND user_id=?)",
            (str(action_id), str(dialog_id), self.user_id),
        ).fetchone()
        return ActionProposal.model_validate_json(row[0]) if row else None

    def update_action(self, dialog_id: UUID, action: ActionProposal) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE actions SET payload = ? WHERE id = ? AND dialog_id = (SELECT id FROM dialogs WHERE id=? AND user_id=?)",
                (action.model_dump_json(), str(action.id), str(dialog_id), self.user_id),
            )

    def _active_facts(self):
        rows = self.connection.execute(
            """SELECT payload FROM profile WHERE user_id=? AND superseded=0
               ORDER BY json_extract(payload,'$.updated_at') DESC, rowid DESC""",
            (self.user_id,),
        )
        return (MemoryItem.model_validate_json(payload) for payload, in rows)

    def profile(self, limit=None):
        items = {}
        for item in self._active_facts():
            items.setdefault(memory_key(item.content, item.kind, item.subject), item)
            if limit is not None and len(items) >= limit:
                break
        return list(items.values())

    def same_preference(self, content, kind=None, subject=None):
        key = memory_key(content, kind, subject)
        return next((item for item in self._active_facts()
                     if memory_key(item.content, item.kind, item.subject) == key), None)

    def _supersede_facts(self, keys, keep_id=None):
        ids = [(self.user_id, str(item.id)) for item in self._active_facts()
               if item.id != keep_id and memory_key(item.content, item.kind, item.subject) in keys]
        self.connection.executemany("UPDATE profile SET superseded=1 WHERE user_id=? AND id=?", ids)

    def _apply_memory(self, action):
        if action.kind == "save_memory":
            current = self.same_preference(action.description, action.memory_kind, action.memory_subject)
            if current:
                if fact_text(current.content) != fact_text(action.description):
                    action.status = "stale"
                return
            item = MemoryItem(id=uuid4(), content=action.description, is_demo=False,
                              updated_at=datetime.now(UTC), kind=action.memory_kind, subject=action.memory_subject)
            self.connection.execute("INSERT INTO profile (id, owner, user_id, payload) VALUES (?, '', ?, ?)",
                                    (str(item.id), self.user_id, item.model_dump_json()))
        else:
            row = self.connection.execute(
                "SELECT payload FROM profile WHERE user_id=? AND id=? AND superseded=0",
                (self.user_id, str(action.memory_id)),
            ).fetchone()
            item = MemoryItem.model_validate_json(row[0]) if row else None
            current = self.same_preference(item.content, item.kind, item.subject) if item else None
            if (item is None or item.updated_at != action.previous_update
                    or current is None or current.id != item.id):
                action.status = "stale"
                return
            old_key = memory_key(item.content, item.kind, item.subject)
            if action.kind == "delete_memory":
                self._supersede_facts({old_key}, keep_id=item.id)
                self.connection.execute("DELETE FROM profile WHERE user_id=? AND id=?", (self.user_id, str(item.id)))
            else:
                new_key = memory_key(action.description, action.memory_kind, action.memory_subject)
                conflict = (self.same_preference(action.description, action.memory_kind, action.memory_subject)
                            if new_key != old_key else None)
                if conflict is not None:
                    action.status = "stale"
                    return
                item.content = action.description
                item.kind = action.memory_kind
                item.subject = action.memory_subject
                item.updated_at = datetime.now(UTC)
                self._supersede_facts({old_key}, keep_id=item.id)
                self.connection.execute("UPDATE profile SET payload=? WHERE user_id=? AND id=?",
                                        (item.model_dump_json(), self.user_id, str(item.id)))
        touch_account_revision(self.connection, self.user_id)

    def _apply_workout(self, action):
        entry = action.journal_entry
        previous = action.previous_journal
        if entry is None or (action.kind == "edit_workout" and (previous is None or entry.id != previous.id)):
            action.status = "stale"
            return
        rows = self.connection.execute(
            "SELECT payload FROM training_journal WHERE user_id=? AND (date=? OR id=?)",
            (self.user_id, entry.date.isoformat(), str(entry.id)),
        )
        current = [JournalEntry.model_validate_json(payload) for payload, in rows]
        if previous is not None and previous not in current:
            action.status = "stale"
            return
        duplicate = next((row for row in current if same_workout(row, entry)), None)
        if duplicate:
            if previous is not None and duplicate.id != previous.id:
                action.status = "stale"
            else:
                action.journal_entry = duplicate
            return
        if previous is not None:
            self.connection.execute(
                "UPDATE training_journal SET date=?, payload=? WHERE user_id=? AND id=?",
                (entry.date.isoformat(), entry.model_dump_json(), self.user_id, str(entry.id)),
            )
        elif not insert_journal_entry(self.connection, self.user_id, entry):
            action.status = "stale"
            return
        touch_account_revision(self.connection, self.user_id)

    def recent(self, dialog_id, limit=16, *, oldest=False) -> list[tuple[StoredExchange, int | None]]:
        order = "ASC" if oldest else "DESC"
        rows = self.connection.execute(
            f"""SELECT payload, account_revision FROM exchanges
                WHERE dialog_id=(SELECT id FROM dialogs WHERE id=? AND user_id=?)
                ORDER BY rowid {order} LIMIT ?""",
            (str(dialog_id), self.user_id, limit),
        )
        return [(StoredExchange.model_validate_json(payload), revision)
                for payload, revision in reversed(rows.fetchall())]

    def shopping_history(self, dialog_id):
        rows = self.connection.execute(
            """SELECT payload FROM exchanges
               WHERE dialog_id=(SELECT id FROM dialogs WHERE id=? AND user_id=?)
                 AND (json_type(payload, '$.catalogue_products') = 'array'
                      OR json_extract(payload, '$.catalogue_focus') IS NOT NULL
                      OR json_extract(payload, '$.basket_attempt') = 1)
               ORDER BY rowid DESC LIMIT 16""",
            (str(dialog_id), self.user_id),
        )
        return [StoredExchange.model_validate_json(payload) for payload, in reversed(rows.fetchall())]

    def meal_state(self, dialog_id: UUID) -> MealPlanState | None:
        row = self.connection.execute(
            """SELECT payload FROM meal_plans WHERE dialog_id=
               (SELECT id FROM dialogs WHERE id=? AND user_id=?)""",
            (str(dialog_id), self.user_id),
        ).fetchone()
        return MealPlanState.model_validate_json(row[0]) if row else None

    def latest_basket(self, dialog_id: UUID) -> ActionProposal | None:
        row = self.connection.execute(
            """SELECT payload FROM actions WHERE dialog_id=
               (SELECT id FROM dialogs WHERE id=? AND user_id=?)
                 AND json_extract(payload,'$.kind')='create_basket'
               ORDER BY rowid DESC LIMIT 1""",
            (str(dialog_id), self.user_id),
        ).fetchone()
        return ActionProposal.model_validate_json(row[0]) if row else None

    def decide(self, dialog_id, action_id, confirm):
        """Claim exactly once. Commit before contacting the remote order service."""
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            action = self.get_action(dialog_id, action_id)
            if action is None:
                return None, False
            if action.status != "pending":
                return action, False
            action.status = "confirmed" if confirm else "rejected"
            if confirm and action.kind == "create_basket":
                row = self.connection.execute(
                    "SELECT revision FROM account_data WHERE user_id = ?", (self.user_id,)
                ).fetchone()
                plan = self.meal_state(dialog_id) if action.basket_plan_version is not None else None
                plan_current = action.basket_plan_version is None or (
                    plan is not None and plan.version == action.basket_plan_version
                )
                if plan_current and action.basket_account_revision == (row[0] if row else 0):
                    action.status = "processing"
                else:
                    action.status = "stale"
                    action.description = "Данные аккаунта или рацион изменились. Подберите корзину заново."
            elif confirm and action.kind == "create_order":
                action.status = "processing"
            elif confirm and action.kind in ("save_memory", "edit_memory", "delete_memory"):
                self._apply_memory(action)
            elif confirm and action.kind in ("save_workout", "edit_workout"):
                self._apply_workout(action)
            self.update_action(dialog_id, action)
        return action, True
