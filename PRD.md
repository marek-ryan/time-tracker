# PRD: Time Tracker TUI Application

## Overview

Convert the existing `tt` CLI time tracker into a full-screen TUI application using **Textual** (Python, built on Rich). The TUI adopts a **LazyGit-inspired panel layout** with bordered, numbered panels, context-sensitive keybinds in a persistent footer, and vim-style navigation.

All existing CLI commands (`tt start`, `tt stop`, `tt log`, etc.) continue to work independently. Running `tt` with no arguments launches the TUI.

---

## Current State

### Existing Architecture
- **Framework**: argparse + rich
- **Storage**: SQLite at `~/.local/share/tt/tt.db`
- **Config**: TOML at `~/.config/tt/config.toml` (project→color mappings)
- **Dependency**: `rich` only
- **Modules**: `cli.py`, `db.py`, `config.py`, `display.py`, `timer.py`, `interactive.py`

### Current Database Schema
```sql
CREATE TABLE sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL,
    start_ts TEXT NOT NULL,   -- UTC ISO-8601
    end_ts TEXT NOT NULL,     -- UTC ISO-8601
    duration_sec REAL NOT NULL,
    note TEXT
);

CREATE TABLE active (
    id INTEGER PRIMARY KEY CHECK (id = 1),  -- enforces single session
    project TEXT NOT NULL,
    start_ts TEXT NOT NULL,   -- UTC ISO-8601
    note TEXT
);
```

### Key Behaviors to Preserve
- UTC storage, local display via `.astimezone()`
- Atomic file writes (temp + `os.replace()`)
- XDG-compliant paths
- Project color auto-assignment from palette
- Row numbering: newest-first, 1-based, display-only (resolved via `ORDER BY start_ts DESC OFFSET n-1`)

---

## Target State

### New Dependency
- **Textual** (`textual>=1.0.0`) — TUI framework built on Rich. Provides widgets, reactive data binding, CSS-like layout, built-in keybinding system, and timer/interval support.

### Entry Point Change
- `tt` (no args) → launches TUI app
- All existing subcommands (`tt start`, `tt stop`, `tt log`, `tt report`, etc.) remain functional and unchanged
- `tt tui` also launches TUI (explicit alias)

---

## Layout Design

LazyGit-inspired: bordered panels with numbered headers, left column for overview panels, right column for primary content. Active panel has highlighted border.

```
┌─[1] Timers───────────────────┐┌─[2] Log────────────────────────────────────────┐
│ ● Blog       01:23:45    ⏱   ││  #  Date        Project   Start  End    Dur    │
│ ● Thesis     00:15:30    ⏱   ││  1  2026-03-09  Blog      09:00  12:30  3h 30m │
│                              ││  2  2026-03-08  Thesis    14:00  18:00  4h 00m │
│                              ││▸ 3  2026-03-08  Blog      10:00  11:30  1h 30m │
│                              ││  4  2026-03-07  Thesis    09:00  17:00  8h 00m │
│                              ││  5  2026-03-06  Blog      08:00  12:00  4h 00m │
├─[3] Projects─────────────────┤│  6  2026-03-06  Personal  13:00  15:00  2h 00m │
│▸ Blog             45h 30m    ││  7  2026-03-05  Blog      09:00  18:00  9h 00m │
│  Thesis           32h 15m    ││  8  2026-03-04  Thesis    10:00  16:00  6h 00m │
│  Personal         12h 00m    ││                                                │
│                              ││                                                │
├─[4] Report───────────────────┤│                                                │
│ This week      23h 45m       ││                                                │
│ ████████████████████████     ││                                                │
│ Last week      18h 20m       ││                                                │
│ ██████████████████           ││                                                │
│ 2 weeks ago    21h 00m       ││                                                │
│ █████████████████████        ││                                                │
│ Total (30d)    89h 45m       ││                                                │
└──────────────────────────────┘└────────────────────────────────────────────────┘
 s: start │ x: stop │ e: edit │ d: delete │ m: merge │ Space: select │ ?: help
```

### Panel Dimensions
- **Left column**: ~35% width, 3 stacked panels
  - Timers: flexible height, grows with active sessions (min 3 rows)
  - Projects: flexible height
  - Report: flexible height
