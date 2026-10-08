from __future__ import annotations

import sqlite3

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Label, Static

from tt import db
from tt.tui.modals.session_list import SessionListModal


class DeleteConfirmModal(SessionListModal):
    BINDINGS = [
        Binding("y", "confirm", "Yes — delete"),
        Binding("n", "dismiss_modal", "No — cancel"),
        Binding("escape", "dismiss_modal", "Cancel", show=False),
    ]

    def __init__(self, sessions: list[sqlite3.Row]) -> None:
        super().__init__()
        self._sessions = sessions

    def compose(self) -> ComposeResult:
        count = len(self._sessions)
        title = f"Delete {'session' if count == 1 else f'{count} sessions'}?"
        with Vertical(id="delete-dialog", classes="session-dialog"):
            yield Label(title, id="modal-title")
            for row in self._sessions[:10]:
                yield self.session_row(row)
            if count > 10:
                yield Label(f"  … and {count - 10} more", classes="session-more")
            yield Label("")
            yield Static(
                "[bold green]y[/bold green]: confirm  [bold red]n[/bold red] / [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self.focus()

    def action_confirm(self) -> None:
        for row in self._sessions:
            db.delete_session(row["id"])
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
