"""The best fit is someone qualified (owner question 1, decided Dec 23, 2026: "Use the defaults"): for a lesson,
instructors first, highest level first, then the program's other staff, interns last as "Intern · assists". Every
pick says its role, level, where they are and their hours in words, and the hours say which week they count (cp2
#14). fixes.rank_people is the one order behind Details' best fit, Fill this booking, Open needs' Who could cover,
Someone called out and Conflicts' person fixes, so each names the same person first.

Invented data only: invented frames, and the invented sample with data/raw/ pointed at an empty folder and Utah's
clock pinned to 7 AM on Wednesday, December 16, 2026."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, fixes, needs, planning, skicover, store, ui

from .conftest import WED, ev, events, person, resources_df, staff_df

TODAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 7, 0)
SAME_WEEK = date(2026, 12, 9)   # WED's own week (Mon Dec 7)
WEEK_BEFORE = date(2026, 12, 2)


@pytest.fixture(autouse=True)
def pinned(monkeypatch, tmp_path):
    """Sample data only (data/raw/ pointed at an empty folder), at 7 AM on Wednesday, December 16."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


def team() -> pd.DataFrame:
    """Four people free for the lesson, all in Recreation (a booking with no program code draws on its department)."""
    return staff_df(
        person("ivy", role="intern", name="Ivy Intern", max_hours=29),        # on a shift then: at work
        person("gil", role="group facilitator", name="Gil Guide"),           # the program's other staff
        person("lou", name="Lou Larch"),                                      # Level 1, nothing that day
        person("tes", name="Tes Teak"),                                       # Level 3, nothing that day
        person("vol", role="volunteer", name="Vol Unteer", hourly=False),     # never listed
    )


def levels() -> planning.Plans:
    return planning.Plans(staff_levels=pd.DataFrame([
        {"id": 1, "staff_id": "lou", "department": "Recreation", "level": "Level 1"},
        {"id": 2, "staff_id": "tes", "department": "Recreation", "level": "Level 3"},
    ]))


def schedule(event_type: str = "day group") -> tuple[dict, pd.DataFrame]:
    evs = events(
        ev("Group lesson", start=f"{WED} 14:15", end=f"{WED} 15:30", notes="NOT STAFFED", event_id="b1", code="",
           event_type=event_type),
        ev("Front desk", start=f"{WED} 08:00", end=f"{WED} 17:00", staff=["ivy"], event_type="staff shift",
           event_id="shift", code=""),
    )
    return evs[evs["event_id"] == "b1"].iloc[0].to_dict(), evs


def _ids(found) -> list[str]:
    return [str(p["staff_id"]) for p in found]


# a. A lesson: instructors by level, then the program's other staff, the intern last ("Intern · assists").
def test_a_lesson_puts_instructors_first_by_level_then_other_staff_then_interns_who_assist():
    b1, evs = schedule()
    found = fixes.rank_people(b1, evs, team(), levels(), today=SAME_WEEK)
    assert _ids(found) == ["tes", "lou", "gil", "ivy"]
    by = {p["staff_id"]: p for p in found}
    assert by["tes"]["role_words"] == "Instructor · Level 3" and by["tes"]["level"] == "Level 3"
    assert by["lou"]["role_words"] == "Instructor · Level 1"
    assert by["gil"]["role_words"] == "Group facilitator"
    assert by["ivy"]["role_words"] == "Intern · assists" and by["ivy"]["assists"] is True
    assert [by[s]["tier"] for s in ("tes", "lou", "gil", "ivy")] == [0, 0, 1, 2]
    assert not any(by[s]["assists"] for s in ("tes", "lou", "gil"))
    # Nobody is dropped for their role: the same people who_is_free finds, only in another order.
    assert set(_ids(found)) == {"ivy", "gil", "lou", "tes"}
    assert found[0]["best"] is True and [p["rank"] for p in found] == [0.0, 1.0, 2.0, 3.0]
    # Where they are and their week, as words and numbers for every list that shows them.
    assert by["ivy"]["state"] == "Already at work" and by["tes"]["state"] == "Not working that day"
    assert by["tes"]["hours"] == 0.0 and by["tes"]["limit"] == 41 and by["ivy"]["limit"] == 29
    assert all(p["week_of"] == date(2026, 12, 7) for p in found)


