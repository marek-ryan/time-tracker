from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from rich.console import Console

from tt import db
from tt.config import assign_color, load_colors, rename_project_color
from tt.display import console, render_log, render_status, render_stop_summary
from tt.time_utils import split_session_by_day

_err = Console(stderr=True)


def cmd_start(args: argparse.Namespace) -> None:
    db.init_db()
    project = args.project
    colors = load_colors()
    colors = assign_color(project, colors)

    session_id, _ = db.start_session(project, note=args.note)

    from tt.timer import run_timer
    run_timer(project, session_id)


def cmd_stop(args: argparse.Namespace) -> None:
    db.init_db()
    active_sessions = db.get_all_active()
    if not active_sessions:
        _err.print("[red]No active session.[/red]")
        sys.exit(1)

    if len(active_sessions) == 1:
        result = db.stop_session(active_sessions[0]["id"])
    else:
        # Multiple active: show list and stop most recent
        console.print(f"[yellow]{len(active_sessions)} active sessions. Stopping most recent.[/yellow]")
        result = db.stop_session(active_sessions[-1]["id"])

    if result is None:
        _err.print("[red]No active session.[/red]")
        sys.exit(1)

    proj, start, end, duration, saved = result
    if not saved:
        console.print("[yellow]Session < 1 min — discarded.[/yellow]")
        return
    colors = load_colors()
    render_stop_summary(proj, start, end, duration, colors)


def cmd_status(args: argparse.Namespace) -> None:
    db.init_db()
    active_sessions = db.get_all_active()
    if not active_sessions:
        console.print("[dim]No active session.[/dim]")
        return

    colors = load_colors()
    for active in active_sessions:
        start_dt = datetime.fromisoformat(active["start_ts"])
        render_status(active["project"], start_dt, colors)


def cmd_log(args: argparse.Namespace) -> None:
    db.init_db()
    days = args.days
    rows = db.get_sessions(days)
    colors = load_colors()
    render_log(rows, colors)


def cmd_report(args: argparse.Namespace) -> None:
    from tt.interactive import interactive_report
    db.init_db()
    interactive_report(initial_period=args.period, project_filter=args.project)


def _parse_time_on_date(time_str: str, day: date) -> datetime:
    t = datetime.strptime(time_str, "%H:%M").time()
    local_dt = datetime.combine(day, t).astimezone()
    return local_dt.astimezone(timezone.utc)


def cmd_add(args: argparse.Namespace) -> None:
    db.init_db()
    day = date.fromisoformat(args.date) if args.date else date.today()
    start_utc = _parse_time_on_date(args.start, day)
    end_utc = _parse_time_on_date(args.end, day)

    if end_utc <= start_utc:
        _err.print("[red]End time must be after start time.[/red]")
        sys.exit(1)

    colors = load_colors()
    colors = assign_color(args.project, colors)

    session_id = db.add_session(args.project, start_utc, end_utc, note=args.note)
    duration = (end_utc - start_utc).total_seconds()
    h = int(duration) // 3600
    m = (int(duration) % 3600) // 60
    console.print(f"[dim]Added session[/dim] [bold]#{session_id}[/bold] [dim]—[/dim] {args.project} {day} {args.start}–{args.end} ({h}h {m:02d}m)")


def _resolve_row(row_num: int) -> sqlite3.Row:
    row = db.get_session_by_row(row_num)
    if row is None:
        _err.print(f"[red]Row #{row_num} not found. Check tt log.[/red]")
        sys.exit(1)
    return row


def cmd_edit(args: argparse.Namespace) -> None:
    db.init_db()
    row = _resolve_row(args.row)

    start_dt = datetime.fromisoformat(row["start_ts"])
    end_dt = datetime.fromisoformat(row["end_ts"])
    day = start_dt.astimezone().date()

    if args.start:
        start_dt = _parse_time_on_date(args.start, day)
    if args.end:
        end_dt = _parse_time_on_date(args.end, day)

    if end_dt <= start_dt:
        _err.print("[red]End time must be after start time.[/red]")
        sys.exit(1)

    new_project = args.project if args.project else None
    if new_project:
        colors = load_colors()
        assign_color(new_project, colors)

    db.update_session(row["id"], start_dt, end_dt, note=args.note)
    if new_project:
        from tt.db import get_conn
        with get_conn() as conn:
            conn.execute("UPDATE sessions SET project = ? WHERE id = ?", (new_project, row["id"]))

    display_project = new_project or row["project"]
    duration = (end_dt - start_dt).total_seconds()
    h = int(duration) // 3600
    m = (int(duration) % 3600) // 60
    local_start = start_dt.astimezone()
    local_end = end_dt.astimezone()
    console.print(
        f"[dim]Updated row[/dim] [bold]#{args.row}[/bold] [dim]—[/dim] "
        f"{display_project} {local_start.strftime('%H:%M')}–{local_end.strftime('%H:%M')} ({h}h {m:02d}m)"
    )


