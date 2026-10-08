from __future__ import annotations

import json
import os
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from tt.time_utils import allot_duration, local_midnight, split_at_midnights


MIN_SESSION_SECONDS = 60
SCHEMA_VERSION = 5
# Long enough for another process to finish a migration before we give up.
_MIGRATION_LOCK_TIMEOUT = 30.0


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


@contextmanager
def _transaction() -> Iterator[sqlite3.Connection]:
    """Connection inside BEGIN IMMEDIATE, committed on success.

    Taking the write lock before the first read means a read-then-write
    sequence can't interleave with another process doing the same.
    """
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


# ── Schema and migrations ──────────────────────────────────────────────────────

def init_db() -> None:
    """Create the schema or bring an older one up to SCHEMA_VERSION."""
    path = get_db_path()
    conn = sqlite3.connect(path, timeout=_MIGRATION_LOCK_TIMEOUT)
    conn.row_factory = sqlite3.Row
    # Explicit transactions only: the migrations mix DDL and DML and must
    # land together or not at all.
    conn.isolation_level = None
    try:
        if _user_version(conn) >= SCHEMA_VERSION:
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Another process may have migrated while we waited for the lock.
            version = _user_version(conn)
            pending = [m for m in _MIGRATIONS if m[0] > version]
            backup = None
            if any(rewrites for _, _, rewrites in pending) and _has_rows(conn):
                backup = _backup(path, version)
            notices = []
            for _, migrate, _ in pending:
                notice = migrate(conn)
                if notice:
                    notices.append(notice)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    if notices:
        # Each migration runs once, so this is the one chance to say what
        # changed, in which time zone, and where the old copy went.
        if backup is not None:
            notices.append(f"The database as it was is in {backup}.")
        print("tt: " + " ".join(notices), file=sys.stderr)


def _user_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _tables(conn: sqlite3.Connection) -> dict[str, str]:
    return {
        r["name"]: r["sql"]
        for r in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'")
    }


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def _has_rows(conn: sqlite3.Connection) -> bool:
    tables = _tables(conn)
    return any(
        conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() is not None
        for t in ("sessions", "active", "active_new")
        if t in tables
    )


def _backup(path: Path, version: int) -> Path:
    """Copy the database aside before a migration rewrites rows.

    Runs on a second connection: the migrating one already holds the write
    lock, and SQLite won't back up from a connection with a write pending.
    The copy is made under a hidden temp name and renamed when complete:
    a run killed halfway left an empty file under the backup's own name,
    which looked like a real backup. Temp copies left by such a run go first.
    """
    for stale in path.parent.glob(f".{path.name}.bak-*.tmp*"):
        stale.unlink(missing_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.name}.bak-v{version}-{stamp}")
    tmp = path.with_name(f".{target.name}.tmp")
    src = sqlite3.connect(path)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    os.replace(tmp, target)
    return target


