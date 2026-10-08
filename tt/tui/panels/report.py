from __future__ import annotations

import re
from io import StringIO

from rich.console import Console as RichConsole
from rich.text import Text
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Static

from tt import db
from tt.config import load_colors
from tt.display import BAR_CHAR, BAR_MAX_WIDTH, render_daily, render_weekly, render_monthly
from tt.interactive import _get_range_for_period

VIEW_KEYS = ["day", "week", "month"]
VIEW_LABELS = {"day": "Day", "week": "Week", "month": "Month"}

# Wide enough that the renderers never wrap a line; fit_bars then makes
# each line fit the panel.
_RENDER_WIDTH = 500
# Below this many cells beside the labels, bars go on lines of their own.
_MIN_BAR = 4
# Two or more spaces after a line's text has started: the padding that
# lines the durations up in a column.
_PADDING = re.compile(r"(?<=\S) {2,}")
_GAP = re.compile(r" {2,}")


def _padding_run(line: Text) -> re.Match | None:
    runs = list(_PADDING.finditer(line.plain))
    return max(runs, key=lambda m: m.end() - m.start()) if runs else None


def _shorten(line: Text, run: re.Match, cells: int) -> Text:
    """
    Take cells off a line from the padding before its duration, down to
    two spaces, and then off the end of the name before it.

    Only the name is cut, and in cells: wide characters cut as many
    characters as cells took the indentation with them and left a bare
    "…" at the edge of the panel. A name that doesn't end on the cell
    is padded back, so the duration lands where every other line's does.
    """
    padding = min(cells, run.end() - run.start() - 2)
    line = line[:run.start()] + line[run.start() + padding:]
    cells -= padding
    if cells <= 0:
        return line
    name_end = run.start()
    gaps = list(_GAP.finditer(line.plain, 0, name_end))
    name_start = gaps[-1].end() if gaps else 0
    name = line[name_start:name_end]
    target = name.cell_len - cells
    name.truncate(max(0, target - 1))
    name.rstrip()
    name.append("…")
    name.pad_right(max(0, target - name.cell_len))
    return line[:name_start] + name + line[name_end:]


def fit_labels(lines: list[Text], width: int) -> list[Text]:
    """
    Report lines cut to width instead of wrapped.

    The renderers pad every name to the longest one, so a single long
    name made each line wider than the side panel and the duration
    wrapped at its inner space. Lines whose durations share a column
    give up the same number of cells, so the column stays straight.
    """
    columns: dict[int, int] = {}
    runs = [_padding_run(line) for line in lines]
    for line, run in zip(lines, runs):
        if run is not None:
            columns[run.end()] = max(columns.get(run.end(), 0), line.cell_len - width)
    return [
        line if run is None or columns[run.end()] <= 0 else _shorten(line, run, columns[run.end()])
        for line, run in zip(lines, runs)
    ]


def fit_bars(text: Text, width: int) -> Text:
    """
    Fit the bars at the end of report lines to the panel width.

    The renderers draw bars up to BAR_MAX_WIDTH after the label and the
    panel used to render 32 columns wide whatever its size, so bars
    wrapped wherever they fell, fullscreen included. Every bar is scaled
    by the same factor, which keeps them comparable. Where the labels
    leave no room, as in the side panel, each bar goes on its own line
    under its label and spans up to the full width.
    """
    lines = text.split("\n", allow_blank=True)
    bars = []
    for i, line in enumerate(lines):
        plain = line.plain
        length = len(plain) - len(plain.rstrip(BAR_CHAR))
        if length:
            bars.append((i, len(plain) - length, length))
    if not bars:
        return text
    room = min(width - lines[i][:label].cell_len for i, label, _ in bars)
    inline = room >= _MIN_BAR
    scale = min(1.0, (room if inline else width) / BAR_MAX_WIDTH)
    with_bar = {i: (label, length) for i, label, length in bars}
    heads = []
    for i, line in enumerate(lines):
        head = line[:with_bar[i][0]] if i in with_bar else line
        if i in with_bar and not inline:
            head.rstrip()
        heads.append(head)
    # Inline bars mean every label fits; otherwise a total can be too wide too.
    if not inline:
        heads = fit_labels(heads, width)
    for i, (head, line) in enumerate(zip(heads, lines)):
        if i not in with_bar:
            lines[i] = head
            continue
        label, length = with_bar[i]
        if not inline:
            head.append("\n")
        head.append_text(line[label:label + max(1, round(length * scale))])
        lines[i] = head
    return Text("\n").join(lines)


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

    def on_resize(self) -> None:
        # The bars are sized to the panel, which changes with the terminal
        # and with fullscreen.
        self.refresh_data()

    def set_filter(self, project: str | None) -> None:
        """Show one project only. Called by the app, which keeps the panels in step."""
        self._project_filter = project
        self.refresh_data()

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self._update_title()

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

        panel_width = self.scrollable_content_region.width or 32
        buf = StringIO()
        # color_system="standard" forces ANSI 16-color codes (e.g. \x1b[92m for bright_green)
        # which match exactly what Textual uses for its own rendering.
        # Without this, StringIO auto-detection returns None and strips all color codes.
        con = RichConsole(file=buf, width=_RENDER_WIDTH, force_terminal=True, color_system="standard")

        if period == "day":
            render_daily(rows, colors, ref_date, con=con)
        elif period == "week":
            render_weekly(rows, colors, ref_date, con=con)
        elif period == "month":
            render_monthly(rows, colors, ref_date, con=con)

        raw_output = buf.getvalue()

        content_widget = self.query_one("#report-content", Static)
        if raw_output.strip():
            content = fit_bars(Text.from_ansi(raw_output), panel_width)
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
        self.app.toggle_fullscreen(self.id)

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
