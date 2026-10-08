import io
import os
import signal
import subprocess
import sys
import time as clock
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest
from rich.cells import cell_len
from rich.console import Console

import tt
from tt import cli, config, db, display, timer
from tt.display import render_daily, render_monthly, render_weekly
from tt.time_utils import local_datetime, local_midnight

UTC = timezone.utc
DAY = "2026-06-10"


@dataclass
class Result:
    code: int
    out: str
    err: str


@pytest.fixture
def run(capsys, monkeypatch):
    """Run `tt <args>` in-process; output comes back with whitespace collapsed."""
    # A fixed width, so table cells don't wrap or elide with the terminal size.
    monkeypatch.setattr(display.console, "width", 160)

    def invoke(*argv: str, stdin: str = "") -> Result:
        monkeypatch.setattr(sys, "argv", ["tt", *argv])
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        code = 0
        try:
            cli.main()
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else int(exc.code is not None)
        out, err = capsys.readouterr()
        return Result(code, " ".join(out.split()), " ".join(err.split()))
    return invoke


@pytest.fixture
def timer_calls(monkeypatch) -> list[tuple]:
    """Stand in for the full-screen timer that start and resume hand over to."""
    calls: list[tuple] = []
    monkeypatch.setattr("tt.timer.run_timer", lambda project, sid=None: calls.append((project, sid)))
    return calls


def at(clock_str: str, day: str = DAY) -> datetime:
    h, m = map(int, clock_str.split(":"))
    return local_datetime(date.fromisoformat(day), time(h, m)).astimezone(UTC)


def insert_active(project: str, started: datetime) -> int:
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO active (project, start_ts) VALUES (?, ?)", (project, started.isoformat())
        ).lastrowid


def projects() -> list[str]:
    return [r["project"] for r in db.get_sessions(100_000)]


# ── Row numbers ────────────────────────────────────────────────────────────────

def test_add_prints_the_row_number_that_edit_and_delete_take(run):
    assert run("add", "Older", "--start", "09:00", "--end", "10:00", "--date", DAY).code == 0
    result = run("add", "Newer", "--start", "11:00", "--end", "12:00", "--date", DAY)
    assert "Added row #1" in result.out
    assert run("delete", "1", stdin="y\n").code == 0
    assert projects() == ["Older"]


def test_edit_reports_where_the_row_went(run):
    run("add", "A", "--start", "09:00", "--end", "10:00", "--date", DAY)
    run("add", "B", "--start", "11:00", "--end", "12:00", "--date", DAY)
    result = run("edit", "2", "--start", "11:30", "--end", "12:30", "-p", "C")
    assert result.code == 0
    assert "Updated row #2 (now row #1)" in result.out
    assert projects() == ["C", "B"]


# ── Bad input ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("argv, code, message", [
    (["add", "X", "--start", "25:00", "--end", "10:00"], 2, "invalid time '25:00'"),
    (["add", "X", "--start", "09:00", "--end", "10:00", "--date", "2026-13-01"], 2, "invalid date"),
    (["add", "  ", "--start", "09:00", "--end", "10:00"], 2, "can't be empty"),
    (["edit", "1", "--end", "9am"], 2, "invalid time"),
    (["log", "-d", "0"], 2, "must be 1 or more"),
    (["delete", "0"], 2, "must be 1 or more"),
    (["merge", "1"], 1, "at least two"),
    (["merge", "1", "1"], 1, "at least two"),
    (["edit", "5", "--end", "10:00"], 1, "Row #5 not found"),
    (["add", "X", "--start", "10:00", "--end", "09:00", "--date", DAY], 1, "End time must be after start time"),
    (["add", "X", "--start", "09:00", "--end", "10:00", "--date", "0001-01-01"], 1, "0001-01-01 is out of range"),
    (["add", "X", "--start", "09:00", "--end", "00:00", "--date", "9999-12-31"], 1, "9999-12-31 is out of range"),
    # Bytes that aren't UTF-8 arrive as surrogates and can't be stored.
    (["add", "bad\udcffname", "--start", "09:00", "--end", "10:00"], 2, "not valid UTF-8"),
    (["add", "X", "--start", "09:00", "--end", "10:00", "-n", "bad\udcff"], 2, "not valid UTF-8"),
    (["rename", "bad\udcff", "X"], 2, "not valid UTF-8"),
    (["delete", "99999999999999999999"], 1, "not found"),
    (["edit", "99999999999999999999", "--end", "10:00"], 1, "not found"),
])
def test_bad_input_gets_a_clean_error(run, argv, code, message):
    run("add", "Kept", "--start", "09:00", "--end", "10:00", "--date", DAY)
    result = run(*argv)
    assert result.code == code
    assert message in result.err
    assert "Traceback" not in result.err
    assert projects() == ["Kept"]


