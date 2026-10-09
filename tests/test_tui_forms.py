"""The start, add, edit and edit timer dialogs."""

from datetime import date, datetime, timedelta, timezone

import pytest
from textual.widgets import Input

from tt import db
from tt.tui.modals.edit import EditSessionModal
from tt.tui.modals.edit_active import EditActiveModal
from tui_helpers import (
    active,
    add,
    dialog_closed,
    drive,
    focused_id,
    form_ready,
    local,
    on_screen,
    press,
    screen_text,
    sessions,
    start_timer,
    type_text,
    until,
    widget_text,
)

PROJECTS = ["alpha", "beta", "gamma", "delta", "eps", "zeta", "eta"]


def seed_projects() -> None:
    for i, p in enumerate(PROJECTS):
        add(p, -1, f"{9 + i:02d}:00", f"{9 + i:02d}:30", "n")
    start_timer("alpha", 3, "running")


async def fill(pilot, **fields: str) -> None:
    """Set dialog inputs by id, the way typing would."""
    for field, value in fields.items():
        pilot.app.screen.query_one(f"#{field}-input", Input).value = value
    await pilot.pause()


# ── Picking a project with the arrows ─────────────────────────────────────

@pytest.mark.parametrize("keys", [["s"], ["a"], ["4", "e"], ["1", "e"], ["2", "j", "s"]])
def test_the_arrows_walk_the_whole_project_list(keys):
    # Writing the pick into the input used to filter the list down to the
    # pick alone, so the second press had nowhere to go. The dialogs that
    # open with a name filled in showed only that name to begin with.
    seed_projects()
    listed = db.get_projects()

    async def steps(pilot):
        await press(pilot, *keys)
        await form_ready(pilot)
        field = pilot.app.screen.query_one("#project-input", Input)
        for expected in listed[:3]:
            await pilot.press("down")
            await until(pilot, lambda: field.value == expected, f"down did not pick {expected}")
        await pilot.press("up")
        await until(pilot, lambda: field.value == listed[1], f"up did not pick {listed[1]}")

    drive((120, 40), steps)


# ── The half of an overnight session that ends at midnight ───────────────

def test_the_evening_half_of_an_overnight_session_can_be_edited():
    db.add_session("night", local(-1, 22, 30), local(0, 1, 0), "overnight")
    evening = next(s for s in sessions() if s["project"] == "night")
    assert datetime.fromisoformat(evening["end_ts"]) == local(0, 0, 0)

    async def steps(pilot):
        pilot.app.push_screen(EditSessionModal(evening))
        await form_ready(pilot)
        await fill(pilot, note="overnight, edited")
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    saved = db.get_session_by_id(evening["id"])
    assert saved["note"] == "overnight, edited"
    assert (saved["start_ts"], saved["end_ts"]) == (evening["start_ts"], evening["end_ts"])


def test_an_end_of_midnight_closes_the_day():
    day = date.today() - timedelta(days=1)

    async def steps(pilot):
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="late", date=day.isoformat(), start="22:00", end="00:00")
        await until(pilot, lambda: "= 2h 00m" in screen_text(pilot.app))
        await pilot.press("tab", "tab", "tab", "tab")
        await until(pilot, lambda: focused_id(pilot.app) == "note-input", "four tabs did not reach the note")
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    (row,) = [s for s in sessions() if s["project"] == "late"]
    assert datetime.fromisoformat(row["end_ts"]) == local(0, 0, 0)
    assert row["duration_sec"] == 7200


# ── Daylight saving ───────────────────────────────────────────────────────

def test_add_on_the_autumn_clock_change_stores_the_typed_time(local_tz):
    local_tz("Europe/London")
    # Every time on 2026-10-25 used to get midnight's summer offset, an
    # hour out from the winter clock the rest of that day runs on.
    async def steps(pilot):
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="dst", date="2026-10-25", start="00:30", end="03:00")
        # 01:00 to 02:00 happens twice that night.
        await until(pilot, lambda: "= 3h 30m" in screen_text(pilot.app))
        await fill(pilot, start="09:00", end="17:00")
        pilot.app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    (row,) = [s for s in sessions() if s["project"] == "dst"]
    assert datetime.fromisoformat(row["start_ts"]) == datetime(2026, 10, 25, 9, tzinfo=timezone.utc)
    assert datetime.fromisoformat(row["end_ts"]) == datetime(2026, 10, 25, 17, tzinfo=timezone.utc)


