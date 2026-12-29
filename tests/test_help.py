"""Help on every page, the menu by task, the color key and a page that breaks (roundup/help.py).

Invented data only: the pages run in sample mode with data/raw/ pointed at an empty folder.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import help, readiness, ui

ROOT = Path(__file__).resolve().parents[1]
RUNNER = str(ROOT / "tests" / "apps" / "page_runner.py")
# Every page has Help beside its title (the TV board, which is no page of the menu, has none).
WITH_HELP = sorted(help.HELP)


@pytest.fixture(autouse=True)
def not_deployed(monkeypatch):
    """Error details stay on in tests: the settings are shared by every test in the run."""
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)
    monkeypatch.delenv("HOSTNAME", raising=False)


def app_pages() -> set[str]:
    """Every page app.py registers, except the hidden "/home" address that only opens Home."""
    keys = set(re.findall(r'"([\w-]+)": st\.Page\(', (ROOT / "app.py").read_text(encoding="utf-8")))
    return keys - {"home-address"}


# ---------------------------------------------------------------------------
# The words
# ---------------------------------------------------------------------------
def test_help_covers_every_page():
    assert app_pages() and set(help.HELP) == app_pages() == set(ui.MORE_ORDER)


@pytest.mark.parametrize("page", sorted(help.HELP))
def test_each_page_says_what_it_answers_what_to_do_and_where_the_data_comes_from(page):
    h = help.HELP[page]
    assert h.answers and h.source
    assert 2 <= len(h.do) <= 3
    for line in (h.answers, h.source, h.question, *h.do):
        assert "(s)" not in line  # real plurals
        assert not re.search(r"\b[A-Z]{2,}_[A-Z_]+\b", line), line  # no setting names
        assert "#" not in line  # never a markdown heading
        assert not line or line.rstrip().endswith((".", "?")), line


def test_titles_that_are_questions():
    assert help.HELP["conflicts"].question == "What must be fixed, and how?"
    assert help.HELP["resources"].question == ""  # its h1 is Vehicles & rooms: Is it free? is one part of it
    assert help.HELP["staff"].question == "Who is over their hours?"


def test_the_color_key_is_icons_and_words_never_color_alone():
    out = help.color_key_html()
    words = readiness.WORDS
    for word in (words[readiness.READY], words[readiness.NEEDS], words[readiness.NO_INSTRUCTOR], "Conflict",
                 words[readiness.UNKNOWN], C.STATUSES["hold"]["label"], C.STATUSES["draft"]["label"]):
        assert word in out
    for mark in (readiness.ICONS[readiness.READY], readiness.ICONS[readiness.NEEDS],
                 readiness.ICONS[readiness.NO_INSTRUCTOR], "⚠︎", readiness.ICONS[readiness.UNKNOWN],
                 C.STATUSES["hold"]["icon"], C.STATUSES["draft"]["icon"]):
        assert mark in out
    items = help.key_items()
    assert len(items) == 7 and all(word and meaning and mark for _, mark, word, meaning in items)
    # Worst first, as the pictures rank them (Home's marks are explained here, never on the page: Wave 23).
    assert [w for _, _, w, _ in items][:5] == [words[readiness.NO_INSTRUCTOR], words[readiness.NEEDS], "Conflict",
                                               words[readiness.UNKNOWN], words[readiness.READY]]
    assert "aria-hidden='true'" in out  # the mark is decoration: the word says it


def test_dates_read_as_words():
    from datetime import date
    assert help.dates(date(2026, 12, 17), date(2026, 12, 17)) == "Dec 17"
    assert help.dates(date(2026, 12, 17), date(2026, 12, 23)) == "Dec 17 to Dec 23"


# ---------------------------------------------------------------------------
# The menu, by task
# ---------------------------------------------------------------------------
def test_the_menu_groups_are_tasks():
    assert ui.MENU_GROUPS == ("Today", "Fix", "Plan", "People")
    used = set()
    for role, sections in ui.MENUS.items():
        names = [name for name, _ in sections if name]  # Find leads a planner's menu, in no group (Wave 23)
        assert set(names) <= set(ui.MENU_GROUPS), role
        assert names == sorted(names, key=ui.MENU_GROUPS.index), role  # always in the same order
        assert names[0] == "Today" and dict(sections)["Today"][0] == "home", role
        used |= set(names)
    assert used == set(ui.MENU_GROUPS)


# What each role could reach before the menu went by task (cd4d1e2): its own pages plus More pages.
EVERY_PAGE = {"home", "calendar", "programs", "my", "my-availability", "needs", "assign", "team", "availability",
              "sales", "conflicts", "staff", "resources", "prepare", "health"}
REACHED = {"Staff member": {"home", "my", "my-availability", "calendar", "programs", "needs", "conflicts",
                            "resources", "health"},
           "Volunteer": {"home", "my", "my-availability", "programs", "health"}}


@pytest.mark.parametrize("role", [r for r in C.VIEW_ROLES if r != C.DISPLAY_ROLE])
def test_every_page_stays_in_reach(role):
    sections, more = ui.menu_for(role)
    mine = [k for _, keys in sections for k in keys]
    assert len(mine) == len(set(mine))  # no page twice
    assert set(mine) <= set(ui.MORE_ORDER)
    # Nothing a role reached before is hidden now; a planner reaches Someone's availability as a tab of Someone's
    # schedule (Wave 18: ui.PLANNER_LEAVE_OUT).
    tabs = ui.PLANNER_LEAVE_OUT if ui.role_plans(role) else set()
    assert REACHED.get(role, EVERY_PAGE) - tabs <= set(mine) | set(more)
    assert not tabs or "my" in set(mine) | set(more)


def test_short_labels_name_real_pages():
    assert set(ui.MENU_LABELS) <= set(ui.MORE_ORDER)
    assert all(len(label) < 20 for label in ui.MENU_LABELS.values())


# ---------------------------------------------------------------------------
# A page that breaks
# ---------------------------------------------------------------------------
def _broken_app():
    import streamlit as st

    from roundup import help as page_help

    class Broken:
        url_path = "staff"

        def run(self):
            st.write("Half of the page")
            raise ValueError("an invented failure")

    page_help.run_page(Broken())
    st.write("The footer still draws")


def _stopping_app():
    import streamlit as st

    from roundup import help as page_help

    class Stops:
        url_path = "staff"

        def run(self):
            st.write("Drawn before stopping")
            st.stop()

    page_help.run_page(Stops())
    st.write("Never drawn")


def _rerunning_app():
    import streamlit as st

    from roundup import help as page_help

    class Reruns:
        url_path = "staff"

        def run(self):
            if not st.session_state.get("ran_once"):
                st.session_state["ran_once"] = True
                st.rerun()
            st.write("Drawn after a rerun")

    page_help.run_page(Reruns())


def _texts(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


def test_a_broken_page_says_so_in_plain_words(monkeypatch, caplog):
    monkeypatch.setattr(ui, "PAGES", {})  # no app around it: no "Go to Home" link to draw
    caplog.set_level(logging.ERROR, logger="roundup.help")
    at = AppTest.from_function(_broken_app, default_timeout=60).run()
    page = _texts(at)
    assert help.BROKE in page
    assert "The footer still draws" in page  # the rest of the app goes on
    assert [b.label for b in at.button] == ["Try again"]
    assert len(at.exception) == 1  # details, folded away, while error details are on (here and in tests)
    assert "an invented failure" in caplog.text and "staff" in caplog.text


def test_a_broken_page_hides_its_details_when_they_are_off(monkeypatch):
    monkeypatch.setattr(ui, "PAGES", {})
    monkeypatch.setattr(help, "_details_shown", lambda: False)
    at = AppTest.from_function(_broken_app, default_timeout=60).run()
    assert help.BROKE in _texts(at)
    assert len(at.exception) == 0 and not at.expander


def test_stop_and_rerun_still_work_inside_a_page():
    at = AppTest.from_function(_stopping_app, default_timeout=60).run()
    page = _texts(at)
    assert "Drawn before stopping" in page
    assert help.BROKE not in page and "Never drawn" not in page
    assert len(at.exception) == 0
    at = AppTest.from_function(_rerunning_app, default_timeout=60).run()
    assert "Drawn after a rerun" in _texts(at) and help.BROKE not in _texts(at)
    assert len(at.exception) == 0


def test_a_deployed_copy_in_a_test_leaves_the_error_option_alone(monkeypatch):
    """The option is the whole process's: set in one test, it would hide page errors from every test after it."""
    import streamlit as st
    monkeypatch.setattr(ui, "PAGES", {})
    monkeypatch.setenv("ROUNDUP_AUTH", "azure")  # NAC's own server, with sign-in on
    before = st.get_option("client.showErrorDetails")
    try:
        at = AppTest.from_function(_broken_app, default_timeout=60).run()
        assert help.BROKE in _texts(at)
        assert len(at.exception) == 0 and not at.expander  # still no details on a deployed copy
        assert st.get_option("client.showErrorDetails") == before
    finally:
        st.set_option("client.showErrorDetails", before)


