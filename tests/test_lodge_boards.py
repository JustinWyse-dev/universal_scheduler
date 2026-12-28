"""Lodge & operations' boards on Program schedules (views/programs.py): Lodge, Rooms by night, Turnovers and Vehicles,
stays named from the Big Picture plan (groupsplan.plan_group, resday.stay_words), one turnover line
(resday.turnover_line) and one row per vehicle by name.

Invented rows for the pure parts; the pages run in sample mode with the committed dates (conftest turns off "the
sample follows today") and the clock pinned before the sample's first week. Sample bookings are found by what they
are, never by counts of the whole sample."""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, groupsplan, resday, rules, ui
from roundup.views import programs

from .conftest import ev, events, resources_df
from .test_pages import errors, run_page

WARN = "\u26a0\ufe0e"
CHECK = "\u24d8"
PINNED = datetime(2026, 12, 7, 8, 0)  # the Monday of the sample's first week: its bookings are still to come


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: PINNED)
    monkeypatch.setattr(data, "mountain_today", lambda: PINNED.date())


PLAN = pd.DataFrame([
    {"first_day": "2026-12-23", "last_day": "2026-12-26", "group": "Sample Ski Club", "kind": "overnight",
     "people": 8, "lodge_rooms": 4},
    {"first_day": "2026-12-23", "last_day": "2026-12-23", "group": "Sample Day Troop", "kind": "day",
     "people": 9, "lodge_rooms": None},  # a day group takes no lodge rooms: it never makes a night ambiguous
    {"first_day": "2026-12-27", "last_day": "2026-12-29", "group": "Sample Retreat A", "kind": "overnight",
     "people": 6, "lodge_rooms": 2},
    {"first_day": "2026-12-27", "last_day": "2026-12-29", "group": "Sample Retreat B", "kind": "overnight",
     "people": 6, "lodge_rooms": 2},
])


def _stay(kind: str, guests: int, start="2026-12-23", end="2026-12-26", status="confirmed", room="Lodge Room 101"):
    return ev(f"{room} – {kind}", start=start, end=end, event_type="lodge stay", source="lodge", department="Lodge",
              rooms=[room], booked=float(guests), status=status, all_day=True, tags=["Lodge Room", kind], code="")


def _all_html(at) -> str:
    return " ".join(str(m.value) for m in at.markdown).replace("\u2060", "")  # word joiners keep words whole


def _labels(at) -> list[str]:
    return [str(b.label).replace(ui.NBSP, " ").replace(ui.ZWSP, "").replace("\u2060", "") for b in at.button]


# ---------------------------------------------------------------------------
# (a) Lodge's tabs, and the old addresses
# ---------------------------------------------------------------------------
def test_lodges_tabs_and_the_old_plan_vs_reserved_address(monkeypatch):
    at = run_page(monkeypatch, "programs", "Lodge & operations", {"day": "2026-12-09"})
    assert errors(at) == []
    assert [t.label for t in at.tabs] == ["Lodge", "Rooms by night", "Turnovers", "Vehicles"]
    assert at.session_state["prog_tab_lodge"] in (None, "Lodge") or "prog_tab_lodge" not in at.session_state
    for old in ("plan-vs-reserved", "lodge-rooms-by-night"):
        at = run_page(monkeypatch, "programs", "Lodge & operations", {"tab": old, "day": "2026-12-09"})
        assert errors(at) == []
        assert at.session_state["prog_tab_lodge"] == "Rooms by night"
        assert at.query_params["tab"] in ("rooms-by-night", ["rooms-by-night"])


# ---------------------------------------------------------------------------
# (b) A stay in words
# ---------------------------------------------------------------------------
def test_plan_group_is_the_one_group_with_rooms_that_night():
    assert groupsplan.plan_group(PLAN, date(2026, 12, 23)) == "Sample Ski Club"
    assert groupsplan.plan_group(PLAN, date(2026, 12, 25)) == "Sample Ski Club"
    assert groupsplan.plan_group(PLAN, date(2026, 12, 26)) is None  # the day it leaves isn't a night it stays
    assert groupsplan.plan_group(PLAN, date(2026, 12, 27)) is None  # two groups: no guess
    assert groupsplan.plan_group(None, date(2026, 12, 23)) is None


