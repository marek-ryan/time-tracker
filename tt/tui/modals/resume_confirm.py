from __future__ import annotations

import sqlite3
from datetime import datetime

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, Static

from tt.display import fmt_duration


class ResumeConfirmModal(ModalScreen):
    BINDINGS = [
        Binding("y", "confirm", "Yes — resume", show=True),
        Binding("n", "dismiss_modal", "No", show=True),
        Binding("escape", "dismiss_modal", "Cancel", show=False),
    ]

    def __init__(self, session: sqlite3.Row) -> None:
        super().__init__()
        self._session = session

    def compose(self) -> ComposeResult:
        start_dt = datetime.fromisoformat(self._session["start_ts"]).astimezone()
        end_dt = datetime.fromisoformat(self._session["end_ts"]).astimezone()
        desc = (
            f"  {self._session['project']}  "
            f"{start_dt.strftime('%Y-%m-%d')}  "
            f"{start_dt.strftime('%H:%M')}–{end_dt.strftime('%H:%M')}  "
            f"{fmt_duration(self._session['duration_sec'])}"
        )
        with Vertical(id="resume-dialog"):
            yield Label("Resume Session?", id="modal-title")
            yield Label(desc, classes="session-row")
            yield Label("")
            yield Static(
                "[bold green]y[/bold green]: resume  [bold red]n[/bold red] / [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self.focus()

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
