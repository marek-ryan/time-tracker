from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Label, Static

from tt.config import ConfigError, editing_colors, load_colors
from tt.tui.utils import clip

# Standard 16-color ANSI palette — works reliably in all terminals (Kitty, etc.)
NAMED_COLORS = [
    "red",
    "green",
    "blue",
    "yellow",
    "magenta",
    "cyan",
    "white",
    "bright_red",
    "bright_green",
    "bright_blue",
    "bright_yellow",
    "bright_magenta",
    "bright_cyan",
]


class ColorPickerModal(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Cancel", show=True),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("down", "cursor_down", "Down", show=False),
        Binding("up", "cursor_up", "Up", show=False),
        Binding("enter", "select_color", "Select", show=True),
    ]

    def __init__(self, project: str) -> None:
        super().__init__()
        self._project = project
        self._selected_idx = 0
        colors = load_colors()
        current = colors.get(project)
        if current in NAMED_COLORS:
            self._selected_idx = NAMED_COLORS.index(current)

    def compose(self) -> ComposeResult:
        with Vertical(id="color-dialog"):
            yield Label(f"Color — {clip(self._project)}", id="modal-title", markup=False)
            yield Static("", id="color-list")
            yield Static(
                "[dim]j/k[/dim]: navigate  [dim]Enter[/dim]: apply  [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._rebuild_list()
        self.focus()

    def _rebuild_list(self) -> None:
        output = Text()
        for i, color in enumerate(NAMED_COLORS):
            if i > 0:
                output.append("\n")
            cursor = "▸" if i == self._selected_idx else " "
            label = color.replace("_", " ")
            output.append(f" {cursor} ")
            output.append("██ ", style=color)
            output.append(label, style=color)
        self.query_one("#color-list", Static).update(output)

    def action_cursor_up(self) -> None:
        self._selected_idx = max(0, self._selected_idx - 1)
        self._rebuild_list()

    def action_cursor_down(self) -> None:
        self._selected_idx = min(len(NAMED_COLORS) - 1, self._selected_idx + 1)
        self._rebuild_list()

    def action_select_color(self) -> None:
        chosen = NAMED_COLORS[self._selected_idx]
        try:
            with editing_colors() as colors:
                colors[self._project] = chosen
        except ConfigError as exc:
            self.app.notify(str(exc), severity="error", timeout=5, markup=False)
            self.dismiss(None)
            return
        self.dismiss(chosen)

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)