def _create_tables(conn: sqlite3.Connection) -> None:
    tables = _tables(conn)
    # A rebuild of the active table by an older tt died halfway.
    if "active_new" in tables:
        if "active" in tables:
            conn.execute("DROP TABLE active_new")
        else:
            conn.execute("ALTER TABLE active_new RENAME TO active")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project TEXT NOT NULL,
            start_ts TEXT NOT NULL,
            end_ts TEXT NOT NULL,
            duration_sec REAL NOT NULL,
            note TEXT,
            paused INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS active (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project TEXT NOT NULL,
            start_ts TEXT NOT NULL,
            note TEXT
        )
    """)
    for table in ("sessions", "active"):
        if "note" not in _columns(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN note TEXT")


def _drop_active_check(conn: sqlite3.Connection) -> None:
    """Rebuild active without CHECK (id = 1) so several timers can run."""
    sql = _tables(conn)["active"]
    if "CHECK" not in sql.upper():
        return
    conn.execute("""
        CREATE TABLE active_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project TEXT NOT NULL,
            start_ts TEXT NOT NULL,
            note TEXT
        )
    """)
    # Keep the ids: a running `tt start` polls its row by id.
    conn.execute(
        "INSERT INTO active_new (id, project, start_ts, note)"
        " SELECT id, project, start_ts, note FROM active"
    )
    conn.execute("DROP TABLE active")
    conn.execute("ALTER TABLE active_new RENAME TO active")


def _add_paused_column(conn: sqlite3.Connection) -> None:
    if "paused" not in _columns(conn, "sessions"):
        conn.execute("ALTER TABLE sessions ADD COLUMN paused INTEGER DEFAULT 0")


def _split_overnight_sessions(conn: sqlite3.Connection) -> str | None:
    """Split rows that cross local midnight into per-day rows.

    The first piece keeps the row's id and start, the last keeps its end and
    paused flag, and the pieces share the stored duration so totals hold.
    A duration shorter than the span (a hand edit) can leave the last pieces
    nothing; those are dropped rather than stored as rows of 0m. A row whose
    timestamps don't parse is left as it is rather than stopping every command.
    """
    split = 0
    for row in conn.execute("SELECT * FROM sessions").fetchall():
        try:
            pieces = split_at_midnights(
                datetime.fromisoformat(row["start_ts"]), datetime.fromisoformat(row["end_ts"])
            )
            if len(pieces) < 2 or not row["duration_sec"] > 0:
                continue
        except (TypeError, ValueError):
            continue
        shares = allot_duration(pieces, row["duration_sec"])
        # The shares that run out are the trailing ones.
        keep = sum(1 for share in shares if share > 0)
        ends = [e.isoformat() for _, e in pieces[:keep]]
        if keep == len(pieces):
            ends[-1] = row["end_ts"]
        conn.execute(
            "UPDATE sessions SET end_ts = ?, duration_sec = ?, paused = ? WHERE id = ?",
            (ends[0], shares[0], row["paused"] if keep == 1 else 0, row["id"]),
        )
        for i in range(1, keep):
            conn.execute(
                "INSERT INTO sessions (project, start_ts, end_ts, duration_sec, note, paused)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    row["project"],
                    pieces[i][0].isoformat(),
                    ends[i],
                    shares[i],
                    row["note"],
                    row["paused"] if i == keep - 1 else 0,
                ),
            )
        split += 1
    if not split:
        return None
    zone = datetime.now().astimezone().strftime("%Z, UTC%z")
    sessions = "session" if split == 1 else "sessions"
    return f"Split {split} {sessions} that crossed midnight into one row per day, at midnight in {zone}."


def _add_resumed_column(conn: sqlite3.Connection) -> None:
    # The session a resumed timer reopened, so canceling it puts that back.
    if "resumed" not in _columns(conn, "active"):
        conn.execute("ALTER TABLE active ADD COLUMN resumed TEXT")


# (target version, migration, rewrites existing rows). A migration may
# return a sentence for the user about what it changed.
_MIGRATIONS: tuple[tuple[int, Callable[[sqlite3.Connection], str | None], bool], ...] = (
    (1, _create_tables, False),
    (2, _drop_active_check, True),
    (3, _add_paused_column, False),
    (4, _split_overnight_sessions, True),
    (5, _add_resumed_column, False),
)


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


def _utc_iso(dt: datetime) -> str:
    # Stored timestamps are compared as strings, so they must share an offset.
    return dt.astimezone(timezone.utc).isoformat()


# ── Active session queries ─────────────────────────────────────────────────────

def get_active() -> sqlite3.Row | None:
    """The timer started or resumed last, or None.

    By id rather than start_ts: a resumed timer keeps its old start, and
    `tt stop` or `tt cancel` right after `tt resume` must act on that one.
    """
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
    """Update mutable fields on a running active session.
    Raises ValueError when moving it to a project that already has a timer."""
    with _transaction() as conn:
        if project is not None:
            _ensure_not_running(conn, project, other_than=session_id)
            conn.execute(
                "UPDATE active SET project = ?, start_ts = ?, note = ? WHERE id = ?",
                (project, _utc_iso(start_utc), note, session_id),
            )
        else:
            conn.execute(
                "UPDATE active SET start_ts = ?, note = ? WHERE id = ?",
                (_utc_iso(start_utc), note, session_id),
            )


def start_session(project: str, note: str | None = None) -> tuple[int, datetime]:
    """Insert into active table. Returns (row_id, start_ts_utc).
    Raises ValueError when the project already has a running timer, since
    both would be saved and the time counted twice."""
    now = datetime.now(timezone.utc)
    with _transaction() as conn:
        _ensure_not_running(conn, project)
        cursor = conn.execute(
            "INSERT INTO active (project, start_ts, note) VALUES (?, ?, ?)",
            (project, now.isoformat(), note),
        )
    return cursor.lastrowid, now


def _claim_active(conn: sqlite3.Connection, session_id: int | None) -> sqlite3.Row | None:
    """Delete an active row and return it. Of two racing callers only one
    gets the row back, so a session is never saved twice."""
    if session_id is None:
        rows = conn.execute(
            "DELETE FROM active WHERE id = (SELECT MAX(id) FROM active) RETURNING *"
        ).fetchall()
    else:
        rows = conn.execute(
            "DELETE FROM active WHERE id = ? RETURNING *", (session_id,)
        ).fetchall()
    return rows[0] if rows else None


def _finish_active(
    session_id: int | None, paused: bool
) -> tuple[str, datetime, datetime, float, bool] | None:
    with _transaction() as conn:
        row = _claim_active(conn, session_id)
        if row is None:
            return None
        project = row["project"]
        start_dt = datetime.fromisoformat(row["start_ts"])
        end_dt = datetime.now(timezone.utc)
        duration = (end_dt - start_dt).total_seconds()
        if duration < MIN_SESSION_SECONDS:
            return project, start_dt, end_dt, duration, False
        _insert_split_sessions(conn, project, start_dt, end_dt, row["note"], paused_last=paused)
    return project, start_dt, end_dt, duration, True


def stop_session(session_id: int | None = None) -> tuple[str, datetime, datetime, float, bool] | None:
    """Stop a specific active session (or most recent if session_id is None).
    Returns (project, start, end, duration, saved). saved=False if < MIN_SESSION_SECONDS."""
    return _finish_active(session_id, paused=False)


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
    return _finish_active(active_id, paused=True)


def _ensure_not_running(conn: sqlite3.Connection, project: str, other_than: int | None = None) -> None:
    if conn.execute(
        "SELECT 1 FROM active WHERE project = ? AND id IS NOT ?", (project, other_than)
    ).fetchone():
        raise ValueError(f"{project} already has a running timer.")


def resume_paused_session(session_id: int) -> tuple[str, datetime, int] | None:
    """Start a fresh timer for a paused session's project.
    The paused record stays in sessions (time is preserved); its paused flag is cleared.
    Returns (project, new_start_dt, new_active_id). Raises ValueError when the
    project already has a running timer."""
    with _transaction() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            return None
        _ensure_not_running(conn, row["project"])
        start_dt = datetime.now(timezone.utc)
        cursor = conn.execute(
            "INSERT INTO active (project, start_ts, note) VALUES (?, ?, ?)",
            (row["project"], start_dt.isoformat(), row["note"]),
        )
        conn.execute("UPDATE sessions SET paused = 0 WHERE id = ?", (session_id,))
    return row["project"], start_dt, cursor.lastrowid


def cancel_session(session_id: int | None = None) -> str | None:
    """Cancel an active session without saving (most recent if session_id is None).

    A timer that resumed a saved session puts that session back as it was,
    under the timer's current project, so canceling a resume undoes it
    instead of losing hours that were already saved.
    """
    with _transaction() as conn:
        row = _claim_active(conn, session_id)
        if row is not None and row["resumed"]:
            saved = json.loads(row["resumed"])
            conn.execute(
                "INSERT INTO sessions (project, start_ts, end_ts, duration_sec, note, paused)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (row["project"], saved["start_ts"], saved["end_ts"], saved["duration_sec"],
                 saved["note"], saved["paused"]),
            )
    return row["project"] if row is not None else None


# ── Session queries ────────────────────────────────────────────────────────────

# Newest first; the id breaks ties so row numbers are stable.
_NEWEST_FIRST = "ORDER BY start_ts DESC, id DESC"
# The largest number SQLite takes as a parameter.
_MAX_INTEGER = 2**63 - 1


def get_sessions(days: int, project: str | None = None) -> list[sqlite3.Row]:
    """Sessions that started since local midnight days - 1 days ago, newest first."""
    try:
        cutoff = _utc_iso(local_midnight(date.today() - timedelta(days=days - 1)))
    except (OverflowError, ValueError):
        # More days than the calendar goes back: every timestamp sorts after "".
        cutoff = ""
    with get_conn() as conn:
        if project:
            return conn.execute(
                f"SELECT * FROM sessions WHERE start_ts >= ? AND project = ? {_NEWEST_FIRST}",
                (cutoff, project),
            ).fetchall()
        return conn.execute(
            f"SELECT * FROM sessions WHERE start_ts >= ? {_NEWEST_FIRST}",
            (cutoff,),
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
    """Session at a `tt log` row number (1 = newest)."""
    if not 1 <= row_num <= _MAX_INTEGER:
        return None
    with get_conn() as conn:
        return conn.execute(
            f"SELECT * FROM sessions {_NEWEST_FIRST} LIMIT 1 OFFSET ?",
            (row_num - 1,),
        ).fetchone()


def get_row_number(session_id: int) -> int | None:
    """The `tt log` row number of a session, the inverse of get_session_by_row."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT start_ts FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return None
        newer = conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE start_ts > ? OR (start_ts = ? AND id > ?)",
            (row["start_ts"], row["start_ts"], session_id),
        ).fetchone()[0]
    return newer + 1


