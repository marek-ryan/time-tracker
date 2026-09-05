# tt — Time Tracker

Minimal CLI + TUI time tracker. SQLite storage, no cloud, no accounts.

---

## Installation

```bash
pip install -e .
```

Requires Python ≥ 3.11. Dependencies: `rich`, `textual>=0.60.0`.

---

## Usage

### TUI (default)

```bash
tt          # launch full-screen TUI
tt tui      # same, explicit alias
```

### CLI commands

```bash
tt start <project>               # start tracking (live full-screen timer)
tt start <project> -n "note"     # start with note
tt stop                          # stop current session
tt status                        # show active session(s)
tt cancel                        # discard active session without saving
tt log                           # sessions from last 7 days
tt log -d 30                     # sessions from last 30 days
tt report                        # interactive report (arrow keys / hjkl to navigate)
tt report -p week                # open on week tab
tt report -p month --project X   # filter to one project
tt add <project> --start 09:00 --end 12:30           # add past session for today
tt add <project> --start 09:00 --end 12:30 --date 2026-02-18  # specific date
tt add <project> --start 09:00 --end 12:30 -n "note"
tt edit 1 --start 10:00          # fix start time on row #1 (most recent)
tt edit 1 --end 18:00            # fix end time
tt edit 1 -n "updated note"      # update note
tt delete 3                      # delete row #3 (with confirmation)
tt list                          # show all known projects
tt resume                        # resume last session with original start time
tt merge 1 2                     # merge rows #1 and #2 (span mode)
tt merge 1 2 -t                  # merge (sum durations mode)
tt export                        # export markdown to Obsidian vault
tt export --output /path/file.md # export to custom path
```

