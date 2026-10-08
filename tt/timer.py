from __future__ import annotations

import signal
import sys
import time
from datetime import datetime, timezone

from rich.console import Console

from tt import db
from tt.config import get_project_color, load_colors
from tt.display import fmt_hms, render_stop_summary
from tt.time_utils import split_session_by_day

console = Console()

_running = True

_ANSI_COLORS = {
    "red": "\x1b[31m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "blue": "\x1b[34m",
    "magenta": "\x1b[35m",
    "cyan": "\x1b[36m",
    "white": "\x1b[37m",
    "bright_red": "\x1b[91m",
    "bright_green": "\x1b[92m",
    "bright_yellow": "\x1b[93m",
    "bright_blue": "\x1b[94m",
    "bright_magenta": "\x1b[95m",
    "bright_cyan": "\x1b[96m",
}
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_RESET = "\x1b[0m"
_CHECK_DB_INTERVAL = 10


def _handle_signal(signum: int, frame: object) -> None:
    global _running
    _running = False


def _write(text: str) -> bool:
    """Write to the terminal; False once it has gone away (hangup, closed pane)."""
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except OSError:
        return False
    return True


def _report(markup: str) -> None:
    try:
        console.print(markup)
    except OSError:
        pass


def running_today(start_dt: datetime, now: datetime) -> float:
    """Seconds of a timer running since start_dt that fall on now's local day."""
    elapsed = (now - start_dt).total_seconds()
    today = now.astimezone().date()
    return sum(
        secs
        for day, secs in split_session_by_day(start_dt.isoformat(), now.isoformat(), elapsed)
        if day == today
    )


def started_label(start_dt: datetime, now: datetime) -> str:
    """When a timer started, with the date once that isn't today."""
    local = start_dt.astimezone()
    if local.date() == now.astimezone().date():
        return f"started: {local:%H:%M}"
    return f"started: {local:%a %Y-%m-%d %H:%M}"


def run_timer(project: str, session_id: int | None = None) -> None:
    global _running
    _running = True

    colors = load_colors()
    color = get_project_color(project, colors)

    # SIGHUP arrives when the terminal or tmux pane closes; save like Ctrl+C.
    # A signal already ignored, as nohup does with SIGHUP, stays ignored.
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        if sig != signal.SIGTERM and signal.getsignal(sig) == signal.SIG_IGN:
            continue
        signal.signal(sig, _handle_signal)

    if session_id is not None:
        active = db.get_active_by_id(session_id)
    else:
        active = db.get_active()

    if active is None:
        console.print("[red]Error:[/red] no active session found.")
        sys.exit(1)

    # Use the found active row's id for subsequent checks
    active_id = active["id"]
    start_dt = datetime.fromisoformat(active["start_ts"])
    note = active["note"]

    _write("\x1b[?1049h\x1b[?25l")

    daily_base = db.get_project_daily_total(project)

    tick = 0
    stopped_externally = False
    try:
        while _running:
            now = datetime.now(timezone.utc)
            hms = fmt_hms((now - start_dt).total_seconds())
            # Only the running time since local midnight counts toward today.
            daily_hms = fmt_hms(daily_base + running_today(start_dt, now))
            started = started_label(start_dt, now)

            height = console.height
            width = console.width
            top = max(0, (height // 2) - 2)

            ansi_color = _ANSI_COLORS.get(color, "")
            proj_text = f"{_BOLD}{ansi_color}{project}{_RESET}"
            time_text = f"{_BOLD}{hms}{_RESET}"
            info_text = f"{_DIM}{started}{_RESET}"
            today_text = f"{_DIM}today: {daily_hms}{_RESET}"

            def center_ansi(text: str, visible_len: int) -> str:
                pad = max(0, (width - visible_len) // 2)
                return " " * pad + text

            lines = []
            lines.append("\x1b[H\x1b[2J")
            lines.append("\n" * top)
            lines.append(center_ansi(proj_text, len(project)) + "\n")
            lines.append(center_ansi(time_text, len(hms)) + "\n")
            lines.append("\n")
            lines.append(center_ansi(info_text, len(started)) + "\n")
            lines.append(center_ansi(today_text, len(f"today: {daily_hms}")) + "\n")

            if note:
                note_text = f"{_DIM}note: {note}{_RESET}"
                lines.append(center_ansi(note_text, len(f"note: {note}")) + "\n")

            if not _write("".join(lines)):
                break

            time.sleep(1)
            tick += 1
            if tick % _CHECK_DB_INTERVAL == 0:
                active = db.get_active_by_id(active_id)
                if active is None:
                    stopped_externally = True
                    break
                # The TUI can move the start, rename the project or change
                # the note while this runs; stopping saves those, so show them.
                start_dt = datetime.fromisoformat(active["start_ts"])
                project = active["project"]
                note = active["note"]
                color = get_project_color(project, load_colors())
                daily_base = db.get_project_daily_total(project)
    finally:
        _write("\x1b[?1049l\x1b[?25h")

    if stopped_externally:
        _report("[dim]Session stopped from another terminal.[/dim]")
        return

    result = db.stop_session(active_id)
    if result is None:
        _report("[dim]Session already stopped.[/dim]")
        return

    proj, start, end, duration, saved = result
    if not saved:
        _report("[yellow]Session < 1 min — discarded.[/yellow]")
        return
    try:
        render_stop_summary(proj, start, end, duration, load_colors())
    except OSError:
        pass
