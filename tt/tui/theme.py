"""Follow the desktop theme: the colors.json the theme switcher writes."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

from textual.color import Color, ColorParseError
from textual.theme import BUILTIN_THEMES, Theme

# tt's own look, which styles.tcss reads through these variables. It stays
# under genfukei, without a theme file and under any palette theme.
CHROME = {
    "tt-screen": "ansi_default",
    "tt-frame": "#444444",
    "tt-frame-title": "#444444",
    "tt-focus": "#e78a4e",
    "tt-cursor": "#2e4a6e",
    "tt-panel": "#252525",
    "tt-field": "#2a2a2a",
    "tt-input": "#333333",
    "tt-input-border": "#555555",
    "tt-stripe": "#222222",
    "tt-detail": "#1a1a2e",
    "tt-key": "#3a3a3a",
    "tt-keycap": "#3c3836",
    "tt-keycap-text": "#ebdbb2",
    "tt-faint": "#666666",
}

# The colors.json ui role behind each variable under any other theme.
ROLES = {
    "tt-screen": "bg",
    "tt-frame": "frame",
    "tt-frame-title": "muted",
    "tt-focus": "accent",
    "tt-cursor": "selection",
    "tt-panel": "surface",
    "tt-field": "surface_alt",
    "tt-input": "surface_alt",
    "tt-input-border": "frame",
    "tt-stripe": "raised",
    "tt-detail": "tile",
    "tt-key": "hover",
    "tt-keycap": "hover",
    "tt-keycap-text": "text_bright",
    "tt-faint": "muted",
    "text-muted": "dim",
}


def colors_path() -> Path:
    folder = os.environ.get("THEME_CURRENT") or Path.home() / ".local/state/theme/current"
    return Path(folder) / "colors.json"


def theme_stamp() -> tuple[str, float] | None:
    """Changes when the switcher points current elsewhere or rewrites the file."""
    path = colors_path()
    try:
        return os.path.realpath(path), path.stat().st_mtime
    except OSError:
        return None


def desktop_theme() -> Theme | None:
    """The desktop theme for Textual, or None to keep tt's own look."""
    try:
        data = json.loads(colors_path().read_text())
        if data["version"] != 1 or data["name"] == "genfukei":
            return None
        ui = {role: Color.parse(value).hex for role, value in data["ui"].items()}
        variables = {var: ui[role] for var, role in ROLES.items()}
        # The terminal's background, so tt meets kitty's padding without a seam.
        variables["tt-screen"] = Color.parse(data["term"]["background"]).hex
        # Warning and success keep textual-dark's colors: they mean something.
        return replace(
            BUILTIN_THEMES["textual-dark"],
            name="desktop",
            primary=ui["accent"],
            secondary=ui["secondary"],
            accent=ui["accent"],
            error=ui["error"],
            foreground=ui["text"],
            background=ui["bg"],
            surface=ui["surface"],
            panel=ui["raised"],
            variables=variables,
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ColorParseError):
        return None
