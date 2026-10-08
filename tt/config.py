from __future__ import annotations

import fcntl
import io
import json
import os
import re
import secrets
import stat
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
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
}

DEFAULT_EXPORT_NAME = "time-tracking.md"

_COLORS_HEADER = re.compile(r"""^\s*\[\s*(colors|"colors"|'colors')\s*\]\s*(#.*)?$""")
_TABLE_HEADER = re.compile(r"^\s*\[")
# `key = "value"` as older versions wrote it, with the key unquoted, or
# as written by hand: single quotes, a comment after it.
_LOOSE_PAIR = re.compile(
    r"""^\s*(?P<key>\S.*?)\s*=\s*(?:"(?P<dq>[^"\\]*)"|'(?P<sq>[^']*)')(?P<comment>\s*#.*?)?\s*$"""
)

# A JSON string is a valid TOML basic string, except that TOML wants DEL
# escaped. \x85, \u2028 and \u2029 are legal TOML, but str.splitlines()
# breaks lines at them, so they are escaped for any tool reading that way.
_TOML_ESCAPES = str.maketrans({
    "\x7f": "\\u007f",
    "\x85": "\\u0085",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
})


def get_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg else Path.home() / ".config"
    cfg_dir = base / "tt"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir / "config.toml"


class ConfigError(Exception):
    """config.toml couldn't be read or saved. The message is for the user."""


def write_atomic(path: Path, text: str) -> None:
    """Replace a file with text in one rename, so no reader sees half of it.

    The temporary name is unique per call: with a fixed one, two saves at
    once truncated each other's file and one could rename an empty file
    over the real one. A symlink is followed to its file first, since
    renaming over the link itself turned it into a plain file and left
    the file it pointed at (a Stow dotfile, a note in a vault) behind.
    """
    path = Path(os.path.realpath(path))
    tmp = path.with_name(f".{path.name}.{os.getpid()}-{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "x", encoding="utf-8") as f:
            f.write(text)
        try:
            os.chmod(tmp, stat.S_IMODE(path.stat().st_mode))
        except FileNotFoundError:
            pass
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _read_text() -> str | None:
    try:
        text = get_config_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # tomllib refuses the byte order mark some editors put first.
    return text.removeprefix("\ufeff")


def _read_for_update(path: Path) -> str:
    """The file as it is, before a save rewrites it.

    Strict where loading is lenient: a file that can't be read is not an
    empty one, and saving over it lost export_path and every color, and a
    byte that isn't UTF-8 came back as U+FFFD for good.
    """
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return ""
    except OSError as exc:
        raise ConfigError(f"Can't read {path}: {exc.strerror or exc}.") from exc
    try:
        return data.decode("utf-8").removeprefix("\ufeff")
    except UnicodeDecodeError:
        raise ConfigError(f"{path} isn't UTF-8, so tt leaves it alone.") from None


def _lines(text: str) -> list[str]:
    # Split at \n only. TOML reads \x85 and \u2028 as plain text in a key,
    # but str.splitlines() breaks there, and a name holding "\u2028[x]"
    # then looked like a table header and tore the file apart.
    return io.StringIO(text, newline="\n").readlines()


def load_config() -> dict:
    """The parsed config.toml, or {} when it is missing.

    A file that isn't valid TOML, as older versions wrote with bare keys
    in [colors], gives up what it can line by line, so one bad line
    doesn't cost export_path or every color.
    """
    text = _read_text()
    if text is None:
        return {}
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return _salvage(text)


def config_problem() -> str | None:
    """Why config.toml can't be used as written, or None when it can.

    load_config() carries on with what it can read, so without this a
    hand edit that broke the file quietly cost export_path.
    """
    try:
        path = get_config_path()
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    except OSError as exc:
        return f"Can't read config.toml: {exc.strerror or exc}."
    try:
        tomllib.loads(text.removeprefix("\ufeff"))
    except tomllib.TOMLDecodeError as exc:
        return f"{path} isn't valid TOML ({exc}), so only the lines tt could read count."
    return None


def _is_table_header(line: str) -> bool:
    # Older versions wrote names like "[/x]proj" as bare keys; that line is a pair.
    if _COLORS_HEADER.match(line):
        return True
    return bool(_TABLE_HEADER.match(line)) and not _LOOSE_PAIR.match(line)


def _flatten(table: dict, prefix: str = "") -> dict[str, object]:
    # An unquoted "client.acme" key parses as a nested table; rebuild the name.
    flat: dict[str, object] = {}
    for key, value in table.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{name}."))
        else:
            flat[name] = value
    return flat


def _unquote(key: str) -> str:
    if len(key) >= 2 and key[0] == key[-1] == '"':
        try:
            return json.loads(key)
        except ValueError:
            return key[1:-1]
    if len(key) >= 2 and key[0] == key[-1] == "'":
        return key[1:-1]
    return key


def _read_pair(line: str) -> tuple[str, object, str] | None:
    """(name, value, trailing comment) of a line in [colors], or None if it isn't one."""
    if not line.strip() or line.lstrip().startswith("#"):
        return None
    loose = _LOOSE_PAIR.match(line)
    comment = (loose["comment"] or "") if loose else ""
    try:
        pairs = _flatten(tomllib.loads(line))
    except tomllib.TOMLDecodeError:
        if not loose:
            return None
        value = loose["dq"] if loose["dq"] is not None else loose["sq"]
        return _unquote(loose["key"]), value, comment
    if len(pairs) != 1:
        return None
    ((name, value),) = pairs.items()
    return name, value, comment


def _salvage(text: str) -> dict:
    """Settings above the first table and `name = "color"` lines in [colors]."""
    data: dict = {}
    colors: dict[str, str] = {}
    table: str | None = None
    for line in text.split("\n"):
        if _is_table_header(line):
            table = "colors" if _COLORS_HEADER.match(line) else "other"
            continue
        if table is None:
            try:
                data.update(tomllib.loads(line))
            except tomllib.TOMLDecodeError:
                pass
        elif table == "colors":
            pair = _read_pair(line)
            if pair and isinstance(pair[1], str):
                colors[pair[0]] = pair[1]
    data["colors"] = colors
    return data


def load_colors() -> dict[str, str]:
    """Project to color mapping. Never raises: a broken file gives up what it can."""
    table = load_config().get("colors", {})
    if not isinstance(table, dict):
        return {}
    return {name: color for name, color in _flatten(table).items() if isinstance(color, str)}


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).translate(_TOML_ESCAPES)


