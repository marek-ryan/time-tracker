"""Merging marked log rows, resuming finished sessions and the other confirmations."""

from datetime import datetime, timedelta, timezone

import pytest
from textual.widgets import Input

from tt import db
from tt.tui.modals.delete import DeleteConfirmModal
from tt.tui.modals.merge import MergeModal
from tt.tui.modals.quit_confirm import QuitConfirmModal
from tt.tui.modals.rename import RenameProjectModal
from tt.tui.modals.resume_confirm import ResumeConfirmModal
from tt.tui.panels.projects import ProjectsPanel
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
    until,
)

LONG = "a-very-long-project-name-for-testing-dialogs"


def spans() -> list[tuple]:
    return [
        (r["project"], datetime.fromisoformat(r["start_ts"]), datetime.fromisoformat(r["end_ts"]), r["note"])
        for r in sessions()
    ]


async def open_on_top(pilot, modal: type, *keys: str) -> None:
    """Press keys on the main screen and wait for the dialog they open."""
    await press(pilot, *keys)
    await until(pilot, lambda: isinstance(pilot.app.screen, modal), f"{' '.join(keys)} did not open {modal.__name__}")


# ── Merge ──────────────────────────────────────────────────────────────────

def test_every_marked_row_is_merged():
    # Three marks used to merge two and quietly drop the third.
    add("alpha", -1, "09:00", "10:00", "a")
    add("alpha", -1, "10:00", "11:00", "b")
    add("alpha", -1, "11:00", "12:00", "c")

    async def steps(pilot):
        await open_on_top(pilot, MergeModal, "4", "space", "space", "space", "m")
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    assert spans() == [("alpha", local(-1, 9, 0), local(-1, 12, 0), "a / b / c")]


def test_the_merge_dialog_shows_dates_and_the_result():
    add("alpha", -1, "09:00", "10:00", "a")
    add("alpha", -1, "10:30", "11:00", "b")
    day = local(-1, 9, 0).astimezone().strftime("%a %d %b")

    async def steps(pilot):
        await open_on_top(pilot, MergeModal, "4", "space", "space", "m")
        await until(pilot, lambda: "Result:  alpha  09:00–11:00  2h 00m" in screen_text(pilot.app))
        text = screen_text(pilot.app)
        assert f"{day}  09:00–10:00   1h 00m" in text
        assert f"{day}  10:30–11:00  30m 00s" in text
        await pilot.press("t")
        await until(pilot, lambda: "Result:  alpha  09:00–10:30  1h 30m" in screen_text(pilot.app))

    drive((120, 40), steps)


def test_a_merge_across_days_is_refused_in_the_dialog():
    # It used to save one session running from the first day to the last,
    # 52 hours over the top of everything in between.
    add("alpha", -2, "09:00", "10:00", "a")
    add("alpha", -1, "09:00", "10:00", "b")
    before = spans()

    async def steps(pilot):
        await open_on_top(pilot, MergeModal, "4", "space", "space", "m")
        await until(pilot, lambda: "different days" in screen_text(pilot.app))
        # A refused merge changes nothing on screen. Keys reach the dialog
        # in order, so once t has switched the mode, Enter has been handled.
        await pilot.press("enter", "t")
        await until(pilot, lambda: "Mode: Sum" in screen_text(pilot.app))
        assert isinstance(pilot.app.screen, MergeModal)

    drive((120, 40), steps)
    assert spans() == before


def test_a_span_over_an_unmarked_session_is_refused():
    add("alpha", -1, "09:00", "10:00", "a")
    add("beta", -1, "10:00", "11:00", "b")
    add("alpha", -1, "11:00", "12:00", "c")
    before = spans()

    async def steps(pilot):
        # Newest first: mark alpha 11:00, skip beta, mark alpha 09:00.
        await open_on_top(pilot, MergeModal, "4", "space", "j", "space", "m")
        await until(pilot, lambda: "would cover beta 10:00–11:00" in screen_text(pilot.app))
        # Esc lands after Enter, so with the dialog gone the merge has been tried.
        await pilot.press("enter", "escape")
        await dialog_closed(pilot)

    drive((120, 40), steps)
    assert spans() == before


