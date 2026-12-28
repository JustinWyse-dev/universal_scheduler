"""The Calendar, Wave 22: whole words on every time-grid card (steps a container query picks, never "…"), the hours
column that stays put while a week scrolls sideways, Agenda's days summed up with their "to fix" chip, marks only where
they belong (dashed is a conflict's alone; time off and closures their own looks), a phone's places by name, and a
counted block's list with its buttons in a footer that stays on screen.

Invented data only. AppTest runs in sample mode with data/raw pointed at an empty folder."""
from __future__ import annotations

import re
from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import access, data, ui
from roundup import config as C
from roundup.access import Settings
from roundup.views import calendar_view as cv

from .test_calendar_finish import NOBODY, TUE, FakeCtx, ev
from .test_calendar_page import block_keys, by_key, errors, find_block, main_calendar, open_calendar


@pytest.fixture(autouse=True)
def plain_settings(monkeypatch, tmp_path):
    """A computer with default settings, sample data only, Utah's clock at 10 AM on the sample's Tuesday."""
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(ui, "user_agent", lambda: "")
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: TUE.to_pydatetime() + timedelta(hours=10))


def rules_for(css: str, selector: str) -> list[str]:
    """The bodies of every rule in `css` whose selector names `selector`."""
    return [body for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if selector in sel]


def plain(text: str) -> str:
    """Words as a person reads them: no-break spaces and word joiners as plain spaces."""
    return re.sub(r"[\u2060\ufeff]", "", str(text)).replace(ui.NBSP, " ").replace("\u202f", " ")


# ---------------------------------------------------------------------------
# a, b. Cards that step down whole
# ---------------------------------------------------------------------------
def test_a_a_short_week_booking_steps_down_whole_and_keeps_every_word_in_its_title():
    e = ev(hours=(9, 10))
    ctx = FakeCtx()
    card = cv._fc_event(e, ctx, False, ui.LIGHT, "Week")
    steps = [plain(s) for s in card["steps"]]
    when = rules_time = plain(cv.rules.fmt_range(e["start"], e["end"]))
    title = "Archery · Sample Recovery Center"
    # mark and word + title + people + time; mark and word + title + time; mark and word + title; mark and word.
    assert steps[0].startswith("✓ Ready") and title in steps[0] and "Sawyer T." in steps[0] and steps[0].endswith(when)
    assert steps[1] == f"✓ Ready{cv.LINE_BREAK}{title}{cv.LINE_BREAK}{when}"
    assert steps[2] == f"✓ Ready{cv.LINE_BREAK}{title}"
    assert steps[3] == "✓ Ready"
    assert steps[-1] == "✓"  # its marks alone, the floor
    # FullCalendar's own words (read out, and the "+2 more" list) are all of it, and so is the hover text.
    full = card["title"]
    assert all(w in full for w in ("✓ Ready", title, "Sawyer T.", "6 of 8 signed up", rules_time))
    peek = cv._peeks_css([e], ctx, "Week", ui.LIGHT)
    assert all(cv.css_text(w) in peek for w in ("Ready", "Sample Recovery Center", "Sawyer T."))
    # The page's CSS gives each step its words and takes them out of what FullCalendar gets.
    css = cv._steps_css([card])
    assert "steps" not in card and all(f"--rb-s{v}:" in css for v in range(len(steps)))


def test_a_a_step_never_splits_a_time_or_leaves_a_mark_alone_on_its_line():
    e = ev(hours=(9, 10))
    card = cv._fc_event(e, FakeCtx(), False, ui.LIGHT, "Week")
    kept = ui.keep_together(cv.rules.fmt_range(e["start"], e["end"]))
    assert " " not in kept  # "9:00\u00a0AM–10:00\u00a0AM": no plain space to break at
    for step in card["steps"][:-1]:
        assert step.startswith("✓" + ui.NBSP + "Ready")  # never "✓" over "Ready"
        if "AM" in step:
            assert kept in step  # the time whole, as keep_together keeps it


