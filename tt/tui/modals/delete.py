from __future__ import annotations

import sqlite3
from datetime import datetime

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, Static

from tt import db
from tt.display import fmt_duration


class DeleteConfirmModal(ModalScreen):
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
        with Vertical(id="delete-dialog"):
            yield Label(title, id="modal-title")
            for row in self._sessions[:10]:
                start_dt = datetime.fromisoformat(row["start_ts"]).astimezone()
                end_dt = datetime.fromisoformat(row["end_ts"]).astimezone()
                desc = (
                    f"  {row['project']}  "
                    f"{start_dt.strftime('%Y-%m-%d')}  "
                    f"{start_dt.strftime('%H:%M')}–{end_dt.strftime('%H:%M')}  "
                    f"{fmt_duration(row['duration_sec'])}"
                )
                yield Label(desc, classes="session-row")
            if count > 10:
                yield Label(f"  … and {count - 10} more", classes="session-row")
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
