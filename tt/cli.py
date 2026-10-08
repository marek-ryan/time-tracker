from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Callable, Collection
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import NoReturn

from rich.console import Console
from rich.markup import escape
from rich.text import Text

from tt import db
from tt.config import (
    DEFAULT_EXPORT_NAME,
    ConfigError,
    assign_color,
    config_problem,
    export_path_misplaced,
    get_export_path,
    load_colors,
    rename_project_color,
    write_atomic,
)
from tt.display import console, fmt_duration, render_log, render_status, render_stop_summary
from tt.time_utils import (
    local_datetime,
    local_midnight,
    local_time_ambiguous,
    local_time_exists,
    split_session_by_day,
)

_err = Console(stderr=True)


def _fail(message: str) -> NoReturn:
    _err.print(f"[red]{escape(message)}[/red]")
    sys.exit(1)


def _warn(message: str) -> None:
    _err.print(Text.assemble(("Warning: ", "yellow"), message))


def _save_colors(change: Callable[..., object], *args: object) -> None:
    """Run a color change. Colors are cosmetic, so a failed save warns and
    never stops the command, least of all after a timer has started."""
    try:
        change(*args)
    except ConfigError as exc:
        _warn(f"{exc} Colors were not saved.")


def _hm(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600}h {(total % 3600) // 60:02d}m"


def _local(ts: str) -> datetime:
    return datetime.fromisoformat(ts).astimezone()


def _span(row: sqlite3.Row | dict) -> str:
    return f"{_local(row['start_ts']):%H:%M}–{_local(row['end_ts']):%H:%M}"


def _confirm(question: str) -> bool:
    """Ask a y/n question; question is Rich markup with user text escaped."""
    console.print(f"{question} [dim](y/n)[/dim] ", end="")
    try:
        answer = input()
    except EOFError:
        console.print()
        _fail("No answer on stdin, nothing changed.")
    except KeyboardInterrupt:
        console.print()
        console.print("[dim]Canceled.[/dim]")
        sys.exit(130)
    return answer.strip().lower() == "y"


# ── Argument types ─────────────────────────────────────────────────────────────

def _clock(value: str) -> time:
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid time '{value}', expected HH:MM") from None


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid date '{value}', expected YYYY-MM-DD") from None


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid number '{value}'") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, got {number}")
    return number


def _text(value: str) -> str:
    # Bytes that aren't UTF-8 reach argv as surrogates, which neither
    # SQLite nor config.toml can store.
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise argparse.ArgumentTypeError("not valid UTF-8") from None
    return value


def _project_name(value: str) -> str:
    name = _text(value).strip()
    if not name:
        raise argparse.ArgumentTypeError("project name can't be empty")
    return name


def _local_to_utc(day: date, clock: time) -> datetime:
    try:
        if not local_time_exists(day, clock):
            _fail(f"{clock:%H:%M} doesn't exist on {day}: the clocks skip it for daylight saving.")
        if local_time_ambiguous(day, clock):
            console.print(
                f"[yellow]Warning:[/yellow] {clock:%H:%M} comes twice on {day} as the clocks "
                "go back; tt takes the first one."
            )
        return local_datetime(day, clock).astimezone(timezone.utc)
    except (OverflowError, ValueError):
        _fail(f"{day} is out of range.")


def _end_to_utc(day: date, clock: time) -> datetime:
    """Like _local_to_utc, but an end of 00:00 is the midnight that closes the day."""
    if clock != time.min:
        return _local_to_utc(day, clock)
    try:
        return local_midnight(day + timedelta(days=1)).astimezone(timezone.utc)
    except (OverflowError, ValueError):
        _fail(f"{day} is out of range.")


# ── Commands ───────────────────────────────────────────────────────────────────

def cmd_start(args: argparse.Namespace) -> None:
    db.init_db()
    project = args.project
    # Everything that can fail comes before the timer row exists: a crash
    # in between left a timer counting in the database with no process.
    from tt.timer import run_timer
    _save_colors(assign_color, project, load_colors())
    try:
        session_id, _ = db.start_session(project, note=args.note)
    except ValueError as exc:
        _fail(str(exc))
    run_timer(project, session_id)