def update_session(
    session_id: int,
    start_dt: datetime,
    end_dt: datetime,
    note: str | None = None,
    project: str | None = None,
) -> int | None:
    """Update session times. If note or project is None, that column is not touched.
    Auto-splits into multiple rows if the new range crosses local midnight.
    Returns the id of the (first) updated row, or None if it doesn't exist."""
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT project, note, paused FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if existing is None:
            return None
        effective_note = note if note is not None else existing["note"]
        effective_project = project if project is not None else existing["project"]
        pairs = split_at_midnights(start_dt, end_dt)
        if len(pairs) == 1:
            s, e = pairs[0]
            conn.execute(
                "UPDATE sessions SET project = ?, start_ts = ?, end_ts = ?, duration_sec = ?, note = ?"
                " WHERE id = ?",
                (effective_project, s.isoformat(), e.isoformat(), (e - s).total_seconds(),
                 effective_note, session_id),
            )
            return session_id
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return _insert_split_sessions(
            conn, effective_project, start_dt, end_dt, effective_note,
            paused_last=bool(existing["paused"]),
        )


def update_session_full(session_id: int, start_dt: datetime, end_dt: datetime, note: str | None, project: str | None = None) -> None:
    """Update all fields including note (None clears it). For TUI use.
    If project is provided, also updates the project name.
    Auto-splits into multiple rows if the new range crosses local midnight."""
    pairs = split_at_midnights(start_dt, end_dt)
    with get_conn() as conn:
        if len(pairs) == 1:
            s, e = pairs[0]
            duration = (e - s).total_seconds()
            if project is not None:
                conn.execute(
                    "UPDATE sessions SET project = ?, start_ts = ?, end_ts = ?, duration_sec = ?, note = ? WHERE id = ?",
                    (project, s.isoformat(), e.isoformat(), duration, note, session_id),
                )
            else:
                conn.execute(
                    "UPDATE sessions SET start_ts = ?, end_ts = ?, duration_sec = ?, note = ? WHERE id = ?",
                    (s.isoformat(), e.isoformat(), duration, note, session_id),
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


def project_exists(project: str) -> bool:
    """True if the project has a saved session or a running timer."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT 1 FROM sessions WHERE project = ?"
            " UNION ALL SELECT 1 FROM active WHERE project = ? LIMIT 1",
            (project, project),
        ).fetchone() is not None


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


def _clock_range(row: sqlite3.Row) -> str:
    s = datetime.fromisoformat(row["start_ts"]).astimezone()
    e = datetime.fromisoformat(row["end_ts"]).astimezone()
    return f"{row['project']} {s:%H:%M}–{e:%H:%M}"


def _join_notes(rows: list[sqlite3.Row]) -> str | None:
    # A paused-and-resumed session repeats its note; keep each one once.
    notes = dict.fromkeys(n.strip() for n in (r["note"] for r in rows) if n and n.strip())
    return " / ".join(notes) or None


def _plan_merge(conn: sqlite3.Connection, ids: list[int], sum_durations: bool) -> dict:
    unique = list(dict.fromkeys(ids))
    if len(unique) < 2:
        raise ValueError("Pick at least two sessions to merge.")
    marks = ", ".join("?" * len(unique))
    rows = conn.execute(
        f"SELECT * FROM sessions WHERE id IN ({marks}) ORDER BY start_ts, id", unique
    ).fetchall()
    if len(rows) != len(unique):
        raise ValueError("Some of those sessions no longer exist.")
    days = {datetime.fromisoformat(r["start_ts"]).astimezone().date() for r in rows}
    if len(days) > 1:
        raise ValueError("Those sessions are on different days. Only sessions from one day can be merged.")

    start_dt = datetime.fromisoformat(rows[0]["start_ts"])
    if sum_durations:
        duration = sum(r["duration_sec"] for r in rows)
        end_dt = start_dt + timedelta(seconds=duration)
        if len(split_at_midnights(start_dt, end_dt)) > 1:
            raise ValueError("The summed time runs past midnight. Merge fewer sessions or use span mode.")
    else:
        end_dt = max(datetime.fromisoformat(r["end_ts"]) for r in rows)
        duration = (end_dt - start_dt).total_seconds()
        covered = conn.execute(
            f"SELECT * FROM sessions WHERE end_ts > ? AND start_ts < ? AND id NOT IN ({marks})"
            " ORDER BY start_ts, id",
            (_utc_iso(start_dt), _utc_iso(end_dt), *unique),
        ).fetchall()
        if covered:
            raise ValueError(
                f"The merged span would cover {_clock_range(covered[0])}, counting it twice. "
                "Include it in the merge or use sum mode."
            )
        # A running timer covers its start up to now, so it overlaps if it
        # started before the span ends and the span starts before now.
        timer = conn.execute(
            "SELECT * FROM active WHERE start_ts < ? ORDER BY start_ts, id LIMIT 1",
            (_utc_iso(end_dt),),
        ).fetchone()
        if timer is not None and datetime.now(timezone.utc) > start_dt:
            started = datetime.fromisoformat(timer["start_ts"]).astimezone()
            raise ValueError(
                f"The merged span would cover the running {timer['project']} timer "
                f"(started {started:%H:%M}), counting that time twice. "
                "Stop it first or use sum mode."
            )
    return {
        "ids": unique,
        "project": rows[0]["project"],
        "projects": list(dict.fromkeys(r["project"] for r in rows)),
        "start_ts": _utc_iso(start_dt),
        "end_ts": _utc_iso(end_dt),
        "duration_sec": duration,
        "note": _join_notes(rows),
        "paused": bool(rows[-1]["paused"]),
    }


def preview_merge(ids: list[int], sum_durations: bool = False) -> dict:
    """What merge_sessions would produce, without writing. Raises the same ValueErrors."""
    with get_conn() as conn:
        return _plan_merge(conn, ids, sum_durations)


def merge_sessions(ids: list[int], sum_durations: bool = False) -> dict:
    """Merge two or more sessions into one, in a single transaction.

    Span mode runs from the earliest start to the latest end; sum mode keeps
    the summed duration from the earliest start. The earliest session's
    project wins and the notes are joined with " / ". Raises ValueError with
    a message for the user when the sessions are on different days or a span
    would cover a session that isn't part of the merge.
    """
    with _transaction() as conn:
        plan = _plan_merge(conn, ids, sum_durations)
        marks = ", ".join("?" * len(plan["ids"]))
        conn.execute(f"DELETE FROM sessions WHERE id IN ({marks})", plan["ids"])
        new_id = _insert_split_sessions(
            conn,
            plan["project"],
            datetime.fromisoformat(plan["start_ts"]),
            datetime.fromisoformat(plan["end_ts"]),
            plan["note"],
            paused_last=plan["paused"],
        )
    return {
        "id": new_id,
        "project": plan["project"],
        "start_ts": plan["start_ts"],
        "end_ts": plan["end_ts"],
        "duration_sec": plan["duration_sec"],
        "note": plan["note"],
    }


def _activation_blocker(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    latest = conn.execute(f"SELECT id FROM sessions {_NEWEST_FIRST} LIMIT 1").fetchone()
    if latest["id"] != row["id"]:
        return "Only the most recent session can be resumed."
    if conn.execute("SELECT 1 FROM active WHERE project = ?", (row["project"],)).fetchone():
        return f"{row['project']} already has a running timer."
    if datetime.fromisoformat(row["end_ts"]) > datetime.now(timezone.utc):
        return "That session ends in the future, so it can't be resumed."
    return None


def resume_blocker(session_id: int) -> str | None:
    """Why activate_session would refuse this session, or None if it wouldn't."""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            return "That session no longer exists."
        return _activation_blocker(conn, row)


def activate_session(session_id: int) -> tuple[str, datetime, int] | None:
    """Move a completed session back to active, preserving its original start_ts.
    Returns (project, start_dt, new_active_id), or None if the session is gone.

    Only the most recent session can be resumed, and never into a second
    timer for a project that is already running; otherwise ValueError.
    The timer keeps a copy of the session for cancel_session to restore.
    """
    with _transaction() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            return None
        problem = _activation_blocker(conn, row)
        if problem:
            raise ValueError(problem)
        saved = {key: row[key] for key in ("start_ts", "end_ts", "duration_sec", "note", "paused")}
        cursor = conn.execute(
            "INSERT INTO active (project, start_ts, note, resumed) VALUES (?, ?, ?, ?)",
            (row["project"], row["start_ts"], row["note"], json.dumps(saved)),
        )
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    return row["project"], datetime.fromisoformat(row["start_ts"]), cursor.lastrowid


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


def get_sessions_overlapping_range(start: datetime, end: datetime) -> list[sqlite3.Row]:
    """Return sessions that overlap [start, end) — includes sessions that
    started before the range but end within it (i.e. cross midnight)."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM sessions WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts ASC",
            (_utc_iso(start), _utc_iso(end)),
        ).fetchall()


def find_overlaps(
    start: datetime, end: datetime, exclude_id: int | None = None
) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    """Saved sessions (but exclude_id) and running timers that share time with [start, end).

    A timer covers its start up to now, not the future, so a span that
    starts later overlaps none of them.
    """
    with get_conn() as conn:
        sessions = conn.execute(
            "SELECT * FROM sessions WHERE end_ts > ? AND start_ts < ? AND id IS NOT ?"
            " ORDER BY start_ts, id",
            (_utc_iso(start), _utc_iso(end), exclude_id),
        ).fetchall()
        timers = []
        if start < datetime.now(timezone.utc):
            timers = conn.execute(
                "SELECT * FROM active WHERE start_ts < ? ORDER BY start_ts, id", (_utc_iso(end),)
            ).fetchall()
    return sessions, timers


def rename_project(old_name: str, new_name: str) -> dict:
    """Rename a project in history and running timers. Raises ValueError
    when both names have a running timer: joined, they would count twice."""
    with _transaction() as conn:
        running = conn.execute(
            "SELECT DISTINCT project FROM active WHERE project IN (?, ?)", (old_name, new_name)
        ).fetchall()
        if len(running) == 2:
            raise ValueError(
                f"{old_name} and {new_name} both have a running timer. Stop one of them first."
            )
        c1 = conn.execute("UPDATE sessions SET project = ? WHERE project = ?", (new_name, old_name))
        c2 = conn.execute("UPDATE active SET project = ? WHERE project = ?", (new_name, old_name))
    return {"sessions": c1.rowcount, "active": c2.rowcount}