@pytest.mark.parametrize("days", ["1000000", "99999999999999999999"])
def test_log_with_more_days_than_the_calendar_shows_everything(run, days):
    run("add", "Kept", "--start", "09:00", "--end", "10:00", "--date", DAY)
    result = run("log", "-d", days)
    assert result.code == 0, result.err
    assert "Kept" in result.out


def test_a_time_that_comes_twice_says_which_one_it_took(run, local_tz):
    # 01:00 to 02:00 happens twice on the night the UK clocks go back.
    local_tz("Europe/London")
    result = run("add", "Amb", "--start", "01:30", "--end", "02:30", "--date", "2026-10-25")
    assert result.code == 0
    assert "01:30 comes twice on 2026-10-25" in result.out
    assert "(2h 00m)" in result.out
    assert "comes twice" not in run("add", "Fine", "--start", "03:00", "--end", "04:00", "--date", "2026-10-25").out


def test_a_time_skipped_by_dst_is_named_as_such(run, local_tz):
    local_tz("Europe/London")
    result = run("add", "X", "--start", "01:30", "--end", "02:30", "--date", "2026-03-29")
    assert result.code == 1
    assert "01:30 doesn't exist on 2026-03-29" in result.err
    assert projects() == []


def test_end_of_midnight_closes_the_day(run):
    assert run("add", "Late", "--start", "22:00", "--end", "00:00", "--date", DAY).code == 0
    row = db.get_session_by_row(1)
    assert datetime.fromisoformat(row["end_ts"]) == local_midnight(date(2026, 6, 11))
    assert row["duration_sec"] == 7200


@pytest.mark.parametrize("argv", [["delete", "1"], ["merge", "1", "2"]])
def test_confirmation_with_stdin_closed_changes_nothing(run, argv):
    run("add", "A", "--start", "09:00", "--end", "10:00", "--date", DAY)
    run("add", "A", "--start", "10:00", "--end", "11:00", "--date", DAY)
    result = run(*argv, stdin="")
    assert result.code == 1
    assert "No answer on stdin" in result.err
    assert len(projects()) == 2


def test_rename_of_an_unknown_project_fails(run):
    result = run("rename", "Ghost", "Other")
    assert result.code == 1
    assert "not found" in result.err


def test_rename_finds_a_project_that_only_has_a_running_timer(run):
    insert_active("Solo", datetime.now(UTC))
    result = run("rename", "Solo", "Duo")
    assert result.code == 0
    assert [a["project"] for a in db.get_all_active()] == ["Duo"]


def test_rename_into_an_existing_project_keeps_its_color(run):
    config.save_colors({"A": "red", "B": "blue"})
    run("add", "A", "--start", "09:00", "--end", "10:00", "--date", DAY)
    run("add", "B", "--start", "11:00", "--end", "12:00", "--date", DAY)
    result = run("rename", "A", "B")
    assert result.code == 0
    assert "joined with the existing project" in result.out
    assert config.load_colors() == {"B": "blue"}
    assert projects() == ["B", "B"]


# ── One timer per project ──────────────────────────────────────────────────────

def test_start_refuses_a_project_that_is_already_running(run, timer_calls):
    assert run("start", "Blog").code == 0
    result = run("start", "Blog")
    assert result.code == 1
    assert "Blog already has a running timer" in result.err
    assert len(timer_calls) == 1
    assert [a["project"] for a in db.get_all_active()] == ["Blog"]


def test_rename_refuses_to_join_two_running_timers(run):
    insert_active("Old", datetime.now(UTC))
    insert_active("Target", datetime.now(UTC))
    result = run("rename", "Old", "Target")
    assert result.code == 1
    assert "both have a running timer" in result.err
    assert sorted(a["project"] for a in db.get_all_active()) == ["Old", "Target"]


