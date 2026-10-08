from __future__ import annotations

import sqlite3
from datetime import date, datetime

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Input, Label, ListView, Static

from tt import db
from tt.config import assign_color, load_colors
from tt.tui.modals.form import ProjectFormModal
from tt.tui.utils import (
    adjust_date,
    adjust_time,
    check_span,
    clip,
    compute_duration_label,
    day_of_week_label,
    parse_end,
    parse_start,
    save_colors_or_warn,
)


class EditSessionModal(ProjectFormModal):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    AFTER_PROJECT = "#date-input"
    LIST_ON_DEMAND = True

    def __init__(self, session: sqlite3.Row) -> None:
        super().__init__()
        self._session = session
        self._start_utc = datetime.fromisoformat(session["start_ts"])
        self._end_utc = datetime.fromisoformat(session["end_ts"])
        start_local = self._start_utc.astimezone()
        self._initial_date = start_local.strftime("%Y-%m-%d")
        self._initial_start = start_local.strftime("%H:%M")
        self._initial_end = self._end_utc.astimezone().strftime("%H:%M")

    def compose(self) -> ComposeResult:
        header = clip(self._session["project"])
        with Vertical(id="edit-dialog", classes="form"):
            yield Label(f"Edit Session — {header}", id="modal-title", markup=False)
            with VerticalScroll(classes="form-fields", can_focus=False):
                with Horizontal(classes="form-row"):
                    yield Label("Project", classes="row-label")
                    yield Input(value=self._session["project"], id="project-input", placeholder="Project name")
                yield ListView(id="project-list")
                with Horizontal(classes="form-row"):
                    yield Label("Date", classes="row-label")
                    yield Input(value=self._initial_date, id="date-input", placeholder="YYYY-MM-DD")
                    yield Label("", id="date-preview")
                with Horizontal(classes="form-row"):
                    yield Label("Start", classes="row-label")
                    yield Input(value=self._initial_start, id="start-input", placeholder="HH:MM")
                    yield Label("End", classes="row-label inline")
                    yield Input(value=self._initial_end, id="end-input", placeholder="HH:MM")
                    yield Label("", id="duration-preview")
                with Horizontal(classes="form-row"):
                    yield Label("Note", classes="row-label")
                    yield Input(value=self._session["note"] or "", id="note-input", placeholder="Optional note")
            yield Label("", id="error-label")
            yield Static(
                "[dim]Tab[/dim]: next  [dim]↑↓[/dim]: pick project  "
                "[dim]Enter[/dim]: save  [dim]Esc[/dim]: cancel  [dim]Ctrl+↑↓[/dim]: ±15m/±1d  [dim]Ctrl+Shift+↑↓[/dim]: ±1h",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._load_projects()
        self.query_one("#project-input", Input).focus()
        date_val = self.query_one("#date-input", Input).value.strip()
        self.query_one("#date-preview", Label).update(day_of_week_label(date_val))
        self._refresh_duration_preview()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "date-input":
            self.query_one("#date-preview", Label).update(day_of_week_label(event.value.strip()))
            self._refresh_duration_preview()
        elif event.input.id in ("start-input", "end-input"):
            self._refresh_duration_preview()

    def _span(self, day: date, start_str: str, end_str: str) -> tuple[datetime, datetime]:
        """
        The instants the fields stand for. A time left as it was is the
        stored one, seconds included, and is never parsed again: a session
        that ends on a later day, or in the hour the clocks repeat, has an
        end that reads earlier than its start, and re-parsing refused even
        a change to just the note. Raises ValueError with the message to show.
        """
        same_day = day.isoformat() == self._initial_date
        if same_day and start_str == self._initial_start:
            start = self._start_utc
        else:
            start = parse_start(day, start_str)
        if same_day and end_str == self._initial_end:
            end = self._end_utc
        else:
            end = parse_end(day, end_str)
        return check_span(start, end)

    def _refresh_duration_preview(self) -> None:
        values = (
            self.query_one(f"#{field}-input", Input).value for field in ("date", "start", "end")
        )
        label = compute_duration_label(*values, span=self._span)
        self.query_one("#duration-preview", Label).update(label)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        # Enter saves from any field in on_key. Saving here as well ran
        # each save twice, so an overlap warning never got to wait for a
        # second Enter.
        if event.input.id in ("project-input", "date-input", "start-input", "end-input"):
            self.focus_next()

    def on_key(self, event) -> None:
        focused = self.focused
        proj_input = self.query_one("#project-input", Input)

        # Ctrl+Up/Down: adjust date ±1 day or time ±15min
        # Ctrl+Shift+Up/Down: adjust time ±1h
        if isinstance(focused, Input) and focused.id in ("date-input", "start-input", "end-input"):
            delta = None
            if focused.id == "date-input":
                if event.key == "ctrl+up":
                    new_val = adjust_date(focused.value.strip(), 1)
                    if new_val:
                        focused.value = new_val
                    event.stop()
                    return
                elif event.key == "ctrl+down":
                    new_val = adjust_date(focused.value.strip(), -1)
                    if new_val:
                        focused.value = new_val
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
                    event.stop()
                    return

        if event.key in ("down", "up") and focused == proj_input:
            self._pick_project(1 if event.key == "down" else -1)
            event.stop()
            return

        if event.key == "enter":
            self._save()
            event.stop()

    def _save(self) -> None:
        project_str = self.query_one("#project-input", Input).value.strip()
        date_str = self.query_one("#date-input", Input).value.strip()
        start_str = self.query_one("#start-input", Input).value.strip()
        end_str = self.query_one("#end-input", Input).value.strip()
        note_str = self.query_one("#note-input", Input).value.strip() or None

        if not project_str:
            self.show_error("Project name cannot be empty")
            return

        try:
            new_date = date.fromisoformat(date_str)
        except ValueError:
            self.show_error("Invalid date, use YYYY-MM-DD")
            return

        try:
            start_utc, end_utc = self._span(new_date, start_str, end_str)
        except ValueError as e:
            self.show_error(str(e))
            return

        moved = (start_utc, end_utc) != (self._start_utc, self._end_utc)
        if moved and self._held_for_overlap(start_utc, end_utc, exclude_id=self._session["id"]):
            return

        new_project = project_str if project_str != self._session["project"] else None
        if new_project:
            save_colors_or_warn(self.app, assign_color, new_project, load_colors())

        db.update_session_full(self._session["id"], start_utc, end_utc, note_str, project=new_project)
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
