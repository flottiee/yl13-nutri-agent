import sqlite3
from datetime import datetime, timezone
from uuid import UUID, uuid4

from .schemas import ActionProposal, Dialog, HistoryMessage, MemoryItem, MessageExchange


class DialogStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        connection.executescript("""
            PRAGMA foreign_keys = ON;

            CREATE TABLE IF NOT EXISTS dialogs (
                id TEXT PRIMARY KEY, payload TEXT NOT NULL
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
        if "owner" not in {r[1] for r in connection.execute("PRAGMA table_info(dialogs)")}:
            connection.execute("ALTER TABLE dialogs ADD COLUMN owner TEXT")
        connection.executescript("""
            CREATE INDEX IF NOT EXISTS dialogs_owner ON dialogs(owner);
            CREATE TABLE IF NOT EXISTS profile (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS profile_owner ON profile(owner);
            UPDATE actions SET payload=json_set(payload,'$.status','unknown')
            WHERE json_extract(payload,'$.status')='processing';
        """)

    def create_dialog(
        self, owner: str, dialog: Dialog, memory: list[MemoryItem], actions: list[ActionProposal]
    ) -> None:
        dialog_id = str(dialog.id)
        with self.connection:
            self.connection.execute(
                "INSERT INTO dialogs (id, payload, owner) VALUES (?, ?, ?)",
                (dialog_id, dialog.model_dump_json(), owner),
            )
            self.connection.executemany(
                "INSERT INTO memory (id, dialog_id, payload) VALUES (?, ?, ?)",
                [(str(item.id), dialog_id, item.model_dump_json()) for item in memory],
            )
            self.connection.executemany(
                "INSERT INTO actions (id, dialog_id, payload) VALUES (?, ?, ?)",
                [(str(item.id), dialog_id, item.model_dump_json()) for item in actions],
            )

    def get_dialog(self, dialog_id: UUID, owner: str) -> Dialog | None:
        row = self.connection.execute(
            "SELECT payload FROM dialogs WHERE id = ? AND owner = ?", (str(dialog_id), owner)
        ).fetchone()
        return Dialog.model_validate_json(row[0]) if row else None

    def list_dialogs(self, owner: str, persona: str | None = None) -> list[Dialog]:
        rows = self.connection.execute("SELECT payload FROM dialogs WHERE owner=? ORDER BY rowid DESC", (owner,))
        dialogs = [Dialog.model_validate_json(payload) for payload, in rows]
        if persona is not None:
            dialogs = [dialog for dialog in dialogs if dialog.persona == persona]
        return dialogs

    def append_exchange(self, dialog_id: UUID, exchange: MessageExchange, action=None) -> None:
        with self.connection:
            self.connection.execute(
                "INSERT INTO exchanges (dialog_id, payload) VALUES (?, ?)",
                (str(dialog_id), exchange.model_dump_json()),
            )

            if action:
                self.insert_action(dialog_id, action)

    def insert_action(self, dialog_id, action):
        self.connection.execute("INSERT INTO actions VALUES (?, ?, ?)",
                                (str(action.id), str(dialog_id), action.model_dump_json()))

    def list_messages(self, dialog_id: UUID) -> list[HistoryMessage]:
        rows = self.connection.execute(
            "SELECT payload FROM exchanges WHERE dialog_id = ? ORDER BY rowid", (str(dialog_id),)
        )
        history = []
        for payload, in rows:
            exchange = MessageExchange.model_validate_json(payload)
            history.extend((exchange.user_message, exchange.assistant_message))
        return history

    def list_memory(self, dialog_id: UUID) -> list[MemoryItem]:
        rows = self.connection.execute(
            "SELECT payload FROM memory WHERE dialog_id = ? ORDER BY rowid", (str(dialog_id),)
        )
        return [MemoryItem.model_validate_json(payload) for payload, in rows]

    def get_memory(self, dialog_id: UUID, memory_id: UUID) -> MemoryItem | None:
        row = self.connection.execute(
            "SELECT payload FROM memory WHERE id = ? AND dialog_id = ?",
            (str(memory_id), str(dialog_id)),
        ).fetchone()
        return MemoryItem.model_validate_json(row[0]) if row else None

    def update_memory(self, dialog_id: UUID, item: MemoryItem) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE memory SET payload = ? WHERE id = ? AND dialog_id = ?",
                (item.model_dump_json(), str(item.id), str(dialog_id)),
            )

    def delete_memory(self, dialog_id: UUID, memory_id: UUID) -> bool:
        with self.connection:
            result = self.connection.execute(
                "DELETE FROM memory WHERE id = ? AND dialog_id = ?",
                (str(memory_id), str(dialog_id)),
            )
        return result.rowcount == 1

    def list_actions(self, dialog_id: UUID) -> list[ActionProposal]:
        rows = self.connection.execute(
            "SELECT payload FROM actions WHERE dialog_id = ? ORDER BY rowid", (str(dialog_id),)
        )
        return [ActionProposal.model_validate_json(payload) for payload, in rows]

    def get_action(self, dialog_id: UUID, action_id: UUID) -> ActionProposal | None:
        row = self.connection.execute(
            "SELECT payload FROM actions WHERE id = ? AND dialog_id = ?",
            (str(action_id), str(dialog_id)),
        ).fetchone()
        return ActionProposal.model_validate_json(row[0]) if row else None

    def update_action(self, dialog_id: UUID, action: ActionProposal) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE actions SET payload = ? WHERE id = ? AND dialog_id = ?",
                (action.model_dump_json(), str(action.id), str(dialog_id)),
            )

    def profile(self, owner, limit=None):
        rows = self.connection.execute(
            "SELECT payload FROM profile WHERE owner=? ORDER BY rowid DESC LIMIT ?",
            (owner, limit if limit is not None else -1),
        )
        return [MemoryItem.model_validate_json(payload) for payload, in rows]

    def recent(self, dialog_id):
        rows = self.connection.execute(
            "SELECT payload FROM exchanges WHERE dialog_id=? ORDER BY rowid DESC LIMIT 3",
            (str(dialog_id),),
        )
        history = []
        for payload, in reversed(rows.fetchall()):
            exchange = MessageExchange.model_validate_json(payload)
            for message in (exchange.user_message, exchange.assistant_message):
                history.append({"role": message.role, "content": message.content[:1500]})
        return history

    def decide(self, dialog_id, owner, action_id, confirm):
        """Claim exactly once. Commit before contacting the remote order service."""
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            action = self.get_action(dialog_id, action_id)
            if action is None:
                return None, False
            if action.status != "pending":
                return action, False
            action.status = "confirmed" if confirm else "rejected"
            if confirm and action.kind == "create_order":
                action.status = "processing"
            elif confirm and action.kind == "save_memory":
                item = MemoryItem(id=uuid4(), content=action.description, is_demo=False,
                                  updated_at=datetime.now(timezone.utc))
                self.connection.execute("INSERT INTO profile VALUES (?, ?, ?)",
                                        (str(item.id), owner, item.model_dump_json()))
            elif confirm and action.kind in ("edit_memory", "delete_memory"):
                row = self.connection.execute("SELECT payload FROM profile WHERE owner=? AND id=?",
                                              (owner, str(action.memory_id))).fetchone()
                item = MemoryItem.model_validate_json(row[0]) if row else None
                if not item or item.updated_at != action.previous_update:
                    action.status = "stale"
                elif action.kind == "delete_memory":
                    self.connection.execute("DELETE FROM profile WHERE owner=? AND id=?", (owner, str(item.id)))
                else:
                    item.content = action.description
                    item.updated_at = datetime.now(timezone.utc)
                    self.connection.execute("UPDATE profile SET payload=? WHERE owner=? AND id=?",
                                            (item.model_dump_json(), owner, str(item.id)))
            self.update_action(dialog_id, action)
        return action, True
