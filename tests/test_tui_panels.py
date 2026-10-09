"""The four panels: filter sync, cursors in view, fullscreen, widths."""

import re

from textual.widgets import DataTable, Input

from tt import config, db
from tt.display import BAR_MAX_WIDTH
from tt.tui.app import TimeTrackerApp
from tt.tui.modals.color_picker import NAMED_COLORS, ColorPickerModal
from tt.tui.modals.delete import DeleteConfirmModal
from tt.tui.panels.log import LogPanel
from tt.tui.panels.projects import ProjectsPanel
from tt.tui.panels.report import ReportPanel
from tt.tui.panels.timers import TimersPanel
from tui_helpers import (
    active,
    add,
    drive,
    focused_id,
    on_screen,
    press,
    screen_text,
    search_log,
    start_timer,
    until,
)


def seed() -> None:
    add("alpha", -1, "09:00", "10:30", "morning work")
    add("beta", -1, "11:00", "12:00", "review")
    add("gamma", -2, "14:00", "16:15", None)


async def select_project(pilot, name: str) -> None:
    projects = pilot.app.query_one(ProjectsPanel)
    await press(pilot, "2")
    moves = [p["project"] for p in projects._projects].index(name)
    await pilot.press(*["j"] * moves)
    await until(pilot, lambda: projects._get_selected_project() == name, f"j did not reach {name}")


# ── One filter for every panel ────────────────────────────────────────────

def test_esc_in_the_log_clears_the_filter_everywhere():
    # The report used to stay filtered after the log and projects cleared.
    seed()

    async def steps(pilot):
        await select_project(pilot, "alpha")
        await pilot.press("enter")
        await until(pilot, lambda: "Filter: alpha" in screen_text(pilot.app))
        await press(pilot, "4", "escape")

        def cleared() -> bool:
            text = screen_text(pilot.app)
            return "Filter:" not in text and "[4]-Log ─" in text and " * " not in text

        await until(pilot, cleared, "the filter is still on somewhere")

    drive((120, 40), steps)


def test_the_filter_follows_a_renamed_project():
    # Renaming the filtered project left the report on a name that was gone.
    seed()

    async def steps(pilot):
        await select_project(pilot, "gamma")
        await pilot.press("enter", "r")
        await until(pilot, lambda: focused_id(pilot.app) == "new-name-input")
        pilot.app.screen.query_one("#new-name-input", Input).value = "omega"
        await pilot.press("enter")

        def renamed() -> bool:
            text = screen_text(pilot.app)
            return "Filter: omega" in text and "[4]-Log · omega" in text and "Filter: gamma" not in text

        await until(pilot, renamed, "the filter did not follow the rename")

    drive((120, 40), steps)


# ── Cursors stay on screen ────────────────────────────────────────────────

def test_the_projects_cursor_stays_in_view():
    for i in range(25):
        add(f"p{i:02d}", -1, "09:00", f"09:{30 + i:02d}")

    async def steps(pilot):
        projects = pilot.app.query_one(ProjectsPanel)
        await press(pilot, "2", *["j"] * 15)
        await until(
            pilot, lambda: projects._selected_idx == 15
            and f"▸ {projects._get_selected_project()}" in screen_text(pilot.app),
            "the cursor is out of view",
        )

    drive((80, 24), steps)


def test_each_timer_takes_one_line_and_the_selected_one_is_in_view():
    # Notes wrapped each timer onto two lines, and a selected timer could
    # sit out of sight and still be stopped with x.
    for i in range(8):
        start_timer(f"proj{i}", 30 - i, f"note number {i} which is fairly long")

    async def steps(pilot):
        await until(pilot, lambda: all(f"proj{i}" in screen_text(pilot.app) for i in range(6)))
        await press(pilot, "1", *["j"] * 7)
        await until(pilot, lambda: "▸ proj7" in screen_text(pilot.app), "the selected timer is out of view")
        await pilot.press("x")
        await until(pilot, lambda: len(active()) == 7, "x did not stop a timer")

    drive((120, 40), steps)
    assert sorted(t["project"] for t in active()) == [f"proj{i}" for i in range(7)]