def test_an_instructor_with_no_level_on_file_comes_after_every_level_and_before_other_staff():
    b1, evs = schedule()
    plans = planning.Plans(staff_levels=pd.DataFrame([{"id": 1, "staff_id": "lou", "level": "In training"}]))
    found = fixes.rank_people(b1, evs, team(), plans, today=SAME_WEEK)
    assert _ids(found) == ["lou", "tes", "gil", "ivy"]
    assert {p["staff_id"]: p["role_words"] for p in found}["tes"] == "Instructor"


def test_the_fit_key_orders_roles_then_levels_then_the_usual_order():
    base = {"status": needs.OFF_SHIFT, "usual": "", "hours_this_week": 0.0, "department": "Recreation"}
    people = [{**base, "name": "A", "role": "intern"}, {**base, "name": "B", "role": "manager"},
              {**base, "name": "C", "role": "instructor"}, {**base, "name": "D", "role": "instructor", "level": "Lead"},
              {**base, "name": "E", "role": "program specialist", "level": "Level 2"}]
    order = sorted(people, key=lambda p: needs.fit_key(p, lesson=True))
    assert [p["name"] for p in order] == ["D", "C", "E", "B", "A"]
    # For anything else, rank_key alone (no role, no level): name breaks the tie here.
    assert [p["name"] for p in sorted(people, key=lambda p: needs.fit_key(p, lesson=False))] == list("ABCDE")
    assert needs.level_order("Lead") < needs.level_order("Level 3") < needs.level_order("Level 1") \
        < needs.level_order("In training") < needs.level_order("")


# b. A staff shift keeps rank_key's order: already at work first.
def test_a_staff_shift_keeps_the_usual_order_already_at_work_first():
    b1, evs = schedule(event_type="staff shift")
    found = fixes.rank_people(b1, evs, team(), levels(), need="staff", today=SAME_WEEK)
    assert found[0]["staff_id"] == "ivy"
    assert _ids(found) == [str(p["staff_id"]) for p in sorted(found, key=needs.rank_key)]
    assert {p["staff_id"]: p["role_words"] for p in found}["ivy"] == "Intern"  # assists only on a lesson
    assert not any(p["assists"] for p in found)


def test_a_lesson_asked_for_staff_names_the_same_first_person_as_asked_for_an_instructor():
    """The booking's own type decides the order, so Who could cover (asked for staff) and Details' best fit (asked
    for an instructor) never disagree on who is first."""
    b1, evs = schedule()
    assert _ids(fixes.rank_people(b1, evs, team(), levels(), need="staff", today=SAME_WEEK)) == \
        _ids(fixes.rank_people(b1, evs, team(), levels(), today=SAME_WEEK))


# c. The why line leads with who they are.
def test_the_why_line_starts_with_the_role_and_level():
    b1, evs = schedule()
    tes = fixes.rank_people(b1, evs, team(), levels(), today=SAME_WEEK)[0]
    assert tes["why"].startswith("Instructor · Level 3 · ")
    assert tes["why"] == ("Instructor · Level 3 · not working that day (adds hours) · 0 of 41 hours this week")
    assert fixes.why_line({"role_words": "Intern · assists", "status": needs.AT_WORK, "usual": needs.USUAL_YES,
                           "hours_this_week": 22.0}, 29) == (
        "Intern · assists · at work and free · usually works then · 22 of 29 hours this week")


