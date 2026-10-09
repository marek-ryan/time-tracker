"""Seeding, driving and screen-reading helpers for the TUI tests."""

from __future__ import annotations

import asyncio
import html
import re
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time, timedelta, timezone
from time import monotonic

from textual.css.query import NoMatches
from textual.errors import NoWidget
from textual.pilot import Pilot

from tt import db
from tt.config import assign_color, load_colors
from tt.tui.app import TimeTrackerApp

# Rich draws each cell 0.61 em wide at its 20px default font.
_CELL_PX = 12.2

PANEL_KEYS = {"1": "#timers-panel", "2": "#projects-panel", "3": "#report-panel", "4": "#log-panel"}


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


def has_focus(app, widget) -> bool:
    """Whether focus is on the widget or inside it."""
    return app.focused is not None and widget in app.focused.ancestors_with_self


def focused_id(app) -> str | None:
    return app.focused.id if app.focused else None


def drive(size: tuple[int, int], steps: Callable[[Pilot], Awaitable[None]]) -> None:
    """Run the app headless at a terminal size and hand its pilot to steps."""
    async def main() -> None:
        app = TimeTrackerApp()
        starting = _track_timers(app)
        async with app.run_test(size=size) as pilot:
            del app.set_timer
            # The app focuses the timers panel from a timer it sets on mount.
            # Firing after the first key, it took the focus back from the
            # panel that key had picked.
            await until(pilot, lambda: not starting, "the startup timers never fired")
            await steps(pilot)

    asyncio.run(main())


def _track_timers(app) -> set[object]:
    """Wrap app.set_timer; the set holds an entry for each callback still to run."""
    pending: set[object] = set()
    set_timer = app.set_timer

    def tracked(delay, callback=None, **kwargs):
        if callback is None:
            return set_timer(delay, **kwargs)
        token = object()
        pending.add(token)

        def fire():
            pending.discard(token)
            return callback()

        return set_timer(delay, fire, **kwargs)

    app.set_timer = tracked
    return pending


async def until(pilot: Pilot, check: Callable[[], object], message: str = "", timeout: float = 5.0) -> None:
    """
    Let the app run until check() holds, and fail after timeout seconds.

    One pause is not enough on a slow machine: the keys are in, but the
    app has yet to act on them. A query that matches nothing yet, as in
    a dialog still mounting, counts as not yet.
    """
    deadline = monotonic() + timeout
    while True:
        missing = None
        try:
            if check():
                return
        except NoMatches as error:
            missing = error
        if pilot.app.return_code is not None:
            # Crashed: leaving now lets run_test raise the app's own error.
            raise AssertionError(f"the app stopped while waiting: {message}") from missing
        if monotonic() > deadline:
            raise AssertionError(f"{message or 'still false'} after {timeout:g}s\n{screen_text(pilot.app)}") from missing
        await pilot.pause(0.02)


async def press(pilot: Pilot, *keys: str) -> None:
    """
    Press keys on the main screen. After a panel key (1 to 4), wait until
    that panel has focus: the app hands each key to whatever has focus as
    the key gets there, so one sent before the focus moved went to the
    panel being left.
    """
    for key in keys:
        await pilot.press(key)
        if key in PANEL_KEYS:
            panel = pilot.app.query_one(PANEL_KEYS[key])
            await until(pilot, lambda: has_focus(pilot.app, panel), f"{key} did not focus {PANEL_KEYS[key]}")


async def form_ready(pilot: Pilot) -> None:
    """Wait for a dialog to open on its project field, where each form starts."""
    await until(pilot, lambda: focused_id(pilot.app) == "project-input", "no dialog opened on its project field")


async def dialog_closed(pilot: Pilot) -> None:
    await until(pilot, lambda: len(pilot.app.screen_stack) == 1, "the dialog stayed open")


async def search_log(pilot: Pilot, text: str) -> None:
    """Open the log's / filter and type into it."""
    await press(pilot, "4", "slash")
    await until(pilot, lambda: focused_id(pilot.app) == "log-filter-input", "/ did not open the log filter")
    await type_text(pilot, text)


async def type_text(pilot: Pilot, text: str) -> None:
    """Type into whatever has focus, one key at a time."""
    names = {" ": "space", "/": "slash", ":": "colon", "-": "minus", "[": "left_square_bracket",
             "]": "right_square_bracket"}
    await pilot.press(*(names.get(ch, ch) for ch in text))