def test_a_deployed_copy_never_shows_error_details(monkeypatch):
    import streamlit as st

    from roundup.salesforce import settings as host
    calls = []
    monkeypatch.setattr(st, "get_option", lambda key: "full")  # help._in_app_test asks streamlit.config itself
    monkeypatch.setattr(st, "set_option", lambda key, value: calls.append((key, value)))
    monkeypatch.setattr(host, "on_streamlit_cloud", lambda: False)
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)
    help.quiet_errors_when_deployed()
    assert calls == []  # locally the details stay on for whoever fixes it
    monkeypatch.setattr(host, "on_streamlit_cloud", lambda: True)  # the public demo
    help.quiet_errors_when_deployed()
    monkeypatch.setattr(host, "on_streamlit_cloud", lambda: False)
    monkeypatch.setenv("ROUNDUP_AUTH", "azure")  # NAC's own server, with sign-in on
    help.quiet_errors_when_deployed()
    assert calls == [("client.showErrorDetails", "none")] * 2


# ---------------------------------------------------------------------------
# The pages this package holds: one h1, Help beside it (with the color key inside)
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def _popovers(node) -> list[str]:
    found = []
    proto = getattr(node, "proto", None)
    if proto is not None and hasattr(proto, "WhichOneof"):
        try:
            if proto.WhichOneof("type") == "popover":
                found.append(proto.popover.label)
        except (TypeError, ValueError):
            pass
    for child in getattr(node, "children", {}).values():
        found += _popovers(child)
    return found


