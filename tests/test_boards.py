"""Day boards Home can draw (roundup/views/programs.py: ski_day_board and eq_day_sheet), no volunteer-spot tabs for
volunteers on Program schedules, and the program managers' privacy settings (roundup/privacy.py).

Invented data only. Page tests run the committed sample with data/raw/ pointed at an empty folder and Utah's clock
pinned to Mon Dec 7, 2026 (the sample's ski sheet covers Mon Dec 7 to Sun Dec 20, its Equestrian session sheet ends
Sun Dec 20). A board drawn for Home runs in a small script of its own (AppTest.from_function): the app's own context
(ui.context, the sidebar's "View as", the store and the plans), the board, then Details for the page it was given.
"""
from __future__ import annotations

import dataclasses
import html
import inspect
import json
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, privacy, ui
from roundup.views import programs

from .test_pages import errors, run_page

NOW = datetime(2026, 12, 7, 9, 0)  # Mon Dec 7, 2026: the first day of the sample's ski sheet
SKI_DAY = date(2026, 12, 12)       # a Saturday: lessons with no instructor, a Salesforce gap, flex and offsite
EQ_DAY = date(2026, 12, 8)         # a day on the Equestrian session sheet
PAST_SHEET = date(2026, 12, 22)    # after the session sheet's last day
PM = "Program manager"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _board_app() -> None:
    """Draws one board as Home would: ROUNDUP_TEST_BOARD ("ski" or "eq") for ROUNDUP_TEST_BOARD_DAY (the ski board
    with the page and key ROUNDUP_TEST_BOARD_PAGE and ROUNDUP_TEST_BOARD_KEY), then that page's Details."""
    import os
    from datetime import date

    from roundup import ui
    from roundup.views import programs

    ctx = ui.context()
    day = date.fromisoformat(os.environ["ROUNDUP_TEST_BOARD_DAY"])
    page = os.environ["ROUNDUP_TEST_BOARD_PAGE"]
    if os.environ["ROUNDUP_TEST_BOARD"] == "ski":
        programs.ski_day_board(ctx, day, page=page, key=os.environ["ROUNDUP_TEST_BOARD_KEY"])
    else:
        programs.eq_day_sheet(ctx, day)  # no page or key: its lessons reach whichever page calls ui.board_clicks
    ui.show_details(ctx, page)


def _board(monkeypatch, which: str, day: date, page: str = "home", key: str = "home", role: str = PM) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_BOARD", which)
    monkeypatch.setenv("ROUNDUP_TEST_BOARD_DAY", day.isoformat())
    monkeypatch.setenv("ROUNDUP_TEST_BOARD_PAGE", page)
    monkeypatch.setenv("ROUNDUP_TEST_BOARD_KEY", key)
    at = AppTest.from_function(_board_app, default_timeout=180)
    at.session_state["view_role"] = role
    at.run()
    assert errors(at) == []
    return at


def _keys(node) -> list[str]:
    """Every key under a node: its widgets' and its keyed containers'."""
    own = getattr(node, "key", None)
    return ([own] if own else []) + [k for child in getattr(node, "children", {}).values() for k in _keys(child)]


def _plain(text: str) -> str:
    return html.unescape(text).replace("\u00a0", " ").replace("\u2060", "")


def _text(at) -> str:
    return _plain(" ".join([m.value for m in at.markdown] + [c.value for c in at.caption]
                           + [b.label for b in at.button] + [i.value for i in at.info]))


def _css(at) -> str:
    return " ".join(h.proto.body for h in at.get("html"))


def _qp(at, key: str):
    value = at.query_params.get(key)
    return value[0] if isinstance(value, list) else value


def _opens(markup: str) -> list[list[str]]:
    """The event ids each open_attr button in some HTML opens (ui.board_clicks hands a click on to its page)."""
    return [json.loads(html.unescape(x))["ids"] for x in re.findall(r'data-rb-open="([^"]*)"', markup)]


