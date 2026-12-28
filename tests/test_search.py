"""Find (roundup/search.py, and the page in views/search.py): one box for a person, a booking, a horse, a room,
a vehicle, equipment or a day. Invented data only, and a stopped clock: nothing here depends on the real date.
The page runs in sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, icons, people, search, ui
from roundup.search import Query, Viewer
from roundup.views import search as find_page

from .conftest import ev, events, person, resources_df, staff_df
from .test_pages import errors, h1s, run_page

TODAY = date(2026, 12, 14)          # a Monday
NOW = datetime(2026, 12, 14, 7, 0)  # before the day's first booking
LEAD, PM, STAFF, VOL = "Leadership", "Program manager", "Staff member", "Volunteer"
COVERED = (date(2026, 11, 30), date(2027, 1, 4))


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def team() -> pd.DataFrame:
    return staff_df(person("pat-ember", name="Pat Ember"),
                    person("sky-larch", name="Sky Larch", department="Equestrian"),
                    person("rowan-tide", role="manager", name="Rowan Tide"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False))


def things() -> pd.DataFrame:
    return resources_df(("Pepper", "Pepper", "horse"), ("Juniper", "Juniper", "horse"), ("MPR2", "MPR2", "room"),
                        ("V12", "Van 12", "vehicle"), ("BIKE-FAT", "Fat tire bike fleet", "bike fleet"))


def week() -> pd.DataFrame:
    """Pat teaches Thursday and Friday (a volunteer helps Friday), Sky has a group Tuesday and two rides
    Saturday, a van trip Wednesday, a manager on duty today. One lesson's title names its rider in full,
    as a source that failed to mask it would."""
    plain = {"code": "", "group_name": ""}
    ride = {"event_type": "individual lesson", "department": "Equestrian", "location": "Equestrian Center",
            "staff": ["sky-larch"], **plain}
    return events(
        ev("AR - Sample Scout Troop", start="2026-12-18 09:00", end="2026-12-18 10:15", rooms=["MPR2"],
           staff=["pat-ember", "wren-vale"], event_id="scout-fri"),
        ev("AR - Sample Scout Troop", start="2026-12-09 09:00", end="2026-12-09 10:15", staff=["pat-ember"],
           event_id="scout-past"),
        ev("TB - Sample Scout Troop", start="2026-12-18 12:45", end="2026-12-18 14:00", status="cancelled",
           event_id="scout-cxl"),
        ev("IC - J.W.", start="2026-12-17 14:15", end="2026-12-17 15:30", staff=["pat-ember"],
           event_type="individual lesson", event_id="lesson-ic"),
        ev("Private lesson · Quill Example", start="2026-12-19 10:00", end="2026-12-19 10:50", equipment=["Pepper"],
           event_id="ride-sat", **ride),
        ev("Private lesson · M.R.", start="2026-12-19 11:00", end="2026-12-19 11:50", equipment=["Juniper"],
           event_id="ride-sat-2", **ride),
        ev("FTB - Sample Rehab Partners", start="2026-12-15 12:45", end="2026-12-15 14:00", staff=["sky-larch"],
           equipment=["BIKE-FAT"], notes="Lesson Time: zebra", event_id="bikes-tue"),
        ev("V12- Sample School field trip", start="2026-12-16 08:00", end="2026-12-16 15:00", vehicles=["V12"],
           event_type="vehicle", event_id="van-wed", **plain),
        ev("Sun Valley Outing", start="2026-12-16 09:00", end="2026-12-16 15:00", event_id="sun-valley"),
        ev("MOD", start="2026-12-14 00:00", end="2026-12-15 00:00", all_day=True, staff=["rowan-tide"],
           event_type="MOD", event_id="mod-mon", **plain),
        ev("Time off", start="2026-12-18 00:00", end="2026-12-19 00:00", all_day=True, staff=["pat-ember"],
           event_type="time off", event_id="pto-fri", **plain),
    )


def find(query: str, role: str = LEAD, staff_id: str = "", evs=None, **kw):
    return search.search(query, week() if evs is None else evs, team(), things(), TODAY, Viewer(role, staff_id),
                         now=NOW, **kw)


def keys(results) -> list[str]:
    return [r.key for r in results]


def as_page(role: str, staff_id: str = "", names_ok: bool = True) -> Viewer:
    """The Viewer the Find page makes for a role (views/search.py), where volunteers' names may be shown
    elsewhere (always so in sample mode; names_ok=False is real data with SHOW_VOLUNTEER_NAMES off)."""
    ctx = SimpleNamespace(view=SimpleNamespace(role=role, staff_id=staff_id), volunteer_names_ok=names_ok)
    return find_page._viewer(ctx)


def find_as(query: str, viewer: Viewer, evs=None, res=None):
    return search.search(query, week() if evs is None else evs, team(), things() if res is None else res, TODAY,
                         viewer, now=NOW)


# ---------------------------------------------------------------------------
# Words, order and ranking
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("query", ["scout troop", "troop scout", "SCOU", "cout troo", "Where's the Scout troop?"])
def test_words_match_in_any_order_by_the_start_or_part_of_a_word(query):
    # Coming up first, then the cancelled one (it says so), then the past one.
    assert keys(find(query)) == ["scout-fri", "scout-cxl", "scout-past"]


def test_the_whole_name_is_an_exact_match_and_each_booking_says_what_and_when():
    first, cancelled, past = find("sample scout troop")
    assert first.exact and cancelled.exact and past.exact
    assert (first.kind, first.what) == ("booking", "Day group · Recreation")
    assert first.detail == "Fri Dec 18, 9:00 AM–10:15 AM · MPR2 · Pat E."  # never the volunteer on it
    assert first.event_ids == ("scout-fri",)
    assert cancelled.detail == "Cancelled · Fri Dec 18, 12:45 PM–2:00 PM · The Ranch"
    assert past.detail == "Wed Dec 9, 9:00 AM–10:15 AM (past) · The Ranch · Pat E."
    assert not find("scout troop")[0].exact


def test_whats_coming_up_ranks_before_whats_past_even_when_its_name_was_typed_exactly():
    evs = events(
        ev("AR - Scout Troop", start="2026-11-30 09:00", end="2026-11-30 10:15", event_id="old-exact"),
        ev("AR - Sample Scout Troop", start="2026-12-15 09:00", end="2026-12-15 10:15", event_id="tuesday"),
        ev("Scout Troops Day", start="2026-12-14 13:00", end="2026-12-14 15:00", event_id="today", code=""),
        ev("AR - Scout Troop", start="2026-12-15 13:00", end="2026-12-15 14:15", event_id="tuesday-exact"),
    )
    # Soonest day first; on the same day the better match first; the past one last, even typed exactly.
    assert keys(find("scout troop", evs=evs)) == ["today", "tuesday-exact", "tuesday", "old-exact"]


def test_a_person_says_what_they_teach_and_when_next():
    found = find("when is Pat teaching?")
    pat = found[0]
    assert (pat.kind, pat.key, pat.title, pat.what) == ("person", "pat-ember", "Pat Ember", "Instructor · Recreation")
    assert pat.detail == "Teaches 1 lesson and 1 group in the next 7 days · next: Thu 2:15 PM"
    assert pat.event_ids == ("lesson-ic", "scout-fri")  # never their time off
    assert keys(found[1:]) == ["lesson-ic", "scout-fri", "scout-past"]
    friday = find("pat friday")
    assert friday[0].detail == "Teaches 1 group on Fri Dec 18 · at 9:00 AM"
    assert keys(friday) == ["pat-ember", "scout-fri"]


@pytest.mark.parametrize("query", ["Saturday", "sat", "12/19", "Dec 19", "19th December", "2026-12-19",
                                   "December 19, 2026", "Saturday, December 19, 2026"])
def test_a_day_finds_the_day_and_what_is_on_it_in_time_order(query):
    found = find(query)
    day = found[0]
    assert (day.kind, day.title, day.what, day.detail) == ("date", "Saturday, December 19", "In 5 days",
                                                           "2 lessons on the schedule")
    assert keys(found) == ["2026-12-19", "ride-sat", "ride-sat-2"]


def test_tomorrow_and_a_day_outside_the_data():
    tomorrow = find("tomorrow")
    assert (tomorrow[0].title, tomorrow[0].what, tomorrow[0].detail) == ("Tuesday, December 15", "Tomorrow",
                                                                         "1 group on the schedule")
    assert keys(tomorrow) == ["2026-12-15", "bikes-tue"]
    later = find("1/20", covered=COVERED)  # next January, the nearest one
    assert later[0].title == "Wednesday, January 20, 2027"
    assert later[0].detail == "Outside the data, which covers Nov 30 – Jan 4, 2027"
    # The title of a day in another year can be typed back as it is shown.
    again = find(later[0].title, covered=COVERED)
    assert (again[0].title, again[0].detail) == (later[0].title, later[0].detail)


def test_a_date_beats_a_weekday_typed_before_it():
    found = find("Sat 12/26")
    assert (found[0].kind, found[0].title) == ("date", "Saturday, December 26")


def test_whats_pepper_doing_saturday():
    found = find("What's Pepper doing Saturday?")
    pepper = found[0]
    assert (pepper.kind, pepper.title, pepper.what, pepper.exact) == ("horse", "Pepper", "Horse", True)
    assert pepper.detail == "1 lesson on Sat Dec 19 · at 10:00 AM"
    assert pepper.event_ids == ("ride-sat",)
    assert keys(found) == ["Pepper", "ride-sat"]


def test_a_week_or_a_weekend_narrows_to_those_days():
    pat = find("Pat this week")
    assert pat[0].detail == "Teaches 1 lesson and 1 group this week · next: Thu 2:15 PM"
    assert pat[0].heading == "Pat Ember · this week" and pat[0].day == TODAY
    assert keys(pat) == ["pat-ember", "lesson-ic", "scout-fri"]  # the one before this week is left out
    assert find("pat next week")[0].detail == "Nothing next week · next: Thu 2:15 PM"
    last = find("what did pat teach last week?")
    assert last[0].detail == "Teaches 1 group last week"
    assert keys(last) == ["pat-ember", "scout-past"]
    pepper = find("pepper this weekend")
    assert pepper[0].detail == "1 lesson this weekend · next: Sat 10:00 AM"
    assert keys(pepper) == ["Pepper", "ride-sat"]
    # A weekend on its own: each of its days, then what is on them.
    assert keys(find("the weekend")) == ["2026-12-19", "2026-12-20", "ride-sat", "ride-sat-2"]
    # The part of a day is never a word that must match.
    assert keys(find("pat tomorrow morning")) == ["pat-ember"]


def test_rooms_vehicles_and_equipment_say_when_they_are_next_used():
    van = find("van")
    assert [(r.kind, r.title, r.what) for r in van] == [("vehicle", "Van 12", "Vehicle"),
                                                         ("booking", "Van 12 · Sample School field trip",
                                                          "Vehicle trip · Recreation")]
    assert van[0].detail == "1 trip in the next 7 days · next: Wed 8:00 AM"
    room = find("mpr2")[0]
    assert (room.kind, room.detail) == ("room", "1 group in the next 7 days · next: Fri 9:00 AM")
    bikes = find("fat tire")[0]
    assert (bikes.kind, bikes.what) == ("equipment", "Bike fleet")
    assert bikes.detail == "1 group in the next 7 days · next: tomorrow 12:45 PM"


def test_a_booking_over_several_days_says_its_last_day():
    trip = events(ev("AR - Sample Overnight Trip", start="2026-12-13 16:00", end="2026-12-16 11:00",
                     event_type="overnight group", staff=["pat-ember"], event_id="trip"))
    [booking] = find("overnight trip", evs=trip)
    assert booking.detail == "Yesterday, 4:00 PM – Wed Dec 16, 11:00 AM · on now · The Ranch · Pat E."
    assert find("pat", evs=trip)[0].detail == "Teaches 1 group in the next 7 days · on now until Wed 11:00 AM"


def test_what_a_booking_is_never_says_the_same_word_twice():
    ski = events(ev("Ski lesson · K.T.", event_type="individual lesson", program="Ski & Snowboard Lesson",
                    department="Ski & Snowboard", code="", group_name="", event_id="ski"))
    [lesson] = find("ski lesson", evs=ski)
    assert lesson.what == "Lesson · Ski & Snowboard"


def test_a_word_that_reads_as_a_day_can_be_part_of_a_name():
    assert keys(find("sun valley")) == ["sun-valley"]  # "sun" alone would be Sunday


def test_a_horse_named_like_a_day_is_found_as_well_as_the_day():
    horses = resources_df(("Friday", "Friday", "horse"))
    ride = events(ev("Private lesson · K.T.", start="2026-12-19 10:00", end="2026-12-19 10:50", equipment=["Friday"],
                     event_type="individual lesson", code="", group_name="", event_id="ride"))
    found = find_as("friday", Viewer(LEAD), evs=ride, res=horses)
    assert [(r.kind, r.key) for r in found] == [("date", "2026-12-18"), ("horse", "Friday")]
    asked = find_as("What's Friday doing Saturday?", Viewer(LEAD), evs=ride, res=horses)
    horse = next(r for r in asked if r.kind == "horse")
    assert horse.detail == "1 lesson on Sat Dec 19 · at 10:00 AM" and horse.event_ids == ("ride",)
    # The same for a word that reads as a week or a weekend.
    weekend = find_as("weekend", Viewer(LEAD), evs=ride, res=resources_df(("Weekend", "Weekend", "horse")))
    assert [(r.kind, r.key) for r in weekend] == [("date", "2026-12-19"), ("date", "2026-12-20"),
                                                    ("horse", "Weekend"), ("booking", "ride")]


def test_at_most_twenty_results():
    many = events(*[ev("AR - Big Group", start=f"2026-12-{d:02d} 09:00", end=f"2026-12-{d:02d} 10:15")
                    for d in range(1, 29)])
    assert len(find("big group", evs=many)) == search.LIMIT == 20
    assert len(find("big group", evs=many, limit=5)) == 5
    assert find("   ") == [] and find("?") == []


@pytest.mark.parametrize("typed, expected", [
    ("when is Pat teaching?", Query(("pat",))),
    ("Where's the Scout troop?", Query(("scout", "troop"))),
    ("What's Pepper doing Saturday?", Query(("pepper",), date(2026, 12, 19))),
    ("pepper sat", Query(("pepper",), date(2026, 12, 19))),
    ("12/19", Query((), date(2026, 12, 19))),
    ("Dec 19th", Query((), date(2026, 12, 19))),
    ("1/4", Query((), date(2027, 1, 4))),          # the nearest one: next January
    ("tomorrow", Query((), date(2026, 12, 15))),
    ("Monday", Query((), TODAY)),                  # the coming one is today
    ("the hub", Query(("hub",))),
    ("the", Query(("the",))),                      # nothing but little words: looked for as typed
    ("Pat E.", Query(("pat",))),                   # initials are never searched
    ("M.R.", Query(())),
])
def test_reading_what_was_typed(typed, expected):
    assert search.parse(typed, TODAY) == expected


@pytest.mark.parametrize("typed, expected", [
    ("Sat 12/26", Query((), date(2026, 12, 26))),              # a date beats a weekday typed before it
    ("Saturday, Dec 26", Query((), date(2026, 12, 26))),
    ("pepper sat 12/26", Query(("pepper",), date(2026, 12, 26))),
    ("12/26 saturday", Query((), date(2026, 12, 26))),
    ("tomorrow 12/26", Query((), date(2026, 12, 26))),
    ("December 19, 2026", Query((), date(2026, 12, 19))),      # a year after the month and day
    ("Dec 19 2026", Query((), date(2026, 12, 19))),
    ("Saturday, December 19, 2026", Query((), date(2026, 12, 19))),
    ("19 December 2027", Query((), date(2027, 12, 19))),
    ("Dec 19th, 2027", Query((), date(2027, 12, 19))),
    ("Wednesday, January 20, 2027", Query((), date(2027, 1, 20))),
    ("last saturday", Query((), date(2026, 12, 12))),
    ("pat tomorrow morning", Query(("pat",), date(2026, 12, 15))),
    ("pat friday afternoon", Query(("pat",), date(2026, 12, 18))),
])
def test_reading_a_date_typed_with_a_weekday_or_its_year(typed, expected):
    assert search.parse(typed, TODAY) == expected


@pytest.mark.parametrize("typed, words, first, last, span", [
    ("pat this week", ("pat",), date(2026, 12, 14), date(2026, 12, 20), "this week"),
    ("pat this coming week", ("pat",), date(2026, 12, 14), date(2026, 12, 20), "this week"),
    ("pat week", ("pat",), date(2026, 12, 14), date(2026, 12, 20), "this week"),
    ("pat next week", ("pat",), date(2026, 12, 21), date(2026, 12, 27), "next week"),
    ("pat last week", ("pat",), date(2026, 12, 7), date(2026, 12, 13), "last week"),
    ("pepper this weekend", ("pepper",), date(2026, 12, 19), date(2026, 12, 20), "this weekend"),
    ("the weekend", (), date(2026, 12, 19), date(2026, 12, 20), "this weekend"),
    ("next weekend", (), date(2026, 12, 26), date(2026, 12, 27), "next weekend"),
    ("Saturday next week", (), date(2026, 12, 26), None, ""),     # that week's Saturday
    ("sunday this weekend", (), date(2026, 12, 20), None, ""),
    ("12/30 next week", (), date(2026, 12, 30), None, ""),        # a date beats a week
])
def test_reading_a_week_or_a_weekend(typed, words, first, last, span):
    q = search.parse(typed, TODAY)
    assert (q.words, q.day, q.last, q.span) == (words, first, last, span)


@pytest.mark.parametrize("typed, expected", [
    ("who's free saturday?", Query((), date(2026, 12, 19), free=True)),
    ("free", Query((), free=True)),
    ("who can cover pickleball tomorrow?", Query(("pickleball",), date(2026, 12, 15), free=True)),
    ("available next week", Query((), date(2026, 12, 21), date(2026, 12, 27), "next week", True)),
    ("pat", Query(("pat",))),
])
def test_reading_a_question_about_who_is_free(typed, expected):
    """"free", "available" or "cover" asks who is free: never a word to look for."""
    assert search.parse(typed, TODAY) == expected


def test_who_is_free_comes_first_on_the_day_and_program_asked_about():
    pm = Viewer(PM, programs=("Recreation",))
    free, *rest = find_as("who's free saturday?", pm)
    assert (free.kind, free.title, free.day, free.program) == (
        "free", "Who's free on Sat Dec 19 in Recreation", date(2026, 12, 19), "Recreation")
    assert free.what == "Open needs" and rest and rest[0].kind == "date"  # then the day itself, as before
    free = find_as("who can cover pickleball tomorrow?", pm)[0]
    assert (free.title, free.program) == ("Who's free tomorrow in Pickleball", "PB")
    free = find_as("available equestrian", Viewer(LEAD))[0]
    assert (free.title, free.day) == ("Who's free today in Equestrian", TODAY)  # no day: today
    assert find_as("free", Viewer(LEAD))[0].title == "Who's free today"  # Leadership: any program
    # This week asked about: from today, never a day gone by.
    assert find_as("free this week", pm)[0].day == TODAY
    # A volunteer's menu has no Open needs: never this result.
    assert all(r.kind != "free" for r in find_as("free saturday", Viewer(VOL, "wren-vale")))


def test_examples_come_from_the_schedule_and_each_finds_something():
    lead = search.examples(week(), team(), things(), TODAY, Viewer(LEAD), now=NOW)
    assert lead == ["When is Sky Larch teaching?", "Where's Sample Rehab Partners?", "What's Pepper doing Saturday?"]
    mine = search.examples(week(), team(), things(), TODAY, Viewer(STAFF, "pat-ember"), now=NOW)
    assert mine == ["What am I doing Thursday?", "When am I in MPR2?", "Tomorrow"]
    assert all(find(text) for text in lead)
    assert all(find(text, role=STAFF, staff_id="pat-ember") for text in mine)
    assert search.examples(events(), team(), things(), TODAY, now=NOW) == ["Tomorrow", "Saturday", "Today"]


# ---------------------------------------------------------------------------
# Who may find what
# ---------------------------------------------------------------------------
def test_a_staff_member_finds_themselves_their_bookings_and_what_anyone_may_look_up():
    mine = {"role": STAFF, "staff_id": "pat-ember"}
    assert find("sky", **mine) == []  # a colleague, and the colleague's own lessons
    assert keys(find("pat", **mine)) == ["pat-ember", "lesson-ic", "scout-fri", "scout-past"]
    assert keys(find("rowan", **mine)) == ["mod-mon"]  # who is manager on duty, never the person
    pepper = find("pepper", **mine)
    assert [(r.kind, r.detail, r.event_ids) for r in pepper] == [
        ("horse", "Not on your schedule in the next 7 days", ())]
    assert find("mpr2", **mine)[0].detail == "On your schedule: 1 group in the next 7 days · next: Fri 9:00 AM"
    assert [(r.kind, r.detail) for r in find("saturday", **mine)] == [("date", "Nothing on your schedule")]


def test_a_program_manager_finds_everyone_and_everything():
    found = find("sky", role=PM)
    assert keys(found) == ["sky-larch", "bikes-tue", "ride-sat", "ride-sat-2"]
    assert found[0].detail == "Teaches 2 lessons and 1 group in the next 7 days · next: tomorrow 12:45 PM"


@pytest.mark.parametrize("role", [r for r in C.VIEW_ROLES if r not in (STAFF, VOL, C.DISPLAY_ROLE)])
def test_volunteers_are_never_found_by_name_even_where_their_names_may_be_shown(role):
    # Sample mode may show a volunteer's first name and initial in Day, Agenda and Details; Find never does:
    # no volunteer is a result, and no booking is found by a volunteer's name.
    viewer = as_page(role)
    for query in ("wren", "Wren V.", "Wren Vale", "vale", "volunteer", "vols"):
        assert find_as(query, viewer) == [], query
    for query in ("scout troop", "friday", "pat"):
        assert all("Wren" not in r.text and "Vale" not in r.text and not r.volunteer for r in find_as(query, viewer))


@pytest.mark.parametrize("names_ok", [True, False])
def test_a_volunteer_finds_only_themselves_by_first_name_and_initial(names_ok):
    me = as_page(VOL, "wren-vale", names_ok)
    found = find_as("wren", me)
    wren = found[0]
    assert (wren.kind, wren.title, wren.volunteer, wren.what) == ("person", "Wren V.", True, "Volunteer · Recreation")
    assert wren.detail == "Volunteers at 1 group in the next 7 days · next: Fri 9:00 AM"
    assert keys(found) == ["wren-vale", "scout-fri"]
    assert find_as("vale", me) == []  # never by surname
    assert find_as("sky", me) == []   # not on any of their spots
    assert find_as("wren", as_page(VOL, "", names_ok)) == []  # nobody picked: nobody found


@pytest.mark.parametrize("query", ["J.W.", "jw", "M.R.", "m.r.", "quill", "Quill Example", "zebra"])
def test_participants_riders_and_notes_are_never_searched(query):
    assert find(query) == []


def test_whom_a_session_is_for_is_never_searched():
    # A ski sheet cell that names a participant becomes "SOAR · <who>" (initials, unless masking is off or
    # fails); an Equestrian group lesson says how many ride.
    evs = events(ev("SOAR · Lark Example", event_type="session", code="", group_name="SOAR · Lark Example",
                    start="2026-12-15 09:00", end="2026-12-15 12:00", event_id="soar"),
                 ev("Group lesson · 2 riders", event_type="session", code="", group_name="",
                    start="2026-12-16 09:00", end="2026-12-16 10:00", event_id="eq-group"))
    for query in ("lark", "Lark Example", "example"):
        assert find(query, evs=evs) == [], query
    assert keys(find("soar", evs=evs)) == ["soar"]
    assert keys(find("group lesson", evs=evs)) == ["eq-group"]


def test_a_lesson_is_still_found_by_its_program_place_horse_and_staff():
    assert keys(find("IC")) == ["lesson-ic"]
    assert keys(find("indoor climbing")) == ["lesson-ic"]
    assert keys(find("private lesson")) == ["ride-sat", "ride-sat-2"]
    assert keys(find("juniper")) == ["Juniper", "ride-sat-2"]


def test_time_off_is_never_a_result():
    assert find("time off") == []
    assert "pto-fri" not in keys(find("pat")) + keys(find("friday")) + keys(find("pat", role=STAFF,
                                                                                staff_id="pat-ember"))
    assert search.has_initials("M.R.") and not search.has_initials("St. George")


def test_a_booking_is_found_by_its_calendar_but_never_by_time_off():
    evs = week()
    on = {"mod-mon": ["staff"], "sun-valley": ["moab"]}
    evs["cals"] = pd.Series([on.get(i, []) for i in evs["event_id"]], index=evs.index, dtype=object)
    assert keys(find("rafting", evs=evs)) == ["sun-valley"]  # on the Moab Rafting calendar
    # The "On duty & time off" calendar holds duties: they are found as duties, never as time off.
    assert find("time off", evs=evs) == [] and find("off", evs=evs) == []
    assert "mod-mon" in keys(find("duty", evs=evs))


# ---------------------------------------------------------------------------
# The page's own parts
# ---------------------------------------------------------------------------
def test_what_a_click_opens(monkeypatch):
    import streamlit as st
    state: dict = {}
    went: list = []
    monkeypatch.setattr(st, "session_state", state)
    # The click switches page itself (one run of the next page, not three runs), never through a note for later.
    monkeypatch.setattr(st, "switch_page", went.append)
    monkeypatch.setattr(ui, "PAGES", {"home": "Home page", "my": "My schedule page"})
    lead = Viewer(PM)
    # A day opens Home on that day.
    find_page._pick(find("saturday")[0], lead, TODAY)
    assert went == ["Home page"] and state == {ui.DAY_KEY: date(2026, 12, 19)}
    # A person opens My schedule with them picked, from the day asked about.
    state.clear(), went.clear()
    find_page._pick(find("pat friday")[0], lead, TODAY)
    assert went == ["My schedule page"]
    assert (state["my_person"], state[ui.DAY_KEY]) == ("pat-ember", date(2026, 12, 18))
    # A staff member's own row opens their own schedule: nobody is picked for them.
    state.clear(), went.clear()
    find_page._pick(find("pat", role=STAFF, staff_id="pat-ember")[0], Viewer(STAFF, "pat-ember"), TODAY)
    assert went == ["My schedule page"] and "my_person" not in state and state[ui.DAY_KEY] == TODAY
    # A horse opens its bookings in Details, on this page (in the box's own run); a booking opens its own.
    state.clear(), went.clear()
    find_page._pick(find("pepper saturday")[0], lead, TODAY)
    assert went == []
    assert state == {"_rb_dialog": {"ids": ["ride-sat"], "page": "find", "heading": "Pepper · Sat Dec 19"}}
    state.clear()
    find_page._pick(find("sample scout troop")[0], lead, TODAY)
    assert state["_rb_dialog"] == {"ids": ["scout-fri"], "page": "find", "heading": "Archery · Sample Scout Troop"}
    # A page the menu doesn't have stays put.
    monkeypatch.setattr(ui, "PAGES", {})
    state.clear()
    find_page._pick(find("saturday")[0], lead, TODAY)
    assert went == [] and state[ui.DAY_KEY] == date(2026, 12, 19)


def test_who_is_free_opens_open_needs_on_that_day_and_program(monkeypatch):
    import streamlit as st
    state: dict = {}
    went: list = []
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(st, "switch_page", lambda page, **kw: went.append((page, kw)))
    monkeypatch.setattr(ui, "PAGES", {"needs": "Open needs page"})
    pm = Viewer(PM, programs=("Recreation",))
    find_page._pick(find_as("free saturday", pm)[0], pm, TODAY)
    assert went == [("Open needs page", {"query_params": {"tab": "free", "day": "2026-12-19"}})]
    # Who's free's Program list opens on what the search named (here My programs' first), and keeps it.
    assert (state[ui.DAY_KEY], state["free_code"], state["_rb_free_programs"]) == (
        date(2026, 12, 19), "Recreation", ["Recreation"])
    assert find_page._opens(find_as("free saturday", pm)[0], pm)
    assert find_page._hint(find_as("free saturday", pm)[0], pm) == "Open Who's free on Open needs"


def test_the_tips_say_yourself_only_when_there_is_someone_to_find():
    assert "yourself" in find_page._personal_tip(Viewer(STAFF, "pat-ember"))
    assert "yourself" in find_page._personal_tip(Viewer(VOL, "wren-vale"))
    for nobody in (Viewer(STAFF), Viewer(VOL)):  # e.g. signed in with an address not on the calendars
        tip = find_page._personal_tip(nobody)
        assert "yourself" not in tip and "horse" in tip


def test_the_date_in_the_tips_is_one_the_data_covers():
    assert find_page._date_hint(TODAY, COVERED) == "12/21"                            # a week on
    assert find_page._date_hint(TODAY, (date(2026, 11, 30), date(2026, 12, 17))) == "12/17"
    assert find_page._date_hint(date(2027, 2, 1), COVERED) == "1/4"                   # the data stops earlier


def test_result_icons_are_checked_names():
    assert set(find_page.ICONS.values()) <= set(icons.ICONS)
    assert find_page.SEARCH_ICON == icons.md("search")


@pytest.mark.parametrize("role", [r for r in C.VIEW_ROLES if r != C.DISPLAY_ROLE])
def test_find_is_in_every_menu(role):
    sections, more = ui.menu_for(role)
    assert "find" in [k for _, keys_ in sections for k in keys_] + more


# ---------------------------------------------------------------------------
# The page, as two roles (sample data; the app's clock stopped at a moment it covers)
# ---------------------------------------------------------------------------
@pytest.fixture
def pinned(monkeypatch):
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 14, 7, 0))


def _examples(at):
    return [b for b in at.button if (b.key or "").startswith("rb_find_ex")]


def _rows(at):
    return [b for b in at.button if (b.key or "").startswith("rb_find_r")]


def _words(at) -> str:
    return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [b.label for b in at.button])


def test_a_phone_gets_a_placeholder_that_fits_its_box(monkeypatch):
    """The box's hint was cut on a phone ("…or a day lik", cp3a #19): a phone gets a short one, a computer the long."""
    from roundup import ui
    from roundup.views import search as page
    at = run_page(monkeypatch, "find", PM)
    assert errors(at) == [] and at.text_input(key="find_q").proto.placeholder == page.PLACEHOLDER
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = run_page(monkeypatch, "find", PM)
    assert errors(at) == [] and at.text_input(key="find_q").proto.placeholder == page.PHONE_PLACEHOLDER
    assert len(page.PHONE_PLACEHOLDER) <= 32
    # With larger text on a phone the hint ran under the box's "0/120" (extra-large, Wave 22 lead): a shorter one,
    # measured to end before the count at extra-large text with the easier-to-read font too.
    monkeypatch.setattr(ui, "text_scale", lambda: 1.5)
    at = run_page(monkeypatch, "find", PM)
    assert errors(at) == [] and at.text_input(key="find_q").proto.placeholder == page.SHORT_PLACEHOLDER
    assert len(page.SHORT_PLACEHOLDER) <= 21


