from __future__ import annotations

from datetime import date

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
    compute_duration_label,
    day_of_week_label,
    parse_span,
    save_colors_or_warn,
)


class AddSessionModal(ProjectFormModal):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
    ]

    AFTER_PROJECT = "#date-input"

    def compose(self) -> ComposeResult:
        with Vertical(id="add-dialog", classes="form"):
            yield Label("Add Past Session", id="modal-title")
            with VerticalScroll(classes="form-fields", can_focus=False):
                with Horizontal(classes="form-row"):
                    yield Label("Project", classes="row-label")
                    yield Input(placeholder="Project name...", id="project-input")
                yield ListView(id="project-list")
                with Horizontal(classes="form-row"):
                    yield Label("Date", classes="row-label")
                    yield Input(value=date.today().isoformat(), id="date-input", placeholder="YYYY-MM-DD")
                    yield Label("", id="date-preview")
                with Horizontal(classes="form-row"):
                    yield Label("Start", classes="row-label")
                    yield Input(id="start-input", placeholder="09:00")
                    yield Label("End", classes="row-label inline")
                    yield Input(id="end-input", placeholder="17:00")
                    yield Label("", id="duration-preview")
                with Horizontal(classes="form-row"):
                    yield Label("Note", classes="row-label")
                    yield Input(id="note-input", placeholder="Optional note")
            yield Label("", id="error-label")
            yield Static(
                "[dim]Tab[/dim]: next  [dim]Enter[/dim]: save  [dim]Esc[/dim]: cancel  [dim]Ctrl+↑↓[/dim]: ±15m/±1d  [dim]Ctrl+Shift+↑↓[/dim]: ±1h",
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
            self._refresh_duration_preview()
        elif event.input.id in ("start-input", "end-input"):
            self._refresh_duration_preview()

    def _refresh_duration_preview(self) -> None:
        date_val = self.query_one("#date-input", Input).value
        start_val = self.query_one("#start-input", Input).value
        end_val = self.query_one("#end-input", Input).value
        self.query_one("#duration-preview", Label).update(compute_duration_label(date_val, start_val, end_val))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        # Enter saves only here. on_key saving as well ran each save twice,
        # so an overlap warning never got to wait for a second Enter.
        if event.input.id in ("project-input", "date-input", "start-input", "end-input"):
            self.focus_next()
        elif event.input.id == "note-input":
            self._save()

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

    def _save(self) -> None:
        project = self.query_one("#project-input", Input).value.strip()
        date_str = self.query_one("#date-input", Input).value.strip()
        start_str = self.query_one("#start-input", Input).value.strip()
        end_str = self.query_one("#end-input", Input).value.strip()
        note_str = self.query_one("#note-input", Input).value.strip() or None

        if not project:
            self.show_error("Project name required")
            self.query_one("#project-input", Input).focus()
            return

        try:
            new_date = date.fromisoformat(date_str)
        except ValueError:
            self.show_error("Invalid date, use YYYY-MM-DD")
            return

        try:
            start_utc, end_utc = parse_span(new_date, start_str, end_str)
        except ValueError as e:
            self.show_error(str(e))
            return

        if self._held_for_overlap(start_utc, end_utc):
            return
        save_colors_or_warn(self.app, assign_color, project, load_colors())
        db.add_session(project, start_utc, end_utc, note=note_str)
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
