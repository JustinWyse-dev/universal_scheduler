"""Instructors short ahead (roundup/forecast.py): lessons booked against instructors free, per program and
half day. Invented people and lessons only; the clock is pinned (every date is passed in)."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from roundup import forecast, planning, rules
from roundup.schema import normalize_events

SKI, EQ = "Ski & Snowboard", "Equestrian"
TODAY = date(2027, 1, 4)   # a Monday
SAT = date(2027, 1, 9)
SUN = date(2027, 1, 10)


def staff() -> pd.DataFrame:
    return pd.DataFrame([
        {"staff_id": "ash", "name": "Ash Ridge", "role": "instructor", "department": SKI},
        {"staff_id": "bay", "name": "Bay Cedar", "role": "instructor", "department": SKI},
        {"staff_id": "cy", "name": "Cy Dune", "role": "instructor", "department": SKI},       # afternoons only
        {"staff_id": "dee", "name": "Dee Fern", "role": "instructor", "department": SKI},     # nothing on file
        {"staff_id": "eli", "name": "Eli Moss", "role": "program specialist", "department": SKI},  # in a meeting
        {"staff_id": "pip", "name": "Pip Larch", "role": "volunteer", "department": SKI},
        {"staff_id": "rue", "name": "Rue Vale", "role": "instructor", "department": EQ},
    ])


def week(staff_id: str, weekday: int, start: str, end: str, n: int) -> dict:
    return {"id": n, "staff_id": staff_id, "weekday": weekday, "start_time": start, "end_time": end,
            "effective_from": "2026-12-01", "effective_to": "", "status": "approved", "submission_id": f"s{n}"}


def plans(*time_off: dict) -> planning.Plans:
    pats = pd.DataFrame([week("ash", 5, "08:00", "17:00", 1), week("bay", 5, "08:00", "17:00", 2),
                         week("cy", 5, "12:00", "17:00", 3), week("eli", 5, "08:00", "17:00", 4),
                         week("pip", 5, "08:00", "17:00", 5), week("rue", 5, "08:00", "17:00", 6)])
    exc = pd.DataFrame(list(time_off), columns=["id", "staff_id", "day", "kind", "start_time", "end_time", "status"])
    return planning.Plans(availability_patterns=pats, availability_exceptions=exc)


def off(staff_id: str, day: date, start: str = "", end: str = "") -> dict:
    return {"id": 1, "staff_id": staff_id, "day": day.isoformat(), "kind": "off", "start_time": start,
            "end_time": end, "status": "approved"}


def at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())


def lesson(n: int, day: date = SAT, start: str = "09:00", end: str = "11:30", staff_ids=(), **kw) -> dict:
    return {"event_id": f"ski-{day:%m%d}-{n}", "source": "ski_schedule", "title": f"Ski lesson · Q.{n}.",
            "department": SKI, "event_type": "individual lesson", "start": at(day, start), "end": at(day, end),
            "staff": list(staff_ids), "notes": "" if staff_ids else "NOT STAFFED", **kw}


def meeting() -> dict:
    return {"event_id": "mtg-1", "source": "outlook", "title": "Planning meeting", "department": SKI,
            "event_type": "meeting", "start": at(SAT, "09:00"), "end": at(SAT, "10:00"), "staff": ["eli"]}


def offering(eid: str, day: date, booked: int, dept: str = SKI, title: str = "Ski Lesson - Adaptive", **kw) -> dict:
    return {"event_id": eid, "source": "portal", "title": title, "department": dept, "event_type": "offering",
            "start": at(day, "09:00"), "end": at(day, "11:30"), "booked": booked, "staff": [], **kw}


def five_lessons(*extra: dict) -> pd.DataFrame:
    return normalize_events(pd.DataFrame([*(lesson(n) for n in range(1, 6)), meeting(), *extra]))


def saturday_morning(events: pd.DataFrame, p: planning.Plans | None = None) -> dict:
    fc = forecast.forecast(events, staff(), p if p is not None else plans(), TODAY)
    row = fc[(fc["date"] == SAT) & (fc["half"] == "AM") & (fc["department"] == SKI)]
    assert len(row) == 1
    return row.iloc[0].to_dict()


def test_five_lessons_and_two_free_instructors_is_three_short():
    r = saturday_morning(five_lessons())
    assert (r["needed"], r["free"], r["short"]) == (5, 2, 3)
    assert forecast.line(r) == "Sat AM: 3 instructors short"
    # Why the others aren't counted: one afternoons only, one in a meeting, one with nothing on file.
    assert (r["away"], r["busy"], r["unknown"], r["off"]) == (1, 1, 1, 0)
    assert forecast.detail(r) == ("5 lessons at 9:00 AM, 2 instructors free · 1 on something else then · "
                                  "1 not working then · 1 with no availability on file")
    assert forecast.line(r, program=True) == "Sat AM · Ski & Snowboard: 3 instructors short"
    assert r["event_ids"] == [f"ski-0109-{n}" for n in range(1, 6)]


def test_time_off_moves_the_number():
    events = five_lessons()
    assert saturday_morning(events, plans(off("ash", SAT)))["short"] == 4             # a day off in Roundup
    assert saturday_morning(events, plans(off("ash", SAT, "13:00", "17:00")))["short"] == 3  # afternoon only
    outlook_off = {"event_id": "off-1", "source": "outlook", "title": "Time off", "department": SKI,
                   "event_type": "time off", "start": at(SAT, "00:00"), "end": at(SUN, "00:00"), "all_day": True,
                   "staff": ["bay"]}
    r = saturday_morning(five_lessons(outlook_off), plans(off("ash", SAT)))           # and on a staff calendar
    assert (r["short"], r["off"]) == (5, 2)
    assert forecast.line(r) == "Sat AM: 5 instructors short"


def test_new_bookings_move_the_number():
    assert saturday_morning(five_lessons(lesson(6)))["short"] == 4
    # A Salesforce booking on a day the ski sheet doesn't reach yet: one lesson per booking.
    fc = forecast.forecast(five_lessons(offering("sf-sun", SUN, 3)), staff(), plans(), TODAY)
    sun = fc[(fc["date"] == SUN) & (fc["half"] == "AM")].iloc[0].to_dict()
    assert (sun["needed"], sun["free"]) == (3, 0)
    assert forecast.line(sun) == "Sun AM: 3 instructors short"


def test_each_lesson_counts_once():
    # The same bookings in Salesforce, on a day the sheet covers, add nothing; a cancelled lesson neither.
    r = saturday_morning(five_lessons(offering("sf-sat", SAT, 4), lesson(9, status="cancelled")))
    assert (r["needed"], r["short"]) == (5, 3) and "sf-sat" not in r["event_ids"]
    # The Equestrian sheet stands in for Salesforce's Equestrian offerings on the days it covers.
    eq = {"event_id": "eq-1", "source": "equestrian_schedule", "title": "Private lesson · R.T.", "department": EQ,
          "event_type": "individual lesson", "start": at(SAT, "10:00"), "end": at(SAT, "11:00"), "booked": 1,
          "staff": ["rue"]}
    fc = forecast.forecast(five_lessons(eq, offering("sf-eq", SAT, 1, dept=EQ, title="Private lesson")),
                           staff(), plans(), TODAY)
    row = fc[(fc["department"] == EQ)].iloc[0].to_dict()
    assert row["event_ids"] == ["eq-1"] and (row["needed"], row["teaching"], row["short"]) == (1, 1, 0)
    assert forecast.line(row) == "Sat AM: enough instructors"


def test_one_instructor_can_teach_lessons_one_after_another():
    events = normalize_events(pd.DataFrame([lesson(1, start="09:00", end="10:00"),
                                            lesson(2, start="10:00", end="11:00"),
                                            lesson(3, start="10:00", end="11:00")]))
    r = saturday_morning(events)
    assert (r["needed"], r["lessons"], r["short"]) == (2, 3, 0)


def test_someone_teaching_counts_even_with_nothing_on_file():
    r = saturday_morning(five_lessons(lesson(6, staff_ids=["dee"])))
    assert (r["teaching"], r["free"], r["unknown"], r["short"]) == (1, 3, 0, 3)


def test_volunteers_are_never_counted_or_named():
    events = five_lessons(lesson(6, staff_ids=["pip"]))
    r = saturday_morning(events)
    assert (r["needed"], r["free"], r["teaching"]) == (6, 2, 0)   # Pip's availability and spot don't count
    fc = forecast.forecast(events, staff(), plans(), TODAY)
    words = fc.to_string() + " ".join(forecast.detail(x) + forecast.line(x) for x in fc.to_dict("records"))
    assert "Pip" not in words and "pip" not in " ".join(map(str, fc.to_dict("records")))
    table = forecast.lesson_rows(events, r["event_ids"], staff())
    assert "Pip" not in table.to_string()
    assert table.loc[table["event_id"] == "ski-0109-6", "Instructor"].item() == "None yet"
    assert list(table.columns) == ["event_id", "Time", "Lesson", "From", "Instructors needed", "Instructor"]


def test_worst_first_and_only_the_next_14_days():
    events = five_lessons(lesson(1, day=SUN), lesson(1, day=date(2027, 1, 18)))  # Jan 18: day 15
    fc = forecast.forecast(events, staff(), plans(), TODAY)
    assert set(fc["date"]) == {SAT, SUN}
    worst = forecast.shortages(fc)
    assert [forecast.line(r) for r in worst.to_dict("records")] == ["Sat AM: 3 instructors short",
                                                                    "Sun AM: 1 instructor short"]
    assert forecast.forecast(events, staff(), plans(), TODAY, depts=[EQ]).empty
    assert forecast.shortages(forecast.forecast(normalize_events(pd.DataFrame([meeting()])), staff(), plans(),
                                                TODAY)).empty


def test_an_offering_needs_the_staff_it_expects_and_an_empty_team_is_said():
    rec = offering("sf-rec", SAT, 6, dept="Recreation", title="Adaptive climbing", staff_expected=2)
    fc = forecast.forecast(normalize_events(pd.DataFrame([rec])), staff(), plans(), TODAY)
    r = fc.iloc[0].to_dict()
    assert forecast.line(r) == "Sat AM: 2 instructors short"
    assert forecast.detail(r) == ("2 instructors needed at 9:00 AM, 0 instructors free · "
                                  "no instructors listed for this program")
    empty = offering("sf-none", SAT, 0, dept="Recreation", title="Adaptive climbing", staff_expected=2)
    assert forecast.forecast(normalize_events(pd.DataFrame([empty])), staff(), plans(), TODAY).empty


# ---------------------------------------------------------------------------
# Review fixes: who teaches a class sold in Salesforce, time off first, bookings beyond the sheet, what the
# sheet says about a person, programs with nobody listed, and the words.
# ---------------------------------------------------------------------------
REC, CAMPS = "Recreation", "Camps/Community/Education"


def adventure_copy(staff_ids) -> dict:
    """The Adventure Schedule's entry for a Recreation class sold in Salesforce: the same booking."""
    return {"event_id": "adv-ic-1", "source": "outlook", "title": "IC - Winter Session", "department": REC,
            "event_type": "session", "program_code": "IC", "start": at(SAT, "09:00"), "end": at(SAT, "11:30"),
            "staff": list(staff_ids)}


