import multiprocessing
from datetime import date, datetime, time, timedelta, timezone

import pytest

from tt import db
from tt.time_utils import local_datetime

UTC = timezone.utc
DAY = date(2026, 6, 10)


def at(clock: str, day: date = DAY) -> datetime:
    h, m = map(int, clock.split(":"))
    return local_datetime(day, time(h, m)).astimezone(UTC)


def add(project: str, start: str, end: str, note: str | None = None, day: date = DAY) -> int:
    return db.add_session(project, at(start, day), at(end, day), note=note)


def insert_active(project: str, started: datetime, note: str | None = None) -> int:
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO active (project, start_ts, note) VALUES (?, ?, ?)",
            (project, started.isoformat(), note),
        ).lastrowid


def count(table: str) -> int:
    with db.get_conn() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ── Stopping ───────────────────────────────────────────────────────────────────

def _stop_after(barrier, session_id: int) -> None:
    barrier.wait()
    db.stop_session(session_id)


def test_two_simultaneous_stops_save_the_session_once():
    ctx = multiprocessing.get_context("fork")
    for _ in range(10):
        with db.get_conn() as conn:
            conn.execute("DELETE FROM sessions")
        sid = insert_active("Race", datetime.now(UTC) - timedelta(minutes=10))
        barrier = ctx.Barrier(2)
        procs = [ctx.Process(target=_stop_after, args=(barrier, sid)) for _ in range(2)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(30)
            assert p.exitcode == 0
        assert count("sessions") == 1
        assert count("active") == 0


def test_stopping_a_stopped_session_returns_none():
    sid = insert_active("Blog", datetime.now(UTC) - timedelta(minutes=5))
    assert db.stop_session(sid)[4] is True
    assert db.stop_session(sid) is None
    assert count("sessions") == 1


def test_pause_then_cancel_claim_the_row_too():
    sid = insert_active("Blog", datetime.now(UTC) - timedelta(minutes=5))
    assert db.pause_session(sid)[4] is True
    assert db.pause_session(sid) is None
    assert db.cancel_session(sid) is None
    other = insert_active("Thesis", datetime.now(UTC))
    assert db.cancel_session(other) == "Thesis"
    assert count("active") == 0


# ── Log window and row numbers ─────────────────────────────────────────────────

@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Pacific/Pago_Pago"])
def test_log_window_starts_at_local_midnight(local_tz, zone):
    local_tz(zone)
    today = date.today()
    db.add_session("Today", at("00:30", today), at("01:00", today))
    yesterday = today - timedelta(days=1)
    db.add_session("Yesterday", at("23:00", yesterday), at("23:30", yesterday))
    assert [r["project"] for r in db.get_sessions(1)] == ["Today"]
    assert [r["project"] for r in db.get_sessions(2)] == ["Today", "Yesterday"]


def test_row_numbers_match_the_log_order_even_on_ties():
    first = add("A", "09:00", "10:00")
    tie = add("B", "09:00", "09:30")
    newest = add("C", "11:00", "12:00")
    for sid in (first, tie, newest):
        row_num = db.get_row_number(sid)
        assert db.get_session_by_row(row_num)["id"] == sid
    assert db.get_row_number(newest) == 1
    assert db.get_session_by_row(0) is None
    assert db.get_session_by_row(-1) is None


# ── Merge ──────────────────────────────────────────────────────────────────────

def test_merge_takes_every_session_and_joins_notes():
    a = add("Blog", "09:00", "10:00", note="draft")
    b = add("Blog", "10:00", "11:00", note="")
    c = add("Blog", "11:00", "12:00", note="edit")
    d = add("Blog", "12:00", "12:30", note="edit")
    merged = db.merge_sessions([a, b, c, d])
    assert merged["note"] == "draft / edit"
    assert merged["duration_sec"] == 3.5 * 3600
    rows = db.get_sessions(10_000)
    assert len(rows) == 1
    assert rows[0]["note"] == "draft / edit"
    assert rows[0]["start_ts"] == at("09:00").isoformat()
    assert rows[0]["end_ts"] == at("12:30").isoformat()


def test_merge_keeps_the_later_note_when_the_earlier_has_none():
    a = add("Blog", "09:00", "10:00")
    b = add("Blog", "10:15", "11:00", note="kept")
    assert db.merge_sessions([a, b])["note"] == "kept"


def test_sum_merge_adds_durations():
    a = add("Blog", "09:00", "10:00")
    b = add("Blog", "14:00", "14:30")
    merged = db.merge_sessions([a, b], sum_durations=True)
    assert merged["duration_sec"] == 1.5 * 3600
    assert merged["end_ts"] == at("10:30").isoformat()


def test_merge_refuses_sessions_on_different_days():
    a = add("Blog", "09:00", "10:00")
    b = add("Blog", "09:00", "10:00", day=DAY + timedelta(days=1))
    with pytest.raises(ValueError, match="different days"):
        db.merge_sessions([a, b])
    assert count("sessions") == 2


def test_span_merge_refuses_to_swallow_another_session():
    a = add("Blog", "09:00", "10:00")
    add("Thesis", "10:15", "10:45")
    b = add("Blog", "11:00", "12:00")
    with pytest.raises(ValueError, match="Thesis"):
        db.merge_sessions([a, b])
    assert count("sessions") == 3


def test_sum_merge_refuses_to_run_past_midnight():
    # Only overlapping sessions can add up to more than the rest of the day.
    a = add("Blog", "20:00", "23:00")
    b = add("Blog", "20:30", "23:30")
    with pytest.raises(ValueError, match="midnight"):
        db.merge_sessions([a, b], sum_durations=True)
    assert count("sessions") == 2


def test_merge_needs_two_sessions():
    a = add("Blog", "09:00", "10:00")
    with pytest.raises(ValueError):
        db.merge_sessions([a, a])
    with pytest.raises(ValueError):
        db.merge_sessions([a, 9999])


def test_preview_merge_writes_nothing():
    a = add("Blog", "09:00", "10:00", note="x")
    b = add("Blog", "10:00", "11:00", note="y")
    plan = db.preview_merge([a, b])
    assert (plan["note"], plan["duration_sec"]) == ("x / y", 7200)
    assert count("sessions") == 2


# ── Resume ─────────────────────────────────────────────────────────────────────

def test_only_the_latest_session_can_be_resumed():
    old = add("Blog", "09:00", "10:00")
    latest = add("Thesis", "11:00", "12:00")
    with pytest.raises(ValueError, match="most recent"):
        db.activate_session(old)
    project, start, active_id = db.activate_session(latest)
    assert project == "Thesis"
    assert start == at("11:00")
    assert db.get_active_by_id(active_id)["start_ts"] == at("11:00").isoformat()
    assert db.get_session_by_id(latest) is None


def test_resume_never_makes_a_second_timer_for_a_project():
    sid = add("Blog", "09:00", "10:00")
    insert_active("Blog", datetime.now(UTC))
    assert db.resume_blocker(sid) == "Blog already has a running timer."
    with pytest.raises(ValueError, match="already has a running timer"):
        db.activate_session(sid)
    assert db.get_session_by_id(sid) is not None
    assert count("active") == 1


def test_resume_paused_session_twice_starts_one_timer():
    sid = insert_active("Blog", datetime.now(UTC) - timedelta(minutes=5), note="n")
    db.pause_session(sid)
    paused = db.get_session_by_row(1)
    assert paused["paused"] == 1
    project, _, _ = db.resume_paused_session(paused["id"])
    assert project == "Blog"
    with pytest.raises(ValueError, match="already has a running timer"):
        db.resume_paused_session(paused["id"])
    assert count("active") == 1
    assert db.get_session_by_id(paused["id"])["paused"] == 0


def test_span_merge_refuses_to_swallow_a_running_timer():
    # B has been running since 09:15, between the two A sessions; the span
    # would count 09:15 to 11:00 for both once B stops.
    add("A", "08:00", "09:00")
    add("A", "10:00", "11:00")
    insert_active("B", at("09:15"))
    ids = [r["id"] for r in db.get_sessions(100_000)]
    with pytest.raises(ValueError, match="running B timer"):
        db.merge_sessions(ids)
    assert count("sessions") == 2
    assert db.preview_merge(ids, sum_durations=True)["duration_sec"] == 7200


def test_a_timer_that_starts_after_the_span_does_not_block_a_merge():
    add("A", "08:00", "09:00")
    add("A", "10:00", "11:00")
    insert_active("B", at("11:00"))
    assert db.merge_sessions([r["id"] for r in db.get_sessions(100_000)])["duration_sec"] == 3 * 3600


# ── One timer per project ──────────────────────────────────────────────────────

def test_start_refuses_a_second_timer_for_a_project():
    # Both used to run and both were saved, so the time counted twice.
    db.start_session("Blog")
    with pytest.raises(ValueError, match="Blog already has a running timer"):
        db.start_session("Blog")
    db.start_session("Thesis")
    assert count("active") == 2


def test_rename_refuses_to_join_two_running_timers():
    db.start_session("Old")
    db.start_session("Target")
    with pytest.raises(ValueError, match="both have a running timer"):
        db.rename_project("Old", "Target")
    assert sorted(a["project"] for a in db.get_all_active()) == ["Old", "Target"]


def test_rename_into_a_project_without_a_timer_takes_the_timer_along():
    db.start_session("Old")
    add("Target", "09:00", "10:00")
    assert db.rename_project("Old", "Target") == {"sessions": 0, "active": 1}


def test_a_timer_cant_be_moved_onto_a_running_project():
    db.start_session("Blog")
    sid, started = db.start_session("Thesis")
    with pytest.raises(ValueError, match="Blog already has a running timer"):
        db.update_active_session(sid, started, "n", project="Blog")
    db.update_active_session(sid, started, "n", project="Thesis")
    assert db.get_active_by_id(sid)["note"] == "n"


def test_canceling_a_resumed_session_puts_it_back_as_it_was():
    sid = db.add_session("Client", at("08:00"), at("11:00"), "billable")
    # A hand-edited duration and a paused flag must come back too.
    with db.get_conn() as conn:
        conn.execute("UPDATE sessions SET duration_sec = 9000, paused = 1 WHERE id = ?", (sid,))
    before = dict(db.get_session_by_id(sid))
    _, _, active_id = db.activate_session(sid)
    assert db.get_sessions(100_000) == []
    assert db.cancel_session(active_id) == "Client"
    assert db.get_all_active() == []
    (after,) = db.get_sessions(100_000)
    assert {k: after[k] for k in before if k != "id"} == {k: v for k, v in before.items() if k != "id"}


def test_a_running_timer_does_not_overlap_the_future():
    # Every timer counted as covering all time to come, so adding
    # tomorrow's session warned about it.
    sid, now = db.start_session("Running")
    later = now + timedelta(days=1)
    assert db.find_overlaps(later, later + timedelta(hours=1)) == ([], [])
    _, timers = db.find_overlaps(now - timedelta(hours=1), now + timedelta(hours=1))
    assert [t["id"] for t in timers] == [sid]


# ── Other ──────────────────────────────────────────────────────────────────────

def test_more_days_than_the_calendar_holds_lists_everything():
    add("Blog", "09:00", "10:00", day=date(1990, 1, 1))
    for days in (1_000_000, 10**20):
        assert [r["project"] for r in db.get_sessions(days)] == ["Blog"]


def test_a_huge_row_number_finds_nothing():
    add("Blog", "09:00", "10:00")
    assert db.get_session_by_row(10**20) is None

def test_project_exists_counts_running_timers():
    insert_active("Only running", datetime.now(UTC))
    assert db.project_exists("Only running")
    assert not db.project_exists("Nope")


def test_update_session_can_change_the_project():
    sid = add("Blog", "09:00", "10:00", note="keep")
    assert db.update_session(sid, at("09:30"), at("10:30"), project="Thesis") == sid
    row = db.get_session_by_id(sid)
    assert (row["project"], row["note"], row["duration_sec"]) == ("Thesis", "keep", 3600)


def test_stored_timestamps_are_utc_whatever_comes_in():
    sid = db.add_session("Blog", local_datetime(DAY, time(9)), local_datetime(DAY, time(10)))
    row = db.get_session_by_id(sid)
    assert row["start_ts"].endswith("+00:00") and row["end_ts"].endswith("+00:00")
