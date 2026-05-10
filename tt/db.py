from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


MIN_SESSION_SECONDS = 60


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
    conn = get_conn()
    try:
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
        # Migration: add note column
        for table in ("sessions", "active"):
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN note TEXT")
                conn.commit()
            except sqlite3.OperationalError:
                pass
        # Migration: remove CHECK (id = 1) to support multiple concurrent sessions
        _migrate_active_multi_session(conn)
        # Migration: add paused flag to sessions
        try:
            conn.execute("ALTER TABLE sessions ADD COLUMN paused INTEGER DEFAULT 0")
            conn.commit()
        except sqlite3.OperationalError:
            pass
        # Migration: split any existing sessions that cross local midnight
        _migrate_split_overnight_sessions(conn)
    finally:
        conn.close()


def _migrate_split_overnight_sessions(conn: sqlite3.Connection) -> None:
    """Split historical rows that cross a local-midnight boundary into per-day rows."""
    from tt.time_utils import split_at_midnights

    rows = conn.execute(
        "SELECT id, project, start_ts, end_ts, note, paused FROM sessions"
    ).fetchall()
    to_split: list[sqlite3.Row] = []
    for row in rows:
        start_local = datetime.fromisoformat(row["start_ts"]).astimezone()
        end_local = datetime.fromisoformat(row["end_ts"]).astimezone()
        if start_local.date() != end_local.date():
            to_split.append(row)
    if not to_split:
        return

    for row in to_split:
        start_dt = datetime.fromisoformat(row["start_ts"])
        end_dt = datetime.fromisoformat(row["end_ts"])
        pairs = split_at_midnights(start_dt, end_dt)
        if len(pairs) < 2:
            continue
        conn.execute("DELETE FROM sessions WHERE id = ?", (row["id"],))
        paused = row["paused"] if "paused" in row.keys() else 0
        for i, (s, e) in enumerate(pairs):
            piece_paused = paused if (paused and i == len(pairs) - 1) else 0
            duration = (e - s).total_seconds()
            conn.execute(
                "INSERT INTO sessions (project, start_ts, end_ts, duration_sec, note, paused)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (row["project"], s.isoformat(), e.isoformat(), duration, row["note"], piece_paused),
            )
    conn.commit()


def _insert_split_sessions(
    conn: sqlite3.Connection,
    project: str,
    start_dt: datetime,
    end_dt: datetime,
    note: str | None,
    paused_last: bool = False,
) -> int:
    """Insert one or more rows for [start, end), splitting at each local midnight.
    Notes are copied to each piece. If paused_last is True, only the final piece
    has paused=1. Returns the rowid of the first (earliest) inserted row."""
    from tt.time_utils import split_at_midnights

    pairs = split_at_midnights(start_dt, end_dt)
    first_id: int | None = None
    last_idx = len(pairs) - 1
    for i, (s, e) in enumerate(pairs):
        piece_paused = 1 if (paused_last and i == last_idx) else 0
        duration = (e - s).total_seconds()
        cursor = conn.execute(
            "INSERT INTO sessions (project, start_ts, end_ts, duration_sec, note, paused)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (project, s.isoformat(), e.isoformat(), duration, note, piece_paused),
        )
        if first_id is None:
            first_id = cursor.lastrowid
    assert first_id is not None
    return first_id


def _migrate_active_multi_session(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='active'"
    ).fetchone()
    if row is None or "CHECK" not in row[0].upper():
        return
    conn.executescript("""
        CREATE TABLE active_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project TEXT NOT NULL,
            start_ts TEXT NOT NULL,
            note TEXT
        );
        INSERT INTO active_new (project, start_ts, note)
            SELECT project, start_ts, note FROM active;
        DROP TABLE active;
        ALTER TABLE active_new RENAME TO active;
    """)


# ── Active session queries ─────────────────────────────────────────────────────

def get_active() -> sqlite3.Row | None:
    """Return the most recently started active session, or None. Backward-compat."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM active ORDER BY id DESC LIMIT 1"
        ).fetchone()


def get_all_active() -> list[sqlite3.Row]:
    """Return all active sessions ordered by start time."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM active ORDER BY start_ts ASC"
        ).fetchall()


def get_active_by_id(session_id: int) -> sqlite3.Row | None:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM active WHERE id = ?", (session_id,)
        ).fetchone()


