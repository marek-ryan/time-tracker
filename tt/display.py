from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Sequence

from rich.cells import cell_len
from rich.console import Console
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from tt.config import get_project_color
from tt.time_utils import split_session_by_day

console = Console()

BAR_MAX_WIDTH = 30
BAR_CHAR = "█"


def fmt_duration(seconds: float) -> str:
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h}h {m:02d}m"
    if m > 0:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def fmt_hms(seconds: float) -> str:
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def make_bar(value: float, max_value: float, color: str) -> Text:
    if max_value <= 0:
        width = 0
    else:
        width = max(1, round((value / max_value) * BAR_MAX_WIDTH))
    bar = Text(BAR_CHAR * width, style=color)
    return bar


def to_local(dt: datetime) -> datetime:
    return dt.astimezone()


def _pad(text: str, width: int) -> str:
    # By cells, not characters: a CJK character takes two.
    return text + " " * max(0, width - cell_len(text))


def _name_width(projects: Iterable[str]) -> int:
    return max(cell_len(p) for p in projects) + 2


def render_log(rows: list[sqlite3.Row], colors: dict[str, str]) -> None:
    if not rows:
        console.print("[dim]No sessions found.[/dim]")
        return

    has_notes = any(row["note"] for row in rows)
    num_w = max(len(str(len(rows))), 1)
    proj_w = max(max((cell_len(row["project"]) for row in rows), default=0), len("Project"))
    dur_w = max(max((len(fmt_duration(row["duration_sec"])) for row in rows), default=0), len("Duration"))

    def _make_table(show_header: bool) -> Table:
        t = Table(show_header=show_header, header_style="bold", box=None, padding=(0, 2))
        t.add_column("#", style="dim", justify="right", width=num_w)
        t.add_column("Date", style="dim", width=14)
        t.add_column("Project", width=proj_w)
        t.add_column("Start", width=5)
        t.add_column("End", width=5)
        t.add_column("Duration", justify="right", width=dur_w)
        if has_notes:
            t.add_column("Note", style="dim")
        return t

    table = _make_table(show_header=True)
    current_week: tuple[int, int] | None = None

    for i, row in enumerate(rows, 1):
        start_dt = to_local(datetime.fromisoformat(row["start_ts"]))
        end_dt = to_local(datetime.fromisoformat(row["end_ts"]))
        iso = start_dt.isocalendar()
        wk_key = (iso[0], iso[1])

        if current_week is not None and wk_key != current_week:
            console.print(table)
            console.print(Rule(style="dim"))
            table = _make_table(show_header=False)
        current_week = wk_key

        project = row["project"]
        color = get_project_color(project, colors)
        row_data = [
            str(i),
            start_dt.strftime("%a %Y-%m-%d"),
            Text(project, style=color),
            start_dt.strftime("%H:%M"),
            end_dt.strftime("%H:%M"),
            fmt_duration(row["duration_sec"]),
        ]
        if has_notes:
            # Text, not str: a str cell is parsed as markup and "[/x]" in a note crashes.
            row_data.append(Text(row["note"] or ""))
        table.add_row(*row_data)

    console.print(table)


def render_daily(rows: list[sqlite3.Row], colors: dict[str, str], date: datetime, con: Console | None = None) -> None:
    c = con or console
    local_date = to_local(date).date()
    by_project: dict[str, float] = defaultdict(float)
    for row in rows:
        for day, secs in split_session_by_day(row["start_ts"], row["end_ts"], row["duration_sec"]):
            if day == local_date:
                by_project[row["project"]] += secs

    day_label = to_local(date).strftime("%A, %Y-%m-%d")
    c.print(f"\n[bold]{day_label}[/bold]")

    if not by_project:
        c.print("[dim]  No sessions.[/dim]")
        return

    max_val = max(by_project.values())
    total = sum(by_project.values())
    proj_col_w = _name_width(by_project)

    for project, secs in sorted(by_project.items(), key=lambda x: -x[1]):
        color = get_project_color(project, colors)
        bar = make_bar(secs, max_val, color)
        dur = fmt_duration(secs)
        label = Text(f"  {_pad(project, proj_col_w)}", style=color)
        line = Text()
        line.append_text(label)
        line.append(f"  {dur:<10}  ")
        line.append_text(bar)
        c.print(line)

    c.print(f"  {_pad('Total', proj_col_w)}  {fmt_duration(total)}")
    c.print()