def _pick_timer(project: str | None, verb: str) -> sqlite3.Row:
    """The timer a stop or cancel acts on: the named project's, else the
    one started or resumed last."""
    timers = db.get_all_active()
    if not timers:
        _fail("No active session.")
    if project is not None:
        named = [t for t in timers if t["project"] == project]
        if not named:
            _fail(f"{project} has no running timer.")
        return named[0]
    latest = max(timers, key=lambda t: t["id"])
    if len(timers) > 1:
        console.print(
            f"[yellow]{len(timers)} timers running. {verb} the one started last, "
            f"{escape(latest['project'])}; name a project to pick another.[/yellow]"
        )
    return latest


def cmd_stop(args: argparse.Namespace) -> None:
    db.init_db()
    result = db.stop_session(_pick_timer(args.project, "Stopping")["id"])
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


def cmd_add(args: argparse.Namespace) -> None:
    db.init_db()
    day = args.date or date.today()
    start_utc = _local_to_utc(day, args.start)
    end_utc = _end_to_utc(day, args.end)

    if end_utc <= start_utc:
        _fail("End time must be after start time.")

    overlapping, running = db.find_overlaps(start_utc, end_utc)

    _save_colors(assign_color, args.project, load_colors())

    session_id = db.add_session(args.project, start_utc, end_utc, note=args.note)
    duration = (end_utc - start_utc).total_seconds()
    console.print(
        f"[dim]Added row[/dim] [bold]#{db.get_row_number(session_id)}[/bold] [dim]—[/dim] "
        f"{escape(args.project)} {day} {start_utc.astimezone():%H:%M}–{end_utc.astimezone():%H:%M} "
        f"({_hm(duration)})"
    )
    for row in overlapping:
        console.print(
            f"[yellow]Warning:[/yellow] overlaps row #{db.get_row_number(row['id'])} "
            f"{escape(row['project'])} {_span(row)}"
        )
    for active in running:
        console.print(
            f"[yellow]Warning:[/yellow] overlaps the running {escape(active['project'])} timer "
            f"(started {_local(active['start_ts']):%H:%M})"
        )


def _resolve_row(row_num: int) -> sqlite3.Row:
    row = db.get_session_by_row(row_num)
    if row is None:
        _fail(f"Row #{row_num} not found. Check tt log.")
    return row


def cmd_edit(args: argparse.Namespace) -> None:
    db.init_db()
    row = _resolve_row(args.row)

    start_dt = datetime.fromisoformat(row["start_ts"])
    end_dt = datetime.fromisoformat(row["end_ts"])
    day = start_dt.astimezone().date()

    if args.start is not None:
        start_dt = _local_to_utc(day, args.start)
    if args.end is not None:
        end_dt = _end_to_utc(day, args.end)

    if end_dt <= start_dt:
        _fail("End time must be after start time.")

    if args.project:
        _save_colors(assign_color, args.project, load_colors())

    session_id = db.update_session(row["id"], start_dt, end_dt, note=args.note, project=args.project)
    new_row = db.get_row_number(session_id) if session_id is not None else None
    moved = f" (now row #{new_row})" if new_row not in (None, args.row) else ""

    display_project = args.project or row["project"]
    duration = (end_dt - start_dt).total_seconds()
    console.print(
        f"[dim]Updated row[/dim] [bold]#{args.row}[/bold]{moved} [dim]—[/dim] "
        f"{escape(display_project)} {start_dt.astimezone():%H:%M}–{end_dt.astimezone():%H:%M} "
        f"({_hm(duration)})"
    )


def cmd_delete(args: argparse.Namespace) -> None:
    db.init_db()
    row = _resolve_row(args.row)

    question = (
        f"[dim]Delete[/dim] #{args.row} {escape(row['project'])} "
        f"{_local(row['start_ts']):%Y-%m-%d} {_span(row)} ({_hm(row['duration_sec'])})?"
    )
    if not _confirm(question):
        console.print("[dim]Canceled.[/dim]")
        return

    db.delete_session(row["id"])
    console.print(f"[dim]Deleted row[/dim] [bold]#{args.row}[/bold]")


def _fmt_dur(seconds: float) -> str:
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    if h > 0:
        return f"{h}h {m:02d}m"
    return f"{m}m"


def _md_cell(text: str) -> str:
    """Text for a markdown table cell: a | would open a new column and a
    line break end the row."""
    return " ".join(text.replace("|", "\\|").split())