# ── Fullscreen ────────────────────────────────────────────────────────────

def test_a_panel_key_leaves_fullscreen_instead_of_focusing_a_hidden_panel():
    # In fullscreen 4 focused the hidden log, and d then asked to delete a
    # row nobody could see.
    seed()

    async def steps(pilot):
        app = pilot.app
        await press(pilot, "3", "f", "4")
        log = app.query_one(LogPanel)
        await until(pilot, lambda: on_screen(app, log) and on_screen(app, app.query_one(TimersPanel)))
        current = log._get_current_session()
        await pilot.press("d")
        await until(pilot, lambda: isinstance(app.screen, DeleteConfirmModal))
        assert app.screen._sessions[0]["id"] == current["id"]

    drive((120, 40), steps)


def test_fullscreen_log_then_report_shows_the_report():
    # "4 f 3 f" used to hide every panel and leave a blank screen.
    seed()

    async def steps(pilot):
        app = pilot.app
        report, log = app.query_one(ReportPanel), app.query_one(LogPanel)
        await press(pilot, "4", "f", "3", "f")
        await until(
            pilot, lambda: on_screen(app, report) and not (log.display and on_screen(app, log))
            and "Grand total" in screen_text(app),
            "the report is not shown alone",
        )
        await pilot.press("f")
        await until(
            pilot, lambda: all(on_screen(app, app.query_one(panel)) for panel in (TimersPanel, ReportPanel, LogPanel)),
            "f did not bring the panels back",
        )

    drive((120, 40), steps)


# ── Widths ────────────────────────────────────────────────────────────────

WRAPPED_BAR = re.compile(r"│ █")


def longest_bar(app) -> int:
    return max((len(run) for run in re.findall("█+", screen_text(app))), default=0)


def test_report_bars_fit_the_side_panel_and_use_the_fullscreen_width():
    # The report was drawn 32 columns wide whatever the panel, so every bar
    # wrapped onto a line of its own, fullscreen included.
    seed()

    async def steps(pilot):
        app = pilot.app
        report = app.query_one(ReportPanel)
        # No room beside the labels: the bars sit under them, as wide as fits.
        await until(pilot, lambda: 0 < longest_bar(app) == min(report.scrollable_content_region.width, BAR_MAX_WIDTH))
        await press(pilot, "3", "f")
        await until(
            pilot, lambda: longest_bar(app) == BAR_MAX_WIDTH and not WRAPPED_BAR.search(screen_text(app)),
            "the bars do not use the fullscreen width",
        )

    drive((120, 40), steps)


def test_the_log_shows_times_at_80_columns():
    # Only the #, Date and Project columns used to fit.
    add("alpha", -1, "09:00", "10:30", "morning work")

    async def steps(pilot):
        await press(pilot, "4")

        def row() -> str:
            rows = [line for line in screen_text(pilot.app).splitlines() if "alpha" in line and "09:00" in line]
            return rows[0] if rows else ""

        await until(pilot, lambda: "10:30" in row() and "1h 30m" in row(), "the times are off the right edge")

    drive((80, 24), steps)


def test_the_log_filter_still_works_after_switching_columns():
    add("alpha", -1, "09:00", "10:30", "morning work")
    add("beta", -1, "11:00", "12:00", "review")

    async def steps(pilot):
        log = pilot.app.query_one(LogPanel)
        review = [db.get_session_by_row(1)["id"]]
        await search_log(pilot, "review")
        await pilot.press("enter")
        await until(pilot, lambda: [sid for sid in log._session_ids if sid] == review, "the filter did not apply")
        await pilot.resize_terminal(80, 24)
        await until(
            pilot, lambda: log._compact and [sid for sid in log._session_ids if sid] == review,
            "the filter was lost with the columns",
        )

    drive((120, 40), steps)


