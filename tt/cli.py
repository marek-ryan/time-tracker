from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from rich.console import Console

from tt import db
from tt.config import assign_color, load_colors
from tt.display import console, render_log, render_status, render_stop_summary

_err = Console(stderr=True)


def cmd_start(args: argparse.Namespace) -> None:
    db.init_db()
    active = db.get_active()
    if active is not None:
        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(active["start_ts"])).total_seconds()
        h = int(elapsed) // 3600
        m = (int(elapsed) % 3600) // 60
        _err.print(
            f"[yellow]Already tracking[/yellow] [bold]{active['project']}[/bold] "
            f"({h}h {m:02d}m elapsed). Stop it first with [bold]tt stop[/bold]."
        )
        sys.exit(1)

    project = args.project
    colors = load_colors()
    colors = assign_color(project, colors)

    db.start_session(project)

    from tt.timer import run_timer
    run_timer(project)


def cmd_stop(args: argparse.Namespace) -> None:
    db.init_db()
    result = db.stop_session()
    if result is None:
        _err.print("[red]No active session.[/red]")
        sys.exit(1)

    proj, start, end, duration = result
    colors = load_colors()
    render_stop_summary(proj, start, end, duration, colors)


def cmd_status(args: argparse.Namespace) -> None:
    db.init_db()
    active = db.get_active()
    if active is None:
        console.print("[dim]No active session.[/dim]")
        return

    colors = load_colors()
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


def cmd_cancel(args: argparse.Namespace) -> None:
    db.init_db()
    project = db.cancel_session()
    if project is None:
        _err.print("[red]No active session to cancel.[/red]")
        sys.exit(1)
    console.print(f"[dim]Cancelled session for[/dim] [bold]{project}[/bold][dim]. Not saved.[/dim]")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="tt",
        description="CLI time tracker",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
examples:
  tt start myproject                 Start tracking (live timer in terminal)
  tt stop                            Stop current session from any terminal
  tt status                          Show active project + elapsed time
  tt cancel                          Discard current session without saving
  tt log                             Sessions from last 7 days
  tt log --days 30                   Sessions from last 30 days
  tt report                          Interactive report (switch tabs with ← →)
  tt report -p week                  Open report on week tab
  tt report -p month --project X     Open report filtered to one project

colors:
  Edit ~/.config/tt/config.toml to set project colors.
  New projects get auto-assigned colors on first start.""",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    # start
    p_start = sub.add_parser("start", help="Start tracking a project")
    p_start.add_argument("project", help="Project name")
    p_start.set_defaults(func=cmd_start)

    # stop
    p_stop = sub.add_parser("stop", help="Stop current session")
    p_stop.set_defaults(func=cmd_stop)

    # status
    p_status = sub.add_parser("status", help="Show current session status")
    p_status.set_defaults(func=cmd_status)

    # log
    p_log = sub.add_parser("log", help="List recent sessions")
    p_log.add_argument("--days", type=int, default=7, metavar="N", help="Days to show (default: 7)")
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

    # cancel
    p_cancel = sub.add_parser("cancel", help="Cancel current session without saving")
    p_cancel.set_defaults(func=cmd_cancel)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
