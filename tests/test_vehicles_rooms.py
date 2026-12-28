"""Vehicles & rooms (views/resources.py on roundup/places.py): rooms and vehicles that fit come first, "Is it free?"
answers in one sentence, Lodge & operations moves a booking itself (published at once, with Undo), and the page opens
on what to fix this week, with no Altair chart and no red fill.

Invented rooms, vehicles and bookings; the page runs on the committed sample."""
from __future__ import annotations

import re
from datetime import date, datetime

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, places, store, ui
from roundup.store import NotAllowed, Store
from roundup.views import resources as page

from .conftest import ev, events, resources_df
from .test_pages import errors, open_as

LODGE, GROUPS, PM, LEAD = "Lodge & operations", "Group reservations", "Program manager", "Leadership"
THU = "2026-12-10"


def _places() -> pd.DataFrame:
    """Two rooms, a room only meetings use, a lodge room, two vans, a bus and a trailer (all invented)."""
    return resources_df(("MPR2", "MPR2", "room"), ("MPR3", "MPR3", "room"), ("Board Room", "Board Room", "room"),
                        ("Lodge Room 101", "Lodge Room 101", "lodge room"), ("V03", "Van 03", "vehicle"),
                        ("V12", "Van 12", "vehicle"), ("B05", "Bus 05", "vehicle"), ("TR03", "Trailer 03", "vehicle"))


def _ids(found: list[dict]) -> list[str]:
    return [r["value"] for r in found]


# ---------------------------------------------------------------------------
# a. Rooms that fit: never a lodge room or a meetings-only room for a program; the room it uses most first
# ---------------------------------------------------------------------------
def test_rooms_for_an_archery_group_leave_out_lodge_and_meeting_rooms_and_put_its_usual_room_first():
    evs = events(ev("AR - Morning Group", start="2026-12-07 09:00", end="2026-12-07 10:00", rooms=["MPR3"]),
                 ev("AR - Morning Group", start="2026-12-08 09:00", end="2026-12-08 10:00", rooms=["MPR3"]),
                 ev("AR - Other Group", start="2026-12-08 13:00", end="2026-12-08 14:00", rooms=["MPR2"]),
                 ev("Staff meeting", start="2026-12-08 09:00", end="2026-12-08 10:00", rooms=["Board Room"],
                    event_type="meeting", code=""),
                 ev("Staff meeting", start="2026-12-09 09:00", end="2026-12-09 10:00", rooms=["Board Room"],
                    event_type="meeting", code=""))
    group = ev("AR - Sample Group", start=f"{THU} 12:45", end=f"{THU} 14:00")
    every = list(_places()["resource_id"])
    ranked = places.rank_rooms(group, _places(), evs, free_ids=every)
    assert ranked and ranked[0]["value"] == "MPR3", ranked
    assert "used it 2 times" in ranked[0]["why"]
    assert "Lodge Room 101" not in _ids(ranked) and "Board Room" not in _ids(ranked)
    left = {r["value"]: r["why"] for r in places.left_out_rooms(group, _places(), evs, free_ids=every)}
    assert left["Board Room"] == places.LEFT_MEETINGS and left["Lodge Room 101"] == places.LEFT_LODGE


# ---------------------------------------------------------------------------
# b. Vehicles that fit: the same kind first, never a trailer
# ---------------------------------------------------------------------------
def test_vehicles_for_a_van_put_vans_first_and_never_a_trailer():
    trip = ev("V03- Sample transport", start=f"{THU} 09:00", end=f"{THU} 11:00", vehicles=["V03"], booked=10)
    every = list(_places()["resource_id"])
    ranked = places.rank_vehicles(trip, _places(), free_ids=every, instead="V03")
    assert _ids(ranked) == ["V12", "B05"], ranked
    assert ranked[0]["why"].startswith("12 seats")
    assert "TR03" not in _ids(ranked)
    assert places.seats("Van 03") == 12 and places.seats("Trailer 03") == 0 and places.seats("Golf cart") is None