- **Right column**: ~65% width, single Log panel (full height)
- **Footer**: 1 row, always visible, shows context-sensitive keybinds

### Panel Focus
- Panels are numbered 1-4. Press `1`/`2`/`3`/`4` to focus a panel directly.
- `Tab` / `Shift+Tab` cycles focus between panels.
- Focused panel border changes color (bright white vs dim).
- Keybinds in footer update based on which panel is focused.

---

## Panel Specifications

### Panel 1: Timers

Displays all currently active (running) sessions. Each timer shows:
```
● Project    HH:MM:SS    note text (truncated)
```

- Live-updating every second via Textual `set_interval(1)`.
- Each timer is a selectable row.
- When no timers are running: shows `No active timers` dimmed.
- `●` indicator is colored with the project's assigned color.

**Keybinds when focused:**
| Key | Action |
|-----|--------|
| `s` | Start new session (opens Start Session dialog) |
| `x` | Stop selected timer |
| `Enter` | Stop selected timer |
| `j` / `↓` | Move selection down |
| `k` / `↑` | Move selection up |

### Panel 2: Log

Scrollable list of completed sessions, newest-first. This is the primary working panel.

Each row:
```
 #  Date        Project   Start  End    Duration  Note
 1  2026-03-09  Blog      09:00  12:30  3h 30m    auth flow
```

- Project name colored with assigned color.
- Selected row indicated by `▸` marker and highlight background.
- Multi-select: `Space` toggles selection on current row (marked with `●`).
- Note column truncated if too long, full note visible in a tooltip or on selection.
- Loads last 30 days by default, loads more on scroll-to-bottom.
- Updates every 5 seconds (catches external `tt stop` or other CLI changes).

**Keybinds when focused:**
| Key | Action |
|-----|--------|
| `j` / `↓` | Move selection down |
| `k` / `↑` | Move selection up |
| `g` / `Home` | Jump to top (newest) |
| `G` / `End` | Jump to bottom (oldest) |
| `e` | Edit selected session (opens Edit modal) |
| `d` | Delete selected session(s) — with confirmation |
| `Space` | Toggle multi-select on current row |
| `m` | Merge selected sessions (requires 2+ selected) |
| `r` | Resume selected session (moves to active) |
| `s` | Start new session (opens Start Session dialog) |
| `Esc` | Clear all selections |
| `/` | Filter log (opens search/filter input) |

### Panel 3: Projects

List of all known projects with cumulative stats.

Each row:
```
▸ Blog             45h 30m    (123 sessions)
  Thesis           32h 15m    (87 sessions)
```

- Project name in assigned color.
- Total hours and session count.
- Selecting a project applies it as a **filter** to the Log and Report panels.
- Press `Enter` or `l` to apply filter, `Esc` to clear filter.
- When a filter is active, the Log and Report panels show a `[filtered: ProjectName]` indicator in their title.

**Keybinds when focused:**
| Key | Action |
|-----|--------|
| `j` / `↓` | Move selection down |
| `k` / `↑` | Move selection up |
| `Enter` / `l` | Apply project filter to Log and Report |
| `Esc` | Clear project filter |
| `s` | Start new session for selected project |

### Panel 4: Report

Weekly trend summary. Shows the last N weeks with horizontal bars (similar to current `render_weekly` but condensed).

```
 This week      23h 45m
 ████████████████████████
 Last week      18h 20m
 ██████████████████
 2 weeks ago    21h 00m
 █████████████████████
 3 weeks ago    15h 30m
 ███████████████
 ─────────────────────────
 Total (30d)    78h 35m
 Avg/week       19h 39m
```

- Bars colored by dominant project or use a gradient.
- If a project filter is active (from Panel 3), bars show only that project's time.
- Refreshes every 30 seconds or on session stop.

**Keybinds when focused:**
| Key | Action |
|-----|--------|
| `j` / `↓` | Scroll down (show older weeks) |
| `k` / `↑` | Scroll up (show newer weeks) |
| `d` | Toggle daily breakdown within weeks |
| `Enter` | Expand selected week to show daily detail |

---

## Modal Dialogs