def test_a_class_staffed_on_the_adventure_schedule_counts_who_teaches_it():
    team = pd.concat([staff(), pd.DataFrame([{"staff_id": "rex", "name": "Rex Pine", "role": "instructor",
                                              "department": REC}])], ignore_index=True)
    sold = offering("sf-ic", SAT, 6, dept=REC, title="Indoor Climbing - Winter Session", program_code="IC",
                    staff_expected=2)
    events = normalize_events(pd.DataFrame([sold, adventure_copy(["rex", "cy"])]))  # Cy is from another program
    r = forecast.forecast(events, team, plans(), TODAY).iloc[0].to_dict()
    assert (r["needed"], r["teaching"], r["busy"], r["short"]) == (2, 2, 0, 0)
    assert r["event_ids"] == ["sf-ic"] and r["twins"] == {"sf-ic": "adv-ic-1"}
    table = forecast.lesson_rows(events, r["event_ids"], team, twins=r["twins"])
    assert (table["Instructor"].item(), table["From"].item()) == ("Rex Pine, Cy Dune", "Salesforce and Outlook")


def test_time_off_counts_even_for_someone_on_a_lesson():
    events = five_lessons(lesson(6, staff_ids=["ash"]))
    assert saturday_morning(events)["short"] == 4
    r = saturday_morning(events, plans(off("ash", SAT)))
    assert (r["short"], r["off"], r["teaching"]) == (5, 1, 0)
    # A lesson that ended before the busiest moment doesn't make someone in a meeting then free.
    early = lesson(7, start="08:00", end="09:00", staff_ids=["bay"])
    gear_check = {"event_id": "mtg-2", "source": "outlook", "title": "Gear check", "department": SKI,
                  "event_type": "meeting", "start": at(SAT, "09:00"), "end": at(SAT, "10:00"), "staff": ["bay"]}
    r = saturday_morning(five_lessons(early, gear_check))
    assert (r["needed"], r["busy"], r["free"], r["short"]) == (5, 2, 1, 4)


