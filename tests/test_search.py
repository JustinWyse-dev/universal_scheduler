"""Find (roundup/search.py, and the page in views/search.py): one box for a person, a booking, a horse, a room,
a vehicle, equipment or a day. Invented data only, and a stopped clock: nothing here depends on the real date.
The page runs in sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, search
from roundup.search import Query, Viewer

from .conftest import ev, events, person, resources_df, staff_df
from .test_pages import errors, h1s, run_page

TODAY = date(2026, 12, 14)          # a Monday
NOW = datetime(2026, 12, 14, 7, 0)  # before the day's first booking
LEAD, PM, STAFF, VOL = "Leadership", "Program manager", "Staff member", "Volunteer"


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


def find(query: str, role: str = LEAD, staff_id: str = "", names: bool = True, evs=None, **kw):
    return search.search(query, week() if evs is None else evs, team(), things(), TODAY,
                         Viewer(role, staff_id, names), now=NOW, **kw)


def keys(results) -> list[str]:
    return [r.key for r in results]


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


@pytest.mark.parametrize("query", ["Saturday", "sat", "12/19", "Dec 19", "19th December", "2026-12-19"])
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
    later = find("1/20", covered=(date(2026, 11, 30), date(2027, 1, 4)))  # next January, the nearest one
    assert later[0].title == "Wednesday, January 20, 2027"
    assert later[0].detail == "Outside the data, which covers Nov 30 – Jan 4, 2027"


def test_whats_pepper_doing_saturday():
    found = find("What's Pepper doing Saturday?")
    pepper = found[0]
    assert (pepper.kind, pepper.title, pepper.what, pepper.exact) == ("horse", "Pepper", "Horse", True)
    assert pepper.detail == "1 lesson on Sat Dec 19 · at 10:00 AM"
    assert pepper.event_ids == ("ride-sat",)
    assert keys(found) == ["Pepper", "ride-sat"]


def test_rooms_vehicles_and_equipment_say_when_they_are_next_used():
    van = find("van")
    assert [(r.kind, r.title, r.what) for r in van] == [("vehicle", "Van 12", "Vehicle"),
                                                         ("booking", "V12- Sample School field trip",
                                                          "Vehicle trip · Recreation")]
    assert van[0].detail == "1 trip in the next 7 days · next: Wed 8:00 AM"
    room = find("mpr2")[0]
    assert (room.kind, room.detail) == ("room", "1 group in the next 7 days · next: Fri 9:00 AM")
    bikes = find("fat tire")[0]
    assert (bikes.kind, bikes.what) == ("equipment", "Bike fleet")
    assert bikes.detail == "1 group in the next 7 days · next: tomorrow 12:45 PM"


def test_a_word_that_reads_as_a_day_can_be_part_of_a_name():
    assert keys(find("sun valley")) == ["sun-valley"]  # "sun" alone would be Sunday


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


def test_examples_come_from_the_schedule_and_each_finds_something():
    lead = search.examples(week(), team(), things(), TODAY, Viewer(LEAD, "", True), now=NOW)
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


def test_volunteers_are_never_found_or_named_where_names_are_off():
    assert find("wren", names=False) == [] and find("Wren Vale", names=False) == []
    for r in find("scout troop", names=False) + find("friday", names=False) + find("pat", names=False):
        assert "Wren" not in r.text and "Vale" not in r.text and not r.volunteer


def test_where_volunteers_may_be_named_only_by_first_name_and_initial():
    found = find("wren")
    wren = found[0]
    assert (wren.kind, wren.title, wren.volunteer, wren.what) == ("person", "Wren V.", True, "Volunteer · Recreation")
    assert wren.detail == "Volunteers at 1 group in the next 7 days · next: Fri 9:00 AM"
    assert keys(found) == ["wren-vale", "scout-fri"]
    assert find("vale") == []  # never by surname
    assert all("Vale" not in r.text for r in find("scout troop"))
    assert keys(find("wren", role=VOL, staff_id="wren-vale")) == ["wren-vale", "scout-fri"]  # themselves
    assert keys(find("sky", role=VOL, staff_id="wren-vale")) == []  # not on any of their spots


@pytest.mark.parametrize("query", ["J.W.", "jw", "M.R.", "m.r.", "quill", "Quill Example", "zebra"])
def test_participants_riders_and_notes_are_never_searched(query):
    assert find(query) == []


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
    # Nothing found says so plainly, says what to try, and offers the examples again.
    at.text_input(key="find_q").input("qqqzzzx").run()
    assert errors(at) == [] and _rows(at) == []
    assert "Nothing matches" in _words(at) and "Check the spelling" in _words(at)
    assert len(_examples(at)) == 3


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
