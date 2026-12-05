import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from tt import db


def _zone_at_noon() -> str:
    """A fixed-offset zone in which it is about noon right now.

    Many tests start a timer minutes or hours back and stop it now. Run near
    midnight, those sessions are split per day and the expected rows double.
    At noon nothing in the suite comes near a day boundary.
    """
    utc = time.gmtime()
    minutes = 12 * 60 - (utc.tm_hour * 60 + utc.tm_min)
    sign = "-" if minutes >= 0 else "+"  # POSIX counts offsets west of UTC
    minutes = abs(minutes)
    return f"NOON{sign}{minutes // 60:02d}:{minutes % 60:02d}"


os.environ["TZ"] = _zone_at_noon()
time.tzset()


@pytest.fixture(autouse=True)
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point tt at a throwaway home and XDG tree so tests never see the real db."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("THEME_CURRENT", raising=False)
    db.init_db()
    return tmp_path


@pytest.fixture
def local_tz() -> Iterator[Callable[[str], None]]:
    """Switch the process time zone, e.g. local_tz("Europe/London")."""
    original = os.environ.get("TZ")

    def switch(name: str) -> None:
        os.environ["TZ"] = name
        time.tzset()

    yield switch
    if original is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = original
    time.tzset()