# d. The hours say which week they count (cp2 #14).
def test_the_hours_name_the_booking_s_week_when_it_isn_t_this_week():
    b1, evs = schedule()
    this = fixes.rank_people(b1, evs, team(), levels(), today=SAME_WEEK)[0]
    assert this["why"].endswith("0 of 41 hours this week")
    later = fixes.rank_people(b1, evs, team(), levels(), today=WEEK_BEFORE)[0]
    assert later["why"].endswith("0 of 41 hours in the week of Mon Dec 7")
    # Without `today`, Utah's clock (pinned to Wednesday, December 16): the booking's week was the week before.
    assert fixes.rank_people(b1, evs, team(), levels())[0]["why"].endswith("in the week of Mon Dec 7")
    assert fixes.why_line({**this, "hours_this_week": 22.0}, 41, today=date(2026, 12, 13)).endswith(
        "22 of 41 hours this week")  # Sunday is still the booking's week
    assert fixes.why_line({**this, "hours_this_week": 1.0, "limit": None}, today=date(2026, 12, 14)).endswith(
        "1 hour in the week of Mon Dec 7")


# e. A ski sheet lesson keeps its three lists, whatever the levels.
def test_a_ski_lesson_keeps_same_resort_then_resort_change_then_call_list_whatever_the_levels():
    from roundup.sample_data import SKI_SEED
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", "Program manager", db)
    ctx = ui.Context(snap, violations, attention, ui.View(role="Program manager", departments=["Ski & Snowboard"]),
                     TODAY, db, plans, db.version())
    ski = skicover.inputs(ctx.snap)
    plant = SKI_SEED["callout"]
    [e] = [e for e in ctx.by_id.values() if skicover.is_sheet_lesson(e, ski)
           and plant["instructor"] in planning.declined_by(e) and e["start"].date() == TODAY
           and skicover.spec_of(e, ski)["half"] == plant["half"]]
    lists = skicover.people(skicover.cover_lists(skicover.spec_of(e, ski), ctx.snap.events, ctx.snap.staff,
                                                 ctx.plans, ski))
    assert len(lists) >= 2
    # The last of the lists gets the highest level, the first none: the order doesn't move.
    lv = pd.DataFrame([{"id": 9000 + i, "staff_id": p["staff_id"], "department": "Ski & Snowboard",
                        "level": "Lead" if i == len(lists) - 1 else "In training"} for i, p in enumerate(lists)])
    found = fixes.rank_people(dict(e), ctx.snap.events, ctx.snap.staff, replace(ctx.plans, staff_levels=lv), ski=ski)
    assert _ids(found) == _ids(lists)
    places = [skicover.LISTS.index(p["list"]) for p in found]
    assert places == sorted(places)
    assert found[-1]["level"] == "Lead" and found[-1]["role_words"].endswith("Lead") or found[-1]["assists"]
    assert all(k in found[0] for k in ("level", "tier", "role_words", "assists", "state", "hours", "limit",
                                       "week_of"))


