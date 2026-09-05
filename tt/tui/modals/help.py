"""
The cheat sheet, with a search line.

Structured data rather than a block of prose: it can be filtered, and a
test can assert that every binding the app declares actually appears
here. A key that exists but is undocumented is a key nobody finds.
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Static

# (section, [(keys, what it does)]). An empty key makes the line prose,
# which is how a panel gets a sentence of explanation before its keys.
SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("GLOBAL", [
        ("1 2 3 4", "jump to Timers / Projects / Report / Log"),
        ("h / l", "previous / next panel"),
        ("s", "start a new session"),
        ("a", "add a session that already happened"),
        ("?", "this cheat sheet"),
        ("q", "quit, after confirming"),
    ]),
    ("TIMERS PANEL  (1)", [
        ("", "What is running right now, counting up."),
        ("j / k", "select a timer"),
        ("e", "edit project, start time or note"),
        ("p", "pause; the elapsed time is kept"),
        ("x", "stop the selected timer"),
    ]),
    ("PROJECTS PANEL  (2)", [
        ("j / k", "move down / up"),
        ("Enter / Space", "filter log and report by project"),
        ("s", "start a session here"),
        ("r", "rename the project"),
        ("c", "change its colour"),
        ("Esc", "clear the filter"),
    ]),
    ("REPORT PANEL  (3)", [
        ("d / w / m", "day / week / month view"),
        ("j / k", "older / newer period"),
        ("t", "jump back to today"),
        ("f", "fullscreen the report"),
        ("↑ / ↓", "scroll up / down"),
        ("h / l", "previous / next view, fullscreen only"),
        ("", "PgUp / PgDn and Home / End scroll too."),
    ]),
    ("LOG PANEL  (4)", [
        ("j / k", "move down / up"),
        ("g", "jump to the newest row"),
        ("G", "jump to the oldest row"),
        ("e", "edit the selected session"),
        ("d", "delete the selected or marked rows"),
        ("Space", "mark a row for multi-select"),
        ("m", "merge the marked rows, 2 or more"),
        ("r", "resume it; paused rows resume at once"),
        ("y", "copy the note to the clipboard"),
        ("f", "fullscreen the log"),
        ("/", "filter by project or note"),
        ("Esc", "clear the filter, then the marks"),
        ("", "Arrows work like j / k; PgUp / PgDn"),
        ("", "jump a screen."),
    ]),
    ("DIALOGS", [
        ("", "Start, add, edit, merge and the confirmations"),
        ("", "all take the same keys."),
        ("Tab", "next field"),
        ("Shift+Tab", "previous field"),
        ("↑ / ↓", "pick a project from the list"),
        ("j / k", "move in the colour list"),
        ("Enter", "confirm or save"),
        ("Ctrl+↑↓", "±15 min on a time, ±1 day on a date"),
        ("Ctrl+Shift+↑↓", "±1 hour on a time field"),
        ("t", "merge: switch span / sum"),
        ("y / n", "answer a confirmation"),
        ("Esc", "cancel"),
    ]),
]


def tokens(keys: str) -> list[str]:
    """
    Split a key string into the individual keys it names.

    Separators only count when spaced, so "j / k" is two keys while a
    bare "/" is the log filter key and "Ctrl+↑↓" is one chord.
    Splitting on the bare characters made the filter key document
    itself out of existence.

    Args:
        keys: The key column of one cheat sheet entry.

    Returns:
        Every key named in that column.
    """
    for separator in (" / ", " + ", " · "):
        keys = keys.replace(separator, " ")
    return [t for t in keys.split() if t]


def matches(query: str, keys: str, description: str) -> bool:
    """
    Whether an entry survives the filter.

    A single character is a key lookup, so typing `g` finds jump-to-top
    rather than every line containing the letter g. Anything longer is
    a plain substring search across both the key and what it does.

    Args:
        query: What the user has typed so far.
        keys: The key column of the entry.
        description: What the entry says the key does.

    Returns:
        True if the entry should stay on screen.
    """
    query = query.strip().lower()
    if not query:
        return True
    if len(query) == 1:
        return any(t.lower() == query for t in tokens(keys))
    return query in keys.lower() or query in description.lower()


def render(query: str = "") -> str:
    """
    The cheat sheet, filtered to what matches.

    Args:
        query: What the user has typed; empty shows everything.

    Returns:
        Rich markup ready for a Static.
    """
    blocks = []
    for title, entries in SECTIONS:
        kept = [
            (keys, text) for keys, text in entries
            if not keys or matches(query, keys, text)
        ]
        # A section of nothing but prose has no keys to match, so it
        # only belongs in an unfiltered view.
        if query.strip() and not any(keys for keys, _ in kept):
            continue
        # Aligned per section, not globally: the long chord names would
        # otherwise indent every keybinding halfway across the dialog.
        width = max((len(keys) for keys, _ in kept if keys), default=0)
        lines = [f"[bold]{title}[/bold]"]
        for keys, text in kept:
            if keys:
                lines.append(f"  [cyan]{keys:<{width}}[/cyan]  {text}")
            else:
                lines.append(f"  [dim]{text}[/dim]")
        blocks.append("\n".join(lines))
    if not blocks:
        # The query is user input going into a markup string, so a
        # stray bracket must not be read as a tag. Typing "a[/b]" raised
        # MarkupError and took the whole app down.
        safe = query.strip().replace("[", "\\[")
        return f'[dim]nothing matches "{safe}"[/dim]'
    return "\n\n".join(blocks)


class HelpModal(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss_modal", "Close", show=True),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="help-dialog"):
            yield Static("[bold]Keybindings[/bold]", id="modal-title")
            yield Input(placeholder="search keys or actions", id="help-search")
            with VerticalScroll(id="help-body"):
                yield Static(render(), id="help-content")
            yield Static(
                "[dim]type to filter  ·  Esc to close[/dim]", id="modal-hint"
            )

    def on_mount(self) -> None:
        self.query_one("#help-search", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.query_one("#help-content", Static).update(render(event.value))
        body = self.query_one("#help-body", VerticalScroll)
        body.scroll_home(animate=False)

    def action_dismiss_modal(self) -> None:
        self.dismiss()
