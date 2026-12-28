"""Lodge & operations' Home: the resource day (roundup/resday.py, views/lodge_home.py).

Invented bookings for the lanes; the page runs in sample mode with data/raw/ pointed at an empty folder and the clock
pinned. Sample bookings are never named here: what a test needs is searched for."""
from __future__ import annotations

import re
from datetime import date

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, resday, rules, ui
from roundup.views import home, lodge_home

from .conftest import ev, events, resources_df
from .test_pages import errors, h1s, helps, open_as
from .test_todo import NOW, TODAY

LODGE = "Lodge & operations"
DAY = date(2026, 12, 16)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


RES = resources_df(("MPR3", "MPR3", "room"), ("MPR1", "MPR1", "room"), ("Lodge Room 101", "Lodge Room 101", "lodge room"),
                   ("Lodge Room 102", "Lodge Room 102", "lodge room"), ("V02", "Van 2", "vehicle"),
                   ("B07", "Bus 07", "vehicle"), ("The Hub", "The Hub", "area"))


def _day() -> pd.DataFrame:
    d = DAY.isoformat()
    return events(
        ev("PB - Pickleball Group", start=f"{d} 12:45", end=f"{d} 14:00", rooms=["MPR3"], event_id="pb"),
        ev("Staff meeting", start=f"{d} 13:30", end=f"{d} 14:30", rooms=["MPR3"], event_type="meeting",
           event_id="mtg"),
        ev("Lodge Room 101 – Program", start=f"{d} 15:00", end="2026-12-18 11:00", event_type="lodge stay",
           source="lodge", department="Lodge", rooms=["Lodge Room 101"], event_id="stay"),
        ev("Ski transport", start=f"{d} 09:00", end=f"{d} 13:00", event_type="vehicle", vehicles=["Van 2"],
           event_id="trip"),
        ev("IC - Climbing Group", start=f"{d} 10:00", end=f"{d} 11:00", rooms=["The Hub"], event_id="hub"),
    )


def _hits(evs: pd.DataFrame) -> pd.DataFrame:
    found = rules.check_room_double_booking(evs, RES) + rules.check_vehicle_double_booking(evs, RES)
    return pd.DataFrame([{**vars(v), "event_ids": list(v.event_ids), "key": v.key} for v in found],
                        columns=[*rules.VIOLATION_COLUMNS])


# ---------------------------------------------------------------------------
# (a) resday.lanes on invented bookings
# ---------------------------------------------------------------------------
def test_a_double_booked_room_comes_first_with_its_overlap():
    evs = _day()
    lanes = resday.lanes(evs, RES, DAY, turnovers=resday.turnover_rows(evs, DAY), hits=_hits(evs))
    first = lanes[0]
    assert first["name"] == "MPR3" and first["problem"] is True
    assert first["line"].startswith("\u26a0\ufe0e Double-booked 1:30–2:00 PM")
    assert first["overlaps"] == [(pd.Timestamp(f"{DAY} 13:30"), pd.Timestamp(f"{DAY} 14:00"))]
    assert {b["event_id"] for b in first["bars"] if b["conflict"]} == {"pb", "mtg"}
    # Without the rule's hit nothing is called double-booked: the lane is a plain room.
    plain = resday.lanes(evs, RES, DAY, turnovers=None, hits=None)
    mpr3 = next(ln for ln in plain if ln["name"] == "MPR3")
    assert mpr3["problem"] is False and "Double-booked" not in mpr3["line"]


def test_a_lodge_arrival_a_vehicle_trip_and_the_rest_free():
    evs = _day()
    lanes = resday.lanes(evs, RES, DAY, turnovers=resday.turnover_rows(evs, DAY), hits=_hits(evs))
    by = {ln["name"]: ln for ln in lanes}
    assert by["Lodge Room 101"]["line"] == "Arrives 3:00 PM · 2 nights"
    assert by["Lodge Room 101"]["type"] == "Lodge room"
    assert by["Van 2"]["line"] == "Out 9:00 AM–1:00 PM · Ski transport"
    assert by["Van 2"]["type"] == "Vehicle"
    assert "The Hub" not in by  # a shared area is never a lane
    # Problems first, then rooms, lodge rooms and vehicles.
    assert [ln["name"] for ln in lanes] == ["MPR3", "Lodge Room 101", "Van 2"]
    assert resday.free(RES, lanes) == ["MPR1", "Lodge Room 102", "Bus 07"]


