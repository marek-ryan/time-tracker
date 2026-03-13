from __future__ import annotations

from datetime import datetime, timezone

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Static

from tt import db
from tt.config import get_project_color, load_colors
from tt.display import fmt_hms


class TimersPanel(Static, can_focus=True):
    BORDER_TITLE = "[1]-Timers"

    BINDINGS = [
        Binding("k", "cursor_up", "Up", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("e", "edit_timer", "Edit"),
        Binding("p", "pause_timer", "Pause"),
        Binding("x", "stop_timer", "Stop"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__("[dim]No active timers[/dim]", markup=True, **kwargs)
        self._selected_idx: int = 0
        self._sessions: list = []

    def on_mount(self) -> None:
        self._do_refresh()
        self.set_interval(1, self._do_refresh)

    def _do_refresh(self) -> None:
        self._sessions = db.get_all_active()
        if self._selected_idx >= len(self._sessions) and self._sessions:
            self._selected_idx = len(self._sessions) - 1
        self._rebuild_display()

    def _rebuild_display(self) -> None:
        if not self._sessions:
            self.update("[dim]No active timers[/dim]")
            return

        colors = load_colors()
        now = datetime.now(timezone.utc)
        output = Text()
        for i, row in enumerate(self._sessions):
            if i > 0:
                output.append("\n")
            elapsed = (now - datetime.fromisoformat(row["start_ts"])).total_seconds()
            hms = fmt_hms(elapsed)
            color = get_project_color(row["project"], colors)
            cursor = "▸" if i == self._selected_idx else " "
            dim_or_bold = "bold" if i == self._selected_idx else "dim"

            output.append(f"{cursor} ", style=dim_or_bold)
            output.append(row["project"], style=color)
            output.append(f"  {hms}", style=dim_or_bold)
            if row["note"]:
                output.append(f"  {row['note'][:22]}", style="dim")

        self.update(output)

    def refresh_data(self) -> None:
        self._do_refresh()

    def action_cursor_up(self) -> None:
        if self._sessions:
            self._selected_idx = max(0, self._selected_idx - 1)
            self._rebuild_display()

    def action_cursor_down(self) -> None:
        if self._sessions:
            self._selected_idx = min(len(self._sessions) - 1, self._selected_idx + 1)
            self._rebuild_display()

    def action_pause_timer(self) -> None:
        row = self.get_selected_session()
        if row is None:
            return
        result = db.pause_session(row["id"])
        self._selected_idx = max(0, self._selected_idx - 1)
        self._do_refresh()
        if result:
            project, _, _, _, saved = result
            if not saved:
                self.app.notify("Discarded (< 1 min)", severity="warning", timeout=2)
            else:
                self.app.notify(f"Paused: {project} — press r in Log to resume", timeout=3)
        self._refresh_siblings()

    def action_edit_timer(self) -> None:
        row = self.get_selected_session()
        if row is None:
            return
        from tt.tui.modals.edit_active import EditActiveModal
        self.app.push_screen(EditActiveModal(row), self._on_edit_done)

    def _on_edit_done(self, result: bool) -> None:
        if result:
            self._do_refresh()
            self._refresh_siblings()

    def _refresh_siblings(self) -> None:
        from tt.tui.panels.log import LogPanel
        from tt.tui.panels.projects import ProjectsPanel
        from tt.tui.panels.report import ReportPanel
        self.app.query_one(LogPanel).refresh_data()
        self.app.query_one(ProjectsPanel).refresh_data()
        self.app.query_one(ReportPanel).refresh_data()

    def action_stop_timer(self) -> None:
        if not self._sessions or self._selected_idx >= len(self._sessions):
            return
        row = self._sessions[self._selected_idx]
        result = db.stop_session(row["id"])
        self._selected_idx = max(0, self._selected_idx - 1)
        self._do_refresh()
        if result and not result[4]:
            self.app.notify("Discarded (< 1 min)", severity="warning", timeout=2)
        else:
            self.app.notify(f"Stopped: {row['project']}", timeout=2)
        self._refresh_siblings()

    def get_selected_session(self):
        if self._sessions and self._selected_idx < len(self._sessions):
            return self._sessions[self._selected_idx]
        return None