def test_a_program_manager_finds_a_person_and_a_group_in_one_step(monkeypatch, pinned, sample_snapshot):
    at = run_page(monkeypatch, "find", PM)
    assert errors(at) == [] and h1s(at) == ["Find"]
    examples = [b.label for b in _examples(at)]
    assert len(examples) == 3 and examples[0].startswith("When is ") and examples[1].startswith("Where's ")
    # An example fills the box and answers it: the person first, with what they teach and when.
    _examples(at)[0].click().run()
    assert errors(at) == [] and at.text_input(key="find_q").value == examples[0]
    teacher = examples[0].removeprefix("When is ").removesuffix(" teaching?")
    first = _rows(at)[0]
    assert first.label.startswith(f"**{teacher}**") and "next 7 days" in first.label
    # Picking them opens their schedule (My schedule, with them picked).
    first.click().run()
    assert errors(at) == []
    names = dict(zip(sample_snapshot.staff["staff_id"], sample_snapshot.staff["name"]))
    assert names[at.session_state["my_person"]] == teacher
    # A group: picking one of its bookings opens its details, the pop-up every page uses.
    at.text_input(key="find_q").input(examples[1]).run()
    _rows(at)[0].click().run()
    assert errors(at) == []
    opened = at.session_state["_rb_dialog"]
    assert opened["page"] == "find" and len(opened["ids"]) == 1
    # A volunteer is never a result, though sample mode may name them elsewhere.
    staff = sample_snapshot.staff
    volunteer = staff.loc[staff["role"] == "volunteer", "name"].iloc[0]
    at.text_input(key="find_q").input(volunteer.split()[0]).run()
    assert errors(at) == []
    assert not any(b.label.startswith(f"**{people.short_name(volunteer)}**") for b in _rows(at))
    # Nothing found says so plainly, says what to try, and offers the examples again.
    at.text_input(key="find_q").input("qqqzzzx").run()
    assert errors(at) == [] and _rows(at) == []
    assert "Nothing matches" in _words(at) and "Check the spelling" in _words(at)
    assert len(_examples(at)) == 3
    # ... and points to Who's free, for someone looking for cover.
    assert "Looking for who could cover? Type “free” and a day" in _words(at)
    [free] = [p for p in at.get("page_link") if p.proto.label == "See who's free"]
    assert free.proto.query_string == "tab=free"
    # "free saturday": Who's free that Saturday comes first.
    at.text_input(key="find_q").input("free saturday").run()
    assert errors(at) == [] and _rows(at)[0].label.startswith("**Who's free on Sat Dec 19 in ")


