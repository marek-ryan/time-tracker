from __future__ import annotations

from datetime import datetime, timezone

from rich.cells import cell_len
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static

from tt import db
from tt.config import get_project_color, load_colors
from tt.display import fmt_hms
from tt.tui.utils import clip, keep_line_visible

# Narrower than this beside the time, a note is left out.
_MIN_NOTE = 4


class TimersPanel(VerticalScroll, can_focus=True):
    """Running timers, one per line, scrolled to keep the selected one in view."""

    BORDER_TITLE = "[1]-Timers"

    BINDINGS = [
        Binding("k", "cursor_up", "Up", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        # Arrows move the selection too, rather than scrolling it out of view.
        Binding("up", "cursor_up", "Up", show=False),
        Binding("down", "cursor_down", "Down", show=False),
        Binding("e", "edit_timer", "Edit"),
        Binding("p", "pause_timer", "Pause"),
        Binding("x", "stop_timer", "Stop"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._selected_idx: int = 0
        self._sessions: list = []

    def compose(self) -> ComposeResult:
        yield Static("[dim]No active timers[/dim]", id="timers-content")

    def update(self, content: str | Text) -> None:
        self.query_one("#timers-content", Static).update(content)

    def on_mount(self) -> None:
        self._do_refresh()
        self.set_interval(1, self._do_refresh)

    def on_resize(self) -> None:
        self._rebuild_display()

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
        # Fitted to the panel so only the name gets cut, never the time;
        # 0 until the first layout.
        width = self.scrollable_content_region.width or None
        output = Text()
        for i, row in enumerate(self._sessions):
            if i > 0:
                output.append("\n")
            elapsed = (now - datetime.fromisoformat(row["start_ts"])).total_seconds()
            hms = f"  {fmt_hms(elapsed)}"
            color = get_project_color(row["project"], colors)
            cursor = "▸" if i == self._selected_idx else " "
            dim_or_bold = "bold" if i == self._selected_idx else "dim"
            room = None if width is None else width - 2 - cell_len(hms)
            name = clip(row["project"], None if room is None else max(1, room))

            output.append(f"{cursor} ", style=dim_or_bold)
            output.append(name, style=color)
            output.append(hms, style=dim_or_bold)
            left = None if room is None else room - cell_len(name) - 2
            if row["note"] and (left is None or left >= _MIN_NOTE):
                output.append(f"  {clip(row['note'], left)}", style="dim")

        self.update(output)
        # One line per timer (the panel doesn't wrap), so stop and pause
        # never act on a timer scrolled out of sight.
        self.call_after_refresh(keep_line_visible, self, self._selected_idx)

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
                self.app.notify(f"Paused: {project}, press r in Log to resume", timeout=3, markup=False)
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
            self.app.notify(f"Stopped: {row['project']}", timeout=2, markup=False)
        self._refresh_siblings()

    def get_selected_session(self):
        if self._sessions and self._selected_idx < len(self._sessions):
            return self._sessions[self._selected_idx]
        return None
