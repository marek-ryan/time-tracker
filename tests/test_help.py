from textual.widgets import Input

from tt.tui.app import TimeTrackerApp
from tt.tui.modals.color_picker import ColorPickerModal
from tt.tui.modals.delete import DeleteConfirmModal
from tt.tui.modals.help import (
    KEY_STYLE,
    SECTIONS,
    Card,
    HelpModal,
    binding_count,
    card,
    card_height,
    card_width,
    columns_for,
    distribute,
    filtered,
    matches,
    render,
    tokens,
)
from tt.tui.modals.merge import MergeModal
from tt.tui.modals.quit_confirm import QuitConfirmModal
from tt.tui.modals.resume_confirm import ResumeConfirmModal
from tt.tui.panels.log import LogPanel
from tt.tui.panels.projects import ProjectsPanel
from tt.tui.panels.report import ReportPanel
from tt.tui.panels.timers import TimersPanel
from tui_helpers import drive, focused_id, until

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


def test_help_documents_the_keys_textual_binds_for_free():
    # Reachable but never declared by this app: they work anyway, so
    # leaving them off the sheet hides them.
    documented = documented_keys()
    for key in ("tab", "shift+tab", "ctrl+p", "ctrl+q"):
        assert key in documented


def test_a_single_character_search_looks_up_a_key():
    out = render("g")
    assert "jump to the newest row" in out
    # Not a substring sweep: "merge" and "change" both contain a g.
    assert "merge the marked rows" not in out
    assert "change its color" not in out


def test_the_sheet_spells_color_the_us_way():
    # It said "colour" twice, and the check above passes either way.
    assert "change its color" in render()
    assert "move in the color list" in render()
    assert not [
        what for _, entries in SECTIONS for _, what in entries if "colour" in what.lower()
    ]


def test_a_single_character_search_tells_upper_from_lower():
    # g goes to the newest row and G to the oldest. A case-blind lookup
    # returned both whichever one you pressed.
    assert "jump to the newest row" in render("g")
    assert "jump to the oldest row" not in render("g")
    assert "jump to the oldest row" in render("G")
    assert "jump to the newest row" not in render("G")


def test_a_longer_search_matches_words_too():
    out = render("merge")
    assert "merge the marked rows" in out
    assert "switch span / sum" in out
    assert "jump to the newest row" not in out


def test_a_longer_search_ignores_case():
    assert render("MERGE") == render("merge")


def test_prose_is_searchable_too():
    assert "counting up" in render("counting")
    assert "jump a screen" in render("PgUp")


def test_searching_a_section_name_keeps_the_whole_section():
    found = dict(filtered("dialogs"))
    section = next(v for k, v in found.items() if k.startswith("DIALOGS"))
    assert section == dict(SECTIONS)["DIALOGS"]


def test_an_unfiltered_sheet_keeps_the_prose():
    out = render()
    assert "What is running right now" in out
    assert "GLOBAL" in out and "DIALOGS" in out


def test_a_search_with_no_hits_says_so():
    assert "nothing matches" in render("kerfuffle")
    assert "looked up as a key" not in render("kerfuffle")


def test_a_single_character_miss_explains_itself():
    out = render("z")
    assert 'nothing matches "z"' in out
    assert "a single character is looked up as a key" in out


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
    assert "just an explanation" in render("explanation")


def test_a_bare_slash_stays_its_own_key():
    assert tokens("/") == ["/"]
    assert tokens("j / k") == ["j", "k"]
    assert matches("/", "/", "filter by project or note")
    assert "filter by project or note" in render("/")


def test_key_chips_pad_to_the_widest_key_in_the_card():
    timers = [
        ln for ln in card(dict(SECTIONS)["TIMERS PANEL  (1)"], 60).splitlines()
        if "[/]" in ln
    ]
    assert len({ln.index("[/]") for ln in timers}) == 1
    assert timers[0].startswith(f"[{KEY_STYLE}] j / k [/]  ")
    # Per card, not across the sheet: the long chords elsewhere must
    # not indent this one halfway across its column.
    globals_ = [
        ln for ln in card(dict(SECTIONS)["GLOBAL"], 60).splitlines()
        if "[/]" in ln
    ]
    assert globals_[0].index("[/]") > timers[0].index("[/]")


def test_a_long_description_hangs_under_its_own_key():
    body = card([("Ctrl+S", "a description far too long for one line")], 28)
    indent = " " * (len("Ctrl+S") + 4)
    first, *rest = body.splitlines()
    assert first.endswith("a description far")
    assert rest == [indent + "too long for one", indent + "line"]


def test_a_card_is_measured_not_counted():
    entries = dict(SECTIONS)["LOG PANEL  (4)"]
    assert card_height(entries, 60) == card(entries, 60).count("\n") + 4
    # A narrow column wraps nearly every description, so the card grows
    # well past its entry count and the deal has to know it.
    assert card_height(entries, 30) > card_height(entries, 60)
    assert card_height(entries, 30) > len(entries) + 3


def test_the_card_width_narrows_with_the_column_count():
    assert card_width(200, 4) == 44
    assert card_width(138, 3) == 40
    assert card_width(100, 2) == 44
    assert card_width(20, 4) == 8


