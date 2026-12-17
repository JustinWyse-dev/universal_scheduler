"""Instructors and volunteers send their availability; program managers ask for it and track who has.
Invented people only."""
from __future__ import annotations

from datetime import date, time

import pandas as pd
import pytest

from roundup import avail, planning
from roundup import config as C
from roundup.store import NotAllowed, Store

PM, STAFF, VOL = "Program manager", "Staff member", "Volunteer"
MON = date(2027, 1, 4)


def fresh() -> Store:
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def staff() -> pd.DataFrame:
    return pd.DataFrame([
        {"staff_id": "ash-ridge", "name": "Ash Ridge", "role": "instructor", "department": "Recreation"},
        {"staff_id": "bay-cedar", "name": "Bay Cedar", "role": "instructor", "department": "Recreation"},
        {"staff_id": "cy-dune", "name": "Cy Dune", "role": "instructor", "department": "Equestrian"},
        {"staff_id": "dee-fern", "name": "Dee Fern", "role": "volunteer", "department": "Volunteers"},
    ])


def test_ticks_become_hours_and_plain_words():
    grid = {0: {"Morning", "Afternoon"}, 2: {"Evening"}, 5: set(C.AVAILABILITY_PARTS)}
    spans = avail.grid_to_spans(grid)
    assert (0, "08:00", "17:00") in spans and (2, "17:00", "20:00") in spans and (5, "08:00", "20:00") in spans
    assert avail.summary(grid, [MON, MON]) == "Mon: mornings and afternoons · Wed: evenings · Sat: all day · 2 dates off"
    assert avail.summary({}) == "Not available"
    back = avail.spans_to_grid({0: [(time(8), time(17))], 2: [(time(17), time(20))]})
    assert back[0] == {"Morning", "Afternoon"} and back[2] == {"Evening"} and back[1] == set()


def test_an_instructor_sends_a_week_and_a_manager_approves_it():
    db = fresh()
    rid = db.submit_availability(STAFF, "ash-ridge", "ash-ridge", spans=[(0, "08:00", "12:00")],
                                 off_days=[date(2027, 1, 11)], effective_from=MON, summary="Mon: mornings")
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "ash-ridge", MON) is None  # waiting: nothing judged yet
    assert db.get("availability_responses", rid)["status"] == "proposed"
    with pytest.raises(NotAllowed):
        db.decide_submission(rid, STAFF, True, "nope")
    db.decide_submission(rid, PM, True, "Approved")
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "ash-ridge", MON) == [(time(8), time(12))]
    assert planning.hours_on(plans, "ash-ridge", date(2027, 1, 5)) == []      # Tuesday: not ticked
    assert planning.hours_on(plans, "ash-ridge", date(2027, 1, 11)) == []     # the date off
    with pytest.raises(NotAllowed):  # nobody sends someone else's
        db.submit_availability(STAFF, "ash-ridge", "bay-cedar", spans=[], off_days=[], effective_from=MON)


def test_a_new_week_replaces_the_old_one_from_its_start_date():
    db = fresh()
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "08:00", "17:00"), (1, "08:00", "17:00")],
                           off_days=[], effective_from=MON)
    later = date(2027, 2, 1)
    db.submit_availability(PM, "", "ash-ridge", spans=[(2, "12:00", "17:00")], off_days=[], effective_from=later)
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "ash-ridge", MON) == [(time(8), time(17))]           # the old week, before
    assert planning.hours_on(plans, "ash-ridge", later) == []                            # Monday after: off
    assert planning.hours_on(plans, "ash-ridge", date(2027, 2, 3)) == [(time(12), time(17))]


def test_a_week_for_a_set_period_only_covers_those_dates():
    db = fresh()
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "08:00", "17:00")], off_days=[], effective_from=MON)
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "17:00", "20:00")], off_days=[],
                           effective_from=date(2027, 1, 11), effective_to=date(2027, 1, 17))
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "ash-ridge", date(2027, 1, 11)) == [(time(17), time(20))]
    assert planning.hours_on(plans, "ash-ridge", date(2027, 1, 18)) == [(time(8), time(17))]  # back to regular
    assert avail.week_spans(plans, "ash-ridge", date(2027, 1, 11))[0] == [(time(17), time(20))]


def test_a_volunteers_availability_needs_no_approval():
    db = fresh()
    rid = db.submit_availability(VOL, "dee-fern", "dee-fern", spans=[(5, "08:00", "12:00")], off_days=[],
                                 effective_from=MON, summary="Sat: mornings")
    assert db.get("availability_responses", rid)["status"] == "approved"
    plans = planning.Plans.from_store(db)
    assert planning.hours_on(plans, "dee-fern", date(2027, 1, 9)) == [(time(8), time(12))]
    with pytest.raises(NotAllowed):
        db.add("availability_requests", VOL, "nope", title="x", audience="volunteers", first_day=MON,
               last_day=MON, due_day=MON)


def test_requests_reach_the_right_people_and_track_who_answered():
    db = fresh()
    req_id = db.add("availability_requests", PM, "Asked Recreation instructors", title="Winter", audience="instructors",
                    department="Recreation", first_day=MON, last_day=date(2027, 3, 28), due_day=date(2026, 12, 20),
                    status="open", created_by_role=PM)
    plans = planning.Plans.from_store(db)
    req = db.get("availability_requests", req_id)
    people = staff()
    assert list(avail.audience(people, req)["staff_id"]) == ["ash-ridge", "bay-cedar"]
    assert avail.requests_for(plans, people.iloc[0].to_dict(), date(2026, 12, 16))[0]["id"] == req_id
    assert avail.requests_for(plans, people.iloc[2].to_dict(), date(2026, 12, 16)) == []   # other program
    db.submit_availability(STAFF, "ash-ridge", "ash-ridge", spans=[(0, "08:00", "12:00")], off_days=[],
                           effective_from=MON, effective_to=date(2027, 3, 28), request_id=req_id, summary="Mon")
    db.submit_availability(STAFF, "bay-cedar", "bay-cedar", spans=[], off_days=[], effective_from=MON,
                           request_id=req_id, kind="no_change", summary="No change")
    table = avail.status_table(planning.Plans.from_store(db), people, req)
    assert dict(zip(table["staff_id"], table["status"])) == {"ash-ridge": "proposed", "bay-cedar": "approved"}
    assert avail.progress(table) == {"total": 2, "sent": 1, "waiting": 1, "missing": 0}
    hidden = avail.status_table(planning.Plans.from_store(db), people, {**req, "audience": "volunteers"}, names=False)
    assert list(hidden["Person"]) == ["Volunteer 1"] and "Dee" not in " ".join(hidden.astype(str).sum())


def test_coverage_counts_free_off_and_unknown():
    db = fresh()
    db.submit_availability(PM, "", "ash-ridge", spans=[(0, "08:00", "12:00")], off_days=[], effective_from=MON)
    cov = avail.coverage(planning.Plans.from_store(db), ["ash-ridge", "bay-cedar"], MON, MON)
    morning = cov[cov["part"] == "Morning"].iloc[0]
    assert (morning["free"], morning["off"], morning["unknown"]) == (1, 0, 1)
    assert (morning["free_ids"], morning["unknown_ids"]) == (["ash-ridge"], ["bay-cedar"])  # who, for staff
    evening = cov[cov["part"] == "Evening"].iloc[0]
    assert (evening["free"], evening["off"], evening["free_ids"]) == (0, 1, [])
