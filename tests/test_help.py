import asyncio

from textual.widgets import Input, Static

from tt.tui.app import TimeTrackerApp
from tt.tui.modals.color_picker import ColorPickerModal
from tt.tui.modals.delete import DeleteConfirmModal
from tt.tui.modals.help import SECTIONS, HelpModal, matches, render, tokens
from tt.tui.modals.merge import MergeModal
from tt.tui.modals.quit_confirm import QuitConfirmModal
from tt.tui.modals.resume_confirm import ResumeConfirmModal
from tt.tui.panels.log import LogPanel
from tt.tui.panels.projects import ProjectsPanel
from tt.tui.panels.report import ReportPanel
from tt.tui.panels.timers import TimersPanel

# Textual's key names against the way the sheet writes them.
PRETTY = {
    "question_mark": "?",
    "escape": "Esc",
    "enter": "Enter",
    "space": "Space",
    "slash": "/",
    "up": "↑",
    "down": "↓",
}

BINDING_SOURCES = (
    TimeTrackerApp,
    TimersPanel,
    ProjectsPanel,
    ReportPanel,
    LogPanel,
    ColorPickerModal,
    DeleteConfirmModal,
    MergeModal,
    QuitConfirmModal,
    ResumeConfirmModal,
)


def documented_keys() -> set[str]:
    return {
        t.lower()
        for _, entries in SECTIONS
        for keys, _ in entries
        for t in tokens(keys)
    }


def test_help_documents_every_binding():
    # A key that exists but is undocumented is a key nobody finds.
    documented = documented_keys()
    for widget in BINDING_SOURCES:
        for binding in widget.BINDINGS:
            key = PRETTY.get(binding.key, binding.key)
            assert key.lower() in documented, (
                f"{widget.__name__} binds {binding.key} but the cheat "
                "sheet never mentions it"
            )


def test_help_documents_the_keys_handled_outside_bindings():
    # g, G and / never reach BINDINGS — the log panel picks them off in
    # on_key — so the walk above cannot catch them going missing.
    documented = documented_keys()
    for key in ("g", "G", "/", "h", "l", "t"):
        assert key.lower() in documented


def test_a_single_character_search_looks_up_a_key():
    out = render("g")
    assert "jump to the newest row" in out
    # Not a substring sweep: "merge" and "change" both contain a g.
    assert "merge the marked rows" not in out
    assert "change its colour" not in out


def test_a_longer_search_matches_words_too():
    out = render("merge")
    assert "merge the marked rows" in out
    assert "switch span / sum" in out
    assert "jump to the newest row" not in out


def test_an_unfiltered_sheet_keeps_the_prose():
    out = render()
    assert "What is running right now" in out
    assert "GLOBAL" in out and "DIALOGS" in out


def test_a_search_with_no_hits_says_so():
    assert "nothing matches" in render("kerfuffle")


def test_sections_with_no_match_disappear():
    out = render("x")
    assert "TIMERS PANEL" in out
    assert "LOG PANEL" not in out
    assert "DIALOGS" not in out


def test_prose_alone_does_not_keep_a_section_alive(monkeypatch):
    monkeypatch.setattr(
        "tt.tui.modals.help.SECTIONS",
        [("NOTES", [("", "just an explanation")])],
    )
    assert "just an explanation" in render()
    assert "nothing matches" in render("j")


def test_a_bare_slash_stays_its_own_key():
    assert tokens("/") == ["/"]
    assert tokens("j / k") == ["j", "k"]
    assert matches("/", "/", "filter by project or note")
    assert "filter by project or note" in render("/")


def test_key_columns_align_per_section():
    # The widest chord lives in DIALOGS; it must not indent GLOBAL.
    line = next(
        ln for ln in render().splitlines() if "this cheat sheet" in ln
    )
    assert line.startswith("  [cyan]?      [/cyan]  ")


def test_the_cheat_sheet_opens_filters_and_closes():
    async def drive() -> None:
        app = TimeTrackerApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("question_mark")
            await pilot.pause()
            assert isinstance(app.screen, HelpModal)
            content = app.screen.query_one("#help-content", Static)
            assert "LOG PANEL" in str(content.content)

            await pilot.press("p")
            await pilot.pause()
            assert app.screen.query_one("#help-search", Input).value == "p"
            filtered = str(content.content)
            assert "pause; the elapsed time is kept" in filtered
            assert "LOG PANEL" not in filtered

            await pilot.press("a", "u", "s", "e")
            await pilot.pause()
            assert "pause; the elapsed time is kept" in str(content.content)

            # The search box owns every printable key while it has
            # focus, so ? does not stack a second sheet and q does not
            # quit out from under it.
            await pilot.press("question_mark", "q")
            await pilot.pause()
            assert len(app.screen_stack) == 2
            assert app.is_running

            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, HelpModal)

    asyncio.run(drive())


def test_a_bracket_in_the_query_does_not_break_the_markup():
    # The query is user input interpolated into a markup string. Typing
    # "a[/b]" used to raise MarkupError and take the whole app down.
    from textual.content import Content

    for query in ("a[/b]", "[/]", "[bold]x", "["):
        Content.from_markup(render(query))