# ── Merge ──────────────────────────────────────────────────────────────────────

def test_span_merge_over_a_running_timer_is_refused(run):
    run("add", "A", "--start", "08:00", "--end", "09:00", "--date", DAY)
    run("add", "A", "--start", "10:00", "--end", "11:00", "--date", DAY)
    insert_active("B", at("09:15"))
    result = run("merge", "1", "2", stdin="y\n")
    assert result.code == 1
    assert "running B timer (started 09:15)" in result.err
    assert len(projects()) == 2


def test_merge_takes_three_rows_and_keeps_all_notes(run):
    run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", DAY, "-n", "outline")
    run("add", "Blog", "--start", "10:00", "--end", "11:00", "--date", DAY)
    run("add", "Blog", "--start", "11:00", "--end", "12:00", "--date", DAY, "-n", "draft")
    result = run("merge", "1", "2", "3", stdin="y\n")
    assert result.code == 0
    assert "Merged into row #1" in result.out
    rows = db.get_sessions(100_000)
    assert len(rows) == 1
    assert (rows[0]["note"], rows[0]["duration_sec"]) == ("outline / draft", 3 * 3600)


def test_span_merge_over_another_session_is_refused(run):
    run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", DAY)
    run("add", "Thesis", "--start", "10:15", "--end", "10:45", "--date", DAY)
    run("add", "Blog", "--start", "11:00", "--end", "12:00", "--date", DAY)
    result = run("merge", "1", "3", stdin="y\n")
    assert result.code == 1
    assert "would cover Thesis" in result.err
    assert len(projects()) == 3


def test_merge_across_days_is_refused(run):
    run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", DAY)
    run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", "2026-06-11")
    result = run("merge", "1", "2", stdin="y\n")
    assert result.code == 1
    assert "different days" in result.err


# ── Resume ─────────────────────────────────────────────────────────────────────

def test_resume_asks_first_and_names_the_gap(run, timer_calls):
    run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", DAY)
    result = run("resume", stdin="n\n")
    assert "counts as work" in result.out
    assert "Canceled" in result.out
    assert timer_calls == []
    assert db.get_all_active() == []
    assert projects() == ["Blog"]


def test_resume_on_yes_continues_from_the_original_start(run, timer_calls):
    run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", DAY)
    assert run("resume", stdin="y\n").code == 0
    [active] = db.get_all_active()
    assert timer_calls == [("Blog", active["id"])]
    assert active["start_ts"] == at("09:00").isoformat()
    assert projects() == []


def test_resume_refuses_a_second_timer_for_a_project(run, timer_calls):
    run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", DAY)
    insert_active("Blog", datetime.now(UTC))
    result = run("resume", stdin="y\n")
    assert result.code == 1
    assert "already has a running timer" in result.err
    assert timer_calls == []
    assert len(db.get_all_active()) == 1
    assert projects() == ["Blog"]


def test_resume_refuses_a_session_that_ends_later_today_before_asking(run, timer_calls):
    later = datetime.now(UTC) + timedelta(hours=2)
    db.add_session("Blog", later, later + timedelta(minutes=30))
    result = run("resume", stdin="y\n")
    assert result.code == 1
    assert "ends in the future" in result.err
    assert "counts as work" not in result.out
    assert timer_calls == []


def test_resume_of_a_paused_session_starts_from_now(run, timer_calls):
    sid = insert_active("Blog", datetime.now(UTC) - timedelta(minutes=30))
    db.pause_session(sid)
    assert run("resume").code == 0
    [active] = db.get_all_active()
    assert datetime.now(UTC) - datetime.fromisoformat(active["start_ts"]) < timedelta(minutes=1)
    assert timer_calls == [("Blog", active["id"])]
    assert db.get_session_by_row(1)["paused"] == 0


def test_cancel_after_resume_puts_the_session_back(run, timer_calls):
    # Resume deleted the saved row and cancel then dropped the timer, so
    # undoing a resume made by mistake lost hours that were already saved.
    run("add", "Client", "--start", "08:00", "--end", "11:00", "--date", DAY, "-n", "billable")
    before = [tuple(r)[1:] for r in db.get_sessions(100_000)]
    assert run("resume", stdin="y\n").code == 0
    assert projects() == []
    result = run("cancel")
    assert result.code == 0
    assert "Canceled the resume of Client" in result.out
    assert db.get_all_active() == []
    assert [tuple(r)[1:] for r in db.get_sessions(100_000)] == before


