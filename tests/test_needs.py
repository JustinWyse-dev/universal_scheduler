"""Phase 2's read-only wins: open needs, who's free, Salesforce vs the Adventure Schedule, the time-block
overlay and each source's "as of"; and the Open needs page itself (its ranges, one list of volunteer spots,
assigning from Who's free, the booking behind a pop-up, where data stops). Invented data only: the page
runs on the invented sample, with data/raw/ pointed at an empty folder and the clock pinned."""
from __future__ import annotations

import html
import re
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import away, calendars, data, ics, needs, overlay, people, planning, reconcile, rules, skiseason, ui
from roundup import config as C
from roundup.salesforce.gateway import SourceStatus

from .conftest import WED, ev, events, person, staff_df
from .test_pages import RUNNER, errors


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


def test_a_pick_up_the_note_line_names_takes_no_second_spot():
    """Wren picks up one of a lesson's two volunteer spots in Roundup, and the coordinator copies that into Outlook:
    "Interns/Volunteer: Wren, 1 needed". The line was written with her in it, so her pick-up doesn't take a second
    spot off the one it still asks for: the open spot stays on Open needs, the Volunteers tab and the TV board."""
    from roundup import offers, readiness
    team = staff_df(person("sky-larch", name="Sky Larch"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False),
                    person("rue-aster", role="volunteer", name="Rue Aster", hourly=False))
    roster = people.Roster.from_staff(team)

    def lesson(notes, *took, staff=("sky-larch",), declined=()):
        """The lesson as planning.merge lays it out, after these volunteers picked up a spot (and these said
        they can't make it)."""
        df = events(ev("HR - Sample Lesson", event_type="session", staff=list(staff), notes=notes, event_id="lesson"))
        picked = pd.DataFrame([{"id": i + 1, "event_id": "lesson", "kind": planning.VOLUNTEER, "value": sid,
                                "replaces": "", "status": "published"} for i, sid in enumerate(took)])
        said = pd.DataFrame([{"id": i + 1, "event_id": "lesson", "staff_id": sid, "state": "declined", "note": None,
                              "by_role": "Volunteer", "status": "active", "created_at": "2026-12-08T10:00:00"}
                             for i, sid in enumerate(declined)])
        return planning.merge(df, planning.Plans(assignments=picked, confirmations=said), team).iloc[0].to_dict()

    e = lesson("Interns/Volunteer: Wren, 1 needed", "wren-vale")
    assert needs.needs_of(e) == [("volunteers", 1, "1 more volunteer needed")]
    st = readiness.status_of(e)
    assert st.label == "Needs 1 volunteer" and offers.offerable(e) == [("volunteers", 1)]
    assert readiness.volunteer_counts(people.who(e, roster), st, e) == (1, 1)  # "1 of 2 volunteers"
    assert planning.on_it(e, "wren-vale")  # still hers on My schedule and the TV board
    # The line names her by first name, as people.who reads it; nobody more is needed when that's all it says.
    assert needs.needs_of(lesson("Interns/Volunteer: Wren", "wren-vale")) == []
    # A pick-up the line doesn't name fills one of the spots it asks for, as before.
    assert needs.needs_of(lesson("Interns/Volunteer: 2 needed", "wren-vale")) == [
        ("volunteers", 1, "1 more volunteer needed")]
    assert needs.needs_of(lesson("Interns/Volunteer: Wren, 1 needed", "wren-vale", "rue-aster")) == []
    # Named on the line, then she can't make it: the spot the line had her in opens again.
    gone = lesson("Interns/Volunteer: Wren, 1 needed", "wren-vale", declined=["wren-vale"])
    assert needs.needs_of(gone) == [("volunteers", 2, "2 more volunteers needed")]
    assert not planning.on_it(gone, "wren-vale") and people.who(gone, roster)["vol"] == ["1 needed"]
    # Invited in Outlook as well as picked up, then she can't make it: off it altogether, her spot open again.
    both = lesson("Volunteers: 1 needed", "wren-vale", staff=("sky-larch", "wren-vale"), declined=["wren-vale"])
    assert not planning.on_it(both, "wren-vale") and planning.volunteers_added(both) == []
    assert needs.needs_of(both) == [("volunteers", 2, "2 more volunteers needed")]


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
    assert free.iloc[1]["after"].startswith("Cycling \u00b7 Later at 1:00")  # its program in words, not "CY"


def test_the_ski_sheets_on_call_counts_as_a_working_day():
    """cp3a #31: someone on call (or flex) on the ski sheet that day stands by to step in: "Working that day, free
    then", never "Not working that day", and before someone with nothing that day."""
    staff = staff_df(person("ana"), person("ben"))
    df = events(ev("ana · on call (flex)", event_type="on call", staff=["ana"], all_day=True,
                   start=f"{WED} 00:00", end=f"{pd.Timestamp(WED) + pd.Timedelta(days=1):%Y-%m-%d} 00:00"))
    free = needs.who_is_free(df, staff, pd.Timestamp(f"{WED} 10:30"), pd.Timestamp(f"{WED} 11:45"))
    status = dict(zip(free["staff_id"], free["status"]))
    assert status == {"ana": needs.BETWEEN, "ben": needs.OFF_SHIFT}
    assert list(free["staff_id"]) == ["ana", "ben"]