def test_a_staff_member_finds_themselves_and_any_horse_but_no_colleague(monkeypatch, pinned, sample_snapshot):
    at = run_page(monkeypatch, "find", STAFF)
    assert errors(at) == [] and h1s(at) == ["Find"]
    assert len(_examples(at)) == 3 and "You can find yourself, your own bookings" in _words(at)
    staff = sample_snapshot.staff
    names = dict(zip(staff["staff_id"], staff["name"]))
    me = at.session_state["view_person"]
    # Themselves: picking it opens My schedule, their own (nobody is picked for them).
    at.text_input(key="find_q").input(names[me]).run()
    mine = _rows(at)[0]
    assert mine.label.startswith(f"**{names[me]}**")
    mine.click().run()
    assert errors(at) == [] and "my_person" not in at.session_state
    # A colleague is never a result: at most the bookings they share.
    other = next(n for sid, n, role in zip(staff["staff_id"], staff["name"], staff["role"])
                 if sid != me and role == "instructor")
    at.text_input(key="find_q").input(other).run()
    assert errors(at) == [] and not any(b.label.startswith(f"**{other}**") for b in _rows(at))
    # Any horse, counting only their own bookings.
    resources = sample_snapshot.resources
    horse = resources.loc[resources["resource_type"] == "horse", "name"].iloc[0]
    at.text_input(key="find_q").input(horse).run()
    assert errors(at) == [] and "your schedule" in _words(at)


