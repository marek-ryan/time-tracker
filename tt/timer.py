from __future__ import annotations

import signal
import sys
import time
from datetime import datetime, timezone

from rich.console import Console

from tt import db
from tt.config import get_project_color, load_colors
from tt.display import fmt_hms, render_stop_summary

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


def run_timer(project: str, session_id: int | None = None) -> None:
    global _running
    _running = True

    colors = load_colors()
    color = get_project_color(project, colors)

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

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
    local_start = start_dt.astimezone()
    start_str = local_start.strftime("%H:%M")

    sys.stdout.write("\x1b[?1049h\x1b[?25l")
    sys.stdout.flush()

    daily_base = db.get_project_daily_total(project)

    tick = 0
    stopped_externally = False
    try:
        while _running:
            elapsed = (datetime.now(timezone.utc) - start_dt).total_seconds()
            hms = fmt_hms(elapsed)
            daily_hms = fmt_hms(daily_base + elapsed)

            height = console.height
            width = console.width
            top = max(0, (height // 2) - 2)

            ansi_color = _ANSI_COLORS.get(color, "")
            proj_text = f"{_BOLD}{ansi_color}{project}{_RESET}"
            time_text = f"{_BOLD}{hms}{_RESET}"
            info_text = f"{_DIM}started: {start_str}{_RESET}"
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
            lines.append(center_ansi(info_text, len(f"started: {start_str}")) + "\n")
            lines.append(center_ansi(today_text, len(f"today: {daily_hms}")) + "\n")

            if note:
                note_text = f"{_DIM}note: {note}{_RESET}"
                lines.append(center_ansi(note_text, len(f"note: {note}")) + "\n")

            sys.stdout.write("".join(lines))
            sys.stdout.flush()

            time.sleep(1)
            tick += 1
            if tick % _CHECK_DB_INTERVAL == 0:
                if db.get_active_by_id(active_id) is None:
                    stopped_externally = True
                    break
                daily_base = db.get_project_daily_total(project)
    finally:
        sys.stdout.write("\x1b[?1049l\x1b[?25h")
        sys.stdout.flush()

    if stopped_externally:
        console.print("[dim]Session stopped from another terminal.[/dim]")
        return

    result = db.stop_session(active_id)
    if result is None:
        console.print("[dim]Session already stopped.[/dim]")
        return

    proj, start, end, duration, saved = result
    if not saved:
        console.print("[yellow]Session < 1 min — discarded.[/yellow]")
        return
    colors = load_colors()
    render_stop_summary(proj, start, end, duration, colors)
