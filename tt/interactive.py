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


def _get_date_ranges() -> dict[str, tuple[datetime, datetime, datetime]]:
    now = datetime.now(timezone.utc)
    local_now = now.astimezone()

    # Day
    day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_start_utc = day_start.astimezone(timezone.utc)
    day_end_utc = day_start_utc + timedelta(days=1)

    # Week (Monday start)
    week_start_local = local_now - timedelta(days=local_now.weekday())
    week_start_local = week_start_local.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start_utc = week_start_local.astimezone(timezone.utc)
    week_end_utc = week_start_utc + timedelta(days=7)

    # Month
    month_start_local = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_start_utc = month_start_local.astimezone(timezone.utc)
    if month_start_local.month == 12:
        next_month = month_start_local.replace(year=month_start_local.year + 1, month=1)
    else:
        next_month = month_start_local.replace(month=month_start_local.month + 1)
    month_end_utc = next_month.astimezone(timezone.utc)

    return {
        "day": (day_start_utc, day_end_utc, day_start_utc),
        "week": (week_start_utc, week_end_utc, week_start_utc),
        "month": (month_start_utc, month_end_utc, month_start_utc),
    }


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
    if data[0:1] == b"\x1b":
        return None  # ignore unknown escape sequences
    ch = data[0:1]
    if ch in (b"q", b"Q"):
        return "quit"
    if ch == b"l":
        return "right"
    if ch == b"h":
        return "left"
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
    hint = "\x1b[2m← → switch tab    q quit\x1b[0m"
    return tab_bar + "    " + hint


def interactive_report(initial_period: str = "day", project_filter: str | None = None) -> None:
    db.init_db()

    if not sys.stdin.isatty():
        # Non-interactive fallback: print the requested period and exit
        con = Console()
        colors = load_colors()
        ranges = _get_date_ranges()
        start_utc, end_utc, ref_date = ranges[initial_period]
        rows = db.get_sessions_in_range(start_utc, end_utc)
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
                ranges = _get_date_ranges()
                period = PERIOD_KEYS[active_idx]
                start_utc, end_utc, ref_date = ranges[period]
                rows = db.get_sessions_in_range(start_utc, end_utc)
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
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write("\x1b[?1049l\x1b[?25h")
        sys.stdout.flush()