def update_active_session(
    session_id: int,
    start_utc: datetime,
    note: str | None,
    *,
    project: str | None = None,
) -> None:
    """Update mutable fields on a running active session."""
    with get_conn() as conn:
        if project is not None:
            conn.execute(
                "UPDATE active SET project = ?, start_ts = ?, note = ? WHERE id = ?",
                (project, start_utc.isoformat(), note, session_id),
            )
        else:
            conn.execute(
                "UPDATE active SET start_ts = ?, note = ? WHERE id = ?",
                (start_utc.isoformat(), note, session_id),
            )
        conn.commit()


def start_session(project: str, note: str | None = None) -> tuple[int, datetime]:
    """Insert into active table. Returns (row_id, start_ts_utc)."""
    now = datetime.now(timezone.utc)
    ts = now.isoformat()
    with get_conn() as conn:
        cursor = conn.execute(
            "INSERT INTO active (project, start_ts, note) VALUES (?, ?, ?)",
            (project, ts, note),
        )
        return cursor.lastrowid, now


def stop_session(session_id: int | None = None) -> tuple[str, datetime, datetime, float, bool] | None:
    """Stop a specific active session (or most recent if session_id is None).
    Returns (project, start, end, duration, saved). saved=False if < MIN_SESSION_SECONDS."""
    with get_conn() as conn:
        if session_id is not None:
            row = conn.execute(
                "SELECT * FROM active WHERE id = ?", (session_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM active ORDER BY id DESC LIMIT 1"
            ).fetchone()

        if row is None:
            return None

        project = row["project"]
        start_ts = row["start_ts"]
        note = row["note"]
        start_dt = datetime.fromisoformat(start_ts)
        end_dt = datetime.now(timezone.utc)
        duration = (end_dt - start_dt).total_seconds()
        row_id = row["id"]

        if duration < MIN_SESSION_SECONDS:
            conn.execute("DELETE FROM active WHERE id = ?", (row_id,))
            return project, start_dt, end_dt, duration, False

        _insert_split_sessions(conn, project, start_dt, end_dt, note)
        conn.execute("DELETE FROM active WHERE id = ?", (row_id,))

    return project, start_dt, end_dt, duration, True


def stop_all_sessions() -> list[tuple[str, datetime, datetime, float, bool]]:
    """Stop all active sessions. Returns list of (project, start, end, duration)."""
    results = []
    for row in get_all_active():
        result = stop_session(row["id"])
        if result:
            results.append(result)
    return results


def pause_session(active_id: int) -> tuple[str, datetime, datetime, float, bool] | None:
    """Stop an active session and mark it paused so it can be quickly resumed.
    Returns (project, start, end, duration, saved). saved=False if < MIN_SESSION_SECONDS."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM active WHERE id = ?", (active_id,)
        ).fetchone()
        if row is None:
            return None

        project = row["project"]
        start_ts = row["start_ts"]
        note = row["note"]
        start_dt = datetime.fromisoformat(start_ts)
        end_dt = datetime.now(timezone.utc)
        duration = (end_dt - start_dt).total_seconds()

        if duration < MIN_SESSION_SECONDS:
            conn.execute("DELETE FROM active WHERE id = ?", (active_id,))
            conn.commit()
            return project, start_dt, end_dt, duration, False

        _insert_split_sessions(conn, project, start_dt, end_dt, note, paused_last=True)
        conn.execute("DELETE FROM active WHERE id = ?", (active_id,))
        conn.commit()
        return project, start_dt, end_dt, duration, True


def resume_paused_session(session_id: int) -> tuple[str, datetime, int] | None:
    """Start a fresh timer for a paused session's project.
    The paused record stays in sessions (time is preserved); its paused flag is cleared.
    Returns (project, new_start_dt, new_active_id)."""
    row = get_session_by_id(session_id)
    if row is None:
        return None
    new_id, start_dt = start_session(row["project"], row["note"])
    with get_conn() as conn:
        conn.execute("UPDATE sessions SET paused = 0 WHERE id = ?", (session_id,))
        conn.commit()
    return row["project"], start_dt, new_id


def cancel_session(session_id: int | None = None) -> str | None:
    """Cancel an active session without saving (most recent if session_id is None)."""
    with get_conn() as conn:
        if session_id is not None:
            row = conn.execute(
                "SELECT * FROM active WHERE id = ?", (session_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM active ORDER BY id DESC LIMIT 1"
            ).fetchone()

        if row is None:
            return None
        conn.execute("DELETE FROM active WHERE id = ?", (row["id"],))
        return row["project"]


# ── Session queries ────────────────────────────────────────────────────────────

def get_sessions(days: int, project: str | None = None) -> list[sqlite3.Row]:
    cutoff = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    cutoff -= timedelta(days=days - 1)
    with get_conn() as conn:
        if project:
            return conn.execute(
                "SELECT * FROM sessions WHERE start_ts >= ? AND project = ? ORDER BY start_ts DESC",
                (cutoff.isoformat(), project),
            ).fetchall()
        return conn.execute(
            "SELECT * FROM sessions WHERE start_ts >= ? ORDER BY start_ts DESC",
            (cutoff.isoformat(),),
        ).fetchall()


def add_session(project: str, start_dt: datetime, end_dt: datetime, note: str | None = None) -> int:
    with get_conn() as conn:
        return _insert_split_sessions(conn, project, start_dt, end_dt, note)


def get_session_by_id(session_id: int) -> sqlite3.Row | None:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()


def get_session_by_row(row_num: int) -> sqlite3.Row | None:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM sessions ORDER BY start_ts DESC LIMIT 1 OFFSET ?",
            (row_num - 1,),
        ).fetchone()


def update_session(session_id: int, start_dt: datetime, end_dt: datetime, note: str | None = None) -> None:
    """Update session times. If note is None, the note column is not touched.
    Auto-splits into multiple rows if the new range crosses local midnight."""
    from tt.time_utils import split_at_midnights

    pairs = split_at_midnights(start_dt, end_dt)
    duration = (end_dt - start_dt).total_seconds()
    with get_conn() as conn:
        if len(pairs) == 1:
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
            return

        existing = conn.execute(
            "SELECT project, note, paused FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if existing is None:
            return
        effective_note = note if note is not None else existing["note"]
        paused_last = bool(existing["paused"])
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        _insert_split_sessions(
            conn, existing["project"], start_dt, end_dt, effective_note, paused_last=paused_last
        )


def update_session_full(session_id: int, start_dt: datetime, end_dt: datetime, note: str | None, project: str | None = None) -> None:
    """Update all fields including note (None clears it). For TUI use.
    If project is provided, also updates the project name.
    Auto-splits into multiple rows if the new range crosses local midnight."""
    from tt.time_utils import split_at_midnights

    pairs = split_at_midnights(start_dt, end_dt)
    duration = (end_dt - start_dt).total_seconds()
    with get_conn() as conn:
        if len(pairs) == 1:
            if project is not None:
                conn.execute(
                    "UPDATE sessions SET project = ?, start_ts = ?, end_ts = ?, duration_sec = ?, note = ? WHERE id = ?",
                    (project, start_dt.isoformat(), end_dt.isoformat(), duration, note, session_id),
                )
            else:
                conn.execute(
                    "UPDATE sessions SET start_ts = ?, end_ts = ?, duration_sec = ?, note = ? WHERE id = ?",
                    (start_dt.isoformat(), end_dt.isoformat(), duration, note, session_id),
                )
            return

        existing = conn.execute(
            "SELECT project, paused FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if existing is None:
            return
        effective_project = project if project is not None else existing["project"]
        paused_last = bool(existing["paused"])
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        _insert_split_sessions(
            conn, effective_project, start_dt, end_dt, note, paused_last=paused_last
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


def get_project_stats() -> list[dict]:
    """Per-project total seconds and session count across all time."""
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT project,
                   COALESCE(SUM(duration_sec), 0) AS total_sec,
                   COUNT(*) AS session_count
            FROM sessions
            GROUP BY project
            ORDER BY total_sec DESC
        """).fetchall()
    return [dict(r) for r in rows]


