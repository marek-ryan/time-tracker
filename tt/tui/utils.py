from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone

from rich.cells import cell_len, set_cell_size
from textual.app import App
from textual.widget import Widget

from tt.config import ConfigError

_ANY_SPACE = re.compile(r"\s")
# Control characters Rich and Textual pass through to the terminal, which
# then acts on them: an ESC in a note recolored the screen or moved the
# cursor. Tab and newline are left to the caller.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def parse_clock(time_str: str) -> time | None:
    """Parse an 'HH:MM' string, or None if it isn't one."""
    try:
        return datetime.strptime(time_str.strip(), "%H:%M").time()
    except ValueError:
        return None


def local_to_utc(day: date, clock: time) -> datetime | None:
    """
    The UTC instant of a wall-clock time on a local day.

    Combined naive and only then localized, so the time gets the offset
    in force at that moment. Borrowing the offset of the day's midnight
    put every time on a clock-change day an hour out, and each save
    moved it another hour. None for a time the clocks skip.
    """
    naive = datetime.combine(day, clock)
    local = naive.astimezone()
    if local.replace(tzinfo=None) != naive:
        return None
    return local.astimezone(timezone.utc)


class SkippedTime(ValueError):
    """A wall-clock time that never happens because the clocks jump it."""


def _parse_field(time_str: str, day: date, label: str) -> datetime:
    clock = parse_clock(time_str)
    if clock is None:
        raise ValueError(f"Invalid {label} time, use HH:MM")
    instant = local_to_utc(day, clock)
    if instant is None:
        raise SkippedTime(f"{clock:%H:%M} does not exist on {day}, the clocks skip it")
    return instant


def parse_start(day: date, start_str: str) -> datetime:
    """UTC start for an HH:MM field. ValueError carries the message to show."""
    return _parse_field(start_str, day, "start")


def parse_end(day: date, end_str: str) -> datetime:
    """
    UTC end for an HH:MM field on a local day.

    An end of 00:00 is the midnight that closes the day: sessions are
    stored split at midnight, so the evening half of an overnight one
    ends there, and reading it as the morning made it impossible to
    save. Any other end before the start is still an error, since
    taking it as the next day would turn a typo into a day's work.
    """
    end_day = day + timedelta(days=1) if parse_clock(end_str) == time(0, 0) else day
    return _parse_field(end_str, end_day, "end")


def check_span(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """The span as given, or ValueError when it doesn't end after it starts."""
    if end <= start:
        raise ValueError("End must be after start")
    return start, end


def parse_span(day: date, start_str: str, end_str: str) -> tuple[datetime, datetime]:
    """UTC start and end for HH:MM fields on a local day; see parse_end."""
    return check_span(parse_start(day, start_str), parse_end(day, end_str))


def adjust_time(time_str: str, delta_minutes: int) -> str | None:
    """Adjust an HH:MM string by delta_minutes. Clamps to 00:00–23:59."""
    try:
        t = datetime.strptime(time_str.strip(), "%H:%M")
        total_minutes = t.hour * 60 + t.minute + delta_minutes
        total_minutes = max(0, min(total_minutes, 23 * 60 + 59))
        h, m = divmod(total_minutes, 60)
        return f"{h:02d}:{m:02d}"
    except ValueError:
        return None


def adjust_date(date_str: str, delta_days: int) -> str | None:
    """Adjust a YYYY-MM-DD string by delta_days."""
    try:
        d = date.fromisoformat(date_str.strip())
        d += timedelta(days=delta_days)
        return d.isoformat()
    except ValueError:
        return None


def compute_duration_label(
    date_str: str,
    start_str: str,
    end_str: str,
    span: Callable[[date, str, str], tuple[datetime, datetime]] = parse_span,
) -> str:
    """Return a duration like '= 3h 30m', an error hint, or nothing yet.
    span turns the fields into instants, the way the dialog will save them."""
    from tt.display import fmt_duration
    try:
        day = date.fromisoformat(date_str.strip())
    except ValueError:
        return ""
    if parse_clock(start_str) is None or parse_clock(end_str) is None:
        return ""
    try:
        start, end = span(day, start_str.strip(), end_str.strip())
    except SkippedTime:
        return "[red]no such time[/red]"
    except ValueError:
        return "[red]end ≤ start[/red]"
    return f"[dim]= {fmt_duration((end - start).total_seconds())}[/dim]"


def day_of_week_label(date_str: str) -> str:
    """Return '→ Monday' for a YYYY-MM-DD string, or empty if invalid."""
    try:
        d = date.fromisoformat(date_str.strip())
        return f"[dim]→ {d.strftime('%A')}[/dim]"
    except ValueError:
        return ""


def printable(text: str) -> str:
    """User text with control characters shown as � instead of sent to the terminal."""
    return _CONTROL.sub("\ufffd", text.replace("\r\n", "\n"))


def clip(text: str, width: int | None = None) -> str:
    """
    User text on one line, cut to width cells with … where it was cut.

    Line breaks become spaces: the line-per-item panels find an item by
    its line number, which a note with a newline in it would throw off.
    Other control characters become �, as in printable().
    """
    text = printable(_ANY_SPACE.sub(" ", text))
    if width is None or cell_len(text) <= width:
        return text
    return set_cell_size(text, width - 1).rstrip() + "…" if width > 0 else ""


def save_colors_or_warn(app: App, change: Callable[..., object], *args: object) -> None:
    """Run a color change. Colors are cosmetic, so a failed save is a
    warning and never stops the session change that came with it."""
    try:
        change(*args)
    except ConfigError as exc:
        app.notify(f"{exc} Colors were not saved.", severity="warning", timeout=5, markup=False)


def keep_line_visible(widget: Widget, line: int) -> None:
    """Scroll a line-per-item panel just far enough to show the given line."""
    height = widget.scrollable_content_region.height
    if height <= 0:
        return
    if line < widget.scroll_y:
        widget.scroll_to(y=line, animate=False)
    elif line >= widget.scroll_y + height:
        widget.scroll_to(y=line - height + 1, animate=False)
