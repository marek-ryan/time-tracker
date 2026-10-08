"""User text is shown as typed, never parsed as markup."""

import pytest
from textual.widgets import Input

from tui_helpers import add, drive, screen_text, start_timer, type_text

NOTES = ["[/x] cleanup", "fix [WIP] parser", "[bold]loud[/bold] note", "[x] done item", "array[i] off by one"]
PROJECT = "[/x]proj"


@pytest.mark.parametrize("note", NOTES)
def test_a_bracketed_note_shows_as_typed(note):
    # "[/x]" stopped the app from starting; the others lost their
    # bracketed words or came out bold.
    add("alpha", -1, "09:00", "09:30", note)

    async def steps(pilot):
        await pilot.press("4")
        await pilot.pause()
        table, detail = screen_text(pilot.app).split("Note:")
        assert detail.lstrip().startswith(note)
        assert note in table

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
        await pilot.press(*keys)
        await pilot.pause()
        text = screen_text(pilot.app)
        assert title in text
        assert PROJECT in text

    drive((120, 40), steps)


def test_a_markup_project_opens_the_timer_editor():
    start_timer(PROJECT, 3, "running")

    async def steps(pilot):
        await pilot.press("1", "e")
        await pilot.pause()
        assert f"Edit Timer — {PROJECT}" in screen_text(pilot.app)

    drive((120, 40), steps)


def test_filtering_on_a_markup_project_puts_it_in_the_log_title():
    add(PROJECT, -1, "09:00", "10:00", "n1")

    async def steps(pilot):
        await pilot.press("2", "enter")
        await pilot.pause()
        assert f"[4]-Log · {PROJECT}" in screen_text(pilot.app)

    drive((120, 40), steps)


def test_typing_brackets_into_the_log_filter_does_not_crash():
    add("alpha", -1, "09:00", "10:00", "n1")

    async def steps(pilot):
        await pilot.press("4", "slash")
        await type_text(pilot, "[/x]")
        await pilot.pause(0.3)
        assert pilot.app.focused.id == "log-filter-input"
        assert pilot.app.screen.query_one("#log-filter-input", Input).value == "[/x]"
        assert "/[/x]" in screen_text(pilot.app)

    drive((120, 40), steps)
