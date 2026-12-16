# tt

Time tracker for the terminal. Start a timer from any shell with `tt start`. Run `tt` with no arguments to open the TUI, a full-screen view where you review, fix and add up the hours. Both use the same data, so a timer started or stopped in one shows up in the other within seconds.

![The TUI on the demo data: a running timer, project totals, yesterday's report and the session log, with the selected row's note underneath](images/main.png)

Several timers can run at once, one per project. There is no account, server or sync. I built it to log my own work hours on Linux.

## Install

Python 3.11+ on Linux or macOS.

```sh
pipx install git+https://github.com/marek-ryan/time-tracker
tt --demo
```

## Try it

`tt --demo` opens tt on four weeks of made-up sessions over six projects, with a timer started 40 minutes ago. It never reads or writes your own database or config. The data goes in a new folder in `/tmp` (or `$TMPDIR`), and tt prints the path on exit so you can delete it. `--demo` works with any command: `tt --demo log`, `tt --demo report -p week`. The screenshots are from the demo.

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

- `tt start` shows a full-screen counter. Ctrl+C there, or `tt stop` from any other terminal, saves the session.
- `edit`, `delete` and `merge` take the row numbers `tt log` shows.
- `tt report` opens a full-screen day, week or month report you can page through.
- `tt merge 1 2` joins rows from the same day into one session and combines the notes.
- `tt resume` puts the newest session back on the clock from its original start, so the break counts as work. It asks first.

Every command has `-h` for its other options and limits.

![tt log in a terminal: a week of demo sessions, a rule between ISO weeks, and the Thesis session that ran past midnight stored as two rows](images/cli.png)

### In the TUI

`tt` or `tt tui` opens it.

- `1` to `4` jump between the four panels, `h` / `l` cycle through them.
- **Timers** shows every running timer counting up. `e` changes the project, the start time or the note, `x` stops it and `p` pauses it. `r` in the log starts a paused session again as a new timer.
- **Projects** lists all-time totals and session counts. Enter filters the log and the report to that project, `s` starts a timer for it, `r` renames it, `c` picks its color.
- **Report** shows a day, a week or a month (`d` / `w` / `m`), `j` / `k` step to older and newer periods, `t` goes back to today, `f` makes it fullscreen.

![Fullscreen week report: hours per project for each day, project totals and the grand total](images/report.png)

- **Log** holds the last 90 days with a line between weeks and the selected row's note underneath. `e` edits, `d` deletes, Space marks rows, `m` merges the marked ones, `r` resumes, `/` filters by project or note, `f` makes it fullscreen.
- `y` in the log copies the note to the clipboard. This uses OSC 52, so the terminal, and tmux if you use it, has to allow clipboard writes.
- `s` starts a timer and `a` adds a session that already happened, from any panel.

![Editing a session: project, date with its weekday, start and end with the duration, and the note](images/edit.png)

- `?` opens a cheat sheet of every binding that filters as you type. Ctrl+P opens a command palette that runs any action by name.

![The cheat sheet](images/help.png)

- `q` quits after asking and stops any running timers. Ctrl+Q quits at once and leaves them running for next time.

## Where the data lives

- Everything is in one SQLite file, `~/.local/share/tt/tt.db` (or under `$XDG_DATA_HOME`).
- A running timer is saved in that file, so it keeps counting while the TUI is closed.
- A session that crosses midnight is stored as one row per local day, and each row keeps the note.

## Configuration

`~/.config/tt/config.toml` (or under `$XDG_CONFIG_HOME`). tt writes it the first time a project gets a color:

```toml
export_path = "~/notes/time-tracking.md"

[colors]
"Data pipeline" = "bright_blue"
"Thesis" = "bright_magenta"
```

- `export_path`: where `tt export` writes. Keep it above `[colors]`, or TOML reads it as part of that table. Without it the file is `~/.local/share/tt/time-tracking.md`.
- `[colors]`: project name to color. A new project gets the first unused bright color, and `c` in the Projects panel changes it. Changing a color keeps your comments and the rest of the file.

## License

MIT, see [LICENSE](LICENSE).
