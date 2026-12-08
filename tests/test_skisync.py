"""Ski & Snowboard: Salesforce bookings lined up with the ski sheet (roundup/skisync.py).

Every name, lesson and booking here is invented.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from roundup import config as C
from roundup import rules, skisync
from roundup.sources import metabase
from roundup.views import calendar_view
from tests.conftest import MON, SAT, ev, events, person, staff_df

AM = (f"{MON} 09:00", f"{MON} 11:30")
PM = (f"{MON} 12:30", f"{MON} 15:00")
DAY = date(2026, 12, 7)


def lesson(who: str, half=AM, staff=("pat",), notes="", **kw) -> dict:
    """A lesson row as the ski sheet import writes it (participants are initials only)."""
    return ev(f"Ski lesson · {who}", half[0], half[1], source="ski_schedule", department="Ski & Snowboard",
              event_type="individual lesson", staff=list(staff), notes=notes, location="McGrath Mountain Center",
              **kw)


def offering(title="Ski & Snowboard Single Lesson", half=AM, capacity=3, left=2, waitlisted=None, **kw) -> dict:
    """A bookable lesson type as Salesforce lists it: spots and sign-ups, never an instructor."""
    return ev(title, half[0], half[1], source="portal", department="Ski & Snowboard", event_type="offering",
              capacity=capacity, booked=capacity - left, spots_remaining=left, waitlisted=waitlisted, **kw)


def day_of_lessons() -> pd.DataFrame:
    """Morning: one lesson, one booking. Afternoon: three people in two lessons (one with nobody
    teaching yet), four booked, so one booking isn't on the sheet."""
    return events(
        lesson("A.B."),
        lesson("C.D. & E.F.", PM, staff=("sam",)),
        lesson("G.H.", PM, staff=(), notes="NOT STAFFED"),
        offering(event_id="am"),
        offering(half=PM, capacity=3, left=-1, waitlisted=2, event_id="pm"),
        offering("Sample Snow Social Club", PM, capacity=10, left=4, event_id="club"),
        offering("Sample Lesson (cancelled)", PM, capacity=5, left=0, status="cancelled", event_id="gone"),
    )


def half(sync: pd.DataFrame, which: str) -> dict:
    return skisync.lookup(sync)[(DAY, which)]


def test_people_in_a_lesson_title():
    assert skisync.people_in("Ski lesson · A.B.") == 1
    assert skisync.people_in("Ski lesson · A.B. & C.D.") == 2
    assert skisync.people_in("Ski lesson") == 1  # a lesson the sheet names nobody on still counts


def test_half_of():
    assert skisync.half_of(pd.Timestamp(f"{MON} 09:00")) == "AM"
    assert skisync.half_of(pd.Timestamp(f"{MON} 12:30")) == "PM"


def test_build_lines_up_sheet_and_salesforce_by_half_day():
    sync = skisync.build(day_of_lessons())
    am, pm = half(sync, "AM"), half(sync, "PM")
    assert (am["lessons"], am["people"], am["open"], am["instructors"]) == (1, 1, 0, ["pat"])
    assert (am["offerings"], am["booked"], am["spots_left"], am["gap"]) == (1, 1, 2, 0)
    assert (pm["lessons"], pm["people"], pm["open"], pm["instructors"]) == (2, 3, 1, ["sam"])
    # The club and the cancelled offering stay out; the overbooked one counts as over, not as room.
    assert (pm["offerings"], pm["booked"], pm["spots_left"], pm["over"], pm["waitlisted"]) == (1, 4, 0, 1, 2)
    assert pm["gap"] == 1 and pm["offering_ids"] == ["pm"]


def test_compare_says_which_side_has_more():
    sync = skisync.build(day_of_lessons())
    assert skisync.compare(half(sync, "AM")) == ("ok", "Matches Salesforce")
    assert skisync.compare(half(sync, "PM")) == ("alert", "1 booked in Salesforce is not on the ski sheet")
    more = skisync.build(events(lesson("A.B."), lesson("C.D."), offering()))
    assert skisync.compare(half(more, "AM")) == ("note", "The sheet has 1 more than Salesforce")


