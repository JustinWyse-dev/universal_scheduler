"""Who could cover a ski lesson and the ski checks that need the people (roundup/skicover.py): check-offs (never a
pass when Roundup can't check), ski availability, the three Who could cover lists and their order, the same-half
facts, the Deer Valley line, the must-rules on a lesson (AUD-08, AUD-09), the preferences (SKI-PREF-01 to 03) and
the lesson coverage sheet's requests. Every number and on/off comes from the catalog at call time.

Invented data only: an invented Saturday on the ski sheet, its people and an invented check-off mapping."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import catalog, needs, planning, rules, skicover, skidays
from roundup import config as C
from roundup.skischema import CHECKOFF_COLUMNS, COVER_EXTRA, COVERAGE_COLUMNS, SHEET_COLUMNS

from .conftest import ev, events, person, staff_df

MON, TUE, WED = "2026-12-07", "2026-12-08", "2026-12-09"
SAT, SUN = "2026-12-12", "2026-12-13"
TIMES = {"AM": ("09:00", "11:30"), "PM": ("12:30", "15:00")}
NOT_STAFFED = "NOT STAFFED: needs an instructor"
SKI = {"source": "ski_schedule", "department": "Ski & Snowboard", "code": "SKI"}
# An invented mapping (the catalog's own is tested once, below): "two-track" and "slider" aren't in it.
MAPPING = {"bi-ski": ("Bi-ski",), "mono-ski": ("Mono-ski",)}
DISCIPLINES = ("bi-ski", "bi ski", "mono-ski", "mono", "two-track", "slider")

PEOPLE = {
    "ari-alder": "Ari Alder",    # on the grid, nothing else: Same resort
    "bo-birch": "Bo Birch",      # on the grid, a Deer Valley lesson that afternoon: Resort change
    "cy-cedar": "Cy Cedar",      # not on the grid, nothing that day: Call list
    "di-dogwood": "Di Dogwood",  # on the grid, not checked off for a bi-ski lesson
    "ed-elm": "Ed Elm",          # on the grid, another department's booking that day
    "flo-fir": "Flo Fir",        # on the grid, a lesson already that morning
    "gus-gale": "Gus Gale",      # on the grid, an approved coverage request that morning (with a sub)
    "hal-hazel": "Hal Hazel",    # on time off that day
    "ivy-iris": "Ivy Iris",      # not on the grid, a ski meeting that afternoon
    "jo-juniper": "Jo Juniper",  # on the grid, every check-off and the most equipment lessons: last
    "kai-kestrel": "Kai Kestrel",  # on the grid, a home lesson that afternoon and one on Wednesday
    "lu-larch": "Lu Larch",      # on the grid, an approved coverage request for the whole day (no sub)
    "mo-maple": "Mo Maple",      # on the grid, an open request (not approved): still free
    "val-vine": "Val Vine",      # a volunteer: never listed
}
GRID = {SAT: ("ari-alder", "bo-birch", "di-dogwood", "ed-elm", "flo-fir", "gus-gale", "jo-juniper", "kai-kestrel",
              "lu-larch", "mo-maple"),
        SUN: ("di-dogwood", "gus-gale"), MON: ("jo-juniper",), TUE: ("jo-juniper",), WED: ("kai-kestrel",)}
# event id, day, half, instructor, resort, section, lesson type, discipline, the sheet's start time
LESSONS = (
    ("need", SAT, "AM", "", "", "Single", "Ski", "bi-ski", "09:00"),            # the lesson to cover
    ("flo-am", SAT, "AM", "flo-fir", "", "Single", "Ski", "mono-ski", "09:30"),
    ("eq-am", SAT, "AM", "", "", "Equipment", "Equipment", "bi-ski", "09:00"),
    ("dv-am", SAT, "AM", "", "DV", "Single", "Ski", "bi-ski", "09:00"),
    ("bo-dv", SAT, "PM", "bo-birch", "DV", "Single", "Ski", "two-track", "12:30"),
    ("kai-pm", SAT, "PM", "kai-kestrel", "", "Priority Booking", "Ski", "", "12:30"),
    ("hal-pm", SAT, "PM", "hal-hazel", "", "Single", "Ski", "bi-ski", "13:00"),
    ("kai-wed", WED, "AM", "kai-kestrel", "", "Single", "Ski", "bi-ski", "09:00"),
    ("jo-mon", MON, "AM", "jo-juniper", "", "Equipment", "Equipment", "bi-ski", "09:00"),
    ("jo-mon2", MON, "AM", "jo-juniper", "", "Single", "Ski", "bi-ski", "10:00"),
    ("jo-tue", TUE, "AM", "jo-juniper", "", "Equipment", "Equipment", "bi-ski", "09:00"),
    ("cy-sun", SUN, "AM", "cy-cedar", "", "Single", "Ski", "bi-ski", "09:00"),
    ("di-sun", SUN, "AM", "di-dogwood", "", "Single", "Ski", "mono-ski", "09:00"),
    ("gus-sun", SUN, "PM", "gus-gale", "", "Single", "Ski", "bi-ski", "12:30"),
)
CHECKOFFS = {sid: ("Bi-ski",) for sid in PEOPLE} | {
    "di-dogwood": ("Mono-ski",),
    "jo-juniper": ("Bi-ski", "Mono-ski", "Two-track", "Snowboard", "Ski bike", "VI")}
COVERAGE = (  # request id, staff id, day, half, resort, section, requested on, state, sub
    ("r-gus", "gus-gale", SAT, "AM", "", "Single", "2026-11-20", "approved", "ari-alder"),
    ("r-lu", "lu-larch", SAT, "", "", "", "2026-11-20", "approved", ""),
    ("r-mo", "mo-maple", SAT, "AM", "", "", "2026-11-20", "open", ""),
    ("r-di", "di-dogwood", SUN, "AM", "", "Single", "2026-11-20", "approved", ""),
    ("r-gus2", "gus-gale", SUN, "PM", "", "Single", "2026-11-20", "approved", "kai-kestrel"),
    ("r-pend", "mo-maple", SUN, "PM", "", "", "2026-11-20", "pending", "jo-juniper"),
)


def team() -> pd.DataFrame:
    return staff_df(*(person(sid, role="volunteer" if sid == "val-vine" else "instructor", name=name,
                             department="Ski & Snowboard") for sid, name in PEOPLE.items()))


def _sheet_row(**kw) -> dict:
    r = dict.fromkeys([*SHEET_COLUMNS, "event_id"], "")
    r.update(kw)
    return r


def sheet_rows() -> pd.DataFrame:
    rows = []
    for day, who in GRID.items():
        rows += [_sheet_row(date=day, half=h, kind="shift", title="Instructor", instructor=PEOPLE[sid])
                 for sid in who for h in ("AM", "PM")]
    rows += [_sheet_row(date=SAT, half=h, kind="off", title="OFF", instructor=PEOPLE["hal-hazel"]) for h in ("AM", "PM")]
    for eid, day, half, sid, resort, section, kind, discipline, start in LESSONS:
        rows.append(_sheet_row(date=day, half=half, kind="lesson", title=f"{kind} lesson · N.H.",
                               instructor=PEOPLE.get(sid, ""), start=start, section=section, lesson_type=kind,
                               resort=resort, initials="P.Q." if eid == "flo-am" else "N.H.", discipline=discipline,
                               event_id=eid))
    # Below the grid: the sheet's record of a cancellation, never a lesson.
    rows.append(_sheet_row(date=SAT, half="AM", kind="lesson", title="Ski lesson · X.Y.", below_grid="1",
                           discipline="bi-ski", event_id="below"))
    return pd.DataFrame(rows, columns=[*SHEET_COLUMNS, "event_id"])


def world_events() -> pd.DataFrame:
    out = []
    for day, who in GRID.items():
        out += [ev("Ski & Snowboard shift", start=f"{day} 08:30", end=f"{day} 15:30", event_id=f"shift-{day}-{sid}",
                   staff=[sid], event_type="staff shift", **{**SKI, "code": ""}) for sid in who]
    out.append(ev("Hal Hazel OFF", start=f"{SAT} 00:00", end=f"{SUN} 00:00", event_id="hal-off", all_day=True,
                  staff=["hal-hazel"], event_type="time off", **{**SKI, "code": ""}))
    for eid, day, half, sid, resort, _section, kind, _discipline, _start in LESSONS:
        notes = "; ".join(x for x in ("" if sid else NOT_STAFFED, f"At {C.SKI_RESORTS[resort]}" if resort else "")
                          if x)
        out.append(ev(f"{kind} lesson · N.H.", start=f"{day} {TIMES[half][0]}", end=f"{day} {TIMES[half][1]}",
                      event_id=eid, staff=[sid] if sid else [], notes=notes, event_type="individual lesson", **SKI))
    out.append(ev("Ski lesson · X.Y.", start=f"{SAT} 09:00", end=f"{SAT} 11:30", event_id="below", status="cancelled",
                  event_type="individual lesson", **SKI))
    out.append(ev("AR - Sample Group", start=f"{SAT} 16:00", end=f"{SAT} 17:00", event_id="ed-rec", staff=["ed-elm"]))
    out.append(ev("Ski & Snowboard team meeting", start=f"{SAT} 13:00", end=f"{SAT} 14:00", event_id="ivy-meet",
                  staff=["ivy-iris"], department="Ski & Snowboard", event_type="meeting", code=""))
    return events(*out)


def checkoffs() -> pd.DataFrame:
    return pd.DataFrame([{"staff_id": sid, "checkoff": c, "new_hire": ""} for sid, cs in CHECKOFFS.items() for c in cs],
                        columns=list(CHECKOFF_COLUMNS))


def coverage(*rows: tuple) -> pd.DataFrame:
    return pd.DataFrame([dict(zip(COVERAGE_COLUMNS, r)) for r in (rows or COVERAGE)], columns=list(COVERAGE_COLUMNS))


def ski(mapping=MAPPING, **kw) -> skicover.Inputs:
    return skicover.Inputs(kw.get("rows", sheet_rows()), kw.get("checkoffs", checkoffs()),
                           kw.get("coverage", coverage()), mapping)


@pytest.fixture
def world():
    df, staff = world_events(), team()
    return SimpleNamespace(events=df, staff=staff, ski=ski(), by_id={e["event_id"]: e for e in df.to_dict("records")})


def spec(w, eid: str = "need") -> dict:
    return skicover.spec_of(w.by_id[eid], w.ski)


def ids(people: list[dict]) -> list[str]:
    return [p["staff_id"] for p in people]


# ---------------------------------------------------------------------------
# The lesson a cover is for, and what Roundup knows of the sheets
# ---------------------------------------------------------------------------
def test_spec_of_reads_the_lesson_from_its_event_and_its_row(world):
    assert spec(world) == {"day": date(2026, 12, 12), "half": "AM", "start": pd.Timestamp(f"{SAT} 09:00"),
                           "end": pd.Timestamp(f"{SAT} 11:30"), "resort": "", "section": "Single",
                           "discipline": "bi-ski", "equipment": False, "event_id": "need", "booking_key": ""}
    flo = skicover.spec_of(pd.Series(world.by_id["flo-am"]), world.ski.ski_rows)  # a row of a frame, or a dict
    assert (flo["start"], flo["discipline"]) == (pd.Timestamp(f"{SAT} 09:30"), "mono-ski")
    assert (spec(world, "eq-am")["equipment"], spec(world, "bo-dv")["resort"]) == (True, "DV")
    # An event the sheet has no row for: its own times, its half from its start.
    other = skicover.spec_of(ev("Ski lesson · A.B.", start=f"{SAT} 13:00", end=f"{SAT} 15:00", event_id="x"), world.ski)
    assert (other["half"], other["section"], other["discipline"], other["equipment"]) == ("PM", "", "", False)


def test_is_sheet_lesson(world):
    lesson = world.by_id["need"]
    assert skicover.is_sheet_lesson(lesson) and skicover.is_sheet_lesson(lesson, world.ski)
    assert skicover.is_sheet_lesson(lesson, world.ski.ski_rows)
    assert not skicover.is_sheet_lesson(world.by_id["shift-2026-12-12-ari-alder"])
    assert not skicover.is_sheet_lesson(world.by_id["ed-rec"]) and not skicover.is_sheet_lesson(None)
    # A shared program the sheet makes a session of: a lesson type, but no lesson row on the grid.
    session = {**lesson, "event_id": "program-x", "event_type": "session"}
    assert skicover.is_sheet_lesson(session) and not skicover.is_sheet_lesson(session, world.ski)
    assert not skicover.is_sheet_lesson(world.by_id["below"], world.ski)  # below the grid


def test_inputs_is_none_without_ski_rows():
    assert skicover.inputs(SimpleNamespace()) is None
    assert skicover.inputs(SimpleNamespace(ski_rows=pd.DataFrame())) is None
    found = skicover.inputs(SimpleNamespace(ski_rows=sheet_rows(), ski_checkoffs=checkoffs(),
                                            ski_coverage=pd.DataFrame(columns=list(COVERAGE_COLUMNS))))
    assert isinstance(found, skicover.Inputs) and found.coverage is None and found.mapping is None
    assert len(found.checkoffs) == len(checkoffs())


# ---------------------------------------------------------------------------
# Check-offs: never a pass when Roundup can't check
# ---------------------------------------------------------------------------
def test_checked_off_is_true_false_or_none(world):
    s = world.ski
    assert skicover.checked_off("ari-alder", "bi-ski", s) is True
    assert skicover.checked_off("ari-alder", "Bi Ski", s) is True  # no case, hyphens or extra spaces
    assert skicover.checked_off("di-dogwood", "bi-ski", s) is False
    assert skicover.checked_off("nobody-here", "bi-ski", s) is False
    assert skicover.checked_off("ari-alder", "slider", s) is None      # no mapping
    assert skicover.checked_off("ari-alder", "", s) is None            # the sheet doesn't say
    assert skicover.checked_off("ari-alder", "bi-ski", ski(checkoffs=None)) is None  # no check-offs on file
    assert skicover.checked_off("ari-alder", "bi-ski", None) is None


def test_the_catalogs_mapping_when_none_is_given(world):
    s = ski(mapping=None)
    assert skicover.checked_off("jo-juniper", "two-track", s) is True   # the catalog maps two-track
    assert skicover.checked_off("bo-birch", "two-track", s) is False
    assert skicover.checked_off("ari-alder", "slider", s) is None       # left out of the catalog on purpose
    cover = skicover.cover_lists({**spec(world), "discipline": "slider"}, world.events, world.staff,
                                 planning.Plans(), s)
    assert cover == skicover.Cover([], [], [], "Can't check: no mapping.")


def test_who_could_cover_says_why_it_cant_check_and_lists_nobody(world):
    plans = planning.Plans()
    found = {disc: skicover.cover_lists({**spec(world), "discipline": disc}, world.events, world.staff, plans,
                                        world.ski) for disc in ("slider", "")}
    assert found["slider"] == skicover.Cover([], [], [], "Can't check: no mapping.")
    assert found[""] == skicover.Cover([], [], [], "Can't check yet: needs discipline.")
    none_on_file = skicover.cover_lists(spec(world), world.events, world.staff, plans, ski(checkoffs=None))
    assert none_on_file == skicover.Cover([], [], [], "Can't check yet: needs check-offs.")
    assert skicover.people(none_on_file) == []


# ---------------------------------------------------------------------------
# Who could cover
# ---------------------------------------------------------------------------
def test_three_lists_each_by_fewest_equipment_lessons_then_lessons_then_name(world):
    cover = skicover.cover_lists(spec(world), world.events, world.staff, planning.Plans(), world.ski)
    assert cover.cant_check == ""
    # Never seniority or how many check-offs: Jo has every check-off and the most equipment lessons, so is last.
    assert ids(cover.same_resort) == ["ari-alder", "mo-maple", "kai-kestrel", "jo-juniper"]
    assert ids(cover.resort_change) == ["bo-birch"]
    assert ids(cover.call_list) == ["cy-cedar"]
    assert ids(skicover.people(cover)) == [*ids(cover.same_resort), *ids(cover.resort_change), *ids(cover.call_list)]
    jo = cover.same_resort[-1]
    assert (jo["equipment_lessons"], jo["lessons"], jo["words"]) == (2, 3, "2 equipment lessons · 3 lessons this week")
    assert cover.resort_change[0]["words"] == "1 lesson this week"  # no "0 equipment lessons" (G22)
    for name in skicover.LISTS:
        for p in getattr(cover, name):
            assert list(p) == [*needs.FREE_COLUMNS, *COVER_EXTRA] == skicover.COVER_COLUMNS  # fixes reads them all
            assert p["list"] == name and p["role"] != "volunteer"
    by = {p["staff_id"]: p for p in skicover.people(cover)}
    assert by["ari-alder"]["status"] == needs.AT_WORK and by["cy-cedar"]["status"] == needs.OFF_SHIFT


def test_week_words_in_real_plurals():
    assert skicover.week_words(1, 4) == "1 equipment lesson · 4 lessons this week"
    assert skicover.week_words(0, 1) == "1 lesson this week"  # never a zero count on a cover card (G22)
    assert skicover.week_words(0, 0) == "no lessons this week"


def test_who_could_cover_leaves_out_the_skipped_whoever_is_on_it_and_who_said_they_cant(world):
    plans = planning.Plans(confirmations=pd.DataFrame([{
        "id": 1, "event_id": "need", "staff_id": "ari-alder", "state": "declined", "note": "", "by_role": "Staff member",
        "status": "active", "created_at": "2026-12-10 10:00"}]))
    cover = skicover.cover_lists(spec(world), world.events, world.staff, plans, world.ski, skip=("kai-kestrel",))
    assert ids(cover.same_resort) == ["mo-maple", "jo-juniper"]
    # Someone on the lesson already is never listed for it.
    assigned = planning.Plans(assignments=pd.DataFrame([{"id": 1, "event_id": "need", "kind": "staff",
                                                         "value": "mo-maple", "replaces": "", "status": "published"}]))
    merged = planning.merge(world.events, assigned, world.staff)
    on_it = skicover.cover_lists(spec(world), merged, world.staff, assigned, world.ski)
    assert "mo-maple" not in ids(skicover.people(on_it)) and "ari-alder" in ids(on_it.same_resort)


def test_available_and_why_someone_is_left_out(world):
    s, df = world.ski, world.events
    reasons = {sid: skicover.left_out_reason(sid, spec(world), df, s) for sid in PEOPLE if sid != "val-vine"}
    assert reasons == {
        "ari-alder": "", "bo-birch": "", "cy-cedar": "", "jo-juniper": "", "kai-kestrel": "", "mo-maple": "",
        "di-dogwood": skicover.NOT_CHECKED_OFF,
        "gus-gale": skicover.ON_TIME_OFF, "hal-hazel": skicover.ON_TIME_OFF, "lu-larch": skicover.ON_TIME_OFF,
        "ed-elm": skicover.BOOKED_ELSEWHERE, "flo-fir": skicover.BOOKED_ELSEWHERE, "ivy-iris": skicover.BOOKED_ELSEWHERE}
    # Check-offs aren't availability: Di is free to teach, just not checked off for this one.
    free = {sid for sid in PEOPLE if skicover.available(sid, spec(world), df, s)}
    assert free == {"ari-alder", "bo-birch", "cy-cedar", "di-dogwood", "jo-juniper", "kai-kestrel", "mo-maple",
                    "val-vine"}
    # The words never name a discipline or a reason for time off.
    for words in reasons.values():
        assert not any(d in words.lower() for d in DISCIPLINES)
    # A lesson's own instructor isn't "booked elsewhere" for it.
    assert skicover.left_out_reason("flo-fir", {**spec(world, "flo-am"), "discipline": "bi-ski"}, df, s) == ""


def test_free_counts_count_who_is_free_for_the_whole_half_day_never_a_volunteer(world):
    s, df, staff = world.ski, world.events, world.staff
    # Saturday morning: Ari, Bo, Cy, Di, Jo, Kai and Mo. Never Flo (a lesson at 9:30), Ed or Ivy (booked elsewhere
    # that day), Gus, Hal or Lu (time off), and never Val, a volunteer. Check-offs don't count here: Di is free.
    assert skicover.free_counts(s, SAT, "AM", events=df, staff=staff) == (7, 0)
    # The afternoon: Flo and Gus are free then; Bo, Kai, Hal and Ivy are not.
    assert skicover.free_counts(s, SAT, "PM", events=df, staff=staff) == (7, 0)
    # A booking in part of the half day takes them out of the whole of it.
    part = events(*df.to_dict("records"), ev("Ski & Snowboard team meeting", start=f"{SAT} 11:00",
                                             end=f"{SAT} 11:15", event_id="jo-meet", staff=["jo-juniper"],
                                             department="Ski & Snowboard", event_type="meeting", code=""))
    assert skicover.free_counts(s, SAT, "AM", events=part, staff=staff) == (6, 0)
    # On call (on the day's grid, as the sheet's flex rows are) counts among the free; a volunteer marked on call is
    # still never counted.
    called = events(*df.to_dict("records"),
                    *(ev(f"{PEOPLE[sid]} on call", start=f"{SAT} 00:00", end=f"{SUN} 00:00", event_id=f"call-{sid}",
                         all_day=True, staff=[sid], event_type="on call", **{**SKI, "code": ""})
                      for sid in ("ari-alder", "val-vine")))
    assert skicover.free_counts(s, SAT, "AM", events=called, staff=staff) == (7, 1)
    # Val, with nothing that day, would be free as an instructor: only being a volunteer kept them out.
    as_staff = staff.assign(role=["instructor"] * len(staff))
    assert skicover.free_counts(s, SAT, "AM", events=df, staff=as_staff) == (8, 0)
    # Nothing to count from: no sheet, no such half, no staff list.
    assert skicover.free_counts(None, SAT, "AM", events=df, staff=staff) == (0, 0)
    assert skicover.free_counts(s, SAT, "Evening", events=df, staff=staff) == (0, 0)
    assert skicover.free_counts(s, SAT, "AM", events=df, staff=staff.iloc[0:0]) == (0, 0)


def test_same_half_gives_the_other_lessons_then_as_facts(world):
    lessons = skidays.lessons(world.events, world.ski.ski_rows, staff=world.staff)
    found = skicover.same_half(spec(world), lessons)
    assert list(found["event_id"]) == ["flo-am"]  # same day, half, resort and section; never the lesson itself
    assert list(found["words"]) == ["9:30 AM · Single · P.Q. · Flo Fir"]
    nobody = skicover.same_half(spec(world, "flo-am"), lessons)
    assert list(nobody["words"]) == ["9:00 AM · Single · N.H. · No instructor"]
    text = " ".join(found["words"]).lower()
    assert not any(w in text for w in ("combine", "merge", "join", "together", "share", "pair", "instead"))
    assert skicover.same_half(spec(world), lessons.iloc[0:0]).empty


# ---------------------------------------------------------------------------
# The Deer Valley line
# ---------------------------------------------------------------------------
def test_the_deer_valley_line_within_the_catalogs_hours():
    dv = {"resort": "DV", "start": pd.Timestamp(f"{SAT} 09:00"), "end": pd.Timestamp(f"{SAT} 11:30")}
    start = dv["start"]
    assert skicover.dv_line(dv, start - pd.Timedelta(hours=30)) == skicover.DV_WORDS
    assert skicover.dv_line(dv, start - pd.Timedelta(hours=60)) == ""
    assert skicover.dv_line({**dv, "resort": "CY"}, start - pd.Timedelta(hours=30)) == ""
    assert skicover.dv_line({**dv, "resort": ""}, start - pd.Timedelta(hours=30)) == ""
    assert skicover.dv_line(dv, start + pd.Timedelta(hours=1)) == skicover.DV_WORDS  # while it runs
    assert skicover.dv_line(dv, start + pd.Timedelta(hours=3)) == ""                 # over
    with catalog.using({"ski_dv_change": {"settings": {"hours": 72}}}):
        assert skicover.dv_line(dv, start - pd.Timedelta(hours=60)) == skicover.DV_WORDS
    with catalog.using({"ski_dv_change": {"enabled": False}}):
        assert skicover.dv_line(dv, start - pd.Timedelta(hours=30)) == ""
    assert skicover.DV_WORDS == "Changing this instructor means a call to Deer Valley."


# ---------------------------------------------------------------------------
# The must-rules on a lesson: AUD-08 and AUD-09
# ---------------------------------------------------------------------------
def _problems(w, frame=None, staff="team", s=None) -> dict[str, list[tuple]]:
    frame = w.events if frame is None else frame
    staff = w.staff if staff == "team" else staff
    s = s or w.ski
    rows = s.ski_rows[s.ski_rows["kind"] == "lesson"]
    out = {}
    for r in rows.to_dict("records"):
        found = skicover.must_problems(r, frame, staff, s)
        if found:
            out[r["event_id"]] = [(p.label, p.severity, p.words, p.cant_check, p.needs) for p in found]
    return out


EXPECTED = {
    "flo-am": [("AUD-08", "conflict", "Flo F. isn't checked off for this lesson.", False, "")],
    "bo-dv": [("AUD-08", "unknown", "Can't check: no mapping.", True, "mapping")],
    "kai-pm": [("AUD-08", "unknown", "Can't check yet: needs discipline.", True, "discipline")],
    "hal-pm": [("AUD-09", "conflict", "Hal H. is on time off then.", False, "")],
    "jo-mon": [("AUD-09", "conflict", "Jo J. has 2 lessons that morning.", False, "")],
    "jo-mon2": [("AUD-09", "conflict", "Jo J. has 2 lessons that morning.", False, "")],
    "cy-sun": [("AUD-09", "conflict", "Cy C. isn't on that day's grid.", False, "")],
    "di-sun": [("AUD-09", "conflict", "Di D. is on time off then.", False, "")],
    "gus-sun": [("AUD-09", "conflict", "Approved for a sub: update the sheet.", False, "")],
}


def test_must_problems_on_each_lesson(world):
    found = _problems(world)
    assert found == EXPECTED  # nothing for a lesson with no instructor (AUD-10's), nor one below the grid
    for problems in found.values():
        for label, _sev, words, _cant, _needs in problems:
            assert not any(d in words.lower() for d in DISCIPLINES), words  # never the discipline
    problem = skicover.must_problems(world.ski.ski_rows[world.ski.ski_rows["event_id"] == "flo-am"].iloc[0],
                                     world.events, world.staff, world.ski)[0]
    assert (problem.rule, problem.label) == ("ski_aud_08", "AUD-08")


def test_must_problems_read_the_marked_schedule_and_time_off_approved_in_roundup(world):
    # Merged (planning.merge marks each lesson with who is on time off): the same answers.
    assert _problems(world, planning.merge(world.events, planning.Plans(), world.staff)) == EXPECTED
    # Kai's Wednesday lesson, with time off approved in Roundup.
    plans = planning.Plans(availability_exceptions=pd.DataFrame([{
        "id": 1, "staff_id": "kai-kestrel", "day": WED, "start_time": None, "end_time": None, "kind": "off",
        "status": "approved"}]))
    found = _problems(world, planning.merge(world.events, plans, world.staff))
    assert found["kai-wed"] == [("AUD-09", "conflict", "Kai K. is on time off then.", False, "")]


def test_must_problems_names_come_from_the_sheet_without_the_staff_list(world):
    assert _problems(world, staff=None) == EXPECTED


def test_must_problems_nothing_without_the_sheet_or_for_a_row_that_isnt_a_lesson(world):
    row = world.ski.ski_rows[world.ski.ski_rows["event_id"] == "flo-am"].iloc[0].to_dict()
    assert skicover.must_problems(row, world.events, world.staff, None) == []
    assert skicover.must_problems({**row, "below_grid": "1"}, world.events, world.staff, world.ski) == []
    assert skicover.must_problems({**row, "kind": "shift"}, world.events, world.staff, world.ski) == []
    assert skicover.must_problems({**row, "event_id": ""}, world.events, world.staff, world.ski) == []
    # A skidays.lessons row works as well as the sheet's.
    lessons = skidays.lessons(world.events, world.ski.ski_rows, staff=world.staff)
    flo = lessons[lessons["event_id"] == "flo-am"].iloc[0]
    assert [p.words for p in skicover.must_problems(flo, world.events, world.staff, world.ski)] == \
        ["Flo F. isn't checked off for this lesson."]


def test_must_problems_follow_the_rules_tab(world):
    with catalog.using({"ski_aud_08": {"enabled": False}}):
        assert not any(p[0] == "AUD-08" for ps in _problems(world).values() for p in ps)
    with catalog.using({"ski_checked_off": {"enabled": False}}):
        assert not any(p[0] == "AUD-08" for ps in _problems(world).values() for p in ps)
    with catalog.using({"ski_aud_09": {"enabled": False}}):
        assert not any(p[0] == "AUD-09" for ps in _problems(world).values() for p in ps)
    with catalog.using({"ski_one_lesson_per_half": {"enabled": False}}):
        found = _problems(world)
        assert "jo-mon" not in found and found["cy-sun"] == EXPECTED["cy-sun"]
    with catalog.using({"ski_available": {"enabled": False}}):
        found = _problems(world)
        assert set(found) == {"flo-am", "bo-dv", "kai-pm", "jo-mon", "jo-mon2"}
    with catalog.using({"ski_aud_09": {"severity": "check"}}):
        found = _problems(world)
        assert found["cy-sun"][0][1] == "check" and found["flo-am"][0][1] == "conflict"
    # A can't-check stays neutral whatever the rule's severity.
    with catalog.using({"ski_aud_08": {"severity": "check"}}):
        assert _problems(world)["bo-dv"][0][1] == "unknown"


# ---------------------------------------------------------------------------
# Preferences: SKI-PREF-01 to 03
# ---------------------------------------------------------------------------
NAMES = {"ari-alder": "Ari Alder", "bo-birch": "Bo Birch", "cy-cedar": "Cy Cedar", "di-dogwood": "Di Dogwood",
         "ed-elm": "Ed Elm", "jo-juniper": "Jo Juniper"}


def les(*rows: tuple) -> pd.DataFrame:
    """A skidays.lessons frame: (event id, day, half, staff ids, resort, pkey, initials, lesson type)."""
    out = []
    for eid, day, half, staff, resort, pkey, initials, kind in rows:
        start = pd.Timestamp(f"{day} {TIMES[half][0]}")
        out.append({**dict.fromkeys(skidays.COLUMNS, ""), "event_id": eid, "day": pd.Timestamp(day).date(),
                    "half": half, "start": start, "end": start + pd.Timedelta(minutes=150), "resort": resort,
                    "pkey": pkey, "initials": initials, "lesson_type": kind,
                    "section": "Equipment" if kind == "Equipment" else "Single", "staff": list(staff),
                    "instructor": ", ".join(NAMES[s] for s in staff)})
    return pd.DataFrame(out, columns=skidays.COLUMNS)


def _participants() -> pd.DataFrame:
    return les(("k1-a", MON, "AM", ["ari-alder"], "", "s-0001", "A.B.", "Ski"),
               ("k1-b", TUE, "AM", ["bo-birch"], "", "s-0001", "A.B.", "Ski"),
               ("k1-c", WED, "AM", ["cy-cedar"], "", "s-0001", "A.B.", "Ski"),
               ("k1-d", SAT, "AM", ["di-dogwood"], "", "s-0001", "A.B.", "Ski"),
               ("k1-e", SAT, "PM", ["ari-alder"], "", "s-0001", "A.B.", "Ski"),
               ("k2-a", MON, "PM", ["ari-alder"], "", "s-0002", "C.D.", "Ski"),
               ("k2-b", TUE, "PM", ["bo-birch"], "", "s-0002", "C.D.", "Ski"),
               ("k2-c", WED, "PM", ["cy-cedar"], "", "s-0002", "C.D.", "Ski"),
               ("k1-late", "2026-12-21", "AM", ["ed-elm"], "", "s-0001", "A.B.", "Ski"),  # past the window
               # No key while matching is off: never counted, however many instructors.
               *(("nk-" + s, MON, "AM", [s], "", "", "E.F.", "Ski") for s in NAMES))


def test_consistency_counts_the_instructors_each_participant_has():
    found = skicover.consistency(_participants(), MON, "2026-12-20")
    assert found.to_dict("records") == [{"pkey": "s-0001", "initials": "A.B.", "instructors": 4, "lessons": 5,
                                         "event_ids": ("k1-a", "k1-b", "k1-c", "k1-d", "k1-e")}]
    with catalog.using({"ski_pref_01": {"settings": {"max_instructors": 2}}}):
        assert list(skicover.consistency(_participants(), MON, "2026-12-20")["pkey"]) == ["s-0001", "s-0002"]
    with catalog.using({"ski_pref_01": {"enabled": False}}):
        assert skicover.consistency(_participants(), MON, "2026-12-20").empty


def test_preference_checks_on_one_lesson():
    lessons = _participants()
    first, last = date(2026, 12, 7), date(2026, 12, 20)  # 14 days
    [one] = skicover.preference_checks("k1-a", lessons, first, last)
    assert one == skicover.Problem("ski_pref_01", "SKI-PREF-01", "check", "4 instructors for this participant in the "
                                   "next two weeks (at most 3 preferred).", False, "")
    assert skicover.preference_checks("k2-a", lessons, first, last) == []
    week = skicover.preference_checks("k1-a", lessons, MON, "2026-12-13")
    assert [p.words for p in week] == ["4 instructors for this participant from Dec 7 to Dec 13 (at most 3 preferred)."]
    # Ari teaches at Deer Valley in the morning and at home in the afternoon: two resorts that day.
    two = les(("dv", SAT, "AM", ["ari-alder"], "DV", "", "", "Ski"), ("home", SAT, "PM", ["ari-alder"], "", "", "", "Ski"))
    assert [(p.label, p.words) for p in skicover.preference_checks("home", two, SAT, SAT)] == [
        ("SKI-PREF-02", "Two resorts that day for this instructor.")]
    assert skicover.preference_checks("missing", two, SAT, SAT) == []
    with catalog.using({"ski_pref_02": {"enabled": False}}):
        assert skicover.preference_checks("home", two, SAT, SAT) == []


def test_two_resorts_counts_the_home_mountain_as_one():
    lessons = les(("a1", SAT, "AM", ["ari-alder"], "DV", "", "", "Ski"),
                  ("a2", SAT, "PM", ["ari-alder"], "", "", "", "Ski"),
                  ("b1", SAT, "AM", ["bo-birch"], "", "", "", "Ski"),
                  ("b2", SAT, "PM", ["bo-birch"], "", "", "", "Ski"),
                  ("c1", SUN, "AM", ["cy-cedar"], "CY", "", "", "Ski"),
                  ("c2", SUN, "PM", ["cy-cedar"], "DV", "", "", "Ski"))
    found = skicover.two_resorts(lessons, SAT, SUN)
    assert found.to_dict("records") == [
        {"day": date(2026, 12, 12), "staff_id": "ari-alder", "instructor": "Ari Alder", "resorts": ("DV", ""),
         "event_ids": ("a1", "a2")},
        {"day": date(2026, 12, 13), "staff_id": "cy-cedar", "instructor": "Cy Cedar", "resorts": ("CY", "DV"),
         "event_ids": ("c1", "c2")}]
    assert list(skicover.two_resorts(lessons, SUN, SUN)["staff_id"]) == ["cy-cedar"]
    with catalog.using({"ski_pref_02": {"enabled": False}}):
        assert skicover.two_resorts(lessons, SAT, SUN).empty


def test_week_counts_and_the_workload_preference():
    lessons = les(("j1", MON, "AM", ["jo-juniper"], "", "", "", "Equipment"),
                  ("j2", TUE, "AM", ["jo-juniper"], "", "", "", "Equipment"),
                  ("j3", WED, "AM", ["jo-juniper"], "", "", "", "Ski"),
                  ("a1", MON, "PM", ["ari-alder"], "", "", "", "Equipment"),
                  ("b1", TUE, "PM", ["bo-birch"], "", "", "", "Ski"),
                  ("b2", WED, "PM", ["bo-birch"], "", "", "", "Ski"),
                  ("next", "2026-12-14", "AM", ["ari-alder"], "", "", "", "Equipment"))  # the next week
    counts = skicover.week_counts(lessons, MON)
    assert counts.to_dict("records") == [
        {"staff_id": "jo-juniper", "instructor": "Jo Juniper", "lessons": 3, "equipment_lessons": 2},
        {"staff_id": "ari-alder", "instructor": "Ari Alder", "lessons": 1, "equipment_lessons": 1},
        {"staff_id": "bo-birch", "instructor": "Bo Birch", "lessons": 2, "equipment_lessons": 0}]
    # NAC's number is 0: nothing flagged until someone sets one on the Rules tab.
    assert skicover.workload_threshold() is None and skicover.workload(counts).empty
    assert skicover.workload(counts, 0).empty and skicover.workload(counts, None).empty
    flagged = skicover.workload(counts, 1)
    assert flagged[["staff_id", "words"]].to_dict("records") == [
        {"staff_id": "jo-juniper", "words": "2 equipment lessons this week (at most 1 preferred)."}]
    with catalog.using({"ski_pref_03": {"settings": {"weekly_equipment_max": 1}}}):
        assert skicover.workload_threshold() == 1
        assert list(skicover.workload(counts)["staff_id"]) == ["jo-juniper"]
    with catalog.using({"ski_pref_03": {"enabled": False}}):
        assert skicover.workload(counts, 1).empty
    assert skicover.week_counts(lessons.iloc[0:0], MON).empty


# ---------------------------------------------------------------------------
# The lesson coverage sheet
# ---------------------------------------------------------------------------
def test_open_requests_only_the_open_ones_with_no_sub_in_the_window():
    sheet = coverage(("a", "ari-alder", SAT, "AM", "DV", "Single", "2026-11-20", "open", ""),
                     ("b", "bo-birch", SAT, "PM", "", "", "2026-11-20", "open", "cy-cedar"),
                     ("c", "cy-cedar", SAT, "PM", "", "", "2026-11-20", "pending", "di-dogwood"),
                     ("d", "di-dogwood", SAT, "PM", "", "", "2026-11-20", "approved", ""),
                     ("e", "ed-elm", SUN, "", "", "Equipment", "2026-11-20", "open", ""),
                     ("f", "jo-juniper", SAT, "", "", "", "2026-11-20", "open", ""),
                     ("g", "ari-alder", "2026-12-21", "AM", "", "", "2026-11-20", "open", ""))
    found = skicover.open_requests(sheet, SAT, SUN)
    assert list(found.columns) == ["day", "half", "resort", "section"]  # never a name or a reason
    assert found.to_dict("records") == [
        {"day": date(2026, 12, 12), "half": "", "resort": "", "section": ""},        # the whole day first
        {"day": date(2026, 12, 12), "half": "AM", "resort": "DV", "section": "Single"},
        {"day": date(2026, 12, 13), "half": "", "resort": "", "section": "Equipment"}]
    assert skicover.open_requests(None, SAT, SUN).empty and skicover.open_requests(sheet.iloc[0:0], SAT, SUN).empty


def test_short_notice_against_the_catalogs_days():
    sheet = coverage(("a", "ari-alder", "2026-12-20", "AM", "", "", "2026-12-10", "open", ""),     # 10 days
                     ("b", "bo-birch", "2026-12-30", "AM", "", "", "2026-12-10", "approved", ""),  # 20 days
                     ("c", "cy-cedar", "2026-12-10", "PM", "", "", "2026-12-10", "open", ""),      # the same day
                     ("d", "di-dogwood", "2026-12-09", "PM", "", "", "2026-12-10", "open", ""),    # after the day
                     ("e", "ed-elm", "2026-12-11", "AM", "", "", "2026-12-10", "open", ""),        # 1 day
                     ("f", "jo-juniper", "2026-12-20", "AM", "", "", "", "open", ""))              # no date asked
    found = skicover.short_notice(sheet)
    assert list(found.columns) == [*COVERAGE_COLUMNS, "days_ahead", "words"]
    assert found[["request_id", "days_ahead", "words"]].to_dict("records") == [
        {"request_id": "a", "days_ahead": 10, "words": "asked 10 days ahead; the rule is 2 weeks."},
        {"request_id": "c", "days_ahead": 0, "words": "asked on the day; the rule is 2 weeks."},
        {"request_id": "d", "days_ahead": -1, "words": "asked after the day; the rule is 2 weeks."},
        {"request_id": "e", "days_ahead": 1, "words": "asked 1 day ahead; the rule is 2 weeks."}]
    with catalog.using({"ski_request_notice": {"settings": {"days": 21}}}):
        found = skicover.short_notice(sheet)
        assert "b" in set(found["request_id"]) and found.iloc[0]["words"].endswith("the rule is 3 weeks.")
    with catalog.using({"ski_request_notice": {"settings": {"days": 10}}}):
        assert set(skicover.short_notice(sheet)["request_id"]) == {"c", "d", "e"}
        assert skicover.short_notice(sheet).iloc[0]["words"].endswith("the rule is 10 days.")
    with catalog.using({"ski_request_notice": {"enabled": False}}):
        assert skicover.short_notice(sheet).empty
    assert skicover.short_notice(None).empty


# ---------------------------------------------------------------------------
# Conflicts counts nothing twice
# ---------------------------------------------------------------------------
def test_no_ski_check_runs_with_the_other_rules(world):
    assert not any("ski" in c.name for c in rules.CHECKS)
    found = rules.run_all_checks(world.events, world.staff, pd.DataFrame(
        columns=["resource_id", "name", "resource_type", "location", "source"]))
    assert not any(str(r).startswith("ski_") for r in found["rule_id"])
