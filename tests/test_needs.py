"""Phase 2's read-only wins: open needs, who's free, Salesforce vs the Adventure Schedule, the time-block
overlay and each source's "as of". Invented data only."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from roundup import calendars, data, ics, needs, overlay, reconcile
from roundup.salesforce.gateway import SourceStatus

from .conftest import WED, ev, events, person, staff_df


# ---------------------------------------------------------------------------
# Open needs
# ---------------------------------------------------------------------------
def test_needs_of_each_kind():
    df = events(
        ev("AR - Demo Group", notes="NOT STAFFED | Staff: TBD", event_id="red"),
        ev("Ski lesson · A.B.", source="ski_schedule", notes="NOT STAFFED: needs an instructor", event_id="ski"),
        ev("Climbing class", source="portal", staff_expected=2, staff_assigned=1, event_id="sf"),
        ev("Private lesson · C.D.", source="equestrian_schedule", notes="Volunteers: 2 needed", booked=2,
           equipment=["Dusty"], event_id="eq"),
        ev("Group lesson", source="equestrian_schedule", notes="Volunteer roles: Leader (1 of 1 filled)", booked=1,
           equipment=["Pepper"], event_id="eq-ok"),
        ev("CY - Covered", event_id="ok"),
    )
    found = needs.open_needs(df)
    got = {(r["event_id"], r["kind"], r["count"]) for r in found.to_dict("records")}
    assert got == {("red", "staff", 1), ("ski", "instructor", 1), ("sf", "staff", 1),
                   ("eq", "volunteers", 2), ("eq", "horse", 1)}
    assert needs.counts(found) == {"instructor": 1, "staff": 2, "horse": 1, "volunteers": 1}
    assert needs.phrase("staff", 1) == "1 needs staff" and needs.phrase("volunteers", 3) == "3 need volunteers"


def test_cancelled_and_out_of_range_needs_are_left_out():
    df = events(ev("AR - Gone", notes="NOT STAFFED", status="cancelled"),
                ev("AR - Later", notes="NOT STAFFED", start="2026-12-20 09:00", end="2026-12-20 10:00"))
    assert needs.open_needs(df).shape[0] == 1
    assert needs.open_needs(df, date(2026, 12, 9), date(2026, 12, 9)).empty


def test_needs_never_name_volunteers():
    df = events(ev("EAL", source="equestrian_schedule", notes="Volunteers: 1 needed", event_id="v"))
    assert needs.open_needs(df).iloc[0]["detail"] == "1 more volunteer needed"


# ---------------------------------------------------------------------------
# Who's free
# ---------------------------------------------------------------------------
def test_who_is_free_puts_people_at_work_first_and_skips_the_busy():
    staff = staff_df(person("ana"), person("ben"), person("cal"), person("dee", role="volunteer"))
    df = events(
        ev("Staff shift", event_type="staff shift", staff=["ana"], start=f"{WED} 08:00", end=f"{WED} 16:00"),
        ev("AR - Busy", staff=["ben"], start=f"{WED} 10:00", end=f"{WED} 12:00"),
        ev("CY - Later", staff=["cal"], start=f"{WED} 13:00", end=f"{WED} 14:00"),
    )
    free = needs.who_is_free(df, staff, pd.Timestamp(f"{WED} 10:30"), pd.Timestamp(f"{WED} 11:45"))
    assert list(free["staff_id"]) == ["ana", "cal"]  # ben is teaching; volunteers aren't staff
    assert free.iloc[0]["status"] == needs.AT_WORK and free.iloc[1]["status"] == needs.BETWEEN
    assert free.iloc[1]["after"].startswith("CY - Later at 1:00")


def test_who_is_free_respects_the_program_pool():
    staff = staff_df(person("ana"), person("eq1", department="Equestrian"))
    free = needs.who_is_free(events(ev("x", staff=[])), staff, pd.Timestamp(f"{WED} 09:00"),
                             pd.Timestamp(f"{WED} 10:00"), code="EAL")
    assert list(free["staff_id"]) == ["eq1"]


# ---------------------------------------------------------------------------
# Salesforce vs the Adventure Schedule
# ---------------------------------------------------------------------------
def _cal(title, start, end, **kw):
    return ev(title, start=start, end=end, calendar="Adventure Schedule", event_type="session", **kw)


def _sf(title, start, end, booked=3, **kw):
    return ev(title, start=start, end=end, source="portal", event_type="offering", calendar="Salesforce",
              program_code=kw.pop("code", "IC"), booked=booked, capacity=8, **kw)


def test_reconcile_finds_both_directions():
    df = events(
        _cal("IC - Winter Session", f"{WED} 15:30", f"{WED} 17:15", event_id="cal-ok"),
        _sf("Indoor Climbing - Winter Session", f"{WED} 15:45", f"{WED} 17:00", event_id="sf-ok"),
        _cal("PB - Winter Session", "2026-12-10 15:30", "2026-12-10 17:15", event_id="cal-only"),
        _sf("Pickleball - Winter Session", "2026-12-10 10:30", "2026-12-10 11:45", code="PB", event_id="sf-only"),
        _sf("Archery - quiet", "2026-12-10 09:00", "2026-12-10 10:15", code="AR", booked=0, event_id="sf-empty"),
        ev("CY - Day group", start="2026-12-10 12:45", end="2026-12-10 14:00", calendar="Adventure Schedule",
           event_id="group"),  # day groups aren't sold in Salesforce: never "calendar only"
    )
    found = reconcile.build(df)
    assert list(found["event_id"]) == ["sf-only", "sf-empty", "cal-only"]  # sign-ups and no staff first
    assert found.iloc[0]["kind"] == reconcile.SF_ONLY and "3 signed up" in found.iloc[0]["message"]
    assert reconcile.summary(found) == {"sf_only": 2, "sf_only_booked": 1, "cal_only": 1}


def test_reconcile_compares_only_days_both_sides_cover():
    df = events(_cal("IC - Session", f"{WED} 15:30", f"{WED} 17:15"),
                _sf("Indoor Climbing", f"{WED} 15:45", f"{WED} 17:00"),
                _cal("IC - Session", "2027-03-01 15:30", "2027-03-01 17:15"))  # past Salesforce's last day
    assert reconcile.build(df).empty


def test_reconcile_leaves_ski_to_skisync():
    df = events(_cal("IC - Session", f"{WED} 15:30", f"{WED} 17:15"),
                _sf("Ski & Snowboard Single Lesson", f"{WED} 09:00", f"{WED} 11:30", code="SKI"))
    assert reconcile.build(df).empty


def test_sample_data_plants_one_of_each(sample_snapshot):
    found = reconcile.build(sample_snapshot.events)
    assert reconcile.summary(found) == {"sf_only": 1, "sf_only_booked": 1, "cal_only": 1}


# ---------------------------------------------------------------------------
# The time-block overlay
# ---------------------------------------------------------------------------
def _with_cal(df):
    return calendars.assign(df)


def test_overlay_puts_each_program_in_its_lesson_block():
    df = _with_cal(events(
        ev("AR - Early Birds", start=f"{WED} 08:45", end=f"{WED} 10:30", buffer_before_min=15, event_id="a"),
        ev("CY - Lunch Bunch", start=f"{WED} 12:45", end=f"{WED} 14:00", event_id="b"),
        ev("PB - Night", start=f"{WED} 21:45", end=f"{WED} 22:30", event_id="c"),
    ))
    o = overlay.build(df, date(2026, 12, 9))
    placed = {it.ids[0]: b for _, row in o["rows"] for b, items in row.items() for it in items}
    assert placed == {"a": "b0", "b": "b2", "c": "evening"}  # set-up time doesn't move a program earlier


def test_overlay_counts_a_busy_calendar_and_shows_needs_in_words():
    rows = [ev(f"Ski lesson · {chr(65 + i)}.Z.", source="ski_schedule", program_code="SKI", event_type="individual lesson",
               start=f"{WED} 09:00", end=f"{WED} 11:30", department="Ski & Snowboard", calendar="Ski & Snowboard schedule",
               notes="NOT STAFFED: needs an instructor" if i == 0 else "", event_id=f"s{i}") for i in range(5)]
    o = overlay.build(_with_cal(events(*rows)), date(2026, 12, 9))
    (_, row), = o["rows"]
    (item,) = row["b0"]
    assert item.counted and item.text == "5 lessons" and len(item.ids) == 5
    assert item.small == "1 needs an instructor"


def test_overlay_shows_a_salesforce_class_once_with_its_sign_ups():
    df = _with_cal(events(
        _cal("IC - Winter Session", f"{WED} 15:30", f"{WED} 17:15", event_id="cal", staff=["ana", "ben"]),
        _sf("Indoor Climbing - Winter Session", f"{WED} 15:45", f"{WED} 17:00", booked=5, event_id="sf"),
        _sf("Pickleball - Winter Session", f"{WED} 10:30", f"{WED} 11:45", code="PB", event_id="lonely"),
    ))
    items = [it for _, row in overlay.build(df, date(2026, 12, 9))["rows"] for its in row.values() for it in its]
    pair = next(it for it in items if "cal" in it.ids)
    assert pair.ids == ["cal", "sf"] and pair.small == "2 staff · 5 of 8 signed up"
    lonely = next(it for it in items if "lonely" in it.ids)
    assert "not on the Adventure Schedule" in lonely.needs


# ---------------------------------------------------------------------------
# Each source's "as of"
# ---------------------------------------------------------------------------
def test_source_times_mark_stale_and_failed_sources_in_real_mode(tmp_path):
    snap = data.Snapshot("real", tmp_path, events(), staff_df(), pd.DataFrame(), refreshed_at="2026-12-09T07:00",
                         salesforce={"offerings": SourceStatus("offerings", "Salesforce offerings",
                                                               "2026-12-15T06:00", False, 4, "Salesforce was busy"),
                                     "group_estimates": SourceStatus("group_estimates", "Group estimates",
                                                                     "2026-12-15T06:00", True, 3, "")},
                         ski_imported_at="2026-12-15T05:00")
    times = {s.key: s for s in data.source_times(snap, now=datetime(2026, 12, 15, 9, 0))}
    assert times["outlook"].stale and not times["sf:group_estimates"].stale
    assert not times["sf:offerings"].ok and times["sf:offerings"].note == "Salesforce was busy"
    assert not times["ski"].stale and times["equestrian"].as_of == ""


def test_sample_sources_are_never_stale(sample_snapshot):
    assert not any(s.stale for s in data.source_times(sample_snapshot, now=datetime(2030, 1, 1)))


# ---------------------------------------------------------------------------
# Equipment on the invite
# ---------------------------------------------------------------------------
def test_ics_lists_vehicles_and_equipment():
    text = ics.to_ics(events(ev("AR - Trip", vehicles=["B05"], equipment=["BIKE-ADAPT"]),
                             ev("Private lesson", source="equestrian_schedule", equipment=["Dusty"])))
    text = text.replace("\r\n ", "")  # unfold long lines
    assert "Vehicles: B05" in text and "Equipment: BIKE-ADAPT" in text and "Horses: Dusty" in text
