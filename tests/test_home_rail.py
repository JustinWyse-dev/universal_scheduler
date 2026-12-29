"""Needs you today beside a program manager's and Leadership's day (views/home_rail.py, Wave 23) and the order of
their Home (views/manager_home.py): the day's needs with the best fit approved in place, Leadership's decisions due
among them, the Waiting row with one Review, and the parts top to bottom on a computer and on a phone.

The sample's invented people and bookings only (searched for, never named here); the clock pinned to 7 AM on
Wed Dec 16, 2026, before the day's first lesson."""
from __future__ import annotations

import html
import re
from datetime import datetime

import pytest

from roundup import avail, data, fixfirst, store, ui
from roundup import config as C
from roundup.views import home, home_rail, manager_home

from .test_manager_boards import _at, _order
from .test_pages import errors, h1s, open_as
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


def _text(value: str) -> str:
    words = html.unescape(re.sub(r"<[^>]+>", " ", value)).replace(ui.NBSP, " ").replace(ui.WJ, "")
    return re.sub(r"\s+", " ", words).strip()


def _rail(at) -> str:
    return _text(" ".join(str(m.value) for m in at.markdown
                          if "rb-ff" in str(m.value) or "rb-rail-head" in str(m.value)))


def _needs_at(order: list[str]) -> int:
    """Where Needs you today's own heading is drawn (Help's words name it too, inside the title row's pop-over)."""
    return next(i for i, part in enumerate(order) if "rb-rail-head" in part and "Needs you today" in part)


def _heads(at) -> list[str]:
    """The words of every column heading (rb-rail-head) on the page, in order, without their icons."""
    out = []
    for m in at.markdown:
        for head in re.findall(r"<div class='rb-rail-head[^']*'>(.*?)</div>", str(m.value), flags=re.S):
            out.append(_text(re.sub(r"<span class=\"rb-ms[^\"]*\"[^>]*>[^<]*</span>", "", head)))
    return out


def _planned(role: str, programs=()) -> ui.Context:
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role, departments=list(programs)), TODAY, db, plans,
                      db.version())