def test_bookings_beyond_the_sheet_move_the_number():
    events = five_lessons(offering("sf-sat", SAT, 9))   # 9 booked in Salesforce, 5 on the sheet
    r = saturday_morning(events)
    assert (r["needed"], r["free"], r["short"]) == (9, 2, 7)
    assert r["extra"] == {"sf-sat": 4} and "sf-sat" in r["event_ids"]
    table = forecast.lesson_rows(events, r["event_ids"], staff(), extra=r["extra"])
    row = table[table["event_id"] == "sf-sat"].iloc[0]
    assert (row["From"], row["Instructors needed"], row["Instructor"]) == (forecast.NOT_ON_SHEET, 4, "None yet")
    # Equestrian: two private lessons sold for 10:00, one on the session sheet so far.
    eq = {"event_id": "eq-1", "source": "equestrian_schedule", "title": "Private lesson · R.T.", "department": EQ,
          "event_type": "individual lesson", "start": at(SAT, "10:00"), "end": at(SAT, "11:00"), "booked": 1,
          "staff": ["rue"]}
    sold = [{**offering(f"sf-eq-{n}", SAT, 1, dept=EQ, title="Private lesson"), "start": at(SAT, "10:00"),
             "end": at(SAT, "11:00")} for n in (1, 2)]
    fc = forecast.forecast(normalize_events(pd.DataFrame([eq, *sold])), staff(), plans(), TODAY)
    row = fc.iloc[0].to_dict()
    # Of two sold for the same time, the sheet's lesson stands for the first; the other isn't on it yet.
    assert (row["needed"], row["teaching"], row["short"], row["extra"]) == (2, 1, 1, {"sf-eq-2": 1})


