"""Home for program managers and Leadership in the one design (Wave 16, home-planners): Fix first's best fit with
role, level and an hours bar, Fill this booking from Fix first, a fix settled in place, conflicts decided in Home's
pop-up, the one chip look, the Team day's Open row and fold, the week's day buttons on a phone, Whole center's total
row, the tabs become links and an unknown ?cal= said.

Invented people and bookings only, or the sample (its invented names are never written here: the sample is searched
for what a test needs). The pages run in sample mode with data/raw/ pointed at an empty folder and the clock pinned."""
from __future__ import annotations

import html
import re
from datetime import datetime
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from roundup import center, data, fixfirst, store, ui
from roundup import config as C
from roundup.views import chips, home, home_rail, manager_home, team_day

from .test_manager_boards import _order, _page_links
from .test_pages import errors, open_as
from .test_todo import LEAD, PM, TODAY

NOW = datetime(2026, 12, 16, 7, 0)


@pytest.fixture(autouse=True)
def pinned(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    yield
    store.reset_demo_store()  # the shared store every visitor uses: as the next test expects it


def _planned(role: str, programs=(), db=None) -> ui.Context:
    db = db or store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role, departments=list(programs)), TODAY, db, plans,
                      db.version())


def _text(value: str) -> str:
    words = html.unescape(re.sub(r"<[^>]+>", " ", value)).replace(ui.NBSP, " ").replace(ui.WJ, "")
    return re.sub(r"\s+", " ", words).strip()


def _md(at) -> str:
    return " ".join(str(m.value) for m in at.markdown)


def _popovers(node, out: list[str] | None = None) -> list[str]:
    """Every st.popover's label under `node`."""
    out = [] if out is None else out
    proto = getattr(node, "proto", None)
    if proto is not None and hasattr(proto, "WhichOneof"):
        try:
            if proto.WhichOneof("type") == "popover":
                out.append(proto.popover.label)
        except (ValueError, AttributeError):
            pass
    for child in getattr(node, "children", {}).values():
        _popovers(child, out)
    return out


# ---------------------------------------------------------------------------
# a. Fix first's best fit: role, level, an hours bar
# ---------------------------------------------------------------------------
def test_a_the_best_fit_names_a_role_and_a_level_and_carries_an_hours_bar(monkeypatch):
    monkeypatch.setattr(home_rail, "st", SimpleNamespace(session_state={}))
    ctx = _planned(PM, ["Recreation"])
    items = fixfirst.items(ctx, TODAY, program="Recreation", now=NOW)
    it = next(i for i in items if i.what.startswith("No instructor"))
    ev = ctx.by_id[it.event_id]
    found = home_rail._fit(ctx, ev)
    assert found is not None, "the sample's lesson with no instructor has someone free"
    person = found[2]
    sid = person["staff_id"]
    ctx.__dict__["levels"] = {sid: "Level 3"}  # a level on file (store table staff_levels)
    words = home_rail.fit_words(ctx, {k: v for k, v in person.items() if k != "role_words"}, ev)
    assert words.startswith("Best fit: ")
    role = home_rail.role_words(ctx, {k: v for k, v in person.items() if k != "role_words"}, ev)
    assert role and role in words
    staff_role = str(ctx.snap.staff.set_index("staff_id").loc[sid, "role"])
    if staff_role == "instructor":
        assert "Level 3" in words
    # An instructor with a level reads it; an intern on a lesson reads "Intern · assists".
    inst = {"staff_id": "x", "role": "instructor"}
    ctx.__dict__["levels"] = {"x": "Level 3"}
    assert home_rail.role_words(ctx, inst, ev) == "Instructor · Level 3"
    assert home_rail.role_words(ctx, {"staff_id": "y", "role": "intern"}, {"event_type": "lesson"}) == \
        "Intern · assists"
    assert home_rail.role_words(ctx, {"staff_id": "y", "role_words": "Instructor · Level 2"}, ev) == \
        "Instructor · Level 2"  # best-fit's own words, as they come
    hours, limit = home_rail.hours_of(ctx, person)
    bar = team_day.hours_html(hours, limit)
    assert "h this week" in _text(bar) and 'role="img"' in bar
    if limit:
        assert "rb-hrs-bar" in bar
    # Over the limit: a navy clock and "Over by", never red.
    over = team_day.hours_html(44, 41)
    assert "Over by 3 h" in _text(over) and "rb-hrs-over" in over
    assert "#c00" not in team_day.HOURS_CSS.lower() and "red" not in team_day.HOURS_CSS.lower()
    # The fit is kept under the plans' key: a publish (a new plans key) works it out again.
    kept = home_rail.st.session_state[home_rail.FIT]
    assert kept["stamp"][0] == (ctx.plans_key or str(ctx.version)) and it.event_id in kept
    ctx2 = _planned(PM, ["Recreation"])
    home_rail.st.session_state[home_rail.FIT] = {**kept, "stamp": ("older", "", 0)}
    home_rail._fit(ctx2, ev)
    assert home_rail.st.session_state[home_rail.FIT]["stamp"] != ("older", "", 0)


