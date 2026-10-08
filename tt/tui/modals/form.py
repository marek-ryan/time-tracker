"""
Shared behavior for the dialogs that take a project and a few fields:
start, add, edit and edit timer.
"""

from __future__ import annotations

from datetime import datetime

from rich.cells import cell_len
from rich.text import Text
from textual import events, on
from textual.screen import ModalScreen
from textual.widgets import Input, Label, ListItem, ListView

from tt import db
from tt.tui.utils import clip


def _clock(ts: str) -> str:
    return f"{datetime.fromisoformat(ts).astimezone():%H:%M}"


class FormModal(ModalScreen):
    """
    A dialog whose fields scroll when the terminal is too short for
    them, so the error line and the key hint below stay on screen.

    The dialog is the `.form` container and the scrolling part its
    `.form-fields` child. Plain CSS cannot do this: an auto-height box
    with a fractional child either overflows the screen or always
    fills it, so the fields get a max height from the screen instead.
    """

    def on_resize(self, event: events.Resize) -> None:
        self.fit_fields()

    def show_error(self, message: str | Text) -> None:
        """Put a message (red, if a plain str) on the error line, or hide it when empty."""
        label = self.query_one("#error-label", Label)
        label.update(Text(message, style="red") if isinstance(message, str) else message)
        label.display = bool(message)
        # The line wraps, so the fields above give up what it takes.
        self.call_after_refresh(self.fit_fields)

    def fit_fields(self) -> None:
        """Cap the fields' height at what the screen leaves them."""
        dialog = self.query_one(".form")
        fields = self.query_one(".form-fields")
        room = self.size.height
        if dialog.styles.max_height is not None:
            room = int(dialog.styles.max_height.resolve(self.size, self.size))
        chrome = dialog.styles.gutter.height + sum(
            child.outer_size.height + child.styles.margin.height
            for child in dialog.children
            if child is not fields and child.display
        )
        fields.styles.max_height = max(3, room - chrome)


class ProjectFormModal(FormModal):
    """A form with a project input above a list of known projects to pick from."""

    # Where focus goes after a project is clicked in the list.
    AFTER_PROJECT = "#note-input"
    # Keep the list out of sight until the project is typed in or picked
    # with the arrows. The edit dialogs open on a project already chosen,
    # and a list of six left their times below the fold at 80x24.
    LIST_ON_DEMAND = False

    def __init__(self) -> None:
        super().__init__()
        self._all_projects: list[str] = []
        self._prefilled: str | None = None
        self._warned_span: tuple[datetime, datetime] | None = None

    def _load_projects(self) -> None:
        self._all_projects = db.get_projects()
        # The name the dialog opens with filters nothing: edit used to
        # open on a list of just the current project, so the arrows had
        # nowhere to go.
        self._prefilled = self.query_one("#project-input", Input).value
        self._show_projects(self._all_projects)
        lv = self.query_one("#project-list", ListView)
        # Not focusable, so Tab skips from the project input to the next field.
        lv.can_focus = False
        lv.display = not self.LIST_ON_DEMAND

    def _reveal_projects(self) -> None:
        lv = self.query_one("#project-list", ListView)
        if not lv.display:
            lv.display = True
            self.call_after_refresh(self.fit_fields)

    def _show_projects(self, projects: list[str]) -> None:
        lv = self.query_one("#project-list", ListView)
        lv.clear()
        for p in projects:
            lv.append(ListItem(Label(clip(p), markup=False), name=p))

    @on(Input.Changed, "#project-input")
    def _filter_projects(self, event: Input.Changed) -> None:
        text = event.value.strip().lower()
        if event.value == self._prefilled:
            text = ""
        else:
            self._reveal_projects()
        filtered = [p for p in self._all_projects if text in p.lower()] if text else self._all_projects
        self._show_projects(filtered)

    def _set_project(self, name: str) -> None:
        proj_input = self.query_one("#project-input", Input)
        # Quietly: a Changed here would filter the list down to the pick
        # alone, and the next arrow press would have nowhere to go.
        with proj_input.prevent(Input.Changed):
            proj_input.value = name

    def _pick_project(self, step: int) -> None:
        """Move the list highlight by one and copy the name into the input."""
        self._reveal_projects()
        lv = self.query_one("#project-list", ListView)
        if step > 0:
            lv.action_cursor_down()
        else:
            lv.action_cursor_up()
        highlighted = lv.highlighted_child
        if highlighted is not None and highlighted.name:
            self._set_project(highlighted.name)

    def _held_for_overlap(
        self,
        start: datetime,
        end: datetime,
        exclude_id: int | None = None,
        with_timers: bool = True,
    ) -> bool:
        """
        Warn about time that is already logged, the way `tt add` does.

        True on the first Enter for a span that overlaps something: the
        warning shows and the save waits for a second Enter, so the
        overlap is never saved without being seen.
        """
        sessions, timers = db.find_overlaps(start, end, exclude_id)
        if not with_timers:
            timers = []
        if not (sessions or timers) or self._warned_span == (start, end):
            return False
        self._warned_span = (start, end)
        if sessions:
            row = sessions[0]
            head, name = "Overlaps ", row["project"]
            what = f" {_clock(row['start_ts'])}–{_clock(row['end_ts'])}"
        else:
            head, name, what = "Overlaps the ", timers[0]["project"], " timer"
        more = len(sessions) + len(timers) - 1
        tail = what + (f" and {more} more" if more else "") + "."
        # The line wraps, so "Enter again to save." always shows; the name
        # is cut to keep what it overlaps on the first line with it.
        room = self.query_one(".form").content_size.width - cell_len(head + tail)
        self.show_error(Text(
            f"{head}{clip(name, max(8, room))}{tail} Enter again to save.", style="yellow"
        ))
        return True

    @on(ListView.Selected, "#project-list")
    def _project_chosen(self, event: ListView.Selected) -> None:
        if event.item.name:
            self._set_project(event.item.name)
            self.query_one(self.AFTER_PROJECT, Input).focus()