# ---------------------------------------------------------------------------
# (a) The ski Day board, drawn for Home
# ---------------------------------------------------------------------------
def test_the_ski_day_board_draws_for_home_with_homes_keys_and_details(monkeypatch, sample_snapshot):
    at = _board(monkeypatch, "ski", SKI_DAY)
    text = _text(at)
    # The Short strips (the day and the day after), the flex and offsite line, then the board, in the Day tab's order.
    assert "Short · Sat Dec 12:" in text and "Short the next day · Sun Dec 13:" in text  # another day: no "today"
    assert "Flex and offsite · Sat Dec 12:" in text
    [board] = [m.value for m in at.main.markdown if "rb-halves" in m.value]
    assert "Instructor schedule" in board
    # Every key it makes carries the key given right after its "ski_" (rb_strip_ski_home_<day>): never one of
    # Program schedules' own (rb_strip_ski_<day>, ski_who_<day>).
    keys = _keys(at.main)
    day, after = SKI_DAY.isoformat(), (SKI_DAY + timedelta(days=1)).isoformat()
    assert {f"rb_strip_ski_home_{day}", f"rb_strip_ski_home_{after}", f"rb_strip_r_ski_home_{day}",
            f"rb_strip_o_ski_home_{day}_PM", f"rb_strip_r_ski_home_{after}", f"ski_home_flexline_{day}",
            f"ski_home_flex_{day}", f"ski_home_offsite_{day}", f"ski_home_who_{day}"} <= set(keys)
    assert keys and all(re.match(r"^(rb_strip_(r_|o_)?)?ski_home_", k) for k in keys), keys
    # The Day tab's own CSS ([class*="st-key-rb_strip_ski_"]) styles Home's strips too: a long count wraps.
    assert programs.SHORT_STRIP_CSS in _css(at)
    assert '[class*="st-key-rb_strip_ski_"] button p' in programs.SHORT_STRIP_CSS
    # The board's lessons (and its Salesforce counts) open Details through whichever page hands board clicks on
    # (ui.board_clicks).
    evs = sample_snapshot.events
    on_day = evs[(evs["start"].dt.date == SKI_DAY) & (evs["cal"] == "ski")]
    sheet = set(on_day.loc[on_day["source"] == "ski_schedule", "event_id"])
    opened = {i for ids in _opens(board) for i in ids}
    assert opened & sheet and opened <= set(on_day["event_id"])
    # A count opens its lessons in Home's Details, and Details opens there.
    strip = at.button(key=f"rb_strip_r_ski_home_{day}")
    n = int(re.match(r"✕ (\d+) ", strip.label).group(1))
    strip.click().run()
    assert errors(at) == []
    shown = at.session_state["_rb_dialog"]
    assert shown["page"] == "home" and shown["heading"] == "No instructor · Short · Sat Dec 12"
    assert len(shown["ids"]) == n and set(shown["ids"]) <= sheet
    assert "<h3 class='rb-h3'>No instructor · Short · Sat Dec 12</h3>" in [m.value for m in at.markdown]
    at.button(key=f"ski_home_flex_{day}").click().run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["page"] == "home"


def test_what_home_calls():
    """Home draws programs.ski_day_board(ctx, day, page=home.PAGE, key="home", home=True) and
    programs.eq_day_sheet(ctx, day, home=True), its own way in (the board alone, at the full width); the defaults are
    Program schedules' own (its page, no key: today's keys, and its tab as it is)."""
    ski = inspect.signature(programs.ski_day_board).parameters
    assert list(ski) == ["ctx", "day", "page", "key", "home", "pins"]  # pins: Needs you today's numbers (recheck)
    assert ski["page"].default == programs.PAGE == "programs" and ski["key"].default == ""
    assert ski["home"].default is False and ski["pins"].default is None
    assert ski["page"].kind is ski["key"].kind is ski["home"].kind is inspect.Parameter.KEYWORD_ONLY
    eq = inspect.signature(programs.eq_day_sheet).parameters
    assert list(eq) == ["ctx", "day", "home", "pins"] and eq["home"].default is False and eq["pins"].default is None
    assert eq["home"].kind is inspect.Parameter.KEYWORD_ONLY