def _md_section(
    title: str,
    rows: list,
    date_range: tuple[date, date],
    tracking: Collection[str] = (),
) -> str:
    """Per-project totals for the days in [date_range[0], date_range[1])."""
    by_project: dict[str, float] = defaultdict(float)
    for row in rows:
        for day, secs in split_session_by_day(row["start_ts"], row["end_ts"], row["duration_sec"]):
            if date_range[0] <= day < date_range[1]:
                by_project[row["project"]] += secs

    if not by_project:
        return f"## {title}\n\nNo sessions.\n"

    lines = [f"## {title}\n"]
    lines.append("| Project | Duration |")
    lines.append("|---|---|")
    total = 0.0
    for project, secs in sorted(by_project.items(), key=lambda x: -x[1]):
        suffix = " *(tracking)*" if project in tracking else ""
        lines.append(f"| {_md_cell(project)}{suffix} | {_fmt_dur(secs)} |")
        total += secs
    lines.append(f"| **Total** | **{_fmt_dur(total)}** |")
    lines.append("")
    return "\n".join(lines)


def _md_week_sessions(rows: list, week_start: date) -> str:
    if not rows:
        return ""

    days: dict[int, list] = defaultdict(list)
    for row in rows:
        offset = (_local(row["start_ts"]).date() - week_start).days
        if 0 <= offset <= 6:
            days[offset].append(row)

    day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    has_notes = any(row["note"] for day_rows in days.values() for row in day_rows)
    lines = ["### Sessions\n"]

    for offset in range(7):
        if offset not in days:
            continue
        day_date = week_start + timedelta(days=offset)
        lines.append(f"**{day_names[offset]}** ({day_date.strftime('%b %d')})\n")
        if has_notes:
            lines.append("| Project | Start | End | Duration | Note |")
            lines.append("|---|---|---|---|---|")
        else:
            lines.append("| Project | Start | End | Duration |")
            lines.append("|---|---|---|---|")
        day_total = 0.0
        for row in sorted(days[offset], key=lambda r: r["start_ts"]):
            s = _local(row["start_ts"])
            e = _local(row["end_ts"])
            dur = row["duration_sec"]
            # For the per-row display, show actual session duration
            note_col = f" {_md_cell(row['note'] or '')} |" if has_notes else ""
            lines.append(f"| {_md_cell(row['project'])} | {s.strftime('%H:%M')} | {e.strftime('%H:%M')} | {_fmt_dur(dur)} |{note_col}")
            # For the day total, only count the portion belonging to this day
            for split_day, split_secs in split_session_by_day(row["start_ts"], row["end_ts"], dur):
                if split_day == day_date:
                    day_total += split_secs
        total_pad = " |" if has_notes else ""
        lines.append(f"| | | **Total** | **{_fmt_dur(day_total)}** |{total_pad}")
        lines.append("")

    return "\n".join(lines)


def _overlapping_days(first: date, end: date) -> list[sqlite3.Row]:
    return db.get_sessions_overlapping_range(local_midnight(first), local_midnight(end))


def cmd_export(args: argparse.Namespace) -> None:
    db.init_db()
    if args.output:
        output = Path(args.output).expanduser()
    else:
        output = get_export_path()
        problem = config_problem()
        if problem:
            _warn(f"{problem} Exporting to {output}.")
        elif export_path_misplaced():
            _warn(
                "export_path in config.toml is under [colors]. It still counts, "
                "but belongs above the [colors] line."
            )
    if output.is_dir():
        _fail(f"{output} is a folder. Give a file in it, like {output / DEFAULT_EXPORT_NAME}.")
    now = datetime.now(timezone.utc)
    local_now = now.astimezone()

    # Running timers count as sessions that end now, split by day like any other.
    running = [
        {
            "project": a["project"],
            "start_ts": a["start_ts"],
            "end_ts": now.isoformat(),
            "duration_sec": max(0.0, (now - datetime.fromisoformat(a["start_ts"])).total_seconds()),
        }
        for a in db.get_all_active()
    ]
    tracking = {r["project"] for r in running}

    day_date = local_now.date()
    next_day = day_date + timedelta(days=1)
    week_date = day_date - timedelta(days=day_date.weekday())
    next_week = week_date + timedelta(days=7)
    month_date = day_date.replace(day=1)
    next_month_date = (month_date + timedelta(days=32)).replace(day=1)

    day_rows = _overlapping_days(day_date, next_day)
    week_rows = _overlapping_days(week_date, next_week)
    month_rows = _overlapping_days(month_date, next_month_date)

    md = []
    md.append("# Time Tracking\n")
    md.append(f"*Updated: {local_now.strftime('%Y-%m-%d %H:%M')}*\n")

    if running:
        timers = ", ".join(f"**{_md_cell(r['project'])}** ({_fmt_dur(r['duration_sec'])} elapsed)" for r in running)
        md.append(f"> Currently tracking {timers}\n")

    md.append(_md_section(f"Today — {local_now.strftime('%A, %b %d')}", [*day_rows, *running], (day_date, next_day), tracking))
    md.append(_md_section(f"This Week — W{local_now.isocalendar()[1]}", [*week_rows, *running], (week_date, next_week), tracking))
    md.append(_md_week_sessions(week_rows, week_date))
    md.append(_md_section(f"This Month — {local_now.strftime('%B %Y')}", [*month_rows, *running], (month_date, next_month_date), tracking))

    content = "\n".join(md)

    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(output, content)
    except OSError as exc:
        _fail(f"Can't write {output}: {exc.strerror or exc}")

    console.print(f"[dim]Exported to[/dim] {escape(str(output))}")