def test_what_the_ski_sheet_says_about_an_instructor_wins():
    shift = {"event_id": "shift-cy", "source": "ski_schedule", "title": "AM shift", "department": SKI,
             "event_type": "staff shift", "start": at(SAT, "08:30"), "end": at(SAT, "12:00"), "staff": ["cy"]}
    on_call = {"event_id": "flex-dee", "source": "ski_schedule", "title": "On call (flex)", "department": SKI,
               "event_type": "on call", "start": at(SAT, "00:00"), "end": at(SUN, "00:00"), "all_day": True,
               "staff": ["dee"]}
    # Cy's hours on file say afternoons, but the sheet puts Cy on the morning; Dee has nothing on file but is on call.
    r = saturday_morning(five_lessons(shift, on_call))
    assert (r["free"], r["away"], r["unknown"], r["short"]) == (4, 0, 0, 1)


def test_programs_with_nobody_listed_come_last_and_a_camp_is_not_a_lesson():
    camp = offering("sf-camp", SAT, 8, dept=CAMPS, title="Winter Break Camp", staff_expected=4)
    worst = forecast.shortages(forecast.forecast(five_lessons(camp), staff(), plans(), TODAY))
    assert [forecast.line(r, program=True) for r in worst.to_dict("records")] == [
        "Sat AM · Ski & Snowboard: 3 instructors short", "Sat AM · Camps/Community/Education: 4 instructors short"]
    assert forecast.detail(worst.iloc[1].to_dict()) == ("4 instructors needed at 9:00 AM, 0 instructors free · "
                                                        "no instructors listed for this program")
    enough = forecast.forecast(normalize_events(pd.DataFrame([lesson(1, staff_ids=["ash"])])), staff(), plans(), TODAY)
    assert len(enough) == 1 and forecast.shortages(enough).empty
    one = offering("sf-camp-2", SUN, 8, dept=CAMPS, title="Winter Break Camp")  # needs one: still not "1 lesson"
    r = forecast.forecast(normalize_events(pd.DataFrame([one])), staff(), plans(), TODAY).iloc[0].to_dict()
    assert forecast.detail(r).startswith("1 instructor needed at 9:00 AM")