def test_program_schedules_day_tab_keeps_its_own_keys_and_clicks(monkeypatch):
    at = run_page(monkeypatch, "programs", PM, {"cal": "ski", "tab": "day", "day": SKI_DAY.isoformat()})
    assert errors(at) == [] and at.session_state["prog_tab_ski"] == "Day"
    day, after = SKI_DAY.isoformat(), (SKI_DAY + timedelta(days=1)).isoformat()
    keys = set(_keys(at.main))
    assert {f"rb_strip_ski_{day}", f"rb_strip_ski_{after}", f"rb_strip_r_ski_{day}", f"rb_strip_o_ski_{day}_PM",
            f"rb_strip_r_ski_{after}", f"ski_flexline_{day}", f"ski_flex_{day}", f"ski_offsite_{day}",
            f"ski_who_{day}"} <= keys
    assert not [k for k in keys if "home" in k]
    assert programs.SHORT_STRIP_CSS in _css(at)
    at.button(key=f"rb_strip_r_ski_{day}").click().run()
    assert errors(at) == []
    shown = at.session_state["_rb_dialog"]
    assert shown["page"] == "programs" and shown["heading"] == "No instructor · Short · Sat Dec 12"


# ---------------------------------------------------------------------------
# (b) The Equestrian Day sheet, drawn for Home
# ---------------------------------------------------------------------------
def test_the_equestrian_day_sheet_draws_for_home(monkeypatch, sample_snapshot):
    at = _board(monkeypatch, "eq", EQ_DAY)
    [board] = [m.value for m in at.main.markdown if 'aria-label="Day sheet, Tuesday, December 8"' in m.value]
    assert re.findall(r"<th scope='col'>([^<]*)</th>", board) == ["Time", "Lesson", "Instructor", "Horses",
                                                                    "Volunteers", "GoMeddo"]
    # Each lesson is a button that opens it in Details through whichever page hands board clicks on.
    lessons = sample_snapshot.events
    lessons = set(lessons.loc[(lessons["source"] == "equestrian_schedule") & (lessons["start"].dt.date == EQ_DAY),
                              "event_id"])
    opened = [ids for ids in _opens(board)]
    assert opened and all(len(ids) == 1 and ids[0] in lessons for ids in opened)
    assert "Click a lesson to open it. Riders show as initials; volunteers are counted, never named." in _text(at)
    assert "No sheet yet for this day." not in _text(at)


def test_a_day_past_the_session_sheet_says_there_is_no_sheet_yet(monkeypatch):
    at = _board(monkeypatch, "eq", PAST_SHEET)
    assert [i.value for i in at.main.info] == ["No sheet yet for this day."]
    assert not [m for m in at.main.markdown if "Day sheet," in m.value]


def test_with_no_session_sheet_the_day_sheet_says_so_in_one_line(monkeypatch, sample_snapshot):
    said = []
    for name in ("markdown", "caption", "info"):
        monkeypatch.setattr(programs.st, name, lambda body="", *a, **k: said.append(str(body)))
    for rows in (pd.DataFrame(), None):
        snap = dataclasses.replace(sample_snapshot, eq_rows=rows)
        ctx = ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(role=PM), EQ_DAY)
        said.clear()
        programs.eq_day_sheet(ctx, EQ_DAY)
        assert said == ["The Equestrian session sheet isn't imported yet."]  # no command: Home shows it too


# ---------------------------------------------------------------------------
# (c) Volunteers get no volunteer-spot tabs on Program schedules; staff members keep both
# ---------------------------------------------------------------------------
def _tabs(at) -> list[str]:
    return [t.label for t in at.tabs]


def test_a_volunteer_gets_no_volunteer_spot_tabs(monkeypatch):
    at = run_page(monkeypatch, "programs", "Volunteer", {"cal": "equestrian", "day": "2026-12-15"})
    assert errors(at) == []
    assert _tabs(at) == ["Day sheet", "Week", "Horses"]
    assert "Lessons that still need volunteers" not in _text(at)
    at = run_page(monkeypatch, "programs", "Volunteer", {"cal": "ski", "day": "2026-12-15"})
    assert errors(at) == []
    assert _tabs(at) == ["Day", "Week", "Season", "CE trainings"]
    assert "Front of house this week" not in _text(at)