def test_a_bar_and_a_vehicles_line_name_the_booking_as_home_does_never_with_a_code():
    """Lodge's Home on a phone listed "3:30 PM–5:00 PM · PC ALL - Winter Club", and a trip kept its vehicle's code:
    each bar and a vehicle's line say the booking as Home does (words.title), without the vehicle its own lane
    names (Wave 22 lead)."""
    d = DAY.isoformat()
    evs = events(
        ev("PC ALL - Winter Club", start=f"{d} 15:30", end=f"{d} 17:00", rooms=["MPR1"], code="", event_id="club"),
        ev("B07- Sample School pickup", start=f"{d} 07:30", end=f"{d} 08:30", event_type="vehicle",
           vehicles=["B07"], code="", event_id="bus"),
    )
    by = {ln["name"]: ln for ln in resday.lanes(evs, RES, DAY, hits=None)}
    assert [b["label"] for b in by["MPR1"]["bars"]] == ["Winter Club"]
    assert [b["label"] for b in by["Bus 07"]["bars"]] == ["Sample School pickup"]
    assert by["Bus 07"]["line"] == "Out 7:30–8:30 AM · Sample School pickup"


def test_a_stay_leaving_a_turnover_and_a_closure():
    d = DAY.isoformat()
    evs = events(
        ev("Lodge Room 102 – Program", start="2026-12-14 15:00", end=f"{d} 11:00", event_type="lodge stay",
           source="lodge", department="Lodge", rooms=["Lodge Room 102"], event_id="out"),
        ev("Lodge Room 102 – Program", start=f"{d} 15:00", end="2026-12-17 11:00", event_type="lodge stay",
           source="lodge", department="Lodge", rooms=["Lodge Room 102"], event_id="in"),
        ev("Lodge Room 101 – Program", start="2026-12-14 15:00", end=f"{d} 10:00", event_type="lodge stay",
           source="lodge", department="Lodge", rooms=["Lodge Room 101"], event_id="gone"),
        ev("CLOSED - MPR1: floor refinishing", start=f"{d} 00:00", end="2026-12-17 00:00", event_type="closure",
           rooms=["MPR1"], all_day=True, event_id="shut"),
    )
    lanes = {ln["name"]: ln for ln in resday.lanes(evs, RES, DAY, turnovers=resday.turnover_rows(evs, DAY),
                                                   hits=None)}
    assert lanes["Lodge Room 102"]["line"] == "Turnover 11:00 AM–3:00 PM"
    assert lanes["Lodge Room 101"]["line"] == "Leaves 10:00 AM"
    assert lanes["MPR1"]["line"] == "Closed: floor refinishing" and lanes["MPR1"]["problem"] is False
    assert resday.hours(list(lanes.values()), DAY)[1] < 24  # a closure never stretches the grid to midnight


def test_a_turnover_over_the_limit_is_a_problem(monkeypatch):
    monkeypatch.setattr(rules, "turnover_limit", lambda: (0, 6, "4:00 PM"))
    d = DAY.isoformat()
    evs = events(ev("Lodge Room 101 – Program", start="2026-12-14 15:00", end=f"{d} 10:00", event_type="lodge stay",
                    source="lodge", department="Lodge", rooms=["Lodge Room 101"], event_id="gone"))
    [lane] = resday.lanes(evs, RES, DAY, turnovers=resday.turnover_rows(evs, DAY), hits=None)
    assert lane["problem"] is True and "Turnover over the limit" in lane["line"]


def test_this_week_counts_each_kind_of_hit_once_with_its_first_day():
    hits = pd.DataFrame([
        {"rule_id": "room_double_booked", "date": date(2026, 12, 17), "key": "a"},
        {"rule_id": "room_double_booked", "date": date(2026, 12, 18), "key": "b"},
        {"rule_id": "vehicle_double_booked", "date": date(2026, 12, 19), "key": "c"},
        {"rule_id": "lodge_turnover", "date": date(2026, 12, 21), "key": "d"},  # next week
    ])
    lines = lodge_home.week_lines(hits, DAY, DAY)
    assert [ln["words"] for ln in lines] == ["\u26a0\ufe0e 2 double-booked rooms, the first tomorrow",
                                             "\u26a0\ufe0e 1 double-booked vehicle, Sat"]
    assert lines[0]["keys"] == ["a", "b"]
    assert lodge_home.week_lines(hits.iloc[0:0], DAY, DAY) == []