def test_who_is_free_leaves_out_part_day_time_off_only_when_it_overlaps():
    """Ana has the afternoon off (approved in Roundup, no weekly hours on file): free for the morning, not then."""
    staff = staff_df(person("ana"), person("ben"))
    plans = planning.Plans(availability_exceptions=pd.DataFrame([
        {"id": 1, "staff_id": "ana", "day": WED, "start_time": "13:00", "end_time": "17:00", "kind": "off",
         "status": "approved"}]))
    df = events(ev("x", staff=[]))
    morning = needs.who_is_free(df, staff, pd.Timestamp(f"{WED} 09:00"), pd.Timestamp(f"{WED} 10:00"), plans=plans)
    afternoon = needs.who_is_free(df, staff, pd.Timestamp(f"{WED} 14:00"), pd.Timestamp(f"{WED} 15:00"),
                                  plans=plans)
    assert set(morning["staff_id"]) == {"ana", "ben"} and set(afternoon["staff_id"]) == {"ben"}


def test_instructors_on_time_off_are_needed_again():
    """A lesson's mark (roundup/away.py) says who on it is on time off: everyone away is an instructor needed,
    fewer left than were booked is staff, and a gap it had already grows and says why. Never a reason."""
    base = dict(start=f"{WED} 09:00", end=f"{WED} 10:15", staff=["ana", "ben"])
    both = ev("AR - Group", away=["ana", "ben"], away_left=0, away_need=2, **base)
    assert needs.needs_of(both) == [("instructor", 2, "Both instructors on it are on time off.")]
    one = ev("AR - Group", away=["ana"], away_left=1, away_need=2, **base)
    assert needs.needs_of(one) == [("staff", 1, "1 of the 2 instructors on it is on time off.")]
    assert needs.needs_of(one, time_off=False) == []  # as its source has it
    short = ev("AR - Group", notes="NOT STAFFED", away=["ana"], away_left=1, away_need=2, **base)
    assert needs.needs_of(short) == [("staff", 2, "In the red “Not Staffed” category on the calendar. "
                                                  "1 of the 2 instructors on it is on time off.")]
    df = away.mark(events(ev("AR - Group", event_id="g", **base),
                          ev("Ana · Time off", event_type="time off", staff=["ana"], start=f"{WED} 00:00",
                             end="2026-12-10 00:00", all_day=True, code="", event_id="t")),
                   staff_df(person("ana"), person("ben")))
    found = needs.open_needs(df)
    assert found[["event_id", "kind", "count", "detail"]].values.tolist() == [
        ["g", "staff", 1, "1 of the 2 instructors on it is on time off."]]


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


def test_sample_sources_go_by_utahs_clock(sample_snapshot):
    # The sample is as of midnight the day it is read (sampleshift.as_of_today): fresh all that day, and out of date
    # by real data's rule once older than STALE_AFTER_HOURS, never "fresh whatever the date".
    midnight = pd.Timestamp(sample_snapshot.refreshed_at).tz_convert(C.TIMEZONE).tz_localize(None).to_pydatetime()
    assert (midnight.hour, midnight.minute) == (0, 0)
    assert not any(s.stale for s in data.source_times(sample_snapshot, now=midnight + timedelta(hours=23, minutes=59)))
    later = {s.key: s for s in data.source_times(sample_snapshot,
                                                 now=midnight + timedelta(hours=C.STALE_AFTER_HOURS + 1))}
    assert later["outlook"].stale and later["sf:offerings"].stale and not later["school"].stale


# ---------------------------------------------------------------------------
# Equipment on the invite
# ---------------------------------------------------------------------------
def test_ics_lists_vehicles_and_equipment():
    text = ics.to_ics(events(ev("AR - Trip", vehicles=["B05"], equipment=["BIKE-ADAPT"]),
                             ev("Private lesson", source="equestrian_schedule", equipment=["Dusty"])))
    text = text.replace("\r\n ", "")  # unfold long lines
    assert "Vehicles: B05" in text and "Equipment: BIKE-ADAPT" in text and "Horses: Dusty" in text


# ---------------------------------------------------------------------------
# Open needs: the ranges
# ---------------------------------------------------------------------------
TODAY = date(2026, 12, 16)  # a Wednesday inside the invented sample's weeks
PM, VT = "Program manager", "Volunteer team"


def test_this_week_runs_to_sunday_and_next_week_is_monday_to_sunday():
    sun, mon = date(2026, 12, 20), date(2026, 12, 21)
    assert needs.RANGES == ("The day", "This week", "Next week", "Next 14 days")
    assert needs.range_days("The day", TODAY) == (TODAY, TODAY)
    assert needs.range_days("This week", TODAY) == (TODAY, sun)
    assert needs.range_days("Next week", TODAY) == (mon, date(2026, 12, 27))
    assert needs.range_days("Next 14 days", TODAY) == (TODAY, date(2026, 12, 29))
    # On a Sunday this week is the day itself; from a Monday, next week is the Monday after.
    assert needs.range_days("This week", sun) == (sun, sun) and needs.range_days("Next week", sun)[0] == mon
    assert needs.range_days("Next week", mon) == (date(2026, 12, 28), date(2027, 1, 3))


# ---------------------------------------------------------------------------
# Open needs: one list of every short volunteer spot
# ---------------------------------------------------------------------------
def _ski_sheets() -> pd.DataFrame:
    """The ski team's front- and back-of-house sheets as Roundup reads them: counts per shift, never a name."""
    rows = [("2026-12-17", "front of house", "AM", "Lift assist", 3, 1),
            ("2026-12-17", "back of house", "Day", "Lodge set-up", 1, 0),
            ("2026-12-17", "front of house", "PM", "Greeter", 2, 2),   # full
            ("2026-12-18", "front of house", "PM", "", 1, 0),
            ("2027-01-05", "front of house", "AM", "Greeter", 1, 0)]   # after the range
    return pd.DataFrame([{"date": date.fromisoformat(d), "area": a, "shift": s, "role": r, "needed": n, "filled": f}
                         for d, a, s, r, n, f in rows])


