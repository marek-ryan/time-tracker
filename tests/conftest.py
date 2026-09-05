from pathlib import Path

import pytest

from tt import db


@pytest.fixture(autouse=True)
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point tt at a throwaway XDG tree so tests never see the real db."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    # The panels poll on mount, before the app gets to init_db().
    db.init_db()
    return tmp_path