# ---------------------------------------------------------------------------
# c. "Is it free?" in one sentence
# ---------------------------------------------------------------------------
def test_is_it_free_answers_in_one_sentence_naming_the_other_van():
    evs = events(ev("V12- Sample pickup", start=f"{THU} 08:30", end=f"{THU} 12:00", vehicles=["V12"]))
    start, end = datetime(2026, 12, 10, 9, 0), datetime(2026, 12, 10, 11, 0)
    assert places.free_sentence("Van 03", start, end, evs, _places()) == \
        "Van 03 is free Thu 9:00–11:00 AM; the other 12-seat van is busy then."
    assert places.free_sentence("Any 12-seat van", start, end, evs, _places()).startswith("Van 03 is free")
    assert "Any 12-seat van" in places.targets(_places()) and "Trailer 03" not in places.targets(_places())


# ---------------------------------------------------------------------------
# d, e. Lodge & operations moves a booking itself, published at once, and Undo takes it back
# ---------------------------------------------------------------------------
def _fresh() -> Store:
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def test_lodge_moves_a_booking_published_at_once_and_undo_takes_it_back():
    db = _fresh()
    before = db.version()
    row_id = db.move_place(LODGE, "e-bus", "vehicle", "V12", "B05", summary="Sample pickup from Bus 05 to Van 12")
    row = db.get("assignments", row_id)
    assert (row["kind"], row["value"], row["replaces"], row["status"]) == ("vehicle", "V12", "B05", store.PUBLISHED)
    assert db.version() > before
    log = db.rows("audit_log").iloc[-1]
    assert log["role"] == LODGE and "Moved Sample pickup" in str(log["summary"])
    saved = store.saved_row(row)
    assert db.remove("assignments", row_id, LODGE, "Undid the move", expect=saved)  # Undo
    assert db.get("assignments", row_id) is None


def test_lodge_sees_undo_on_its_own_move_in_your_changes_and_it_works():
    """G18/G33: Your changes offers Undo on a room or vehicle move Lodge & operations made (changes.may_undo is the
    store's own test, store.undo_refusal's _moves_a_place), and Undo takes the move back."""
    from roundup import changes
    from roundup.views import changes_view
    db = _fresh()
    row_id = db.move_place(LODGE, "e-bus", "vehicle", "V12", "B05", summary="Sample pickup from Bus 05 to Van 12")
    log = changes.attach(db.rows("audit_log"), {t: db.rows(t) for t in changes_view.READ_TABLES})
    [line] = changes.lines(changes.mine(log, role=LODGE))
    assert line["undo"] and changes.may_undo(line, LODGE)
    kind, value = line["undo"]
    (db.undo_batch(LODGE, str(value)) if kind == "batch" else db.undo(LODGE, int(value)))
    assert db.get("assignments", row_id) is None


def test_lodge_moves_only_rooms_and_vehicles():
    db = _fresh()
    with pytest.raises(NotAllowed, match=re.escape(store.PLACES_ONLY)):
        db.move_place(LODGE, "e-lesson", "staff", "ash-ridge")
    staff = db.add("assignments", PM, "Assigned someone", event_id="e-lesson", kind="staff", value="ash-ridge",
                   status=store.PUBLISHED)
    with pytest.raises(NotAllowed, match=re.escape(store.PLACES_ONLY)):  # nor take a person off with Undo
        db.remove("assignments", staff, LODGE, "Took someone off")


# ---------------------------------------------------------------------------
# g, h. The page: To fix this week first, no Altair chart, no builder's note, never the No instructor fill
# ---------------------------------------------------------------------------
TODAY = date(2026, 12, 12)            # Sat: Bus 05 is double-booked from 9:30 AM
NOW = datetime(2026, 12, 12, 7, 0)