def cmd_list(args: argparse.Namespace) -> None:
    db.init_db()
    projects = db.get_projects()
    if not projects:
        console.print("[dim]No projects yet. Start tracking with tt start <project>.[/dim]")
        return
    colors = load_colors()
    for project in projects:
        console.print(Text(project, style=colors.get(project, "white")))


def cmd_resume(args: argparse.Namespace) -> None:
    db.init_db()
    row = db.get_session_by_row(1)
    if row is None:
        _fail("No sessions to resume.")

    if row["paused"]:
        # A paused session resumes as a fresh timer; the break isn't counted.
        try:
            result = db.resume_paused_session(row["id"])
        except ValueError as exc:
            _fail(str(exc))
    else:
        problem = db.resume_blocker(row["id"])
        if problem:
            _fail(problem)
        start = _local(row["start_ts"])
        gap = (datetime.now(timezone.utc) - datetime.fromisoformat(row["end_ts"])).total_seconds()
        question = (
            f"Resume [bold]{escape(row['project'])}[/bold] {start:%Y-%m-%d} {_span(row)} "
            f"({fmt_duration(row['duration_sec'])})?\n"
            f"The timer carries on from {start:%H:%M}, so the "
            f"[bold]{fmt_duration(gap)}[/bold] since it ended counts as work."
        )
        if not _confirm(question):
            console.print("[dim]Canceled.[/dim]")
            return
        try:
            result = db.activate_session(row["id"])
        except ValueError as exc:
            _fail(str(exc))

    if result is None:
        _fail("That session no longer exists.")
    project, _, session_id = result
    from tt.timer import run_timer
    run_timer(project, session_id)


def cmd_merge(args: argparse.Namespace) -> None:
    db.init_db()
    numbers = list(dict.fromkeys(args.rows))
    if len(numbers) < 2:
        _fail("Pick at least two different rows to merge.")

    rows = [_resolve_row(n) for n in numbers]
    ids = [r["id"] for r in rows]
    try:
        plan = db.preview_merge(ids, sum_durations=args.total)
    except ValueError as exc:
        _fail(str(exc))

    if len(plan["projects"]) > 1:
        names = " + ".join(f"[bold]{escape(p)}[/bold]" for p in plan["projects"])
        console.print(
            f"[yellow]Warning:[/yellow] merging different projects ({names}); "
            f"the result is filed under [bold]{escape(plan['project'])}[/bold]."
        )
    if plan["note"]:
        console.print(f"[dim]Note:[/dim] {escape(plan['note'])}")
    question = (
        f"Merge {' + '.join(f'[bold]#{n}[/bold]' for n in numbers)} → "
        f"{escape(plan['project'])} {_local(plan['start_ts']):%Y-%m-%d} {_span(plan)} "
        f"({_hm(plan['duration_sec'])})?"
    )
    if not _confirm(question):
        console.print("[dim]Canceled.[/dim]")
        return

    try:
        merged = db.merge_sessions(ids, sum_durations=args.total)
    except ValueError as exc:
        _fail(str(exc))
    console.print(
        f"[dim]Merged into row[/dim] [bold]#{db.get_row_number(merged['id'])}[/bold] "
        f"{escape(merged['project'])} {_span(merged)} ({_hm(merged['duration_sec'])})"
    )


