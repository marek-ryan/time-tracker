from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, ListView, ListItem, Static

from tt import db
from tt.config import load_colors, assign_color


class StartSessionModal(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    def __init__(self, initial_project: str | None = None) -> None:
        super().__init__()
        self._initial_project = initial_project
        self._all_projects: list[str] = []
        self._list_focused: bool = False

    def compose(self) -> ComposeResult:
        with Vertical(id="start-dialog"):
            yield Label("Start Session", id="modal-title")
            yield Label("Project", classes="field-label")
            yield Input(
                placeholder="Project name…",
                id="project-input",
                value=self._initial_project or "",
            )
            # can_focus=False so Tab skips straight to note-input
            yield ListView(id="project-list")
            yield Label("Note", classes="field-label")
            yield Input(placeholder="What are you working on?", id="note-input")
            yield Static(
                "[dim]Tab[/dim]: note field  [dim]↑↓[/dim]: pick project  "
                "[dim]Enter[/dim]: start  [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._all_projects = db.get_projects()
        self._populate_list(self._all_projects)
        # Make ListView non-focusable so Tab only cycles between the two Inputs
        lv = self.query_one("#project-list", ListView)
        lv.can_focus = False
        proj_input = self.query_one("#project-input", Input)
        proj_input.focus()

    def _populate_list(self, projects: list[str]) -> None:
        lv = self.query_one("#project-list", ListView)
        lv.clear()
        for p in projects:
            lv.append(ListItem(Label(p), name=p))

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "project-input":
            text = event.value.strip().lower()
            filtered = [p for p in self._all_projects if text in p.lower()] if text else self._all_projects
            self._populate_list(filtered)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "project-input":
            self.query_one("#note-input", Input).focus()
        elif event.input.id == "note-input":
            self._start_session()

    def on_key(self, event) -> None:
        focused = self.focused
        proj_input = self.query_one("#project-input", Input)
        lv = self.query_one("#project-list", ListView)

        # Arrow down from project input → move list highlight down
        if event.key == "down" and focused == proj_input:
            lv.action_cursor_down()
            self._sync_list_to_input()
            event.stop()
            return

        # Arrow up from project input → move list highlight up
        if event.key == "up" and focused == proj_input:
            lv.action_cursor_up()
            self._sync_list_to_input()
            event.stop()
            return

        # Enter confirms the session from anywhere
        if event.key == "enter":
            note_input = self.query_one("#note-input", Input)
            if focused == note_input or focused == proj_input:
                self._start_session()
                event.stop()

    def _sync_list_to_input(self) -> None:
        """Copy the highlighted list item into the project input."""
        lv = self.query_one("#project-list", ListView)
        highlighted = lv.highlighted_child
        if highlighted is not None and highlighted.name:
            self.query_one("#project-input", Input).value = highlighted.name

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.item.name:
            self.query_one("#project-input", Input).value = event.item.name
            self.query_one("#note-input", Input).focus()

    def _start_session(self) -> None:
        project = self.query_one("#project-input", Input).value.strip()
        note = self.query_one("#note-input", Input).value.strip() or None

        if not project:
            self.query_one("#project-input", Input).focus()
            self.app.notify("Project name required", severity="warning", timeout=2)
            return

        self.dismiss({"project": project, "note": note})

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)
