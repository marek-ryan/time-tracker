from __future__ import annotations

import sqlite3
from datetime import date, datetime

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, Static

from tt import db
from tt.config import assign_color, load_colors
from tt.tui.utils import parse_hhmm


class EditSessionModal(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    def __init__(self, session: sqlite3.Row) -> None:
        super().__init__()
        self._session = session

    def compose(self) -> ComposeResult:
        start_local = datetime.fromisoformat(self._session["start_ts"]).astimezone()
        end_local = datetime.fromisoformat(self._session["end_ts"]).astimezone()
        header = f"{self._session['project']}"
        with Vertical(id="edit-dialog"):
            yield Label(f"Edit Session — {header}", id="modal-title")
            yield Label("Project", classes="field-label")
            yield Input(value=self._session["project"], id="project-input", placeholder="Project name")
            yield Label("Date (YYYY-MM-DD)", classes="field-label")
            yield Input(value=start_local.strftime("%Y-%m-%d"), id="date-input", placeholder="YYYY-MM-DD")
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
        self.query_one("#project-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id in ("project-input", "date-input", "start-input", "end-input"):
            self.focus_next()
        elif event.input.id == "note-input":
            self._save()

    def on_key(self, event) -> None:
        if event.key == "enter":
            self._save()
            event.stop()

    def _save(self) -> None:
        project_str = self.query_one("#project-input", Input).value.strip()
        date_str = self.query_one("#date-input", Input).value.strip()
        start_str = self.query_one("#start-input", Input).value
        end_str = self.query_one("#end-input", Input).value
        note_str = self.query_one("#note-input", Input).value.strip() or None
        error_label = self.query_one("#error-label", Label)

        if not project_str:
            error_label.update("[red]Project name cannot be empty[/red]")
            return

        try:
            new_date = date.fromisoformat(date_str)
        except ValueError:
            error_label.update("[red]Invalid date — use YYYY-MM-DD[/red]")
            return

        reference_day = datetime.combine(new_date, datetime.min.time()).astimezone()

        start_utc = parse_hhmm(start_str, reference_day)
        if start_utc is None:
            error_label.update("[red]Invalid start time — use HH:MM[/red]")
            return

        end_utc = parse_hhmm(end_str, reference_day)
        if end_utc is None:
            error_label.update("[red]Invalid end time — use HH:MM[/red]")
            return

        if end_utc <= start_utc:
            error_label.update("[red]End must be after start[/red]")
            return

        # Handle project change
        new_project = project_str if project_str != self._session["project"] else None
        if new_project:
            colors = load_colors()
            assign_color(new_project, colors)

        db.update_session_full(self._session["id"], start_utc, end_utc, note_str, project=new_project)
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