def cmd_delete(args: argparse.Namespace) -> None:
    db.init_db()
    row = _resolve_row(args.row)

    start_dt = datetime.fromisoformat(row["start_ts"]).astimezone()
    end_dt = datetime.fromisoformat(row["end_ts"]).astimezone()
    dur = row["duration_sec"]
    h = int(dur) // 3600
    m = (int(dur) % 3600) // 60
    console.print(
        f"[dim]Delete[/dim] #{args.row} {row['project']} "
        f"{start_dt.strftime('%Y-%m-%d')} {start_dt.strftime('%H:%M')}–{end_dt.strftime('%H:%M')} ({h}h {m:02d}m)? [dim](y/n)[/dim] ",
        end="",
    )
    answer = input().strip().lower()
    if answer != "y":
        console.print("[dim]Cancelled.[/dim]")
        return

    db.delete_session(row["id"])
    console.print(f"[dim]Deleted row[/dim] [bold]#{args.row}[/bold]")


DEFAULT_EXPORT_PATH = Path.home() / "Documents" / "Obsidian Vault" / "1. Index" / "Time tracking.md"


def _fmt_dur(seconds: float) -> str:
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    if h > 0:
        return f"{h}h {m:02d}m"
    return f"{m}m"


def _md_section(
    title: str,
    rows: list,
    active_project: str | None = None,
    active_elapsed: float = 0,
    date_range: tuple[date, date] | None = None,
) -> str:
    by_project: dict[str, float] = defaultdict(float)
    for row in rows:
        if date_range:
            for day, secs in split_session_by_day(row["start_ts"], row["end_ts"], row["duration_sec"]):
                if date_range[0] <= day < date_range[1]:
                    by_project[row["project"]] += secs
        else:
            by_project[row["project"]] += row["duration_sec"]

    if active_project:
        by_project[active_project] += active_elapsed

    if not by_project:
        return f"## {title}\n\nNo sessions.\n"

    lines = [f"## {title}\n"]
    lines.append("| Project | Duration |")
    lines.append("|---|---|")
    total = 0.0
    for project, secs in sorted(by_project.items(), key=lambda x: -x[1]):
        suffix = " *(tracking)*" if project == active_project and active_elapsed > 0 else ""
        lines.append(f"| {project}{suffix} | {_fmt_dur(secs)} |")
        total += secs
    lines.append(f"| **Total** | **{_fmt_dur(total)}** |")
    lines.append("")
    return "\n".join(lines)


def _md_week_sessions(rows: list, week_start_utc: datetime) -> str:
    if not rows:
        return ""

    from tt.display import to_local
    week_start_local = to_local(week_start_utc).date()

    days: dict[int, list] = defaultdict(list)
    for row in rows:
        start_local = to_local(datetime.fromisoformat(row["start_ts"]))
        offset = (start_local.date() - week_start_local).days
        if 0 <= offset <= 6:
            days[offset].append(row)

    day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    has_notes = any(row["note"] for day_rows in days.values() for row in day_rows)
    lines = ["### Sessions\n"]

    for offset in range(7):
        if offset not in days:
            continue
        day_date = week_start_local + timedelta(days=offset)
        lines.append(f"**{day_names[offset]}** ({day_date.strftime('%b %d')})\n")
        if has_notes:
            lines.append("| Project | Start | End | Duration | Note |")
            lines.append("|---|---|---|---|---|")
        else:
            lines.append("| Project | Start | End | Duration |")
            lines.append("|---|---|---|---|")
        day_total = 0.0
        for row in sorted(days[offset], key=lambda r: r["start_ts"]):
            s = to_local(datetime.fromisoformat(row["start_ts"]))
            e = to_local(datetime.fromisoformat(row["end_ts"]))
            dur = row["duration_sec"]
            # For the per-row display, show actual session duration
            note_col = f" {row['note'] or ''} |" if has_notes else ""
            lines.append(f"| {row['project']} | {s.strftime('%H:%M')} | {e.strftime('%H:%M')} | {_fmt_dur(dur)} |{note_col}")
            # For the day total, only count the portion belonging to this day
            for split_day, split_secs in split_session_by_day(row["start_ts"], row["end_ts"], dur):
                if split_day == day_date:
                    day_total += split_secs
        total_pad = " |" if has_notes else ""
        lines.append(f"| | | **Total** | **{_fmt_dur(day_total)}** |{total_pad}")
        lines.append("")

    return "\n".join(lines)