def cmd_cancel(args: argparse.Namespace) -> None:
    db.init_db()
    timer = _pick_timer(args.project, "Canceling")
    project = db.cancel_session(timer["id"])
    if project is None:
        _fail("That session was already stopped.")
    if timer["resumed"]:
        console.print(
            f"[dim]Canceled the resume of[/dim] [bold]{escape(project)}[/bold][dim]. "
            "The session is back as it was saved.[/dim]"
        )
        return
    console.print(f"[dim]Canceled session for[/dim] [bold]{escape(project)}[/bold][dim]. Not saved.[/dim]")


def cmd_rename(args: argparse.Namespace) -> None:
    db.init_db()
    if args.old == args.new:
        _fail("Old and new names are the same.")
    if not db.project_exists(args.old):
        _fail(f"Project '{args.old}' not found.")
    into_existing = db.project_exists(args.new)
    try:
        result = db.rename_project(args.old, args.new)
    except ValueError as exc:
        _fail(str(exc))
    _save_colors(rename_project_color, args.old, args.new, load_colors())

    counts = f"{result['sessions']} sessions"
    if result["active"]:
        counts += f", {result['active']} running"
    joined = ", joined with the existing project" if into_existing else ""
    console.print(
        f"Renamed [bold]{escape(args.old)}[/bold] → [bold]{escape(args.new)}[/bold] "
        f"({counts} updated{joined})"
    )


def cmd_tui(args: argparse.Namespace) -> None:
    db.init_db()
    from tt.tui.app import TimeTrackerApp
    TimeTrackerApp().run()


def _run(args: argparse.Namespace) -> None:
    # No subcommand → launch TUI
    if args.command is None:
        cmd_tui(args)
    else:
        args.func(args)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="tt",
        description="CLI time tracker",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  tt                                   Launch interactive TUI
  tt --demo                            Try the TUI on made-up data
  tt --demo report -p week             Any command works on the demo data
  tt start myproject                   Start tracking (live timer in terminal)
  tt start myproject -n "auth flow"    Start with a note
  tt stop                              Stop the timer started last, from any terminal
  tt stop Blog                         Stop the Blog timer
  tt status                            Show active project + elapsed time
  tt cancel                            Discard the timer started last without saving
                                       (after tt resume, puts the session back)
  tt log                               Sessions from last 7 days
  tt log -d 30                         Sessions from last 30 days
  tt report                            Interactive report (switch tabs with ← →)
  tt report -p week                    Open report on week tab
  tt report -p month --project X       Open report filtered to one project
  tt add Blog --start 09:00 --end 12:30              Add session for today
  tt add Blog --start 09:00 --end 12:30 -n "meeting" Add session with note
  tt add Blog --start 09:00 --end 12:30 --date 2026-02-18  Add past session
  tt add Blog --start 22:00 --end 00:00              An end of 00:00 is midnight
  tt edit 1 --end 22:00                Fix end time on row #1 (most recent)
  tt edit 1 -n "updated note"          Update note on row #1
  tt edit 2 --start 09:00 --end 17:00  Fix both times on row #2
  tt edit 1 -p NewProject              Change project name on row #1
  tt delete 3                          Delete row #3 (with confirmation)
  tt export                            Export a markdown summary
  tt export --output report.md         Export to a given file
  tt list                              Show all known projects
  tt resume                            Resume the latest session (asks first;
                                       the break since it ended counts as work)
  tt merge 1 2                         Merge rows #1 and #2 (start→end span)
  tt merge 1 2 3 -t                    Merge rows #1 to #3 (summed durations)
  tt rename OldName NewName              Rename project across all history