@pytest.mark.parametrize("cal, tab, first", [("ski", "volunteer-shifts", "Day"), ("ski", "front-of-house", "Day"),
                                             ("ski", "back-of-house", "Day"),
                                             ("equestrian", "volunteer-spots", "Day sheet")])
def test_an_address_naming_a_spot_tab_opens_a_volunteer_on_the_first_tab(monkeypatch, cal, tab, first):
    at = run_page(monkeypatch, "programs", "Volunteer", {"cal": cal, "tab": tab, "day": "2026-12-15"})
    assert errors(at) == []
    assert at.session_state[f"prog_tab_{cal}"] == first and _qp(at, "tab") is None
    assert "Front of house this week" not in _text(at) and "Lessons that still need volunteers" not in _text(at)


def test_a_staff_member_keeps_both_volunteer_spot_tabs(monkeypatch):
    at = run_page(monkeypatch, "programs", "Staff member", {"cal": "ski", "tab": "volunteer-shifts",
                                                            "day": "2026-12-15"})
    assert errors(at) == []
    assert "Volunteer shifts" in _tabs(at) and at.session_state["prog_tab_ski"] == "Volunteer shifts"
    at = run_page(monkeypatch, "programs", "Staff member", {"cal": "equestrian", "tab": "volunteer-spots",
                                                            "day": "2026-12-15"})
    assert errors(at) == []
    assert "Volunteer spots" in _tabs(at) and at.session_state["prog_tab_equestrian"] == "Volunteer spots"


@pytest.mark.parametrize("role, hidden", [("Volunteer", True), ("Staff member", False), (PM, False),
                                          ("Leadership", False), ("Volunteer team", False)])
def test_only_a_volunteer_loses_the_volunteer_spot_tabs(role, hidden):
    ctx = SimpleNamespace(view=ui.View(role=role))
    for labels in (["Day sheet", "Week", "Horses", "Volunteer spots"], ["Day", "Week", "Volunteer shifts"]):
        assert (labels[-1] not in programs._role_tabs(ctx, labels)) is hidden
    assert set(programs._VOLUNTEER_HIDDEN) == {"Volunteer spots", "Volunteer shifts"}


def _types(node) -> list[str]:
    """Every element and block type under a node (a popover is a block of type "popover")."""
    own = getattr(node, "type", None)
    return ([own] if own else []) + [t for child in getattr(node, "children", {}).values() for t in _types(child)]


def test_a_volunteer_sees_the_ski_strips_count_of_volunteer_spots_short_never_the_list(monkeypatch):
    """Owner answer 1 (w12-privacy): the Short strip shows a volunteer how many front- and back-of-house spots are
    short, as a status, never the list of spots, which the volunteer team decides to offer. Staff keep the list."""
    at = _board(monkeypatch, "ski", SKI_DAY, page="programs", key="", role="Volunteer")
    said = [m.value for m in at.main.markdown]
    assert "<span class='rb-st rb-st-needs'>! 3 volunteer spots short</span>" in said  # Sat Dec 12
    assert "<span class='rb-st rb-st-needs'>! 1 volunteer spot short</span>" in said   # the day after
    assert "popover" not in _types(at.main)
    assert not re.search(r"(Front|Back) of house: .*\(.*\), \d+ short", _text(at))
    assert "✓ Nothing short" not in _text(at)
    staff = _board(monkeypatch, "ski", SKI_DAY, page="programs", key="", role="Staff member")
    assert "popover" in _types(staff.main)
    assert not [m for m in staff.main.markdown if "volunteer spots short</span>" in m.value]


# ---------------------------------------------------------------------------
# (d) The privacy settings
# ---------------------------------------------------------------------------
def _plans(rows: list[dict] | pd.DataFrame | None):
    frame = rows if rows is None or isinstance(rows, pd.DataFrame) else pd.DataFrame(rows, columns=privacy.COLUMNS)
    return SimpleNamespace(privacy_settings=frame)