All modals appear centered, bordered, with clear title and keybind hints at the bottom.

### Start Session Dialog

Triggered by pressing `s` from any panel.

```
┌─ Start Session ──────────────────────┐
│                                      │
│  Project:  [Blog          ▾]         │
│  Note:     [________________]        │
│                                      │
│  Recent projects:                    │
│    Blog                              │
│    Thesis                            │
│    Personal                          │
│                                      │
│  Tab: next field │ Enter: start      │
│  n: new project  │ Esc: cancel       │
└──────────────────────────────────────┘
```

**Behavior:**
- Project field is a fuzzy-searchable dropdown. Typing filters the list.
- Recent projects shown below for quick selection with `j`/`k` + `Enter`.
- `n` opens inline text input for new project name.
- Note field is a text input. Always shown (user wants notes on all sessions).
- `Enter` starts the session and closes the modal. Timer appears in Panel 1.
- `Tab` moves between Project and Note fields.
- `Esc` cancels without starting.

### Edit Session Modal

Triggered by pressing `e` on a selected log entry in Panel 2.

```
┌─ Edit Session #3 ────────────────────┐
│                                      │
│  Project:  Blog                      │
│  Date:     2026-03-08                │
│                                      │
│  Start:    [10:00]                   │
│  End:      [11:30]                   │
│  Note:     [refactored auth flow___] │
│                                      │
│  Tab: next field │ Enter: save       │
│  Esc: cancel                         │
└──────────────────────────────────────┘
```

**Behavior:**
- Fields pre-filled with current values.
- Only editable fields: Start time, End time, Note. Project and Date shown but read-only.
- Time input accepts HH:MM format. Validates end > start.
- `Tab` / `Shift+Tab` cycles between fields.
- `Enter` saves changes, updates DB, refreshes Log panel.
- `Esc` discards changes.
- Validation error shown inline (e.g., "End time must be after start time").

### Delete Confirmation Dialog

Triggered by pressing `d` on selected log entry/entries.

```
┌─ Delete Session ─────────────────────┐
│                                      │
│  Delete 1 session?                   │
│                                      │
│  #3  2026-03-08  Blog  1h 30m        │
│                                      │
│  y: confirm  │  n/Esc: cancel        │
└──────────────────────────────────────┘
```

For multi-select:
```
┌─ Delete Sessions ────────────────────┐
│                                      │
│  Delete 3 sessions?                  │
│                                      │
│  #3  2026-03-08  Blog      1h 30m    │
│  #5  2026-03-06  Blog      4h 00m    │
│  #7  2026-03-05  Blog      9h 00m    │
│                                      │
│  y: confirm  │  n/Esc: cancel        │
└──────────────────────────────────────┘
```

### Merge Dialog

Triggered by pressing `m` with 2+ sessions selected in the Log.

```
┌─ Merge 2 Sessions ──────────────────┐
│                                      │
│  #3  2026-03-08  Blog  10:00-11:30   │
│  #5  2026-03-06  Blog  08:00-12:00   │
│                                      │
│  Mode:                               │
│  ▸ Span (min start → max end)        │
│    Sum  (add durations)              │
│                                      │
│  Enter: merge  │  Esc: cancel        │
└──────────────────────────────────────┘
```

**Behavior:**
- Cross-project merge shows a warning: "Sessions are from different projects. Continue?"
- `j`/`k` to switch between Span and Sum modes.
- `Enter` executes merge, refreshes Log.

### Help Overlay

Triggered by pressing `?` from anywhere.

```
┌─ Keybindings ────────────────────────────────────┐
│                                                  │
│  Global                                          │
│  ──────                                          │
│  1-4          Focus panel                        │
│  Tab          Next panel                         │
│  Shift+Tab    Previous panel                     │
│  s            Start new session                  │
│  ?            Toggle this help                   │
│  q            Quit                               │
│                                                  │
│  Log Panel                                       │
│  ──────                                          │
│  j/↓  k/↑    Navigate                           │
│  g/G          Top / Bottom                       │
│  e            Edit selected                      │
│  d            Delete selected                    │
│  Space        Toggle select                      │
│  m            Merge selected                     │
│  r            Resume selected                    │
│  /            Filter                             │
│  Esc          Clear selection / filter            │
│                                                  │
│  Timers Panel                                    │
│  ──────                                          │
│  x / Enter    Stop selected timer                │
│                                                  │
│  Projects Panel                                  │
│  ──────                                          │
│  Enter / l    Filter by project                  │
│  Esc          Clear filter                       │
│                                                  │
│                           Press ? or Esc to close │
└──────────────────────────────────────────────────┘
```