def test_compare_when_one_side_has_nothing():
    only_salesforce = skisync.build(events(offering()))
    assert skisync.compare(half(only_salesforce, "AM"))[0] == "none"   # the sheet doesn't reach this day
    assert half(only_salesforce, "AM")["gap"] is None or pd.isna(half(only_salesforce, "AM")["gap"])
    only_sheet = skisync.build(events(lesson("A.B.")))
    assert skisync.compare(half(only_sheet, "AM")) == ("none", "Nothing in Salesforce for this half day")


def test_a_lesson_with_only_a_volunteer_still_needs_an_instructor():
    staff = staff_df(person("vol", role="volunteer"), person("pat"))
    sync = skisync.build(events(lesson("A.B.", staff=("vol",)), lesson("C.D.", staff=("pat", "vol"))), staff)
    am = half(sync, "AM")
    assert am["open"] == 1 and am["instructors"] == ["pat"]


def test_cancelled_lessons_are_not_counted():
    sync = skisync.build(events(lesson("A.B."), lesson("C.D.", status="cancelled"), offering(left=2)))
    assert half(sync, "AM")["lessons"] == 1 and half(sync, "AM")["gap"] == 0


def test_booked_text_reads_plainly():
    base = {"booked": 9, "spots_left": 5, "over": 0, "waitlisted": 0}
    assert skisync.booked_text(base) == "9 booked · 5 spots left"
    assert skisync.booked_text({**base, "spots_left": 1, "waitlisted": 2}) == "9 booked · 1 spot left · 2 waitlisted"
    assert skisync.booked_text({**base, "spots_left": 0}) == "9 booked · full"
    assert skisync.booked_text({**base, "spots_left": 0, "over": 1}) == "9 booked · full · overbooked by 1"
    # Spots are per lesson type: one can be over while another has room.
    assert skisync.booked_text({**base, "spots_left": 2, "over": 1}) == \
        "9 booked · 2 spots left · 1 over the limit in another lesson type"


def test_sheet_and_staffing_text():
    sync = skisync.build(day_of_lessons())
    assert skisync.sheet_text(half(sync, "PM")) == "3 people in 2 lessons"
    assert skisync.sheet_text(half(sync, "AM")) == "1 lesson"
    assert skisync.staffing_text(half(sync, "AM")) == "1 lesson on the ski sheet this morning, with an instructor."
    assert skisync.staffing_text(half(sync, "PM")) == \
        "2 lessons on the ski sheet this afternoon, 1 still needs an instructor."
    later = skisync.build(events(offering()))
    assert "doesn't reach" in skisync.staffing_text(half(later, "AM"))


def test_attention_flags_bookings_the_sheet_does_not_show():
    evs = day_of_lessons()
    items = skisync.attention(skisync.build(evs), evs)
    assert items == [{"event_id": "pm", "date": DAY, "title": "Ski & Snowboard lessons, PM",
                      "reason": "1 booked in Salesforce is not on the ski sheet"}]


def test_needs_attention_includes_the_ski_gap():
    out = rules.needs_attention(day_of_lessons())
    reasons = set(out["reason"])
    assert "1 booked in Salesforce is not on the ski sheet" in reasons
    assert "Lesson with no instructor on the ski schedule" in reasons
    assert "Overbooked by 1 in Salesforce" in reasons
    assert list(out["date"]) == sorted(out["date"])


def test_duplicate_ids_are_the_salesforce_copies_on_sheet_days():
    next_week = (f"{SAT} 09:00", f"{SAT} 11:30")
    evs = events(lesson("A.B."), offering(event_id="same-day"), offering(half=next_week, event_id="later"),
                 offering("Sample Snow Social Club", event_id="club"),
                 ev("Sample Team Training", AM[0], AM[1], source="portal", department="Competition",
                    event_type="offering", event_id="comp"))
    # Only the lesson offering on the day the sheet covers is the same booking seen twice.
    assert skisync.duplicate_ids(evs) == {"same-day"}
    assert skisync.duplicate_ids(events(offering())) == set()   # no sheet, nothing to fold


def test_key_for_ignores_everything_else():
    recs = events(lesson("A.B."), offering(), ev("AR - Sample Group")).to_dict("records")
    assert [skisync.key_for(r) for r in recs] == [(DAY, "AM"), (DAY, "AM"), None]