def _row(setting: str, value: int, at: str, status: str = "active", department: str = "Recreation") -> dict:
    return {"department": department, "setting": setting, "value": value, "changed_by_role": PM, "status": status,
            "created_at": at}


def test_both_settings_are_on_by_default():
    assert privacy.DEFAULTS == {"coworkers": True, "shift_partners": True}
    assert privacy.SETTINGS == {"coworkers": "Staff see who else is working in the program today",
                                "shift_partners": "Staff see who is on their bookings with them"}
    # What they reach, shown under them where they're changed.
    assert privacy.REACH == ("These name people in what Home shows a staff member: who else is working today, and "
                             "who is with them now and next. Booking cards, Program schedules and the Calendar still "
                             "say who teaches each booking.")
    assert privacy.COLUMNS == ["department", "setting", "value", "changed_by_role", "status", "created_at"]


@pytest.mark.parametrize("plans", [None, SimpleNamespace(), _plans(None), _plans(pd.DataFrame()),
                                   _plans(pd.DataFrame(columns=privacy.COLUMNS)),
                                   _plans(pd.DataFrame({"department": ["Recreation"], "setting": ["coworkers"]})),
                                   _plans([_row("coworkers", "not a value", "2026-12-20T09:00:00")])])
def test_anything_missing_or_unreadable_is_the_default(plans):
    assert privacy.settings_of(plans, "Recreation") == privacy.DEFAULTS
    assert privacy.settings_of(plans, "Recreation") is not privacy.DEFAULTS  # a copy: nobody changes the defaults
    assert privacy.shows(plans, "Recreation", "coworkers") is True


def test_the_newest_active_row_wins():
    rows = [_row("coworkers", 1, "2026-12-20T09:00:00"),             # older
            _row("coworkers", 0, "2026-12-21T09:00:00"),             # the newest active: off
            _row("coworkers", 1, "2026-12-22T09:00:00", "replaced"),  # newer, but replaced
            _row("shift_partners", 0, "2026-12-21T09:00:00", department="Equestrian")]
    for order in (rows, rows[::-1]):
        plans = _plans(order)
        assert privacy.settings_of(plans, "Recreation") == {"coworkers": False, "shift_partners": True}
        assert privacy.settings_of(plans, "Equestrian") == {"coworkers": True, "shift_partners": False}
        assert privacy.shows(plans, "Recreation", "coworkers") is False
        assert privacy.shows(plans, "Ski & Snowboard", "coworkers") is True  # a program with no row: the default
    # Saved in the same second: the one the store wrote last (its id) wins.
    same = pd.DataFrame([_row("coworkers", 0, "2026-12-21T09:00:00"), _row("coworkers", 1, "2026-12-21T09:00:00")],
                        columns=privacy.COLUMNS).assign(id=[7, 3])
    assert privacy.shows(_plans(same), "Recreation", "coworkers") is False
    with pytest.raises(ValueError):
        privacy.shows(_plans(rows), "Recreation", "hours")


def test_who_may_change_a_programs_settings():
    assert privacy.may_change("Leadership", "Recreation")
    assert privacy.may_change("Leadership", "Equestrian", mine=["Recreation"])
    assert privacy.may_change(PM, "Recreation", mine=["Recreation", "Equestrian"])
    assert not privacy.may_change(PM, "Ski & Snowboard", mine=["Recreation"])
    assert privacy.may_change(PM, "Ski & Snowboard")  # none picked: every program
    assert privacy.may_change(PM, "Ski & Snowboard", mine=[])
    for role in ("Staff member", "Volunteer", "Volunteer team", "Lodge & operations", "Group reservations"):
        assert not privacy.may_change(role, "Recreation"), role
    assert not privacy.may_change("Leadership", "")  # no program, nothing to change


def test_the_privacy_module_is_pure():
    import ast
    tree = ast.parse((C.ROOT / "roundup" / "privacy.py").read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {"." * n.level + (n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported == {"__future__", "pandas"}  # no Streamlit, no store, nothing of Roundup's own