# f. Everyone left out says why in a short word.
def test_left_out_rows_carry_a_short_state():
    crew = staff_df(person("dee", name="Dee Dogwood"), person("eli", name="Eli Elm"),
                    person("bus", name="Bus Basswood"), person("hrs", name="Hal Hours", max_hours=2),
                    person("day", name="Day Daley"), person("ok", name="Okay Oak"))
    rows = [ev("PB - Test Group", start=f"{WED} 14:15", end=f"{WED} 15:30", notes="NOT STAFFED", event_id="b1",
               tags=[f"{planning.DECLINED_TAG}:dee"]),
            ev("Eli OFF", start=f"{WED} 00:00", end="2026-12-10 00:00", all_day=True, event_type="time off",
               staff=["eli"], event_id="off", code=""),
            ev("AR - Busy Group", start=f"{WED} 14:00", end=f"{WED} 15:00", staff=["bus"], event_id="busy"),
            ev("AR - Morning Group", start=f"{WED} 08:00", end=f"{WED} 09:30", staff=["hrs"], event_id="am")]
    rows += [ev(f"AR - Day {d}", start=f"2026-12-{d:02d} 09:00", end=f"2026-12-{d:02d} 10:00", staff=["day"],
                event_id=f"d{d}") for d in (7, 8, 10, 11, 12)]
    evs = events(*rows)
    b1 = evs[evs["event_id"] == "b1"].iloc[0].to_dict()
    free, rest = fixes.cover(b1, evs, crew, planning.Plans())
    assert _ids(free) == ["ok"]
    state = {p["staff_id"]: p["state"] for p, _ in rest}
    assert state == {"dee": "Said they can't make it", "eli": "On time off", "bus": "Busy then",
                     "hrs": "Would go over 2 hours", "day": "Needs a day off"}
    # The long why stays as it was; time off is only "On time off", never a reason.
    why = {p["staff_id"]: w for p, w in rest}
    assert why["dee"] == fixes.SAID_NO and why["eli"] == fixes.ON_TIME_OFF
    assert why["bus"].startswith("already on Archery \u00b7 Busy Group then")  # the program in words, never its code
    allowed = {fixes.SAID_NO_STATE, fixes.TIME_OFF_STATE, fixes.BUSY_STATE, fixes.NOT_CHECKED_STATE,
               fixes.DAY_OFF_STATE, fixes.NOT_ON_TEAM}
    assert all(s in allowed or s.startswith("Would go over ") for s in state.values())
    assert fixes.hours_state(1) == "Would go over 1 hour" and fixes.hours_state(40) == "Would go over 40 hours"


def test_a_ski_lesson_s_left_out_says_not_checked_off():
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", "Program manager", db)
    ski = skicover.inputs(snap)
    lessons = [e for e in snap.events.to_dict("records") if skicover.is_sheet_lesson(e, ski)
               and e["start"].date() == TODAY]
    states = set()
    for e in lessons:
        free = {p["staff_id"] for p in fixes.rank_people(e, snap.events, snap.staff, plans, ski=ski)}
        states |= {p["state"] for p, _ in fixes.left_out(e, snap.events, snap.staff, plans, free, ski=ski)}
        if fixes.NOT_CHECKED_STATE in states:
            break
    assert fixes.NOT_CHECKED_STATE in states


# g lives in tests/test_rank.py (best_add's first person for a lesson). Fill this booking's Help line:
def test_the_order_in_words_for_fill_this_booking_s_help():
    assert fixes.ORDER_WORDS.startswith("How we pick: qualified first (an instructor for a lesson, by level")
    assert "checked off" in fixes.ORDER_WORDS and fixes.ORDER_WORDS.endswith("the booking's own program.")


def test_best_add_on_a_lesson_picks_an_instructor_and_says_so():
    b1, evs = schedule()
    found = fixes.best_add(b1, evs, team(), resources_df(), levels())
    assert found is not None
    fix, _breaks, p = found
    assert p["staff_id"] == "tes" and fix.rows[0]["value"] == "tes"
    assert fixes.why_line(p).startswith("Instructor · Level 3 · ")


def test_details_best_fit_words_name_the_role_and_the_booking_s_week():
    """fixes.about (Details' best fit, Conflicts' Add and Swap): who they are, and their hours' week when it isn't
    this one (cp2 #14), as the why line says it."""
    b1, evs = schedule()
    tes = fixes.rank_people(b1, evs, team(), levels(), today=SAME_WEEK)[0]
    assert fixes.about(tes) == "Tes (Instructor · Level 3) has 0 h in the week of Mon Dec 7"  # Utah's today: Dec 16
    assert fixes.hours_words(tes, today=SAME_WEEK) == "0 of 41 hours this week"
    assert fixes.hours_words(tes) == "0 of 41 hours in the week of Mon Dec 7"
    assert fixes.about({"name": "Sam Example", "usual": needs.USUAL_YES, "hours_this_week": 3.5}) == (
        "Sam has 3.5 h this week, usually works then")