def get_weekly_totals(weeks: int = 8, project: str | None = None) -> list[dict]:
    """Return per-week summary for the last N weeks (newest first)."""
    from tt.time_utils import split_session_by_day

    now = datetime.now()
    week_start = now - timedelta(days=now.weekday())
    week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)

    results = []
    for i in range(weeks):
        ws = week_start - timedelta(weeks=i)
        we = ws + timedelta(weeks=1)
        # Fetch 1 extra day before to catch sessions crossing into this week
        fetch_start = (ws - timedelta(days=1)).astimezone(timezone.utc)
        we_utc = we.astimezone(timezone.utc)

        ws_date = ws.date()
        we_date = we.date()

        with get_conn() as conn:
            if project:
                rows = conn.execute(
                    "SELECT start_ts, end_ts, duration_sec FROM sessions "
                    "WHERE start_ts >= ? AND start_ts < ? AND project = ?",
                    (fetch_start.isoformat(), we_utc.isoformat(), project),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT start_ts, end_ts, duration_sec FROM sessions "
                    "WHERE start_ts >= ? AND start_ts < ?",
                    (fetch_start.isoformat(), we_utc.isoformat()),
                ).fetchall()

        total = 0.0
        for row in rows:
            for day, secs in split_session_by_day(row["start_ts"], row["end_ts"], row["duration_sec"]):
                if ws_date <= day < we_date:
                    total += secs

        label = "This week" if i == 0 else ("Last week" if i == 1 else f"{i} weeks ago")
        results.append({
            "week_start": ws,
            "label": label,
            "total_sec": total,
        })
    return results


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


