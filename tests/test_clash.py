"""A conflict drawn (roundup/clash.py, views/clash_view.py): every rule has a kind, a person on two bookings is one lane
with two clashing bars, a phone gets the clash as a short list, and a block over its limit names the booking to
move without "lowest-priority". Invented names and bookings only."""
from __future__ import annotations

from datetime import date

import pandas as pd

from roundup import clash, rules
from roundup.views import clash_view
from tests.conftest import ev, events

NAMES = {"pat-ember": "Pat Ember", "sky-larch": "Sky Larch"}


def _by_id(df: pd.DataFrame) -> dict:
    return {e["event_id"]: e for e in df.to_dict("records")}


def _hit(rule_id: str, ids, subject: str = "", severity: str = "conflict", message: str = "") -> dict:
    return {"key": f"{rule_id}-{'-'.join(ids)}", "rule_id": rule_id, "rule": rules.RULE_NAMES.get(rule_id, rule_id),
            "date": date(2026, 12, 9), "event_ids": list(ids), "subject": subject, "message": message,
            "recommendation": "", "request_only": False, "severity": severity, "approved_by": ""}


def test_every_rule_has_a_kind():
    """a. Every rules.RULE_NAMES id is in clash.KIND_OF, under one of the seven kinds a rule's own hits are."""
    assert set(rules.RULE_NAMES) <= set(clash.KIND_OF)
    assert set(clash.KIND_OF.values()) <= set(clash.RULE_KINDS)
    assert [k for k, _ in clash.KINDS] == ["people", "block", "hours", "places", "horses", "time", "other", "checks",
                                           "fine", "waiting"]
    assert clash.KIND_OF["staff_double_booked"] == "people" and clash.KIND_OF["block_capacity"] == "block"
    assert clash.KIND_OF["room_double_booked"] == clash.KIND_OF["vehicle_double_booked"] == "places"
    assert clash.KIND_OF["room_closed"] == clash.KIND_OF["equipment_pool"] == "places"
    assert clash.KIND_OF["horse_unavailable"] == "horses" and clash.KIND_OF["time_blocks"] == "hours"
    assert clash.KIND_OF["weekly_hours"] == clash.KIND_OF["days_off"] == clash.KIND_OF["on_time_off"] == "time"


def test_a_hits_kind_follows_its_severity_and_whose_it_is():
    hit = _hit("staff_double_booked", ["a", "b"], "Pat Ember")
    assert clash.kind_of(hit, True) == "people"
    assert clash.kind_of(hit, False) == "waiting"
    assert clash.kind_of({**hit, "severity": "check"}, True) == "checks"
    assert clash.kind_of({**hit, "severity": "approved"}, False) == "fine"
    assert clash.kind_of({**hit, "severity": "cleared"}, True) == "fine"


def test_a_person_on_two_bookings_is_one_lane_with_two_clashing_bars():
    """b. One lane for the person, a bar per booking, both clashing; the short list names them both."""
    df = events(ev("AR - Sample Group", start="2026-12-09 12:45", end="2026-12-09 14:00", staff=["pat-ember"],
                   event_id="ar", code="AR"),
                ev("CY - Sample Club", start="2026-12-09 12:45", end="2026-12-09 14:15", staff=["pat-ember"],
                   event_id="cy", code="CY"))
    df["program_code"] = ["AR", "CY"]
    hit = _hit("staff_double_booked", ["ar", "cy"], "Pat Ember")
    c = clash.clash_of(hit, _by_id(df), NAMES)
    assert [(ln.label, ln.kind) for ln in c.lanes] == [("Pat E.", "person")]
    assert len(c.bars) == 2 and all(b.clashing and b.lane == "person" for b in c.bars)
    assert clash.short_list(c) == ["Pat E.: Archery · Sample Group 12:45–2:00 PM and Cycling · Sample Club "
                                   "12:45–2:15 PM"]
    assert clash.what_words(hit, _by_id(df), NAMES) == "Pat E. on two lessons"
    assert clash.when_words(hit, _by_id(df)) == "Wed 12:45 PM"


def test_a_volunteer_is_never_named():
    df = events(ev("AR - Sample Group", staff=["vol-1"], event_id="a"), ev("CY - Club", staff=["vol-1"], event_id="b"))
    hit = _hit("staff_double_booked", ["a", "b"], "Wren Volunteer")
    c = clash.clash_of(hit, _by_id(df), NAMES)  # names leave volunteers out
    assert c.lanes[0].label == "Someone" and "Wren" not in " ".join(clash.short_list(c))
    assert "Wren" not in clash.what_words(hit, _by_id(df), NAMES)