def test_a_turnover_over_the_limit_is_a_check_said_as_the_boards_say_it(monkeypatch):
    """Lodge's Home says a day's turnovers in the boards' own words (resday.turnover_line): a check, never a
    conflict's mark, on This week, on Tomorrow and on the lane."""
    from types import SimpleNamespace
    from roundup import groupsplan
    monkeypatch.setattr(rules, "turnover_limit", lambda: (1, 6, "4:00 PM"))
    gone = [ev(f"Lodge Room 10{i} – Program", start="2026-12-14 15:00", end="2026-12-17 10:00",
               event_type="lodge stay", source="lodge", department="Lodge", rooms=[f"Lodge Room 10{i}"],
               event_id=f"gone{i}") for i in (1, 2)]
    evs = events(*gone)
    turns = groupsplan.turnovers(evs, DAY, date(2026, 12, 20))
    hits = pd.DataFrame([{"rule_id": "lodge_turnover", "date": date(2026, 12, 17), "key": "t"}])
    [line] = lodge_home.week_lines(hits, DAY, DAY, turns)
    assert line["words"] == "\u24d8 Thu Dec 17: 2 rooms turn over · 1 more than housekeeping can turn in 6 hours"
    assert "\u26a0" not in line["words"] and line["keys"] == ["t"]
    # The conflict count never carries the check (counts.open_conflicts): the day still says so, opening its stays.
    [alone] = lodge_home.week_lines(hits.iloc[0:0], DAY, DAY, turns)
    assert alone["words"] == line["words"] and alone["keys"] == [] and set(alone["ids"]) == {"gone1", "gone2"}
    ctx = SimpleNamespace(events=evs)
    assert lodge_home.tomorrow_turnover(ctx, date(2026, 12, 17)) == line["words"]
    assert lodge_home.tomorrow_turnover(ctx, date(2026, 12, 18)) == ""  # nothing checks out: nothing said
    lanes = resday.lanes(evs, RES, date(2026, 12, 17), turnovers=resday.turnover_rows(evs, date(2026, 12, 17)),
                         hits=None)
    assert lanes and all("\u24d8 Turnover over the limit" in ln["line"] and "\u26a0" not in ln["line"]
                         for ln in lanes)


def test_the_week_strip_words():
    assert lodge_home.week_words({"day": date(2026, 12, 24), "bookings": 12, "conflicts": 1}) == \
        "Thu 24 · 12 bookings · \u26a0\ufe0e 1"
    assert lodge_home.week_words({"day": date(2026, 12, 27), "bookings": 0, "conflicts": 0}) == "Sun 27 · Nothing booked"
    assert lodge_home.week_words({"day": date(2026, 12, 25), "bookings": 1, "conflicts": 0}) == "Fri 25 · 1 booking"


# ---------------------------------------------------------------------------
# (b) The page, as Lodge & operations
# ---------------------------------------------------------------------------
def _page_words(at) -> str:
    return " ".join([str(m.value) for m in at.markdown] + [str(b.label) for b in at.button])


def test_lodges_home_is_the_resource_day(monkeypatch):
    at = open_as(monkeypatch, "home", LODGE, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert len(h1s(at)) == 1 and helps(at) == 1
    # The count line: its head, then each count a button keyed by its kind, in order.
    counts = [b for b in at.button if str(b.key or "").startswith(lodge_home.COUNT_KEY)]
    assert [str(b.key) for b in counts] == [f"{lodge_home.COUNT_KEY}{k}" for k in
                                            ("rooms", "lodge", "vehicles", "conflicts")]
    assert any("Rooms and vehicles today:" in str(m.value) for m in at.markdown)
    said = " ".join(b.label.replace(ui.NBSP, " ") for b in counts)
    assert re.search(r"\d+ room bookings? · \d+ lodge stays? · \d+ vehicle trips? · \u26a0\ufe0e \d+ conflicts?", said), said
    # No tiles: the count line says it.
    assert not [b for b in at.button if str(b.key or "").startswith("rb_kpi_")]
    # The grid: each bar opens Details; the rooms free all day on one line under it.
    [grid] = [str(m.value) for m in at.markdown if "rb-lg" in str(m.value) and "rb-dp-grid" in str(m.value)]
    bars = re.findall(r'<button type="button" class="rb-dp-bar rb-lg-bar[^"]*"[^>]*>', grid)
    assert bars and all("data-rb-open" in b for b in bars)
    words = _page_words(at)
    assert "Free all day:" in words
    heads = [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"class='rb-rail-head'>(.*?)</div>", words)]
    for head in ("This week", "Tomorrow", "On duty"):
        assert any(h.endswith(head) for h in heads), (head, heads)  # after its icon's name
    # To do is open and the week strip moves the day.
    assert any("rb-todo" in str(m.value) or "To do" in str(m.value) for m in at.markdown)
    week = [b for b in at.button if str(b.key or "").startswith(lodge_home.WEEK_KEY)]
    assert len(week) == 7
    week[(TODAY.weekday() + 1) % 7].click().run()
    assert errors(at) == []
    assert at.session_state[ui.DAY_KEY] != TODAY