def test_stay_words_name_the_group_only_when_one_is_planned():
    one = _stay("Program", 5)
    assert programs.stay_words(one, PLAN) == "Sample Ski Club · 5 guests"
    two = _stay("Program", 5, start="2026-12-27", end="2026-12-29")
    assert programs.stay_words(two, PLAN) == "Program stay · 5 guests"
    assert programs.stay_words(one, None) == "Program stay · 5 guests"
    assert programs.stay_words(_stay("Non-Program", 1), PLAN) == "Guest"
    assert programs.stay_words(_stay("Non-Program", 3), PLAN) == "Guests · 3"
    assert programs.stay_words(_stay("Resident", 1), PLAN) == "Guest"
    held = programs.stay_words(_stay("Program", 2, status="hold"), PLAN)
    assert held == "\u25d0 On hold · Sample Ski Club · 2 guests"
    words, named, _ = resday.stay_bits(one, PLAN)
    assert named and resday.PLAN_TIP == "Group from the Big Picture plan"
    for kind in ("Program", "Non-Program"):
        assert "Program" not in programs.stay_words(_stay(kind, 2), PLAN).replace("Program stay", "")


def test_lodges_home_names_a_stay_the_same_way():
    res = resources_df(("Lodge Room 101", "Lodge Room 101", "lodge room"))
    evs = events(_stay("Program", 5, start="2026-12-23 00:00", end="2026-12-26 00:00"))
    [lane] = resday.lanes(evs, res, date(2026, 12, 24), plan=PLAN)
    assert [b["label"] for b in lane["bars"]] == ["Sample Ski Club · 5 guests"]
    [lane] = resday.lanes(evs, res, date(2026, 12, 24))
    assert [b["label"] for b in lane["bars"]] == ["Program stay · 5 guests"]


# ---------------------------------------------------------------------------
# (c) One row per vehicle, by the name on its side
# ---------------------------------------------------------------------------
def test_one_row_for_a_vehicle_whether_a_booking_names_its_id_or_its_name():
    res = resources_df(("B05", "Bus 05", "vehicle"), ("V12", "Van 12", "vehicle"))
    evs = events(ev("B05- Ski transport", vehicles=["B05"], event_type="vehicle", event_id="t1"),
                 ev("Comp team trip", vehicles=["Bus 05"], event_id="t2"),
                 ev("V03- Field trip", vehicles=["V03"], event_type="vehicle", event_id="t3"))
    rows = programs.vehicle_rows(SimpleNamespace(snap=SimpleNamespace(resources=res)), evs)
    names = [name for _, name, _ in rows]
    assert names == ["Bus 05", "Van 03", "Van 12"]  # Van 03 has no resource: named by words.vehicle
    bus = next(b for _, name, b in rows if name == "Bus 05")
    assert [e["event_id"] for e in bus] == ["t1", "t2"]
    assert programs._trip_title({"title": "B05- Ski transport", "program_code": ""}) == "Ski transport"
    # A program code leading the trip is said in words, never a code alone on screen.
    assert programs._trip_title({"title": "B05- SH Winter Session 1 transport", "program_code": ""}) == \
        "Sled Hockey · Winter Session 1 transport"
    assert programs._trip_title({"title": "V12- SOAR · J.S.", "program_code": ""}) == "SOAR · J.S."


def test_the_vehicles_board_has_no_row_named_by_an_id(monkeypatch):
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "vehicles", "day": "2026-12-09"})
    assert errors(at) == []
    board = next(m for m in _all_html(at).split("</table>") if "Vehicle schedule" in m)
    names = [html.unescape(re.sub(r"<[^>]+>", "", n)).strip()
             for n in re.findall(r"<th scope='row' class='rb-name'>(.*?)</th>", board)]
    print("Vehicles board rows:", names)  # PROVE IT
    assert "Bus 05" in names and "B05" not in names
    assert len(names) == len(set(names))


