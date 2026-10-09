from __future__ import annotations

import sqlite3
from datetime import datetime

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.widgets import Label, Static

from tt import db
from tt.display import fmt_duration
from tt.tui.modals.form import FormModal
from tt.tui.modals.session_list import SessionListModal


class MergeModal(FormModal, SessionListModal):
    """Merge the marked sessions. The list scrolls, so the result and the keys stay in view."""

    BINDINGS = [
        Binding("enter", "confirm_merge", "Merge"),
        Binding("t", "toggle_mode", "Toggle mode"),
        Binding("escape", "dismiss_modal", "Cancel", show=True),
        Binding("j", "scroll_list(1)", "Scroll down", show=False),
        Binding("k", "scroll_list(-1)", "Scroll up", show=False),
    ]

    def __init__(self, sessions: list[sqlite3.Row]) -> None:
        super().__init__()
        self._sessions = sorted(sessions, key=lambda r: (r["start_ts"], r["id"]))
        self._ids = [r["id"] for r in self._sessions]
        self._sum_mode: bool = False

    def compose(self) -> ComposeResult:
        projects = {r["project"] for r in self._sessions}
        with Vertical(id="merge-dialog", classes="form session-dialog"):
            yield Label(f"Merge {len(self._sessions)} Sessions", id="modal-title")
            # Focused, so the arrows, PgUp / PgDn and Home / End scroll it
            # to rows below the fold; Enter and t still reach the dialog.
            with VerticalScroll(classes="form-fields"):
                for row in self._sessions:
                    yield self.session_row(row)
            if len(projects) > 1:
                yield Label(
                    "[yellow]⚠ Different projects, the merged session takes the earliest one's[/yellow]",
                    id="warning-label",
                )
            yield Label("", id="mode-label")
            yield Label("", id="merge-result")
            yield Static(
                "[dim]t[/dim]: toggle mode  [dim]Enter[/dim]: merge  [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._update_mode_label()
        self.query_one(".form-fields").focus()

    def action_scroll_list(self, step: int) -> None:
        fields = self.query_one(".form-fields", VerticalScroll)
        # From the target, not the current offset, so a key pressed while
        # an earlier scroll is still moving is not lost.
        fields.scroll_to(y=fields.scroll_target_y + step, animate=False)

    def _update_mode_label(self) -> None:
        # Only the mode in force is bold; t switches to the dim one.
        mode_label = self.query_one("#mode-label", Label)
        if self._sum_mode:
            mode_label.update("  Mode: [bold]Sum[/bold] (add durations)  /  [dim]Span[/dim]")
        else:
            mode_label.update("  Mode: [bold]Span[/bold] (min start → max end)  /  [dim]Sum[/dim]")
        self._update_result()

    def _update_result(self) -> None:
        """Show what Enter would save, or why it would be refused."""
        result = self.query_one("#merge-result", Label)
        try:
            plan = db.preview_merge(self._ids, sum_durations=self._sum_mode)
        except ValueError as e:
            result.update(Text(str(e), style="red"))
        else:
            # Merges stay within one day, so the rows above already give the date.
            start = datetime.fromisoformat(plan["start_ts"]).astimezone()
            end = datetime.fromisoformat(plan["end_ts"]).astimezone()
            result.update(Text.assemble(
                ("Result:  ", "bold"),
                (plan["project"], "bold"),
                f"  {start:%H:%M}–{end:%H:%M}  {fmt_duration(plan['duration_sec'])}",
            ))
        # A refusal can take more lines than a result; the list makes room.
        self.call_after_refresh(self.fit_fields)

    def action_toggle_mode(self) -> None:
        self._sum_mode = not self._sum_mode
        self._update_mode_label()

    def action_confirm_merge(self) -> None:
        try:
            db.merge_sessions(self._ids, sum_durations=self._sum_mode)
        except ValueError as e:
            self.query_one("#merge-result", Label).update(Text(str(e), style="red"))
            self.call_after_refresh(self.fit_fields)
            return
        self.dismiss(True)

    def action_dismiss_modal(self) -> None:
        self.dismiss(False)