def test_a_the_best_fits_why_never_repeats_the_card():
    """why_line writes the state in lower case after the role, with '(adds hours)', and the hours of another week:
    the card already says both (its first line and its bar), so neither comes again."""
    ctx = SimpleNamespace(levels={}, snap=SimpleNamespace(staff=None))
    person = {"staff_id": "x", "role_words": "Instructor · Lead", "state": "Working that day, free then",
              "status": "Working that day, free then (adds hours)", "usual": "Usually works then", "hours_this_week": 8.8,
              "week_of": datetime(2026, 12, 28).date()}
    why = home_rail.why_words(ctx, person, 41.0)
    assert why == "usually works then", why
    assert home_rail.why_words(ctx, {**person, "week_of": None}, 41.0) == "usually works then"


# ---------------------------------------------------------------------------
# b. Other options opens Fill this booking with no way back to To do
# ---------------------------------------------------------------------------
def _open_from_fix_first():
    import streamlit as st

    from roundup import fixfirst, ui
    from roundup.views import home_rail
    from tests.test_home_align import NOW, TODAY, _planned
    ctx = _planned("Program manager", ["Recreation"])
    it = next(i for i in fixfirst.items(ctx, TODAY, program="Recreation", now=NOW)
              if i.what.startswith("No instructor"))
    if not st.session_state.get("opened"):
        st.session_state["opened"] = True
        home_rail._open_fill("home", 0, TODAY.isoformat(), it.event_id, "staff", "", "")
    st.session_state["entry"] = dict(st.session_state.get(ui.ASSIGN) or {})
    st.session_state["eid"] = it.event_id


def test_b_other_options_stores_no_way_back_to_to_do():
    at = AppTest.from_function(_open_from_fix_first, default_timeout=120).run()
    assert not at.exception, at.exception
    entry = at.session_state["entry"]
    assert entry and entry.get("back") == "" and entry.get("back") != "todo"
    assert str(entry.get("event_id") or entry.get("eid") or at.session_state["eid"]) == at.session_state["eid"]
    assert at.session_state[home_rail.OPENED]["home"]["eid"] == at.session_state["eid"]


# ---------------------------------------------------------------------------
# c. A save from Fix first settles the item in place
# ---------------------------------------------------------------------------
def _fix_first_app():
    import streamlit as st

    from roundup import fixfirst
    from roundup.views import home_rail
    from roundup import store
    from tests.test_home_align import NOW, TODAY, _planned
    if "db" not in st.session_state:
        st.session_state["db"] = store.Store.open("sample")  # one store across the runs, as a page has
    ctx = _planned("Program manager", ["Recreation"], db=st.session_state["db"])
    found = fixfirst.items(ctx, TODAY, program="Recreation", now=NOW)
    st.session_state.setdefault("saved", found[0].event_id if found else "")
    st.session_state["first"] = found[0].event_id if found else ""
    home_rail.fix_first(ctx, TODAY, found, key="home", program="Recreation")


