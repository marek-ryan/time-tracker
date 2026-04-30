from __future__ import annotations

from datetime import datetime

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import DataTable, Input, Static
from textual.containers import Vertical

from tt import db
from tt.config import get_project_color, load_colors
from tt.display import fmt_duration

_LOG_DAYS = 90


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
        self._project_filter: str | None = None
        self._filter_active: bool = False
        self._expanded: bool = False

    def compose(self) -> ComposeResult:
        yield Input(placeholder="Filter… (Esc to clear)", id="log-filter-input")
        yield DataTable(id="log-table", cursor_type="row", zebra_stripes=False)
        yield Static("", id="log-detail-bar")

    def on_mount(self) -> None:
        self.query_one("#log-filter-input").display = False
        table = self.query_one(DataTable)
        table.add_column(" ", key="mark", width=2)
        table.add_column("#", key="num", width=4)
        table.add_column("Date", key="date", width=15)
        table.add_column("Project", key="project", width=14)
        table.add_column("Start", key="start", width=6)
        table.add_column("End", key="end", width=6)
        table.add_column("Duration", key="duration", width=9)
        table.add_column("Note", key="note")
        self.refresh_data()
        self.set_interval(5, self.refresh_data)

    def refresh_data(self) -> None:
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

        colors = load_colors()
        rows = db.get_sessions(_LOG_DAYS, project=self._project_filter)

        current_week: tuple[int, int] | None = None
        sep_counter = 0
        for i, row in enumerate(rows, 1):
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
                project_cell.append(row["project"], style=color)
            else:
                project_cell = Text(row["project"], style=color)
            row_key = table.add_row(
                mark,
                str(i),
                start_dt.strftime("%a %Y-%m-%d"),
                project_cell,
                start_dt.strftime("%H:%M"),
                end_dt.strftime("%H:%M"),
                fmt_duration(row["duration_sec"]),
                (row["note"] or "")[:40],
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

        # Update border title (plain text — border_title markup is fragile in Textual 8)
        expand_indicator = " ◆" if self._expanded else ""
        if self._project_filter:
            self.border_title = f"[4]-Log · {self._project_filter}{expand_indicator}"
        else:
            self.border_title = f"[4]-Log{expand_indicator}"

        self._update_detail_bar()

    def set_filter(self, project: str | None) -> None:
        self._project_filter = project
        self._selected_ids.clear()
        self.refresh_data()

    def _get_current_session_id(self) -> int | None:
        table = self.query_one(DataTable)
        if not self._session_ids:
            return None
        idx = table.cursor_row
        if idx < 0 or idx >= len(self._session_ids):
            return None
        return self._session_ids[idx]

    def _add_separator_row(self, table: DataTable, idx: int) -> None:
        widths = [2, 4, 15, 14, 6, 6, 9, 40]
        cells = [Text("─" * w, style="dim") for w in widths]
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
            bar.update(f"[dim]Note:[/dim] {note}")
        else:
            bar.update("[dim](no note)[/dim]")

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
        inp.display = True
        self._filter_active = True
        inp.focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "log-filter-input":
            text = event.value.strip()
            self._project_filter = text if text else None
            self._hide_filter_input()
            self.refresh_data()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "log-filter-input":
            text = event.value.strip()
            self._project_filter = text if text else None
            self.refresh_data()

    def _hide_filter_input(self) -> None:
        inp = self.query_one("#log-filter-input", Input)
        inp.display = False
        inp.value = ""
        self._filter_active = False
        self.query_one(DataTable).focus()

    # ── Actions ───────────────────────────────────────────────────────────────

    def action_toggle_expand(self) -> None:
        self._expanded = not self._expanded
        self._apply_expand_state()
        self.refresh_data()

    def _apply_expand_state(self) -> None:
        try:
            left_col = self.app.query_one("#left-column")
        except Exception:
            return
        left_col.display = not self._expanded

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
            self._project_filter = None
            self._hide_filter_input()
            self.refresh_data()
            return
        if self._selected_ids:
            self._selected_ids.clear()
            self.refresh_data()
            return
        # Clear project filter
        if self._project_filter:
            self._project_filter = None
            self.refresh_data()
            from tt.tui.panels.projects import ProjectsPanel
            self.app.query_one(ProjectsPanel).set_filter(None)

    def action_edit_session(self) -> None:
        session = self._get_current_session()
        if session is None:
            return
        from tt.tui.modals.edit import EditSessionModal
        self.app.push_screen(EditSessionModal(session), self._on_edit_done)

    def _on_edit_done(self, result: bool) -> None:
        if result:
            self.refresh_data()
            from tt.tui.panels.report import ReportPanel
            from tt.tui.panels.projects import ProjectsPanel
            self.app.query_one(ReportPanel).refresh_data()
            self.app.query_one(ProjectsPanel).refresh_data()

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
            self.refresh_data()
            from tt.tui.panels.projects import ProjectsPanel
            from tt.tui.panels.report import ReportPanel
            self.app.query_one(ProjectsPanel).refresh_data()
            self.app.query_one(ReportPanel).refresh_data()

    def action_merge_sessions(self) -> None:
        if len(self._selected_ids) < 2:
            self.app.notify("Select 2+ sessions with Space to merge", severity="warning", timeout=3)
            return
        ids = list(self._selected_ids)
        sessions = [db.get_session_by_id(sid) for sid in ids[:2]]
        sessions = [s for s in sessions if s is not None]
        if len(sessions) < 2:
            return
        from tt.tui.modals.merge import MergeModal
        self.app.push_screen(MergeModal(sessions[0], sessions[1]), self._on_merge_done)

    def _on_merge_done(self, result: bool) -> None:
        if result:
            self._selected_ids.clear()
            self.refresh_data()
            from tt.tui.panels.projects import ProjectsPanel
            from tt.tui.panels.report import ReportPanel
            self.app.query_one(ProjectsPanel).refresh_data()
            self.app.query_one(ReportPanel).refresh_data()

    def action_resume_session(self) -> None:
        session = self._get_current_session()
        if session is None:
            return
        # Paused sessions resume immediately without a confirm dialog —
        # a fresh timer starts from now; the pre-pause time stays in the log.
        if session["paused"]:
            result = db.resume_paused_session(session["id"])
            if result:
                project, _, _ = result
                self.app.notify(f"Resumed: {project}", timeout=2)
                self.refresh_data()
                from tt.tui.panels.timers import TimersPanel
                from tt.tui.panels.projects import ProjectsPanel
                self.app.query_one(TimersPanel).refresh_data()
                self.app.query_one(ProjectsPanel).refresh_data()
            return
        # Regular (non-paused) sessions use the existing confirm modal.
        self._pending_resume_id = session["id"]
        from tt.tui.modals.resume_confirm import ResumeConfirmModal
        self.app.push_screen(ResumeConfirmModal(session), self._on_resume_confirmed)

    def _on_resume_confirmed(self, confirmed: bool) -> None:
        if not confirmed:
            return
        sid = getattr(self, "_pending_resume_id", None)
        if sid is None:
            return
        result = db.activate_session(sid)
        if result:
            project, _, _ = result
            self.app.notify(f"Resumed: {project}", timeout=2)
            self.refresh_data()
            from tt.tui.panels.timers import TimersPanel
            self.app.query_one(TimersPanel).refresh_data()