# ── Stop and cancel ────────────────────────────────────────────────────────────

def test_stop_and_cancel_act_on_the_timer_started_last(run, timer_calls):
    # A resumed timer keeps its old start, so "most recent" by start time
    # was the other timer, and cancel threw that one's time away.
    run("add", "Resumed", "--start", "08:00", "--end", "09:00", "--date", DAY)
    insert_active("Other", datetime.now(UTC) - timedelta(minutes=30))
    assert run("resume", stdin="y\n").code == 0
    result = run("cancel")
    assert "Canceling the one started last, Resumed" in result.out
    assert [a["project"] for a in db.get_all_active()] == ["Other"]
    assert projects() == ["Resumed"]


def test_stop_and_cancel_take_a_project(run):
    insert_active("A", datetime.now(UTC) - timedelta(minutes=30))
    insert_active("B", datetime.now(UTC) - timedelta(minutes=20))
    assert run("stop", "A").code == 0
    assert [a["project"] for a in db.get_all_active()] == ["B"]
    result = run("cancel", "Nope")
    assert result.code == 1
    assert "Nope has no running timer." in result.err
    assert run("cancel", "B").code == 0
    assert db.get_all_active() == []
    assert projects() == ["A"]


# ── Colors are cosmetic ────────────────────────────────────────────────────────

