import signal
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone

import pytest

from tt.time_utils import (
    allot_duration,
    local_datetime,
    local_midnight,
    local_time_exists,
    split_at_midnights,
    split_session_by_day,
)

UTC = timezone.utc
# Europe/London in 2026: forward 29 Mar 01:00 GMT, back 25 Oct 02:00 BST.
SPRING = date(2026, 3, 29)
FALL = date(2026, 10, 25)


@contextmanager
def deadline(seconds: float) -> Iterator[None]:
    """Fail instead of hanging when the code under test never returns."""
    def expire(signum: int, frame: object) -> None:
        raise TimeoutError(f"still running after {seconds}s")

    previous = signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


@pytest.fixture(autouse=True)
def london(local_tz) -> None:
    local_tz("Europe/London")


def hours(pairs: list[tuple[datetime, datetime]]) -> list[float]:
    return [(e - s).total_seconds() / 3600 for s, e in pairs]


def test_local_datetime_uses_the_offset_of_that_moment():
    assert local_datetime(SPRING, time(0, 30)).utcoffset() == timedelta(0)
    assert local_datetime(SPRING, time(12, 0)).utcoffset() == timedelta(hours=1)
    assert local_datetime(FALL, time(12, 0)).utcoffset() == timedelta(0)


def test_local_midnight_on_both_sides_of_a_change():
    assert local_midnight(FALL).astimezone(UTC) == datetime(2026, 10, 24, 23, tzinfo=UTC)
    assert local_midnight(FALL + timedelta(days=1)).astimezone(UTC) == datetime(2026, 10, 26, tzinfo=UTC)


def test_local_time_exists_rejects_the_skipped_hour():
    assert not local_time_exists(SPRING, time(1, 30))
    assert local_time_exists(SPRING, time(2, 30))
    assert local_time_exists(FALL, time(1, 30))


def test_spring_forward_split_keeps_the_real_length():
    # 00:30 GMT Sunday to 00:30 BST Monday is 23 hours, cut at Monday's midnight.
    start = datetime(2026, 3, 29, 0, 30, tzinfo=UTC)
    end = datetime(2026, 3, 29, 23, 30, tzinfo=UTC)
    pairs = split_at_midnights(start, end)
    assert pairs == [
        (start, datetime(2026, 3, 29, 23, 0, tzinfo=UTC)),
        (datetime(2026, 3, 29, 23, 0, tzinfo=UTC), end),
    ]
    assert sum(hours(pairs)) == 23


def test_fall_back_split_cuts_at_the_gmt_midnight():
    # Sunday 25 Oct has 25 hours; Monday's midnight is 00:00 UTC, not 23:00.
    start = datetime(2026, 10, 24, 23, 30, tzinfo=UTC)
    end = datetime(2026, 10, 26, 0, 30, tzinfo=UTC)
    pairs = split_at_midnights(start, end)
    assert [s.astimezone().date() for s, _ in pairs] == [FALL, FALL + timedelta(days=1)]
    assert pairs[0][1] == datetime(2026, 10, 26, 0, 0, tzinfo=UTC)
    assert hours(pairs) == [24.5, 0.5]


def test_split_returns_utc_and_ends_on_midnight_without_an_empty_piece():
    start = local_datetime(date(2026, 6, 1), time(22, 0))
    end = local_midnight(date(2026, 6, 2))
    pairs = split_at_midnights(start, end)
    assert pairs == [(start, end)]
    assert all(p.tzinfo == UTC for pair in pairs for p in pair)


def test_split_session_by_day_terminates_across_spring_forward():
    # The row split_at_midnights used to store for a Sunday-to-Monday span.
    with deadline(5):
        days = split_session_by_day("2026-03-29T00:00:00+00:00", "2026-03-30T00:00:00+00:00", 86400.0)
    assert days == [(SPRING, 23 * 3600.0), (SPRING + timedelta(days=1), 3600.0)]


def test_split_session_by_day_handles_a_week_over_the_change():
    with deadline(5):
        days = split_session_by_day("2026-03-25T12:00:00+00:00", "2026-04-02T12:00:00+00:00", 8 * 86400.0)
    assert [d for d, _ in days] == [date(2026, 3, 25) + timedelta(days=i) for i in range(9)]
    assert sum(s for _, s in days) == 8 * 86400.0
    assert dict(days)[SPRING] == 23 * 3600.0


def test_split_session_by_day_respects_a_stored_duration():
    days = split_session_by_day("2026-06-01T21:00:00+00:00", "2026-06-02T01:00:00+00:00", 3 * 3600.0)
    # 22:00 BST to midnight is 2h; the rest of the stored 3h lands on the next day.
    assert days == [(date(2026, 6, 1), 2 * 3600.0), (date(2026, 6, 2), 3600.0)]


def test_allot_duration_always_adds_up():
    pairs = split_at_midnights(
        datetime(2026, 6, 1, 20, tzinfo=UTC), datetime(2026, 6, 3, 2, tzinfo=UTC)
    )
    for total in (0.0, 3600.0, 30 * 3600.0, 40 * 3600.0):
        assert sum(allot_duration(pairs, total)) == total
