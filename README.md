# tt

Time tracker for the terminal. `tt start` runs a timer in any shell, and the TUI is where the hours get reviewed, fixed and added up. Both work on one SQLite file, so a timer started on the command line shows up in the TUI a second later, and stopping it in the TUI ends the command-line timer within ten seconds.

![The TUI on the demo data: a running timer, project totals, yesterday's report and the session log, with the selected row's note underneath](images/main.png)

No account, no server, no sync. Built to log my own work hours on Linux.

## What it does

### On the command line

```sh
tt start Thesis -n "chapter 3"     # live timer in this terminal
tt stop                            # from any other terminal
tt status                          # what is running and for how long
tt log                             # the last 7 days, newest first; -d 30 for more
tt report -p week                  # day, week and month reports
tt add Thesis --start 09:00 --end 12:30 --date 2026-10-05 -n "outline"
tt edit 1 --end 18:00              # row numbers come from tt log, 1 is the newest
tt delete 3
tt merge 1 2
tt export                          # markdown summary
```

- `tt start` takes over the terminal with a full-screen counter: the project, the elapsed time, when it started, the project's total for today and the note. Ctrl+C stops it and saves the session, and so do `kill` and closing the terminal or the tmux pane, unless it runs under `nohup`. Anything under a minute is discarded. A project gets one timer at a time: starting it again while it runs is refused.
- `tt stop` stops the timer started or resumed last, `tt cancel` drops it without saving. Either takes a project name to pick another timer: `tt stop Blog`.
- `tt log` numbers the rows from 1, newest first. `edit`, `delete` and `merge` take those numbers, and `add`, `edit` and `merge` print the number the session ends up at.
- `add` and `edit` take times as HH:MM on the session's day, and an end of `00:00` is the midnight that closes it. `add` warns when the new session overlaps a saved one or a running timer. `edit -n` replaces the note and `edit -p` moves the session to another project.
- A time that occurs twice on the night the clocks fall back is taken as the first one, on daylight saving time, and `add` and `edit` say so.
- `tt report` is full screen: ← → or `h` / `l` switch between day, week and month, ↑ ↓ or `k` / `j` step through the periods, `t` goes back to today. `--project NAME` limits it to one project.
- `tt merge 1 2 3` turns rows from one day into one session that runs from the first start to the last end. `-t` adds up their durations instead. It shows the result and asks first, joins the notes, and refuses rows from different days or a span that would swallow a session left out of the merge or a running timer.
- `tt resume` puts the newest session back on the clock from its original start. The break since it ended then counts as work, so it says how long the break was and asks first. `tt cancel` on that timer undoes the resume and puts the session back as it was saved. A session paused in the TUI resumes as a fresh timer instead, and the break is not counted.
- `tt rename Old New` renames a project across all history and running timers. Renaming into an existing project joins the two and keeps that project's color. It is refused while both have a running timer.
- `tt export` writes a markdown summary: today and this week per project, this week's sessions day by day, and this month. Running timers count up to now. Where the file goes is set in the config.
- `tt list` prints every project in its color. Every command has `-h`.

![tt log in a terminal: a week of demo sessions, a rule between ISO weeks, and the Thesis session that ran past midnight stored as two rows](images/cli.png)

### In the TUI

`tt` with no arguments, or `tt tui`, opens it.

- Four panels, lazygit style: Timers, Projects, Report and Log. `1` to `4` jump to a panel, `h` / `l` cycle through them.
- Timers counts up every running timer. `e` changes the project, the start time or the note, and a start moved back over a saved session warns first. `p` pauses (the time so far is saved and the row gets a ⏸ in the log), `x` stops.
- Projects lists all-time totals and session counts. In a narrow column long names get cut and the counts go first; the times and totals always show. Enter filters the log and the report to that project, `s` starts a timer for it, `r` renames it, `c` picks its color.
- Report shows a day, a week or a month (`d` / `w` / `m`), `j` / `k` step to older and newer periods, `t` goes back to today, `f` makes it fullscreen.

![Fullscreen week report: hours per project for each day, project totals and the grand total](images/report.png)

- Log holds the last 90 days with a rule between weeks, and the selected row's note in the bar under it. `#` is the `tt log` row number, filtered or not; below about 96 columns it gives way to the project name and the times. `e` edits, `d` deletes, Space marks rows, `m` merges the marked ones, `r` resumes, `y` copies the note, `/` filters by project or note, `f` makes it fullscreen.
- `s` starts a timer and `a` adds a session that already happened, from any panel. The dialogs pick a project from the list with ↑ ↓; Edit and Edit Timer open with the list hidden, so the times are in view, and show it once the project is typed in or ↑ ↓ is pressed. Ctrl+↑ ↓ moves a time by 15 minutes or a date by a day. Add and Edit warn about an overlap the way `tt add` does, and save on a second Enter.

![Editing a session: project, date with its weekday, start and end with the duration, and the note](images/edit.png)

- `?` opens a cheat sheet of every binding as cards in balanced columns. It filters as you type: one character looks up that exact key, two or more search the descriptions.

![The cheat sheet](images/help.png)

- `q` asks first and stops any running timers. Ctrl+Q quits at once and leaves them running for next time.

## How it works