@contextmanager
def _locked() -> Iterator[None]:
    """Hold an exclusive lock on the config folder for a load, change and save.

    Without it two tt processes each loaded the colors, added a project
    and saved, and the later save dropped the other one's project. The
    folder is locked rather than a lock file, so nothing extra is left in it.
    """
    try:
        fd = os.open(get_config_path().parent, os.O_RDONLY)
    except OSError as exc:
        raise ConfigError(f"Can't open the config folder: {exc.strerror or exc}.") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as exc:
            raise ConfigError(f"Can't lock the config folder: {exc.strerror or exc}.") from exc
        yield
    finally:
        os.close(fd)


def _pair_line(project: str, color: str, comment: str = "") -> str:
    return f"{_toml_string(project)} = {_toml_string(color)}{comment}\n"


def _update_section(body: list[str], colors: dict[str, str]) -> list[str]:
    """
    The lines under [colors] with colors applied.

    Comments, blank lines and lines tt can't read stay as they were, a
    changed color keeps the comment after it, a project no longer there
    loses its line, and new projects go after the last one. Regenerating
    the table dropped every comment in it, and a line salvage skipped,
    like one with a typo, was gone for good.
    """
    out: list[str] = []
    seen: set[str] = set()
    after_last_pair = 0
    for line in body:
        pair = _read_pair(line)
        if pair is None:
            out.append(line)
            continue
        name, color, comment = pair
        if name not in colors and not isinstance(color, str):
            # Not a color, so not tt's to drop.
            out.append(line)
            continue
        if name not in colors or name in seen:
            continue
        seen.add(name)
        if colors[name] != color or not _valid_toml(line):
            line = _pair_line(name, colors[name], comment.rstrip())
        out.append(line)
        after_last_pair = len(out)
    if after_last_pair and not out[after_last_pair - 1].endswith("\n"):
        out[after_last_pair - 1] += "\n"
    out[after_last_pair:after_last_pair] = [
        _pair_line(name, color) for name, color in sorted(colors.items()) if name not in seen
    ]
    return out


