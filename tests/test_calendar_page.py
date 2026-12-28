"""The Calendar page driven headless through Streamlit's AppTest, in sample mode only: the chips and Show all,
the time controls kept across views, the "to fix" chips in the time grid, the side panel's note and a
phone's view menu.

data/raw/ is pointed at an empty folder first, so these tests can never read real data even on a computer
that has a snapshot. The sample's own clock is pinned (10 AM on the sample's day)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from roundup import access, people, ui
from roundup import config as C
from roundup.views import calendar_view as cv

RUNNER = str(Path(__file__).resolve().parent / "apps" / "page_runner.py")


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def open_calendar(monkeypatch, **state) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "calendar")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    for key, value in state.items():
        at.session_state[key] = value
    return at.run()


def errors(at: AppTest) -> list[str]:
    from .test_pages import errors as page_errors  # "This page couldn't load" counts too
    return page_errors(at)


def by_key(widgets, key: str):
    return next((w for w in widgets if getattr(w, "key", None) == key), None)


def main_calendar(at: AppTest) -> dict:
    """What the page hands the main calendar: its events and options (the small month has a toolbar)."""
    for element in at.get("component_instance"):
        try:
            args = json.loads(element.proto.json_args or "{}")
        except (AttributeError, ValueError):
            continue
        if isinstance(args.get("options"), dict) and args["options"].get("headerToolbar") is False:
            return args
    return {}


def block_keys(node, out: list[str] | None = None) -> list[str]:
    """The keys of every block inside `node`, in the order they are drawn."""
    out = [] if out is None else out
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        if hasattr(child, "children"):
            out.append(str(getattr(child, "key", "") or ""))
            block_keys(child, out)
    return out


def find_block(node, key: str):
    """The block keyed `key` anywhere inside `node`, or None."""
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        if str(getattr(child, "key", "") or "") == key:
            return child
        found = find_block(child, key) if hasattr(child, "children") else None
        if found is not None:
            return found
    return None


def chips_shown(at: AppTest) -> list[str]:
    """The chips above the calendar, as their keys (cv.CHIPS), in the order they show."""
    pills = by_key(at.button_group, cv.LEGEND_KEY)
    labels = list(pills.options) if pills is not None else []
    marks = {k: (f"{cv.MARKS[k]} ", f"{cv.MARKS[k]}\u00a0") for k in cv.CHIPS}  # Home's chips keep the mark on
    return [k for k in cv.CHIPS if any(str(label).startswith(marks[k]) for label in labels)]


def popovers(node, out: list | None = None) -> list:
    """Every st.popover block inside `node` (AppTest has no accessor for them), in the order they are drawn."""
    out = [] if out is None else out
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        if getattr(child, "type", "") == "popover":
            out.append(child)
        if hasattr(child, "children"):
            popovers(child, out)
    return out


def test_picking_a_chip_shows_only_its_cards_and_show_all_brings_them_back(monkeypatch):
    at = open_calendar(monkeypatch, view_role="Program manager")  # Leadership's Week opens with chips picked
    assert errors(at) == [] and at.session_state["cal_view"] == "Week"
    every = [e["id"] for e in main_calendar(at)["events"]]
    shown = chips_shown(at)
    assert shown, "the sample's week has something to count"
    by_key(at.button_group, cv.LEGEND_KEY).set_value([shown[0]]).run()
    assert errors(at) == [] and at.session_state[cv.PICKED_KEY] == [shown[0]]
    picked = [e["id"] for e in main_calendar(at)["events"]]
    assert 0 < len(picked) < len(every)
    # A list emptied by the chips says so, not that the calendars are switched off.
    assert main_calendar(at)["options"]["noEventsContent"] == cv.NOTHING_PICKED
    by_key(at.button, "cal_show_all").click().run()
    assert errors(at) == [] and at.session_state[cv.PICKED_KEY] == []
    assert [e["id"] for e in main_calendar(at)["events"]] == every
    assert main_calendar(at)["options"]["noEventsContent"] == cv.NOTHING_ON
    assert by_key(at.button, "cal_show_all") is None  # nothing picked: nothing to undo


def test_the_time_controls_outlive_a_trip_to_month(monkeypatch):
    at = open_calendar(monkeypatch)
    by_key(at.button_group, "cal_scale").set_value("15 minutes").run()
    by_key(at.toggle, "cal_all_hours").set_value(True).run()
    by_key(at.button_group, "cal_view_w").set_value("Month").run()
    assert errors(at) == [] and by_key(at.button_group, "cal_scale") is None  # Month has no hours
    by_key(at.button_group, "cal_view_w").set_value("Week").run()
    assert errors(at) == []
    assert by_key(at.button_group, "cal_scale").value == "15 minutes" and by_key(at.toggle, "cal_all_hours").value
    opts = main_calendar(at)["options"]
    assert (opts["slotDuration"], opts["slotMinTime"], opts["slotMaxTime"]) == ("00:15:00", "00:00:00", "24:00:00")


def test_a_scale_kept_under_an_older_name_falls_back_to_the_default(monkeypatch):
    # "30 min" was a choice before the scale was written in full words; a session that kept it still opens.
    at = open_calendar(monkeypatch, _cal_scale="30 min")
    assert errors(at) == [] and by_key(at.button_group, "cal_scale").value == cv.SCALE == "30 minutes"
    assert main_calendar(at)["options"]["slotDuration"] == "00:30:00"


def test_the_time_grid_gives_each_day_with_problems_a_chip_that_lists_them(monkeypatch):
    at = open_calendar(monkeypatch)
    fix = [e for e in main_calendar(at)["events"] if str(e["id"]).startswith("day-")]
    assert fix and all(e["allDay"] and e["title"].endswith(" to fix") for e in fix)
    assert all(e["rank"] < 0 for e in fix)  # first in the day's all-day row, under the line that counts them
    by_key(at.button_group, "cal_view_w").set_value("Agenda").run()
    # Agenda too (Wave 22): each day's "N to fix" row, first in its day.
    assert errors(at) == [] and any(str(e["id"]).startswith("day-") for e in main_calendar(at)["events"])


def test_the_side_panel_says_what_the_small_months_underline_means(monkeypatch):
    at = open_calendar(monkeypatch, cal_side=True)
    assert errors(at) == []
    assert any(cv.MINI_NOTE in c.value for c in at.caption)


@pytest.mark.parametrize("role", ["Program manager", "Leadership"])
def test_the_calendar_starts_high_with_download_at_the_end_of_the_chips_row(monkeypatch, role):
    """The owner (Dec 21, 2026): the headers above the calendar took almost half the screen. The toolbar is Today,
    back, forward, the title with Help and the view (one row at 1366 px with the menu open); Download ends the chips'
    row, which is drawn even with no chips so Download always has its place; and there is no attention strip, since
    the chips and each day's "N to fix" chip count the same problems for the dates on screen."""
    at = open_calendar(monkeypatch, view_role=role)
    assert errors(at) == []
    assert "rb_strip_box" not in block_keys(at.main)
    toolbar, legend = find_block(at.main, "cal_toolbar"), find_block(at.main, "cal_legend")
    assert toolbar is not None and legend is not None
    assert "cal_download" not in block_keys(toolbar)
    keys = block_keys(legend)
    assert chips_shown(at) and keys.index("cal_chips_box") < keys.index("cal_download")
    if by_key(at.button, "cal_show_all") is not None:  # Leadership's Week opened on what needs attention
        by_key(at.button, "cal_show_all").click().run()
    # Long after the sample's dates nothing is on screen, so there are no chips: Download keeps its place.
    at.query_params["day"] = "2030-03-04"
    at.run()
    assert errors(at) == [] and chips_shown(at) == []
    legend = find_block(at.main, "cal_legend")
    assert legend is not None and "cal_download" in block_keys(legend) and "cal_chips_box" not in block_keys(legend)