def test_a_color_that_cant_be_saved_never_stops_tracking(run, timer_calls, monkeypatch):
    # start put the timer row in first and saved the color after it, so a
    # failed save crashed with a timer left counting and no process behind
    # it. add crashed before saving the session at all.
    def read_only(path, text):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(config, "write_atomic", read_only)
    result = run("start", "NewProj")
    assert result.code == 0
    assert "Permission denied" in result.err
    assert "Colors were not saved" in result.err
    [active] = db.get_all_active()
    assert timer_calls == [("NewProj", active["id"])]
    assert run("add", "Other", "--start", "09:00", "--end", "10:00", "--date", DAY).code == 0
    assert projects() == ["Other"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_config_that_cant_be_read_is_left_alone(run):
    # A read error counted as an empty file, and the save that followed
    # replaced it with a bare [colors], export_path and comments gone.
    path = config.get_config_path()
    text = 'export_path = "~/notes/hours.md"\n# mine\n\n[colors]\n"Garden" = "red"\n'
    path.write_text(text, encoding="utf-8")
    path.chmod(0)
    try:
        result = run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", DAY)
    finally:
        path.chmod(0o644)
    assert result.code == 0
    assert "Can't read" in result.err
    assert path.read_text(encoding="utf-8") == text
    assert projects() == ["Blog"]


def test_a_config_that_isnt_utf8_is_left_alone(run):
    # The save wrote the byte back as U+FFFD, so the export_path holding
    # it pointed somewhere else for good.
    path = config.get_config_path()
    data = b'export_path = "/notes/caf\xe8.md"\n\n[colors]\n"Garden" = "red"\n'
    path.write_bytes(data)
    result = run("add", "Blog", "--start", "09:00", "--end", "10:00", "--date", DAY)
    assert result.code == 0
    assert "isn't UTF-8" in result.err
    assert path.read_bytes() == data


# ── Add ────────────────────────────────────────────────────────────────────────

def test_overlapping_add_warns(run):
    run("add", "A", "--start", "09:00", "--end", "10:00", "--date", DAY)
    result = run("add", "B", "--start", "09:30", "--end", "10:30", "--date", DAY)
    assert result.code == 0
    assert "Warning: overlaps row #2 A 09:00–10:00" in result.out
    assert "Warning" not in run("add", "C", "--start", "10:30", "--end", "11:00", "--date", DAY).out


# ── Export ─────────────────────────────────────────────────────────────────────

def test_export_writes_to_the_data_dir_by_default(run, sandbox):
    result = run("export")
    assert result.code == 0
    assert (sandbox / "data" / "tt" / "time-tracking.md").is_file()
    assert not (sandbox / "home" / "Documents").exists()


def test_export_path_comes_from_config(run, sandbox):
    config.get_config_path().write_text('export_path = "~/notes/tt.md"\n', encoding="utf-8")
    assert run("export").code == 0
    assert (sandbox / "home" / "notes" / "tt.md").is_file()


def no_temp_files(folder: Path) -> bool:
    return not [p for p in folder.iterdir() if p.name.endswith(".tmp")]


def test_export_to_a_folder_fails_cleanly(run, sandbox):
    result = run("export", "--output", str(sandbox))
    assert result.code == 1
    assert "is a folder" in result.err
    assert no_temp_files(sandbox.parent)


def test_export_path_set_to_a_folder_fails_cleanly(run, sandbox):
    (sandbox / "home").mkdir(exist_ok=True)
    config.get_config_path().write_text('export_path = "~"\n', encoding="utf-8")
    result = run("export")
    assert result.code == 1
    assert "is a folder" in result.err
    assert no_temp_files(sandbox)


def test_export_somewhere_it_cant_write_fails_cleanly(run, sandbox):
    (sandbox / "ro").mkdir()
    (sandbox / "ro").chmod(0o500)
    try:
        result = run("export", "--output", str(sandbox / "ro" / "sub" / "x.md"))
    finally:
        (sandbox / "ro").chmod(0o700)
    assert result.code == 1
    assert "Can't write" in result.err
    assert "Traceback" not in result.err


def test_export_path_under_colors_still_counts_and_says_so(run, sandbox):
    config.get_config_path().write_text(
        '[colors]\n"Blog" = "red"\nexport_path = "~/after.md"\n', encoding="utf-8"
    )
    result = run("export")
    assert result.code == 0
    assert (sandbox / "home" / "after.md").is_file()
    assert "export_path in config.toml is under [colors]" in result.err


def test_export_says_when_config_toml_doesnt_parse(run, sandbox):
    # export_path written without quotes was dropped without a word, and
    # the export quietly went to the data dir instead.
    config.get_config_path().write_text("export_path = ~/notes/hours.md\n", encoding="utf-8")
    result = run("export")
    assert result.code == 0
    assert "isn't valid TOML" in result.err
    assert "line 1" in result.err
    assert "Warning" not in run("add", "A", "--start", "09:00", "--end", "10:00", "--date", DAY).err


def test_export_through_a_symlink_updates_the_file_it_points_at(run, sandbox):
    # The rename replaced the link with a plain file, and a note in the
    # vault that the link pointed at stopped getting updates.
    real = sandbox / "vault" / "real.md"
    real.parent.mkdir()
    real.write_text("old\n", encoding="utf-8")
    link = sandbox / "hours.md"
    link.symlink_to(real)
    assert run("export", "--output", str(link)).code == 0
    assert link.is_symlink()
    assert real.read_text(encoding="utf-8").startswith("# Time Tracking")


def test_export_keeps_pipes_and_line_breaks_inside_their_cells(run, sandbox):
    today = date.today()
    db.add_session("a|b", local_datetime(today, time(9)), local_datetime(today, time(10)), "x | y\nz")
    text = export_text(run, sandbox)
    assert "| a\\|b | 09:00 | 10:00 | 1h 00m | x \\| y z |" in text
    assert "| a\\|b | 1h 00m |" in section(text, "Today")


def freeze(monkeypatch, now: datetime) -> None:
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.astimezone().replace(tzinfo=None)

    monkeypatch.setattr(cli, "datetime", Frozen)


def export_text(run, sandbox) -> str:
    target = sandbox / "export.md"
    assert run("export", "--output", str(target)).code == 0
    return target.read_text(encoding="utf-8")


def section(text: str, title: str) -> str:
    return text.split(f"## {title}")[1].split("\n## ")[0]


def test_export_counts_every_running_timer_on_its_own_days(run, sandbox, monkeypatch, local_tz):
    local_tz("Europe/Berlin")
    freeze(monkeypatch, at("10:00", "2026-10-07"))  # a Wednesday
    insert_active("Blog", at("22:00", "2026-10-06"))
    insert_active("Thesis", at("09:00", "2026-10-07"))
    text = export_text(run, sandbox)
    today = section(text, "Today")
    assert "| Blog *(tracking)* | 10h 00m |" in today
    assert "| Thesis *(tracking)* | 1h 00m |" in today
    assert "| **Total** | **11h 00m** |" in today
    assert "| Blog *(tracking)* | 12h 00m |" in section(text, "This Week")
    assert "Currently tracking **Blog**" in text and "**Thesis**" in text


def test_export_ranges_start_at_local_midnight_across_dst(run, sandbox, monkeypatch, local_tz):
    local_tz("Europe/London")
    freeze(monkeypatch, at("23:30", "2026-10-25"))  # the 25-hour Sunday
    for day in ("2026-10-25", "2026-10-19", "2026-10-01"):
        db.add_session("Early", at("00:15", day), at("00:45", day))
    text = export_text(run, sandbox)
    assert "| **Total** | **30m** |" in section(text, "Today")
    assert "| **Total** | **1h 00m** |" in section(text, "This Week")
    assert "| **Total** | **1h 30m** |" in section(text, "This Month")


# ── Output with markup characters ──────────────────────────────────────────────

def test_brackets_in_names_and_notes_print_literally(run):
    added = run("add", "[/x]proj", "--start", "09:00", "--end", "10:00", "--date", DAY, "-n", "[bold]x[/bold] [/y] array[i]")
    assert added.code == 0
    assert "[/x]proj" in added.out
    log = run("log", "-d", "100000")
    assert log.code == 0
    assert "[/x]proj" in log.out and "[bold]x[/bold] [/y] array[i]" in log.out
    listed = run("list")
    assert listed.code == 0 and "[/x]proj" in listed.out


# ── Reports ────────────────────────────────────────────────────────────────────

def render(fn, rows: list[dict], start: datetime) -> str:
    buf = io.StringIO()
    fn(rows, {}, start, con=Console(file=buf, width=120))
    return buf.getvalue()


def test_weekly_header_uses_the_local_week(local_tz):
    local_tz("Europe/Berlin")
    monday = local_midnight(date(2026, 10, 5)).astimezone(UTC)  # Sunday 22:00 in UTC
    assert "Week 41 (Oct 05 - Oct 11)" in render(render_weekly, [], monday)


def test_december_lists_week_49_before_week_1():
    rows = [
        {"project": "Blog", "start_ts": at("09:00", d).isoformat(), "end_ts": at("10:00", d).isoformat(), "duration_sec": 3600.0}
        for d in ("2025-12-01", "2025-12-30")
    ]
    out = render(render_monthly, rows, local_midnight(date(2025, 12, 1)).astimezone(UTC))
    assert out.index("Week 49") < out.index("Week 1 ")


def test_piped_report_counts_the_part_of_a_row_after_midnight(run, local_tz):
    # A row stored unsplit (by an older version, or in another zone) that
    # crosses into today: the piped report only took rows starting today.
    local_tz("America/New_York")
    today = date.today()
    start = local_datetime(today - timedelta(days=1), time(23)).astimezone(UTC)
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (project, start_ts, end_ts, duration_sec) VALUES ('Trip', ?, ?, 7200)",
            (start.isoformat(), (start + timedelta(hours=2)).isoformat()),
        )
    result = run("report")
    assert result.code == 0
    assert "Trip 1h 00m" in result.out