def cmd_export(args: argparse.Namespace) -> None:
    db.init_db()
    output = Path(args.output) if args.output else DEFAULT_EXPORT_PATH
    now = datetime.now(timezone.utc)
    local_now = now.astimezone()

    active_sessions = db.get_all_active()
    active_project = None
    active_elapsed = 0.0
    if active_sessions:
        active = active_sessions[0]
        active_project = active["project"]
        active_elapsed = (now - datetime.fromisoformat(active["start_ts"])).total_seconds()

    day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_start_utc = day_start.astimezone(timezone.utc)
    day_end_utc = day_start_utc + timedelta(days=1)
    day_rows = db.get_sessions_overlapping_range(day_start_utc, day_end_utc)

    week_start = local_now - timedelta(days=local_now.weekday())
    week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start_utc = week_start.astimezone(timezone.utc)
    week_end_utc = week_start_utc + timedelta(days=7)
    week_rows = db.get_sessions_overlapping_range(week_start_utc, week_end_utc)

    month_start = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_start_utc = month_start.astimezone(timezone.utc)
    if month_start.month == 12:
        next_month = month_start.replace(year=month_start.year + 1, month=1)
    else:
        next_month = month_start.replace(month=month_start.month + 1)
    month_end_utc = next_month.astimezone(timezone.utc)
    month_rows = db.get_sessions_overlapping_range(month_start_utc, month_end_utc)

    md = []
    md.append("# Time Tracking\n")
    md.append(f"*Updated: {local_now.strftime('%Y-%m-%d %H:%M')}*\n")

    if active_project:
        md.append(f"> Currently tracking **{active_project}** ({_fmt_dur(active_elapsed)} elapsed)\n")

    day_date = day_start.date()
    week_date = week_start.date()
    month_date = month_start.date()
    next_day = day_date + timedelta(days=1)
    next_week = week_date + timedelta(days=7)
    next_month_date = next_month.date()

    md.append(_md_section(f"Today — {local_now.strftime('%A, %b %d')}", day_rows, active_project, active_elapsed, date_range=(day_date, next_day)))
    md.append(_md_section(f"This Week — W{local_now.isocalendar()[1]}", week_rows, active_project, active_elapsed, date_range=(week_date, next_week)))
    md.append(_md_week_sessions(week_rows, week_start_utc))
    md.append(_md_section(f"This Month — {local_now.strftime('%B %Y')}", month_rows, active_project, active_elapsed, date_range=(month_date, next_month_date)))

    content = "\n".join(md)

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".md.tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, output)

    console.print(f"[dim]Exported to[/dim] {output}")


def cmd_list(args: argparse.Namespace) -> None:
    db.init_db()
    projects = db.get_projects()
    if not projects:
        console.print("[dim]No projects yet. Start tracking with tt start <project>.[/dim]")
        return
    colors = load_colors()
    for project in projects:
        color = colors.get(project, "white")
        console.print(f"[{color}]{project}[/{color}]")


def cmd_resume(args: argparse.Namespace) -> None:
    db.init_db()
    row = db.get_session_by_row(1)
    if row is None:
        _err.print("[red]No sessions to resume.[/red]")
        sys.exit(1)

    result = db.activate_session(row["id"])
    if result is None:
        _err.print("[red]Failed to resume session.[/red]")
        sys.exit(1)

    project, _, session_id = result
    from tt.timer import run_timer
    run_timer(project, session_id)


