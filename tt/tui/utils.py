from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


def parse_hhmm(time_str: str, day: datetime) -> datetime | None:
    """Parse 'HH:MM' string on the given day (timezone-aware). Returns UTC."""
    try:
        t = datetime.strptime(time_str.strip(), "%H:%M").time()
        local_dt = datetime.combine(day.date(), t, tzinfo=day.tzinfo)
        return local_dt.astimezone(timezone.utc)
    except ValueError:
        return None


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


def compute_duration_label(start_str: str, end_str: str) -> str:
    """Return a human-readable duration like '= 3h 30m', or an error hint."""
    from tt.display import fmt_duration
    try:
        s = datetime.strptime(start_str.strip(), "%H:%M")
        e = datetime.strptime(end_str.strip(), "%H:%M")
    except ValueError:
        return ""
    delta = (e.hour * 60 + e.minute) - (s.hour * 60 + s.minute)
    if delta <= 0:
        return "[red]end ≤ start[/red]"
    return f"[dim]= {fmt_duration(delta * 60)}[/dim]"


def day_of_week_label(date_str: str) -> str:
    """Return '→ Monday' for a YYYY-MM-DD string, or empty if invalid."""
    try:
        d = date.fromisoformat(date_str.strip())
        return f"[dim]→ {d.strftime('%A')}[/dim]"
    except ValueError:
        return ""
