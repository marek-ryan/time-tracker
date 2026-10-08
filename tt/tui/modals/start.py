from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Input, Label, ListView, Static

from tt.tui.modals.form import ProjectFormModal


class StartSessionModal(ProjectFormModal):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    def __init__(self, initial_project: str | None = None) -> None:
        super().__init__()
        self._initial_project = initial_project

    def compose(self) -> ComposeResult:
        with Vertical(id="start-dialog", classes="form"):
            yield Label("Start Session", id="modal-title")
            with VerticalScroll(classes="form-fields", can_focus=False):
                with Horizontal(classes="form-row"):
                    yield Label("Project", classes="row-label")
                    yield Input(
                        placeholder="Project name…",
                        id="project-input",
                        value=self._initial_project or "",
                    )
                yield ListView(id="project-list")
                with Horizontal(classes="form-row"):
                    yield Label("Note", classes="row-label")
                    yield Input(placeholder="What are you working on?", id="note-input")
            yield Static(
                "[dim]Tab[/dim]: note field  [dim]↑↓[/dim]: pick project  "
                "[dim]Enter[/dim]: start  [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._load_projects()
        self.query_one("#project-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "project-input":
            self.query_one("#note-input", Input).focus()
        elif event.input.id == "note-input":
            self._start_session()

    def on_key(self, event) -> None:
        focused = self.focused
        proj_input = self.query_one("#project-input", Input)

        if event.key in ("down", "up") and focused == proj_input:
            self._pick_project(1 if event.key == "down" else -1)
            event.stop()
            return

        # Enter confirms the session from anywhere
        if event.key == "enter":
            note_input = self.query_one("#note-input", Input)
            if focused == note_input or focused == proj_input:
                self._start_session()
                event.stop()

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
