"""The log's "/" filter: a search over project and note."""

from tt import db
from tt.tui.panels.log import _SEARCH_DELAY
from tui_helpers import add, drive, type_text


def seed() -> None:
    add("alpha", -1, "09:00", "10:00", "morning work")
    add("beta", -1, "11:00", "12:00", "code review")
    add("gamma", -1, "13:00", "14:00", None)
    add("alphabet", -2, "09:00", "10:00", "soup")


def shown(app) -> list[str]:
    """project:note for every row the log lists."""
    ids = [sid for sid in app.query_one("LogPanel")._session_ids if sid is not None]
    return sorted(f"{s['project']}:{s['note'] or ''}" for s in map(db.get_session_by_id, ids))


def test_part_of_a_project_name_is_enough():
    seed()

    async def steps(pilot):
        await pilot.press("4", "slash")
        await type_text(pilot, "alp")
        await pilot.pause(_SEARCH_DELAY * 2)
        assert shown(pilot.app) == ["alpha:morning work", "alphabet:soup"]

    drive((120, 40), steps)


def test_the_filter_searches_notes_and_ignores_case():
    seed()

    async def steps(pilot):
        await pilot.press("4", "slash")
        await type_text(pilot, "REVIEW")
        await pilot.pause(_SEARCH_DELAY * 2)
        assert shown(pilot.app) == ["beta:code review"]

    drive((120, 40), steps)


def test_enter_keeps_the_filter_and_esc_clears_it():
    seed()

    async def steps(pilot):
        app = pilot.app
        await pilot.press("4", "slash")
        await type_text(pilot, "alp")
        await pilot.press("enter")
        await pilot.pause()
        assert app.focused.id == "log-table"
        assert shown(app) == ["alpha:morning work", "alphabet:soup"]
        assert "/alp" in str(app.query_one("LogPanel").border_title)

        await pilot.press("escape")
        await pilot.pause()
        assert len(shown(app)) == 4
        assert "/alp" not in str(app.query_one("LogPanel").border_title)

    drive((120, 40), steps)