# ---------------------------------------------------------------------------
# (d) A vehicle double-booked: dashed, said, and fixed under the board
# ---------------------------------------------------------------------------
def test_a_double_booked_vehicle_is_dashed_with_find_another_vehicle(monkeypatch):
    # Leadership assigns as a program manager does, for every program (a program manager's own scope may leave
    # the transport team's double-booking out, as Conflicts does).
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "vehicles", "day": "2026-12-12"})
    assert errors(at) == []
    page = _all_html(at)
    cells = re.findall(r'<button type="button" class="rb-cell[^"]*rb-conflict[^"]*".*?</button>', page)
    clashed = [c for c in cells if f"{WARN} Double-booked" in html.unescape(c).replace(ui.NBSP, " ")]
    assert len(clashed) >= 2, cells
    assert not any(f"{WARN} Conflict" in html.unescape(c) for c in clashed)  # said once, as a double-booking
    # The trip's time first, then the double-booking, its mark never on a line of its own.
    assert all(re.search(f"M[ {ui.NBSP}]· {WARN}{ui.NBSP}Double", html.unescape(c)) for c in clashed), clashed
    labels = _labels(at)
    line = next(lb for lb in labels if lb.startswith("Bus 05, Sat Dec 12, "))
    assert ": " in line and " and " in line
    assert any(f"{WARN} Double-booked this week (" in str(m.value).replace("\u2060", "") for m in at.markdown)
    assert any("Double-\u2060booked" in str(m.value) for m in at.markdown)  # never broken at its hyphen
    finds = [b for b in at.button if str(b.label).startswith("Find another vehicle for ")]
    assert finds
    finds[0].click().run()
    assert errors(at) == []
    asked = at.session_state["_rb_assign"]
    assert asked["kind"] == "vehicle" and asked.get("replaces")
    # The button is on the booking the hit's own recommendation moves, never the one it keeps.
    snap = data.load_snapshot("sample")
    hits = rules.run_all_checks(snap.events, snap.staff, snap.resources)
    hit = next(h for h in hits.to_dict("records") if h["rule_id"] == "vehicle_double_booked"
               and h["date"] == date(2026, 12, 12) and asked["event_id"] in h["event_ids"])
    moved = snap.events.set_index("event_id").loc[asked["event_id"], "title"]
    assert f"move or decline “{moved}”" in hit["recommendation"]
    # A staff member sees the double-booking but has nothing to move.
    at = run_page(monkeypatch, "programs", "Staff member", {"cal": "vehicles", "day": "2026-12-12"})
    assert errors(at) == []
    assert not [lb for lb in _labels(at) if lb.startswith("Find another vehicle")]
    assert "Two bookings in one cell" not in " ".join(str(c.value) for c in at.caption)


def test_the_booking_that_moves_is_the_one_the_recommendation_does_not_keep():
    """A tie keeps the first booking (rules.recommend_resolution), so the second is the one Find another vehicle
    is offered on; a booking on hold moves before a confirmed one."""
    a = ev("B05- Ski transport", vehicles=["B05"], event_type="vehicle", event_id="a")
    b = ev("B05- School pickup", vehicles=["B05"], event_type="vehicle", event_id="b",
           start="2026-12-14 09:30", end="2026-12-14 11:00")
    for x, y in ((a, b), (b, a)):
        moved = programs.moved_of(x, y)
        assert f"move or decline “{moved['title']}”" in rules.recommend_resolution(x, y)
    assert programs.moved_of(a, b)["event_id"] == "b"
    held = {**a, "status": "hold"}
    assert programs.moved_of(held, b)["event_id"] == "a" and programs.moved_of(b, held)["event_id"] == "a"


# ---------------------------------------------------------------------------
# (e) Rooms by night: one table, groups named, Open, the plan at the bottom
# ---------------------------------------------------------------------------
def test_rooms_by_night_names_groups_and_guests_and_compares_the_plan(monkeypatch):
    at = run_page(monkeypatch, "programs", "Lodge & operations", {"tab": "rooms-by-night", "day": "2026-12-09"})
    assert errors(at) == []
    page = html.unescape(_all_html(at)).replace(ui.NBSP, " ")
    board = next(m for m in page.split("</table>") if "Lodge rooms by night" in m)
    heads = [re.sub(r"<[^>]+>", "", n).strip() for n in re.findall(r"<th scope='row' class='rb-name'>(.*?)</th>", board)]
    assert "Reserved" in heads and "Planned" in heads
    assert "Non-Program" not in board and "– Program" not in board
    assert "Open" in board and re.search(r"Guests? ·? ?\d*", board)
    plan = data.load_snapshot("sample").big_picture
    group = next(g for g in plan["group"] if groupsplan.plan_group(plan, date(2026, 12, 10)) == g)
    assert f"{group} · " in board  # a Program stay that night is its planned group's, with its head count
    assert re.search(r"\d+ of \d+", re.sub(r"<[^>]+>", "", board))  # Reserved: "6 of 30"
    assert "Plan vs reserved" in heads and ("✓ Matches" in board or f"{CHECK} " in board)
    assert f"{WARN} " not in re.sub(r"Double-booked", "", board.split("Plan vs reserved")[-1])
    assert re.search(r"\d+ rooms? open all week", page)


def test_plan_against_reserved_in_words():
    row = {"planned_rooms": 5, "reserved_rooms": 5, "status": groupsplan.MATCHES}
    assert programs.plan_vs_reserved(row) == "✓ Matches"
    assert programs.plan_vs_reserved({**row, "reserved_rooms": 3, "status": groupsplan.MORE_PLANNED}) == \
        f"{CHECK} 2 more planned than reserved"
    assert programs.plan_vs_reserved({**row, "planned_rooms": 4, "status": groupsplan.MORE_RESERVED}) == \
        f"{CHECK} 1 more reserved than planned"
    assert programs.plan_vs_reserved(None) == ""