def test_b_one_container_query_per_room_and_no_ellipsis_on_time_grid_cards():
    cards = [cv._fc_event(ev(f"e{i}", hours=(9, 9 + i)), FakeCtx(), False, ui.LIGHT, "Week") for i in (1, 2, 3)]
    rooms = {c for card in cards for c in card["classNames"] if re.fullmatch(r"rb-s\d+-\d+-\d+", c)}
    n_steps = len(cards[0]["steps"])
    css = cv._steps_css(cards)
    queries = re.findall(r"@container \(min-width: [\d.]+rem\) and \(min-height: [\d.]+rem\) \{ ([^{]+)\{", css)
    assert rooms and len(queries) == len(rooms)  # one query per room a step fits, no more
    assert {q for q in queries for c in rooms if f".{c} " in q} and all(
        any(f".{c} " in q for q in queries) for c in rooms)
    # Each step 1..n has at least one room; the last step (--rb-s0) always shows.
    assert all(any(c.startswith(f"rb-s{v}-") for c in rooms) for v in range(1, n_steps))
    # No "…" on the time grid's card text, and nothing that would break a word.
    for view in ("Day", "Work week", "Week"):
        page = cv._spacing_css(view) + cv._css(ui.LIGHT) + css
        grid = [b for b in rules_for(page, "timegrid") if "text-overflow" in b]
        assert grid == []
        assert "break-all" not in page and "anywhere" not in page


def test_b_month_cards_keep_their_three_lines_and_no_steps():
    card = cv._fc_event(ev(), FakeCtx(), False, ui.LIGHT, "Month")
    assert "steps" not in card and "rb-cs" not in card["classNames"]


# ---------------------------------------------------------------------------
# c. The hours column stays put
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("view", ["Week", "Work week"])
def test_c_the_hours_column_stays_put_when_a_week_scrolls_sideways(view):
    css = cv.axis_css(view, ui.LIGHT)
    [label] = [b for b in rules_for(css, ".fc-timegrid-slot-label") if "translateX" in b]
    assert "var(--rb-sx" in label and "z-index" in label
    assert "keepAxis" in cv.TODAY_IN_VIEW_JS and "--rb-sx" in cv.TODAY_IN_VIEW_JS
    # The cards are clipped where the hours end, so nothing is drawn under them, and each stays where it was.
    [cols] = [b for b in rules_for(css, ".fc-timegrid-cols") if "--rb-cl" in b and "right: 0" in b]
    assert "overflow: auto" in cols and "scrollbar-width: none" in cols
    assert "__rbColsStill" in cv.TODAY_IN_VIEW_JS  # and it never scrolls on its own
    assert any("margin-left: calc(-1 * var(--rb-cl" in b for b in rules_for(css, ".fc-timegrid-cols > table"))
    assert "--rb-cl" in cv.TODAY_IN_VIEW_JS
    assert cv.axis_css("Day", ui.LIGHT) == "" and cv.axis_css("Month", ui.LIGHT) == ""


@pytest.mark.parametrize("view", ["Week", "Work week"])
def test_c_the_axis_rule_is_in_the_page_css(monkeypatch, view):
    at = open_calendar(monkeypatch, view_role="Program manager", cal_view=view)
    assert errors(at) == []
    assert "translateX(var(--rb-sx" in main_calendar(at)["custom_css"]


# ---------------------------------------------------------------------------
# d, i. Agenda's days summed up, with their "to fix" chip
# ---------------------------------------------------------------------------
def test_d_agenda_gives_each_day_with_problems_its_to_fix_chip_first():
    evs = [ev("a", **NOBODY), ev("b", hours=(13, 14))]
    chips, blocks = cv.fix_chips("Agenda", evs, FakeCtx(), False, ui.LIGHT)
    assert [c["title"] for c in chips] == ["✕ 1 to fix"] and chips[0]["first"] == 1
    assert blocks[chips[0]["id"]]["events"][0]["event_id"] == "a"
    css = cv.fix_list_css(False, False, ui.LIGHT)
    assert rules_for(css, ".rb-fix-no_instructor") and "border-width: 0 !important" in css


def test_d_agenda_draws_the_day_line_under_each_day():
    line = cv.DayLine(lessons=7, red=2)
    css = cv._day_lines_css({date(2026, 12, 15): line}, ui.LIGHT, False, False, agenda=True)
    [body] = rules_for(css, '.fc-list-day[data-date="2026-12-15"]')
    assert "content:" in body and "need an instructor" in body


