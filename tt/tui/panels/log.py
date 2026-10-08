from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import datetime

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.content import Content
from textual.timer import Timer
from textual.widgets import DataTable, Input, Static
from textual.containers import Vertical

from tt import db
from tt.config import get_project_color, load_colors
from tt.display import fmt_duration
from tt.tui.utils import clip, printable

_LOG_DAYS = 90
# Typing in the / filter redraws once the keys pause for this long, not
# on every key: a rebuild of a few thousand rows takes a few hundred ms.
_SEARCH_DELAY = 0.15

Column = tuple[str, str, int]

# (key, header, width). A note column, if there is room, takes the rest.
_FULL_COLUMNS: list[Column] = [
    ("mark", " ", 1),
    ("num", "#", 4),
    ("date", "Date", 14),
    ("project", "Project", 14),
    ("start", "Start", 5),
    ("end", "End", 5),
    ("duration", "Duration", 8),
]
# For a narrow terminal: the full set showed only #, Date and Project at
# 80 columns.
_COMPACT_COLUMNS: list[Column] = [
    ("mark", " ", 1),
    ("date", "Date", 6),
    ("project", "Project", 8),
    ("start", "Start", 5),
    ("end", "End", 5),
    ("duration", "Dur", 7),
]
_NUM_COLUMN: Column = ("num", "#", 4)
_PROJECT_MAX = 14
# DataTable pads every column by a cell on each side.
_CELL_PAD = 2
# A narrower note column shows a few letters and nothing more; the note
# is in the detail bar under the table either way.
_NOTE_MIN = 10


def _cells(columns: list[Column]) -> int:
    return sum(w + _CELL_PAD for _, _, w in columns)


def _layout(width: int) -> tuple[bool, list[Column]]:
    """
    (compact, columns) for a table this many cells wide.

    The compact set hands spare width to the project name first, then
    to the # column, and only then to a note: at 100 columns names were
    cut to 7 letters and # was missing, while a note column showed a
    fragment of what the detail bar shows in full.
    """
    room = width - _cells(_FULL_COLUMNS) - _CELL_PAD
    if room >= _NOTE_MIN:
        return False, _FULL_COLUMNS + [("note", "Note", room)]
    columns = list(_COMPACT_COLUMNS)
    spare = width - _cells(columns)
    project = columns.index(("project", "Project", 8))
    grow = max(0, min(spare, _PROJECT_MAX - 8))
    columns[project] = ("project", "Project", 8 + grow)
    spare -= grow
    if spare >= _NUM_COLUMN[2] + _CELL_PAD:
        columns.insert(1, _NUM_COLUMN)
        spare -= _NUM_COLUMN[2] + _CELL_PAD
    if spare - _CELL_PAD >= _NOTE_MIN:
        columns.append(("note", "Note", spare - _CELL_PAD))
    return True, columns


