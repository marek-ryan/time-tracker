from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone


def local_datetime(day: date, clock: time) -> datetime:
    """Aware local datetime for a wall-clock time on a given day.

    Combining naive and then calling astimezone() picks the UTC offset in
    force on that date, so DST days get the right one.
    """
    return datetime.combine(day, clock).astimezone()


def local_midnight(day: date) -> datetime:
    """Aware local datetime of the midnight that starts a day."""
    return local_datetime(day, time.min)


def local_time_exists(day: date, clock: time) -> bool:
    """False for wall-clock times skipped when the clocks spring forward."""
    naive = datetime.combine(day, clock)
    return naive.astimezone().replace(tzinfo=None) == naive


def local_time_ambiguous(day: date, clock: time) -> bool:
    """True for wall-clock times that happen twice when the clocks fall back.

    local_datetime() takes the first of the two, the summer one.
    """
    naive = datetime.combine(day, clock)
    return local_time_exists(day, clock) and (
        naive.astimezone().utcoffset() != naive.replace(fold=1).astimezone().utcoffset()
    )


def split_at_midnights(
    start_dt: datetime, end_dt: datetime
) -> list[tuple[datetime, datetime]]:
    """Split a [start, end) range at each local midnight.

    Returns UTC datetime pairs. Same-day ranges return a single pair.
    Pairs that would have zero duration are dropped.
    """
    start = start_dt.astimezone(timezone.utc)
    end = end_dt.astimezone(timezone.utc)
    day = start.astimezone().date()
    last_day = end.astimezone().date()

    pairs: list[tuple[datetime, datetime]] = []
    cur = start
    while day < last_day:
        day += timedelta(days=1)
        midnight = local_midnight(day).astimezone(timezone.utc)
        # A midnight that a DST jump skips can land on or before the cursor.
        if cur < midnight < end:
            pairs.append((cur, midnight))
            cur = midnight

    if cur < end or not pairs:
        pairs.append((cur, end))
    return pairs


def allot_duration(
    pieces: list[tuple[datetime, datetime]], total_sec: float
) -> list[float]:
    """Share a stored duration across pieces: each takes up to its own span,
    the last takes whatever is left, so the pieces always add up to total_sec."""
    remaining = total_sec
    shares: list[float] = []
    for i, (s, e) in enumerate(pieces):
        share = remaining if i == len(pieces) - 1 else min((e - s).total_seconds(), remaining)
        shares.append(share)
        remaining -= share
    return shares


def split_session_by_day(
    start_ts: str, end_ts: str, duration_sec: float
) -> list[tuple[date, float]]:
    """Split a session's duration across day boundaries at local midnight.

    Returns list of (local_date, seconds) tuples. For same-day sessions,
    returns a single entry. For overnight sessions, splits at each midnight.
    Uses duration_sec from the DB so manual edits are respected.
    """
    pieces = split_at_midnights(
        datetime.fromisoformat(start_ts), datetime.fromisoformat(end_ts)
    )
    shares = allot_duration(pieces, duration_sec)
    return [
        (s.astimezone().date(), secs)
        for (s, _), secs in zip(pieces, shares)
        if secs > 0 or len(pieces) == 1
    ]