def test_volunteer_spots_lists_every_short_spot_once_counted_never_named():
    df = events(
        ev("Private lesson · C.D.", source="equestrian_schedule", department="Equestrian", event_type="session",
           start="2026-12-17 15:00", end="2026-12-17 15:50", notes="Volunteers: 2 needed", event_id="eq"),
        ev("AR - Helpers", start="2026-12-18 08:00", end="2026-12-18 11:00", notes="Volunteers: 1 needed",
           event_id="ar"),
        ev("CY - Called off", start="2026-12-18 09:00", end="2026-12-18 10:00", notes="Volunteers: 4 needed",
           status="cancelled"),
        ev("PB - Needs staff", start="2026-12-17 09:00", end="2026-12-17 10:00", notes="NOT STAFFED"),
    )
    spots = needs.volunteer_spots(df, _ski_sheets(), TODAY, date(2026, 12, 29))

    def when(a, b):
        return rules.fmt_range(pd.Timestamp(a), pd.Timestamp(b))

    assert [(r["date"].day, r["when"], r["what"], r["program"], r["spots"], r["event_id"])
            for r in spots.to_dict("records")] == [
        (17, "AM shift", "Front of house: Lift assist", "Ski & Snowboard", 2, ""),
        (17, "All day", "Back of house: Lodge set-up", "Ski & Snowboard", 1, ""),
        (17, when("2026-12-17 15:00", "2026-12-17 15:50"), "Private lesson · C.D.", "Equestrian", 2, "eq"),
        (18, when("2026-12-18 08:00", "2026-12-18 11:00"), "Archery · Helpers", "Recreation", 1, "ar"),  # in words
        (18, "PM shift", "Front of house: Volunteer", "Ski & Snowboard", 1, "")]
    assert list(spots.columns) == needs.SPOT_COLUMNS  # how many, when and where: nothing about who
    # Nothing booked and no ski sheet imported: an empty list, not an error.
    assert needs.volunteer_spots(df.iloc[0:0], None, TODAY, TODAY).empty


def test_every_short_ski_spot_on_the_ski_page_is_on_open_needs_once(sample_snapshot):
    vols = sample_snapshot.ski_volunteers
    shown = skiseason.short(vols, TODAY, TODAY + timedelta(days=13))  # the ski page: short in the next two weeks
    assert not shown.empty
    spots = needs.volunteer_spots(sample_snapshot.events, vols, *needs.range_days("Next 14 days", TODAY))
    ski = spots[spots["event_id"] == ""]

    def each(df, n):
        return Counter(zip(df["date"], df["area"], df["shift"], df["role"], df[n]))

    assert each(ski, "spots") == each(shown, "short")


# ---------------------------------------------------------------------------
# Open needs: Who's free and assigning from it
# ---------------------------------------------------------------------------
def test_whos_free_offers_my_programs_first_each_with_its_own_time_blocks():
    options, i = needs.program_choices(["Equestrian", "Recreation"])
    assert options[0] == needs.ANY_PROGRAM and options[i] == "Equestrian"
    assert options.index("Recreation") < options.index("AR") < options.index("Adventure")
    assert "EAL" not in options  # a department's only program isn't listed twice
    assert needs.program_choices([])[1] == 0 and needs.program_choices(["Volunteers"])[1] == 0
    assert [needs.program_label(o) for o in ("AR", "Equestrian", needs.ANY_PROGRAM)] == [
        C.PROGRAMS["AR"]["name"], "Equestrian", "Any program"]  # a program in full, never its code

    def labels(choice):
        return [b["label"] for b in needs.time_blocks(choice)]

    def block_set(name):
        return [b["label"] for b in C.BLOCK_SETS[name] if b["kind"] != "lunch"]

    assert labels("Equestrian") == block_set("eal") and labels("SKI") == block_set("ski")
    assert labels("CC") == block_set("cc") and labels("Adventure") == labels("AR") == block_set("rec")
    assert labels(needs.ANY_PROGRAM) == block_set("rec")
    assert [needs.pool_code(c) for c in ("Equestrian", "AR", needs.ANY_PROGRAM)] == ["EAL", "AR", ""]
    # Whom the list draws on, as the staff pools say it: one pool serves every Recreation and Adventure program,
    # so never "who can teach Pickleball" over a list of the whole team.
    assert needs.who_words("Equestrian") == "on the Equestrian team" and needs.who_words("") == "on staff"
    assert needs.who_words("PB") == needs.who_words("Recreation") == "on the Recreation and Adventure teams"
    assert needs.who_words(needs.ANY_PROGRAM) == "on staff"


def test_bookings_then_put_what_still_needs_someone_first():
    df = events(
        ev("AR - Covered", start=f"{WED} 09:00", end=f"{WED} 10:15", staff=["ana"], event_id="cov"),
        ev("AR - Open", start=f"{WED} 09:30", end=f"{WED} 10:15", notes="NOT STAFFED", event_id="open"),
        ev("CY - Club", start=f"{WED} 09:00", end=f"{WED} 10:15", staff=["ben"], event_id="cy"),
        ev("Ski lesson · A.B.", source="ski_schedule", department="Ski & Snowboard", program_code="SKI",
           event_type="individual lesson", start=f"{WED} 09:00", end=f"{WED} 11:30", event_id="ski"),
        ev("AR - Later", start=f"{WED} 12:45", end=f"{WED} 14:00", event_id="later"),
        ev("AR - Off", start=f"{WED} 09:00", end=f"{WED} 10:15", status="cancelled", event_id="off"),
        ev("Staff shift", event_type="staff shift", staff=["cal"], start=f"{WED} 08:00", end=f"{WED} 16:00"),
    )
    then = (pd.Timestamp(f"{WED} 09:00"), pd.Timestamp(f"{WED} 10:15"))
    got = needs.bookings_at(df, *then, "AR")
    assert list(got["event_id"]) == ["open", "cov"] and list(got["need"]) == ["Needs staff", ""]
    assert list(needs.bookings_at(df, *then, "Recreation")["event_id"]) == ["open", "cov", "cy"]
    assert set(needs.bookings_at(df, *then, needs.ANY_PROGRAM)["event_id"]) == {"open", "cov", "cy", "ski"}
    assert needs.bookings_at(df.iloc[0:0], *then).empty


