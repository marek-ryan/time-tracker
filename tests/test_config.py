import multiprocessing
import tomllib
from pathlib import Path

import pytest

from tt import config, db

AWKWARD_NAMES = [
    "My Project",
    "Účtovníctvo",
    'say "hi"',
    "client.acme",
    "back\\slash",
    "tab\tname",
    "[/x]proj",
    "a = b",
    "# not a comment",
    "x]\n[colors",
    # Line breaks to str.splitlines(), plain text to TOML.
    "x\u2028[y]\u2028z",
    "a\u2029[colors]\u2029b",
    "q\x85[w]\x85e",
]


def write_config(text: str) -> Path:
    path = config.get_config_path()
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("name", AWKWARD_NAMES)
def test_save_colors_round_trips_any_project_name(name):
    config.save_colors({name: "bright_green", "Blog": "red"})
    with config.get_config_path().open("rb") as f:
        tomllib.load(f)
    assert config.load_colors() == {name: "bright_green", "Blog": "red"}


@pytest.mark.parametrize("name", AWKWARD_NAMES)
def test_saving_twice_keeps_the_file_whole(name):
    # The second save reads the first one's file back; a name that split
    # into lines there left a fake table header and lost export_path.
    write_config('export_path = "~/vault/hours.md"\n\n[colors]\n"Blog" = "red"\n')
    for _ in range(2):
        config.save_colors({**config.load_colors(), name: "bright_green"})
        tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))
    assert config.load_colors() == {name: "bright_green", "Blog": "red"}
    assert config.get_export_path().name == "hours.md"


def test_a_raw_line_separator_written_by_hand_survives_a_save():
    write_config('export_path = "/x/hours.md"\n[colors]\n"a\u2028[b]\u2028c" = "red"\n')
    config.save_colors({**config.load_colors(), "New": "blue"})
    data = tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))
    assert data == {"export_path": "/x/hours.md", "colors": {"a\u2028[b]\u2028c": "red", "New": "blue"}}


def _assign_many(tag: str, count: int, barrier) -> None:
    barrier.wait()
    for i in range(count):
        config.assign_color(f"{tag}{i}", config.load_colors())


def test_two_processes_assigning_colors_lose_nothing():
    # A fixed temp file name let one save truncate the other's, crash it,
    # or rename an empty file over config.toml and lose export_path.
    write_config('export_path = "~/vault/hours.md"\n\n[colors]\n"Blog" = "blue"\n')
    ctx = multiprocessing.get_context("fork")
    barrier = ctx.Barrier(2)
    workers = [ctx.Process(target=_assign_many, args=(tag, 150, barrier)) for tag in "AB"]
    for w in workers:
        w.start()
    for w in workers:
        w.join(timeout=60)
    assert [w.exitcode for w in workers] == [0, 0]
    data = tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))
    assert data["export_path"] == "~/vault/hours.md"
    assert len(data["colors"]) == 301
    assert sorted(p.name for p in config.get_config_path().parent.iterdir()) == ["config.toml"]


def test_a_failed_save_leaves_no_temp_file_and_the_old_config():
    write_config('[colors]\n"Blog" = "red"\n')
    with pytest.raises(UnicodeEncodeError):
        config.save_colors({"bad\udcffname": "red"})
    assert sorted(p.name for p in config.get_config_path().parent.iterdir()) == ["config.toml"]
    assert config.load_colors() == {"Blog": "red"}


def test_assign_color_survives_a_name_with_a_space():
    colors = config.assign_color("My Project", config.load_colors())
    colors = config.assign_color("Second One", colors)
    assert config.load_colors() == colors
    assert set(colors) == {"My Project", "Second One"}


def test_load_colors_salvages_bare_keys_from_older_versions():
    write_config('[colors]\nMy Project = "bright_green"\nČeština = "red"\n# Old = "blue"\nBlog = "cyan"\n')
    assert config.load_colors() == {"My Project": "bright_green", "Čeština": "red", "Blog": "cyan"}


