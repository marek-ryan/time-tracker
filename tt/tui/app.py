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

    BINDINGS = [
        Binding("1", "focus_timers", "Timers", show=False),
        Binding("2", "focus_log", "Log", show=False),
        Binding("3", "focus_projects", "Projects", show=False),
        Binding("4", "focus_report", "Report", show=False),
        Binding("s", "start_session", "Start"),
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
        # Focus the log panel (most commonly used) on startup
        self.set_timer(0.1, lambda: self.query_one(LogPanel).query_one("DataTable").focus())

    # ── Panel focus actions ────────────────────────────────────────────────────

    def action_focus_timers(self) -> None:
        self.query_one(TimersPanel).focus()

    def action_focus_log(self) -> None:
        self.query_one(LogPanel).query_one("DataTable").focus()

    def action_focus_projects(self) -> None:
        self.query_one(ProjectsPanel).focus()

    def action_focus_report(self) -> None:
        self.query_one(ReportPanel).focus()

    # ── Session actions ────────────────────────────────────────────────────────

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

    # ── Help ───────────────────────────────────────────────────────────────────

    def action_toggle_help(self) -> None:
        from tt.tui.modals.help import HelpModal
        self.push_screen(HelpModal())

    # ── Quit ───────────────────────────────────────────────────────────────────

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
            # Rebind q to force-quit for next press
            self._quit_confirmed = getattr(self, "_quit_confirmed", False)
            if self._quit_confirmed:
                db.stop_all_sessions()
                self.exit()
            else:
                self._quit_confirmed = True
        else:
            self.exit()

    def on_key(self, event) -> None:
        # Reset quit confirmation on any other key
        if event.key != "q":
            self._quit_confirmed = False