def merge_sessions(id1: int, id2: int, sum_durations: bool = False) -> dict:
    r1 = get_session_by_id(id1)
    r2 = get_session_by_id(id2)
    start = min(r1["start_ts"], r2["start_ts"])
    end = max(r1["end_ts"], r2["end_ts"])
    project = r1["project"] if r1["start_ts"] <= r2["start_ts"] else r2["project"]
    note = r1["note"] if r1["start_ts"] <= r2["start_ts"] else r2["note"]
    if sum_durations:
        duration = r1["duration_sec"] + r2["duration_sec"]
        start_dt = datetime.fromisoformat(start)
        end_dt = start_dt + timedelta(seconds=duration)
        end = end_dt.isoformat()
    else:
        start_dt = datetime.fromisoformat(start)
        end_dt = datetime.fromisoformat(end)
        duration = (end_dt - start_dt).total_seconds()
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE id IN (?, ?)", (id1, id2))
        _insert_split_sessions(conn, project, start_dt, end_dt, note)
    return {
        "project": project,
        "start_ts": start,
        "end_ts": end,
        "duration_sec": duration,
        "note": note,
    }


def activate_session(session_id: int) -> tuple[str, datetime, int] | None:
    """Move a completed session back to active, preserving its original start_ts.
    Returns (project, start_dt, new_active_id)."""
    row = get_session_by_id(session_id)
    if row is None:
        return None
    with get_conn() as conn:
        cursor = conn.execute(
            "INSERT INTO active (project, start_ts, note) VALUES (?, ?, ?)",
            (row["project"], row["start_ts"], row["note"]),
        )
        new_id = cursor.lastrowid
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    return row["project"], datetime.fromisoformat(row["start_ts"]), new_id


def get_project_daily_total(project: str) -> float:
    from tt.time_utils import split_session_by_day

    today = datetime.now().date()
    # Look back 1 extra day to catch sessions that started yesterday but crossed midnight
    yesterday_midnight = datetime(today.year, today.month, today.day) - timedelta(days=1)
    utc_cutoff = yesterday_midnight.astimezone(timezone.utc)

    with get_conn() as conn:
        rows = conn.execute(
            "SELECT start_ts, end_ts, duration_sec FROM sessions "
            "WHERE project = ? AND start_ts >= ?",
            (project, utc_cutoff.isoformat()),
        ).fetchall()

    total = 0.0
    for row in rows:
        for day, secs in split_session_by_day(row["start_ts"], row["end_ts"], row["duration_sec"]):
            if day == today:
                total += secs
    return total


def get_sessions_in_range(start: datetime, end: datetime) -> list[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM sessions WHERE start_ts >= ? AND start_ts < ? ORDER BY start_ts ASC",
            (start.isoformat(), end.isoformat()),
        ).fetchall()


def get_sessions_overlapping_range(start: datetime, end: datetime) -> list[sqlite3.Row]:
    """Return sessions that overlap [start, end) — includes sessions that
    started before the range but end within it (i.e. cross midnight)."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM sessions WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts ASC",
            (start.isoformat(), end.isoformat()),
        ).fetchall()


def rename_project(old_name: str, new_name: str) -> dict:
    with get_conn() as conn:
        c1 = conn.execute("UPDATE sessions SET project = ? WHERE project = ?", (new_name, old_name))
        c2 = conn.execute("UPDATE active SET project = ? WHERE project = ?", (new_name, old_name))
        return {"sessions": c1.rowcount, "active": c2.rowcount}