def test_salvage_and_save_handle_a_bare_key_that_looks_like_a_table():
    write_config('[colors]\n[/x]proj = "green"\nBlog = "red"\n')
    assert config.load_colors() == {"[/x]proj": "green", "Blog": "red"}
    config.save_colors(config.load_colors())
    data = tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))
    assert data == {"colors": {"[/x]proj": "green", "Blog": "red"}}


def test_load_colors_rebuilds_dotted_bare_keys():
    write_config('[colors]\nBlog.v2 = "bright_green"\n')
    assert config.load_colors() == {"Blog.v2": "bright_green"}


@pytest.mark.parametrize("text", [
    '[colors]\nBlog = 5\nOther = "red"\n',
    'colors = "red"\n',
    "\xff\xfe not toml at all [[[",
    "[colors\n",
])
def test_load_colors_never_raises_on_a_broken_file(text):
    write_config(text)
    colors = config.load_colors()
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in colors.items())


def test_load_colors_keeps_only_string_values():
    write_config('[colors]\nBlog = 5\nOther = "red"\n')
    assert config.load_colors() == {"Other": "red"}


def test_a_value_that_isnt_a_color_is_left_alone_until_it_gets_one():
    write_config('[colors]\nBlog = 5\nOther = "red"\n')
    config.assign_color("New", config.load_colors())
    assert tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))["colors"]["Blog"] == 5
    config.assign_color("Blog", config.load_colors())
    data = tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))
    assert data["colors"] == {"Blog": "bright_blue", "Other": "red", "New": "bright_green"}


def test_save_colors_keeps_other_settings():
    write_config(
        '# my settings\nexport_path = "~/notes/tt.md"\n\n'
        '[colors]\nA = "red"\n\n[later]\nkeep = 1\n'
    )
    config.save_colors({"A": "red", "B b": "blue"})
    text = config.get_config_path().read_text(encoding="utf-8")
    data = tomllib.loads(text)
    assert text.startswith("# my settings\n")
    assert data["export_path"] == "~/notes/tt.md"
    assert data["later"] == {"keep": 1}
    assert data["colors"] == {"A": "red", "B b": "blue"}


def test_save_colors_rewrites_a_broken_colors_table_cleanly():
    write_config('export_path = "/tmp/x.md"\n[colors]\nMy Project = "bright_green"\n')
    config.save_colors(config.load_colors())
    data = tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))
    assert data == {"export_path": "/tmp/x.md", "colors": {"My Project": "bright_green"}}


def test_a_save_keeps_the_lines_it_cant_read_and_their_colors():
    # Salvage took only `key = "value"` with nothing after it, and the next
    # save rebuilt [colors] from what it took: a trailing comment or single
    # quotes cost a project its color for good, and a new project took it.
    write_config(
        '[colors]\nGarden = "bright_green"  # main project\nBlog = \'bright_blue\'\n'
        'Thesis = "bright_magenta"\nOops = bright_red\n'
    )
    old = {"Garden": "bright_green", "Blog": "bright_blue", "Thesis": "bright_magenta"}
    assert config.load_colors() == old
    colors = config.assign_color("NewProj", config.load_colors())
    assert colors["NewProj"] not in old.values()
    text = config.get_config_path().read_text(encoding="utf-8")
    assert "# main project" in text
    assert "Oops = bright_red" in text
    assert config.load_colors() == {**old, "NewProj": colors["NewProj"]}


def test_comments_in_colors_survive_a_save():
    write_config(
        '[colors]  # project colors\n# Old = "red"\n"A" = "red"  # main\n"B" = "blue"\n'
        '\n[later]\nkeep = 1\n'
    )
    config.assign_color("C", config.load_colors())
    config.rename_project_color("B", "B2", config.load_colors())
    with config.editing_colors() as colors:
        colors["A"] = "green"
    text = config.get_config_path().read_text(encoding="utf-8")
    assert text.startswith('[colors]  # project colors\n# Old = "red"\n"A" = "green"  # main\n')
    data = tomllib.loads(text)
    assert data["colors"] == {"A": "green", "B2": "blue", "C": "bright_green"}
    assert data["later"] == {"keep": 1}