def render_weekly(rows: list[sqlite3.Row], colors: dict[str, str], week_start: datetime, con: Console | None = None) -> None:
    c = con or console
    # Local dates: in UTC a local Monday midnight east of Greenwich is still Sunday.
    week_start_date = to_local(week_start).date()
    week_end_date = week_start_date + timedelta(days=6)
    header = (
        f"Week {week_start_date.isocalendar()[1]} "
        f"({week_start_date.strftime('%b %d')} - {week_end_date.strftime('%b %d')})"
    )
    c.print(f"\n[bold]{header}[/bold]\n")

    # day -> project -> secs
    day_project: dict[int, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    project_total: dict[str, float] = defaultdict(float)

    for row in rows:
        for day, secs in split_session_by_day(row["start_ts"], row["end_ts"], row["duration_sec"]):
            day_offset = (day - week_start_date).days
            if 0 <= day_offset <= 6:
                day_project[day_offset][row["project"]] += secs
                project_total[row["project"]] += secs

    all_projects = sorted(project_total.keys())
    if not all_projects:
        c.print("[dim]  No sessions.[/dim]\n")
        return

    all_day_secs = [
        secs
        for day_dict in day_project.values()
        for secs in day_dict.values()
    ]
    max_day_val = max(all_day_secs) if all_day_secs else 1
    proj_col_w = _name_width(all_projects)

    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    for day_offset in range(7):
        day_dict = day_project.get(day_offset, {})
        day_label = day_names[day_offset]
        if not day_dict:
            c.print(f"  [dim]{day_label}  —[/dim]")
            continue
        first = True
        for project in sorted(day_dict.keys(), key=lambda p: -day_dict[p]):
            secs = day_dict[project]
            color = get_project_color(project, colors)
            bar = make_bar(secs, max_day_val, color)
            dur = fmt_duration(secs)
            prefix = f"  {day_label}  " if first else "       "
            first = False
            label = Text(prefix)
            label.append(_pad(project, proj_col_w), style=color)
            label.append(f"  {dur:<10}  ")
            label.append_text(bar)
            c.print(label)

    c.print()
    c.print("  [bold]Project totals:[/bold]")
    max_proj_val = max(project_total.values()) if project_total else 1
    for project in sorted(project_total.keys(), key=lambda p: -project_total[p]):
        secs = project_total[project]
        color = get_project_color(project, colors)
        bar = make_bar(secs, max_proj_val, color)
        dur = fmt_duration(secs)
        label = Text(f"  {_pad(project, proj_col_w)}", style=color)
        line = Text()
        line.append_text(label)
        line.append(f"  {dur:<10}  ")
        line.append_text(bar)
        c.print(line)

    grand = sum(project_total.values())
    c.print(f"\n  Grand total: [bold]{fmt_duration(grand)}[/bold]\n")


def render_monthly(rows: list[sqlite3.Row], colors: dict[str, str], month_start: datetime, con: Console | None = None) -> None:
    c = con or console
    local_month_start = to_local(month_start)
    month_label = local_month_start.strftime("%B %Y")
    c.print(f"\n[bold]{month_label}[/bold]\n")

    # (iso year, iso week) -> project -> secs. The year makes a December
    # "week 1" sort after week 52, and a January week 52/53 before week 1.
    week_project: dict[tuple[int, int], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    project_total: dict[str, float] = defaultdict(float)

    for row in rows:
        for day, secs in split_session_by_day(row["start_ts"], row["end_ts"], row["duration_sec"]):
            if day.year == local_month_start.year and day.month == local_month_start.month:
                iso = day.isocalendar()
                week_project[(iso.year, iso.week)][row["project"]] += secs
                project_total[row["project"]] += secs

    all_projects = sorted(project_total.keys())
    if not all_projects:
        c.print("[dim]  No sessions.[/dim]\n")
        return

    all_week_secs = [
        secs
        for week_dict in week_project.values()
        for secs in week_dict.values()
    ]
    max_week_val = max(all_week_secs) if all_week_secs else 1
    proj_col_w = _name_width(all_projects)

    for week_key in sorted(week_project.keys()):
        week_num = week_key[1]
        week_dict = week_project[week_key]
        # Padded so week 1 lines up with week 49.
        week_prefix = f"  Week {week_num:<2}  "
        first = True
        for project in sorted(week_dict.keys(), key=lambda p: -week_dict[p]):
            secs = week_dict[project]
            color = get_project_color(project, colors)
            bar = make_bar(secs, max_week_val, color)
            dur = fmt_duration(secs)
            prefix = week_prefix if first else " " * len(week_prefix)
            first = False
            label = Text(prefix)
            label.append(_pad(project, proj_col_w), style=color)
            label.append(f"  {dur:<10}  ")
            label.append_text(bar)
            c.print(label)

    c.print()
    c.print("  [bold]Project totals:[/bold]")
    max_proj_val = max(project_total.values()) if project_total else 1
    for project in sorted(project_total.keys(), key=lambda p: -project_total[p]):
        secs = project_total[project]
        color = get_project_color(project, colors)
        bar = make_bar(secs, max_proj_val, color)
        dur = fmt_duration(secs)
        label = Text(f"  {_pad(project, proj_col_w)}", style=color)
        line = Text()
        line.append_text(label)
        line.append(f"  {dur:<10}  ")
        line.append_text(bar)
        c.print(line)

    grand = sum(project_total.values())
    c.print(f"\n  Grand total: [bold]{fmt_duration(grand)}[/bold]\n")


def render_status(project: str, start_dt: datetime, colors: dict[str, str]) -> None:
    elapsed = (datetime.now(timezone.utc) - start_dt).total_seconds()
    color = get_project_color(project, colors)
    local_start = to_local(start_dt)
    console.print(
        Text.assemble(
            ("Running: ", "bold"),
            (project, color),
            f"  started {local_start.strftime('%H:%M:%S')}  elapsed {fmt_duration(elapsed)}",
        )
    )


def render_stop_summary(project: str, start_dt: datetime, end_dt: datetime, duration: float, colors: dict[str, str]) -> None:
    color = get_project_color(project, colors)
    console.print(
        Text.assemble(
            ("Stopped: ", "bold"),
            (project, color),
            f"  {fmt_duration(duration)}",
        )
    )