---

## Database Changes

### Multiple Active Sessions

Remove the `CHECK (id = 1)` constraint. Allow multiple rows in `active`.

**Migration:**
```sql
-- Drop and recreate active table without the CHECK constraint
CREATE TABLE active_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL,
    start_ts TEXT NOT NULL,
    note TEXT
);
INSERT INTO active_new (project, start_ts, note)
    SELECT project, start_ts, note FROM active;
DROP TABLE active;
ALTER TABLE active_new RENAME TO active;
```

### Updated db.py Functions

| Function | Change |
|----------|--------|
| `start_session()` | Remove id=1 insert, use AUTOINCREMENT. Return the new row id. |
| `stop_session()` | Accept `session_id` parameter. Stop specific session, not just "the" active one. |
| `cancel_session()` | Accept `session_id` parameter. |
| `get_active()` | Return **list** of active rows instead of single row or None. |
| `get_all_active()` | New function. Return all active sessions (same as updated `get_active`). |
| `stop_all_sessions()` | New function. Stop all active sessions at once. |

### CLI Backward Compatibility

The existing CLI commands must still work with the multi-session DB:

- `tt start` — starts a new session (no longer errors if one is already active, just adds another).
- `tt stop` — if multiple active: prompt user to pick which one, or stop the most recent. If exactly one active: stop it (current behavior preserved).
- `tt status` — show all active sessions.
- `tt cancel` — if multiple active: prompt or cancel most recent.

---

## File Structure

```
tt/
├── __init__.py
├── cli.py              # MODIFIED — add `tui` subcommand, adjust `tt` no-args to launch TUI
├── db.py               # MODIFIED — multi-session support, new queries
├── config.py           # UNCHANGED
├── display.py          # UNCHANGED (still used by CLI commands)
├── timer.py            # UNCHANGED (still used by CLI `tt start`)
├── interactive.py      # UNCHANGED (still used by CLI `tt report`)
├── tui/
│   ├── __init__.py
│   ├── app.py          # Main Textual App class, layout composition, global keybinds
│   ├── panels/
│   │   ├── __init__.py
│   │   ├── timers.py   # Panel 1: active timers display
│   │   ├── log.py      # Panel 2: session log list
│   │   ├── projects.py # Panel 3: project list
│   │   └── report.py   # Panel 4: weekly report
│   ├── modals/
│   │   ├── __init__.py
│   │   ├── start.py    # Start Session dialog
│   │   ├── edit.py     # Edit Session dialog
│   │   ├── delete.py   # Delete confirmation
│   │   ├── merge.py    # Merge dialog
│   │   └── help.py     # Help overlay
│   └── styles.tcss     # Textual CSS for layout and theming
```

---

## Implementation Plan

### Phase 1: Database & Foundation

**Goal:** Multi-session support and Textual app skeleton.

1. **Update `db.py`** for multiple active sessions:
   - Migration to remove `CHECK (id = 1)`.
   - Update `start_session()` to use AUTOINCREMENT, return row id.
   - Update `stop_session(session_id)` to accept specific id.
   - Update `get_active()` to return list.
   - Update `cancel_session(session_id)` to accept specific id.
   - Add `stop_all_sessions()`.
   - Add `get_project_stats()` — returns per-project total hours + session count.
   - Add `get_weekly_totals(weeks=8)` — returns per-week total hours for report panel.

2. **Update `cli.py`** for backward compatibility:
   - `tt stop` with multiple active → stop most recent (or prompt if interactive).
   - `tt` with no args → call TUI entry point.
   - Add `tui` subcommand as explicit alias.