def test_timer_and_project_lines_keep_their_times_at_80_columns():
    # The left column is 30 wide at 80 columns, and the ellipsis landed
    # on the time: "client-acme-website  00…".
    add("client-acme-website", -1, "09:00", "10:30")
    add("a-very-long-project-name-for-testing", -1, "11:00", "11:45")
    start_timer("client-acme-website", 5, "a note far too long to fit beside it")
    start_timer("a-very-long-project-name-for-testing", 2)

    async def steps(pilot):
        # Only the names give way.
        patterns = [
            r"▸ client-acme-\S*  00:0[56]:\d\d",
            r"a-very-long-\S*…  00:0[23]:\d\d",
            r"client-acme-\S* +1h 30m",
            r"a-very-long-\S*… +45m 00s",
        ]
        await until(pilot, lambda: all(re.search(p, screen_text(pilot.app)) for p in patterns), "a time was cut")

    drive((80, 24), steps)


def test_side_report_keeps_each_name_beside_its_duration():
    # A name of 14 characters padded every line past the 31-cell panel,
    # and the duration wrapped at its inner space onto a line of its own.
    add("Portfolio site", 0, "08:00", "09:00")
    add("Admin", 0, "09:00", "09:45")

    async def steps(pilot):
        def beside() -> bool:
            lines = screen_text(pilot.app).splitlines()
            return any("Admin" in line and "45m 00s" in line for line in lines) and not any(
                re.match(r"│ +\d+s +│", line) for line in lines)

        await until(pilot, beside, "a duration wrapped away from its name")

    drive((100, 30), steps)


def test_the_log_keeps_row_numbers_and_names_at_100_columns():
    # Below 120 columns the # column went, and names were cut to seven
    # letters while a note column showed a fragment of the detail bar.
    add("Data pipeline", -1, "09:00", "10:00", "schema migration for the orders table")

    async def steps(pilot):
        app = pilot.app
        await press(pilot, "4")
        await until(pilot, lambda: re.search(r"│ +1 +\w{3} \d\d +Data pipeline +09:00", screen_text(app)))
        keys = [c.key.value for c in app.query_one(LogPanel).query_one(DataTable).columns.values()]
        assert keys[:3] == ["mark", "num", "date"]
        await until(pilot, lambda: table_fits(app), "the log scrolls sideways")

    drive((100, 30), steps)


def test_control_characters_in_a_note_never_reach_the_terminal():
    add("alpha", -1, "09:00", "10:00", "red\x1b[31mtext\x1b[0m bell\x07")

    async def steps(pilot):
        app = pilot.app
        await press(pilot, "4")
        detail = app.query_one("#log-detail-bar")
        await until(pilot, lambda: "red\ufffd[31mtext" in detail.render().plain)
        bar = detail.render()
        assert "\x1b" not in bar.plain and "\x07" not in bar.plain

    drive((120, 40), steps)


def test_a_poll_that_finds_nothing_new_leaves_the_log_alone(monkeypatch):
    # Every poll, and every key typed after /, rebuilt the whole table.
    seed()
    # Typing must beat the redraw delay for the word to cost one rebuild,
    # and a slow machine can take longer than 0.15 s between keys.
    monkeypatch.setattr("tt.tui.panels.log._SEARCH_DELAY", 1.0)

    async def steps(pilot):
        app = pilot.app
        log = app.query_one(LogPanel)
        table = log.query_one(DataTable)
        rebuilds = []
        clear = table.clear
        monkeypatch.setattr(table, "clear", lambda *a, **k: rebuilds.append(1) or clear(*a, **k))
        log.refresh_data()
        log.refresh_data()
        assert rebuilds == []
        add("delta", -1, "17:00", "18:00")
        log.refresh_data()
        assert rebuilds == [1]
        await search_log(pilot, "review")
        await until(pilot, lambda: len([sid for sid in log._session_ids if sid]) == 1, "the filter did not apply")
        assert rebuilds == [1, 1]

    drive((120, 40), steps)


