"""One-time login challenges and revocable browser sessions in the application DB."""

import hashlib
import hmac
import sqlite3
import time
from secrets import token_urlsafe
from uuid import uuid4

STATE_TTL = 300


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def csrf_token(session_id: str) -> str:
    return digest("csrf:" + session_id)


def begin(db, state, verifier):
    now = int(time.time())
    with db:
        for table in ("oauth_states", "used_codes", "sessions"):
            db.execute(f"DELETE FROM {table} WHERE expires_at<=?", (now,))
        db.execute(
            "INSERT INTO oauth_states VALUES (?, ?, ?)",
            (digest(state), digest(verifier), now + STATE_TTL),
        )


def consume(db, state, verifier, code, secret):
    # Commit the claim before any await, including on denial or exchange failure.
    now = int(time.time())
    with db:
        claimed = db.execute(
            "DELETE FROM oauth_states WHERE state_hash=? AND verifier_hash=? AND expires_at>?",
            (digest(state), digest(verifier), now),
        )
        if claimed.rowcount != 1:
            return False
        if code:
            fingerprint = hmac.digest(secret.encode(), code.encode(), "sha256")
            return (
                db.execute(
                    "INSERT OR IGNORE INTO used_codes VALUES (?, ?)", (fingerprint, now + 3600)
                ).rowcount
                == 1
            )
        return True


def rotate(db: sqlite3.Connection, yandex_id: str, previous: str, ttl: int) -> str | None:
    now = int(time.time())
    token = token_urlsafe(32)
    with db:
        if previous:
            removed = db.execute(
                "DELETE FROM sessions WHERE token_hash=? AND expires_at>?", (digest(previous), now)
            )
            if removed.rowcount != 1:
                return None
        db.execute(
            "INSERT INTO users VALUES (?, ?, ?) ON CONFLICT(yandex_id) DO NOTHING",
            (str(uuid4()), yandex_id, now),
        )
        db.execute(
            """INSERT INTO sessions (token_hash, user_id, expires_at)
               SELECT ?, id, ? FROM users WHERE yandex_id=?""",
            (digest(token), now + ttl, yandex_id),
        )
    return token


def resolve(db, token):
    row = db.execute(
        "SELECT user_id FROM sessions WHERE token_hash=? AND expires_at>?",
        (digest(token), int(time.time())),
    ).fetchone()
    return row[0] if row else None


def revoke(db, token, verifier):
    with db:
        db.execute("DELETE FROM sessions WHERE token_hash=?", (digest(token),))
        db.execute("DELETE FROM oauth_states WHERE verifier_hash=?", (digest(verifier),))
