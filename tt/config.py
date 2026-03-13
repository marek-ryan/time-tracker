from __future__ import annotations

import os
import tomllib
from pathlib import Path


DEFAULT_PALETTE = [
    "bright_green",
    "bright_blue",
    "bright_magenta",
    "bright_cyan",
    "bright_yellow",
    "bright_red",
]

VALID_COLORS = {
    "red", "green", "blue", "yellow", "magenta", "cyan", "white",
    "bright_red", "bright_green", "bright_blue", "bright_magenta",
    "bright_cyan", "bright_yellow",
    # Extended 256-color names
    "orange1", "dark_orange", "orange_red1", "indian_red", "salmon1",
    "light_coral", "hot_pink", "deep_pink1", "medium_violet_red",
    "gold1", "light_goldenrod1", "khaki1", "purple", "medium_purple1",
    "blue_violet", "dark_violet", "medium_orchid", "plum1",
    "cornflower_blue", "royal_blue1", "dodger_blue1", "deep_sky_blue1",
    "dark_turquoise", "medium_spring_green", "spring_green1",
    "aquamarine1", "turquoise2", "chartreuse1", "pale_green1", "sea_green1",
}


def get_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg else Path.home() / ".config"
    cfg_dir = base / "tt"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir / "config.toml"


def load_colors() -> dict[str, str]:
    path = get_config_path()
    if not path.exists():
        return {}
    with path.open("rb") as f:
        data = tomllib.load(f)
    return data.get("colors", {})


def save_colors(colors: dict[str, str]) -> None:
    path = get_config_path()
    tmp = path.with_suffix(".toml.tmp")
    lines = ["[colors]\n"]
    for project, color in sorted(colors.items()):
        lines.append(f'{project} = "{color}"\n')
    tmp.write_text("".join(lines), encoding="utf-8")
    os.replace(tmp, path)


def rename_project_color(old_name: str, new_name: str, colors: dict) -> dict:
    if old_name in colors:
        colors[new_name] = colors.pop(old_name)
        save_colors(colors)
    return colors


def get_project_color(project: str, colors: dict[str, str]) -> str:
    return colors.get(project, "white")


def assign_color(project: str, colors: dict[str, str]) -> dict[str, str]:
    if project in colors:
        return colors
    used = set(colors.values())
    for color in DEFAULT_PALETTE:
        if color not in used:
            colors[project] = color
            save_colors(colors)
            return colors
    # all defaults used — cycle by index
    idx = len(colors) % len(DEFAULT_PALETTE)
    colors[project] = DEFAULT_PALETTE[idx]
    save_colors(colors)
    return colors