def cmd_merge(args: argparse.Namespace) -> None:
    db.init_db()
    if args.row1 == args.row2:
        _err.print("[red]Cannot merge a row with itself.[/red]")
        sys.exit(1)

    r1 = _resolve_row(args.row1)
    r2 = _resolve_row(args.row2)

    if r1["project"] != r2["project"]:
        console.print(
            f"[yellow]Warning:[/yellow] merging different projects "
            f"([bold]{r1['project']}[/bold] + [bold]{r2['project']}[/bold]). Continue? [dim](y/n)[/dim] ",
            end="",
        )
        if input().strip().lower() != "y":
            console.print("[dim]Cancelled.[/dim]")
            return

    start = min(r1["start_ts"], r2["start_ts"])
    end = max(r1["end_ts"], r2["end_ts"])
    project = r1["project"] if r1["start_ts"] <= r2["start_ts"] else r2["project"]
    if args.total:
        preview_dur = r1["duration_sec"] + r2["duration_sec"]
    else:
        preview_dur = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
    ph = int(preview_dur) // 3600
    pm = (int(preview_dur) % 3600) // 60
    start_local = datetime.fromisoformat(start).astimezone()
    end_local = (
        datetime.fromisoformat(start).astimezone() + timedelta(seconds=preview_dur)
        if args.total
        else datetime.fromisoformat(end).astimezone()
    )
    console.print(
        f"Merge [bold]#{args.row1}[/bold] + [bold]#{args.row2}[/bold] → "
        f"{project} {start_local.strftime('%H:%M')}–{end_local.strftime('%H:%M')} "
        f"({ph}h {pm:02d}m)? [dim](y/n)[/dim] ",
        end="",
    )
    if input().strip().lower() != "y":
        console.print("[dim]Cancelled.[/dim]")
        return

    merged = db.merge_sessions(r1["id"], r2["id"], sum_durations=args.total)
    dur = merged["duration_sec"]
    h = int(dur) // 3600
    m = (int(dur) % 3600) // 60
    s_local = datetime.fromisoformat(merged["start_ts"]).astimezone()
    e_local = datetime.fromisoformat(merged["end_ts"]).astimezone()
    console.print(
        f"[dim]Merged into[/dim] [bold]{merged['project']}[/bold] "
        f"{s_local.strftime('%H:%M')}–{e_local.strftime('%H:%M')} ({h}h {m:02d}m)"
    )


def cmd_cancel(args: argparse.Namespace) -> None:
    db.init_db()
    active_sessions = db.get_all_active()
    if not active_sessions:
        _err.print("[red]No active session to cancel.[/red]")
        sys.exit(1)
    project = db.cancel_session(active_sessions[-1]["id"])
    console.print(f"[dim]Cancelled session for[/dim] [bold]{project}[/bold][dim]. Not saved.[/dim]")


def cmd_rename(args: argparse.Namespace) -> None:
    db.init_db()
    if args.old == args.new:
        _err.print("[red]Old and new names are the same.[/red]")
        return
    projects = db.get_projects()
    if args.old not in projects:
        _err.print(f"[red]Project '{args.old}' not found.[/red]")
        return
    result = db.rename_project(args.old, args.new)
    rename_project_color(args.old, args.new, load_colors())
    console.print(f"Renamed [bold]{args.old}[/bold] → [bold]{args.new}[/bold] ({result['sessions']} sessions updated)")


def cmd_tui(args: argparse.Namespace) -> None:
    db.init_db()
    from tt.tui.app import TimeTrackerApp
    TimeTrackerApp().run()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="tt",
        description="CLI time tracker",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  tt                                   Launch interactive TUI
  tt start myproject                   Start tracking (live timer in terminal)
  tt start myproject -n "auth flow"    Start with a note
  tt stop                              Stop current session from any terminal
  tt status                            Show active project + elapsed time
  tt cancel                            Discard current session without saving
  tt log                               Sessions from last 7 days
  tt log -d 30                         Sessions from last 30 days
  tt report                            Interactive report (switch tabs with ← →)
  tt report -p week                    Open report on week tab
  tt report -p month --project X       Open report filtered to one project
  tt add Blog --start 09:00 --end 12:30              Add session for today
  tt add Blog --start 09:00 --end 12:30 -n "meeting" Add session with note
  tt add Blog --start 09:00 --end 12:30 --date 2026-02-18  Add past session
  tt edit 1 --end 22:00                Fix end time on row #1 (most recent)
  tt edit 1 -n "updated note"          Update note on row #1
  tt edit 2 --start 09:00 --end 17:00  Fix both times on row #2
  tt edit 1 -p NewProject              Change project name on row #1
  tt delete 3                          Delete row #3 (with confirmation)
  tt export                            Export markdown to Obsidian vault
  tt list                              Show all known projects
  tt resume                            Resume last session (live timer, original start time)
  tt merge 1 2                         Merge rows #1 and #2 (start→end span)
  tt merge 1 2 -t                      Merge rows #1 and #2 (summed durations)
  tt rename OldName NewName              Rename project across all history

