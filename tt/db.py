from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


def get_db_path() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME", "")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    db_dir = base / "tt"
    db_dir.mkdir(parents=True, exist_ok=True)
    return db_dir / "tt.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project TEXT NOT NULL,
                start_ts TEXT NOT NULL,
                end_ts TEXT NOT NULL,
                duration_sec REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS active (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                project TEXT NOT NULL,
                start_ts TEXT NOT NULL
            );
        """)
        # Migration: add note column to existing tables
        for table in ("sessions", "active"):
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN note TEXT")
            except sqlite3.OperationalError:
                pass  # column already exists


def get_active() -> sqlite3.Row | None:
    with get_conn() as conn:
        return conn.execute("SELECT * FROM active WHERE id = 1").fetchone()


def start_session(project: str, note: str | None = None) -> datetime:
    now = datetime.now(timezone.utc)
    ts = now.isoformat()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO active (id, project, start_ts, note) VALUES (1, ?, ?, ?)",
            (project, ts, note),
        )
    return now


def stop_session() -> tuple[str, datetime, datetime, float] | None:
    row = get_active()
    if row is None:
        return None

    project = row["project"]
    start_ts = row["start_ts"]
    note = row["note"]
    start_dt = datetime.fromisoformat(start_ts)
    end_dt = datetime.now(timezone.utc)
    duration = (end_dt - start_dt).total_seconds()

    with get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (project, start_ts, end_ts, duration_sec, note) VALUES (?, ?, ?, ?, ?)",
            (project, start_ts, end_dt.isoformat(), duration, note),
        )
        conn.execute("DELETE FROM active WHERE id = 1")

    return project, start_dt, end_dt, duration


def cancel_session() -> str | None:
    row = get_active()
    if row is None:
        return None
    project = row["project"]
    with get_conn() as conn:
        conn.execute("DELETE FROM active WHERE id = 1")
    return project


def get_sessions(days: int) -> list[sqlite3.Row]:
    cutoff = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    cutoff -= timedelta(days=days - 1)
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM sessions WHERE start_ts >= ? ORDER BY start_ts DESC",
            (cutoff.isoformat(),),
        ).fetchall()


def add_session(project: str, start_dt: datetime, end_dt: datetime, note: str | None = None) -> int:
    duration = (end_dt - start_dt).total_seconds()
    with get_conn() as conn:
        cursor = conn.execute(
            "INSERT INTO sessions (project, start_ts, end_ts, duration_sec, note) VALUES (?, ?, ?, ?, ?)",
            (project, start_dt.isoformat(), end_dt.isoformat(), duration, note),
        )
        return cursor.lastrowid


def get_session_by_id(session_id: int) -> sqlite3.Row | None:
    with get_conn() as conn:
        return conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()


def get_session_by_row(row_num: int) -> sqlite3.Row | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM sessions ORDER BY start_ts DESC LIMIT 1 OFFSET ?",
            (row_num - 1,),
        ).fetchone()
        return row


def update_session(session_id: int, start_dt: datetime, end_dt: datetime, note: str | None = None) -> None:
    duration = (end_dt - start_dt).total_seconds()
    with get_conn() as conn:
        if note is not None:
            conn.execute(
                "UPDATE sessions SET start_ts = ?, end_ts = ?, duration_sec = ?, note = ? WHERE id = ?",
                (start_dt.isoformat(), end_dt.isoformat(), duration, note, session_id),
            )
        else:
            conn.execute(
                "UPDATE sessions SET start_ts = ?, end_ts = ?, duration_sec = ? WHERE id = ?",
                (start_dt.isoformat(), end_dt.isoformat(), duration, session_id),
            )


def delete_session(session_id: int) -> bool:
    with get_conn() as conn:
        cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return cursor.rowcount > 0


def get_projects() -> list[str]:
    with get_conn() as conn:
        return [r[0] for r in conn.execute(
            "SELECT project FROM sessions GROUP BY project ORDER BY MAX(start_ts) DESC"
        ).fetchall()]


def resume_session(session_id: int) -> sqlite3.Row | None:
    row = get_session_by_id(session_id)
    if row is None:
        return None
    now = datetime.now(timezone.utc)
    new_duration = (now - datetime.fromisoformat(row["start_ts"])).total_seconds()
    with get_conn() as conn:
        conn.execute(
            "UPDATE sessions SET end_ts = ?, duration_sec = ? WHERE id = ?",
            (now.isoformat(), new_duration, session_id),
        )
    return get_session_by_id(session_id)


def merge_sessions(id1: int, id2: int, sum_durations: bool = False) -> sqlite3.Row:
    r1 = get_session_by_id(id1)
    r2 = get_session_by_id(id2)
    start = min(r1["start_ts"], r2["start_ts"])
    end = max(r1["end_ts"], r2["end_ts"])
    project = r1["project"] if r1["start_ts"] <= r2["start_ts"] else r2["project"]
    if sum_durations:
        duration = r1["duration_sec"] + r2["duration_sec"]
        start_dt = datetime.fromisoformat(start)
        end_dt = start_dt + timedelta(seconds=duration)
        end = end_dt.isoformat()
    else:
        duration = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
    with get_conn() as conn:
        cursor = conn.execute(
            "INSERT INTO sessions (project, start_ts, end_ts, duration_sec) VALUES (?, ?, ?, ?)",
            (project, start, end, duration),
        )
        new_id = cursor.lastrowid
        conn.execute("DELETE FROM sessions WHERE id IN (?, ?)", (id1, id2))
    return get_session_by_id(new_id)


def activate_session(session_id: int) -> tuple[str, datetime] | None:
    """Move a completed session back to active, preserving its original start_ts."""
    row = get_session_by_id(session_id)
    if row is None:
        return None
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO active (id, project, start_ts, note) VALUES (1, ?, ?, ?)",
            (row["project"], row["start_ts"], row["note"]),
        )
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    return row["project"], datetime.fromisoformat(row["start_ts"])


def get_project_daily_total(project: str) -> float:
    """Sum of duration_sec for completed sessions of a project today (local day)."""
    local_midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    utc_midnight = local_midnight.astimezone(timezone.utc)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(duration_sec), 0) FROM sessions WHERE project = ? AND start_ts >= ?",
            (project, utc_midnight.isoformat()),
        ).fetchone()
        return float(row[0])


def get_sessions_in_range(start: datetime, end: datetime) -> list[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM sessions WHERE start_ts >= ? AND start_ts < ? ORDER BY start_ts ASC",
            (start.isoformat(), end.isoformat()),
        ).fetchall()
