"""Устойчивая дедупликация action_id для учебных заказов и корзин."""
import sqlite3
import threading
from dataclasses import dataclass


@dataclass(frozen=True)
class StoredReceipt:
    fingerprint: str
    receipt: str


class OrderStore:
    def __init__(self, path=":memory:"):
        self._lock = threading.Lock()
        self.connection = sqlite3.connect(path, check_same_thread=False)
        with self._lock, self.connection:
            self.connection.executescript("""
                CREATE TABLE IF NOT EXISTS actions (
                    action_id TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    receipt TEXT NOT NULL
                );
            """)

    def get(self, action_id) -> StoredReceipt | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT fingerprint, receipt FROM actions WHERE action_id = ?",
                (str(action_id),),
            ).fetchone()
        return StoredReceipt(*row) if row else None

    def claim(self, action_id, fingerprint) -> bool:
        with self._lock, self.connection:
            result = self.connection.execute(
                "INSERT OR IGNORE INTO actions (action_id, fingerprint, receipt) VALUES (?, ?, '')",
                (str(action_id), fingerprint),
            )
        return result.rowcount == 1

    def finish(self, action_id, receipt) -> None:
        with self._lock, self.connection:
            self.connection.execute(
                "UPDATE actions SET receipt = ? WHERE action_id = ? AND receipt = ''",
                (receipt, str(action_id)),
            )

    def close(self) -> None:
        with self._lock:
            self.connection.close()