3. **Create `tt/tui/app.py`** — Textual App skeleton:
   - Import and initialize Textual `App`.
   - Compose layout: left column (3 panels) + right column (log panel) + footer.
   - Wire up panel focus cycling (Tab, Shift+Tab, 1-4).
   - Global `s` key → push Start Session modal.
   - Global `?` key → push Help overlay.
   - Global `q` key → quit (with confirmation if timers running).

4. **Create `tt/tui/styles.tcss`**:
   - Panel borders, focus styles, color scheme.
   - LazyGit-inspired: dark background, bright borders on focus, dim on unfocused.
   - Footer styling: key hints with separator pipes.

5. **Add `textual` to dependencies** in `pyproject.toml`.

### Phase 2: Timers Panel

**Goal:** Live timer display with start/stop capability.

1. **Create `tt/tui/panels/timers.py`**:
   - Custom widget extending `Static` or `ListView`.
   - `set_interval(1)` to refresh elapsed time display every second.
   - Each timer row: colored dot, project name, HH:MM:SS, truncated note.
   - Empty state: "No active timers" dimmed text.

2. **Create `tt/tui/modals/start.py`**:
   - Modal dialog with project dropdown and note input.
   - Fuzzy filter on project list as user types.
   - Recent projects list for quick selection.
   - `n` key to switch to free-text input for new project name.
   - On confirm: call `db.start_session()`, assign color if new project, refresh timers panel.

3. **Wire stop action**:
   - `x` or `Enter` on selected timer → `db.stop_session(id)`, refresh timers + log panels.

### Phase 3: Log Panel

**Goal:** Interactive session list with selection, editing, deletion, and merge.

1. **Create `tt/tui/panels/log.py`**:
   - Scrollable list widget (Textual `DataTable` or custom `ListView`).
   - Columns: #, Date, Project (colored), Start, End, Duration, Note (truncated).
   - Single-row highlight with `▸` cursor.
   - Multi-select via `Space` (visual indicator: `●` prefix on selected rows).
   - Refresh every 5 seconds via `set_interval(5)`.
   - Scroll-to-bottom loads older sessions (pagination or increase `days` parameter).
   - Project filter support: when filter active, show only matching sessions.

2. **Create `tt/tui/modals/edit.py`**:
   - Pre-filled form: Start (HH:MM), End (HH:MM), Note.
   - Project and Date displayed read-only.
   - Input validation: end > start, valid HH:MM format.
   - On save: `db.update_session()`, refresh log.

3. **Create `tt/tui/modals/delete.py`**:
   - Show session(s) to delete.
   - `y` confirms, `n`/`Esc` cancels.
   - On confirm: `db.delete_session()` for each, refresh log.

4. **Create `tt/tui/modals/merge.py`**:
   - List selected sessions.
   - Toggle between Span and Sum modes.
   - Cross-project warning.
   - On confirm: `db.merge_sessions()`, refresh log.

5. **Wire resume action**:
   - `r` on selected log entry → `db.activate_session(id)`, refresh timers + log.

6. **Wire filter action**:
   - `/` opens inline text input at top of log panel.
   - Filter by project name or note content (case-insensitive substring match).
   - `Esc` clears filter.

### Phase 4: Projects Panel

**Goal:** Project overview with filtering capability.

1. **Create `tt/tui/panels/projects.py`**:
   - List of all projects with total hours and session count.
   - Sorted by total hours descending.
   - Project name colored with assigned color.
   - Selectable rows.

2. **Wire project filter**:
   - `Enter`/`l` on selected project → set project filter on Log and Report panels.
   - Log panel title changes to `[2] Log [filtered: Blog]`.
   - Report panel recalculates for filtered project only.
   - `Esc` clears filter (from any panel).

3. **Wire quick-start**:
   - `s` on selected project → open Start Session dialog pre-filled with that project.

### Phase 5: Report Panel

**Goal:** Weekly trend visualization.

1. **Create `tt/tui/panels/report.py`**:
   - Query `db.get_weekly_totals(weeks=8)`.
   - Display: week label, total hours, horizontal bar.
   - Bars use Rich markup for color (project color if filtered, gradient if all).
   - Bottom summary: 30-day total, average per week.
   - Scrollable for more history.
   - Respects project filter from Panel 3.

2. **Refresh**:
   - Every 30 seconds or on session stop event.