@pytest.mark.parametrize("role", [r for r in C.VIEW_ROLES if r not in (PM, STAFF, C.DISPLAY_ROLE)])
def test_every_other_role_opens_find(monkeypatch, pinned, role):
    at = run_page(monkeypatch, "find", role)
    assert errors(at) == [] and h1s(at) == ["Find"] and len(_examples(at)) == 3


def test_the_tv_board_role_never_sees_find(monkeypatch, pinned):
    at = run_page(monkeypatch, "find", C.DISPLAY_ROLE)
    assert errors(at) == [] and h1s(at) == []  # only the board


# ---------------------------------------------------------------------------
# Names, not codes (roundup/words.py)
# ---------------------------------------------------------------------------
def test_a_code_typed_finds_its_thing_and_the_result_reads_in_words():
    """'B05' and 'bus' both find the bus and say 'Bus 05' (its kind and number when the resources list gives it no
    other name), its trip reads 'Bus 05 · ...', a booking says its program in words, and a group facilitator shift
    never says 'GF'; typing the code still finds each one."""
    res = resources_df(("B05", "B05", "vehicle"), ("V12", "Van 12", "vehicle"))
    evs = events(ev("B05- Sample School pickup", start="2026-12-16 09:30", end="2026-12-16 11:00", vehicles=["B05"],
                    event_type="vehicle", event_id="bus-trip", program_code=""),
                 ev("AR - Sample Rehab Partners", start="2026-12-16 09:00", end="2026-12-16 10:15",
                    event_type="day group", program_code="AR", event_id="archery"),
                 ev("GF - Sample Veterans Retreat", start="2026-12-16 07:30", end="2026-12-16 15:30",
                    event_type="GF shift", program_code="", event_id="gf"))
    lead = Viewer(LEAD)
    for typed in ("B05", "bus"):
        found = find_as(typed, lead, evs=evs, res=res)
        assert [(r.kind, r.title) for r in found[:2]] == [("vehicle", "Bus 05"),
                                                         ("booking", "Bus 05 · Sample School pickup")], typed
        assert "B05" not in " ".join(r.text for r in found)
    archery = find_as("AR", lead, evs=evs, res=res)
    assert ("booking", "Archery · Sample Rehab Partners") in [(r.kind, r.title) for r in archery]
    gf = [r for r in find_as("GF", lead, evs=evs, res=res) if r.key == "gf"]
    assert [r.title for r in gf] == ["Sample Veterans Retreat"] and gf[0].what.startswith("Group facilitator shift")