@pytest.mark.parametrize("page", WITH_HELP)
def test_my_pages_have_help_beside_the_title(monkeypatch, sample_only, page):
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=120).run()
    assert [str(e.value)[:300] for e in at.exception] == []
    assert _popovers(at.main).count("Help") == 1
    page_text = _texts(at)
    assert "What the marks mean" in page_text and readiness.WORDS[readiness.NO_INSTRUCTOR] in page_text
    assert help.HELP[page].answers in page_text


# ---------------------------------------------------------------------------
# Review fixes: the answers under the questions, and empty lists that lead somewhere
# ---------------------------------------------------------------------------
def test_is_it_free_counts_only_double_bookings_of_what_is_shown():
    import pandas as pd

    from roundup.views import resources as page
    things = pd.DataFrame({"resource_id": ["V1", "L1"], "name": ["Van One", "Lodge Room A"],
                           "resource_type": ["vehicle", "lodge room"]})
    hits = pd.DataFrame({"rule_id": ["vehicle_double_booked", "room_double_booked", "lodge_turnover",
                                     "equipment_pool"],
                         "subject": ["Van One", "Lodge Room A", "Lodge", "Adaptive bikes"]})
    double, other = page.split_hits(hits, things, ["lodge room"])
    assert list(double["rule_id"]) == ["room_double_booked"]  # the van isn't shown
    assert list(other["rule_id"]) == ["lodge_turnover"]  # a check, never a double-booking; no bike fleets shown
    double, other = page.split_hits(hits, things, ["lodge room", "bike fleet"])
    assert list(other["rule_id"]) == ["lodge_turnover", "equipment_pool"]
    # Two holds on one room are a check (rules._two_holds): something to check, never double-booked.
    held = hits.assign(severity=["conflict", "check", "check", "check"])
    double, other = page.split_hits(held, things, ["vehicle", "lodge room"])
    assert list(double["rule_id"]) == ["vehicle_double_booked"]
    assert list(other["rule_id"]) == ["room_double_booked", "lodge_turnover"]