config (~/.config/tt/config.toml):
  New projects get auto-assigned colors on first start; edit [colors] to
  change them. Set export_path = "..." above [colors] to choose where
  tt export writes (default: time-tracking.md in ~/.local/share/tt).""",
    )
    parser.add_argument(
        "--demo", action="store_true",
        help="Run on made-up data in a new temp folder; your own data is never touched",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    # start
    p_start = sub.add_parser("start", help="Start tracking a project")
    p_start.add_argument("project", type=_project_name, help="Project name")
    p_start.add_argument("-n", "--note", default=None, type=_text, metavar="TEXT", help="What you're working on")
    p_start.set_defaults(func=cmd_start)

    # stop
    p_stop = sub.add_parser("stop", help="Stop current session")
    p_stop.add_argument("project", nargs="?", type=_text, help="Project to stop (default: the timer started last)")
    p_stop.set_defaults(func=cmd_stop)

    # status
    p_status = sub.add_parser("status", help="Show current session status")
    p_status.set_defaults(func=cmd_status)

    # log
    p_log = sub.add_parser("log", help="List recent sessions")
    p_log.add_argument("-d", "--days", type=_positive_int, default=7, metavar="N", help="Days to show (default: 7)")
    p_log.set_defaults(func=cmd_log)

    # report
    p_report = sub.add_parser("report", help="Aggregated time report")
    p_report.add_argument(
        "-p", "--period",
        choices=["day", "week", "month"],
        default="day",
        help="Report period (default: day)",
    )
    p_report.add_argument("--project", default=None, type=_text, metavar="PROJECT", help="Filter by project")
    p_report.set_defaults(func=cmd_report)

    # add
    p_add = sub.add_parser("add", help="Add a past session manually")
    p_add.add_argument("project", type=_project_name, help="Project name")
    p_add.add_argument("--start", required=True, type=_clock, metavar="HH:MM", help="Start time")
    p_add.add_argument("--end", required=True, type=_clock, metavar="HH:MM", help="End time (00:00 = midnight)")
    p_add.add_argument("--date", default=None, type=_iso_date, metavar="YYYY-MM-DD", help="Date (default: today)")
    p_add.add_argument("-n", "--note", default=None, type=_text, metavar="TEXT", help="Session note")
    p_add.set_defaults(func=cmd_add)

    # edit
    p_edit = sub.add_parser("edit", help="Edit an existing session's times")
    p_edit.add_argument("row", type=_positive_int, help="Row number from tt log (1 = most recent)")
    p_edit.add_argument("--start", default=None, type=_clock, metavar="HH:MM", help="New start time")
    p_edit.add_argument("--end", default=None, type=_clock, metavar="HH:MM", help="New end time (00:00 = midnight)")
    p_edit.add_argument("-n", "--note", default=None, type=_text, metavar="TEXT", help="Session note")
    p_edit.add_argument("-p", "--project", default=None, type=_project_name, metavar="NAME", help="Change project name")
    p_edit.set_defaults(func=cmd_edit)

    # delete
    p_delete = sub.add_parser("delete", help="Delete a session")
    p_delete.add_argument("row", type=_positive_int, help="Row number from tt log (1 = most recent)")
    p_delete.set_defaults(func=cmd_delete)

    # export
    p_export = sub.add_parser("export", help="Export a markdown summary")
    p_export.add_argument(
        "--output", default=None, metavar="PATH",
        help="Output path (default: export_path in config.toml, else time-tracking.md in the data dir)",
    )
    p_export.set_defaults(func=cmd_export)

    # cancel
    p_cancel = sub.add_parser("cancel", help="Cancel current session without saving")
    p_cancel.add_argument("project", nargs="?", type=_text, help="Project to cancel (default: the timer started last)")
    p_cancel.set_defaults(func=cmd_cancel)

    # list
    p_list = sub.add_parser("list", help="List known projects")
    p_list.set_defaults(func=cmd_list)

    # resume
    p_resume = sub.add_parser("resume", help="Resume last session with live timer")
    p_resume.set_defaults(func=cmd_resume)

    # merge
    p_merge = sub.add_parser("merge", help="Merge sessions from one day into one")
    p_merge.add_argument("rows", nargs="+", type=_positive_int, metavar="ROW", help="Rows from tt log, two or more")
    p_merge.add_argument("-t", "--total", action="store_true", help="Sum durations instead of spanning start→end")
    p_merge.set_defaults(func=cmd_merge)

    # rename
    p_rename = sub.add_parser("rename", help="Rename a project across all sessions")
    p_rename.add_argument("old", type=_text, help="Current project name")
    p_rename.add_argument("new", type=_project_name, help="New project name")
    p_rename.set_defaults(func=cmd_rename)

    # tui
    p_tui = sub.add_parser("tui", help="Launch interactive TUI (default with no args)")
    p_tui.set_defaults(func=cmd_tui)

    args = parser.parse_args()
    if not args.demo:
        _run(args)
        return

    # Swapped in before any command opens the config or the database.
    from tt.demo import create_demo
    folder = create_demo()
    try:
        _run(args)
    finally:
        _err.print(Text(f"Demo data is in {folder} (delete it when done)", style="dim"), soft_wrap=True)


if __name__ == "__main__":
    main()
