from __future__ import annotations

from datetime import datetime, timezone


def parse_hhmm(time_str: str, day: datetime) -> datetime | None:
    """Parse 'HH:MM' string on the given day (timezone-aware). Returns UTC."""
    try:
        t = datetime.strptime(time_str.strip(), "%H:%M").time()
        local_dt = datetime.combine(day.date(), t, tzinfo=day.tzinfo)
        return local_dt.astimezone(timezone.utc)
    except ValueError:
        return None