def test_i_a_phone_agenda_shows_its_day_lines_and_to_fix_chips(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_calendar(monkeypatch, view_role="Program manager", rb_access=access.Settings(layout="phone"))
    assert errors(at) == [] and at.session_state["cal_view"] == "Agenda"
    cal = main_calendar(at)
    assert ".fc-list-day[data-date=" in cal["custom_css"] and "lessons" in cal["custom_css"]
    assert cal["options"]["eventOrder"].startswith("first,")
    assert any(str(e["id"]).startswith("day-") for e in cal["events"])


def test_i_with_extra_large_text_a_card_steps_down_sooner():
    card = cv._fc_event(ev(hours=(9, 10)), FakeCtx(), False, ui.LIGHT, "Week")
    room = next(c for c in card["classNames"] if c.startswith("rb-s1-"))
    width = lambda scale: float(re.search(r"min-width: ([\d.]+)rem", cv.step_rule(room, scale)[1]).group(1))  # noqa
    height = lambda scale: float(re.search(r"min-height: ([\d.]+)rem", cv.step_rule(room, scale)[1]).group(1))  # noqa
    xlarge = access.TEXT_SIZES["xlarge"][1] / 100
    assert width(xlarge) > width(1.0)
    assert height(1.5) > height(1.0)
    assert "rem)" in cv.step_rule(room, 1.5)[1] and "px)" not in cv.step_rule(room, 1.5)[1]


# ---------------------------------------------------------------------------
# e, f. Marks only where they belong
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("p", [ui.LIGHT, ui.DARK])
def test_e_dashed_is_a_conflicts_alone(p):
    css = cv._css(p)
    for sel in (".fc-event.rb-st-unknown", ".fc-event.rb-hold", ".fc-event.rb-request"):
        bodies = rules_for(css, sel)
        assert bodies and all("dashed" not in b for b in bodies), sel
    assert any("dashed" in b for b in rules_for(css, ".rb-conflict"))
    assert any("dashed" in b for b in rules_for(css, "rb-daycount-conflict"))
    assert cv.CHIP_LOOK[cv.readiness.UNKNOWN][2] == "solid"


def test_e_a_requests_mark_and_word_come_from_the_statuses():
    card = cv._fc_event(ev(status="request"), FakeCtx(), False, ui.LIGHT, "Week")
    info = C.STATUSES["request"]
    assert f"{info['icon']}{ui.NBSP}{info['label']}" in card["title"] or f"{info['icon']} {info['label']}" in card[
        "title"]


def test_f_time_off_says_time_off_and_whose_never_its_words():
    ctx = FakeCtx()
    ctx.staff_name = lambda sid: ctx.roster.names.get(sid, "")
    off = ev(event_type=cv.TIME_OFF, title="OFF - dentist", staff=["s-wren"], staff_roles=[""], cal="other")
    for view in ("Week", "Agenda", "Month"):
        card = cv._fc_event(off, ctx, False, ui.LIGHT, view)
        assert "rb-timeoff" in card["classNames"]
        assert "Time off" in card["title"] and "dentist" not in card["title"]
    assert plain(cv._fc_event(off, ctx, False, ui.LIGHT, "Week")["steps"][0]).startswith("Time off")
    assert cv.phone_line(off, ctx) == "Time off · Wren G."
    assert "dentist" not in cv.peek_text(off, ctx)
    css = cv._css(ui.LIGHT)
    [stripes] = rules_for(css, ".fc-event.rb-timeoff")
    assert "repeating-linear-gradient" in stripes and "dashed" not in stripes


def test_f_a_closure_is_hatched():
    closed = ev(event_type=cv.CLOSURE, title="CLOSED - MPR2: floor", staff=[], staff_roles=[], cal="other")
    card = cv._fc_event(closed, FakeCtx(), False, ui.LIGHT, "Week")
    assert "rb-closure" in card["classNames"]
    [hatch] = rules_for(cv._css(ui.LIGHT), ".fc-event.rb-closure")
    assert hatch.count("repeating-linear-gradient") == 2  # both ways


# ---------------------------------------------------------------------------
# g. A phone's places by name
# ---------------------------------------------------------------------------
def test_g_a_phone_line_names_rooms_and_vehicles_from_the_resources():
    ctx = FakeCtx()
    ctx.snap = SimpleNamespace(mode="sample", resources=pd.DataFrame(
        {"resource_id": ["R-HUBCR", "B05"], "name": ["Hub Conference Room", "Bus 05"], "type": ["room", "vehicle"]}))
    e = ev(rooms=["R-HUBCR"], vehicles=["B05"])
    line = cv.phone_line(e, ctx)
    assert "Hub Conference Room" in line and "Bus 05" in line
    assert "R-HUBCR" not in line and " B05" not in line


# ---------------------------------------------------------------------------
# h. A counted block's list: its buttons in a footer
# ---------------------------------------------------------------------------
def test_h_a_counted_blocks_list_keeps_its_buttons_in_a_footer(monkeypatch):
    at = open_calendar(monkeypatch, view_role="Program manager", cal_view="Week")
    assert errors(at) == []
    ids = [str(e["id"]) for e in main_calendar(at)["events"] if not str(e["id"]).startswith(("day-", "grp-"))][:3]
    assert ids
    at.session_state[cv.GROUP_KEY] = {"ids": ids, "need": [], "heading": "Sample block"}
    at.run()
    assert errors(at) == []
    [box] = list(at.get("dialog"))
    footer = keyed(box, cv.GROUP_FOOTER)
    assert footer is not None
    assert {"cal_grp_all", "cal_grp_close"} <= set(widget_keys(footer))
    assert "cal_grp_all" not in widget_keys(keyed(box, "cal_grp_need_0") or SimpleNamespace(children={}))
    by_key(at.button, "cal_grp_close").click().run()
    assert errors(at) == [] and cv.GROUP_KEY not in at.session_state


def keyed(node, key: str):
    """The container keyed `key` (its id holds the key) under `node`, or None."""
    for child in getattr(node, "children", {}).values():
        if key in str(getattr(getattr(child, "proto", None), "id", "")):
            return child
        found = keyed(child, key)
        if found is not None:
            return found
    return None


def widget_keys(node) -> list[str]:
    """The keys of every widget under `node`."""
    out = []
    for child in getattr(node, "children", {}).values():
        if getattr(child, "key", None):
            out.append(str(child.key))
        out += widget_keys(child)
    return out


def test_a_a_card_with_no_status_of_its_own_ends_on_the_head_of_its_title(monkeypatch):
    """A van trip or a room booking has no marks to fall back on: in a narrow week column its words stepped down to its
    whole title, which a word wider than the card ("Sample") was cut in (the lead's layout check, Wave 22). Its floor is
    the first part of its title, so a narrow card never cuts a word."""
    monkeypatch.setattr(cv, "_card_parts", lambda *a, **k: ("", "Bus 02 · Sample Adult Day Program pickup", []))
    steps = [plain(s) for s in cv.card_steps(ev(hours=(7, 8)), FakeCtx(), "Week")]
    assert steps[-1] == "Bus 02"
    assert steps[-2] == "Bus 02 · Sample Adult Day Program pickup"
    # With a status, the floor stays its marks alone.
    monkeypatch.setattr(cv, "_card_parts", lambda *a, **k: ("✓ Ready", "Archery · Sample Recovery Center", []))
    assert plain(cv.card_steps(ev(), FakeCtx(), "Week")[-1]) == "✓"


def test_j_a_phones_search_hint_is_short_with_larger_text(monkeypatch):
    """The Filters panel's search hint was cut at extra-large text on a phone ("Search titles, gro", measured in the
    browser): there it says "Search bookings" (Wave 22 lead). A phone at default text keeps the longer one."""
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_calendar(monkeypatch, view_role="Program manager", rb_access=access.Settings(layout="phone"))
    assert errors(at) == [] and by_key(at.text_input, "cal_q").proto.placeholder == cv.SEARCH_HINT
    monkeypatch.setattr(ui, "settings", lambda: Settings(text="xlarge", layout="phone"))
    at = open_calendar(monkeypatch, view_role="Program manager",
                       rb_access=access.Settings(text="xlarge", layout="phone"))
    assert errors(at) == [] and by_key(at.text_input, "cal_q").proto.placeholder == cv.SEARCH_HINT_SHORT