class LogPanel(Vertical, can_focus=False):
    BORDER_TITLE = "[4]-Log"

    BINDINGS = [
        Binding("e", "edit_session", "Edit"),
        Binding("d", "delete_session", "Delete"),
        Binding("space", "toggle_select", "Select", show=True),
        Binding("m", "merge_sessions", "Merge"),
        Binding("r", "resume_session", "Resume"),
        Binding("y", "copy_note", "Copy note", show=True),
        Binding("f", "toggle_expand", "Expand", show=True),
        Binding("escape", "clear_selection", "Clear", show=False),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._session_ids: list[int | None] = []
        self._row_keys: dict[int, object] = {}
        self._selected_ids: set[int] = set()
        # Exact project, shared with the other panels through the app.
        self._project_filter: str | None = None
        # What was typed after "/": matches project or note, this panel only.
        self._search: str = ""
        self._filter_active: bool = False
        self._expanded: bool = False
        self._compact: bool = False
        self._layout_columns: list[Column] = []
        self._rows: list[sqlite3.Row] = []
        # What the table was last drawn from, so a poll that finds nothing
        # new leaves it alone.
        self._drawn: tuple | None = None
        self._search_timer: Timer | None = None

    def compose(self) -> ComposeResult:
        yield Input(placeholder="Filter… (Esc to clear)", id="log-filter-input")
        yield DataTable(id="log-table", cursor_type="row", zebra_stripes=False)
        yield Static("", id="log-detail-bar")

    def on_mount(self) -> None:
        self.query_one("#log-filter-input").display = False
        if not self._layout_columns:
            self._set_columns(False, _FULL_COLUMNS)
        self.refresh_data()
        self.set_interval(5, self.refresh_data)

    def on_resize(self) -> None:
        table = self.query_one(DataTable)
        # Room for the vertical scrollbar, so the rows never scroll sideways.
        width = self.content_size.width - table.styles.scrollbar_size_vertical
        if width <= 0:
            return
        layout = _layout(width)
        if layout == (self._compact, self._layout_columns):
            return
        current = self._get_current_session_id()
        self._set_columns(*layout)
        self.refresh_data()
        if current is not None and current in self._session_ids:
            table.move_cursor(row=self._session_ids.index(current))

    def _columns(self) -> list[Column]:
        return self._layout_columns

    def _width(self, key: str) -> int:
        return next((w for k, _, w in self._layout_columns if k == key), 0)

    def _set_columns(self, compact: bool, columns: list[Column]) -> None:
        self._compact = compact
        self._layout_columns = columns
        table = self.query_one(DataTable)
        table.clear(columns=True)
        for key, header, width in self._columns():
            table.add_column(header, key=key, width=width)

    def refresh_data(self) -> None:
        """Reread the log and redraw it if anything changed."""
        self._rows = db.get_sessions(_LOG_DAYS)
        self._redraw()

    def _redraw(self) -> None:
        colors = load_colors()
        state = (
            [tuple(r) for r in self._rows], colors, self._project_filter, self._search,
            frozenset(self._selected_ids), self._layout_columns,
        )
        if state == self._drawn:
            return
        self._drawn = state

        table = self.query_one(DataTable)
        prev_cursor = table.cursor_row
        prev_id = (
            self._session_ids[prev_cursor]
            if self._session_ids and prev_cursor < len(self._session_ids)
            else None
        )

        table.clear()
        self._session_ids = []
        self._row_keys = {}
        # Keep selected_ids but will be cleaned up
        valid_selected: set[int] = set()

        # Numbered before filtering: # is the `tt log` row number that
        # tt edit, delete and merge take, so it can't restart at 1.
        rows = list(enumerate(self._rows, 1))
        if self._project_filter:
            rows = [(n, r) for n, r in rows if r["project"] == self._project_filter]
        if self._search:
            needle = self._search.lower()
            rows = [
                (n, r) for n, r in rows
                if needle in r["project"].lower() or needle in (r["note"] or "").lower()
            ]

        date_format = "%a %d" if self._compact else "%a %Y-%m-%d"
        current_week: tuple[int, int] | None = None
        sep_counter = 0
        project_width = self._width("project")
        for number, row in rows:
            start_dt = datetime.fromisoformat(row["start_ts"]).astimezone()
            iso = start_dt.isocalendar()
            wk_key = (iso[0], iso[1])
            if current_week is not None and wk_key != current_week:
                self._add_separator_row(table, sep_counter)
                sep_counter += 1
            current_week = wk_key

            sid = row["id"]
            self._session_ids.append(sid)
            end_dt = datetime.fromisoformat(row["end_ts"]).astimezone()
            color = get_project_color(row["project"], colors)
            is_selected = sid in self._selected_ids
            if is_selected:
                valid_selected.add(sid)
            mark = Text("●", style="green") if is_selected else " "
            is_paused = bool(row["paused"]) if "paused" in row.keys() else False
            if is_paused:
                project_cell = Text()
                project_cell.append("⏸ ", style="yellow")
                project_cell.append(clip(row["project"], project_width - 2), style=color)
            else:
                project_cell = Text(clip(row["project"], project_width), style=color)
            cells = {
                "mark": mark,
                "num": str(number),
                "date": start_dt.strftime(date_format),
                "project": project_cell,
                "start": start_dt.strftime("%H:%M"),
                "end": end_dt.strftime("%H:%M"),
                "duration": fmt_duration(row["duration_sec"]),
                # Text, not str: a str cell is read as markup, and a note
                # with "[/x]" in it stopped the app from starting.
                "note": Text(clip(row["note"] or "", self._width("note"))),
            }
            row_key = table.add_row(
                *(cells[key] for key, _, _ in self._columns()),
                key=str(sid),
            )
            self._row_keys[sid] = row_key

        self._selected_ids = valid_selected

        # Restore cursor position
        if prev_id is not None and prev_id in self._session_ids:
            new_idx = self._session_ids.index(prev_id)
            table.move_cursor(row=new_idx)
        elif self._session_ids:
            start = max(0, min(prev_cursor, len(self._session_ids) - 1))
            target = self._next_real_row(start, +1)
            if target is None:
                target = self._next_real_row(start, -1)
            if target is not None:
                table.move_cursor(row=target)

        self._update_title()
        self._update_detail_bar()

    def _update_title(self) -> None:
        # Content is plain text; a project or search with brackets in it
        # would otherwise be parsed as markup and crash the border.
        title = "[4]-Log"
        if self._project_filter:
            title += f" · {self._project_filter}"
        if self._search:
            title += f" · /{self._search}"
        if self._expanded:
            title += " ◆"
        self.border_title = Content(title)

    def set_filter(self, project: str | None) -> None:
        """Show one project only. Called by the app, which keeps the panels in step."""
        self._project_filter = project
        self._selected_ids.clear()
        self.refresh_data()

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self._update_title()

    def _get_current_session_id(self) -> int | None:
        table = self.query_one(DataTable)
        if not self._session_ids:
            return None
        idx = table.cursor_row
        if idx < 0 or idx >= len(self._session_ids):
            return None
        return self._session_ids[idx]

    def _add_separator_row(self, table: DataTable, idx: int) -> None:
        cells = [Text("─" * width, style="dim") for _, _, width in self._columns()]
        table.add_row(*cells, key=f"__sep_{idx}__")
        self._session_ids.append(None)

    def _next_real_row(self, start: int, step: int) -> int | None:
        idx = start
        while 0 <= idx < len(self._session_ids):
            if self._session_ids[idx] is not None:
                return idx
            idx += step
        return None

    def _get_current_session(self):
        sid = self._get_current_session_id()
        if sid is None:
            return None
        return db.get_session_by_id(sid)

    def _update_detail_bar(self) -> None:
        bar = self.query_one("#log-detail-bar", Static)
        session = self._get_current_session()
        if session is None:
            bar.update("")
            return
        note = session["note"] or ""
        if note:
            bar.update(Text.assemble(("Note:", "dim"), " ", printable(note)))
        else:
            bar.update(Text("(no note)", style="dim"))

    def on_data_table_row_highlighted(self, event) -> None:
        self._update_detail_bar()

    def action_copy_note(self) -> None:
        session = self._get_current_session()
        if session is None:
            return
        note = session["note"]
        if not note:
            self.app.notify("No note to copy", severity="warning", timeout=2)
            return
        self.app.copy_to_clipboard(note)
        self.app.notify("Note copied", timeout=2)

    # ── Key handling for j/k on the table ─────────────────────────────────────

    def on_key(self, event) -> None:
        if self._expanded and event.key in ("h", "l"):
            event.stop()
            return
        table = self.query_one(DataTable)
        if event.key in ("j", "down"):
            target = self._next_real_row(table.cursor_row + 1, +1)
            if target is not None:
                table.move_cursor(row=target)
            self._update_detail_bar()
            event.stop()
        elif event.key in ("k", "up"):
            target = self._next_real_row(table.cursor_row - 1, -1)
            if target is not None:
                table.move_cursor(row=target)
            self._update_detail_bar()
            event.stop()
        elif event.key == "g":
            target = self._next_real_row(0, +1)
            if target is not None:
                table.move_cursor(row=target)
            self._update_detail_bar()
            event.stop()
        elif event.key == "G":
            if self._session_ids:
                target = self._next_real_row(len(self._session_ids) - 1, -1)
                if target is not None:
                    table.move_cursor(row=target)
            self._update_detail_bar()
            event.stop()
        elif event.key == "slash":
            self._show_filter_input()
            event.stop()

    def _show_filter_input(self) -> None:
        inp = self.query_one("#log-filter-input", Input)
        with inp.prevent(Input.Changed):
            inp.value = self._search
        inp.display = True
        self._filter_active = True
        inp.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "log-filter-input":
            # Enter keeps the filter and goes back to the rows it left.
            self._hide_filter_input()
            self._redraw()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "log-filter-input":
            self._search = event.value.strip()
            if self._search_timer is not None:
                self._search_timer.stop()
            self._search_timer = self.set_timer(_SEARCH_DELAY, self._redraw)

    def _hide_filter_input(self) -> None:
        inp = self.query_one("#log-filter-input", Input)
        inp.display = False
        self._filter_active = False
        self.query_one(DataTable).focus()

    # ── Actions ───────────────────────────────────────────────────────────────

    def action_toggle_expand(self) -> None:
        self.app.toggle_fullscreen(self.id)

    def action_toggle_select(self) -> None:
        sid = self._get_current_session_id()
        if sid is None:
            return
        table = self.query_one(DataTable)
        if sid in self._selected_ids:
            self._selected_ids.discard(sid)
            table.update_cell(str(sid), "mark", " ", update_width=False)
        else:
            self._selected_ids.add(sid)
            table.update_cell(str(sid), "mark", Text("●", style="green"), update_width=False)
        # Move cursor down after selecting (skip separators)
        target = self._next_real_row(table.cursor_row + 1, +1)
        if target is not None:
            table.move_cursor(row=target)

    def action_clear_selection(self) -> None:
        if self._filter_active:
            self._search = ""
            self._hide_filter_input()
            self._redraw()
            return
        if self._selected_ids:
            self._selected_ids.clear()
            self._redraw()
            return
        if self._search:
            self._search = ""
            self._redraw()
            return
        if self._project_filter:
            self.app.set_project_filter(None)

    def action_edit_session(self) -> None:
        session = self._get_current_session()
        if session is None:
            return
        from tt.tui.modals.edit import EditSessionModal
        self.app.push_screen(EditSessionModal(session), self._on_edit_done)

    def _on_edit_done(self, result: bool) -> None:
        if result:
            self.app.refresh_panels()

    def action_delete_session(self) -> None:
        ids_to_delete = list(self._selected_ids) if self._selected_ids else []
        if not ids_to_delete:
            sid = self._get_current_session_id()
            if sid is None:
                return
            ids_to_delete = [sid]

        sessions = [db.get_session_by_id(sid) for sid in ids_to_delete]
        sessions = [s for s in sessions if s is not None]
        if not sessions:
            return

        from tt.tui.modals.delete import DeleteConfirmModal
        self.app.push_screen(DeleteConfirmModal(sessions), self._on_delete_done)

    def _on_delete_done(self, confirmed: bool) -> None:
        if confirmed:
            self._selected_ids.clear()
            self.app.refresh_panels()

    def action_merge_sessions(self) -> None:
        if len(self._selected_ids) < 2:
            self.app.notify("Select 2+ sessions with Space to merge", severity="warning", timeout=3)
            return
        sessions = [db.get_session_by_id(sid) for sid in self._selected_ids]
        sessions = [s for s in sessions if s is not None]
        if len(sessions) < 2:
            return
        from tt.tui.modals.merge import MergeModal
        self.app.push_screen(MergeModal(sessions), self._on_merge_done)

    def _on_merge_done(self, result: bool) -> None:
        if result:
            self._selected_ids.clear()
            self.app.refresh_panels()

    def action_resume_session(self) -> None:
        session = self._get_current_session()
        if session is None:
            return
        project = session["project"]
        if any(timer["project"] == project for timer in db.get_all_active()):
            self.app.notify(f"{project} already has a running timer", severity="warning", timeout=3, markup=False)
            return
        # Paused sessions resume immediately without a confirm dialog —
        # a fresh timer starts from now; the pre-pause time stays in the log.
        if session["paused"]:
            self._resume(db.resume_paused_session, session["id"])
            return
        # Resuming reopens the session from its old start, so the gap since
        # it ended counts as work. Ask the database first whether it would
        # refuse (not the newest, ends in the future), rather than asking
        # the user about a resume that then fails.
        problem = db.resume_blocker(session["id"])
        if problem:
            self.app.notify(problem, severity="warning", timeout=3, markup=False)
            return
        self._pending_resume_id = session["id"]
        from tt.tui.modals.resume_confirm import ResumeConfirmModal
        self.app.push_screen(ResumeConfirmModal(session), self._on_resume_confirmed)

    def _on_resume_confirmed(self, confirmed: bool) -> None:
        if not confirmed:
            return
        sid = getattr(self, "_pending_resume_id", None)
        if sid is None:
            return
        self._resume(db.activate_session, sid)

    def _resume(self, resume: Callable[[int], tuple[str, datetime, int] | None], session_id: int) -> None:
        """Put a session back on the clock and redraw, or say why it can't be."""
        try:
            result = resume(session_id)
        except ValueError as e:
            self.app.notify(str(e), severity="error", timeout=4, markup=False)
            return
        if result:
            project, _, _ = result
            self.app.notify(f"Resumed: {project}", timeout=2, markup=False)
            self.app.refresh_panels()