- One SQLite file, `~/.local/share/tt/tt.db` (or under `$XDG_DATA_HOME`), through plain `sqlite3`. `sessions` holds finished sessions and `active` the running timers. Timestamps are stored as UTC ISO-8601 and shown in local time.
- A running timer is a row in `active`, not a process, so the TUI can close and reopen while it counts. Stopping deletes the row with `DELETE ... RETURNING` and saves the session in the same `BEGIN IMMEDIATE` transaction, so two stops at once save it once.
- The CLI and the TUI never talk to each other, only to the file. The TUI reads the timers every second, the log every 5 seconds and the projects and report every 30, and redraws right away after its own changes. `tt start` checks its row every 10 seconds, so it ends when stopped elsewhere and shows a start, project or note changed in the TUI.
- A session that crosses midnight is stored as one row per local day, whether it comes from a timer, `add`, `edit` or `merge`, and each piece keeps the note. Every row belongs to one day, so daily totals never have to guess.
- Each midnight is built as a wall-clock time on its own date and only then converted to UTC, so on a daylight saving change day it gets that day's offset and the day is 23 or 25 hours long, as it was. That holds in zones like Cuba where the clocks skip midnight itself. A time that doesn't exist, like 01:30 on the spring-forward night in London, is refused with a message instead of being stored an hour off. A time that happens twice, like 01:30 on the fall-back night, gets the first of the two.
- The schema version is kept in `PRAGMA user_version` and each migration runs once. Pending migrations run in one transaction under a write lock, so a second tt starting at the same moment waits instead of migrating twice. Before a migration that rewrites rows, tt copies the database with SQLite's backup API to `tt.db.bak-v<old version>-<timestamp>` beside it. The copy is made under a hidden temp name and renamed once complete, so a run killed halfway never leaves a partial copy under the backup's name. The split into one row per day uses the time zone of the first tt run after the upgrade, and says how many sessions it split, in which zone, and where the copy is, so that first run belongs in your normal shell.
- Project names go into config.toml as quoted keys, so spaces, dots, quotes and accents all survive. A file broken by hand still loads: tt reads the settings and `name = "color"` lines it can and carries on, `tt export` and the TUI say where the file stopped parsing, and a save keeps the lines it couldn't read. A file it can't read, or that isn't UTF-8, is never rewritten. Saves go through a temp file and a rename under a lock on the config folder, so two tt processes saving at once keep each other's changes. A symlinked config.toml or export file, as GNU Stow sets up, stays a link and the file it points at gets the change. A color that can't be saved is a warning, never a failed start or add.

## Try it

```sh
tt --demo
```

The demo makes a new folder in `/tmp` (or `$TMPDIR`) with four weeks of made-up sessions over six projects, some with notes and one running past midnight, plus a timer started 40 minutes ago, and points tt at it. It never reads or writes your own database or config. Any command takes it: `tt --demo log`, `tt --demo report -p week`. Each run makes a new folder and prints where it is on exit; delete it when done. The screenshots are from the demo.

## Install

Python 3.11+ on Linux or macOS.

```sh
pipx install git+https://github.com/marek-ryan/time-tracker
tt --demo
```

`y` in the log copies through the terminal (OSC 52), so the terminal, and tmux if it sits in between, has to allow clipboard writes.

## Configuration

`~/.config/tt/config.toml` (or under `$XDG_CONFIG_HOME`). tt writes it the first time a project gets a color:

```toml
export_path = "~/notes/time-tracking.md"

[colors]
"Data pipeline" = "bright_blue"
"Thesis" = "bright_magenta"
```

- `export_path`: where `tt export` writes, with `~` expanded. A relative path is taken from the config folder. Without it the file is `time-tracking.md` in the data folder, `~/.local/share/tt/time-tracking.md`. `tt export --output PATH` overrides it for one run. It belongs above `[colors]`: added below, TOML reads it as part of that table, and tt still uses it but warns on every export.
- `[colors]`: project name to color. A new project gets the first unused one of bright green, blue, magenta, cyan, yellow and red, and `c` in the Projects panel changes it. The choices are `red`, `green`, `blue`, `yellow`, `magenta`, `cyan`, `white` and the `bright_` version of each but white. The CLI shows them in the terminal's palette, the TUI in kitty's default one, so each of the thirteen looks different there whatever the terminal.

tt only adds, changes or removes the lines of the projects whose color changed. Comments, inside `[colors]` too, and the rest of the file stay as they were.

### Theme

The TUI can take its colors from a desktop theme file, `colors.json` in the folder `$THEME_CURRENT` names, or `~/.local/state/theme/current/colors.json` without it. Its `ui` colors go to the frames, titles, focus border, cursor, panels, input fields and text, and `term.background` to the screen behind them. Project colors and the warning and success colors stay fixed. The TUI checks the file every 2 seconds and repaints when it changes. Without the file, or with one it can't read or that isn't `"version": 1`, it keeps its built-in look.

## Tests

```sh
pip install -e '.[dev]'
pytest
```

The tests cover the CLI commands, the database layer, migrations and their backups, midnight splitting and daylight saving in several time zones, the config file, the demo staying inside its own folder, and the TUI panels, dialogs and cheat sheet, driven headless through Textual's test pilot. `tests/conftest.py` points HOME and the XDG dirs at a temp folder, so a run never sees real data. CI runs them on Ubuntu and macOS with Python 3.11 and 3.14.

## License

MIT, see [LICENSE](LICENSE).
