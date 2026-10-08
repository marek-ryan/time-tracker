"""Made-up data for `tt --demo`, kept in a temp folder that stands in for the real one."""

from __future__ import annotations

import os
import random
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from tt import db
from tt.config import save_colors
from tt.time_utils import local_datetime, split_at_midnights


COLORS = {
    "Data pipeline": "bright_blue",
    "Portfolio site": "bright_green",
    "Thesis": "bright_magenta",
    "Reading": "bright_cyan",
    "Open source": "bright_yellow",
    "Admin": "bright_red",
}

NOTES = {
    "Data pipeline": ["backfill March data", "flaky ingest job", "schema migration", "retry on API timeouts"],
    "Portfolio site": ["landing page layout", "dark mode", "case study images", "fix mobile nav"],
    "Thesis": ["literature review", "chapter 3 edits", "results figures", "supervisor feedback"],
    "Reading": ["Designing Data-Intensive Applications", "The Pragmatic Programmer", "papers backlog"],
    "Open source": ["triage issues", "docs PR", "release notes"],
    "Admin": ["invoices", "email", "weekly planning", "expenses"],
}

DAYS = 28
OVERNIGHT_DAYS_AGO = 5
RUNNING = ("Portfolio site", "contact form")
RUNNING_FOR = timedelta(minutes=40)

Session = tuple[str, datetime, datetime]


def create_demo() -> Path:
    """Point tt at a new temp folder filled with made-up data and return the folder.

    The database and config paths come from XDG_DATA_HOME and XDG_CONFIG_HOME,
    so this has to run before anything reads either.
    """
    folder = Path(tempfile.mkdtemp(prefix="tt-demo-"))
    os.environ["XDG_DATA_HOME"] = str(folder / "data")
    os.environ["XDG_CONFIG_HOME"] = str(folder / "config")
    db.init_db()
    seed(datetime.now(timezone.utc))
    return folder


def seed(now: datetime) -> None:
    """Four weeks of sessions up to now, plus one timer started shortly before now."""
    rng = random.Random(2026)
    today = now.astimezone().date()
    timer_start = now - RUNNING_FOR
    cutoff = timer_start - timedelta(minutes=5)
    rows: list[tuple[str, str, str, float, str | None]] = []
    for days_ago in range(DAYS - 1, -1, -1):
        day = today - timedelta(days=days_ago)
        for project, start, end in _sessions(day, rng, overnight=days_ago == OVERNIGHT_DAYS_AGO):
            if end > cutoff:
                continue
            note = _note(project, rng)
            # Split at midnight the way tt stores every session.
            rows += [
                (project, s.isoformat(), e.isoformat(), (e - s).total_seconds(), note)
                for s, e in split_at_midnights(start, end)
            ]
    # One transaction: a commit per session takes most of a second on a real disk.
    with db.get_conn() as conn:
        conn.executemany(
            "INSERT INTO sessions (project, start_ts, end_ts, duration_sec, note) VALUES (?, ?, ?, ?, ?)",
            rows,
        )
    save_colors(dict(COLORS))
    project, note = RUNNING
    active_id, _ = db.start_session(project, note)
    db.update_active_session(active_id, timer_start, note)


def _sessions(day: date, rng: random.Random, overnight: bool) -> list[Session]:
    weekday = day.weekday()
    if weekday < 5:
        sessions = _lay_out(day, time(8, rng.randint(30, 59)), _workday(weekday, rng), rng)
        if weekday < 4 and not overnight and rng.random() < 0.35:
            sessions += _lay_out(day, time(20, rng.randint(0, 59)), [("Reading", rng.randint(25, 60))], rng)
    else:
        sessions = _weekend(day, rng)
    if overnight:
        start = local_datetime(day, time(22, 40))
        sessions.append(("Thesis", start, start + timedelta(hours=2, minutes=35)))
    return sessions


def _workday(weekday: int, rng: random.Random) -> list[tuple[str | None, int]]:
    """(project, minutes) blocks in order, Monday = 0. No project is a break."""
    return [
        ("Admin", rng.randint(40, 55) if weekday == 0 else rng.randint(10, 25)),
        ("Data pipeline", rng.randint(110, 170)),
        (None, rng.randint(35, 60)),
        ("Thesis" if weekday in (1, 3) else "Portfolio site", rng.randint(80, 140)),
        ("Data pipeline", rng.randint(60, 110)),
        ("Open source", rng.randint(45, 80)) if weekday == 4 else ("Portfolio site", rng.randint(30, 60)),
    ]


def _weekend(day: date, rng: random.Random) -> list[Session]:
    if day.weekday() == 5:
        plans = [(0.6, time(10, rng.randint(0, 59)), "Open source", rng.randint(60, 150)),
                 (0.4, time(16, rng.randint(0, 59)), "Reading", rng.randint(45, 90))]
    else:
        plans = [(0.35, time(13, rng.randint(0, 59)), "Thesis", rng.randint(90, 150)),
                 (0.5, time(17, rng.randint(0, 59)), "Reading", rng.randint(45, 90))]
    sessions: list[Session] = []
    for chance, clock, project, minutes in plans:
        if rng.random() < chance:
            sessions += _lay_out(day, clock, [(project, minutes)], rng)
    return sessions


def _lay_out(
    day: date, clock: time, plan: list[tuple[str | None, int]], rng: random.Random
) -> list[Session]:
    """Place blocks one after another from a start time, with short breaks between."""
    cursor = local_datetime(day, clock)
    sessions: list[Session] = []
    for project, minutes in plan:
        if project is None:
            cursor += timedelta(minutes=minutes)
            continue
        # Timed sessions never land on whole minutes.
        start = cursor + timedelta(seconds=rng.randint(0, 59))
        end = start + timedelta(minutes=minutes, seconds=rng.randint(0, 59))
        sessions.append((project, start, end))
        cursor = end + timedelta(minutes=rng.randint(5, 15))
    return sessions


def _note(project: str, rng: random.Random) -> str | None:
    return rng.choice(NOTES[project]) if rng.random() < 0.3 else None