def test_a_quoted_colors_header_gets_the_new_project():
    # Not seen as [colors], so a second table went on the end and broke the file.
    write_config('["colors"]\n"A" = "red"\n')
    config.assign_color("B", config.load_colors())
    data = tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))
    assert data == {"colors": {"A": "red", "B": "bright_green"}}


def test_a_byte_order_mark_doesnt_cost_export_path():
    config.get_config_path().write_bytes(
        '\ufeffexport_path = "/x/hours.md"\n\n[colors]\n"A" = "red"\n'.encode()
    )
    assert config.get_export_path() == Path("/x/hours.md")
    assert config.load_colors() == {"A": "red"}
    config.assign_color("B", config.load_colors())
    data = tomllib.loads(config.get_config_path().read_text(encoding="utf-8"))
    assert data["export_path"] == "/x/hours.md"


def test_a_symlinked_config_stays_a_symlink(sandbox):
    # A Stow-managed config.toml was replaced by a plain file on the first
    # new project, and the dotfiles copy stopped getting changes.
    real = sandbox / "dotfiles" / "tt" / "config.toml"
    real.parent.mkdir(parents=True)
    real.write_text('export_path = "~/x.md"\n\n[colors]\n"A" = "red"\n', encoding="utf-8")
    link = config.get_config_path()
    link.symlink_to(real)
    config.assign_color("NewProj", config.load_colors())
    assert link.is_symlink()
    data = tomllib.loads(real.read_text(encoding="utf-8"))
    assert data["export_path"] == "~/x.md"
    assert "NewProj" in data["colors"]
    assert sorted(p.name for p in real.parent.iterdir()) == ["config.toml"]


def test_rename_moves_the_color():
    config.save_colors({"Old": "red"})
    config.rename_project_color("Old", "New name", config.load_colors())
    assert config.load_colors() == {"New name": "red"}


def test_rename_into_an_existing_project_keeps_its_color():
    config.save_colors({"Old": "red", "Target": "blue"})
    config.rename_project_color("Old", "Target", config.load_colors())
    assert config.load_colors() == {"Target": "blue"}


def test_export_path_defaults_to_the_data_dir(sandbox):
    path = config.get_export_path()
    assert path == db.get_db_path().parent / "time-tracking.md"
    assert "Obsidian" not in str(path)


def test_export_path_from_config_expands_home(sandbox):
    write_config('export_path = "~/vault/Time tracking.md"\n\n[colors]\nA = "red"\n')
    assert config.get_export_path() == sandbox / "home" / "vault" / "Time tracking.md"


def test_export_path_survives_a_broken_colors_table(sandbox):
    # The salvaged colors kept loading while export_path was dropped, so
    # the export quietly went to the data dir instead.
    write_config('export_path = "~/vault/wanted.md"\n[colors]\nMy Project = "red"\n')
    assert config.get_export_path() == sandbox / "home" / "vault" / "wanted.md"
    assert config.load_colors() == {"My Project": "red"}


def test_export_path_appended_under_colors_still_counts(sandbox):
    # Older versions wrote the whole file starting at [colors], so adding
    # the line at the end, the natural edit, filed it under [colors].
    write_config('[colors]\n"Blog" = "red"\nexport_path = "~/after.md"\n')
    assert config.export_path_misplaced()
    assert config.get_export_path() == sandbox / "home" / "after.md"
    config.assign_color("New", config.load_colors())
    assert config.get_export_path() == sandbox / "home" / "after.md"


def test_a_project_called_export_path_is_just_a_project():
    write_config('[colors]\n"export_path" = "red"\n')
    assert not config.export_path_misplaced()
    assert config.get_export_path() == db.get_db_path().parent / "time-tracking.md"


def test_a_relative_export_path_is_taken_from_the_config_folder():
    write_config('export_path = "notes/hours.md"\n')
    assert config.get_export_path() == config.get_config_path().parent / "notes" / "hours.md"


def test_export_path_ignores_a_broken_value():
    write_config("export_path = 5\n")
    assert config.get_export_path() == db.get_db_path().parent / "time-tracking.md"