def _valid_toml(line: str) -> bool:
    try:
        tomllib.loads(line)
    except tomllib.TOMLDecodeError:
        return False
    return True


def _write_colors(colors: dict[str, str]) -> None:
    try:
        path = get_config_path()
        lines = _lines(_read_for_update(path))
    except OSError as exc:
        raise ConfigError(f"Can't open the config folder: {exc.strerror or exc}.") from exc
    start = next((i for i, line in enumerate(lines) if _COLORS_HEADER.match(line)), None)
    if start is None:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        if lines and lines[-1].strip():
            lines.append("\n")
        lines.append("[colors]\n")
        lines.extend(_pair_line(name, color) for name, color in sorted(colors.items()))
    else:
        if not lines[start].endswith("\n"):
            lines[start] += "\n"
        end = next(
            (i for i in range(start + 1, len(lines)) if _is_table_header(lines[i])),
            len(lines),
        )
        lines[start + 1:end] = _update_section(lines[start + 1:end], colors)

    try:
        write_atomic(path, "".join(lines))
    except OSError as exc:
        raise ConfigError(f"Can't save {path}: {exc.strerror or exc}.") from exc


def save_colors(colors: dict[str, str]) -> None:
    """Write the [colors] table, leaving the rest of config.toml as it was.
    Raises ConfigError when the file can't be read back or written."""
    with _locked():
        _write_colors(colors)


@contextmanager
def editing_colors() -> Iterator[dict[str, str]]:
    """The colors as saved, written back on leaving the block if they changed.

    Load and save happen under one lock, so another tt saving at the same
    moment neither loses this change nor has its own lost.
    """
    with _locked():
        colors = load_colors()
        before = dict(colors)
        yield colors
        if colors != before:
            _write_colors(colors)


def rename_project_color(old_name: str, new_name: str, colors: dict) -> dict:
    """Move a color to the new name. Renaming into an existing project keeps its color."""
    with editing_colors() as current:
        if old_name in current:
            current.setdefault(new_name, current.pop(old_name))
    colors.clear()
    colors.update(current)
    return colors


def get_project_color(project: str, colors: dict[str, str]) -> str:
    return colors.get(project, "white")


def _next_color(colors: dict[str, str]) -> str:
    used = set(colors.values())
    for color in DEFAULT_PALETTE:
        if color not in used:
            return color
    # All defaults taken, so cycle through them.
    return DEFAULT_PALETTE[len(colors) % len(DEFAULT_PALETTE)]


def assign_color(project: str, colors: dict[str, str]) -> dict[str, str]:
    if project in colors:
        return colors
    with editing_colors() as current:
        if project not in current:
            current[project] = _next_color(current)
    colors.update(current)
    return colors


def _misplaced_export_path(config: dict) -> str | None:
    colors = config.get("colors")
    value = colors.get("export_path") if isinstance(colors, dict) else None
    # A project that really is called export_path has a color for a value.
    return value if isinstance(value, str) and value not in VALID_COLORS else None


def export_path_misplaced() -> bool:
    """True when export_path sits under [colors], where TOML files it as a project."""
    config = load_config()
    return "export_path" not in config and _misplaced_export_path(config) is not None


def get_export_path() -> Path:
    """Where `tt export` writes: export_path from config.toml, else a file in the data dir.

    A relative export_path is taken from the config folder, not from
    wherever tt happens to run. One appended under [colors] still counts.
    """
    config = load_config()
    value = config.get("export_path", _misplaced_export_path(config))
    if isinstance(value, str) and value.strip():
        path = Path(value.strip()).expanduser()
        return path if path.is_absolute() else get_config_path().parent / path
    from tt.db import get_db_path

    return get_db_path().parent / DEFAULT_EXPORT_NAME
