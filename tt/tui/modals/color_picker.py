from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Label, Static

from tt.config import load_colors, save_colors

# Curated named colors that render well in 256-color terminals (Kitty, etc.)
# All are regular text names — no hex codes.
NAMED_COLORS = [
    # Standard terminal colors
    "red",
    "green",
    "blue",
    "yellow",
    "magenta",
    "cyan",
    "white",
    # Bright variants
    "bright_red",
    "bright_green",
    "bright_blue",
    "bright_yellow",
    "bright_magenta",
    "bright_cyan",
    # Extended 256-color palette — warm
    "orange1",
    "dark_orange",
    "orange_red1",
    "indian_red",
    "salmon1",
    "light_coral",
    "hot_pink",
    "deep_pink1",
    "medium_violet_red",
    "gold1",
    "light_goldenrod1",
    "khaki1",
    # Extended 256-color palette — cool
    "purple",
    "medium_purple1",
    "blue_violet",
    "dark_violet",
    "medium_orchid",
    "plum1",
    "cornflower_blue",
    "royal_blue1",
    "dodger_blue1",
    "deep_sky_blue1",
    "dark_turquoise",
    "medium_spring_green",
    "spring_green1",
    "aquamarine1",
    "turquoise2",
    "chartreuse1",
    "pale_green1",
    "sea_green1",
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
            yield Label(f"Color — {self._project}", id="modal-title")
            with VerticalScroll(id="color-scroll"):
                yield Static("", id="color-list")
            yield Static(
                "[dim]j/k[/dim]: navigate  [dim]Enter[/dim]: apply  [dim]Esc[/dim]: cancel",
                id="modal-hint",
            )

    def on_mount(self) -> None:
        self._rebuild_list()
        self.focus()

    def _rebuild_list(self) -> None:
        lines = []
        for i, color in enumerate(NAMED_COLORS):
            cursor = "▸" if i == self._selected_idx else " "
            label = color.replace("_", " ")
            lines.append(f" {cursor} [{color}]██ {label}[/{color}]")
        self.query_one("#color-list", Static).update("\n".join(lines))
        # Scroll to keep selected item visible
        scroll = self.query_one("#color-scroll", VerticalScroll)
        target_y = max(0, self._selected_idx - 5)
        scroll.scroll_to(y=target_y, animate=False)

    def action_cursor_up(self) -> None:
        self._selected_idx = max(0, self._selected_idx - 1)
        self._rebuild_list()

    def action_cursor_down(self) -> None:
        self._selected_idx = min(len(NAMED_COLORS) - 1, self._selected_idx + 1)
        self._rebuild_list()

    def action_select_color(self) -> None:
        chosen = NAMED_COLORS[self._selected_idx]
        colors = load_colors()
        colors[self._project] = chosen
        save_colors(colors)
        self.dismiss(chosen)

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)
