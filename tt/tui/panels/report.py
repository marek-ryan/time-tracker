from __future__ import annotations

from io import StringIO

from rich.console import Console as RichConsole
from rich.text import Text
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static

from tt import db
from tt.config import load_colors
from tt.display import render_daily, render_weekly, render_monthly
from tt.interactive import _get_range_for_period

VIEW_KEYS = ["day", "week", "month"]
VIEW_LABELS = {"day": "Day", "week": "Week", "month": "Month"}


class ReportPanel(VerticalScroll, can_focus=True):
    BORDER_TITLE = "[3]-Report"

    BINDINGS = [
        Binding("d", "view_day", "Day", show=True),
        Binding("w", "view_week", "Week", show=True),
        Binding("m", "view_month", "Month", show=True),
        Binding("j", "older", "Older", show=False),
        Binding("k", "newer", "Newer", show=False),
        Binding("t", "today", "Today", show=False),
        Binding("f", "toggle_expand", "Expand", show=True),
        Binding("up", "scroll_up", "Scroll↑", show=False),
        Binding("down", "scroll_down", "Scroll↓", show=False),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._view: str = "week"
        self._offsets: dict[str, int] = {"day": 0, "week": 0, "month": 0}
        self._project_filter: str | None = None
        self._expanded: bool = False

    def compose(self):
        yield Static("[dim]Loading...[/dim]", id="report-content")

    def on_mount(self) -> None:
        self._update_title()
        self.refresh_data()
        self.set_interval(30, self.refresh_data)

    def set_filter(self, project: str | None) -> None:
        self._project_filter = project
        self.refresh_data()

    def _update_title(self) -> None:
        label = VIEW_LABELS[self._view]
        expand_indicator = " ◆" if self._expanded else ""
        self.border_title = f"[3]-Report — {label}{expand_indicator}"

    def refresh_data(self) -> None:
        self._update_title()
        colors = load_colors()
        period = self._view
        offset = self._offsets[period]

        start_utc, end_utc, ref_date = _get_range_for_period(period, offset)
        rows = db.get_sessions_overlapping_range(start_utc, end_utc)

        if self._project_filter:
            rows = [r for r in rows if r["project"] == self._project_filter]

        panel_width = self.content_size.width if self.content_size.width > 0 else 32
        buf = StringIO()
        # color_system="standard" forces ANSI 16-color codes (e.g. \x1b[92m for bright_green)
        # which match exactly what Textual uses for its own rendering.
        # Without this, StringIO auto-detection returns None and strips all color codes.
        con = RichConsole(file=buf, width=panel_width, force_terminal=True, color_system="standard")

        if period == "day":
            render_daily(rows, colors, ref_date, con=con)
        elif period == "week":
            render_weekly(rows, colors, ref_date, con=con)
        elif period == "month":
            render_monthly(rows, colors, ref_date, con=con)

        raw_output = buf.getvalue()

        content_widget = self.query_one("#report-content", Static)
        if raw_output.strip():
            content = Text.from_ansi(raw_output)
        else:
            content = Text("No sessions.", style="dim")

        if self._project_filter:
            prefix = Text(f"Filter: {self._project_filter}\n", style="yellow")
            final = Text()
            final.append_text(prefix)
            final.append_text(content)
            content_widget.update(final)
        else:
            content_widget.update(content)

    # ── View switching ────────────────────────────────────────────
    def action_view_day(self) -> None:
        self._view = "day"
        self.refresh_data()

    def action_view_week(self) -> None:
        self._view = "week"
        self.refresh_data()

    def action_view_month(self) -> None:
        self._view = "month"
        self.refresh_data()

    # ── Period navigation ─────────────────────────────────────────
    def action_older(self) -> None:
        self._offsets[self._view] -= 1
        self.refresh_data()

    def action_newer(self) -> None:
        if self._offsets[self._view] < 0:
            self._offsets[self._view] += 1
            self.refresh_data()

    def action_today(self) -> None:
        if self._offsets[self._view] != 0:
            self._offsets[self._view] = 0
            self.refresh_data()

    # ── Expand / collapse ─────────────────────────────────────────
    def action_toggle_expand(self) -> None:
        self._expanded = not self._expanded
        self._apply_expand_state()
        self._update_title()
        self.refresh_data()

    def _apply_expand_state(self) -> None:
        from tt.tui.panels.timers import TimersPanel
        from tt.tui.panels.projects import ProjectsPanel
        from tt.tui.panels.log import LogPanel
        try:
            timers = self.app.query_one(TimersPanel)
            projects = self.app.query_one(ProjectsPanel)
            log = self.app.query_one(LogPanel)
            left_col = self.app.query_one("#left-column")
        except Exception:
            return

        if self._expanded:
            timers.display = False
            projects.display = False
            log.display = False
            left_col.styles.width = "1fr"
        else:
            timers.display = True
            projects.display = True
            log.display = True
            left_col.styles.width = 36

    # ── h/l cycle views in expanded mode ─────────────────────────
    def on_key(self, event) -> None:
        if not self._expanded:
            return
        if event.key == "h":
            idx = VIEW_KEYS.index(self._view)
            self._view = VIEW_KEYS[(idx - 1) % len(VIEW_KEYS)]
            self.refresh_data()
            event.stop()
        elif event.key == "l":
            idx = VIEW_KEYS.index(self._view)
            self._view = VIEW_KEYS[(idx + 1) % len(VIEW_KEYS)]
            self.refresh_data()
            event.stop()
