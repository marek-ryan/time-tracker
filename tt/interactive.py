from __future__ import annotations

import os
import select
import signal
import sqlite3
import sys
import termios
import tty
from datetime import datetime, timedelta, timezone
from io import StringIO

from rich.console import Console

from tt import db
from tt.config import load_colors
from tt.display import render_daily, render_monthly, render_weekly

TABS = ["Day", "Week", "Month"]
PERIOD_KEYS = ["day", "week", "month"]


def _local_midnight_to_utc(year: int, month: int, day: int) -> datetime:
    """Convert a local date's midnight to UTC, respecting DST.

    Uses a naive datetime (implicitly local time) so Python picks the correct
    DST offset for that specific date, rather than inheriting the current offset.
    """
    return datetime(year, month, day).astimezone(timezone.utc)


def _get_range_for_period(period: str, offset: int) -> tuple[datetime, datetime, datetime]:
    """Return (start_utc, end_utc, ref_utc) for the given period shifted by offset steps.

    offset=0 is current period, offset=-1 is previous, etc. Offset must be <= 0.
    """
    today = datetime.now().date()

    if period == "day":
        target = today + timedelta(days=offset)
        next_day = target + timedelta(days=1)
        start_utc = _local_midnight_to_utc(target.year, target.month, target.day)
        end_utc = _local_midnight_to_utc(next_day.year, next_day.month, next_day.day)
        return start_utc, end_utc, start_utc

    if period == "week":
        week_start = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
        week_end = week_start + timedelta(days=7)
        start_utc = _local_midnight_to_utc(week_start.year, week_start.month, week_start.day)
        end_utc = _local_midnight_to_utc(week_end.year, week_end.month, week_end.day)
        return start_utc, end_utc, start_utc

    # month
    target_month = today.month + offset
    target_year = today.year
    while target_month <= 0:
        target_month += 12
        target_year -= 1
    while target_month > 12:
        target_month -= 12
        target_year += 1
    start_utc = _local_midnight_to_utc(target_year, target_month, 1)
    if target_month == 12:
        end_utc = _local_midnight_to_utc(target_year + 1, 1, 1)
    else:
        end_utc = _local_midnight_to_utc(target_year, target_month + 1, 1)
    return start_utc, end_utc, start_utc


def _render_to_string(period: str, rows: list[sqlite3.Row], colors: dict[str, str], ref_date: datetime, width: int) -> str:
    buf = StringIO()
    con = Console(file=buf, width=width, force_terminal=True)

    if period == "day":
        render_daily(rows, colors, ref_date, con=con)
    elif period == "week":
        render_weekly(rows, colors, ref_date, con=con)
    elif period == "month":
        render_monthly(rows, colors, ref_date, con=con)

    return buf.getvalue()


def _flush_stdin(fd: int) -> None:
    termios.tcflush(fd, termios.TCIFLUSH)


def _read_key(fd: int) -> str | None:
    if not select.select([fd], [], [], 0.1)[0]:
        return None
    data = os.read(fd, 8)
    if not data:
        return None
    if data == b"\x1b[C":
        return "right"
    if data == b"\x1b[D":
        return "left"
    if data == b"\x1b[A":
        return "up"
    if data == b"\x1b[B":
        return "down"
    if data[0:1] == b"\x1b":
        return None  # ignore unknown escape sequences
    ch = data[0:1]
    if ch in (b"q", b"Q"):
        return "quit"
    if ch == b"l":
        return "right"
    if ch == b"h":
        return "left"
    if ch == b"k":
        return "up"
    if ch == b"j":
        return "down"
    if ch in (b"t", b"T"):
        return "today"
    if ch in (b"\x03", b"\x04"):  # Ctrl+C, Ctrl+D
        return "quit"
    return None


def _build_tab_bar(active_idx: int, width: int) -> str:
    parts = []
    for i, tab in enumerate(TABS):
        if i == active_idx:
            parts.append(f"\x1b[1m\x1b[4m {tab} \x1b[0m")
        else:
            parts.append(f"\x1b[2m {tab} \x1b[0m")
    tab_bar = "  │  ".join(parts)
    hint = "\x1b[2m← → tab    ↑↓ period    t today    q quit\x1b[0m"
    return tab_bar + "    " + hint


def interactive_report(initial_period: str = "day", project_filter: str | None = None) -> None:
    db.init_db()

    if not sys.stdin.isatty():
        # Non-interactive fallback: print the requested period and exit
        con = Console()
        colors = load_colors()
        start_utc, end_utc, ref_date = _get_range_for_period(initial_period, 0)
        rows = db.get_sessions_overlapping_range(start_utc, end_utc)
        if project_filter:
            rows = [r for r in rows if r["project"] == project_filter]
        if initial_period == "day":
            render_daily(rows, colors, ref_date)
        elif initial_period == "week":
            render_weekly(rows, colors, ref_date)
        elif initial_period == "month":
            render_monthly(rows, colors, ref_date)
        return

    active_idx = PERIOD_KEYS.index(initial_period)
    offsets = [0, 0, 0]  # per-tab offset; 0 = current period, -1 = previous, etc.
    con = Console()
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)

    _running = True

    def _handle_signal(sig: int, frame: object) -> None:
        nonlocal _running
        _running = False

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    # Enter alternate screen, hide cursor
    sys.stdout.write("\x1b[?1049h\x1b[?25l")
    sys.stdout.flush()

    try:
        tty.setraw(fd)
        _flush_stdin(fd)
        need_redraw = True

        while _running:
            if need_redraw:
                width = con.width
                colors = load_colors()
                period = PERIOD_KEYS[active_idx]
                start_utc, end_utc, ref_date = _get_range_for_period(period, offsets[active_idx])
                rows = db.get_sessions_overlapping_range(start_utc, end_utc)
                if project_filter:
                    rows = [r for r in rows if r["project"] == project_filter]

                content = _render_to_string(period, rows, colors, ref_date, width)
                tab_bar = _build_tab_bar(active_idx, width)

                frame_buf = []
                frame_buf.append("\x1b[H\x1b[2J")
                frame_buf.append("\r\n")
                frame_buf.append("  " + tab_bar + "\r\n")
                frame_buf.append("\r\n")
                # Raw mode needs \r\n, Rich output only has \n
                frame_buf.append(content.replace("\n", "\r\n"))

                sys.stdout.write("".join(frame_buf))
                sys.stdout.flush()
                need_redraw = False

            key = _read_key(fd)
            if key is None:
                continue
            if key == "quit":
                break
            if key == "right":
                active_idx = (active_idx + 1) % len(TABS)
                need_redraw = True
            elif key == "left":
                active_idx = (active_idx - 1) % len(TABS)
                need_redraw = True
            elif key == "down":
                offsets[active_idx] -= 1
                need_redraw = True
            elif key == "up":
                if offsets[active_idx] < 0:
                    offsets[active_idx] += 1
                    need_redraw = True
            elif key == "today":
                if offsets[active_idx] != 0:
                    offsets[active_idx] = 0
                    need_redraw = True
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write("\x1b[?1049l\x1b[?25h")
        sys.stdout.flush()