def test_is_it_free_leaves_out_checks_about_what_show_leaves_out():
    import pandas as pd

    from roundup import rules
    from roundup.views import resources as page
    # Every resource rule says what kind of thing it is about.
    assert set(rules.RESOURCE_RULES) <= set(page.RULE_TYPES)
    assert set(page.RULE_TYPES.values()) <= set(page._TYPE_LABELS)
    # Show = vehicles, and the only hits in range are the arena's horse limit, a lodge turnover and a bike pool:
    # none names a vehicle, room or horse ("Indoor Arena", "Lodge", "Fat tire bikes"), and none is about vehicles.
    things = pd.DataFrame({"resource_id": ["V1"], "name": ["Van One"], "resource_type": ["vehicle"]})
    hits = pd.DataFrame({"key": ["a", "b", "c"], "rule_id": ["arena_horse_limit", "lodge_turnover", "equipment_pool"],
                         "subject": ["Indoor Arena", "Lodge", "Fat tire bikes"]})
    double, other = page.split_hits(hits, things, ["vehicle"])
    assert double.empty and other.empty
    # A shared area with the arena's name changes nothing: the arena's limit is about horses.
    area = pd.concat([things, pd.DataFrame({"resource_id": ["Indoor Arena"], "name": ["Indoor Arena"],
                                            "resource_type": ["area"]})], ignore_index=True)
    assert page.split_hits(hits, area, ["area"])[1].empty
    # Horses shown: the arena's limit is one to check, and so are the pools once bike fleets are.
    assert list(page.split_hits(hits, things, ["horse"])[1]["rule_id"]) == ["arena_horse_limit"]
    assert list(page.split_hits(hits, things, ["bike fleet"])[1]["rule_id"]) == ["equipment_pool"]


def test_staff_hours_says_the_week_picked():
    from datetime import date

    from roundup.views import staff as page
    week = page.when_words(date(2026, 12, 14), date(2026, 12, 23))
    flagged = [{"short": "Ash R.", "flags": [("Over 41 hours", "is over 41 hours")]}]
    assert page.answer_words(flagged, week)[0] == "1 person needs a look in the week of Dec 14: Ash R. is over 41 hours."
    assert page.answer_words([{"short": "Ash R.", "flags": []}], page.when_words(date(2026, 12, 7),
                                                                                 date(2026, 12, 9)))[0] == \
        "Nobody needs a look this week."


def test_staff_hours_with_nobody_in_my_programs_points_to_my_programs(monkeypatch, sample_only):
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "staff")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = "Program manager"
    at.session_state[ui.MY_PROGRAMS_KEY] = ["Moab Rafting"]  # no staff on the sample's calendars
    at.run()
    assert [str(e.value)[:300] for e in at.exception] == []
    assert "Nobody on the shared calendars works in Moab Rafting" in _texts(at)
    assert "My programs" in _texts(at)
    assert not [b for b in at.button if b.label == "Clear filters"]  # it would change nothing


# ---------------------------------------------------------------------------
# Wave 22 (L5): the lesson coverage sheet's link, and the four kinds of empty
# ---------------------------------------------------------------------------
def test_ski_lessons_help_links_the_lesson_coverage_sheet_or_says_who_to_ask(monkeypatch):
    do = help.HELP["ski-instructor"].do
    assert help.COVERAGE_STEP in do
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", "")
    said = " ".join(help.linked_steps(do))
    assert "lesson coverage sheet: ask your program manager for the link." in said and "](" not in said
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", "https://example.org/coverage")
    said = " ".join(help.linked_steps(do))
    assert "[the lesson coverage sheet](https://example.org/coverage)" in said
    other = help.HELP["conflicts"].do
    assert help.linked_steps(other) == other  # every other step stays as written


@pytest.mark.parametrize("kind", [help.YET, help.DATES, help.FILTERS, help.SOURCE])
def test_each_kind_of_empty_says_what_to_do(monkeypatch, kind):
    drawn: list[str] = []
    monkeypatch.setattr(help.st, "markdown", lambda body, **kw: drawn.append(body))
    help.empty("Nothing to show.", kind=kind)
    [box] = drawn
    assert f"data-kind='{kind}'" in box and help.EMPTY_TODO[kind] in box.replace("&#x27;", "'")
    assert ("warning" in box) == (kind == help.SOURCE)  # a source Roundup couldn't read has the warning mark
    assert help.empty_words(kind, "Pick another week.") == "Pick another week."  # the page's own words win
    assert len(set(help.EMPTY_TODO.values())) == 4 and all(w.endswith(".") for w in help.EMPTY_TODO.values())
