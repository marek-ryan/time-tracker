from __future__ import annotations

from io import StringIO

from rich.console import Console as RichConsole
from rich.text import Text
from textual.binding import Binding
from textual.widgets import Static

from tt import db
from tt.config import load_colors
from tt.display import render_daily, render_weekly, render_monthly
from tt.interactive import _get_range_for_period

VIEW_LABELS = {"day": "Day", "week": "Week", "month": "Month"}


class ReportPanel(Static, can_focus=True):
    BORDER_TITLE = "[3]-Report"

    BINDINGS = [
        Binding("d", "view_day", "Day", show=True),
        Binding("w", "view_week", "Week", show=True),
        Binding("m", "view_month", "Month", show=True),
        Binding("j", "older", "Older", show=False),
        Binding("k", "newer", "Newer", show=False),
        Binding("t", "today", "Today", show=False),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__("[dim]Loading...[/dim]", markup=True, **kwargs)
        self._view: str = "week"
        self._offsets: dict[str, int] = {"day": 0, "week": 0, "month": 0}
        self._project_filter: str | None = None

    def on_mount(self) -> None:
        self._update_title()
        self.refresh_data()
        self.set_interval(30, self.refresh_data)

    def set_filter(self, project: str | None) -> None:
        self._project_filter = project
        self.refresh_data()

    def _update_title(self) -> None:
        label = VIEW_LABELS[self._view]
        self.border_title = f"[3]-Report — {label}"

    def refresh_data(self) -> None:
        self._update_title()
        colors = load_colors()
        period = self._view
        offset = self._offsets[period]

        start_utc, end_utc, ref_date = _get_range_for_period(period, offset)
        rows = db.get_sessions_in_range(start_utc, end_utc)

        if self._project_filter:
            rows = [r for r in rows if r["project"] == self._project_filter]

        panel_width = self.content_size.width if self.content_size.width > 0 else 32
        buf = StringIO()
        con = RichConsole(file=buf, width=panel_width, force_terminal=True, no_color=False)

        if period == "day":
            render_daily(rows, colors, ref_date, con=con)
        elif period == "week":
            render_weekly(rows, colors, ref_date, con=con)
        elif period == "month":
            render_monthly(rows, colors, ref_date, con=con)

        raw_output = buf.getvalue()

        if raw_output.strip():
            content = Text.from_ansi(raw_output)
        else:
            content = Text("No sessions.", style="dim")

        if self._project_filter:
            prefix = Text(f"Filter: {self._project_filter}\n", style="yellow")
            final = Text()
            final.append_text(prefix)
            final.append_text(content)
            self.update(final)
        else:
            self.update(content)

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
