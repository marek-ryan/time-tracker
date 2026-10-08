from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, Static

from tt import db
from tt.config import load_colors, rename_project_color
from tt.tui.utils import clip, save_colors_or_warn


class RenameProjectModal(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    def __init__(self, project: str) -> None:
        super().__init__()
        self._project = project

    def compose(self) -> ComposeResult:
        hint_text = "[dim]Enter[/dim]: rename  [dim]Esc[/dim]: cancel"
        with Vertical(id="rename-dialog"):
            yield Label("Rename Project", id="modal-title")
            yield Label("Current name:", classes="field-label")
            yield Label(clip(self._project), classes="field-value", markup=False)
            yield Label("New name:", classes="field-label")
            yield Input(value=self._project, placeholder="New project name…", id="new-name-input")
            yield Label("", id="rename-error")
            yield Static(hint_text, id="modal-hint")

    def on_mount(self) -> None:
        self.query_one("#new-name-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "new-name-input":
            self._do_rename()

    def on_key(self, event) -> None:
        if event.key == "enter":
            self._do_rename()
            event.stop()

    def _do_rename(self) -> None:
        new_name = self.query_one("#new-name-input", Input).value.strip()
        error_label = self.query_one("#rename-error", Label)
        if not new_name:
            error_label.update("[red]Name cannot be empty[/red]")
            return
        if new_name == self._project:
            self.dismiss(None)
            return
        try:
            db.rename_project(self._project, new_name)
        except ValueError as e:
            error_label.update(Text(str(e), style="red"))
            return
        save_colors_or_warn(self.app, rename_project_color, self._project, new_name, load_colors())
        self.dismiss(new_name)

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)
