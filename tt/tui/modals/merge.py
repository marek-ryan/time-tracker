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


class MergeModal(ModalScreen):
    BINDINGS = [
        Binding("enter", "confirm_merge", "Merge"),
        Binding("t", "toggle_mode", "Toggle mode"),
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    def __init__(self, session_a: sqlite3.Row, session_b: sqlite3.Row) -> None:
        super().__init__()
        self._a = session_a
        self._b = session_b
        self._sum_mode: bool = False

    def compose(self) -> ComposeResult:
        cross_project = self._a["project"] != self._b["project"]
        with Vertical(id="merge-dialog"):
            yield Label("Merge Sessions", id="modal-title")
            for row in (self._a, self._b):
                start_dt = datetime.fromisoformat(row["start_ts"]).astimezone()
                end_dt = datetime.fromisoformat(row["end_ts"]).astimezone()
                yield Label(
                    f"  {row['project']}  "
                    f"{start_dt.strftime('%H:%M')}–{end_dt.strftime('%H:%M')}  "
                    f"{fmt_duration(row['duration_sec'])}",
                    classes="session-row",
                )
            if cross_project:
                yield Label(
                    "[yellow]⚠ Different projects — merged session uses earlier project[/yellow]",
                    id="warning-label",
                )
            yield Label("", id="mode-label")
            yield Static(
                "[dim]t[/dim]: toggle mode  [dim]Enter[/dim]: merge  [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._update_mode_label()
        self.focus()

    def _update_mode_label(self) -> None:
        mode_label = self.query_one("#mode-label", Label)
        if self._sum_mode:
            mode_label.update("  Mode: [bold]Sum[/bold] (add durations)  /  Span")
        else:
            mode_label.update("  Mode: Span (min start → max end)  /  [bold]Sum[/bold]")

    def action_toggle_mode(self) -> None:
        self._sum_mode = not self._sum_mode
        self._update_mode_label()

    def action_confirm_merge(self) -> None:
        db.merge_sessions(self._a["id"], self._b["id"], sum_durations=self._sum_mode)
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