def test_cjk_names_line_up_in_the_reports():
    # Names were padded by characters, and a CJK character is two cells.
    rows = [
        {"project": name, "start_ts": at("09:00").isoformat(), "end_ts": at(end).isoformat(), "duration_sec": secs}
        for name, end, secs in (("日本語", "10:00", 3600.0), ("abc", "09:30", 1800.0))
    ]
    out = render(render_daily, rows, local_midnight(date.fromisoformat(DAY)).astimezone(UTC))
    lines = {name: next(line for line in out.splitlines() if name in line) for name in ("日本語", "abc")}
    assert cell_len(lines["日本語"].split("1h 00m")[0]) == cell_len(lines["abc"].split("30m 00s")[0]), out


def test_month_rows_line_up_whatever_the_week_number():
    # "Week 1" rows sat a column left of "Week 49" ones, and so did every
    # second project in a two-digit week.
    rows = [
        {"project": p, "start_ts": at("09:00", d).isoformat(), "end_ts": at("10:00", d).isoformat(), "duration_sec": 3600.0}
        for p, d in (("Blog", "2025-12-01"), ("Thesis", "2025-12-02"), ("Blog", "2025-12-30"), ("Thesis", "2025-12-30"))
    ]
    out = render(render_monthly, rows, local_midnight(date(2025, 12, 1)).astimezone(UTC))
    week_lines = out.split("Project totals")[0].splitlines()
    columns = {
        line.index(name) for line in week_lines for name in ("Blog", "Thesis") if name in line
    }
    assert len(columns) == 1, out