@pytest.fixture
def pinned(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    yield
    store.reset_demo_store()


def _sections(at) -> list[str]:
    found = []
    for m in at.markdown:
        found += [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<h2[^>]*>(.*?)</h2>", m.value, flags=re.S)]
    return found


def _words(at) -> str:
    return " ".join(m.value for m in at.markdown)


def test_the_page_opens_on_to_fix_this_week_with_a_card_per_double_booking(monkeypatch, pinned):
    at = open_as(monkeypatch, "resources", LODGE)
    assert not errors(at), errors(at)
    heads = _sections(at)
    assert heads and heads[0].startswith(page.FIX_HEAD), heads
    words = _words(at)
    assert "Bus 05" in words and "Double-booked" in words
    labels = [b.label for b in at.button]
    assert "Find another vehicle" in labels, labels
    assert not at.get("arrow_vega_lite_chart") and not at.get("vega_lite_chart")
    assert "Horses and bike fleets appear" not in words
    assert "Is it free?" in heads and any(h.endswith("by hour") for h in heads)


def test_other_roles_see_who_fixes_it(monkeypatch, pinned):
    at = open_as(monkeypatch, "resources", GROUPS)
    assert not errors(at), errors(at)
    assert "Find another vehicle" not in [b.label for b in at.button]
    assert page.LODGE_FIXES in [c.value for c in at.caption]


def test_no_closed_or_double_booked_bar_gets_the_no_instructor_fill():
    css = page.DAY_CSS
    bar = re.search(r"\.rb-res-day \.rb-lg-bar \{(.*?)\}", css, flags=re.S).group(1)
    closed = re.search(r"\.rb-res-day \.rb-lg-bar\.rb-lg-closed \{(.*?)\}", css, flags=re.S).group(1)
    for rule in (bar, closed):
        assert "no_instructor" not in rule and "st-" not in rule.replace("!important", "")
    assert "!important" in bar  # wins over the status fill a lane's bar carries (rb-st-no_instructor and the rest)
    assert "no_instructor" not in css


def test_lodges_details_on_a_double_booked_vehicle_offer_another_vehicle_and_nothing_else(monkeypatch, pinned):
    """Details as Lodge & operations on a double-booked vehicle's booking: "Find another vehicle", opening "Another
    room or vehicle" with "Move it to …" on each pick; never "Assign someone or something", "Change this booking",
    an offer or "Mark … out", which are the roles that assign. Its menu puts Vehicles & rooms first under Fix."""
    from roundup.views import fill
    assert ui.MENUS[LODGE][1] == ("Fix", ["resources", "conflicts"])
    db = Store.open("sample")
    _, hits, _, _ = ui.load_planned("sample", LODGE, db)
    hits = hits[(hits["rule_id"] == "vehicle_double_booked") & (hits["severity"] == "conflict")
                & (pd.to_datetime(hits["date"]).dt.date == TODAY)]
    assert len(hits), "the sample's Saturday has a double-booked vehicle"
    eid = str(list(hits.iloc[0]["event_ids"])[-1])
    at = open_as(monkeypatch, "resources", LODGE, _rb_dialog={"ids": [eid], "page": "resources", "heading": ""})
    assert not errors(at), errors(at)
    [box] = at.get("dialog")
    labels = [b.label for b in box.button]
    assert "Find another vehicle" in labels, labels
    assert not {"Assign someone or something", "Change this booking", "Find an instructor"} & set(labels), labels
    links = [p.proto.label for p in box.get("page_link")]
    assert not [w for w in links if w.startswith("Mark ") or w.startswith("Offer this shift")], links
    [go] = [b for b in box.button if b.label == "Find another vehicle"]
    at = go.click().run()
    assert not errors(at), errors(at)
    [box] = at.get("dialog")
    assert box.proto.dialog.title == fill.MOVE_TITLE
    moves = [b.label for b in box.button if b.label.startswith("Move it to ")]
    assert moves, [b.label for b in box.button]
    assert not [b.label for b in box.button if b.label in ("Assign and publish", "Save as a draft")]
