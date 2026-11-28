"""База заявок и посетителей (SQLite)."""

from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime

DB_PATH = os.getenv("DB_PATH", "requests.db")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                program TEXT,
                metro TEXT,
                day TEXT,
                time TEXT,
                price INTEGER DEFAULT 0,
                comment TEXT DEFAULT '',
                kind TEXT DEFAULT 'slot',
                status TEXT DEFAULT 'new',
                reminded INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                source TEXT,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                visits INTEGER DEFAULT 1
            );

            CREATE INDEX IF NOT EXISTS idx_req_day ON requests (day);
            """
        )
        # миграция для старых баз: колонка reminded могла отсутствовать
        columns = [row[1] for row in conn.execute("PRAGMA table_info(requests)")]
        if "reminded" not in columns:
            conn.execute("ALTER TABLE requests ADD COLUMN reminded INTEGER DEFAULT 0")
        conn.commit()


def add_request(**kwargs) -> int:
    fields = (
        "user_id", "username", "name", "phone", "program", "metro",
        "day", "time", "price", "comment", "kind",
    )
    values = [kwargs.get(f) for f in fields]
    with connect() as conn:
        cur = conn.execute(
            f"INSERT INTO requests ({', '.join(fields)}, created_at) "
            f"VALUES ({', '.join('?' for _ in fields)}, ?)",
            values + [datetime.now().isoformat(timespec="seconds")],
        )
        conn.commit()
        return int(cur.lastrowid)


def already_booked(user_id: int, slot_id: str) -> bool:
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM requests WHERE user_id = ? AND comment = ? "
            "AND kind = 'slot' LIMIT 1",
            (user_id, f"slot:{slot_id}"),
        ).fetchone()
    return row is not None


def request(request_id: int) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()


def by_day(day: str) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM requests WHERE day = ? ORDER BY time", (day,)
        ).fetchall()


def recent(limit: int = 20) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM requests ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def stats() -> tuple[int, int]:
    with connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
        amount = conn.execute("SELECT COALESCE(SUM(price), 0) FROM requests").fetchone()[0]
    return int(total), int(amount)


def today_iso() -> str:
    return date.today().isoformat()


# ---------- посетители ----------
def touch_user(user_id: int, username: str, full_name: str, source: str) -> bool:
    """Отмечает заход. Возвращает True, если человек пришёл впервые."""
    now = datetime.now().isoformat(timespec="seconds")
    with connect() as conn:
        row = conn.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO users (user_id, username, full_name, source, first_seen, last_seen, visits) "
                "VALUES (?, ?, ?, ?, ?, ?, 1)",
                (user_id, username, full_name, source, now, now),
            )
            conn.commit()
            return True

        conn.execute(
            "UPDATE users SET last_seen = ?, visits = visits + 1, username = ?, full_name = ? "
            "WHERE user_id = ?",
            (now, username, full_name, user_id),
        )
        conn.commit()
        return False


def visitors_stats() -> tuple[int, int]:
    """(сколько всего людей, сколько из них записались)"""
    with connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        booked = conn.execute(
            "SELECT COUNT(DISTINCT user_id) FROM requests WHERE kind = 'slot'"
        ).fetchone()[0]
    return int(total), int(booked)


# ---------- напоминания ----------
def due_reminders(day: str) -> list[sqlite3.Row]:
    """Заявки на указанный день, по которым ещё не напоминали."""
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM requests WHERE kind = 'slot' AND day = ? AND reminded = 0",
            (day,),
        ).fetchall()


def mark_reminded(request_id: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE requests SET reminded = 1 WHERE id = ?", (request_id,))
        conn.commit()
