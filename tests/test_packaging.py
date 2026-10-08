"""What a regular (non-editable) install ships."""

import tomllib
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_every_data_file_in_the_package_ships():
    # styles.tcss was left out, so an installed tt died with a StylesheetError.
    package = ROOT / "tt"
    patterns = PYPROJECT["tool"]["setuptools"]["package-data"]["tt"]
    data = [
        p.relative_to(package).as_posix()
        for p in package.rglob("*")
        if p.is_file()
        and p.suffix not in {".py", ".pyc"}
        and "__pycache__" not in p.parts
        and not p.name.startswith(".")  # editor swap files, .DS_Store
    ]
    assert "tui/styles.tcss" in data
    assert [f for f in data if not any(fnmatchcase(f, pattern) for pattern in patterns)] == []


def test_files_named_in_the_metadata_exist():
    project = PYPROJECT["project"]
    for name in [project["readme"], *project["license-files"]]:
        assert (ROOT / name).is_file(), name
