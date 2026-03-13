from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, Static


class QuitConfirmModal(ModalScreen):
    """Ask the user to confirm quitting, with optional warning about active timers."""

    BINDINGS = [
        Binding("y", "confirm_quit", "Yes", show=True),
        Binding("n", "cancel_quit", "No", show=True),
        Binding("escape", "cancel_quit", "No", show=False),
    ]

    def __init__(self, active_count: int = 0) -> None:
        super().__init__()
        self._active_count = active_count

    def compose(self) -> ComposeResult:
        with Vertical(id="quit-dialog"):
            yield Label("Quit tt?", id="modal-title")
            if self._active_count:
                label = "timer" if self._active_count == 1 else "timers"
                yield Static(
                    f"[yellow]{self._active_count} {label} still running — they will be stopped.[/yellow]",
                    id="warning-label",
                )
            yield Static(
                "[dim]y[/dim]: quit  [dim]n / Esc[/dim]: stay",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self.focus()

    def action_confirm_quit(self) -> None:
        self.dismiss(True)

    def action_cancel_quit(self) -> None:
        self.dismiss(False)
