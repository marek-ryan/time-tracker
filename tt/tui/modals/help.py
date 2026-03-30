from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static


HELP_TEXT = """\
[bold]Global[/bold]
  [cyan]h / l[/cyan]        Previous / next panel
  [cyan]1 2 3 4[/cyan]      Jump to panel
  [cyan]s[/cyan]            Start new session
  [cyan]a[/cyan]            Add past session
  [cyan]?[/cyan]            Toggle help
  [cyan]q[/cyan]            Quit (asks for confirmation)

[bold]Timers panel  (1)[/bold]
  [cyan]j / k[/cyan]        Select timer
  [cyan]e[/cyan]            Edit timer (project, start time, note)
  [cyan]p[/cyan]            Pause timer (saves elapsed time; resume with r in Log)
  [cyan]x[/cyan]            Stop selected timer

[bold]Projects panel  (2)[/bold]
  [cyan]j / k[/cyan]        Navigate
  [cyan]Enter / Space[/cyan] Filter log & report by project
  [cyan]s[/cyan]            Start session for selected project
  [cyan]r[/cyan]            Rename selected project
  [cyan]c[/cyan]            Change project color
  [cyan]Esc[/cyan]          Clear filter

[bold]Report panel  (3)[/bold]
  [cyan]d / w / m[/cyan]    Day / Week / Month view
  [cyan]j / k[/cyan]        Older / newer period
  [cyan]↑ / ↓[/cyan]        Scroll content
  [cyan]f[/cyan]            Toggle fullscreen expand
  [cyan]h / l[/cyan]        Prev / next view  (expanded mode only)
  [cyan]t[/cyan]            Jump to today

[bold]Log panel  (4)[/bold]
  [cyan]j / k[/cyan]        Navigate
  [cyan]g[/cyan]            Top        [cyan]G[/cyan]  Bottom
  [cyan]e[/cyan]            Edit selected session (incl. project name)
  [cyan]d[/cyan]            Delete selected / marked
  [cyan]Space[/cyan]        Toggle multi-select mark
  [cyan]m[/cyan]            Merge marked sessions (2+)
  [cyan]r[/cyan]            Resume selected session (⏸ paused: resumes instantly)
  [cyan]y[/cyan]            Copy note to clipboard
  [cyan]/[/cyan]            Filter by project / note
  [cyan]Esc[/cyan]          Clear selection / filter

[bold]Modals[/bold]
  [cyan]Tab[/cyan]          Next field
  [cyan]Enter[/cyan]        Confirm / save
  [cyan]y / n[/cyan]        Yes / No in confirmation dialogs
  [cyan]Ctrl+↑/↓[/cyan]    ±15 min (time) or ±1 day (date)
  [cyan]Ctrl+Shift+↑/↓[/cyan] ±1 hour (time fields)
  [cyan]Esc[/cyan]          Cancel"""


class HelpModal(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Close", show=True),
        Binding("question_mark", "dismiss_modal", "Close", show=False),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="help-dialog"):
            yield Static("[bold]Keybindings[/bold]", id="modal-title")
            yield Static(HELP_TEXT, id="help-content")
            yield Static("[dim]? / Esc — close[/dim]", id="modal-hint")

    def on_mount(self) -> None:
        self.focus()

    def action_dismiss_modal(self) -> None:
        self.dismiss()
