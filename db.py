"""Простая база заявок на SQLite (нужна для команды /admin)."""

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
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_req_day ON requests (day);
            """
        )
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