# ---------------------------------------------------------------------------
# (f) Turnovers: one line a day against the limit, a check over it
# ---------------------------------------------------------------------------
def test_the_turnover_line_against_the_limit():
    row = {"day": date(2026, 12, 26), "out": 24, "capacity": 25, "over": False}
    assert resday.turnover_line(row, 6) == "Sat Dec 26: 24 rooms turn over · at most 25 in 6 hours"
    assert resday.turnover_line({**row, "out": 1}, 6) == "Sat Dec 26: 1 room turns over · at most 25 in 6 hours"
    over = resday.turnover_line({**row, "out": 26, "over": True}, 6)
    assert over == f"{CHECK} Sat Dec 26: 26 rooms turn over · 1 more than housekeeping can turn in 6 hours"
    assert WARN not in over
    assert resday.turnover_line({**row, "out": 0}, 6) == "Sat Dec 26: no rooms turn over"


def test_the_turnovers_tab_is_a_line_a_day(monkeypatch):
    at = run_page(monkeypatch, "programs", "Lodge & operations", {"tab": "turnovers", "day": "2026-12-07"})
    assert errors(at) == []
    labels = _labels(at)
    days = [lb for lb in labels if re.match(r"(\u24d8 )?[A-Z][a-z]{2} [A-Z][a-z]{2} \d+: ", lb)]
    assert days and all(" turn" in lb for lb in days)
    over = [lb for lb in days if "more than housekeeping can turn" in lb]
    assert over and all(lb.startswith(f"{CHECK} ") for lb in over)
    assert not any(WARN in lb for lb in days)
    keys = [str(b.key) for b in at.button if str(b.key or "").startswith("lb_turn_ahead_")]
    assert len(keys) == len(days)
    first = next(b for b in at.button if str(b.key or "") == keys[0])
    first.click().run()
    assert errors(at) == []
    opened = at.session_state["_rb_dialog"]
    assert opened["heading"].endswith(" · turnovers") and len(opened["ids"]) >= 1


def test_the_lodge_tab_names_stays_and_says_each_days_turnovers(monkeypatch):
    at = run_page(monkeypatch, "programs", "Lodge & operations", {"day": "2026-12-09"})
    assert errors(at) == []
    page = html.unescape(_all_html(at)).replace(ui.NBSP, " ")
    assert "rb-lb-grid" in page and "grid-column:" in page
    assert "Non-Program" not in page
    assert re.search(r"\d+ rooms? open all week", page)
    lines = [lb for lb in _labels(at) if " turn over" in lb or " turns over" in lb]
    assert lines and any("more than housekeeping can turn" in lb for lb in lines)


def test_this_weeks_lodge_board_folds_the_nights_before_today_where_it_is_narrow(monkeypatch):
    """Too narrow for the whole week (a tablet, larger text), the Lodge board shows today's night first, as the other
    boards do: the earlier nights fold under "Earlier this week · Show" (CSS picks which board shows), and the folded
    board is drawn from today on, its columns as many as its nights. Another week shows every night."""
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 8, 0))  # a Wednesday
    monkeypatch.setattr(data, "mountain_today", lambda: date(2026, 12, 16))
    at = run_page(monkeypatch, "programs", "Lodge & operations", {"day": "2026-12-16"})
    assert errors(at) == []
    page = html.unescape(_all_html(at)).replace(ui.NBSP, " ")
    assert "rb-lb-all" in page and "rb-lb-later" in page
    assert "Lodge rooms, nights of Wed Dec 16 to Sun Dec 20" in page
    assert "repeat(5, minmax(6.5rem, 1fr))" in page  # Wed to Sun
    [early] = [b for b in at.button if str(b.key or "") == "prog_early_b_lodge_grid"]
    assert str(early.label) == "Earlier this week (Mon\u2013Tue) · Show"
    at = run_page(monkeypatch, "programs", "Lodge & operations", {"day": "2026-12-09"})
    assert "rb-lb-later" not in _all_html(at)


# ---------------------------------------------------------------------------
# (g) A phone: the double-bookings first, then one day at a time
# ---------------------------------------------------------------------------
def _walk(node):
    for child in getattr(node, "children", {}).values():
        yield child
        yield from _walk(child)


def test_on_a_phone_the_double_bookings_come_before_the_day(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "vehicles", "day": "2026-12-12"})
    assert errors(at) == []
    order = [str(getattr(n, "key", "") or "") for n in _walk(at.main)]
    clash = next(i for i, k in enumerate(order) if k.startswith("lb_veh_vehicles_0"))
    day = next(i for i, k in enumerate(order) if k == "prog_wk_day")
    assert clash < day
    assert "rb-lb-card" in _all_html(at)  # each vehicle that day a card
    assert "Vehicle schedule" not in _all_html(at)  # no seven-day table on a phone