def test_a_vehicles_bookings_each_lead_with_their_day(monkeypatch, pinned, sample_snapshot):
    """cp2 #30: a horse, room or vehicle opens its bookings as a list (views/details.many) whose every row starts with
    its day ("Thu Dec 17 · 8:00 AM · ..."), so bookings on different days never read as one; a row opens that
    booking's Details in the pop-up's place."""
    import re

    from roundup.views import details

    from .test_details_one import one_details
    one_details(monkeypatch)  # the lead's L4 seam, until ui.py's Details is details.draw
    at = run_page(monkeypatch, "find", PM)
    assert errors(at) == []
    res = sample_snapshot.resources
    # A vehicle first (cp2 #30's own case), then a room: the first with two bookings in the next 7 days. Its count is
    # every kind's ("1 lesson and 2 trips in the next 7 days": a van that carries a lesson's group too).
    for name in [*res.loc[res["resource_type"] == "vehicle", "name"].sort_values(),
                 *res.loc[res["resource_type"] == "room", "name"].sort_values()]:
        at.text_input(key="find_q").input(str(name)).run()
        [row] = [b for b in _rows(at) if b.label.startswith(f"**{name}**")] or [None]
        soon = re.search(r"(\d+ [a-z ]+?(?:(?:, | and )\d+ [a-z ]+?)*) in the next 7 days", row.label if row else "")
        many = sum(int(n) for n in re.findall(r"\d+", soon.group(1))) if soon else 0
        if many >= 2:
            break
    else:
        pytest.skip("no vehicle or room in the sample has two bookings in a week")
    row.click().run()
    assert errors(at) == []
    [box] = at.get("dialog")
    rows = [b for b in box.button if b.help == "Open its details"]
    assert len(rows) == many
    for b in rows:
        assert details.DAY_RE.match(b.label.replace("\\", "")), b.label
    rows[0].click().run()
    assert errors(at) == []
    [box] = at.get("dialog")
    said = " ".join(m.value for m in box.markdown)
    assert "data-part='facts'" in said  # that booking's Details (a van's own trip has no status line to show)
    assert any(b.label.startswith("Back to the") for b in box.button)