def test_the_detail_says_who_is_teaching_and_who_else_is_free():
    r = saturday_morning(five_lessons(lesson(6, staff_ids=["ash"])))
    assert forecast.detail(r).startswith("6 lessons at 9:00 AM, 1 instructor teaching, 1 more free · ")


def test_an_offering_with_no_booked_count_needs_nobody():
    unknown = normalize_events(pd.DataFrame([offering("sf-unknown", SAT, None, dept=REC, title="Kayak")]))
    assert forecast.needed(unknown.iloc[0].to_dict()) == 0
    assert forecast.forecast(unknown, staff(), plans(), TODAY).empty


def test_a_half_day_that_is_over_is_left_out():
    events = five_lessons(lesson(8, start="13:00", end="15:00"))
    assert list(zip(forecast.forecast(events, staff(), plans(), SAT)["half"])) == [("AM",), ("PM",)]
    later = forecast.forecast(events, staff(), plans(), SAT, now=at(SAT, "12:30"))  # the morning's lessons ended
    assert list(zip(later["date"], later["half"])) == [(SAT, "PM")]


def test_the_sources_each_program_reads():
    assert forecast.source_keys(None) == ("sf:offerings", "ski", "equestrian")
    assert forecast.source_keys([EQ]) == ("sf:offerings", "equestrian")
    assert forecast.source_keys([REC]) == ("sf:offerings",)


# ---------------------------------------------------------------------------
# Second review: one session sold as two offerings, Equestrian bookings beyond the sheet at their own times,
# and a half day under way.
# ---------------------------------------------------------------------------
def rec_team() -> pd.DataFrame:
    return pd.concat([staff(), pd.DataFrame([{"staff_id": "rex", "name": "Rex Pine", "role": "instructor",
                                              "department": REC}])], ignore_index=True)


def test_two_offerings_sold_for_one_session_need_its_one_crew():
    # A youth and an adult offering, both taught in the one Adventure Schedule session Rex leads.
    youth = offering("sf-ic-youth", SAT, 4, dept=REC, title="Indoor Climbing - Youth", program_code="IC")
    adult = offering("sf-ic-adult", SAT, 3, dept=REC, title="Indoor Climbing - Adult", program_code="IC")
    events = normalize_events(pd.DataFrame([youth, adult, adventure_copy(["rex"])]))
    r = forecast.forecast(events, rec_team(), plans(), TODAY).iloc[0].to_dict()
    assert r["twins"] == {"sf-ic-adult": "adv-ic-1", "sf-ic-youth": "adv-ic-1"}
    assert (r["needed"], r["teaching"], r["short"], r["lessons"]) == (1, 1, 0, 1)
    assert forecast.line(r) == "Sat AM: enough instructors"
    assert forecast.detail(r) == "1 instructor needed at 9:00 AM, 1 instructor teaching"
    # The lesson table still lists both offerings, each taught by the session's crew.
    table = forecast.lesson_rows(events, r["event_ids"], rec_team(), twins=r["twins"])
    assert sorted(table["event_id"]) == ["sf-ic-adult", "sf-ic-youth"]
    assert set(table["Instructor"]) == {"Rex Pine"} and set(table["From"]) == {"Salesforce and Outlook"}
    # The session needs the most either offering needs, not their sum.
    two = normalize_events(pd.DataFrame([{**youth, "staff_expected": 2}, adult, adventure_copy(["rex"])]))
    r = forecast.forecast(two, rec_team(), plans(), TODAY).iloc[0].to_dict()
    assert (r["needed"], r["teaching"], r["short"]) == (2, 1, 1)


