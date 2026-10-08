"""Seeding, driving and screen-reading helpers for the TUI tests."""

from __future__ import annotations

import asyncio
import html
import re
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time, timedelta, timezone

from textual.errors import NoWidget
from textual.pilot import Pilot

from tt import db
from tt.config import assign_color, load_colors
from tt.tui.app import TimeTrackerApp

# Rich draws each cell 0.61 em wide at its 20px default font.
_CELL_PX = 12.2


def local(day: int, hh: int, mm: int, ss: int = 0) -> datetime:
    """UTC instant of a local wall-clock time `day` days from today."""
    d = date.today() + timedelta(days=day)
    return datetime.combine(d, time(hh, mm, ss)).astimezone().astimezone(timezone.utc)


def add(project: str, day: int, start: str, end: str, note: str | None = None) -> int:
    """Add a finished session from 'HH:MM' strings on a day relative to today."""
    assign_color(project, load_colors())
    (h1, m1), (h2, m2) = (map(int, start.split(":")), map(int, end.split(":")))
    return db.add_session(project, local(day, h1, m1), local(day, h2, m2), note)


def start_timer(project: str, minutes_ago: float, note: str | None = None) -> int:
    """Start a running timer that began some minutes ago."""
    assign_color(project, load_colors())
    sid, _ = db.start_session(project, note)
    began = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    with db.get_conn() as conn:
        conn.execute("UPDATE active SET start_ts = ? WHERE id = ?", (began.isoformat(), sid))
    return sid


def sessions() -> list:
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM sessions ORDER BY start_ts").fetchall()


def active() -> list:
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM active ORDER BY id").fetchall()


def screen_text(app) -> str:
    """The screen as plain text, one line per row, read off a screenshot."""
    rows: dict[float, list[tuple[float, str]]] = {}
    for m in re.finditer(r'<text[^>]*?x="([\d.]+)" y="([\d.]+)"[^>]*>(.*?)</text>', app.export_screenshot()):
        x, y, text = float(m.group(1)), float(m.group(2)), html.unescape(m.group(3))
        rows.setdefault(y, []).append((x, text))
    lines = []
    for y in sorted(rows):
        line = ""
        for x, text in sorted(rows[y]):
            col = round(x / _CELL_PX)
            line = line.ljust(col)[:col] + text
        lines.append(line.replace("\xa0", " ").rstrip())
    return "\n".join(lines)


def widget_text(app, widget) -> str:
    """What a widget shows on screen, its lines joined by spaces."""
    region = widget.region
    # The screenshot carries the window title on a line of its own.
    lines = [line for line in screen_text(app).splitlines() if line.strip() != app.title]
    return " ".join(
        lines[y][region.x:region.right].strip() for y in range(region.y, min(region.bottom, len(lines)))
    )


def on_screen(app, widget) -> bool:
    """Whether a widget is drawn whole: not clipped by a scroll or the screen edge."""
    try:
        geometry = app.screen.find_widget(widget)
    except NoWidget:
        return False
    region = geometry.region
    return (
        region.height > 0
        and geometry.visible_region == region
        and app.screen.region.contains_region(region)
    )


def drive(size: tuple[int, int], steps: Callable[[Pilot], Awaitable[None]]) -> None:
    """Run the app headless at a terminal size and hand its pilot to steps."""
    async def main() -> None:
        app = TimeTrackerApp()
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await steps(pilot)

    asyncio.run(main())


async def type_text(pilot: Pilot, text: str) -> None:
    """Type into whatever has focus, one key at a time."""
    names = {" ": "space", "/": "slash", ":": "colon", "-": "minus", "[": "left_square_bracket",
             "]": "right_square_bracket"}
    await pilot.press(*(names.get(ch, ch) for ch in text))
