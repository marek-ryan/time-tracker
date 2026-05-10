from __future__ import annotations

from datetime import date, datetime, timedelta, timezone


def split_at_midnights(
    start_dt: datetime, end_dt: datetime
) -> list[tuple[datetime, datetime]]:
    """Split a [start, end) UTC range at each local midnight.

    Returns UTC datetime pairs. Same-day ranges return a single pair unchanged.
    Pairs that would have zero duration are dropped.
    """
    start_local = start_dt.astimezone()
    end_local = end_dt.astimezone()

    if start_local.date() == end_local.date():
        return [(start_dt, end_dt)]

    pairs: list[tuple[datetime, datetime]] = []
    cur_local = start_local
    while cur_local.date() < end_local.date():
        next_midnight = datetime.combine(
            cur_local.date() + timedelta(days=1),
            datetime.min.time(),
            tzinfo=cur_local.tzinfo,
        )
        pairs.append(
            (cur_local.astimezone(timezone.utc), next_midnight.astimezone(timezone.utc))
        )
        cur_local = next_midnight

    if cur_local < end_local:
        pairs.append((cur_local.astimezone(timezone.utc), end_dt))

    return pairs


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