def test_a_phone_keeps_download_at_the_end_of_the_filters_panel(monkeypatch):
    """On a phone one "Filters" button in the toolbar opens the view, search, calendars and filters over the page (so
    the first booking is on the first screen, not under a folded panel), with Download at its end."""
    at = open_calendar(monkeypatch, rb_access=access.Settings(layout="phone"))
    assert errors(at) == []
    assert "cal_download" not in block_keys(find_block(at.main, "cal_legend"))
    assert not [e for e in at.main.expander if str(e.label).startswith("Search, calendars and filters")]
    [panel] = [b for b in popovers(find_block(at.main, "cal_toolbar"))
               if str(b.proto.popover.label).startswith(cv.FILTERS)]
    last = panel.children[max(panel.children)]
    assert "cal_download" in block_keys(panel) and str(getattr(last, "key", "")) == "cal_download"
    assert by_key(at.selectbox, "cal_view_menu") is not None and by_key(at.text_input, "cal_q") is not None
    # The view's drop-down stays in the toolbar, beside Today and the arrows (a person, and the layout check, find it
    # without opening Filters first); the panel holds search, calendars, filters and Download.
    assert by_key(find_block(at.main, "cal_toolbar").get("selectbox"), "cal_view_menu") is not None
    assert by_key(panel.get("selectbox"), "cal_view_menu") is None


def test_a_phone_picks_its_view_from_a_menu(monkeypatch):
    at = open_calendar(monkeypatch, rb_access=access.Settings(layout="phone"))
    assert errors(at) == [] and at.session_state["cal_view"] == "Agenda"  # a list on a phone
    menu = by_key(at.selectbox, "cal_view_menu")
    assert menu is not None and "Work week" not in menu.options
    assert by_key(at.button_group, "cal_view_w") is None  # no row of five views on a phone
    menu.set_value("Week").run()
    assert errors(at) == [] and at.session_state["cal_view"] == "Week"
    assert main_calendar(at)["options"]["initialView"] == "timeGridWeek"


@pytest.mark.parametrize("role", [r for r in C.VIEW_ROLES if r != C.DISPLAY_ROLE])
def test_the_staff_filter_never_lists_a_volunteer(monkeypatch, role):
    """More filters' Staff choices are staff only: a list of names isn't one of the places a volunteer may be named
    (Day and Agenda, a Week card's hover text, Details), and with real data and names off nowhere at all. Before,
    it listed every volunteer on the week's bookings by full name, for Leadership and the volunteer team."""
    from roundup import data
    staff = data.load_snapshot("sample").staff
    vols = staff[staff["role"] == "volunteer"]
    names = set(vols["name"]) | {people.short_name(n) for n in vols["name"]}
    at = open_calendar(monkeypatch, view_role=role)
    assert errors(at) == []
    pick = by_key(at.multiselect, "cal_staff")
    if pick is None:
        assert "calendar" in ui.MENU_HIDE.get(role, set()), role  # only where the page is closed to the role
        return
    shown = [str(o) for o in pick.options]
    assert shown, role  # the week's bookings have staff on them
    assert not set(shown) & names, sorted(set(shown) & names)