### Phase 6: Help Overlay

1. **Create `tt/tui/modals/help.py`**:
   - Full keybinding reference (see Help Overlay section above).
   - Toggled by `?` from anywhere.
   - `?` or `Esc` closes.

### Phase 7: Polish & Integration

1. **Footer keybind hints**:
   - Context-sensitive: changes based on focused panel.
   - Format: `key: action │ key: action │ ...│ ?: help`
   - Styled: key in one color, action in another (like lazygit).

2. **Quit confirmation**:
   - If any timers running, show "Stop N running timer(s) and quit? (y/n)".
   - `y` stops all and quits, `n` cancels.

3. **External change detection**:
   - Log and Timers panels poll DB periodically to pick up CLI-triggered changes.
   - If a timer is stopped via `tt stop` in another terminal, Timers panel removes it on next poll.

4. **Responsive layout**:
   - If terminal is too narrow (<80 cols), collapse to single-column layout.
   - If terminal is too short (<24 rows), hide Report panel.

5. **Error handling**:
   - DB errors shown as notification toast (Textual `notify()`).
   - Invalid input in modals shows inline error text, doesn't close modal.

---

## Keybinding Reference (Complete)

### Global (work in any panel)
| Key | Action |
|-----|--------|
| `1` | Focus Timers panel |
| `2` | Focus Log panel |
| `3` | Focus Projects panel |
| `4` | Focus Report panel |
| `Tab` | Focus next panel |
| `Shift+Tab` | Focus previous panel |
| `s` | Start new session |
| `?` | Toggle help overlay |
| `q` | Quit (with confirmation if timers active) |

### Navigation (in any list panel)
| Key | Action |
|-----|--------|
| `j` / `↓` | Move down |
| `k` / `↑` | Move up |
| `g` / `Home` | Jump to top |
| `G` / `End` | Jump to bottom |

### Log Panel Specific
| Key | Action |
|-----|--------|
| `e` | Edit selected session |
| `d` | Delete selected/marked sessions |
| `Space` | Toggle multi-select mark |
| `m` | Merge marked sessions (2+) |
| `r` | Resume selected session |
| `/` | Open filter input |
| `Esc` | Clear selections / filter |

### Timers Panel Specific
| Key | Action |
|-----|--------|
| `x` / `Enter` | Stop selected timer |

### Projects Panel Specific
| Key | Action |
|-----|--------|
| `Enter` / `l` | Apply as filter |
| `Esc` | Clear filter |

### Modal Dialogs
| Key | Action |
|-----|--------|
| `Tab` | Next field |
| `Shift+Tab` | Previous field |
| `Enter` | Confirm / Save |
| `Esc` | Cancel / Close |

---

## Textual CSS Theme (`styles.tcss`)

Design goals: dark background, high contrast borders, lazygit-inspired color palette.

```tcss
Screen {
    layout: horizontal;
    background: $surface;
}

#left-column {
    width: 35%;
    min-width: 30;
    layout: vertical;
}

#right-column {
    width: 65%;
    min-width: 45;
    layout: vertical;
}

.panel {
    border: solid $secondary;
    border-title-color: $text;
    border-title-style: bold;
    margin: 0;
    padding: 0 1;
}

.panel:focus-within {
    border: solid $primary;
    border-title-color: $primary;
}

#timers-panel {
    height: auto;
    min-height: 5;
    max-height: 40%;
}

#projects-panel {
    height: 1fr;
}

#report-panel {
    height: 1fr;
}

#log-panel {
    height: 1fr;
}

Footer {
    dock: bottom;
    height: 1;
    background: $boost;
    color: $text-muted;
}

/* Selected row in any list */
.selected-row {
    background: $boost;
    text-style: bold;
}

/* Multi-selected (marked) row */
.marked-row {
    background: $primary 20%;
}

/* Modal styling */
ModalScreen {
    align: center middle;
}

.modal-dialog {
    width: 50;
    max-width: 80%;
    height: auto;
    border: thick $primary;
    background: $surface;
    padding: 1 2;
}
```

---

## Data Refresh Strategy

