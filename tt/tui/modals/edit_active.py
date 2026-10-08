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
from tt.tui.utils import adjust_date, adjust_time, clip, day_of_week_label, parse_start, save_colors_or_warn


class EditActiveModal(ProjectFormModal):
    """Edit a running (active) session — no end time since it's still going."""

    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    AFTER_PROJECT = "#date-input"
    LIST_ON_DEMAND = True

    def __init__(self, session: sqlite3.Row) -> None:
        super().__init__()
        self._session = session
        self._start_utc = datetime.fromisoformat(session["start_ts"])
        start_local = self._start_utc.astimezone()
        self._initial_date = start_local.strftime("%Y-%m-%d")
        self._initial_start = start_local.strftime("%H:%M")

    def compose(self) -> ComposeResult:
        with Vertical(id="edit-dialog", classes="form"):
            yield Label(f"Edit Timer — {clip(self._session['project'])}", id="modal-title", markup=False)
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
                with Horizontal(classes="form-row"):
                    yield Label("Note", classes="row-label")
                    yield Input(value=self._session["note"] or "", id="note-input", placeholder="Optional note")
            yield Label("", id="error-label")
            yield Static(
                "[dim]Tab[/dim]: next  [dim]↑↓[/dim]: pick project  "
                "[dim]Enter[/dim]: save  [dim]Esc[/dim]: cancel  [dim]Ctrl+↑↓[/dim]: ±15m/±1d",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._load_projects()
        self.query_one("#project-input", Input).focus()
        date_val = self.query_one("#date-input", Input).value.strip()
        self.query_one("#date-preview", Label).update(day_of_week_label(date_val))

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "date-input":
            self.query_one("#date-preview", Label).update(day_of_week_label(event.value.strip()))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id in ("project-input", "date-input", "start-input"):
            self.focus_next()
        elif event.input.id == "note-input":
            self._save()

    def on_key(self, event) -> None:
        focused = self.focused
        proj_input = self.query_one("#project-input", Input)

        # Ctrl+Up/Down: adjust date ±1 day or time ±15min
        if isinstance(focused, Input) and focused.id in ("date-input", "start-input"):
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
                delta = None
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
        note_str = self.query_one("#note-input", Input).value.strip() or None

        if not project_str:
            self.show_error("Project name cannot be empty")
            return

        try:
            new_date = date.fromisoformat(date_str)
        except ValueError:
            self.show_error("Invalid date, use YYYY-MM-DD")
            return

        if (date_str, start_str) == (self._initial_date, self._initial_start):
            # Untouched, so the timer keeps the seconds the field hides.
            start_utc = self._start_utc
        else:
            try:
                start_utc = parse_start(new_date, start_str)
            except ValueError as e:
                self.show_error(str(e))
                return

        if start_utc > datetime.now(start_utc.tzinfo):
            self.show_error("Start time cannot be in the future")
            return
        # A start moved back over saved time counts that time twice once
        # the timer stops. Only the newly covered part is checked; running
        # timers side by side are allowed.
        if start_utc < self._start_utc and self._held_for_overlap(
            start_utc, self._start_utc, with_timers=False
        ):
            return

        new_project = project_str if project_str != self._session["project"] else None
        try:
            db.update_active_session(
                self._session["id"], start_utc, note_str, project=new_project
            )
        except ValueError as e:
            self.show_error(str(e))
            return
        if new_project:
            save_colors_or_warn(self.app, assign_color, new_project, load_colors())
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
