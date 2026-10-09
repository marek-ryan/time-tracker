"""The log's "/" filter: a search over project and note."""

from tt import db
from tui_helpers import add, drive, focused_id, search_log, until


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
        await search_log(pilot, "alp")
        await until(pilot, lambda: shown(pilot.app) == ["alpha:morning work", "alphabet:soup"])

    drive((120, 40), steps)


def test_the_filter_searches_notes_and_ignores_case():
    seed()

    async def steps(pilot):
        await search_log(pilot, "REVIEW")
        await until(pilot, lambda: shown(pilot.app) == ["beta:code review"])

    drive((120, 40), steps)


def test_enter_keeps_the_filter_and_esc_clears_it():
    seed()

    async def steps(pilot):
        app = pilot.app
        log = app.query_one("LogPanel")
        await search_log(pilot, "alp")
        await pilot.press("enter")
        await until(pilot, lambda: focused_id(app) == "log-table", "Enter did not go back to the rows")
        await until(pilot, lambda: shown(app) == ["alpha:morning work", "alphabet:soup"])
        assert "/alp" in str(log.border_title)

        await pilot.press("escape")
        await until(pilot, lambda: len(shown(app)) == 4, "Esc did not clear the filter")
        assert "/alp" not in str(log.border_title)

    drive((120, 40), steps)
