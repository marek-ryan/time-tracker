from __future__ import annotations

from rich.terminal_theme import TerminalTheme
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.reactive import Reactive
from textual.widgets import Footer

from tt import db
from tt.config import assign_color, config_problem, load_colors
from tt.tui.panels.timers import TimersPanel
from tt.tui.panels.log import LogPanel
from tt.tui.panels.projects import ProjectsPanel
from tt.tui.panels.report import ReportPanel
from tt.tui.theme import CHROME, desktop_theme, theme_stamp
from tt.tui.utils import save_colors_or_warn


class TimeTrackerApp(App):
    CSS_PATH = "styles.tcss"

    _PANEL_IDS = ["timers-panel", "projects-panel", "report-panel", "log-panel"]

    BINDINGS = [
        Binding("1", "focus_timers", "Timers", show=False),
        Binding("2", "focus_projects", "Projects", show=False),
        Binding("3", "focus_report", "Report", show=False),
        Binding("4", "focus_log", "Log", show=False),
        Binding("h", "focus_left", "Left", show=False),
        Binding("l", "focus_right", "Right", show=False),
        Binding("s", "start_session", "Start"),
        Binding("a", "add_session", "Add"),
        Binding("question_mark", "toggle_help", "Help"),
        Binding("q", "request_quit", "Quit"),
    ]

    # Textual turns ANSI colors into RGB through a theme, and its default
    # one gives red, magenta and both bright forms the same pink, which
    # left six of the thirteen project colors to tell apart. These are
    # kitty's defaults, all distinct. The terminal's own palette
    # (ansi_color) would match the CLI, but a dialog's dimmed backdrop
    # then drops every colored name behind it.
    ansi_theme_dark = Reactive(TerminalTheme(
        (0, 0, 0),
        (221, 221, 221),
        [(0, 0, 0), (204, 4, 3), (25, 203, 0), (206, 203, 0),
         (13, 115, 204), (203, 30, 209), (13, 205, 205), (221, 221, 221)],
        [(118, 118, 118), (242, 32, 31), (35, 253, 0), (255, 253, 0),
         (26, 143, 255), (253, 40, 255), (20, 255, 255), (255, 255, 255)],
    ), init=False)

    def __init__(self) -> None:
        super().__init__()
        # The panel shown alone (f on the report or the log), if any.
        self._fullscreen: str | None = None
        # What colors.json was when last read; None while there is none.
        self._theme_stamp: tuple[str, float] | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="main-layout"):
            with Vertical(id="left-column"):
                yield TimersPanel(id="timers-panel")
                yield ProjectsPanel(id="projects-panel")
                yield ReportPanel(id="report-panel")
            yield LogPanel(id="log-panel")
        yield Footer()

    def on_load(self) -> None:
        # Before compose: the panels query the database as they mount, and
        # on a fresh data dir there are no tables until this runs.
        db.init_db()
        self._follow_desktop_theme()

    def on_mount(self) -> None:
        # Focus right away: a delayed focus took it back from keys typed
        # during the first tenth of a second.
        self.query_one("#timers-panel").focus()
        # The panels carry on with what config.toml gives up, so say once
        # that a hand edit broke it rather than lose colors without a word.
        problem = config_problem()
        if problem:
            self.notify(problem, severity="warning", timeout=10, markup=False)
        self.set_interval(2, self._follow_desktop_theme)

    # ── Desktop theme ───────────────────────────────────────────────────────

    def get_theme_variable_defaults(self) -> dict[str, str]:
        return CHROME

    def _follow_desktop_theme(self) -> None:
        stamp = theme_stamp()
        if stamp == self._theme_stamp:
            return
        self._theme_stamp = stamp
        theme = desktop_theme()
        if theme is None:
            self.theme = "textual-dark"
            return
        self.register_theme(theme)
        if self.theme == theme.name:
            # Setting the same name again would not repaint the new colors.
            self.refresh_css(animate=False)
        else:
            self.theme = theme.name

    # ── Panel focus helpers ─────────────────────────────────────────────────

    def _focused_panel_index(self) -> int:
        widget = self.focused
        while widget is not None:
            if widget.id in self._PANEL_IDS:
                return self._PANEL_IDS.index(widget.id)
            widget = widget.parent
        return 0  # default to timers panel

    def _focus_panel(self, idx: int) -> None:
        panel_id = self._PANEL_IDS[idx]
        # Every other panel is hidden in fullscreen. Focusing one there
        # left its keys live on rows nobody could see, so leave first.
        if self._fullscreen not in (None, panel_id):
            self._set_fullscreen(None)
        if panel_id == "log-panel":
            self.query_one(LogPanel).query_one("DataTable").focus()
        else:
            self.query_one(f"#{panel_id}").focus()

    # ── Panel focus actions ─────────────────────────────────────────────────

    def action_focus_timers(self) -> None:
        self._focus_panel(0)

    def action_focus_projects(self) -> None:
        self._focus_panel(1)

    def action_focus_report(self) -> None:
        self._focus_panel(2)

    def action_focus_log(self) -> None:
        self._focus_panel(3)

    def action_focus_left(self) -> None:
        idx = self._focused_panel_index()
        self._focus_panel((idx - 1) % len(self._PANEL_IDS))

    def action_focus_right(self) -> None:
        idx = self._focused_panel_index()
        self._focus_panel((idx + 1) % len(self._PANEL_IDS))

    # ── Shared panel state ──────────────────────────────────────────────────

    def set_project_filter(self, project: str | None) -> None:
        """Filter Projects, Report and Log to one project, or clear it everywhere."""
        self.query_one(ProjectsPanel).set_filter(project)
        self.query_one(ReportPanel).set_filter(project)
        self.query_one(LogPanel).set_filter(project)

    def refresh_panels(self) -> None:
        """Redraw every panel from the database after a change."""
        self.query_one(TimersPanel).refresh_data()
        self.query_one(ProjectsPanel).refresh_data()
        self.query_one(ReportPanel).refresh_data()
        self.query_one(LogPanel).refresh_data()

    def toggle_fullscreen(self, panel_id: str) -> None:
        """Show a panel alone, or go back to the full layout."""
        self._set_fullscreen(None if self._fullscreen == panel_id else panel_id)

    def _set_fullscreen(self, panel_id: str | None) -> None:
        self._fullscreen = panel_id
        layout = self.query_one("#main-layout")
        layout.set_class(panel_id == "log-panel", "-full-log")
        layout.set_class(panel_id == "report-panel", "-full-report")
        self.query_one(LogPanel).set_expanded(panel_id == "log-panel")
        self.query_one(ReportPanel).set_expanded(panel_id == "report-panel")

    # ── Session actions ─────────────────────────────────────────────────────

    def action_start_session(self) -> None:
        from tt.tui.modals.start import StartSessionModal
        self.push_screen(StartSessionModal(), self._on_session_started)

    def _on_session_started(self, result) -> None:
        if not result:
            return
        project = result["project"]
        note = result.get("note")
        try:
            db.start_session(project, note=note)
        except ValueError as e:
            self.notify(str(e), severity="error", timeout=4, markup=False)
            return
        save_colors_or_warn(self, assign_color, project, load_colors())
        self.notify(f"Started: {project}", timeout=2, markup=False)
        self.query_one(TimersPanel).refresh_data()
        self.query_one(ProjectsPanel).refresh_data()

    def action_add_session(self) -> None:
        from tt.tui.modals.add import AddSessionModal
        self.push_screen(AddSessionModal(), self._on_session_added)

    def _on_session_added(self, result) -> None:
        if not result:
            return
        self.notify("Session added", timeout=2)
        self.refresh_panels()

    # ── Help ────────────────────────────────────────────────────────────────

    def action_toggle_help(self) -> None:
        from tt.tui.modals.help import HelpModal
        self.push_screen(HelpModal())

    # ── Quit ────────────────────────────────────────────────────────────────

    def action_request_quit(self) -> None:
        active = db.get_all_active()
        from tt.tui.modals.quit_confirm import QuitConfirmModal
        self.push_screen(QuitConfirmModal(active_count=len(active)), self._on_quit_confirmed)

    def _on_quit_confirmed(self, confirmed: bool) -> None:
        if not confirmed:
            return
        active = db.get_all_active()
        if active:
            db.stop_all_sessions()
        self.exit()

    def on_key(self, event) -> None:
        pass
