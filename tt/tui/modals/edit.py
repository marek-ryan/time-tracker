from __future__ import annotations

import sqlite3
from datetime import date, datetime

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, ListView, ListItem, Static

from tt import db
from tt.config import assign_color, load_colors
from tt.tui.utils import parse_hhmm, day_of_week_label, compute_duration_label, adjust_time, adjust_date


class EditSessionModal(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    def __init__(self, session: sqlite3.Row) -> None:
        super().__init__()
        self._session = session
        self._all_projects: list[str] = []

    def compose(self) -> ComposeResult:
        start_local = datetime.fromisoformat(self._session["start_ts"]).astimezone()
        end_local = datetime.fromisoformat(self._session["end_ts"]).astimezone()
        header = f"{self._session['project']}"
        with Vertical(id="edit-dialog"):
            yield Label(f"Edit Session — {header}", id="modal-title")
            yield Label("Project", classes="field-label")
            yield Input(value=self._session["project"], id="project-input", placeholder="Project name")
            yield ListView(id="project-list")
            yield Label("Date (YYYY-MM-DD)", classes="field-label")
            yield Input(value=start_local.strftime("%Y-%m-%d"), id="date-input", placeholder="YYYY-MM-DD")
            yield Label("", id="date-preview")
            yield Label("Start (HH:MM)", classes="field-label")
            yield Input(value=start_local.strftime("%H:%M"), id="start-input", placeholder="HH:MM")
            yield Label("End (HH:MM)", classes="field-label")
            yield Input(value=end_local.strftime("%H:%M"), id="end-input", placeholder="HH:MM")
            yield Label("", id="duration-preview")
            yield Label("Note", classes="field-label")
            yield Input(value=self._session["note"] or "", id="note-input", placeholder="Optional note")
            yield Label("", id="error-label")
            yield Static(
                "[dim]Tab[/dim]: next  [dim]↑↓[/dim]: pick project  "
                "[dim]Enter[/dim]: save  [dim]Esc[/dim]: cancel  [dim]Ctrl+↑↓[/dim]: ±15m/±1d  [dim]Ctrl+Shift+↑↓[/dim]: ±1h",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._all_projects = db.get_projects()
        self._populate_list(self._all_projects)
        lv = self.query_one("#project-list", ListView)
        lv.can_focus = False
        self.query_one("#project-input", Input).focus()
        date_val = self.query_one("#date-input", Input).value.strip()
        self.query_one("#date-preview", Label).update(day_of_week_label(date_val))
        self._refresh_duration_preview()

    def _populate_list(self, projects: list[str]) -> None:
        lv = self.query_one("#project-list", ListView)
        lv.clear()
        for p in projects:
            lv.append(ListItem(Label(p), name=p))

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "project-input":
            text = event.value.strip().lower()
            filtered = [p for p in self._all_projects if text in p.lower()] if text else self._all_projects
            self._populate_list(filtered)
        elif event.input.id == "date-input":
            self.query_one("#date-preview", Label).update(day_of_week_label(event.value.strip()))
        elif event.input.id in ("start-input", "end-input"):
            self._refresh_duration_preview()

    def _refresh_duration_preview(self) -> None:
        start_val = self.query_one("#start-input", Input).value.strip()
        end_val = self.query_one("#end-input", Input).value.strip()
        self.query_one("#duration-preview", Label).update(compute_duration_label(start_val, end_val))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id in ("project-input", "date-input", "start-input", "end-input"):
            self.focus_next()
        elif event.input.id == "note-input":
            self._save()

    def on_key(self, event) -> None:
        focused = self.focused
        proj_input = self.query_one("#project-input", Input)
        lv = self.query_one("#project-list", ListView)

        # Ctrl+Up/Down: adjust date ±1 day or time ±15min
        # Ctrl+Shift+Up/Down: adjust time ±1h
        if isinstance(focused, Input) and focused.id in ("date-input", "start-input", "end-input"):
            delta = None
            if focused.id == "date-input":
                if event.key == "ctrl+up":
                    new_val = adjust_date(focused.value.strip(), 1)
                    if new_val:
                        focused.value = new_val
                        self.query_one("#date-preview", Label).update(day_of_week_label(new_val))
                    event.stop()
                    return
                elif event.key == "ctrl+down":
                    new_val = adjust_date(focused.value.strip(), -1)
                    if new_val:
                        focused.value = new_val
                        self.query_one("#date-preview", Label).update(day_of_week_label(new_val))
                    event.stop()
                    return
            else:
                if event.key == "ctrl+up":
                    delta = 15
                elif event.key == "ctrl+down":
                    delta = -15
                elif event.key == "ctrl+shift+up":
                    delta = 60
                elif event.key == "ctrl+shift+down":
                    delta = -60
                if delta is not None:
                    new_val = adjust_time(focused.value.strip(), delta)
                    if new_val:
                        focused.value = new_val
                        self._refresh_duration_preview()
                    event.stop()
                    return

        if event.key == "down" and focused == proj_input:
            lv.action_cursor_down()
            self._sync_list_to_input()
            event.stop()
            return
        if event.key == "up" and focused == proj_input:
            lv.action_cursor_up()
            self._sync_list_to_input()
            event.stop()
            return

        if event.key == "enter":
            self._save()
            event.stop()

    def _sync_list_to_input(self) -> None:
        lv = self.query_one("#project-list", ListView)
        highlighted = lv.highlighted_child
        if highlighted is not None and highlighted.name:
            self.query_one("#project-input", Input).value = highlighted.name

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.item.name:
            self.query_one("#project-input", Input).value = event.item.name
            self.query_one("#date-input", Input).focus()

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

        new_project = project_str if project_str != self._session["project"] else None
        if new_project:
            colors = load_colors()
            assign_color(new_project, colors)

        db.update_session_full(self._session["id"], start_utc, end_utc, note_str, project=new_project)
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