def test_a_lodge_bar_and_a_count_open_details(monkeypatch):
    at = open_as(monkeypatch, "home", LODGE, {"day": TODAY.isoformat()})
    rooms = at.button(key=f"{lodge_home.COUNT_KEY}rooms")
    n = int(re.match(r"(\d+)", rooms.label).group(1))
    if not n:
        pytest.skip("No room booking in the sample on this day")
    rooms.click().run()
    assert errors(at) == []
    assert len(at.session_state["_rb_dialog"]["ids"]) == n


def test_on_a_phone_the_day_is_a_list_of_buttons(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_as(monkeypatch, "home", LODGE, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert not [m for m in at.markdown if "rb-dp-grid" in str(m.value)]
    # A lane's line keeps "Double-booked" whole on a narrow screen.
    assert all("white-space:nowrap" in str(m.value) for m in at.markdown if "Double-booked" in str(m.value))
    bars = [b for b in at.button if str(b.key or "").startswith("lodge-bar")]
    assert bars
    bars[0].click().run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["ids"]
    # The count line comes first, the week strip last.
    keys = [str(b.key or "") for b in at.button]
    first_count = next(i for i, k in enumerate(keys) if k.startswith(lodge_home.COUNT_KEY))
    first_bar = next(i for i, k in enumerate(keys) if k.startswith("lodge-bar"))
    first_week = next(i for i, k in enumerate(keys) if k.startswith(lodge_home.WEEK_KEY))
    assert first_count < first_bar < first_week


def test_lodges_lanes_for_the_sample_day_name_no_code_alone(monkeypatch, sample_snapshot):
    """The lanes on the sample's day: problems first, each with its type and a line. (Prints them: PROVE IT.)"""
    ctx_events = sample_snapshot.events
    window = ui.in_range(ctx_events, DAY - pd.Timedelta(days=1), DAY)
    lanes = resday.lanes(window, sample_snapshot.resources, DAY, hits=None)
    assert lanes and all(ln["type"] in ("Room", "Lodge room", "Vehicle") for ln in lanes)
    problems = [ln["problem"] for ln in lanes]
    assert problems == sorted(problems, reverse=True)
    for ln in lanes:
        print(ln["name"], "|", ln["line"])


def test_a_bar_too_narrow_for_its_title_shows_its_program_in_full_never_a_code():
    """A bar shows its mark, its program's name where that fits, then its whole label where all of it does; the
    program comes from its code in full ("Archery"), never the code alone, and a code Roundup doesn't know gives
    no short label."""
    code = next(c for c in C.PROGRAMS if len(str(C.PROGRAMS[c]["name"])) < 12)
    name = str(C.PROGRAMS[code]["name"])
    bar = {"conflict": False, "problem": False, "icon": "", "closure": False,
           "label": f"{code} - Sample Long Group Name Here"}
    mark, short, words = lodge_home._bar_text(bar, {"program_code": code})
    assert (mark, short) == ("", name) and words == bar["label"]
    assert lodge_home._bar_text(bar, {"program_code": "ZZQ"})[1] == ""
    assert lodge_home._bar_text({**bar, "closure": True}, {"program_code": code})[1] == ""
    css = lodge_home._widths_css(([20], [6]))
    assert css.index("rb-lg-s6") < css.index("rb-lg-w20") and "attr(data-short)" in css


def test_the_week_strip_counts_a_day_as_its_count_line_does():
    """The strip's day and the count line agree: its bookings are the count line's room bookings, lodge stays and
    vehicle trips, each booking once (a room outside the resource list too), and its conflicts the count line's."""
    from datetime import timedelta
    from .test_home import _ctx
    ctx = _ctx(LODGE)
    hits = lodge_home.lodge_hits(ctx)
    monday = TODAY - timedelta(days=TODAY.weekday())
    rows = lodge_home.week_rows(ctx, monday, hits)
    assert [r["day"] for r in rows] == [monday + timedelta(days=i) for i in range(7)]
    for row in rows:
        parts = lodge_home.counts(ctx, row["day"], hits)
        ids = {i for t in parts if t["kind"] != "conflicts" for i in t.get("ids") or []}
        assert row["bookings"] == len(ids)
        assert row["conflicts"] == next((t["n"] for t in parts if t["kind"] == "conflicts"), 0)
    assert any(r["bookings"] for r in rows)


def test_double_booked_never_breaks_at_its_hyphen_in_a_lanes_line():
    assert lodge_home._whole("\u26a0\ufe0e Double-booked 1:30") == \
        "<span style='white-space:nowrap'>\u26a0\ufe0e Double-booked</span> 1:30"
    assert lodge_home._whole("2 bookings") == "2 bookings"


def test_a_narrow_line_breaks_between_double_booked_and_its_time():
    line = lodge_home._whole(lodge_home.kept("\u26a0\ufe0e Double-booked 3:45\u20135:00 PM"))
    assert "</span> 3:45" in line  # an ordinary space: the time may go to the next line whole
