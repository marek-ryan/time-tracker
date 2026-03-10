from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, Static

from tt import db


def _parse_hhmm(time_str: str, day: datetime) -> datetime | None:
    try:
        t = datetime.strptime(time_str.strip(), "%H:%M").time()
        local_dt = datetime.combine(day.date(), t, tzinfo=day.tzinfo)
        return local_dt.astimezone(timezone.utc)
    except ValueError:
        return None


class EditSessionModal(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
        Binding("tab", "focus_next", "Next field", show=True),
    ]

    def __init__(self, session: sqlite3.Row) -> None:
        super().__init__()
        self._session = session

    def compose(self) -> ComposeResult:
        start_local = datetime.fromisoformat(self._session["start_ts"]).astimezone()
        end_local = datetime.fromisoformat(self._session["end_ts"]).astimezone()
        header = (
            f"{self._session['project']}  "
            f"{start_local.strftime('%Y-%m-%d')}"
        )
        with Vertical(id="edit-dialog"):
            yield Label(f"Edit Session — {header}", id="modal-title")
            yield Label("Start (HH:MM)", classes="field-label")
            yield Input(value=start_local.strftime("%H:%M"), id="start-input", placeholder="HH:MM")
            yield Label("End (HH:MM)", classes="field-label")
            yield Input(value=end_local.strftime("%H:%M"), id="end-input", placeholder="HH:MM")
            yield Label("Note", classes="field-label")
            yield Input(value=self._session["note"] or "", id="note-input", placeholder="Optional note")
            yield Label("", id="error-label")
            yield Static(
                "[dim]Tab[/dim]: next field  [dim]Enter[/dim]: save  [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self.query_one("#start-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id in ("start-input", "end-input"):
            self.focus_next()
        elif event.input.id == "note-input":
            self._save()

    def on_key(self, event) -> None:
        if event.key == "enter":
            self._save()
            event.stop()

    def _save(self) -> None:
        start_str = self.query_one("#start-input", Input).value
        end_str = self.query_one("#end-input", Input).value
        note_str = self.query_one("#note-input", Input).value.strip() or None
        error_label = self.query_one("#error-label", Label)

        original_start = datetime.fromisoformat(self._session["start_ts"]).astimezone()

        start_utc = _parse_hhmm(start_str, original_start)
        if start_utc is None:
            error_label.update("[red]Invalid start time — use HH:MM[/red]")
            return

        end_utc = _parse_hhmm(end_str, original_start)
        if end_utc is None:
            error_label.update("[red]Invalid end time — use HH:MM[/red]")
            return

        if end_utc <= start_utc:
            error_label.update("[red]End must be after start[/red]")
            return

        db.update_session_full(self._session["id"], start_utc, end_utc, note_str)
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