def test_the_sheet_deals_into_balanced_columns():
    assert columns_for(200) == 4
    assert columns_for(138) == 3
    assert columns_for(100) == 2
    assert columns_for(40) == 1
    width = card_width(200, 4)
    columns = distribute(SECTIONS, 4, width)
    assert sum(len(c) for c in columns) == len(SECTIONS)
    # Dealing to the shortest column bounds the spread by the tallest
    # single card, which is what keeps the bottom of a column on screen.
    heights = [sum(card_height(e, width) for _, e in c) for c in columns]
    tallest = max(card_height(e, width) for _, e in SECTIONS)
    assert max(heights) - min(heights) <= tallest


def test_the_first_column_starts_with_the_first_section():
    for count in (1, 2, 3, 4):
        columns = distribute(SECTIONS, count)
        assert columns[0][0][0] == SECTIONS[0][0]


def test_filtering_leaves_the_cards_the_width_they_were():
    # One match should not stretch across the screen, so the empty
    # columns stay in the layout holding their share of it.
    columns = distribute(filtered("merge"), 4)
    assert len(columns) == 4
    assert sum(len(c) for c in columns) == 2


def test_the_count_follows_the_filter():
    total = binding_count()
    assert total == sum(1 for _, e in SECTIONS for k, _ in e if k)
    assert binding_count("merge") == 2
    assert binding_count("g") == 1
    assert binding_count("kerfuffle") == 0
    assert total > binding_count("merge")


def fitted(screen) -> bool:
    """Whether the sheet has cards and each is wrapped to the width it ended up with."""
    cards = screen.query(Card)
    return bool(cards) and all(
        c.content_size.width and str(c.content) == card(c.entries, max(8, c.content_size.width))
        for c in cards
    )


async def open_sheet(pilot) -> None:
    """Press ? and wait for the sheet to be drawn and its search box focused."""
    await pilot.press("question_mark")
    await until(pilot, lambda: focused_id(pilot.app) == "help-search", "? did not open the sheet")
    # The cards are in by then, but each wraps itself again once it knows its width.
    await until(pilot, lambda: fitted(pilot.app.screen), "the cards never fitted their columns")


def columns_fit(screen) -> bool:
    """Whether every column is laid out and holds its cards without scrolling."""
    return all(0 < column.virtual_size.height <= column.size.height for column in screen.query(".help-col"))


def test_the_columns_fit_the_screen_at_normal_sizes():
    for size in ((200, 48), (160, 44), (138, 40)):
        async def steps(pilot):
            await open_sheet(pilot)
            await until(pilot, lambda: columns_fit(pilot.app.screen), f"a column overflows at {size[0]}x{size[1]}")

        drive(size, steps)


def test_the_cheat_sheet_lays_out_as_cards():
    async def steps(pilot):
        await open_sheet(pilot)
        screen = pilot.app.screen
        assert len(screen.query(".help-col")) == 4
        cards = screen.query(Card)
        assert len(cards) == len(SECTIONS)
        assert {c.border_title for c in cards} == {t for t, _ in SECTIONS}
        # Nothing is hidden behind a scrollbar at this size.
        await until(pilot, lambda: columns_fit(screen), "a column overflows")

        screen.query_one("#help-search", Input).value = "kerfuffle"
        await until(pilot, lambda: not screen.query(Card) and screen.query("#help-empty"), "the cards stayed")

    drive((200, 48), steps)


def test_the_cheat_sheet_opens_filters_and_closes():
    async def steps(pilot):
        app = pilot.app
        await open_sheet(pilot)
        assert isinstance(app.screen, HelpModal)
        search = app.screen.query_one("#help-search", Input)

        def shown() -> str:
            return " ".join(
                str(c.content) for c in app.screen.query(Card)
            )

        assert "jump to the newest row" in shown()

        await pilot.press("p")
        await until(
            pilot, lambda: fitted(app.screen) and "pause; the elapsed time is kept" in shown()
            and "jump to the newest row" not in shown(),
            "p did not filter the sheet",
        )
        assert search.value == "p"

        await pilot.press("a", "u", "s", "e")
        # "paused rows resume" carries the word too.
        await until(
            pilot, lambda: "2 of" in str(app.screen.query_one("#help-count").content)
            and fitted(app.screen) and "pause; the elapsed time is kept" in shown(),
            "pause did not narrow the sheet to two bindings",
        )

        # The search box owns every printable key while it has
        # focus, so ? does not stack a second sheet and q does not
        # quit out from under it.
        await pilot.press("question_mark", "q")
        await until(pilot, lambda: search.value == "pause?q", "? and q never reached the search box")
        assert len(app.screen_stack) == 2
        assert app.is_running

        await pilot.press("escape")
        await until(pilot, lambda: not isinstance(app.screen, HelpModal), "Esc did not close the sheet")

    drive((200, 48), steps)


def test_a_bracket_in_the_query_does_not_break_the_markup():
    # The query is user input interpolated into a markup string. Typing
    # "a[/b]" used to raise MarkupError and take the whole app down.
    from textual.content import Content

    for query in ("a[/b]", "[/]", "[bold]x", "["):
        Content.from_markup(render(query))