def test_c_a_save_leaves_its_done_line_where_the_item_was_and_the_next_takes_number_one():
    at = AppTest.from_function(_fix_first_app, default_timeout=120).run()
    assert not at.exception, at.exception
    saved = at.session_state["saved"]
    [go] = [b for b in at.button if str(b.key or "").endswith("-fit-publish")][:1]
    go.click().run()
    assert not at.exception, at.exception
    order = _order(at.main)
    done = next(i for i, part in enumerate(order) if "rb_hold_ff_done_home" in part)
    first = next(i for i, part in enumerate(order) if "rb-ff-n" in part and ">1</span>" in part)
    assert done < first  # the done line in the first item's place, the next open item numbered 1 under it
    assert saved not in order[first] and at.session_state["first"] != saved
    assert "Assigned" in _text(_md(at)) or "Saved" in _text(_md(at))


# ---------------------------------------------------------------------------
# d. Only Leadership decides: Decide opens Home's Conflicts pop-up, nothing decides in the rail
# ---------------------------------------------------------------------------
def _lead_app():
    import streamlit as st

    from roundup.views import home_rail
    from tests.test_home_align import _planned
    ctx = _planned("Leadership")
    st.session_state["hits"] = [str(h["key"]) for h in home_rail.lead_hits(ctx)]
    home_rail.only_leadership(ctx, key="home")


def test_d_only_leadership_decides_in_homes_pop_up():
    at = AppTest.from_function(_lead_app, default_timeout=120).run()
    assert not at.exception, at.exception
    hits = at.session_state["hits"]
    assert hits, "the sample has a conflict only Leadership decides this week"
    labels = [b.label for b in at.button]
    assert not [x for x in labels if x in ("Approve as an exception", "Not a problem", "Approve")]
    decide = [b for b in at.button if b.label == "Decide"]
    assert len(decide) == min(len(hits), home_rail.LEAD_SHOWN)
    decide[0].click().run()
    assert not at.exception, at.exception
    opened = at.session_state[home.CONFLICTS]
    assert opened["keys"] == [hits[0]]


# ---------------------------------------------------------------------------
# e, f. The chips: the conflicts chip counts bookings on the picture; zeros quiet
# ---------------------------------------------------------------------------
ROW = {"program": "Recreation", "lessons": 6, "no_instructor": 1, "need_people": 0, "conflicts": 2,
       "staffing_unknown": 0, "ready": 3, "on_time_off": 0,
       "ids": {"no_instructor": ["a"], "need_people": [], "conflicts": ["c", "e", "z"], "staffing_unknown": [],
               "ready": ["f", "g", "h"], "lessons": list("acefgh")},
       "conflict_keys": ["k1", "k2"]}


def test_e_the_conflicts_chip_counts_the_bookings_it_leaves_on_the_picture():
    picture = {"a", "c", "e", "f", "g", "h"}  # "z" is another program's booking, not on this picture
    n = chips.count_of(ROW, "conflicts", picture)
    kept = chips.ids_for(ROW, ["conflicts"], picture)
    assert n == len(kept) == 2 and kept == frozenset({"c", "e"})
    assert chips.label("conflicts", n).replace(ui.NBSP, " ") == "\u26a0\ufe0e 2 with a conflict"
    for kind in ("no_instructor", "ready"):
        assert chips.count_of(ROW, kind, picture) == len(chips.ids_for(ROW, [kind], picture))


def _chips_app():
    import streamlit as st

    from roundup.views import chips
    from tests.test_home_align import ROW, TODAY
    st.session_state["kept"] = chips.line(None, ROW, day=TODAY, today=TODAY, key="home_chips",
                                          on_picture={"a", "c", "e", "f", "g", "h"})


def test_f_a_zero_kind_is_drawn_quiet_and_cant_be_picked():
    at = AppTest.from_function(_chips_app, default_timeout=60).run()
    assert not at.exception, at.exception
    [pills] = [p for p in at.button_group if p.key == "home_chips_pick"]
    assert [o.replace(ui.NBSP, " ") for o in pills.options] == [
        "\u2715 1 needs an instructor", "\u26a0\ufe0e 2 with a conflict", "\u2713 3 ready"]
    zeros = [m for m in at.markdown if "rb-chip-zero" in str(m.value)]
    assert zeros
    said = _text(str(zeros[0].value))
    assert "! 0 need people" in said and "? 0 staffing unknown" in said and "0 ready" not in said