def test_edit_on_the_autumn_clock_change_keeps_the_typed_time(local_tz):
    local_tz("Europe/London")
    start = datetime(2026, 10, 25, 9, tzinfo=timezone.utc)
    sid = db.add_session("dst", start, start + timedelta(hours=8), None)

    async def steps(pilot):
        for typed in ("10:00", "11:00"):
            pilot.app.push_screen(EditSessionModal(db.get_session_by_id(sid)))
            await form_ready(pilot)
            await fill(pilot, start=typed)
            await pilot.press("enter")
            await dialog_closed(pilot)
            row = db.get_session_by_id(sid)
            assert datetime.fromisoformat(row["start_ts"]).astimezone().strftime("%H:%M") == typed

    drive((120, 40), steps)


def test_a_time_the_clocks_skip_is_refused(local_tz):
    local_tz("Europe/London")
    # 01:30 on 2026-03-29 never happens in the UK: clocks go from 01:00 to 02:00.
    async def steps(pilot):
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="dst", date="2026-03-29", start="01:30", end="03:00")
        pilot.app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        await until(pilot, lambda: "does not exist" in screen_text(pilot.app))

    drive((120, 40), steps)
    assert not sessions()


# ── Everything fits, or scrolls into view ─────────────────────────────────

DIALOGS = [(["a"], "Add"), (["4", "e"], "Edit"), (["1", "e"], "Edit timer"), (["s"], "Start")]


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
@pytest.mark.parametrize("keys, name", DIALOGS)
def test_every_field_and_the_error_line_can_be_seen(size, keys, name):
    # At 80x24 the lower fields, the error line and the key hint were cut
    # off, so a failed save looked like nothing had happened.
    seed_projects()

    async def steps(pilot):
        app = pilot.app
        await press(pilot, *keys)
        await form_ready(pilot)
        hint = app.screen.query_one("#modal-hint")
        await until(pilot, lambda: on_screen(app, hint), f"{name} at {size}: #modal-hint is cut off")
        for field in app.screen.query(Input):
            await until(
                pilot, lambda: app.focused is field and on_screen(app, field),
                f"{name} at {size}: #{field.id} is out of view",
            )
            await pilot.press("tab")

    drive(size, steps)


@pytest.mark.parametrize("keys, name", [(["4", "e"], "Edit"), (["1", "e"], "Edit timer")])
def test_the_edit_dialogs_open_with_every_field_in_view(keys, name):
    # At 80x24 the project list took the room, and the date was cut in
    # half with the times and the note out of sight below it.
    seed_projects()

    async def steps(pilot):
        app = pilot.app
        await press(pilot, *keys)
        await form_ready(pilot)
        for widget in app.screen.query("Input, #modal-hint"):
            await until(pilot, lambda: on_screen(app, widget), f"{name}: #{widget.id} is out of view")
        # The list comes back as soon as the project is changed.
        await pilot.press("down")
        projects = app.screen.query_one("#project-list")
        await until(pilot, lambda: on_screen(app, projects), "the project list did not come back")

    drive((80, 24), steps)


@pytest.mark.parametrize("size", [(80, 24), (160, 45)])
def test_a_long_error_wraps_instead_of_being_cut(local_tz, size):
    # The error line was one row of a 56-wide dialog, so a long message
    # stopped mid-word: "01:30 does not exist on 2026-03-29, the clocks ski".
    local_tz("Europe/London")

    async def steps(pilot):
        app = pilot.app
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="x", date="2026-03-29", start="01:30", end="03:00")
        app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        label = app.screen.query_one("#error-label")
        await until(
            pilot, lambda: on_screen(app, label)
            and "01:30 does not exist on 2026-03-29, the clocks skip it" in widget_text(app, label),
        )

    drive(size, steps)


def test_the_overlap_prompt_always_says_how_to_save():
    # With two or more overlaps the prompt ran past the line and
    # "Enter again to save." never showed.
    long = "client-acme-website-redesign-phase-two"
    for i in range(4):
        add(long, -1, f"{9 + i:02d}:00", f"{9 + i:02d}:30")
    day = (date.today() - timedelta(days=1)).isoformat()

    async def steps(pilot):
        app = pilot.app
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="beta", date=day, start="08:00", end="14:00")
        app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        label = app.screen.query_one("#error-label")
        await until(pilot, lambda: "09:00–09:30 and 3 more. Enter again to save." in widget_text(app, label))

    drive((80, 24), steps)


@pytest.mark.parametrize("keys, name", DIALOGS)
def test_at_120x40_nothing_needs_scrolling(keys, name):
    seed_projects()

    async def steps(pilot):
        app = pilot.app
        await press(pilot, *keys)
        await form_ready(pilot)
        for widget in app.screen.query("Input, #modal-hint"):
            await until(pilot, lambda: on_screen(app, widget), f"{name}: #{widget.id} is cut off")

    drive((120, 40), steps)