# ---------------------------------------------------------------------------
# Open needs: the booking behind a pop-up, and where data stops
# ---------------------------------------------------------------------------
def test_the_page_behind_a_pop_up_names_its_booking():
    start, end = pd.Timestamp("2026-12-17 09:00"), pd.Timestamp("2026-12-17 10:15")
    need = {"event_id": "e1", "title": "AR - Demo Group", "start": start, "end": end, "kind": "instructor"}
    assert needs.focus_line(need) == (f"In the pop-up: AR - Demo Group · Thu Dec 17, {rules.fmt_range(start, end)}"
                                      " · needs an instructor.")
    assert needs.focus_line({**need, "kind": ""}).endswith(f"{rules.fmt_range(start, end)}.")


def test_the_messages_say_only_what_was_checked():
    assert needs.nothing_open() == ("Nothing open in this range: every program has its instructor, staff, "
                                    "volunteers and horses.")
    assert needs.nothing_open(filtered=True) == "Nothing open in this range for the programs and needs picked."
    assert needs.nothing_open(behind=True) == "Nothing else is open in this range."
    # "Nothing else needs volunteers" only behind a booking's own volunteer spots, never behind a staffing need.
    assert needs.no_spots("volunteers") == "Nothing else needs volunteers then."
    assert needs.no_spots("staff") == needs.no_spots() == "No volunteer spots to fill then."


def test_a_booking_already_on_counts_its_volunteer_spots_from_the_first_day_shown():
    df = events(ev("CY - Winter camp", start="2026-12-14 09:00", end="2026-12-18 15:00", notes="Volunteers: 3 needed",
                   event_id="camp"))
    spots = needs.volunteer_spots(df, None, TODAY, date(2026, 12, 20))
    assert [(r["event_id"], r["date"], r["when"], r["spots"]) for r in spots.to_dict("records")] == [
        ("camp", TODAY, "All day", 3)]
    assert needs.volunteer_spots(df, None, date(2026, 12, 19), date(2026, 12, 20)).empty  # over by then


