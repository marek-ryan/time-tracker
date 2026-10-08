from __future__ import annotations

from rich.cells import cell_len
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static

from tt import db
from tt.config import get_project_color, load_colors
from tt.display import fmt_duration
from tt.tui.utils import clip, keep_line_visible


class ProjectsPanel(VerticalScroll, can_focus=True):
    """Totals per project, one per line, scrolled to keep the cursor in view."""

    BORDER_TITLE = "[2]-Projects"

    BINDINGS = [
        Binding("k", "cursor_up", "Up", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        # Arrows move the cursor too, rather than scrolling it out of view.
        Binding("up", "cursor_up", "Up", show=False),
        Binding("down", "cursor_down", "Down", show=False),
        Binding("enter", "apply_filter", "Filter"),
        Binding("space", "apply_filter", "Select", show=False),
        Binding("escape", "clear_filter", "Clear", show=False),
        Binding("s", "start_for_project", "Start here", show=True),
        Binding("r", "rename_project", "Rename", show=True),
        Binding("c", "change_color", "Color", show=True),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._selected_idx: int = 0
        self._projects: list[dict] = []
        self._active_filter: str | None = None

    def compose(self) -> ComposeResult:
        yield Static("[dim]Loading…[/dim]", id="projects-content")

    def update(self, content: str | Text) -> None:
        self.query_one("#projects-content", Static).update(content)

    def on_mount(self) -> None:
        self.refresh_data()
        self.set_interval(30, self.refresh_data)

    def on_resize(self) -> None:
        self._rebuild_display()

    def refresh_data(self) -> None:
        self._projects = db.get_project_stats()
        if self._selected_idx >= len(self._projects) and self._projects:
            self._selected_idx = len(self._projects) - 1
        self._rebuild_display()

    def set_filter(self, project: str | None) -> None:
        """Mark the filtered project. Called by the app, which keeps the panels in step."""
        self._active_filter = project
        self._rebuild_display()

    def _rebuild_display(self) -> None:
        if not self._projects:
            self.update("[dim]No projects yet[/dim]")
            return

        colors = load_colors()
        # Fitted to the panel so the totals always show: only names get
        # cut, and the session counts go first when some name won't fit.
        width = self.scrollable_content_region.width or None
        rows = [
            (
                proj["project"],
                clip(proj["project"]),
                " *" if proj["project"] == self._active_filter else "",
                f"  {fmt_duration(proj['total_sec'])}",
                f"  ({proj['session_count']})",
            )
            for proj in self._projects
        ]
        show_counts = width is None or all(
            3 + cell_len(name + star + total + count) <= width for _, name, star, total, count in rows
        )
        output = Text()
        for i, (project, name, star, total, count) in enumerate(rows):
            if i > 0:
                output.append("\n")
            color = get_project_color(project, colors)
            cursor = "▸" if i == self._selected_idx else " "
            dim_or_bold = "bold" if i == self._selected_idx else "dim"
            tail = star + total + (count if show_counts else "")
            if width is not None:
                name = clip(name, max(1, width - 3 - cell_len(tail)))

            output.append(f" {cursor} ", style=dim_or_bold)
            output.append(name, style=color)
            output.append(star, style="yellow")
            output.append(total, style=dim_or_bold)
            if show_counts:
                output.append(count, style="dim")

        self.update(output)
        # One line per project (the panel doesn't wrap), so the cursor's
        # line is its index. Wait for the new content to be measured.
        self.call_after_refresh(keep_line_visible, self, self._selected_idx)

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
        self.app.set_project_filter(None if self._active_filter == project else project)

    def action_clear_filter(self) -> None:
        if self._active_filter:
            self.app.set_project_filter(None)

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
        self.app.notify(f"Renamed to: {new_name}", timeout=2, markup=False)
        if self._active_filter == old_name:
            # The filter follows the project to its new name; left on the
            # old one, the report went on showing a project that was gone.
            self.app.set_project_filter(new_name)
        self.app.refresh_panels()

    def action_change_color(self) -> None:
        project = self._get_selected_project()
        if project is None:
            return
        from tt.tui.modals.color_picker import ColorPickerModal
        self.app.push_screen(ColorPickerModal(project), self._on_color_done)

    def _on_color_done(self, color: str | None) -> None:
        if color is None:
            return
        self.app.refresh_panels()