| Panel | Refresh Trigger | Interval |
|-------|----------------|----------|
| Timers | Timer tick | 1 second (elapsed display) |
| Timers | DB poll | 10 seconds (detect external changes) |
| Log | DB poll | 5 seconds |
| Log | After any modal action | Immediate |
| Projects | After session start/stop | Immediate |
| Projects | DB poll | 30 seconds |
| Report | After session stop | Immediate |
| Report | DB poll | 30 seconds |

Use Textual's message system to broadcast events:
- `SessionStarted(session_id)` → refresh Timers, Projects
- `SessionStopped(session_id)` → refresh Timers, Log, Projects, Report
- `SessionEdited(session_id)` → refresh Log, Projects, Report
- `SessionDeleted(session_ids)` → refresh Log, Projects, Report
- `FilterChanged(project)` → refresh Log, Report

---

## Existing Module Changes Summary

### `db.py` — Modifications Required

```python
# CHANGED: start_session() — remove id=1, use autoincrement, return row id
def start_session(project: str, note: str | None = None) -> tuple[int, str]:
    """Insert into active (autoincrement), return (row_id, start_ts)."""

# CHANGED: stop_session() — accept session_id parameter
def stop_session(session_id: int) -> tuple | None:
    """Stop specific active session by id."""

# CHANGED: get_active() — return list
def get_active() -> list[sqlite3.Row]:
    """Return all active sessions."""

# CHANGED: cancel_session() — accept session_id
def cancel_session(session_id: int) -> str | None:
    """Cancel specific active session."""

# NEW: stop_all_sessions()
def stop_all_sessions() -> list[tuple]:
    """Stop all active sessions. Returns list of (project, start, end, duration)."""

# NEW: get_project_stats()
def get_project_stats(days: int | None = None) -> list[dict]:
    """Per-project total hours and session count."""

# NEW: get_weekly_totals(weeks=8, project=None)
def get_weekly_totals(weeks: int = 8, project: str | None = None) -> list[dict]:
    """Per-week total hours, optionally filtered by project."""
```

### `cli.py` — Modifications Required

```python
# CHANGED: main() — no args launches TUI
def main():
    args = parser.parse_args()
    if not hasattr(args, 'func'):
        # No subcommand → launch TUI
        from tt.tui.app import TimeTrackerApp
        TimeTrackerApp().run()
        return
    args.func(args)

# CHANGED: cmd_stop() — handle multiple active sessions
def cmd_stop(args):
    active = db.get_active()
    if not active:
        _err.print("[red]No active session.[/red]")
        return
    if len(active) == 1:
        result = db.stop_session(active[0]["id"])
        ...
    else:
        # Show picker or stop most recent
        ...

# NEW: cmd_tui() — explicit TUI launch
def cmd_tui(args):
    from tt.tui.app import TimeTrackerApp
    TimeTrackerApp().run()
```

### `config.py` — No Changes

### `display.py` — No Changes

### `timer.py` — No Changes (still used by CLI `tt start`)

### `interactive.py` — No Changes (still used by CLI `tt report`)

---

## Dependencies

### pyproject.toml Update
```toml
[project]
dependencies = [
    "rich",
    "textual>=1.0.0",
]
```

Textual already depends on Rich, so `rich` can optionally be removed as a direct dependency (Textual re-exports it), but keeping it explicit is fine for clarity.

---

## Edge Cases & Constraints

1. **Terminal too small**: Textual handles this with min-width/min-height constraints and scrolling. Show a "Terminal too small" overlay if below 60x20.
2. **No sessions**: Log shows "No sessions recorded yet" centered dimmed. Report shows "No data".
3. **Concurrent CLI + TUI**: TUI polls DB so picks up CLI changes. CLI changes picked up within poll interval (5-10s).
4. **Multiple TUI instances**: SQLite handles concurrent reads. Writes are serialized by SQLite's locking. No special handling needed.
5. **Color assignment**: New projects created via TUI follow same `assign_color()` logic.
6. **DB migration**: Run on init (same pattern as existing note column migration). Auto-detects old schema and migrates.
7. **Merge across projects**: Show confirmation warning. Merged session uses project from the earliest session.
8. **Timezone**: All display conversion happens at render time via `.astimezone()`. No TZ stored in DB.