# ---------------------------------------------------------------------------
# The Open needs page (AppTest, sample mode, clock pinned)
# ---------------------------------------------------------------------------
@pytest.fixture
def needs_page(monkeypatch, tmp_path):
    """Open needs (or another page) as a role, on the invented sample (data/raw/ pointed at an empty folder), at
    7 AM on Wednesday, December 16. `state` goes in the session first: what an earlier click left there."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 7, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)

    def run(role, query=None, state=None, page="needs"):
        monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
        at = AppTest.from_file(RUNNER, default_timeout=120)
        at.session_state["view_role"] = role
        for k, v in (state or {}).items():
            at.session_state[k] = v
        for k, v in (query or {}).items():
            at.query_params[k] = v
        at.run()
        return at
    return run


def _tab(at, label: str):
    return next(t for t in at.tabs if t.label == label)


def _details(eid: str, page: str = "needs") -> dict:
    """Session state with Details open on `page` for one booking (what ui.open_details leaves)."""
    return {"_rb_dialog": {"ids": [eid], "page": page, "heading": ""}}


def _store(at):
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


def _buttons(at, label: str) -> list:
    """Buttons with this label on the page and in its pop-up (a pop-up isn't part of at.main)."""
    return [b for b in at.button if b.label == label]


def test_whos_free_opens_on_the_first_of_my_programs_with_its_time_blocks(needs_page):
    at = needs_page(PM, {"programs": "equestrian"})
    assert errors(at) == []
    assert at.selectbox(key="free_code").value == "Equestrian"
    assert list(at.selectbox(key="free_block").options) == [
        *[b["label"] for b in needs.time_blocks("Equestrian")], "Another time"]
    at.selectbox(key="free_code").set_value("Recreation").run()
    assert errors(at) == []
    assert list(at.selectbox(key="free_block").options) == [
        *[b["label"] for b in needs.time_blocks("Recreation")], "Another time"]
    # Next week is the Monday to Sunday after the day shown.
    at.segmented_control(key="needs_span").set_value("Next week").run()
    assert errors(at) == []
    assert "Next week: Mon Dec 21 to Sun Dec 27." in [c.value for c in at.main.caption]


def _block(choice: str, starts: str) -> str:
    """The label of `choice`'s time block that starts at `starts` ("14:15")."""
    return next(b["label"] for b in needs.time_blocks(choice) if f"{b['start']:%H:%M}" == starts)


def _pb_qg() -> str:
    """The sample's Pickleball group with no instructor on Wednesday afternoon, 2:15 PM (its event id)."""
    evs = data.load_snapshot("sample").events
    [eid] = evs.loc[(evs["title"] == "PB - Q.G.") & (evs["start"].dt.date == TODAY), "event_id"]
    return str(eid)


def test_a_program_manager_assigns_from_whos_free_in_one_pop_up(needs_page):
    at = needs_page(PM)
    assert at.selectbox(key="free_code").value == "Recreation"  # My programs
    # 2:15 PM: the Pickleball group nobody teaches is the one booking then that still needs someone, and Recreation's
    # next need today, so Who's free opens on its block.
    assert at.selectbox(key="free_block").value == _block("Recreation", "14:15")
    [b for b in _tab(at, "Who's free").button if b.label == "Assign"][0].click().run()
    assert errors(at) == []
    sid = at.session_state["needs_free_asg"]["staff_id"]
    assert at.selectbox(key="free-asg-who").value == sid  # the form opens on the person picked
    # on the one booking that needs someone: no choice of booking
    assert not [s for s in [*at.selectbox, *at.radio] if s.key == "free-asg-to"]
    db = _store(at)
    before = len(db.rows("assignments"))
    at.button(key="free-asg-add").click().run()
    assert errors(at) == []
    new = db.rows("assignments").iloc[before:]
    assert len(new) == 1 and (new.iloc[0]["value"], new.iloc[0]["status"]) == (sid, "draft")
    assert new.iloc[0]["event_id"] == _pb_qg()
    # One run: the pop-up stays open on the person and says what it did where the buttons were (closing it
    # redraws the page behind), with nothing said anywhere else and no toast.
    assert at.session_state["needs_free_asg"]["staff_id"] == sid
    [box] = at.get("dialog")
    said = [m.value for m in box.markdown if "rb-done" in m.value]
    assert len(said) == 1 and "Draft added" in said[0] and not at.toast
    assert sum("rb-done" in m.value for m in at.markdown) == 1


def test_whos_free_assign_offers_only_what_still_needs_someone(needs_page):
    """Who's free > Assign (views/needs._assign_dialog) offers only bookings then that still need an instructor or
    staff: one that has everyone it needs never opens its form. With none, it says so and links the next need that
    day in the program, with its Who could cover (Open needs' ?offer=)."""
    from urllib.parse import parse_qs

    from roundup.views import needs as page
    at = needs_page(PM)
    at.selectbox(key="free_block").set_value(_block("Recreation", "09:00")).run()
    # 9:00 AM in Recreation: what's booked then has everyone it needs, so Who's free offers no Assign then.
    assert errors(at) == [] and not [b for b in _tab(at, "Who's free").button if b.label == "Assign"]
    # The pop-up, opened for that time all the same (an Assign pressed before the booking filled), says so.
    block = next(b for b in needs.time_blocks("Recreation") if f"{b['start']:%H:%M}" == "09:00")
    start, end = (pd.Timestamp(datetime.combine(TODAY, block[k])) for k in ("start", "end"))
    staff = data.load_snapshot("sample").staff
    sid = str(staff.loc[(staff["department"] == "Recreation") & (staff["role"] == "instructor"), "staff_id"].iloc[0])
    at = needs_page(PM, state={page.ASK: {"staff_id": sid, "start": start, "end": end, "choice": "Recreation"}})
    assert errors(at) == []
    [box] = at.get("dialog")
    assert any(page.NOTHING_THEN in m.value for m in box.markdown)
    # no form on a full booking
    assert not [s for s in [*at.selectbox, *at.radio] if s.key in ("free-asg-who", "free-asg-to")]
    [link] = box.get("page_link")
    words = link.proto.label.replace("\xa0", " ")
    assert "Pickleball · Q.G." in words and "PB - " not in words and "2:15" in words  # the booking in words
    assert parse_qs(link.proto.query_string) == {"offer": [_pb_qg()], "day": [TODAY.isoformat()]}


def test_the_strip_opens_open_needs_on_its_day_with_the_same_counts(needs_page):
    """The "Needs attention" strip's "See open needs and who's free" opens Open needs on the strip's day, and with one
    booking short, its Who could cover; Open needs then counts what the strip counted, kind by kind."""
    from urllib.parse import parse_qs

    for role in (PM, "Leadership"):
        at = needs_page(role, page="assign")
        assert errors(at) == []
        [link] = [p for p in at.get("page_link") if p.proto.label == "See open needs and who's free"]
        query = {k: v[0] for k, v in parse_qs(link.proto.query_string).items()}
        assert query["day"] == TODAY.isoformat()
        strip = {}
        for b in at.button:
            if str(b.key or "").startswith("rb_strip_") and b.key != "rb_strip_conflict":
                n, words = re.match(r"\S+ (\d+) (.+)", b.label).groups()  # "✕ 1 needs an instructor"
                # Every program's strip names the programs it counts ("in Ski & Snowboard and Recreation", cp3a #13)
                strip[re.sub(r" in .+$", "", words)] = int(n)
        assert strip
        opened = needs_page(role, query)
        assert errors(opened) == []
        opened.segmented_control(key="needs_span").set_value("The day").run()
        assert errors(opened) == []
        pills = {}
        for label in opened.pills(key="needs_kind_pick").options:  # "✕ 1 needs an instructor"; a 0 is never a chip
            n, words = re.match(r"\S+\s(\d+) (.+)", label.replace(ui.NBSP, " ")).groups()
            pills[words] = int(n)
        assert pills == strip, role
        if role == PM:  # one booking short in Recreation that day: its Who could cover opens with it
            assert query.get("offer") == _pb_qg()
            [box] = opened.get("dialog")
            assert any("PB - Q.G." in m.value for m in box.markdown)


def _free_rows(node) -> set[str]:
    """The names Who's free lists (each row's title is the name, then the level if there is one)."""
    return {html.unescape(t).split(" · ")[0] for m in node.markdown
            for t in re.findall(r"<div class='rb-todo-title'>(.*?)</div>", m.value)}


def test_whos_free_for_a_booking_leaves_out_who_said_they_cant_make_it(needs_page, sample_snapshot):
    """The sample's one "can't make it": taken off the booking, that person looks free then. Who's free for that
    time (the booking's program and time block) leaves them out, as Who could cover does: put back on, they'd
    come straight off again until they confirm it themselves."""
    from roundup import offers, store
    gone = planning.declines(planning.Plans.from_store(store.Store.open("sample"))).iloc[0]
    ev = sample_snapshot.events.set_index("event_id").loc[gone["event_id"]]
    code = str(ev["program_code"]).split("/")[0]
    name = sample_snapshot.staff.set_index("staff_id").loc[gone["staff_id"], "name"]
    at = needs_page(PM, {"day": f"{ev['start']:%Y-%m-%d}"})
    at.selectbox(key="free_code").set_value(code).run()
    [block] = [b["label"] for b in needs.time_blocks(code) if b["start"] == ev["start"].time()]
    at.selectbox(key="free_block").set_value(block).run()
    assert errors(at) == []
    free = _free_rows(_tab(at, "Who's free"))
    assert free and name not in free
    # Several bookings then: someone who said no to only one of them could still take another, so they stay.
    one = {"event_id": "a", "tags": [f"{planning.DECLINED_TAG}:{gone['staff_id']}"]}
    assert offers.declined_all([one], None) == {gone["staff_id"]}
    assert offers.declined_all([one, {"event_id": "b", "tags": []}], None) == set() == offers.declined_all([], None)


def test_who_could_cover_has_an_assign_button_beside_each_person(needs_page, sample_snapshot):
    # Who could cover (Details' "Offer this shift", ?offer=) on the Pickleball group nobody teaches this afternoon:
    # the committed sample has people free for it, and losing them is a failure.
    at = needs_page(PM, {"offer": _pb_qg()})
    assert errors(at) == []
    need = at.session_state["needs_cover"]
    # The pop-up's own Assign buttons (Who's free and the need cards, behind it, have their own).
    mine = {ui.wkey(f"cover-{need['event_id']}", "assign", s): s for s in sample_snapshot.staff["staff_id"]}
    picks = [b for b in _buttons(at, "Assign") if b.key in mine]
    assert picks, "No one free to assign to the Pickleball group nobody teaches"
    picks[0].click().run()
    assert errors(at) == []
    # The check opens right under that name (views/fill.confirm_under): their day, then the Assign form's buttons.
    from roundup.views import fill
    list_key, sid = f"cover-{need['event_id']}", mine[picks[0].key]
    assert at.session_state[fill.UNDER][list_key] == sid
    under = f"{fill.form_key(need['event_id'])}-u-{ui.wkey(list_key, sid)}"
    labels = {b.label for b in at.button if str(b.key).startswith(f"{under}-")}
    assert labels & {"Assign and publish", "Save as a draft", "Save as a draft anyway"}


def test_a_duty_can_be_assigned_once_the_plans_lookups_are_worked_out():
    # The Assign form checks a duty against a copy of the plans (dataclasses.replace) made after Who's free has
    # worked out its lookups (planning._index, planning.answers), which Plans keeps in its __dict__: the copy
    # copies only the fields and works out its own.
    plans = planning.Plans()
    planning._index(plans), planning.answers(plans)
    copy = replace(plans, duties=pd.DataFrame())
    assert "_avail_index" not in copy.__dict__ and "_answers" not in copy.__dict__
    assert "_avail_index" not in plans.published_only().__dict__


def test_the_page_behind_an_offer_names_the_booking(needs_page, sample_snapshot):
    found = needs.open_needs(sample_snapshot.events, TODAY + timedelta(days=1), TODAY + timedelta(days=13))
    eid = found.loc[found["kind"] == "volunteers", "event_id"].iloc[0]
    at = needs_page(VT, {"offer": eid})  # Details' "Offer this shift to volunteers"
    assert errors(at) == []
    need = at.session_state["needs_cover"]
    assert need["event_id"] == eid
    at.selectbox(key="needs_dept").set_value(_quiet_department(sample_snapshot)).run()  # nothing else listed behind it
    assert errors(at) == []
    text = " ".join(m.value for m in at.main.markdown)
    assert html.escape(needs.focus_line(need)) in text
    assert html.escape(needs.nothing_open(behind=True, filtered=True)) in text
    assert "every program has its instructor" not in text


def test_the_offer_link_in_details_on_this_page_opens_only_the_offer(needs_page, sample_snapshot):
    # Details opened on Open needs, then its "Offer this shift" link, back to this page: Details closes, so only
    # the offer's pop-up opens (Streamlit refuses two at once).
    found = needs.open_needs(sample_snapshot.events, TODAY + timedelta(days=1), TODAY + timedelta(days=13))
    eid = found.loc[found["kind"] == "volunteers", "event_id"].iloc[0]
    at = needs_page(VT, {"offer": eid}, _details(eid))
    assert errors(at) == []
    assert at.session_state["needs_cover"]["event_id"] == eid and "_rb_dialog" not in at.session_state
    # Whatever left both asked for, the page opens one pop-up: its own.
    at = needs_page(VT, state={**_details(eid), "needs_cover": at.session_state["needs_cover"]})
    assert errors(at) == []
    assert at.session_state["needs_cover"]["event_id"] == eid


def test_a_booking_clicked_in_a_persons_day_in_who_could_cover_opens_details(needs_page, sample_snapshot,
                                                                              monkeypatch):
    # The check under a name in Who could cover (fill.confirm_under) shows their day; a booking clicked there comes
    # back through ui.board_clicks, and Details takes the pop-up's place on that run.
    found = needs.open_needs(sample_snapshot.events, TODAY + timedelta(days=1), TODAY + timedelta(days=13))
    eid = found.loc[found["kind"] == "volunteers", "event_id"].iloc[0]
    cover = needs_page(VT, {"offer": eid}).session_state["needs_cover"]

    def clicked(page: str) -> bool:
        ui.open_details([eid], page)
        return True
    monkeypatch.setattr(ui, "board_clicks", clicked)
    at = needs_page(PM, state={"needs_cover": cover})
    assert errors(at) == []
    assert "needs_cover" not in at.session_state and at.session_state["_rb_dialog"]["ids"] == [eid]


def test_each_tab_says_where_the_data_it_reads_stops(needs_page, monkeypatch):
    # One plain line in Program schedules' words (data.where_data_stops), for the sources each tab reads.
    def stops(snap, keys, last):
        return f"Stops: {' '.join(keys)} by {last:%b} {last.day}."

    monkeypatch.setattr(data, "where_data_stops", stops)
    at = needs_page(PM, state={"view_depts": []})  # every program: one department's sheet counts only for it
    assert errors(at) == []
    last = needs.range_days("Next 14 days", TODAY)[1]
    for label, keys, end in (("What needs people", needs.NEEDS_SOURCES, last), ("Who's free", needs.FREE_SOURCES, TODAY),
                             ("Volunteers", needs.SPOT_SOURCES, last)):
        assert stops(None, keys, end) in " ".join(m.value for m in _tab(at, label).markdown), label
    # Volunteer shifts never change who is free, so Who's free doesn't wait on them.
    assert not {"ski_volunteers", "handson"} & set(needs.FREE_SOURCES)


def test_a_sheet_of_one_department_says_where_it_stops_only_when_that_department_is_shown(needs_page, monkeypatch):
    """A Recreation manager was told where the ski sheet ends: it holds no Recreation booking."""
    assert needs.sources_for(needs.NEEDS_SOURCES) == needs.NEEDS_SOURCES
    assert needs.sources_for(needs.NEEDS_SOURCES, ["Recreation"]) == ("outlook", "sf:offerings", "handson")
    assert needs.sources_for(needs.FREE_SOURCES, ["Ski & Snowboard"]) == ("outlook", "sf:offerings", "ski")
    assert needs.sources_for(needs.FREE_SOURCES, needs.departments_of("EAL")) == ("outlook", "sf:offerings", "equestrian")
    assert needs.departments_of(needs.ANY_PROGRAM) is None and needs.departments_of("IC") == ["Recreation"]
    monkeypatch.setattr(data, "where_data_stops", lambda snap, keys, last: f"Stops: {' '.join(keys)}.")
    at = needs_page(PM, state={"view_depts": ["Recreation"]})
    assert errors(at) == []
    text = " ".join(m.value for m in _tab(at, "What needs people").markdown)
    assert "Stops: outlook sf:offerings handson." in text and "Stops: outlook sf:offerings ski" not in text


def test_where_data_stops_reads_as_on_program_schedules(needs_page, sample_snapshot):
    at = needs_page(PM, state={"view_depts": []})  # every program, so every sheet's line can show
    assert errors(at) == []
    last = needs.range_days("Next 14 days", TODAY)[1]
    lines = {"What needs people": data.where_data_stops(sample_snapshot, needs.NEEDS_SOURCES, last),
             "Who's free": data.where_data_stops(sample_snapshot, needs.FREE_SOURCES, TODAY),
             "Volunteers": data.where_data_stops(sample_snapshot, needs.SPOT_SOURCES, last)}
    assert any(lines.values())  # the sample's sheets stop inside the next two weeks
    for label, line in lines.items():
        if line:
            assert html.escape(line) in " ".join(m.value for m in _tab(at, label).markdown), label


def _covered(snapshot, dept: str) -> dict:
    """A booking in the next two weeks that needs nobody."""
    act = rules.active(snapshot.events)
    act = act[(act["department"] == dept) & act["event_type"].isin(C.PROGRAM_EVENT_TYPES)
              & (act["start"].dt.date >= TODAY) & (act["start"].dt.date <= TODAY + timedelta(days=13))]
    return next(r for r in act.to_dict("records") if not needs.needs_of(r))


def test_assignments_at_an_event_address_opens_the_assign_pop_up_with_no_needs_someone_tab(needs_page,
                                                                                         sample_snapshot):
    # An address with ?event= opens the Assign pop-up over Assignments (views/assignments.py). Needs someone moved to
    # Open needs (which names the booking behind its pop-up: the focus line test above), so Assignments has no such
    # tab to say nothing needs a person.
    eid = _covered(sample_snapshot, "Adventure")["event_id"]
    at = needs_page(PM, {"event": eid, "programs": "adventure"}, page="assign")
    assert errors(at) == []
    assert at.session_state["_rb_assign"]["event_id"] == eid
    assert "Needs someone" not in [t.label for t in at.tabs]


def test_the_assign_link_in_details_on_assignments_opens_only_the_assign_pop_up(needs_page, sample_snapshot):
    # Details opened on Assignments itself, then its "Assign someone or something to this" link, back to the same
    # page: Details closes, so only the Assign pop-up opens (Streamlit refuses two at once).
    eid = _covered(sample_snapshot, "Adventure")["event_id"]
    at = needs_page(PM, {"event": eid}, _details(eid, "assign"), page="assign")
    assert errors(at) == []
    assert at.session_state["_rb_assign"]["event_id"] == eid and "_rb_dialog" not in at.session_state


def test_what_needs_people_opens_on_the_next_14_days_even_on_a_sunday(needs_page):
    sun = date(2026, 12, 20)
    at = needs_page(PM, {"day": sun.isoformat()})
    at.selectbox(key="needs_dept").set_value("All programs").run()
    assert errors(at) == []
    assert "Next 14 days: Sun Dec 20 to Sat Jan 2." in [c.value for c in at.main.caption]
    # A day heading keeps its date together (no-break spaces), so it is read as words.
    text = " ".join(m.value for m in _tab(at, "What needs people").markdown).replace("\u00a0", " ")
    later = [sun + timedelta(days=i) for i in range(1, 14)]
    assert any(f"{d:%A, %B} {d.day}" in text for d in later)  # the gaps ahead, not Sunday alone


def _quiet_department(snapshot) -> str:
    """A department with nothing open in the sample's next two weeks."""
    found = needs.open_needs(snapshot.events, TODAY, TODAY + timedelta(days=13))
    return next(d for d in C.DEPARTMENTS if d != C.UNASSIGNED and d not in set(found["department"]))


def test_with_programs_left_out_the_all_clear_says_only_what_was_checked(needs_page, sample_snapshot):
    at = needs_page(PM)
    at.selectbox(key="needs_dept").set_value(_quiet_department(sample_snapshot)).run()
    assert errors(at) == []
    text = " ".join(m.value for m in _tab(at, "What needs people").markdown)
    assert html.escape(needs.nothing_open(filtered=True)) in text
    assert "every program has its instructor" not in text


def test_behind_a_staffing_pop_up_the_volunteers_tab_never_says_else(needs_page, sample_snapshot):
    day = date(2026, 12, 29)  # a staffing gap on a day with no volunteer spot to fill
    assert needs.volunteer_spots(sample_snapshot.events, sample_snapshot.ski_volunteers, day, day).empty
    found = needs.open_needs(sample_snapshot.events, day, day)
    need = found[found["kind"] == "staff"].iloc[0].to_dict()
    keys = ("event_id", "title", "start", "end", "program_code", "kind", "count")
    at = needs_page(PM, {"day": day.isoformat()}, {"needs_cover": {k: need[k] for k in keys}})
    at.segmented_control(key="vol_span").set_value("The day").run()
    assert errors(at) == []
    text = " ".join(m.value for m in _tab(at, "Volunteers").markdown)
    # The manager's own programs only (Recreation, the first), and it says so.
    assert "No volunteer spots to fill in Recreation then." in text and "Nothing else needs volunteers" not in text
    at.selectbox(key="needs_vol_dept").set_value("All programs").run()
    assert errors(at) == []
    text = " ".join(m.value for m in _tab(at, "Volunteers").markdown)
    assert needs.no_spots("staff") in text and "Nothing else needs volunteers" not in text


def test_the_ski_sheets_link_says_where_it_lands(needs_page):
    at = needs_page(VT)
    assert errors(at) == []
    (link,) = [p for p in at.get("page_link") if "Ski & Snowboard" in p.value]
    assert "Volunteer shifts" in link.value and "ski sheet, which Roundup only reads" in link.value
    assert "cal=ski" in link.proto.query_string and "tab=volunteer-shifts" in link.proto.query_string


def test_the_volunteer_team_sees_every_short_spot_once_and_no_volunteer_names(needs_page, sample_snapshot):
    from roundup.views import needs as page
    at = needs_page(VT)
    assert errors(at) == []
    _buttons(at, "Show all")[0].click().run()  # How soon opens on Today and Tomorrow: every row
    assert errors(at) == []
    tab = _tab(at, "Volunteers")
    words = [html.unescape(re.sub(r"<[^>]+>", " ", m.value)).replace("\u00a0", " ") for m in tab.markdown]
    short = skiseason.short(sample_snapshot.ski_volunteers, TODAY, TODAY + timedelta(days=13))
    # One row per ski shift short, in the one list (its own words, never a second table or note).
    ski = [w for w in words if re.match(r"\s*Ski (front|back) of house \u00b7 ", w)]
    assert len(ski) == len(short)
    assert "Volunteer spots to fill \u00b7 Wed Dec 16 to Tue Dec 29" in " ".join(words)
    assert not [d for d in at.main.dataframe]  # seats, not a table
    shown = " ".join(words + [c.value for c in at.main.caption] + [b.label for b in at.button]
                     + [str(o) for s in at.main.selectbox for o in s.options])
    staff = sample_snapshot.staff
    vols = [n for n in staff.loc[staff["role"] == "volunteer", "name"] if n]
    assert vols and not [n for n in vols if n in shown or people.short_name(n) in shown]  # "Sam R." too
    assert page.VOL_HEADS == ("Time", "Booking or shift", "Seats", "Where it stands", "Next step")


def test_whos_free_never_says_ask_the_none_at_work_first():
    """The answer above Who's free: "1 already at work. Ask them first", never "0 already at work. Ask them
    first" (Open needs, the call-out scene)."""
    from roundup.views import needs as page
    who = needs.who_words("IC")
    assert page.free_words(9, who, 1) == ("9 people on the Recreation and Adventure teams are free then; 1 already "
                                          "at work. Ask them first: it adds no hours.")
    none = page.free_words(11, who, 0)
    assert none == ("11 people on the Recreation and Adventure teams are free then; none of them is at work already, "
                    "so any of them would add hours.")
    assert "0 already" not in none and "Ask them first" not in none
    assert page.free_words(1, who, 0).startswith("1 person on the Recreation and Adventure teams is free then; they")


def test_cp3a_open_needs_leaves_out_a_booking_that_has_ended():
    """Open needs, the attention strip and Home count what is still to fix: a lesson that ended at noon needs nobody
    at 6 PM (as Fix first says), while one still to come is listed."""
    from roundup import needs as needs_mod
    from tests.conftest import ev, events
    day = "2026-12-16"
    evs = events(ev("AR - Morning Group", start=f"{day} 09:00", end=f"{day} 12:00", event_id="am", notes="NOT STAFFED"),
                 ev("AR - Evening Group", start=f"{day} 18:30", end=f"{day} 20:00", event_id="pm", notes="NOT STAFFED"))
    every = needs_mod.open_needs(evs)
    assert set(every["event_id"]) == {"am", "pm"}
    later = needs_mod.open_needs(evs, now=pd.Timestamp(f"{day} 18:00"))
    assert set(later["event_id"]) == {"pm"}
