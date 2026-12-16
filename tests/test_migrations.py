"""Upgrading databases written by older versions of tt."""

import multiprocessing
import os
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pytest

from tt import db
from tt.time_utils import split_session_by_day

# What every tt since the paused flag left behind: no user_version, the
# columns added one ALTER at a time, active rebuilt without its CHECK.
CURRENT_SCHEMA = """
    CREATE TABLE sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project TEXT NOT NULL,
        start_ts TEXT NOT NULL,
        end_ts TEXT NOT NULL,
        duration_sec REAL NOT NULL
    );
    ALTER TABLE sessions ADD COLUMN note TEXT;
    ALTER TABLE sessions ADD COLUMN paused INTEGER DEFAULT 0;
    CREATE TABLE "active" (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project TEXT NOT NULL,
        start_ts TEXT NOT NULL,
        note TEXT
    );
"""

FIRST_SCHEMA = """
    CREATE TABLE sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project TEXT NOT NULL,
        start_ts TEXT NOT NULL,
        end_ts TEXT NOT NULL,
        duration_sec REAL NOT NULL
    );
    CREATE TABLE active (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        project TEXT NOT NULL,
        start_ts TEXT NOT NULL
    );
"""

# Times in UTC; the comments give Europe/Berlin (UTC+2 in June).
SESSIONS = [
    # id, project, start_ts, end_ts, duration_sec, note, paused
    (1, "Blog", "2026-06-10T07:00:00+00:00", "2026-06-10T08:00:00+00:00", 3600.0, "a", 0),
    # 22:00 -> 02:00 next day
    (2, "Blog", "2026-06-10T20:00:00+00:00", "2026-06-11T00:00:00+00:00", 14400.0, "late", 0),
    # 23:30 on the 12th -> 00:30 on the 14th, paused
    (3, "Thesis", "2026-06-12T21:30:00+00:00", "2026-06-13T22:30:00+00:00", 90000.0, None, 1),
    (4, "Thesis", "2026-06-15T08:00:00.123456+00:00", "2026-06-15T09:00:00+00:00", 3599.876544, "µs", 0),
    # 23:00 -> exactly midnight, nothing to split
    (5, "Blog", "2026-06-16T21:00:00+00:00", "2026-06-16T22:00:00+00:00", 3600.0, None, 0),
    # 23:00 -> 01:00 with a hand-edited 1.5h duration
    (6, "Blog", "2026-06-18T21:00:00+00:00", "2026-06-18T23:00:00+00:00", 5400.0, "edited", 0),
]
ACTIVE = [
    (1, "Blog", "2026-06-20T21:00:00+00:00", "running since yesterday"),
    (2, "Thesis", "2026-06-21T06:00:00.5+00:00", None),
]


@pytest.fixture
def legacy_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_tz) -> Path:
    """An empty data dir in Europe/Berlin for building an old database."""
    local_tz("Europe/Berlin")
    data = tmp_path / "legacy"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    return data / "tt"


def build(schema: str, sessions: list[tuple] = (), active: list[tuple] = ()) -> Path:
    path = db.get_db_path()
    conn = sqlite3.connect(path)
    conn.executescript(schema)
    session_cols = [r[1] for r in conn.execute("PRAGMA table_info(sessions)")]
    active_cols = [r[1] for r in conn.execute("PRAGMA table_info(active)")]
    for row in sessions:
        conn.execute(
            f"INSERT INTO sessions ({', '.join(session_cols)}) VALUES ({', '.join('?' * len(session_cols))})",
            row[: len(session_cols)],
        )
    for row in active:
        conn.execute(
            f"INSERT INTO active ({', '.join(active_cols)}) VALUES ({', '.join('?' * len(active_cols))})",
            row[: len(active_cols)],
        )
    conn.commit()
    conn.close()
    return path


def dump(path: Path, table: str) -> list[tuple]:
    conn = sqlite3.connect(path)
    try:
        return conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
    finally:
        conn.close()


def timers(path: Path) -> list[tuple]:
    """The running timers' own columns, without the copy a resumed one keeps."""
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT id, project, start_ts, note FROM active ORDER BY id").fetchall()
    finally:
        conn.close()


