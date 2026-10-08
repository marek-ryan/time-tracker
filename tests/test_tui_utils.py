"""Time parsing for the dialogs and bar fitting for the report panel."""

import io
import re
from datetime import date, datetime, timedelta, timezone

import pytest
from rich.cells import cell_len
from rich.console import Console
from rich.text import Text

from tt.display import BAR_CHAR, BAR_MAX_WIDTH, render_monthly, render_weekly
from tt.interactive import _get_range_for_period
from tt.tui.modals.session_list import describe
from tt.tui.panels.report import fit_bars
from tt.tui.utils import SkippedTime, clip, compute_duration_label, local_to_utc, parse_span, parse_start
UTC = timezone.utc
DURATION = re.compile(r"\d+[hm] \d\d[ms]")


@pytest.fixture(autouse=True)
def london(local_tz):
    """The UK changes its clocks on the last Sundays of March and October."""
    local_tz("Europe/London")


def test_each_time_gets_the_offset_in_force_at_that_moment():
    # 2026-10-25: summer time until 02:00, then winter time.
    assert parse_start(date(2026, 10, 25), "00:30") == datetime(2026, 10, 24, 23, 30, tzinfo=UTC)
    assert parse_start(date(2026, 10, 25), "09:00") == datetime(2026, 10, 25, 9, 0, tzinfo=UTC)
    assert parse_start(date(2026, 3, 29), "09:00") == datetime(2026, 3, 29, 8, 0, tzinfo=UTC)


def test_a_time_the_clocks_skip_has_no_instant():
    assert local_to_utc(date(2026, 3, 29), datetime(2000, 1, 1, 1, 30).time()) is None
    with pytest.raises(SkippedTime, match="01:30 does not exist"):
        parse_start(date(2026, 3, 29), "01:30")


def test_an_end_of_midnight_is_the_end_of_the_day():
    start, end = parse_span(date(2026, 6, 1), "22:30", "00:00")
    assert end - start == timedelta(hours=1, minutes=30)
    start, end = parse_span(date(2026, 6, 1), "00:00", "00:00")
    assert end - start == timedelta(days=1)


@pytest.mark.parametrize("start, end, message", [
    ("09:00", "08:00", "End must be after start"),
    ("09:00", "09:00", "End must be after start"),
    ("9", "10:00", "Invalid start time"),
    ("09:00", "25:00", "Invalid end time"),
])
def test_a_bad_span_says_what_is_wrong(start, end, message):
    with pytest.raises(ValueError, match=message):
        parse_span(date(2026, 6, 1), start, end)


def test_the_duration_preview_counts_real_time():
    # The repeated hour on the autumn change night is an hour worked.
    assert compute_duration_label("2026-10-25", "00:30", "03:00") == "[dim]= 3h 30m[/dim]"
    assert compute_duration_label("2026-06-01", "22:00", "00:00") == "[dim]= 2h 00m[/dim]"
    assert "end ≤ start" in compute_duration_label("2026-06-01", "10:00", "09:00")
    assert "no such time" in compute_duration_label("2026-03-29", "01:30", "03:00")
    assert compute_duration_label("2026-06-01", "10:", "11:00") == ""


def report(*bars: int) -> Text:
    lines = [Text("Week 41")]
    for i, length in enumerate(bars):
        line = Text(f"  p{i}  1h 00m      ")
        line.append(BAR_CHAR * length, style="green")
        lines.append(line)
    return Text("\n").join(lines)


def test_bars_shrink_together_to_fit_the_panel():
    lines = fit_bars(report(BAR_MAX_WIDTH, BAR_MAX_WIDTH // 2), 32).plain.splitlines()
    assert max(len(line) for line in lines) <= 32
    long, short = (line.count(BAR_CHAR) for line in lines[1:])
    assert long == 32 - len("  p0  1h 00m      ")
    assert short == round(long / 2)


def test_bars_keep_their_length_when_there_is_room():
    text = report(BAR_MAX_WIDTH, 10)
    assert fit_bars(text, 200).plain == text.plain


def test_bars_go_under_their_labels_when_there_is_no_room_beside_them():
    lines = fit_bars(report(BAR_MAX_WIDTH, BAR_MAX_WIDTH // 2), 20).plain.splitlines()
    assert lines == ["Week 41", "  p0  1h 00m", BAR_CHAR * 20, "  p1  1h 00m", BAR_CHAR * 10]


def test_fitting_keeps_the_bar_colors():
    fitted = fit_bars(report(BAR_MAX_WIDTH), 32)
    assert any(span.style == "green" for span in fitted.spans)


def test_control_characters_become_visible():
    # Rich and Textual pass ESC through, and the terminal acted on it.
    assert clip("red\x1b[31mtext") == "red\ufffd[31mtext"
    assert clip("a\x07b\x9bc\x7f") == "a\ufffdb\ufffdc\ufffd"


def test_session_rows_line_up_whatever_the_duration():
    # The details sit right of the name, so "1h 59m" put a row's date a
    # cell off from one with "20m 36s".
    start = datetime(2026, 10, 8, 9, 10, tzinfo=timezone.utc)
    short = describe(start.isoformat(), (start + timedelta(minutes=20)).isoformat(), 1236)
    long = describe(start.isoformat(), (start + timedelta(hours=2)).isoformat(), 7140)
    assert len(short) == len(long)
    assert long.endswith(" 1h 59m") and short.endswith("20m 36s")


@pytest.mark.parametrize("view", ["week", "month"])
def test_wide_names_are_cut_by_cells_and_keep_their_column(view, local_tz):
    # The cut counted characters against cells and stripped the indent
    # once it reached it: a CJK name became a bare "…  30m 00s" at the
    # edge of the panel, and each line was squeezed on its own, so the
    # durations zigzagged.
    local_tz("Europe/London")
    names = ["日本語のプロジェクト名前", "Data pipeline", "a-very-long-project-name-for-the-client", "Ab"]
    start, end, ref = _get_range_for_period(view, 0)
    rows = [
        {"project": name, "start_ts": (start + timedelta(hours=8 + i)).isoformat(),
         "end_ts": (start + timedelta(hours=8 + i, minutes=30 + 7 * i)).isoformat(),
         "duration_sec": (30 + 7 * i) * 60.0}
        for i, name in enumerate(names)
    ]
    buf = io.StringIO()
    con = Console(file=buf, width=500, force_terminal=True, color_system="standard")
    (render_weekly if view == "week" else render_monthly)(rows, {}, ref, con=con)
    lines = fit_bars(Text.from_ansi(buf.getvalue()), 25).plain.splitlines()
    labels = [line for line in lines if DURATION.search(line)]
    assert all(cell_len(line) <= 25 for line in lines)
    # Every name keeps some letters and its indent.
    assert all(re.match(r" {2}\S", line) or re.match(r" {7,}\S", line) for line in labels), labels
    assert not any(re.match(r" *…", line) for line in labels), labels
    columns = {cell_len(line[:DURATION.search(line).start()]) for line in labels if not line.startswith("  Total")}
    assert len(columns) <= 2, labels  # one for the period's rows, one for the totals


def test_clip_cuts_by_cells_and_keeps_one_line():
    assert clip("client-acme-website", 10) == "client-ac…"
    assert clip("日本語の名前", 7) == "日本語…"
    assert clip("short", 10) == "short"
    assert clip("two\nlines\tand tab") == "two lines and tab"
