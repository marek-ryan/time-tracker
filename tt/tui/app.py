from __future__ import annotations

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer

from tt import db
from tt.config import assign_color, load_colors
from tt.tui.panels.timers import TimersPanel
from tt.tui.panels.log import LogPanel
from tt.tui.panels.projects import ProjectsPanel
from tt.tui.panels.report import ReportPanel


class TimeTrackerApp(App):
    CSS_PATH = "styles.tcss"

    _PANEL_IDS = ["timers-panel", "log-panel", "projects-panel", "report-panel"]

    BINDINGS = [
        Binding("1", "focus_timers", "Timers", show=False),
        Binding("2", "focus_log", "Log", show=False),
        Binding("3", "focus_projects", "Projects", show=False),
        Binding("4", "focus_report", "Report", show=False),
        Binding("h", "focus_left", "Left", show=False),
        Binding("l", "focus_right", "Right", show=False),
        Binding("tab", "noop", show=False),
        Binding("shift+tab", "noop", show=False),
        Binding("s", "start_session", "Start"),
        Binding("a", "add_session", "Add"),
        Binding("question_mark", "toggle_help", "Help"),
        Binding("q", "request_quit", "Quit"),
    ]

    def compose(self) -> ComposeResult:
        with Horizontal(id="main-layout"):
            with Vertical(id="left-column"):
                yield TimersPanel(id="timers-panel")
                yield ProjectsPanel(id="projects-panel")
                yield ReportPanel(id="report-panel")
            yield LogPanel(id="log-panel")
        yield Footer()

    def on_mount(self) -> None:
        db.init_db()
        self.set_timer(0.1, lambda: self.query_one(LogPanel).query_one("DataTable").focus())

    # ── Panel focus helpers ─────────────────────────────────────────────────

    def _focused_panel_index(self) -> int:
        widget = self.focused
        while widget is not None:
            if widget.id in self._PANEL_IDS:
                return self._PANEL_IDS.index(widget.id)
            widget = widget.parent
        return 1  # default to log panel

    def _focus_panel(self, idx: int) -> None:
        panel_id = self._PANEL_IDS[idx]
        if panel_id == "log-panel":
            self.query_one(LogPanel).query_one("DataTable").focus()
        else:
            self.query_one(f"#{panel_id}").focus()

    # ── Panel focus actions ─────────────────────────────────────────────────

    def action_focus_timers(self) -> None:
        self._focus_panel(0)

    def action_focus_log(self) -> None:
        self._focus_panel(1)

    def action_focus_projects(self) -> None:
        self._focus_panel(2)

    def action_focus_report(self) -> None:
        self._focus_panel(3)

    def action_focus_left(self) -> None:
        idx = self._focused_panel_index()
        self._focus_panel((idx - 1) % len(self._PANEL_IDS))

    def action_focus_right(self) -> None:
        idx = self._focused_panel_index()
        self._focus_panel((idx + 1) % len(self._PANEL_IDS))

    def action_noop(self) -> None:
        pass

    # ── Session actions ─────────────────────────────────────────────────────

    def action_start_session(self) -> None:
        from tt.tui.modals.start import StartSessionModal
        self.push_screen(StartSessionModal(), self._on_session_started)

    def _on_session_started(self, result) -> None:
        if not result:
            return
        project = result["project"]
        note = result.get("note")
        colors = load_colors()
        assign_color(project, colors)
        db.start_session(project, note=note)
        self.notify(f"Started: {project}", timeout=2)
        self.query_one(TimersPanel).refresh_data()
        self.query_one(ProjectsPanel).refresh_data()

    def action_add_session(self) -> None:
        from tt.tui.modals.add import AddSessionModal
        self.push_screen(AddSessionModal(), self._on_session_added)

    def _on_session_added(self, result) -> None:
        if not result:
            return
        self.notify("Session added", timeout=2)
        self.query_one(LogPanel).refresh_data()
        self.query_one(ProjectsPanel).refresh_data()
        self.query_one(ReportPanel).refresh_data()

    # ── Help ────────────────────────────────────────────────────────────────

    def action_toggle_help(self) -> None:
        from tt.tui.modals.help import HelpModal
        self.push_screen(HelpModal())

    # ── Quit ────────────────────────────────────────────────────────────────

    def action_request_quit(self) -> None:
        active = db.get_all_active()
        if active:
            count = len(active)
            label = "timer" if count == 1 else "timers"
            self.notify(
                f"{count} {label} still running. Press q again to quit and stop them.",
                severity="warning",
                timeout=4,
            )
            self._quit_confirmed = getattr(self, "_quit_confirmed", False)
            if self._quit_confirmed:
                db.stop_all_sessions()
                self.exit()
            else:
                self._quit_confirmed = True
        else:
            self.exit()

    def on_key(self, event) -> None:
        if event.key != "q":
            self._quit_confirmed = False
