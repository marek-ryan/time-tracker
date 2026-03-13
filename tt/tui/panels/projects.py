from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Static

from tt import db
from tt.config import get_project_color, load_colors
from tt.display import fmt_duration


class ProjectsPanel(Static, can_focus=True):
    BORDER_TITLE = "[2]-Projects"

    BINDINGS = [
        Binding("k", "cursor_up", "Up", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("enter", "apply_filter", "Filter"),
        Binding("space", "apply_filter", "Select", show=False),
        Binding("escape", "clear_filter", "Clear", show=False),
        Binding("s", "start_for_project", "Start here", show=True),
        Binding("r", "rename_project", "Rename", show=True),
        Binding("c", "change_color", "Color", show=True),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__("[dim]Loading…[/dim]", markup=True, **kwargs)
        self._selected_idx: int = 0
        self._projects: list[dict] = []
        self._active_filter: str | None = None

    def on_mount(self) -> None:
        self.refresh_data()
        self.set_interval(30, self.refresh_data)

    def refresh_data(self) -> None:
        self._projects = db.get_project_stats()
        if self._selected_idx >= len(self._projects) and self._projects:
            self._selected_idx = len(self._projects) - 1
        self._rebuild_display()

    def set_filter(self, project: str | None) -> None:
        self._active_filter = project
        self._rebuild_display()

    def _rebuild_display(self) -> None:
        if not self._projects:
            self.update("[dim]No projects yet[/dim]")
            return

        colors = load_colors()
        lines = []
        for i, proj in enumerate(self._projects):
            name = proj["project"]
            total = fmt_duration(proj["total_sec"])
            count = proj["session_count"]
            color = get_project_color(name, colors)
            cursor = "▸" if i == self._selected_idx else " "
            is_selected = i == self._selected_idx
            filter_mark = " [yellow]*[/yellow]" if name == self._active_filter else ""
            line = (
                f"[{'bold' if is_selected else 'dim'}]{cursor}[/{'bold' if is_selected else 'dim'}]"
                f" [{color}]{name}[/{color}]{filter_mark}"
                f"  [{'bold' if is_selected else 'dim'}]{total}[/{'bold' if is_selected else 'dim'}]"
                f"  [dim]({count})[/dim]"
            )
            lines.append(line)
        self.update("\n".join(lines))

    def _get_selected_project(self) -> str | None:
        if self._projects and self._selected_idx < len(self._projects):
            return self._projects[self._selected_idx]["project"]
        return None

    def action_cursor_up(self) -> None:
        if self._projects:
            self._selected_idx = max(0, self._selected_idx - 1)
            self._rebuild_display()

    def action_cursor_down(self) -> None:
        if self._projects:
            self._selected_idx = min(len(self._projects) - 1, self._selected_idx + 1)
            self._rebuild_display()

    def action_apply_filter(self) -> None:
        project = self._get_selected_project()
        if project is None:
            return
        self._active_filter = None if self._active_filter == project else project
        self._rebuild_display()
        from tt.tui.panels.log import LogPanel
        from tt.tui.panels.report import ReportPanel
        self.app.query_one(LogPanel).set_filter(self._active_filter)
        self.app.query_one(ReportPanel).set_filter(self._active_filter)

    def action_clear_filter(self) -> None:
        if self._active_filter:
            self._active_filter = None
            self._rebuild_display()
            from tt.tui.panels.log import LogPanel
            from tt.tui.panels.report import ReportPanel
            self.app.query_one(LogPanel).set_filter(None)
            self.app.query_one(ReportPanel).set_filter(None)

    def action_start_for_project(self) -> None:
        project = self._get_selected_project()
        from tt.tui.modals.start import StartSessionModal
        self.app.push_screen(StartSessionModal(initial_project=project), self.app._on_session_started)

    def action_rename_project(self) -> None:
        project = self._get_selected_project()
        if project is None:
            return
        self._renaming_project = project
        from tt.tui.modals.rename import RenameProjectModal
        self.app.push_screen(RenameProjectModal(project), self._on_rename_done)

    def _on_rename_done(self, new_name: str | None) -> None:
        if new_name is None:
            return
        old_name = getattr(self, "_renaming_project", None)
        if hasattr(self, "_active_filter") and self._active_filter == old_name:
            self._active_filter = None
            from tt.tui.panels.log import LogPanel
            self.app.query_one(LogPanel).set_filter(None)
        self.app.notify(f"Renamed to: {new_name}", timeout=2)
        self.refresh_data()
        from tt.tui.panels.log import LogPanel
        from tt.tui.panels.report import ReportPanel
        try:
            self.app.query_one(LogPanel).refresh_data()
            self.app.query_one(ReportPanel).refresh_data()
        except Exception:
            pass

    def action_change_color(self) -> None:
        project = self._get_selected_project()
        if project is None:
            return
        from tt.tui.modals.color_picker import ColorPickerModal
        self.app.push_screen(ColorPickerModal(project), self._on_color_done)

    def _on_color_done(self, color: str | None) -> None:
        if color is None:
            return
        self.refresh_data()
        from tt.tui.panels.log import LogPanel
        from tt.tui.panels.report import ReportPanel
        try:
            self.app.query_one(LogPanel).refresh_data()
            self.app.query_one(ReportPanel).refresh_data()
        except Exception:
            pass