def test_a_result_wraps_after_a_slash_never_mid_word(monkeypatch, pinned):
    """A result's words ("Camp · Camps/Community/Education · ...") may wrap after a slash between names, never
    inside a word: a phone with extra-large text split "Educ|ation" (ui.soft_breaks)."""
    import re
    at = run_page(monkeypatch, "find", PM)
    for q in ("winter club", "camp"):
        at.text_input(key="find_q").input(q).run()
        slashed = [b.label for b in _rows(at) if re.search(r"[A-Za-z]{3}/[A-Za-z]{3}", b.label.replace("\u200b", ""))]
        if slashed:
            break
    else:
        pytest.skip("no result in the sample has words joined by a slash")
    assert errors(at) == []
    for label in slashed:
        assert not re.search(r"[A-Za-z]{3}/[A-Za-z]{3}", label), label
        assert "/\u200b" in label, label


def test_a_duty_never_says_its_name_twice():
    """Find read "Barn chores" over "Duty · Barn chores · ..." (cp3a #22): a duty's program is its own name, so its
    line names its department instead."""
    evs = events(ev("Barn chores", start="2026-12-15 07:30", end="2026-12-15 08:30", event_type="duty",
                    department="Equestrian", location="Equestrian Center", event_id="barn-tue", code="",
                    group_name=""))
    evs["program"] = "Barn chores"
    [r] = [r for r in find("barn chores", evs=evs) if r.key == "barn-tue"]
    assert r.title == "Barn chores" and r.what == "Duty · Equestrian", (r.title, r.what)
