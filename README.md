# tt

Time tracker for the terminal. `tt start` runs a timer in any shell, and the TUI is where the hours get reviewed, fixed and added up. Both work on one SQLite file, so a timer started on the command line shows up in the TUI a second later, and stopping it in the TUI ends the command-line timer within ten seconds.

![The TUI on the demo data: a running timer, project totals, yesterday's report and the session log, with the selected row's note underneath](images/main.png)

There is no account, server or sync. I built it to log my own work hours on Linux.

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

- `tt start` takes over the terminal with a full-screen counter: the project, the elapsed time, the start, today's total for the project and the note. Ctrl+C, `kill` or closing the terminal or tmux pane stops it and saves the session, unless it runs under `nohup`. Anything under a minute is discarded, and a project runs one timer at a time.
- `tt stop` stops the timer started or resumed last, `tt cancel` drops it without saving. Either takes a project name to pick another timer: `tt stop Blog`.
- `tt log` numbers the rows from 1, newest first. `edit`, `delete` and `merge` take those numbers.
- `add` and `edit` take times as HH:MM on the session's day, and an end of `00:00` is the midnight that closes it. `add` warns when the new session overlaps a saved one or a running timer. `edit -n` replaces the note and `edit -p` moves the session to another project.
- `tt report` is full screen: `←` `→` or `h` / `l` switch between day, week and month, `↑` `↓` or `k` / `j` step through the periods, `t` goes back to today. `--project NAME` limits it to one project.
- `tt merge 1 2 3` turns rows from one day into one session from the first start to the last end and joins the notes. `-t` adds up their durations instead. It asks first, and refuses rows from different days or a span that would swallow a session left out of the merge or a running timer.
- `tt resume` puts the newest session back on the clock from its original start, so the break counts as work. It says how long the break was and asks first, and `tt cancel` undoes it. A session paused in the TUI resumes as a fresh timer instead, and the break is not counted.
- `tt rename Old New` renames a project across all history and running timers. Renaming into an existing project joins the two.
- `tt export` writes a markdown summary of today, this week and this month per project, plus this week's sessions day by day. The path is set in the config.
- `tt list` prints every project in its color. Every command has `-h`.

![tt log in a terminal: a week of demo sessions, a rule between ISO weeks, and the Thesis session that ran past midnight stored as two rows](images/cli.png)

### In the TUI

`tt` with no arguments, or `tt tui`, opens it.

- Four panels, lazygit style: Timers, Projects, Report and Log. `1` to `4` jump to a panel, `h` / `l` cycle through them.
- Timers counts up every running timer. `e` changes the project, the start time or the note, `p` pauses and saves the time so far, `x` stops.
- Projects lists all-time totals and session counts. Enter filters the log and the report to that project, `s` starts a timer for it, `r` renames it, `c` picks its color.
- Report shows a day, a week or a month (`d` / `w` / `m`), `j` / `k` step to older and newer periods, `t` goes back to today, `f` makes it fullscreen.

![Fullscreen week report: hours per project for each day, project totals and the grand total](images/report.png)

- Log holds the last 90 days with a rule between weeks and the selected row's note underneath. `e` edits, `d` deletes, Space marks rows, `m` merges the marked ones, `r` resumes, `y` copies the note, `/` filters by project or note, `f` makes it fullscreen.
- `s` starts a timer and `a` adds a session that already happened, from any panel. Add and Edit warn about an overlap the way `tt add` does.

![Editing a session: project, date with its weekday, start and end with the duration, and the note](images/edit.png)

- `?` opens a cheat sheet of every binding. It filters as you type.

![The cheat sheet](images/help.png)

- `q` asks first and stops any running timers. Ctrl+Q quits at once and leaves them running for next time.

## How it works

- One SQLite file, `~/.local/share/tt/tt.db` (or under `$XDG_DATA_HOME`), through plain `sqlite3`. Timestamps are stored as UTC ISO-8601 and shown in local time.
- A running timer is a row in the database, not a process, so the TUI can close and reopen while it counts. The CLI and the TUI never talk to each other, only to the file. The TUI reads the timers every second, and `tt start` checks its row every 10 seconds, so it ends when stopped elsewhere and picks up changes made in the TUI.
- A session that crosses midnight is stored as one row per local day, whether it comes from a timer, `add`, `edit` or `merge`, and each piece keeps the note. Daily totals never have to guess.
- Daylight saving change days are 23 or 25 hours long, as they were. A time that doesn't exist, like 01:30 on the spring-forward night in London, is refused with a message instead of being stored an hour off. A time that happens twice, like 01:30 on the fall-back night, gets the first of the two, and `add` and `edit` say so.
- Each schema migration runs once. Before a migration that rewrites rows, tt copies the database to `tt.db.bak-v<old version>-<timestamp>` beside it.
- Project names can hold spaces, dots, quotes and accents. A config.toml broken by hand still loads the lines tt can read, and `tt export` and the TUI say where it stopped parsing. A file it can't read, or that isn't UTF-8, is never rewritten. A symlinked config.toml or export file, as GNU Stow sets up, stays a link.

## Try it

```sh
tt --demo
```

The demo makes a new folder in `/tmp` (or `$TMPDIR`) with four weeks of made-up sessions over six projects, plus a timer started 40 minutes ago, and points tt at it. It never reads or writes your own database or config. Any command takes it: `tt --demo log`, `tt --demo report -p week`. Each run makes a new folder and prints where it is on exit, so delete it when done. The screenshots are from the demo.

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

- `export_path`: where `tt export` writes, with `~` expanded. A relative path is taken from the config folder. Without it the file is `~/.local/share/tt/time-tracking.md`. `tt export --output PATH` overrides it for one run. Keep it above `[colors]`, or TOML reads it as part of that table and tt warns on every export.
- `[colors]`: project name to color. A new project gets the first unused bright color, and `c` in the Projects panel changes it. The choices are `red`, `green`, `blue`, `yellow`, `magenta`, `cyan`, `white` and the `bright_` version of each but white.

tt only touches the lines of projects whose color changed. Comments and the rest of the file stay as they were.

### Theme

The TUI can take its frame, panel and text colors from a desktop theme file: `colors.json` in the folder `$THEME_CURRENT` names, or `~/.local/state/theme/current/colors.json` without it. It repaints when the file changes. Without a readable `"version": 1` file it keeps its built-in look.

## Tests

```sh
pip install -e '.[dev]'
pytest
```

`tests/conftest.py` points HOME and the XDG dirs at a temp folder, so a run never sees real data. CI runs the tests on Ubuntu and macOS with Python 3.11 and 3.14.

## License

MIT, see [LICENSE](LICENSE).