# ---------------------------------------------------------------------------
# g, o. A phone: the week's day buttons after the switcher, the chips with their words, one Filters pop-over
# ---------------------------------------------------------------------------
def test_g_o_a_phone_keeps_the_chips_words_and_folds_the_filters(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    monkeypatch.setattr(ui, "use_lists", lambda: True)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    order = _order(at.main)
    switcher = next(i for i, p in enumerate(order) if f"|{manager_home.KEY}|" in p)
    week = next(i for i, p in enumerate(order) if f"|{manager_home.WEEK_KEY}0|" in p)
    chip_head = next(i for i, p in enumerate(order) if "rb-chips-head" in p)
    assert switcher < week < chip_head  # o: the day buttons right after the switcher
    assert all(f"|{manager_home.WEEK_KEY}" not in p for p in order[switcher + 1:week])
    for p in at.button_group:
        if p.key == "home_chips_pick":
            assert all(re.search(r"\d+ [a-z]", o.replace(ui.NBSP, " ")) for o in p.options), p.options
    assert chips.KEY_LINE not in _md(at)
    labels = _popovers(at.main)
    assert [x for x in labels if x == "Filters" or x.startswith("Filters (")], labels  # "Filters (N on)" once narrowed
    assert manager_home.filters_on is not None
    # The pills and the day buttons wrap: nothing scrolls sideways, so no chip or day is hidden off the edge.
    assert "overflow-x" not in chips.css("home_chips", ["no_instructor"], phone=True)
    assert "flex-wrap:wrap !important" in manager_home._week_css(2, 2, phone=True)


# ---------------------------------------------------------------------------
# h, k. Leadership's Whole center opens on its problems; its total row is the chips' counts
# ---------------------------------------------------------------------------
def _total_row(at) -> dict[str, int]:
    found = {}
    for b in at.button:
        key = str(b.key or "")
        if key.startswith("home-sbt-"):
            found[key.rsplit("-", 1)[1]] = int(re.search(r"\d+", b.label).group(0))
    return found


def test_h_k_leadership_opens_on_problems_and_the_total_row_is_the_chips(monkeypatch):
    seen, real = [], center.shared
    monkeypatch.setattr(center, "shared", lambda rows: seen.append(real(rows)) or seen[-1])
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    picked = at.session_state["home_chips_pick"]
    assert picked and set(picked) <= set(chips.PROBLEMS)
    [pills] = [p for p in at.button_group if p.key == "home_chips_pick"]
    counts = {}
    for o in pills.options:
        kind = next(k for k, m in chips.MARKS.items() if o.startswith(m))
        counts[kind] = int(re.search(r"\d+", o).group(0))
    total = _total_row(at)
    assert total, "the scoreboard ends with its Whole center row"
    for kind in ("no_instructor", "need_people", "staffing_unknown", "ready"):
        assert total.get(kind, 0) == counts.get(kind, 0), kind
    # The quiet line about a shared conflict shows only when two rows do count one (cp3a #22; center.shared).
    assert seen and (center.SHARED_NOTE in _text(_md(at))) == seen[-1]
    at.button(key="home_chips_all").click().run()
    assert errors(at) == [] and at.session_state["home_chips_pick"] == []
    # A program manager opens with nothing picked.
    pm = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(pm) == [] and not pm.session_state["home_chips_pick"]


def test_k_a_conflict_no_row_counts_gets_the_other_row():
    rows = [{"program": "Recreation", "conflict_keys": ["k1"]}]
    day_conf = [{"key": "k1", "rule_id": "r", "subject": "", "event_ids": ("a",)},
                {"key": "k9", "rule_id": "r", "subject": "", "event_ids": ("q",)}]
    other = center.other_row(rows, day_conf)
    assert other["program"] == center.OTHER and other["conflicts"] == 1 and other["ids"]["conflicts"] == ["q"]
    assert center.other_row(rows, day_conf[:1]) is None
    assert dict((k, w) for k, w, _ in center.COLUMNS)["staffing_unknown"] == "Staffing unknown"


# ---------------------------------------------------------------------------
# i, j. The Team day: a fold past ten, no scroll box; the Open row; a name opens Someone's schedule
# ---------------------------------------------------------------------------
def _team_app():
    from datetime import date as _date
    from types import SimpleNamespace as _NS

    import pandas as _pd

    from roundup import config as _C
    from roundup import planning as _planning
    from roundup import rules as _rules
    from roundup import ui as _ui
    from roundup.store import Store as _Store
    from roundup.views import team_day as _td
    from tests.conftest import ev as _ev
    from tests.conftest import events as _events
    from tests.conftest import person as _person
    from tests.conftest import staff_df as _staff_df

    day = _date(2026, 12, 9)
    ids = [f"p{i:02d}" for i in range(14)]
    staff = _staff_df(*[_person(i, name=f"Invented Person{i}") for i in ids])
    evs = _events(*[_ev(f"AR - Sample {i}", start="2026-12-09 10:00", end="2026-12-09 11:00", staff=[i],
                        event_id=f"x{i}") for i in ids])
    db = _Store.open("sample", seed=_C.ROOT / "does-not-exist.json")
    plans = _planning.Plans.from_store(db)
    snap = _NS(events=_planning.merge(evs, plans, staff), staff=staff, mode="sample", window=(None, None))
    ctx = _ui.Context(snap=snap, violations=_pd.DataFrame(columns=_rules.VIOLATION_COLUMNS), attention=_pd.DataFrame(),
                      view=_ui.View(role="Program manager", staff_id="", staff_name="", departments=[]),
                      default_day=day, store=db, plans=plans)
    _td.draw(ctx, day, program="Recreation", people=ids, volunteers=0, lessons=[], off=0)


def test_i_fourteen_people_draw_ten_rows_and_a_show_line(monkeypatch):
    monkeypatch.setattr(ui, "PAGES", {})
    at = AppTest.from_function(_team_app, default_timeout=60).run()
    assert not at.exception, at.exception
    markup = _md(at)
    assert len(re.findall(r'class="rb-who"', markup)) == 10
    assert "rb-td-scroll" not in markup
    [more] = [b for b in at.button if str(b.key or "").startswith("td_more_")]
    assert more.label == "4 more working today · Show"
    more.click().run()
    assert not at.exception
    assert len(re.findall(r'class="rb-who"', _md(at))) == 14


def test_j_the_gap_row_is_open_and_a_name_opens_someone_s_schedule(monkeypatch):
    from .test_team_day import DAY, _ctx, _html, _opens
    markup = _html(_ctx())
    first = re.search(r'<div class="rb-dp-lab rb-td-need"[^>]*>(.*?)</div>', markup).group(1)
    assert _text(first).startswith("Open")
    token = team_day.person_token("pat", DAY)
    assert [token] in _opens(markup)
    assert team_day.person_of(token) == ("pat", DAY.isoformat()) and team_day.person_of("evt-1") is None
    # The click (handed on by ui.board_clicks) opens Someone's schedule on that person and day, never Details.
    switched = []
    fake = SimpleNamespace(session_state={"_rb_dialog": {"ids": [token], "page": home.PAGE},
                                          "view_role": PM},
                           switch_page=lambda page, query_params=None: switched.append(query_params))
    monkeypatch.setattr(team_day, "st", fake)
    monkeypatch.setattr(ui, "PAGES", {"my": object()})
    assert team_day.person_clicked(home.PAGE)
    assert "_rb_dialog" not in fake.session_state
    query = switched[0]
    assert (query["person"], query["day"], query["span"]) == ("pat", DAY.isoformat(), "day")


# ---------------------------------------------------------------------------
# m, n. Under the day: links with counts, no tabs; an unknown ?cal= said once
# ---------------------------------------------------------------------------
def test_m_one_program_links_vehicles_and_team_availability_with_their_counts(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    assert not at.tabs  # no Who's working tab: the Team day shows the same people
    words = [w for w, _ in _page_links(at.main)]
    vr = [w for w in words if w.startswith("Vehicles & rooms: ")]
    ta = [w for w in words if w.startswith("Team availability: ")]
    assert vr and ta, words
    assert re.search(r"\d+ double-booked|nothing double-booked", vr[0])
    assert re.search(r"\d+ waiting for approval|nothing waiting", ta[0])
    query = dict(_page_links(at.main))[vr[0]]
    assert f"day={TODAY.isoformat()}" in query


def test_n_an_unknown_cal_is_said_once_and_the_default_shows(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat(), "cal": "xyz"}, view_depts=["Recreation"])
    assert errors(at) == []
    said = _text(_md(at))
    assert said.count("No program called") == 1 and "showing Recreation" in said
    assert at.segmented_control(key=manager_home.KEY).value == "Recreation"
    assert manager_home.close_to("equestrain", ["Equestrian", "Recreation", manager_home.WHOLE]) == "Equestrian"
    assert manager_home.close_to("zzzz", ["Equestrian", manager_home.WHOLE]) == ""


# ---------------------------------------------------------------------------
# The next 14 days: every program a row, two weeks, each day's worst count (cp3a #9)
# ---------------------------------------------------------------------------
def test_the_next_14_days_keep_every_program_a_row_in_two_weeks_each_day_its_worst_count():
    from datetime import date, timedelta

    from roundup.views import center_home
    days = [date(2026, 12, 16) + timedelta(days=i) for i in range(14)]

    def cell(d, n, conflicts=0):
        marks = [m for m in (("\u2715", n), ("\u26a0\ufe0e", conflicts)) if m[1]]
        return {"day": d, "marks": marks, "ids": ["x"] if marks else [],
                "counts": {"no_instructor": n, "need_people": 0, "conflicts": conflicts, "staffing_unknown": 0}}
    f = {"days": days, "by_day": {},
         "rows": [{"program": "Ski & Snowboard", "cells": [cell(d, 24 if i == 0 else 0, 3 if i == 0 else 0)
                                                           for i, d in enumerate(days)]},
                  {"program": "Recreation", "cells": [cell(d, 2 if i == 8 else 0) for i, d in enumerate(days)]}]}
    first, second = center_home.table_html(f, days[0], 0), center_home.table_html(f, days[0], 1)
    for t in (first, second):  # both programs are rows of both weeks: nothing folds out of the table
        assert len(re.findall(r"<th scope='col'", t)) == 8
        assert ">Ski &amp; Snowboard</th>" in t and ">Recreation</th>" in t
    # A day's cell is its worst count alone; every count is in its spoken name.
    assert "\u2715</span>\u00a024" in first and "\u26a0\ufe0e</span>\u00a03" not in first
    assert "24 need an instructor, 3 conflicts" in first
    assert "\u2715</span>\u00a02<" in second and "Dec 16" not in second.split("<tbody>")[0]
    # The blank mark is never the key line's own separator.
    assert center.NOTHING != "\u00b7" and f"{center.NOTHING} nothing needs anyone." in center_home.KEY_LINE


# ---------------------------------------------------------------------------
# L9: Home settles. Each part a click redraws is one holding box (rb_hold_), which keeps its room while it is drawn
# again (ui._theme_marker), so what's under it never jumps up and back down.
# ---------------------------------------------------------------------------
def _keyed(node, key: str):
    """The container keyed `key` (its id holds the key) under `node`, or None."""
    for child in getattr(node, "children", {}).values():
        if key in str(getattr(getattr(child, "proto", None), "id", "")):
            return child
        found = _keyed(child, key)
        if found is not None:
            return found
    return None


def test_l9_the_scoreboard_the_chips_the_day_and_the_rail_are_each_one_holding_box(monkeypatch):
    from roundup.views import center_home
    boxes = (center_home.SCOREBOARD, chips.BOX, home.DAY_BOX, home_rail.RAIL_BOX)
    assert all(key.startswith("rb_hold_") for key in boxes), boxes
    lead = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})  # Whole center
    assert errors(lead) == []
    for key in boxes:
        assert _keyed(lead.main, key) is not None, key
    pm = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])  # one program
    assert errors(pm) == []
    rail = _keyed(pm.main, home_rail.RAIL_BOX)
    assert rail is not None and _keyed(rail, "home_ff_home") is not None  # Fix first is in the rail's box
    for key in (chips.BOX, home.DAY_BOX):
        assert _keyed(pm.main, key) is not None, key