def test_a_block_over_its_limit_names_the_last_booking_and_never_says_lowest_priority():
    """c. block_capacity's headline moves the last booking in keep order, in Home's words."""
    df = events(ev("TB - Sample Group", start="2026-12-09 10:30", end="2026-12-09 11:45", event_id="tb", code="TB"),
                ev("IC - Sample Troop", start="2026-12-09 10:30", end="2026-12-09 11:45", event_id="ic", code="IC"),
                ev("PB - Winter Session", start="2026-12-09 10:30", end="2026-12-09 11:45", event_id="pb", code="PB"))
    df["program_code"] = ["TB", "IC", "PB"]
    hit = _hit("block_capacity", ["tb", "ic", "pb"], "10:30–11:45 AM",
               message="3 programs in the 10:30–11:45 AM block on Wed Dec 9; the Winter limit is 2.")
    hit["recommendation"] = "Move the lowest-priority booking: “PB - Winter Session”."
    head = clash.headline(hit, _by_id(df))
    assert "lowest-priority" not in head
    assert head == "Move “Pickleball · Winter Session” to another time: it comes last in booking order."
    c = clash.clash_of(hit, _by_id(df), NAMES)
    assert len(c.lanes) == 3 and c.limit == "At most 2 programs in this block"
    assert [b.clashing for b in c.bars] == [False, False, True]  # the one past the limit
    assert c.window[0].hour == 10 and c.window[0].minute == 30
    # Every other rule keeps rules.headline's words, its bookings named (Wave 22).
    other = _hit("room_double_booked", ["tb", "ic"], "MPR1")
    assert clash.headline(other, _by_id(df)) == rules.headline(other, _by_id(df))
    over = _hit("time_blocks", ["ic"])
    assert rules.headline(over, _by_id(df)) == "Move “IC - Sample Troop” inside its time block"
    assert clash.headline(over, _by_id(df)) == "Move “Indoor Climbing · Sample Troop” inside its time block"


def test_a_week_rule_is_a_lane_a_day_with_the_persons_bookings():
    df = events(ev("AR - Monday", start="2026-12-07 09:00", end="2026-12-07 17:00", staff=["pat-ember"], event_id="m"),
                ev("AR - Tuesday", start="2026-12-08 09:00", end="2026-12-08 17:00", staff=["pat-ember"],
                   event_id="t"))
    hit = {**_hit("weekly_hours", [], "Pat Ember", message="Pat Ember is scheduled 44 h in the week of Dec 7; "
                                                           "limit 40 h."), "date": date(2026, 12, 7)}
    c = clash.clash_of(hit, _by_id(df), NAMES)
    assert c.weekly and len(c.lanes) == 7 and c.lanes[0].label == "Mon Dec 7"
    assert {b.event_id for b in c.bars} == {"m", "t"}
    assert c.limit == "Pat E.: at most 40 hours a week"
    html = clash_view.strip(c)
    assert "Day off" in html  # the days with nothing booked


def test_the_strip_draws_clashing_bars_dashed_and_each_opens_details():
    df = events(ev("V - Sample Trip", start="2026-12-09 08:00", end="2026-12-09 10:45", event_id="v1", vehicles=["B05"]),
                ev("V - Sample Pickup", start="2026-12-09 09:30", end="2026-12-09 11:00", event_id="v2",
                   vehicles=["B05"]))
    hit = _hit("vehicle_double_booked", ["v1", "v2"], "Bus 05")
    c = clash.clash_of(hit, _by_id(df), NAMES)
    assert [(ln.label, ln.kind) for ln in c.lanes] == [("Bus 05", "vehicle")]
    html = clash_view.strip(c)
    assert html.count('class="rb-cl-bar rb-cl-clash"') == 2 and html.count("data-rb-open") == 4  # bar and words
    assert "rb-sr" in html and "The clash: Bus 05:" in html  # an alt line for screen readers
    css = clash_view.css(c)
    assert "--st-conflict-border" in css and "dashed" in css and "C75B12" not in css.upper()
    phone = clash_view.strip(c, phone=True)
    assert phone.startswith('<ul class="rb-cl-list"') and "Bus 05:" in phone and "rb-dp-grid" not in phone


def test_a_vans_trip_is_named_in_words_on_the_strip():
    """Wave 17: a van's own trip ("V12- School field trip", event_type vehicle) reads as Home and Details name it,
    "Van 12 · School field trip", on its bar and in the short list, beside the program it clashes with."""
    df = events(ev("V12- Sample field trip", start="2026-12-09 08:00", end="2026-12-09 15:00", event_id="trip",
                   event_type="vehicle", code="", vehicles=["V12"]),
                ev("SS - Sample Snowshoe Group", start="2026-12-09 09:00", end="2026-12-09 10:15", event_id="ss",
                   code="SS", vehicles=["V12"]))
    hit = _hit("vehicle_double_booked", ["trip", "ss"], "Van 12")
    c = clash.clash_of(hit, _by_id(df), NAMES)
    said = " ".join(clash.short_list(c)) + clash_view.strip(c)
    assert "Van 12 · Sample field trip" in said and "Snowshoeing · Sample Snowshoe Group" in said
    assert "V12-" not in said and "SS - " not in said