# ---------------------------------------------------------------------------
# Fix first
# ---------------------------------------------------------------------------
def test_fix_first_numbers_the_days_problems_and_approves_the_best_fit_in_place(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    [first] = [str(m.value) for m in at.markdown if "rb-ff-n" in str(m.value) and ">1</span>" in str(m.value)]
    assert "rb-st-no_instructor" in first and "✕" in first and "No instructor." in _text(first)
    assert "data-rb-open" in first  # the booking opens Details
    rail = _rail(at)
    assert "Needs you today (" in rail and "Best fit: " in rail
    [go] = [b for b in at.button if str(b.key or "").endswith("-fit-publish")]
    assert go.label == "Assign and publish"
    eid = re.search(r"&quot;ids&quot;: \[&quot;([^&]+)&quot;", first) or re.search(r'"ids": \["([^"]+)"', first)
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    go.click().run()
    assert errors(at) == []
    rows = db.rows("assignments")
    assert len(rows) == before + 1
    row = rows.iloc[-1]
    assert (row["kind"], row["status"]) == ("staff", store.PUBLISHED)
    if eid:
        assert row["event_id"] == html.unescape(eid.group(1))
    # Said in place, at the top of Fix first; the lesson has its instructor now, so it left the list.
    rail = _rail(at)
    assert "Assigned" in _text(" ".join(str(m.value) for m in at.markdown)) and "No instructor." not in rail


def test_a_role_without_the_assignments_right_gets_no_assign_buttons(monkeypatch):
    """The best fit and its buttons are for the roles that assign; the list itself is the same."""
    from streamlit.testing.v1 import AppTest

    def draw():
        import dataclasses

        import streamlit as st

        from roundup import fixfirst, ui
        from roundup.views import home_rail
        from tests.test_home_rail import NOW, TODAY, _planned
        ctx = _planned("Program manager", ["Recreation"])
        found = fixfirst.items(ctx, TODAY, program="Recreation", now=NOW)
        ctx = dataclasses.replace(ctx, view=ui.View(role=st.session_state["as"]))
        home_rail.fix_first(ctx, TODAY, found, key="home", program="Recreation")
        st.session_state["n"] = len(found)

    for role, buttons in (("Program manager", True), ("Volunteer team", False)):
        at = AppTest.from_function(draw, default_timeout=120)
        at.session_state["as"] = role
        at.run()
        assert not at.exception, at.exception
        assert at.session_state["n"] >= 1
        fit = [b for b in at.button if str(b.key or "").endswith(("-fit-publish", "-fit-add", "-other"))]
        assert bool(fit) is buttons, role


def test_nothing_needs_you_says_so_and_nothing_about_tomorrow():
    assert home_rail.nothing_words(TODAY, TODAY) == "Nothing needs you today."
    assert home_rail.nothing_words(TODAY.replace(day=23), TODAY) == "Nothing needs you on Wed Dec 23."
    assert home_rail.heading(2, TODAY.replace(day=23), TODAY) == "Needs you on Wed Dec 23 (2)"
    for gone in ("_tomorrow", "tomorrow_words", "_all_conflicts", "_approval_rows", "_also", "ALSO_LINKS",
                 "APPROVE_SHOWN", "only_leadership", "to_approve", "lead_items"):
        assert not hasattr(home_rail, gone), gone


# ---------------------------------------------------------------------------
# The Waiting row and Leadership's decisions
# ---------------------------------------------------------------------------
def test_the_waiting_row_counts_what_waits_and_review_opens_team_availability(monkeypatch):
    switched = []
    monkeypatch.setattr(home.st, "switch_page", lambda page, query_params=None: switched.append(query_params))
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    found = home_rail.waiting_found(_planned(LEAD))
    assert found and set(found) - {"drafts"}  # the sample has time off and availability waiting
    [line] = [str(m.value) for m in at.markdown if "rb-ff-wait" in str(m.value) and "<p" in str(m.value)]
    said = _text(re.sub(r"<span class=\"rb-ms[^\"]*\"[^>]*>[^<]*</span>", "", line))
    assert said.startswith(home_rail.WAITING_HEAD) and home_rail.waiting_short(found) in said
    assert "To approve" not in _rail(at)  # no inbox of cards on Home: Team availability's To approve decides
    # The kinds line keeps each count with its words: never "· 1" at a line's end and its words under it.
    counts = re.findall(r"\b\d+(.)\S", re.sub(r"<[^>]+>", "", line.split("</span>", 2)[-1]))
    assert counts and set(counts) == {ui.NBSP}, line
    # The Waiting row is the column's last row of Needs you today, never counted in its number.
    order = _order(at.main)
    assert _at(order, "|home_wait_home|") > max(i for i, p in enumerate(order) if p.split("|")[1].startswith(
        ("rb_ff_item_", "rb_lead_", "rb_ff_more_")) or "rb-ok" in p)
    at.button(key="home_appr_review").click().run()
    assert switched == [{"tab": "approve"}]


def test_only_drafts_waiting_review_opens_assignments_drafts(monkeypatch):
    switched = []
    monkeypatch.setattr(ui, "PAGES", {"assign": "assign-page"})
    from types import SimpleNamespace
    monkeypatch.setattr(home_rail, "st", SimpleNamespace(
        session_state={}, switch_page=lambda page, query_params=None: switched.append((page, query_params))))
    home_rail._review(True)
    assert switched == [("assign-page", {"tab": "drafts"})]


def test_leaderships_decisions_due_join_needs_you_today_and_a_program_manager_gets_none(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    order = _order(at.main)
    assert not [p for p in order if "Only Leadership decides" in p]
    ctx = _planned(LEAD)
    due = home_rail.lead_due(ctx, TODAY)
    assert all(h in home_rail.lead_hits(ctx) for h in due)
    rows = [p for p in order if p.split("|")[1].startswith("rb_lead_")]
    items = [p for p in order if p.split("|")[1].startswith("rb_ff_item_")]
    assert len(rows) + len(items) <= home_rail.SHOWN
    if due and len(items) < home_rail.SHOWN:
        assert rows and [b for b in at.button if b.label == "Decide"]
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    assert not [p for p in _order(at.main) if p.split("|")[1].startswith("rb_lead_")]
    assert home_rail.lead_hits(_planned(PM)) == []


# ---------------------------------------------------------------------------
# The day board's order
# ---------------------------------------------------------------------------
def test_a_program_managers_home_top_to_bottom_on_a_computer(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    assert len(h1s(at)) == 1
    order = _order(at.main)
    parts = [_at(order, "|home_toolbar|"), _at(order, "rb-dp-grid"), _needs_at(order),
             _at(order, f"|{manager_home.WEEK_KEY}0|")]
    assert parts == sorted(parts), parts
    for gone in ("rb-chips-head", "On duty</div>", "|All of To do (", "|Vehicles & rooms: ", "|Team availability: ",
                 "Fix first ("):
        assert not [p for p in order if gone in p], gone
    assert "rb_kpi_0" not in {str(b.key) for b in at.button}
    assert not at.tabs


def test_leadership_opens_on_whole_center_with_needs_you_today_then_this_week(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert at.session_state[manager_home.KEY] == manager_home.WHOLE
    assert not any("Center today: " in str(m.value) for m in at.markdown)  # no chip line
    heads = _heads(at)
    assert heads[0].startswith("Needs you today") and heads[1] == "This week", heads
    assert len(heads) == 2, heads


def test_on_a_phone_needs_you_today_comes_first(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    monkeypatch.setattr(ui, "use_lists", lambda: True)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    order = _order(at.main)
    parts = [_at(order, f"|{manager_home.KEY}|"), _needs_at(order), _at(order, "rb_hold_home_day"),
             _at(order, f"|{manager_home.WEEK_KEY}0|")]
    assert parts == sorted(parts), parts
    # Leadership's Whole center on a phone: Needs you today, the day itself as a list, This week.
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    order = _order(at.main)
    assert _needs_at(order) < _at(order, "rb-cday") < _at(order, f"|{manager_home.WEEK_KEY}0|")
    assert not [p for p in order if "|home-sb" in p or "Days ahead that need help" in p]


def test_fix_first_and_the_picture_number_the_same_bookings():
    ctx = _planned(PM, ["Recreation"])
    items = fixfirst.items(ctx, TODAY, program="Recreation", now=NOW)
    assert items and [it.n for it in items] == list(range(1, len(items) + 1))
    assert fixfirst.pins(items) == {it.event_id: it.n for it in items}


def test_an_items_number_and_mark_sit_side_by_side_with_the_booking_beside_them():
    """The mark sat alone on its line above a booking whose name wrapped; now the number and the mark are their own
    columns and the booking's words wrap beside them."""
    it = fixfirst.Item(2, fixfirst.CONFLICT, ("e1",), "Sample room clash, 9:30 AM", "Move one booking.",
                       fixfirst.MARKS[fixfirst.CONFLICT])
    found = home_rail.item_html(it)
    assert re.search(r"<div class='rb-ff'><span class='rb-ff-n'[^>]*>2</span><span class='rb-st rb-st-conflict'>",
                     found)
    text = found[found.index("rb-ff-text"):]
    assert "rb-st" not in text and "data-rb-open" in text and "Move one booking." in text
    assert "<span class='rb-sr'> Conflict</span>" in found


def test_a_screen_reader_hears_no_instructor_once_in_fix_first():
    """Wave 16 left this: the mark's hidden word and the item's own words both said "No instructor"."""
    it = fixfirst.Item(1, fixfirst.INSTRUCTOR, ("e1",), "Archery \u00b7 Morning Group, 10:30 AM", "No instructor.",
                       fixfirst.MARKS[fixfirst.INSTRUCTOR])
    found = home_rail.item_html(it)
    spoken = re.sub(r"<span aria-hidden='true'>[^<]*</span>", "", found)
    assert len(re.findall("No instructor", re.sub(r"<[^>]+>", " ", spoken))) == 1
    staff = fixfirst.Item(2, fixfirst.STAFF, ("e2",), "Front desk, 8:00 AM", "Needs 1 more staff.",
                          fixfirst.MARKS[fixfirst.STAFF])
    assert "Needs people" not in home_rail.item_html(staff)
