from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Label, Static

from tt.display import fmt_duration
from tt.tui.modals.session_list import SessionListModal


class ResumeConfirmModal(SessionListModal):
    BINDINGS = [
        Binding("y", "confirm", "Yes — resume", show=True),
        Binding("n", "dismiss_modal", "No", show=True),
        Binding("escape", "dismiss_modal", "Cancel", show=False),
    ]

    def __init__(self, session: sqlite3.Row) -> None:
        super().__init__()
        self._session = session

    def compose(self) -> ComposeResult:
        end_dt = datetime.fromisoformat(self._session["end_ts"])
        # The timer picks up from the session's start, so the break since
        # it ended is counted as work. Say how much before anyone agrees.
        gap = max(0.0, (datetime.now(timezone.utc) - end_dt).total_seconds())
        with Vertical(id="resume-dialog", classes="session-dialog"):
            yield Label("Resume Session?", id="modal-title")
            yield self.session_row(self._session)
            yield Label(
                f"[yellow]The {fmt_duration(gap)} since it ended will count as work.[/yellow]",
                id="warning-label",
            )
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