def test_the_keyboard_reaches_every_row_of_a_long_merge_list():
    # The list wasn't focusable and the dialog had no scroll keys, so rows
    # below the fold were out of reach without a mouse.
    for i in range(10):
        add("Portfolio site" if i % 2 else "Data pipeline", -1, f"{6 + i:02d}:00", f"{6 + i:02d}:50", f"n{i}")

    async def steps(pilot):
        app = pilot.app
        await open_on_top(pilot, MergeModal, "4", *["space"] * 10, "m")
        fields = app.screen.query_one(".form-fields")
        # The arrows, End and Home scroll the list only once it has focus.
        await until(pilot, lambda: app.focused is fields and fields.max_scroll_y > 0, "the list has nothing to scroll")
        # One key at a time: ↓ and Home glide there, and j or k pressed
        # before the glide ends starts from where the list is at that moment.
        bottom = fields.max_scroll_y
        for key, row in (("down", 1), ("j", 2), ("end", bottom), ("k", bottom - 1), ("home", 0)):
            await pilot.press(key)
            await until(pilot, lambda: fields.scroll_y == row, f"{key} did not scroll to row {row}")
        # The scrollbar takes a column; the names still fit beside it.
        await until(pilot, lambda: "Portfolio site  " in screen_text(app))
        await pilot.press("enter")
        await dialog_closed(pilot)

    drive((80, 24), steps)
    assert len(sessions()) == 1


def test_only_the_mode_in_force_is_bold():
    add("alpha", -1, "09:00", "10:00")
    add("alpha", -1, "10:30", "11:00")

    def bold(app) -> list[str]:
        content = app.screen.query_one("#mode-label").render()
        return [content.plain[s.start:s.end] for s in content.spans if "bold" in str(s.style)]

    async def steps(pilot):
        await open_on_top(pilot, MergeModal, "4", "space", "space", "m")
        await until(pilot, lambda: bold(pilot.app) == ["Span"])
        await pilot.press("t")
        await until(pilot, lambda: bold(pilot.app) == ["Sum"])

    drive((120, 40), steps)


# ── Resume ─────────────────────────────────────────────────────────────────

def test_only_the_newest_session_can_be_resumed():
    # Resuming a session from days ago restarted it from its old start, a
    # one hour session nine days back came out at 227 hours.
    add("alpha", -2, "09:00", "10:00", "old")
    add("beta", -1, "11:00", "12:00", "newest")

    async def steps(pilot):
        notes = []
        pilot.app.notify = lambda message, **_: notes.append(message)
        await press(pilot, "4", "j", "r")
        await until(pilot, lambda: notes, "r neither resumed nor said why not")
        assert not isinstance(pilot.app.screen, ResumeConfirmModal)

    drive((120, 40), steps)
    assert not active()
    assert len(sessions()) == 2


def test_resuming_says_how_much_of_a_gap_counts_as_work():
    add("beta", -1, "11:00", "12:00", "newest")

    async def steps(pilot):
        await open_on_top(pilot, ResumeConfirmModal, "4", "r")
        await until(pilot, lambda: "since it ended will count as work" in screen_text(pilot.app))
        await pilot.press("y")
        # The timer starts in the callback, after the dialog has closed.
        await until(pilot, active, "y did not resume the session")

    drive((120, 40), steps)
    (timer,) = active()
    assert (timer["project"], datetime.fromisoformat(timer["start_ts"])) == ("beta", local(-1, 11, 0))


def test_resuming_updates_projects_at_once():
    # Projects and Report only caught up at their 30 second poll.
    add("alpha", -2, "09:00", "10:00", "old")
    add("beta", -1, "11:00", "12:00", "newest")

    async def steps(pilot):
        projects = pilot.app.query_one(ProjectsPanel)
        assert {p["project"] for p in projects._projects} == {"alpha", "beta"}
        await open_on_top(pilot, ResumeConfirmModal, "4", "r")
        await pilot.press("y")
        await until(pilot, lambda: {p["project"] for p in projects._projects} == {"alpha"})

    drive((120, 40), steps)


def test_pressing_r_twice_on_a_paused_row_starts_one_timer():
    add("alpha", -1, "09:00", "10:00", "earlier")
    start_timer("mu", 5, "pp")

    async def steps(pilot):
        notes = []
        pilot.app.notify = lambda message, **_: notes.append(message)
        await press(pilot, "1", "p")
        await until(pilot, lambda: not active(), "p did not pause the timer")
        await press(pilot, "4", "g", "r")
        await until(pilot, lambda: [t["project"] for t in active()] == ["mu"], "r did not resume the paused row")
        heard = len(notes)
        await pilot.press("r")
        await until(
            pilot, lambda: isinstance(pilot.app.screen, ResumeConfirmModal) or len(notes) > heard,
            "the second r did nothing at all",
        )
        if isinstance(pilot.app.screen, ResumeConfirmModal):
            await pilot.press("y")
            await until(pilot, lambda: len(notes) > heard, "y neither resumed nor said why not")

    drive((120, 40), steps)
    assert [t["project"] for t in active()] == ["mu"]