def test_a_failed_save_shows_its_error_on_a_small_screen():
    seed_projects()

    async def steps(pilot):
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="x", start="9")
        pilot.app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        await until(pilot, lambda: "Invalid start time" in screen_text(pilot.app))

    drive((80, 24), steps)
    assert not [s for s in sessions() if s["project"] == "x"]


# ── Rows whose end reads earlier than their start ─────────────────────────

async def append_to_note(pilot, text: str) -> None:
    """Type at the end of the note and save with Enter."""
    note = pilot.app.screen.query_one("#note-input", Input)
    note.focus()
    # Focus selects the whole note, and a key that got there before End
    # typed over it.
    await until(pilot, lambda: pilot.app.focused is note and note.selection == (0, len(note.value)))
    await pilot.press("end")
    await until(pilot, lambda: note.selection.is_empty and note.cursor_at_end, "End did not reach the end of the note")
    await type_text(pilot, text)
    await pilot.press("enter")
    await dialog_closed(pilot)


def _note_only_edit(row_id: int) -> None:
    async def steps(pilot):
        pilot.app.push_screen(EditSessionModal(db.get_session_by_id(row_id)))
        await form_ready(pilot)
        await append_to_note(pilot, " home")

    drive((120, 40), steps)


def insert_row(start: datetime, end: datetime, note: str) -> int:
    """A row stored as is, without the split at midnight."""
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO sessions (project, start_ts, end_ts, duration_sec, note) VALUES (?, ?, ?, ?, ?)",
            ("travel", start.isoformat(), end.isoformat(), (end - start).total_seconds(), note),
        ).lastrowid


def test_a_note_change_saves_on_a_row_that_ends_on_a_later_day():
    # The unchanged HH:MM fields were parsed again, 22:00 to 02:00 read as
    # an end before the start, and even a new note was refused. Saved, the
    # row is split at midnight like every other.
    sid = insert_row(local(-2, 22, 0), local(-1, 2, 0), "flight")
    _note_only_edit(sid)
    rows = sessions()
    assert [r["note"] for r in rows] == ["flight home", "flight home"]
    assert (rows[0]["start_ts"], rows[-1]["end_ts"]) == (local(-2, 22, 0).isoformat(), local(-1, 2, 0).isoformat())


def test_a_note_change_saves_in_the_hour_the_clocks_repeat(local_tz):
    # 01:50 BST to 01:10 GMT is twenty minutes, but its end reads earlier.
    local_tz("Europe/London")
    utc = timezone.utc
    sid = insert_row(datetime(2026, 10, 25, 0, 50, tzinfo=utc), datetime(2026, 10, 25, 1, 10, tzinfo=utc), "flight")
    _note_only_edit(sid)
    after = db.get_session_by_id(sid)
    assert after["note"] == "flight home"
    assert after["duration_sec"] == 1200


# ── Seconds the fields don't show ─────────────────────────────────────────

def test_editing_only_the_note_keeps_the_seconds():
    sid = db.add_session("theta", local(-1, 8, 0, 37), local(-1, 9, 16, 12), "orig")
    before = db.get_session_by_id(sid)

    async def steps(pilot):
        pilot.app.push_screen(EditSessionModal(before))
        await form_ready(pilot)
        await append_to_note(pilot, " more")

    drive((120, 40), steps)
    after = db.get_session_by_id(sid)
    assert after["note"] == "orig more"
    assert (after["start_ts"], after["end_ts"], after["duration_sec"]) == (
        before["start_ts"], before["end_ts"], before["duration_sec"])


def test_editing_only_a_timers_note_keeps_its_seconds():
    start_timer("theta", 3.5, "orig")
    (before,) = active()

    async def steps(pilot):
        pilot.app.push_screen(EditActiveModal(before))
        await form_ready(pilot)
        await fill(pilot, note="changed")
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    (after,) = active()
    assert after["note"] == "changed"
    assert after["start_ts"] == before["start_ts"]


# ── The duration beside the times ─────────────────────────────────────────

def test_the_edit_preview_shows_the_stored_length():
    # Worked out from HH:MM it said 2h 41m for a session the log shows,
    # and an untouched save keeps, as 2h 40m. With only the end changed,
    # the start keeps its seconds, in the preview as in the save.
    sid = db.add_session("theta", local(-1, 9, 2, 50), local(-1, 11, 43, 10), None)

    async def steps(pilot):
        pilot.app.push_screen(EditSessionModal(db.get_session_by_id(sid)))
        await form_ready(pilot)
        await until(pilot, lambda: "= 2h 40m" in screen_text(pilot.app))
        await fill(pilot, end="11:50")
        await until(pilot, lambda: "= 2h 47m" in screen_text(pilot.app))

    drive((120, 40), steps)