colors:
  Edit ~/.config/tt/config.toml to set project colors.
  New projects get auto-assigned colors on first start.""",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    # start
    p_start = sub.add_parser("start", help="Start tracking a project")
    p_start.add_argument("project", help="Project name")
    p_start.add_argument("-n", "--note", default=None, metavar="TEXT", help="What you're working on")
    p_start.set_defaults(func=cmd_start)

    # stop
    p_stop = sub.add_parser("stop", help="Stop current session")
    p_stop.set_defaults(func=cmd_stop)

    # status
    p_status = sub.add_parser("status", help="Show current session status")
    p_status.set_defaults(func=cmd_status)

    # log
    p_log = sub.add_parser("log", help="List recent sessions")
    p_log.add_argument("-d", "--days", type=int, default=7, metavar="N", help="Days to show (default: 7)")
    p_log.set_defaults(func=cmd_log)

    # report
    p_report = sub.add_parser("report", help="Aggregated time report")
    p_report.add_argument(
        "-p", "--period",
        choices=["day", "week", "month"],
        default="day",
        help="Report period (default: day)",
    )
    p_report.add_argument("--project", default=None, metavar="PROJECT", help="Filter by project")
    p_report.set_defaults(func=cmd_report)

    # add
    p_add = sub.add_parser("add", help="Add a past session manually")
    p_add.add_argument("project", help="Project name")
    p_add.add_argument("--start", required=True, metavar="HH:MM", help="Start time")
    p_add.add_argument("--end", required=True, metavar="HH:MM", help="End time")
    p_add.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="Date (default: today)")
    p_add.add_argument("-n", "--note", default=None, metavar="TEXT", help="Session note")
    p_add.set_defaults(func=cmd_add)

    # edit
    p_edit = sub.add_parser("edit", help="Edit an existing session's times")
    p_edit.add_argument("row", type=int, help="Row number from tt log (1 = most recent)")
    p_edit.add_argument("--start", default=None, metavar="HH:MM", help="New start time")
    p_edit.add_argument("--end", default=None, metavar="HH:MM", help="New end time")
    p_edit.add_argument("-n", "--note", default=None, metavar="TEXT", help="Session note")
    p_edit.add_argument("-p", "--project", default=None, metavar="NAME", help="Change project name")
    p_edit.set_defaults(func=cmd_edit)

    # delete
    p_delete = sub.add_parser("delete", help="Delete a session")
    p_delete.add_argument("row", type=int, help="Row number from tt log (1 = most recent)")
    p_delete.set_defaults(func=cmd_delete)

    # export
    p_export = sub.add_parser("export", help="Export markdown report to Obsidian vault")
    p_export.add_argument("--output", default=None, metavar="PATH", help="Output path (default: Obsidian vault)")
    p_export.set_defaults(func=cmd_export)

    # cancel
    p_cancel = sub.add_parser("cancel", help="Cancel current session without saving")
    p_cancel.set_defaults(func=cmd_cancel)

    # list
    p_list = sub.add_parser("list", help="List known projects")
    p_list.set_defaults(func=cmd_list)

    # resume
    p_resume = sub.add_parser("resume", help="Resume last session with live timer")
    p_resume.set_defaults(func=cmd_resume)

    # merge
    p_merge = sub.add_parser("merge", help="Merge two sessions into one")
    p_merge.add_argument("row1", type=int, help="First row (from tt log)")
    p_merge.add_argument("row2", type=int, help="Second row (from tt log)")
    p_merge.add_argument("-t", "--total", action="store_true", help="Sum durations instead of spanning start→end")
    p_merge.set_defaults(func=cmd_merge)

    # rename
    p_rename = sub.add_parser("rename", help="Rename a project across all sessions")
    p_rename.add_argument("old", help="Current project name")
    p_rename.add_argument("new", help="New project name")
    p_rename.set_defaults(func=cmd_rename)

    # tui
    p_tui = sub.add_parser("tui", help="Launch interactive TUI (default with no args)")
    p_tui.set_defaults(func=cmd_tui)

    args = parser.parse_args()

    # No subcommand → launch TUI
    if args.command is None:
        db.init_db()
        from tt.tui.app import TimeTrackerApp
        TimeTrackerApp().run()
        return

    args.func(args)


if __name__ == "__main__":
    main()