# ---------------------------------------------------------------------------
# Salesforce offerings (roundup/sources/metabase.py)
# ---------------------------------------------------------------------------
def _offering_row(**kw) -> dict:
    row = {"id": "a0X9", "class_name": "Ski & Snowboard Single Lesson", "program_c": "Ski & Snowboard",
           "start_date_c": "2026-12-12T00:00:00Z", "start_time_c": "09:00:00.000Z", "duration_mins_c": "150",
           "total_spots_available_c": "6", "spots_remaining": "2"}
    row.update(kw)
    return row


def test_cancelled_bookings_do_not_cancel_the_offering():
    got = metabase.parse_offering(_offering_row(cancelled_c="2.0"))
    assert got["status"] == "confirmed" and "2 bookings cancelled" in got["notes"]
    assert metabase.parse_offering(_offering_row(cancelled_c="1"))["notes"] == "1 booking cancelled"


def test_cxl_name_means_cancelled():
    got = metabase.parse_offering(_offering_row(class_name="CXL Sample Alpine Team Clinic", program_c="Competition"))
    assert got["status"] == "cancelled" and got["parse_confidence"] == "medium"
    assert metabase.CXL_NOTE in got["notes"]
    # A name that only contains the letters isn't a cancellation.
    assert metabase.parse_offering(_offering_row(class_name="Excel Sample Clinic"))["status"] == "confirmed"


def test_waitlist_is_read():
    got = metabase.parse_offering(_offering_row(waitlisted_c="3.0"))
    assert got["waitlisted"] == 3 and "3 waitlisted" in got["notes"]
    assert metabase.parse_offering(_offering_row())["waitlisted"] is None


def test_staff_never_come_from_salesforce():
    got = metabase.parse_offering(_offering_row(staff_c="0.0", expected_staff_c=""))
    assert got["staff"] == []


def test_ski_lessons_listed_at_the_organization_run_at_the_mountain():
    got = metabase.parse_offering(_offering_row(location_name=C.ORG_NAME))
    assert got["location"] == C.PROGRAMS["SKI"]["location"] != C.ORG_NAME
    assert metabase.offering_location("Sample Resort", C.PROGRAMS["SKI"]) == "Sample Resort"


# ---------------------------------------------------------------------------
# Calendar: several events at the same time show as one counted block
# ---------------------------------------------------------------------------
def _cal_records(*rows: dict) -> list[dict]:
    return events(*rows).assign(cal="ski").to_dict("records")


def test_calendar_groups_same_time_events():
    recs = _cal_records(lesson("A.B."), lesson("C.D."), lesson("E.F."), lesson("G.H.", PM),
                        lesson("I.J.", status="cancelled"))
    singles, blocks = calendar_view.grouped_events(recs, 3)
    assert len(blocks) == 1 and len(blocks[0]["events"]) == 3
    assert blocks[0]["start"] == pd.Timestamp(AM[0]) and blocks[0]["cal"] == "ski"
    # The afternoon lesson and the cancelled one stay as they are.
    assert sorted(e["title"] for e in singles) == ["Ski lesson · G.H.", "Ski lesson · I.J."]
    assert calendar_view.grouped_events(recs, None) == (recs, [])   # Agenda lists every event


def test_calendar_groups_lodge_rooms_by_night():
    def stay(room: str, first: str, last: str) -> dict:
        return ev(f"Lodge Room {room} – Sample stay", first, last, all_day=True, source="lodge", department="Lodge",
                  event_type="lodge stay", rooms=[f"Lodge Room {room}"])

    recs = events(stay("101", "2026-12-07", "2026-12-10"), stay("102", "2026-12-07", "2026-12-09"),
                  stay("103", "2026-12-08", "2026-12-09")).assign(cal="lodge").to_dict("records")
    singles, blocks = calendar_view.grouped_events(recs, 3, date(2026, 12, 7), date(2026, 12, 13))
    assert singles == []
    assert [(b["start"].day, len(b["events"]), b["label"]) for b in blocks] == [
        (7, 2, "2 lodge rooms"), (8, 3, "3 lodge rooms"), (9, 1, "1 lodge room")]
    # Fewer rooms than the threshold on every night: the stays keep their own bars.
    singles, blocks = calendar_view.grouped_events(recs[:2], 3, date(2026, 12, 7), date(2026, 12, 13))
    assert len(singles) == 2 and blocks == []