def test_the_preview_has_room_for_its_messages_on_a_small_screen(local_tz):
    # "end ≤ start" came out as "end ≤ star" beside the fields' scrollbar.
    local_tz("Europe/London")

    async def steps(pilot):
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="x", date="2026-06-10", start="10:00", end="09:00")
        pilot.app.screen.query_one("#end-input", Input).focus()
        await until(pilot, lambda: "end ≤ start" in screen_text(pilot.app))
        await fill(pilot, date="2026-03-29", start="01:30", end="03:00")
        await until(pilot, lambda: "no such time" in screen_text(pilot.app) and "09:00" not in screen_text(pilot.app))

    drive((80, 24), steps)


# ── Overlaps ──────────────────────────────────────────────────────────────

def test_add_warns_about_an_overlap_and_saves_on_a_second_enter():
    # `tt add` warned, the dialog saved the overlap without a word.
    add("alpha", -1, "09:00", "10:00")
    day = (date.today() - timedelta(days=1)).isoformat()

    async def steps(pilot):
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="beta", date=day, start="09:30", end="10:30")
        pilot.app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        await until(pilot, lambda: "Overlaps alpha 09:00–10:00. Enter again to save." in screen_text(pilot.app))
        assert not [s for s in sessions() if s["project"] == "beta"]
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    assert [s["project"] for s in sessions()] == ["alpha", "beta"]


def test_add_warns_about_a_running_timer():
    start_timer("alpha", 30)
    today = date.today().isoformat()
    now = datetime.now().astimezone()
    start = (now - timedelta(minutes=10)).strftime("%H:%M")

    async def steps(pilot):
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="beta", date=today, start=start, end=now.strftime("%H:%M"))
        pilot.app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        await until(pilot, lambda: "Overlaps the alpha timer. Enter again to save." in screen_text(pilot.app))

    if now.hour == 0 and now.minute < 15:
        pytest.skip("the ten minutes before now would start yesterday")
    drive((120, 40), steps)
    assert not [s for s in sessions() if s["project"] == "beta"]


def test_edit_warns_when_the_times_move_onto_another_session():
    add("alpha", -1, "09:00", "10:00")
    sid = add("beta", -1, "11:00", "12:00", "n")

    async def steps(pilot):
        pilot.app.push_screen(EditSessionModal(db.get_session_by_id(sid)))
        await form_ready(pilot)
        await fill(pilot, start="09:30")
        await pilot.press("enter")
        await until(pilot, lambda: "Overlaps alpha 09:00–10:00" in screen_text(pilot.app))
        assert isinstance(pilot.app.screen, EditSessionModal)

    drive((120, 40), steps)
    assert db.get_session_by_id(sid)["start_ts"] == local(-1, 11, 0).isoformat()


@pytest.mark.parametrize("field", ["start", "note"])
def test_moving_a_timer_back_over_saved_time_asks_first(field):
    # Add and Edit asked first; Edit Timer moved the start over a saved
    # session at once, and the time counted twice when the timer stopped.
    now = datetime.now().astimezone()
    if now.hour < 3:
        pytest.skip("the saved session two hours ago would be yesterday")
    saved = (now - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    db.add_session("alpha", saved, saved + timedelta(minutes=45))
    start_timer("beta", 30)
    (timer,) = active()
    moved = f"{saved:%H}:10"

    async def steps(pilot):
        app = pilot.app
        app.push_screen(EditActiveModal(timer))
        await form_ready(pilot)
        await fill(pilot, start=moved)
        app.screen.query_one(f"#{field}-input", Input).focus()
        await pilot.press("enter")
        await until(pilot, lambda: "Overlaps alpha" in screen_text(app))
        assert isinstance(app.screen, EditActiveModal)
        assert active()[0]["start_ts"] == timer["start_ts"]
        app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    started = datetime.fromisoformat(active()[0]["start_ts"]).astimezone()
    assert f"{started:%H:%M}" == moved


def test_a_session_tomorrow_does_not_overlap_a_running_timer():
    start_timer("epsilon", 10)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    async def steps(pilot):
        await pilot.press("a")
        await form_ready(pilot)
        await fill(pilot, project="beta", date=tomorrow, start="09:00", end="10:00")
        pilot.app.screen.query_one("#note-input", Input).focus()
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    assert [s["project"] for s in sessions()] == ["beta"]


def test_editing_the_note_of_an_overlapping_row_saves_at_once():
    add("alpha", -1, "09:00", "10:00")
    sid = add("beta", -1, "09:30", "10:30", "n")

    async def steps(pilot):
        pilot.app.push_screen(EditSessionModal(db.get_session_by_id(sid)))
        await form_ready(pilot)
        await fill(pilot, note="changed")
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    assert db.get_session_by_id(sid)["note"] == "changed"