def table_fits(app) -> bool:
    table = app.query_one(LogPanel).query_one(DataTable)
    return table.virtual_size.width <= table.scrollable_content_region.width


def test_the_log_shows_no_sliver_of_a_note_and_never_scrolls_sideways():
    # At 80 columns the note column was a cell wide, and the week rule
    # gave it 40, which put a horizontal scrollbar under every log.
    add("alpha", -1, "09:00", "10:30", "morning work on the parser")
    add("alpha", -8, "09:00", "10:30", "a week earlier")

    async def steps(pilot):
        app = pilot.app
        log = app.query_one(LogPanel)
        await press(pilot, "4")
        await until(pilot, lambda: log._compact and table_fits(app), "the log scrolls sideways")
        keys = [c.key.value for c in log.query_one(DataTable).columns.values()]
        assert "note" not in keys
        await pilot.resize_terminal(120, 40)
        await until(pilot, lambda: table_fits(app) and "morning wo" in screen_text(app), "no note column at 120x40")

    drive((80, 24), steps)


def test_the_log_numbers_rows_as_tt_log_does_while_filtered():
    # The # column restarted at 1 under a filter, while tt edit, delete
    # and merge take the numbers tt log shows.
    add("alpha", -1, "09:00", "10:00")
    add("beta", -1, "10:00", "11:00")
    add("alpha", -1, "11:00", "12:00")

    async def steps(pilot):
        log = pilot.app.query_one(LogPanel)
        table = log.query_one(DataTable)
        await search_log(pilot, "beta")
        await pilot.press("enter")
        await until(pilot, lambda: len([sid for sid in log._session_ids if sid]) == 1, "the filter did not apply")
        (sid,) = [sid for sid in log._session_ids if sid]
        assert str(table.get_cell(str(sid), "num")) == str(db.get_row_number(sid)) == "2"

    drive((120, 40), steps)


def test_the_color_picker_offers_thirteen_different_colors():
    # Textual's own ANSI mapping drew red, magenta and both bright forms
    # in one pink, so the picker had six distinct colors.
    async def steps(pilot):
        pilot.app.push_screen(ColorPickerModal("x"))
        await until(pilot, lambda: all(name.replace("_", " ") in screen_text(pilot.app) for name in NAMED_COLORS))
        svg = pilot.app.export_screenshot()
        fills = dict(re.findall(r"\.(terminal-[\w-]+) \{ fill: (#[0-9a-f]+)", svg))
        shown = {
            text.replace("&#160;", " ").strip(): fills.get(cls)
            for cls, text in re.findall(r'<text class="(terminal-[\w-]+)"[^>]*>([^<]*)</text>', svg)
        }
        colors = {shown[name.replace("_", " ")] for name in NAMED_COLORS}
        assert len(colors) == len(NAMED_COLORS)

    drive((100, 30), steps)


# ── Starting up ───────────────────────────────────────────────────────────

def test_a_config_that_doesnt_parse_is_named_at_startup(monkeypatch):
    config.get_config_path().write_text('export_path = ~/x.md\n[colors]\n"A" = "red"\n', encoding="utf-8")
    notes: list[str] = []
    monkeypatch.setattr(TimeTrackerApp, "notify", lambda self, message, **_: notes.append(message))

    async def steps(pilot):
        await until(pilot, lambda: notes, "nothing was said about config.toml")

    drive((120, 40), steps)
    assert any("isn't valid TOML" in m and "line 1" in m for m in notes), notes

def test_the_app_starts_on_an_empty_data_dir(tmp_path, monkeypatch):
    # The panels query the database as they mount, which used to be before
    # the app had created any tables.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "fresh"))

    async def steps(pilot):
        assert pilot.app.is_running
        await until(pilot, lambda: "No active timers" in screen_text(pilot.app))

    drive((120, 40), steps)
    assert db.get_all_active() == []