# ── Live timer ─────────────────────────────────────────────────────────────────

def test_the_timer_counts_only_todays_part_toward_today(local_tz):
    # A timer started yesterday put all of its time into "today".
    local_tz("Europe/London")
    now = at("10:59", "2026-06-11")
    assert timer.running_today(at("10:00", DAY), now) == (10 * 60 + 59) * 60
    assert timer.running_today(at("09:00", "2026-06-11"), now) == 119 * 60


def test_the_timer_shows_the_start_date_once_it_isnt_today(local_tz):
    local_tz("Europe/London")
    now = at("10:59", "2026-06-11")
    assert timer.started_label(at("09:00", "2026-06-11"), now) == "started: 09:00"
    assert timer.started_label(at("10:00", DAY), now) == "started: Wed 2026-06-10 10:00"


def test_the_timer_shows_edits_made_while_it_runs(monkeypatch):
    # It read the row once, so a start moved in the TUI, a rename or a new
    # note never showed, while stopping saved all of them.
    sid, started = db.start_session("Proj", "first note")
    frames: list[str] = []
    ticks = 0

    def sleep(_: float) -> None:
        nonlocal ticks
        ticks += 1
        if ticks == 3:
            with db.get_conn() as conn:
                conn.execute(
                    "UPDATE active SET start_ts = ?, project = ?, note = ? WHERE id = ?",
                    ((started - timedelta(hours=1)).isoformat(), "Renamed", "second note", sid),
                )
        if ticks == 11:
            timer._running = False

    monkeypatch.setattr(timer.time, "sleep", sleep)
    monkeypatch.setattr(timer.signal, "signal", lambda *args: None)
    monkeypatch.setattr(timer, "_write", lambda text: frames.append(text) or True)
    monkeypatch.setattr(timer, "render_stop_summary", lambda *args: None)
    timer.run_timer("Proj", sid)

    last = [f for f in frames if "today:" in f][-1]
    assert "Renamed" in last and "Proj" not in last
    assert "01:00:" in last
    assert "note: second note" in last
    assert projects() == ["Renamed"]


# ── Hangup ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("terminal_gone", [False, True], ids=["sighup", "sighup-closed-pane"])
def test_hangup_saves_the_running_timer(terminal_gone):
    root = Path(tt.__file__).resolve().parent.parent
    proc = subprocess.Popen(
        [sys.executable, "-m", "tt.cli", "start", "Hangup"],
        cwd=root, env=os.environ.copy(),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = clock.monotonic() + 20
        while not db.get_all_active():
            assert proc.poll() is None and clock.monotonic() < deadline, "timer never started"
            clock.sleep(0.1)
        # Started five minutes ago, so stopping saves a session.
        with db.get_conn() as conn:
            conn.execute("UPDATE active SET start_ts = ?", ((datetime.now(UTC) - timedelta(minutes=5)).isoformat(),))
        if terminal_gone:
            proc.stdout.close()
        proc.send_signal(signal.SIGHUP)
        proc.wait(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert db.get_all_active() == []
    assert projects() == ["Hangup"]


def test_nohup_keeps_the_timer_running_through_a_hangup():
    # nohup ignores SIGHUP so the job outlives the terminal; tt overrode that.
    root = Path(tt.__file__).resolve().parent.parent
    proc = subprocess.Popen(
        [sys.executable, "-m", "tt.cli", "start", "Background"],
        cwd=root, env=os.environ.copy(),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN),
    )
    try:
        deadline = clock.monotonic() + 20
        while not db.get_all_active():
            assert proc.poll() is None and clock.monotonic() < deadline, "timer never started"
            clock.sleep(0.1)
        with db.get_conn() as conn:
            conn.execute("UPDATE active SET start_ts = ?", ((datetime.now(UTC) - timedelta(minutes=5)).isoformat(),))
        proc.send_signal(signal.SIGHUP)
        clock.sleep(1.5)
        assert proc.poll() is None
        assert [a["project"] for a in db.get_all_active()] == ["Background"]
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    assert db.get_all_active() == []
    assert projects() == ["Background"]
