"""
Confirmations that list sessions one per line: delete, merge and resume.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from rich.cells import cell_len
from textual import events
from textual.containers import Horizontal
from textual.screen import ModalScreen
from textual.widgets import Label

from tt.display import fmt_duration
from tt.tui.utils import clip

_MIN_WIDTH = 56


def describe(start_ts: str, end_ts: str, duration_sec: float) -> str:
    """Day, times and duration of a session, as the dialogs list it.

    The duration is right-aligned to a fixed width: the details sit
    right of the name, so "1h 59m" put a row's date a cell off from a
    row with "20m 36s".
    """
    start = datetime.fromisoformat(start_ts).astimezone()
    end = datetime.fromisoformat(end_ts).astimezone()
    return f"{start:%a %d %b}  {start:%H:%M}–{end:%H:%M}  {fmt_duration(duration_sec):>7}"


class SessionListModal(ModalScreen):
    """
    A dialog that widens to its longest session line, from 56 columns up
    to 90% of the screen. Past that the project names are cut short and
    the times never are: at a fixed 56 a long name pushed the duration
    out of sight.

    The dialog is the `.session-dialog` container.
    """

    def __init__(self) -> None:
        super().__init__()
        self._widest = 0

    def session_row(self, row: sqlite3.Row) -> Horizontal:
        name = clip(row["project"])
        details = describe(row["start_ts"], row["end_ts"], row["duration_sec"])
        self._widest = max(self._widest, cell_len(name) + 2 + cell_len(details))
        return Horizontal(
            Label(name, classes="row-name", markup=False),
            Label(details, classes="row-details", markup=False),
            classes="session-row",
        )

    def on_resize(self, event: events.Resize) -> None:
        dialog = self.query_one(".session-dialog")
        # Border and padding, plus the row's own padding, plus the
        # scrollbar of a list that scrolls.
        chrome = dialog.styles.gutter.width + 2 + len(self.query(".form-fields"))
        dialog.styles.width = max(_MIN_WIDTH, min(self._widest + chrome, event.size.width * 9 // 10))
