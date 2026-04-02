from __future__ import annotations

from datetime import date, datetime, timedelta


def split_session_by_day(
    start_ts: str, end_ts: str, duration_sec: float
) -> list[tuple[date, float]]:
    """Split a session's duration across day boundaries at local midnight.

    Returns list of (local_date, seconds) tuples. For same-day sessions,
    returns a single entry. For overnight sessions, splits at each midnight.
    Uses duration_sec from the DB so manual edits are respected.
    """
    start_local = datetime.fromisoformat(start_ts).astimezone()
    end_local = datetime.fromisoformat(end_ts).astimezone()

    start_date = start_local.date()
    end_date = end_local.date()

    # Fast path: same day (the common case)
    if start_date == end_date:
        return [(start_date, duration_sec)]

    # Multi-day: split at each local midnight
    result = []
    current = start_local
    remaining = duration_sec

    while current.date() < end_date:
        next_midnight = datetime.combine(
            current.date() + timedelta(days=1),
            datetime.min.time(),
        ).astimezone(current.tzinfo)

        day_secs = min((next_midnight - current).total_seconds(), remaining)
        if day_secs > 0:
            result.append((current.date(), day_secs))
        remaining -= day_secs
        current = next_midnight

    # Final day (from midnight to end)
    if remaining > 0:
        result.append((end_date, remaining))

    return result