def test_a_session_that_ends_later_today_is_refused_before_asking():
    # The dialog opened, and only y brought the error.
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    db.add_session("beta", start, start + timedelta(hours=1))

    async def steps(pilot):
        notes = []
        pilot.app.notify = lambda message, **_: notes.append(message)
        await press(pilot, "4", "r")
        await until(pilot, lambda: notes, "r neither resumed nor said why not")
        assert not isinstance(pilot.app.screen, ResumeConfirmModal)
        assert notes == ["That session ends in the future, so it can't be resumed."]

    drive((120, 40), steps)
    assert not active()


# ── Confirmations with long names ──────────────────────────────────────────

@pytest.mark.parametrize("size", [(80, 24), (160, 30)])
@pytest.mark.parametrize("keys, modal", [
    (["space", "space", "space", "d"], DeleteConfirmModal),
    (["space", "space", "space", "m"], MergeModal),
    (["r"], ResumeConfirmModal),
])
def test_a_long_name_never_hides_the_times(size, keys, modal):
    # At a fixed 56 columns the duration went past the edge for any name
    # over 8 characters in Merge and 12 in Delete.
    for i, project in enumerate([LONG, "Portfolio site", LONG]):
        add(project, -1, f"{8 + i:02d}:00", f"{8 + i:02d}:50", "n")

    def listed(app) -> list[str]:
        return [line for line in screen_text(app).splitlines() if "–" in line and "50m 00s" in line]

    async def steps(pilot):
        await open_on_top(pilot, modal, "4", *keys)
        count = 1 if modal is ResumeConfirmModal else 3
        await until(pilot, lambda: len(listed(pilot.app)) == count, f"not all {count} times are in view")

    drive(size, steps)


def test_a_long_merge_list_scrolls_and_keeps_the_keys_in_view():
    # Eight or more rows pushed the result and the key hint off the dialog.
    for i in range(9):
        add(["alpha", "beta"][i % 2], -1, f"{8 + i:02d}:00", f"{8 + i:02d}:50")

    async def steps(pilot):
        app = pilot.app
        await open_on_top(pilot, MergeModal, "4", *["space"] * 9, "m")
        for name in ("#warning-label", "#merge-result", "#modal-hint"):
            await until(pilot, lambda: on_screen(app, app.screen.query_one(name)), f"{name} is cut off")
        # The warning wraps rather than stopping mid-sentence.
        await until(pilot, lambda: "earliest one's" in screen_text(app))

    drive((80, 24), steps)


@pytest.mark.parametrize("count, text", [
    (1, "1 timer is still running. It will be stopped."),
    (2, "2 timers are still running. They will be stopped."),
])
def test_quitting_says_how_many_timers_stop(count, text):
    async def steps(pilot):
        pilot.app.push_screen(QuitConfirmModal(active_count=count))
        await until(pilot, lambda: text in screen_text(pilot.app))

    drive((120, 40), steps)


# ── One timer per project ──────────────────────────────────────────────────

def test_starting_a_project_that_is_running_is_refused():
    # Both timers ran and both were saved, counting the time twice.
    start_timer("alpha", 5)

    async def steps(pilot):
        notes = []
        pilot.app.notify = lambda message, **_: notes.append(message)
        await pilot.press("s")
        await form_ready(pilot)
        pilot.app.screen.query_one("#project-input", Input).value = "alpha"
        await pilot.press("enter")
        await until(pilot, lambda: notes, "Enter neither started a timer nor said why not")
        assert notes == ["alpha already has a running timer."]

    drive((120, 40), steps)
    assert [t["project"] for t in active()] == ["alpha"]


def test_renaming_into_a_running_project_is_refused_when_both_run():
    start_timer("alpha", 5)
    start_timer("beta", 3)

    async def steps(pilot):
        pilot.app.push_screen(RenameProjectModal("alpha"))
        await until(pilot, lambda: focused_id(pilot.app) == "new-name-input")
        pilot.app.screen.query_one("#new-name-input", Input).value = "beta"
        await pilot.press("enter")
        await until(pilot, lambda: "both have a running timer" in screen_text(pilot.app))
        assert isinstance(pilot.app.screen, RenameProjectModal)

    drive((120, 40), steps)
    assert sorted(t["project"] for t in active()) == ["alpha", "beta"]