def eq_lesson(eid: str, start: str, end: str, staff_ids=("rue",)) -> dict:
    return {"event_id": eid, "source": "equestrian_schedule", "title": "Private lesson · R.T.", "department": EQ,
            "event_type": "individual lesson", "start": at(SAT, start), "end": at(SAT, end), "booked": 1,
            "staff": list(staff_ids)}


def eq_offering(eid: str, start: str, end: str, booked: int = 1, title: str = "Private lesson", **kw) -> dict:
    return {**offering(eid, SAT, booked, dept=EQ, title=title, **kw), "start": at(SAT, start), "end": at(SAT, end)}


def test_equestrian_bookings_beyond_the_sheet_sit_where_the_sheet_has_none():
    # Rue teaches the 9:00 lesson on the sheet; Salesforce also sold one at 10:00, which isn't on it yet.
    events = normalize_events(pd.DataFrame([eq_lesson("eq-1", "09:00", "10:00"),
                                            eq_offering("sf-eq-9", "09:00", "10:00"),
                                            eq_offering("sf-eq-10", "10:00", "11:00")]))
    r = forecast.forecast(events, staff(), plans(), TODAY).iloc[0].to_dict()
    assert r["extra"] == {"sf-eq-10": 1}
    assert (r["needed"], r["short"]) == (1, 0)                 # Rue can teach it after 10:00
    assert forecast.line(r) == "Sat AM: enough instructors"
    table = forecast.lesson_rows(events, r["event_ids"], staff(), extra=r["extra"])
    assert list(table["event_id"]) == ["eq-1", "sf-eq-10"]
    assert list(table["From"]) == ["Equestrian sheet", forecast.NOT_ON_SHEET]
    # A group lesson sold for two instructors at 9:00 with one on the sheet then: the 9:00 one is short.
    group = normalize_events(pd.DataFrame([eq_lesson("eq-1", "09:00", "10:00"), eq_lesson("eq-2", "10:00", "11:00"),
                                           eq_offering("sf-grp", "09:00", "10:00", booked=4, title="Group lesson",
                                                       staff_expected=2),
                                           eq_offering("sf-eq-10", "10:00", "11:00")]))
    r = forecast.forecast(group, staff(), plans(), TODAY).iloc[0].to_dict()
    assert r["extra"] == {"sf-grp": 1} and (r["needed"], r["short"]) == (2, 1)
    assert rules.fmt_time(pd.Timestamp(r["peak_start"])) == "9:00 AM"


def test_lessons_that_have_ended_leave_the_busiest_moment():
    events = normalize_events(pd.DataFrame([*(lesson(n, start="09:00", end="10:00") for n in (1, 2, 3)),
                                            lesson(4, start="11:00", end="11:45")]))
    whole = forecast.forecast(events, staff(), plans(), SAT)
    assert forecast.detail(whole.iloc[0].to_dict()).startswith("3 lessons at 9:00 AM")
    r = forecast.forecast(events, staff(), plans(), SAT, now=at(SAT, "10:30")).iloc[0].to_dict()
    assert (r["needed"], r["lessons"], r["event_ids"]) == (1, 1, ["ski-0109-4"])
    assert forecast.detail(r).startswith("1 lesson at 11:00 AM")
    # A lesson under way still counts.
    r = forecast.forecast(events, staff(), plans(), SAT, now=at(SAT, "09:30")).iloc[0].to_dict()
    assert (r["needed"], r["lessons"]) == (3, 4)