Row numbers in `tt log` are display-only (newest = #1). `edit`/`delete` use these numbers.

---

## Storage

| Path | Contents |
|------|----------|
| `~/.local/share/tt/tt.db` | SQLite database |
| `~/.config/tt/config.toml` | Project → color mappings |

Both paths follow XDG spec (`$XDG_DATA_HOME`, `$XDG_CONFIG_HOME`).

### Colors

Auto-assigned on first `tt start <project>`. To override, edit `~/.config/tt/config.toml`:

```toml
[colors]
Blog = "bright_magenta"
Thesis = "bright_cyan"
```

Valid colors: `red`, `green`, `blue`, `yellow`, `magenta`, `cyan`, `white`, and `bright_` variants of each.

---

## TUI Layout

```
┌─[1] Timers──────────────┐┌─[4] Log────────────────────────────────────────┐
│ ▸ Blog     01:23:45      ││  #  Date        Project   Start  End   Duration │
│   Thesis   00:15:30      ││▸ 1  2026-03-09  Blog      09:00 12:30  3h 30m   │
│                          ││  2  2026-03-08  Thesis    14:00 18:00  4h 00m   │
├─[2] Projects─────────────┤│  3  2026-03-07  Blog      10:00 11:30  1h 30m   │
│▸ Blog          45h 30m   ││                                                  │
│  Thesis        32h 15m   ││                                                  │
├─[3] Report───────────────┤│                                                  │
│ This week    23h 45m     ││                                                  │
│ ████████████████████████ ││                                                  │
│ Last week    18h 20m     ││                                                  │
│ ██████████████████       ││                                                  │
└──────────────────────────┘└────────────────────────────────────────────────┘
 s: start  e: edit  d: delete  Space: select  m: merge  r: resume  ?: help  q: quit
```

Left column is fixed at 36 columns. Right column (Log) takes the remaining width.

---

## TUI Keybindings

`?` opens a searchable cheat sheet in the app, laid out as cards across
the full screen. Type in it to filter: one character is a case-sensitive
key lookup, more than one searches the descriptions and section names.

### Global (always active)

| Key | Action |
|-----|--------|
| `1` `2` `3` `4` | Focus Timers / Projects / Report / Log |
| `h` / `l` | Previous / next panel |
| `Tab` / `Shift+Tab` | Next / previous panel |
| `s` | Start new session |
| `a` | Add a past session |
| `?` | Cheat sheet |
| `Ctrl+P` | Command palette |
| `q` | Quit (asks first) |
| `Ctrl+Q` | Quit at once, no confirmation |

### Timers panel (focus with `1`)

| Key | Action |
|-----|--------|
| `j` / `k` | Select timer |
| `e` | Edit project, start time or note |
| `p` | Pause (keeps elapsed time) |
| `x` | Stop selected timer |

### Projects panel (focus with `2`)

| Key | Action |
|-----|--------|
| `j` / `k` | Navigate |
| `Enter` / `Space` | Filter log + report by this project |
| `s` | Start session for selected project |
| `r` | Rename project |
| `c` | Change project color |
| `Esc` | Clear filter |

### Report panel (focus with `3`)

| Key | Action |
|-----|--------|
| `d` / `w` / `m` | Day / week / month view |
| `j` / `k` | Older / newer period |
| `t` | Jump to today |
| `f` | Fullscreen |
| `↑` / `↓` | Scroll |
| `h` / `l` | Previous / next view (fullscreen only) |

### Log panel (focus with `4`)

| Key | Action |
|-----|--------|
| `j` / `↓` | Move down |
| `k` / `↑` | Move up |
| `g` | Jump to top (newest) |
| `G` | Jump to bottom (oldest) |
| `e` | Edit selected session |
| `d` | Delete selected / all marked sessions |
| `Space` | Toggle multi-select mark |
| `m` | Merge marked sessions (requires 2+) |
| `r` | Resume selected session (moves to active) |
| `y` | Copy note to clipboard |
| `f` | Fullscreen |
| `/` | Open filter input |
| `Esc` | Clear filter, then selection |

### Modals

| Key | Action |
|-----|--------|
| `Tab` | Next field |
| `Shift+Tab` | Previous field |
| `↑` / `↓` | Pick a project from the list |
| `Enter` | Confirm / save |
| `Ctrl+↑↓` | ±15 min on a time, ±1 day on a date |
| `Ctrl+Shift+↑↓` | ±1 hour on a time field |
| `y` / `n` | Answer a confirmation |
| `Esc` | Cancel |

**Start Session**: fuzzy project picker. Type to filter list, `↑↓` to navigate list, `Enter` to select, `Tab` to jump to note field.

**Edit Session**: pre-filled start (HH:MM), end (HH:MM), note. Validates end > start.

**Delete**: shows sessions to delete, `y` to confirm, `n`/`Esc` to cancel.

**Merge**: shows two selected sessions, `t` to toggle Span/Sum mode, `Enter` to merge.

---

## Architecture

```
tt/
├── cli.py          # argparse entry point + all 14 subcommand handlers
├── db.py           # SQLite layer — raw sqlite3, no ORM
├── config.py       # project→color config (TOML, XDG paths)
├── display.py      # Rich rendering for CLI output (tables, bars, status)
├── timer.py        # full-screen ANSI timer for `tt start` CLI
├── interactive.py  # legacy interactive report for `tt report` CLI
└── tui/
    ├── app.py              # Textual App, layout, global keybindings
    ├── styles.tcss         # Textual CSS (LazyGit-inspired dark theme)
    ├── panels/
    │   ├── timers.py       # [1] live active timers, updates every 1s
    │   ├── log.py          # [2] session DataTable, multi-select, actions
    │   ├── projects.py     # [3] project list with totals, filter control
    │   └── report.py       # [4] weekly bar chart
    └── modals/
        ├── start.py        # start session dialog (project picker + note)
        ├── edit.py         # edit session times/note
        ├── delete.py       # delete confirmation
        ├── merge.py        # merge two sessions (span vs sum)
        └── help.py         # searchable keybinding cheat sheet
```

### Data flow

**Starting a session from TUI:**
1. `s` → `StartSessionModal` collects project + note
2. `App._on_session_started()` calls `db.start_session()` and `assign_color()`
3. `TimersPanel` picks it up on next 1s poll

**Starting a session from CLI (`tt start`):**
1. `db.start_session()` → full-screen ANSI timer via `timer.py`
2. `Ctrl+C` or `tt stop` from another terminal ends it
3. TUI picks up the stopped session on next 5s log poll

**Both paths share the same DB** — CLI and TUI can run simultaneously. TUI detects CLI changes within its poll interval (1s for timers, 5s for log, 30s for projects/report).

### Database schema

```sql
CREATE TABLE sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    project      TEXT    NOT NULL,
    start_ts     TEXT    NOT NULL,   -- UTC ISO-8601
    end_ts       TEXT    NOT NULL,   -- UTC ISO-8601
    duration_sec REAL    NOT NULL,
    note         TEXT
);

CREATE TABLE active (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,  -- was CHECK(id=1), migrated
    project      TEXT NOT NULL,
    start_ts     TEXT NOT NULL,
    note         TEXT
);
```

All timestamps stored as UTC ISO-8601. Display converts to local timezone via `.astimezone()`. `active` table supports multiple concurrent sessions (migrated from single-session constraint in the original schema).

### Row numbering

`tt log` displays sessions newest-first with a 1-based `#` counter. `edit`/`delete` CLI commands take this row number and resolve it via `ORDER BY start_ts DESC OFFSET n-1`. The number is display-only — it doesn't correspond to SQLite `id`.

---

## Known Issues / In Progress

| # | Issue | Status |
|---|-------|--------|
| 1 | `Tab` in Start Session modal skips through ListView before reaching Note field | Fixed — `lv.can_focus = False` in `on_mount` |
| 2 | `border_title` with Rich markup filter indicator errors in Textual 8.x | Fixed — plain text with `·` separator |
| 3 | `ListView.clear()` is async in Textual 8.x — project list rebuild on keypress may lag | Known |

---

## Development Notes

### Textual 8.x gotchas

- **Never name a method `_render()` in a `Static` subclass.** It overrides Textual's internal rendering method and causes `'NoneType' object has no attribute 'get_height'` at layout time. Use `_rebuild_display()` or similar.
- **`Static("")` with empty initial content** can cause rendering errors during layout. Always initialise with at least a loading placeholder string.
- **`border_title` parses Rich markup** — avoid `[[tag]]` bracket escaping syntax; use direct markup or plain text.
- **`ListView.clear()` returns `AwaitRemove`** in Textual 8.x — works without `await` but timing is non-deterministic.
- **`Tab` focus order** includes all focusable widgets in compose order, including `ListView`. To skip a widget in Tab order, set `can_focus=False`.

### Adding a new panel

1. Create `tt/tui/panels/mypanel.py`, subclass `Static` (or `Vertical` if it contains widgets)
2. Set `BORDER_TITLE`, `BINDINGS`
3. Use `_rebuild_display()` (not `_render()`) to update content
4. Add to `app.py` `compose()` and wire up a focus action

### Adding a new modal

1. Create `tt/tui/modals/mymodal.py`, subclass `ModalScreen`
2. `self.dismiss(result)` to close and return a value
3. Caller uses `self.app.push_screen(MyModal(), callback)` where `callback(result)` handles the return

### Running tests (none configured yet)

```bash
python -c "from tt.tui.app import TimeTrackerApp; print('imports OK')"
python -m tt.cli log
```
