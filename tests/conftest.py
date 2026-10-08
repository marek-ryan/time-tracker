import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from tt import db


@pytest.fixture(autouse=True)
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point tt at a throwaway home and XDG tree so tests never see the real db."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    # The panels poll on mount, before the app gets to init_db().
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
