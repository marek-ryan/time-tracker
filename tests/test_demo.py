"""tt --demo: made-up data in a temp folder, the real data left alone."""

import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tt import cli, config, db, demo
from tt.time_utils import local_midnight, split_session_by_day
from tt.tui.app import TimeTrackerApp
from tui_helpers import active, screen_text, sessions

ROOT = Path(__file__).resolve().parent.parent
UTC = timezone.utc
FOLDER = re.compile(r"Demo data is in (.+) \(delete it when done\)")


def snapshot(root: Path) -> dict[str, str | None]:
    """Every path under root, with a checksum for each file."""
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
        for p in sorted(root.rglob("*"))
    }


@pytest.fixture
def real_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home in use: a database with hours in it and a config that exports to a vault."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    db.init_db()
    db.add_session("Client work", datetime(2026, 10, 1, 8, tzinfo=UTC), datetime(2026, 10, 1, 9, tzinfo=UTC), "real hours")
    config.assign_color("Client work", {})
    vault = home / "vault" / "hours.md"
    vault.parent.mkdir()
    vault.write_text("# Hours\n")
    path = config.get_config_path()
    path.write_text(f"export_path = {json.dumps(str(vault))}\n\n{path.read_text()}")
    assert config.get_export_path() == vault

    temp = tmp_path / "tmp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    return home


def demo_folder(stderr: str, tmp_path: Path) -> Path:
    match = FOLDER.search(" ".join(stderr.split()))
    assert match, stderr
    folder = Path(match[1])
    assert folder.parent == tmp_path / "tmp"
    assert (folder / "data" / "tt" / "tt.db").is_file()
    return folder


@pytest.mark.parametrize("xdg", [True, False], ids=["xdg-set", "home-only"])
def test_the_demo_never_touches_the_real_data(real_home, tmp_path, xdg):
    before = snapshot(real_home)
    env = os.environ | {"TMPDIR": str(tmp_path / "tmp"), "PYTHONPATH": str(ROOT)}
    if not xdg:
        # Defaults then point at ~/.local/share and ~/.config inside the fake home.
        env.pop("XDG_DATA_HOME")
        env.pop("XDG_CONFIG_HOME")
    commands = [
        ["log"],
        ["export"],
        ["add", "Admin", "--start", "07:00", "--end", "07:30", "-n", "early email"],
        ["rename", "Admin", "Paperwork"],
        ["stop"],
    ]
    folders = set()
    for argv in commands:
        result = subprocess.run(
            [sys.executable, "-m", "tt.cli", "--demo", *argv],
            cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stderr
        folders.add(demo_folder(result.stderr, tmp_path))

    assert snapshot(real_home) == before
    # Every run starts from a fresh folder.
    assert len(folders) == len(commands)
    exported = [f / "data" / "tt" / config.DEFAULT_EXPORT_NAME for f in folders]
    assert sum(path.is_file() for path in exported) == 1


def test_tt_demo_opens_the_tui_on_the_demo_data(real_home, tmp_path, monkeypatch, capsys):
    before = snapshot(real_home)
    seen = {}

    def run_headless(app: TimeTrackerApp) -> None:
        async def main() -> None:
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                seen["screen"] = screen_text(app)
                seen["db"] = db.get_db_path()
                seen["timers"] = [row["project"] for row in db.get_all_active()]

        asyncio.run(main())

    monkeypatch.setattr(TimeTrackerApp, "run", run_headless)
    monkeypatch.setattr(sys, "argv", ["tt", "--demo"])
    cli.main()

    folder = demo_folder(capsys.readouterr().err, tmp_path)
    assert seen["db"] == folder / "data" / "tt" / "tt.db"
    assert seen["timers"] == ["Portfolio site"]
    for project in demo.COLORS:
        assert project in seen["screen"]
    assert snapshot(real_home) == before


def test_the_folder_is_named_even_when_the_command_fails(real_home, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["tt", "--demo", "delete", "999"])
    with pytest.raises(SystemExit):
        cli.main()
    demo_folder(capsys.readouterr().err, tmp_path)


@pytest.mark.parametrize("zone, now", [
    ("Europe/London", datetime(2026, 4, 8, 15, 0, tzinfo=UTC)),       # clocks went forward on Mar 29
    ("America/New_York", datetime(2025, 11, 5, 20, 0, tzinfo=UTC)),   # and back on Nov 2
    ("America/Havana", datetime(2026, 3, 12, 18, 0, tzinfo=UTC)),     # the overnight session's midnight never happens
    ("Pacific/Kiritimati", datetime(2026, 10, 7, 23, 30, tzinfo=UTC)),
])
def test_the_demo_data_looks_like_four_real_weeks(local_tz, zone, now):
    local_tz(zone)
    demo.seed(now)
    rows = sessions()
    today = now.astimezone().date()

    assert {r["project"] for r in rows} == set(demo.COLORS)
    assert config.load_colors() == demo.COLORS
    first = datetime.fromisoformat(rows[0]["start_ts"]).astimezone().date()
    assert today - timedelta(days=27) <= first <= today - timedelta(days=25)

    # One timer, started after everything else ended, and nothing overlaps.
    [timer] = active()
    assert timer["project"] == "Portfolio site"
    assert datetime.fromisoformat(timer["start_ts"]) == now - demo.RUNNING_FOR
    ends = [datetime.fromisoformat(r["end_ts"]) for r in rows]
    starts = [datetime.fromisoformat(r["start_ts"]) for r in rows[1:]] + [now - demo.RUNNING_FOR]
    assert all(end <= start for end, start in zip(ends, starts))
    assert all(r["duration_sec"] > 0 for r in rows)

    # An evening that runs past midnight, stored as two pieces the way tt stores it.
    overnight = [
        (a, b) for a, b in zip(rows, rows[1:])
        if a["end_ts"] == b["start_ts"] and a["project"] == b["project"] == "Thesis"
    ]
    assert len(overnight) == 1
    evening, morning = overnight[0]
    midnight = local_midnight(today - timedelta(days=demo.OVERNIGHT_DAYS_AGO - 1))
    assert datetime.fromisoformat(morning["start_ts"]) == midnight
    assert evening["note"] == morning["note"]

    notes = [r["note"] for r in rows if r["note"]]
    assert 5 <= len(notes) <= len(rows) // 2

    per_day: dict = defaultdict(float)
    for r in rows:
        for day, seconds in split_session_by_day(r["start_ts"], r["end_ts"], r["duration_sec"]):
            per_day[day] += seconds / 3600
    weekdays = [first + timedelta(days=i) for i in range((today - first).days)]
    assert all(per_day[d] >= 4 for d in weekdays if d.weekday() < 5)
    assert max(per_day.values()) <= 12
    assert 25 <= sum(per_day.values()) / 4 <= 50