def version(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def daily_totals(rows: list[tuple]) -> dict[tuple[str, str], float]:
    totals: dict[tuple[str, str], float] = defaultdict(float)
    for _, project, start, end, duration, *_ in rows:
        for day, secs in split_session_by_day(start, end, duration):
            totals[(project, day.isoformat())] += secs
    return {k: round(v, 6) for k, v in totals.items()}


def test_current_schema_without_version_upgrades_once(legacy_dir, local_tz):
    path = build(CURRENT_SCHEMA, SESSIONS, ACTIVE)
    before = dump(path, "sessions")
    totals_before = daily_totals(before)

    db.init_db()

    assert version(path) == db.SCHEMA_VERSION
    backups = list(legacy_dir.glob("tt.db.bak-v0-*"))
    assert len(backups) == 1
    assert dump(backups[0], "sessions") == before
    assert dump(backups[0], "active") == ACTIVE

    # Running timers keep their ids, so a live `tt start` still finds its row.
    assert timers(path) == ACTIVE

    after = dump(path, "sessions")
    by_id = {r[0]: r for r in after}
    for untouched in (1, 4, 5):
        assert by_id[untouched] == SESSIONS[untouched - 1]

    # 22:00 -> 02:00 becomes 22:00 -> 00:00 (same id) plus 00:00 -> 02:00.
    assert by_id[2] == (2, "Blog", "2026-06-10T20:00:00+00:00", "2026-06-10T22:00:00+00:00", 7200.0, "late", 0)
    # 23:30 on the 12th -> 00:30 on the 14th: three pieces, paused only on the last.
    assert by_id[3][2:5] == ("2026-06-12T21:30:00+00:00", "2026-06-12T22:00:00+00:00", 1800.0)
    assert by_id[3][6] == 0
    assert by_id[6][3:5] == ("2026-06-18T22:00:00+00:00", 3600.0)

    new = sorted((r for r in after if r[0] > 6), key=lambda r: r[2])
    assert [r[1:] for r in new] == [
        ("Blog", "2026-06-10T22:00:00+00:00", "2026-06-11T00:00:00+00:00", 7200.0, "late", 0),
        ("Thesis", "2026-06-12T22:00:00+00:00", "2026-06-13T22:00:00+00:00", 86400.0, None, 0),
        ("Thesis", "2026-06-13T22:00:00+00:00", "2026-06-13T22:30:00+00:00", 1800.0, None, 1),
        ("Blog", "2026-06-18T22:00:00+00:00", "2026-06-18T23:00:00+00:00", 1800.0, "edited", 0),
    ]
    assert len(after) == len(SESSIONS) + 4
    assert daily_totals(after) == totals_before

    # A later start in another time zone must not split history again.
    local_tz("America/New_York")
    db.init_db()
    assert dump(path, "sessions") == after
    assert timers(path) == ACTIVE
    assert len(list(legacy_dir.glob("tt.db.bak-*"))) == 1


def test_history_is_not_split_again_in_another_time_zone(legacy_dir, local_tz):
    path = build(CURRENT_SCHEMA, SESSIONS, ACTIVE)
    db.init_db()
    settled = dump(path, "sessions")
    for zone in ("America/New_York", "Asia/Tokyo", "UTC"):
        local_tz(zone)
        db.init_db()
        assert dump(path, "sessions") == settled


def test_first_schema_with_a_running_timer(legacy_dir):
    path = build(
        FIRST_SCHEMA,
        [(1, "Blog", "2026-06-10T07:00:00+00:00", "2026-06-10T08:00:00+00:00", 3600.0)],
        [(1, "Blog", "2026-06-20T21:00:00+00:00")],
    )
    db.init_db()

    assert version(path) == db.SCHEMA_VERSION
    assert timers(path) == [(1, "Blog", "2026-06-20T21:00:00+00:00", None)]
    assert dump(path, "sessions") == [
        (1, "Blog", "2026-06-10T07:00:00+00:00", "2026-06-10T08:00:00+00:00", 3600.0, None, 0)
    ]
    db.start_session("Thesis")
    assert len(db.get_all_active()) == 2
    assert len(list(legacy_dir.glob("tt.db.bak-v0-*"))) == 1


def test_rebuild_left_half_done_before_the_drop(legacy_dir):
    path = build(FIRST_SCHEMA + "ALTER TABLE active ADD COLUMN note TEXT;", active=[(1, "Blog", "2026-06-20T21:00:00+00:00", "n")])
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE active_new (id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL, start_ts TEXT NOT NULL, note TEXT)")
    conn.commit()
    conn.close()

    db.init_db()

    assert timers(path) == [(1, "Blog", "2026-06-20T21:00:00+00:00", "n")]
    assert "active_new" not in {r[0] for r in sqlite3.connect(path).execute("SELECT name FROM sqlite_master")}


def test_rebuild_left_half_done_after_the_drop(legacy_dir):
    path = build(CURRENT_SCHEMA, active=[(1, "Blog", "2026-06-20T21:00:00+00:00", "n")])
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE active RENAME TO active_new")
    conn.commit()
    conn.close()

    db.init_db()

    assert timers(path) == [(1, "Blog", "2026-06-20T21:00:00+00:00", "n")]


def test_a_failed_migration_changes_nothing(legacy_dir, monkeypatch):
    path = build(FIRST_SCHEMA, active=[(1, "Blog", "2026-06-20T21:00:00+00:00")])

    def explode(conn: sqlite3.Connection) -> None:
        raise RuntimeError("disk on fire")

    original = db._MIGRATIONS
    steps = [(v, explode if v == db.SCHEMA_VERSION else step, rewrites) for v, step, rewrites in original]
    monkeypatch.setattr(db, "_MIGRATIONS", tuple(steps))
    with pytest.raises(RuntimeError):
        db.init_db()

    conn = sqlite3.connect(path)
    active_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'active'").fetchone()[0]
    columns = [r[1] for r in conn.execute("PRAGMA table_info(sessions)")]
    conn.close()
    assert "CHECK" in active_sql
    assert "note" not in columns
    assert version(path) == 0

    monkeypatch.setattr(db, "_MIGRATIONS", original)
    db.init_db()
    assert version(path) == db.SCHEMA_VERSION
    assert timers(path) == [(1, "Blog", "2026-06-20T21:00:00+00:00", None)]


def _init_after(barrier) -> None:
    barrier.wait()
    db.init_db()


def test_two_processes_starting_together_split_once(legacy_dir):
    path = build(CURRENT_SCHEMA, SESSIONS, ACTIVE)
    ctx = multiprocessing.get_context("fork")
    barrier = ctx.Barrier(2)
    procs = [ctx.Process(target=_init_after, args=(barrier,)) for _ in range(2)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    assert len(dump(path, "sessions")) == len(SESSIONS) + 4
    assert len(list(legacy_dir.glob("tt.db.bak-*"))) == 1


def test_timers_get_room_for_the_session_they_resume(legacy_dir):
    path = build(CURRENT_SCHEMA, SESSIONS, ACTIVE)
    db.init_db()
    assert dump(path, "active") == [(*row, None) for row in ACTIVE]


def test_a_backup_cut_short_never_takes_the_backup_name(legacy_dir, monkeypatch):
    # The copy was written under its final name, so a run killed halfway
    # left an empty database there that looked like the backup.
    path = build(CURRENT_SCHEMA, SESSIONS, ACTIVE)
    stale = legacy_dir / ".tt.db.bak-v0-20260101-000000.tmp-journal"
    stale.write_bytes(b"left by a killed run")
    rename = os.replace

    def killed(src, dst):
        raise KeyboardInterrupt

    monkeypatch.setattr(db.os, "replace", killed)
    with pytest.raises(KeyboardInterrupt):
        db.init_db()
    monkeypatch.setattr(db.os, "replace", rename)
    assert list(legacy_dir.glob("tt.db.bak-*")) == []
    assert version(path) == 0

    db.init_db()
    (backup,) = legacy_dir.glob("tt.db.bak-v0-*")
    assert dump(backup, "sessions") == SESSIONS
    assert [p.name for p in legacy_dir.iterdir() if p.name.startswith(".")] == []


def test_a_fresh_database_gets_no_backup(sandbox):
    path = db.get_db_path()
    assert version(path) == db.SCHEMA_VERSION
    assert list(path.parent.glob("*.bak-*")) == []


def test_a_short_hand_edited_duration_leaves_no_empty_row(legacy_dir):
    # 23:00 -> 01:00 holding only 30 minutes, all of them before midnight.
    # The piece after midnight used to be stored as a row of 0m that took
    # the paused flag with it.
    path = build(CURRENT_SCHEMA, [
        (1, "Blog", "2026-06-10T21:00:00+00:00", "2026-06-10T23:00:00+00:00", 1800.0, "short", 1),
    ])
    db.init_db()
    assert dump(path, "sessions") == [
        (1, "Blog", "2026-06-10T21:00:00+00:00", "2026-06-10T22:00:00+00:00", 1800.0, "short", 1),
    ]


def test_a_row_that_does_not_parse_is_left_alone(legacy_dir):
    # It stopped every command with a traceback, and each try left one
    # more full backup behind.
    garbage = (7, "Blog", "yesterday 9am", "2026-06-10T23:00:00+00:00", 3600.0, None, 0)
    path = build(CURRENT_SCHEMA, [SESSIONS[1], garbage])
    db.init_db()
    db.init_db()
    assert version(path) == db.SCHEMA_VERSION
    rows = dump(path, "sessions")
    assert garbage in rows
    assert len(rows) == 3
    assert len(list(legacy_dir.glob("tt.db.bak-*"))) == 1


def test_the_split_says_how_many_rows_in_which_zone_and_where_the_copy_is(legacy_dir, capsys):
    build(CURRENT_SCHEMA, SESSIONS, ACTIVE)
    db.init_db()
    (backup,) = legacy_dir.glob("tt.db.bak-v0-*")
    err = capsys.readouterr().err
    assert "Split 3 sessions" in err
    zone = datetime.now().astimezone().strftime("%Z, UTC%z")
    assert zone in ("CET, UTC+0100", "CEST, UTC+0200")
    assert zone in err
    assert str(backup) in err
    db.init_db()
    assert capsys.readouterr().err == ""
