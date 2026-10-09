"""User text is shown as typed, never parsed as markup."""

import pytest
from textual.widgets import Input

from tui_helpers import add, drive, focused_id, press, screen_text, search_log, start_timer, until

NOTES = ["[/x] cleanup", "fix [WIP] parser", "[bold]loud[/bold] note", "[x] done item", "array[i] off by one"]
PROJECT = "[/x]proj"


@pytest.mark.parametrize("note", NOTES)
def test_a_bracketed_note_shows_as_typed(note):
    # "[/x]" stopped the app from starting; the others lost their
    # bracketed words or came out bold.
    add("alpha", -1, "09:00", "09:30", note)

    def shown_as_typed(app) -> bool:
        table, _, detail = screen_text(app).partition("Note:")
        return detail.lstrip().startswith(note) and note in table

    async def steps(pilot):
        await press(pilot, "4")
        await until(pilot, lambda: shown_as_typed(pilot.app), "the note lost its brackets")

    drive((200, 30), steps)


@pytest.mark.parametrize("keys, title", [
    (["4", "d"], "Delete session?"),
    (["4", "e"], f"Edit Session — {PROJECT}"),
    (["4", "r"], "Resume Session?"),
    (["4", "space", "space", "m"], "Merge 2 Sessions"),
    (["2", "r"], "Rename Project"),
    (["2", "c"], f"Color — {PROJECT}"),
    (["s"], "Start Session"),
    (["a"], "Add Past Session"),
])
def test_a_project_named_like_markup_opens_every_dialog(keys, title):
    add(PROJECT, -1, "09:00", "10:00", "n1")
    add(PROJECT, -1, "11:00", "12:00", "n2")

    async def steps(pilot):
        await press(pilot, *keys)
        await until(pilot, lambda: title in screen_text(pilot.app), f"{' '.join(keys)} did not open {title!r}")
        assert PROJECT in screen_text(pilot.app)

    drive((120, 40), steps)


def test_a_markup_project_opens_the_timer_editor():
    start_timer(PROJECT, 3, "running")

    async def steps(pilot):
        await press(pilot, "1", "e")
        await until(pilot, lambda: f"Edit Timer — {PROJECT}" in screen_text(pilot.app))

    drive((120, 40), steps)


def test_filtering_on_a_markup_project_puts_it_in_the_log_title():
    add(PROJECT, -1, "09:00", "10:00", "n1")

    async def steps(pilot):
        await press(pilot, "2", "enter")
        await until(pilot, lambda: f"[4]-Log · {PROJECT}" in screen_text(pilot.app))

    drive((120, 40), steps)


def test_typing_brackets_into_the_log_filter_does_not_crash():
    add("alpha", -1, "09:00", "10:00", "n1")

    async def steps(pilot):
        await search_log(pilot, "[/x]")
        await until(pilot, lambda: "/[/x]" in screen_text(pilot.app), "the search is not in the log title")
        assert focused_id(pilot.app) == "log-filter-input"
        assert pilot.app.screen.query_one("#log-filter-input", Input).value == "[/x]"

    drive((120, 40), steps)
