"""The days that need a ski instructor (roundup/skidays.py): the posted window, the ski sheet's lessons joined to
their merged events (Roundup's assignments, drafts, "can't make it" and time off in), and one line per day.

Invented data only: hand-made sheet rows and bookings."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from roundup import config as C
from roundup import planning, skidays
from roundup.skischema import LESSON_COLUMNS, SHEET_COLUMNS

from .conftest import ev, events, person, staff_df

THU, FRI, SAT = "2026-12-31", "2027-01-01", "2027-01-02"
WED = "2026-12-30"
TIMES = {"AM": ("09:00", "11:30"), "PM": ("12:30", "15:00")}
NOT_STAFFED = "NOT STAFFED: needs an instructor"  # what sources/ski.py writes on a lesson with no instructor
SKI = {"source": "ski_schedule", "department": "Ski & Snowboard", "event_type": "individual lesson", "code": "SKI"}


def lesson(eid: str, day: str = THU, half: str = "AM", staff=(), *, notes: str | None = None,
           title: str = "Ski lesson · N.H.", **kw) -> dict:
    """A ski sheet lesson's event (no instructor reads "NOT STAFFED", as the sheet's import writes it)."""
    start, end = TIMES[half]
    staff = list(staff)
    notes = ("" if staff else NOT_STAFFED) if notes is None else notes
    return ev(title, start=f"{day} {start}", end=f"{day} {end}", event_id=eid, staff=staff, notes=notes,
              **{**SKI, **kw})


def time_off(eid: str, who: str, start: str, end: str) -> dict:
    return ev(f"{who} OFF", start=start, end=end, event_id=eid, staff=[who], **{**SKI, "event_type": "time off",
                                                                                 "code": ""})


def row(eid: str, day: str = THU, half: str = "AM", *, kind: str = "lesson", instructor: str = "", **kw) -> dict:
    """A row of the ski sheet: skischema.SHEET_COLUMNS plus event_id."""
    r = dict.fromkeys(SHEET_COLUMNS, "")
    r.update(date=day, half=half, kind=kind, title="Ski lesson · N.H.", instructor=instructor, event_id=eid)
    r.update(kw)
    return r


def sheet(*rows: dict) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=[*SHEET_COLUMNS, "event_id"])


def team() -> pd.DataFrame:
    return staff_df(person("ari-alder", name="Ari Alder", department="Ski & Snowboard"),
                    person("bo-birch", name="Bo Birch", department="Ski & Snowboard"),
                    person("vi-vale", role="volunteer", name="Vi Vale", department="Ski & Snowboard"))


def assignment(n: int, eid: str, who: str, status: str = "published", replaces: str = "") -> dict:
    return {"id": n, "event_id": eid, "kind": "staff", "value": who, "replaces": replaces, "status": status}


def by_id(frame: pd.DataFrame) -> dict[str, dict]:
    return {r["event_id"]: r for r in frame.to_dict("records")}


def lessons_of(df: pd.DataFrame, rows: pd.DataFrame, plans: planning.Plans | None = None, **kw) -> dict[str, dict]:
    merged = planning.merge(df, plans, team()) if plans is not None else df
    return by_id(skidays.lessons(merged, rows, staff=team(), **kw))


# ---------------------------------------------------------------------------
# The posted window
# ---------------------------------------------------------------------------
def test_the_posted_window_is_today_and_the_next_thirteen_days():
    first, last = skidays.posted_window(THU)
    assert (first, last) == (date(2026, 12, 31), date(2027, 1, 13))
    assert not first <= date(2027, 1, 14) <= last  # day 15 is never in it
    assert skidays.posted_window(datetime(2026, 12, 31, 18, 5)) == (first, last)
    assert skidays.posted_window(pd.Timestamp(THU)) == (first, last)
    assert skidays.posted_window(date(2026, 12, 31)) == (first, last)


def test_the_posted_window_follows_the_setting(monkeypatch):
    monkeypatch.setattr(C, "SKI_POSTED_DAYS", 7)
    assert skidays.posted_window(THU) == (date(2026, 12, 31), date(2027, 1, 6))


# ---------------------------------------------------------------------------
# The sheet's lessons
# ---------------------------------------------------------------------------
def test_lessons_joins_each_lesson_on_the_grid_to_its_event_soonest_first():
    df = events(lesson("pm", half="PM", notes=f"{NOT_STAFFED}; At Canyons", title="Snowboard lesson · J.S."),
                lesson("am", staff=["ari-alder"]),
                lesson("below", staff=["bo-birch"], status="cancelled"),
                ev("Ski & Snowboard shift", start=f"{THU} 08:30", end=f"{THU} 15:30", event_id="shift",
                   staff=["ari-alder"], **{**SKI, "event_type": "staff shift", "code": ""}))
    rows = sheet(row("am", start="09:30", section="Equipment", lesson_type="Equipment", resort="DV",
                     initials="A.B.", pkey="s-0001", discipline="bi-ski", hoc="1", fill="offered",
                     tab="Dec 28 - Jan 3", instructor="Ari Alder"),
                 row("pm", half="PM", title="Snowboard lesson · J.S."),
                 row("below", below_grid="1", instructor="Bo Birch"),  # the sheet's record of a cancellation
                 row("", kind="shift", instructor="Ari Alder"),
                 row("", title="A lesson with no booking"))
    found = skidays.lessons(df, rows, staff=team())
    assert list(found.columns) == skidays.COLUMNS == [*LESSON_COLUMNS, "need"]
    assert list(found["event_id"]) == ["am", "pm"]
    am, pm = found.iloc[0].to_dict(), found.iloc[1].to_dict()
    assert (am["day"], am["half"]) == (date(2026, 12, 31), "AM")
    assert (am["start"], am["end"]) == (pd.Timestamp(f"{THU} 09:30"), pd.Timestamp(f"{THU} 11:30"))  # the sheet's
    assert (am["section"], am["lesson_type"], am["resort"], am["initials"], am["pkey"], am["discipline"]) == \
        ("Equipment", "Equipment", "DV", "A.B.", "s-0001", "bi-ski")
    assert (am["hoc"], am["fill"], am["tab"]) == ("1", "offered", "Dec 28 - Jan 3")
    assert (am["staff"], am["instructor"], am["need"]) == (["ari-alder"], "Ari Alder", "")
    # A sheet from before Wave 4: the type and initials from the title, the resort from the notes.
    assert (pm["lesson_type"], pm["initials"], pm["resort"], pm["start"]) == \
        ("Snowboard", "J.S.", "CY", pd.Timestamp(f"{THU} 12:30"))
    assert (pm["staff"], pm["instructor"], pm["need"]) == ([], "", "none")


def test_a_lessons_start_is_its_events_whatever_the_sheet_wrote():
    """The ski sheet's time everywhere: sources/ski.py starts each lesson's event at its row's own start, so the
    sheet's lessons start when their events do (a row with no start time: its event's start, the half day's)."""
    from roundup.sources import ski
    rows = pd.DataFrame([{**row("x", THU, "PM", instructor="Ash Sample"), "start": "13:00", "title": "Ski lesson · Q.R.",
                          "lesson_type": "Equipment", "location": C.SKI_DEFAULT_LOCATION, "status": "confirmed"},
                         {**row("y", THU, "AM", instructor="Ash Sample"), "start": "", "title": "Ski lesson · S.T.",
                          "lesson_type": "Ski", "location": C.SKI_DEFAULT_LOCATION, "status": "confirmed"}])
    found, ids = ski.events_from_rows(rows[list(SHEET_COLUMNS)], row_ids=True)
    got = skidays.lessons(found, rows.assign(event_id=ids))
    by_id = found.set_index("event_id")
    assert len(got) == 2
    for les in got.to_dict("records"):
        assert les["start"] == by_id.loc[les["event_id"], "start"]
    assert sorted(got["start"].dt.strftime("%H:%M")) == ["09:00", "13:00"]
    assert set(got["lesson_type"]) == {"Equipment", "Ski"}
    assert by_id.loc[ids[0], "title"] == "Equipment lesson · Q.R."


def test_nothing_to_join_gives_the_columns_and_no_rows():
    empty = skidays.lessons(events(lesson("a")), sheet())
    assert empty.empty and list(empty.columns) == skidays.COLUMNS
    assert skidays.lessons(events(lesson("a")), None).empty
    assert skidays.lessons(events(lesson("a")).iloc[0:0], sheet(row("a"))).empty


def test_a_volunteer_is_never_an_instructor_and_nobody_is_named_by_id():
    df = events(lesson("a", staff=["ari-alder", "vi-vale"]),
                lesson("b", half="PM", staff=["sam-sky"], notes=NOT_STAFFED),   # only the sheet's volunteer
                lesson("c", day=FRI, staff=["vi-vale"], notes=NOT_STAFFED),     # only a volunteer on the staff list
                lesson("d", day=FRI, half="PM", staff=["kit-kale"]))            # someone not on the staff list
    rows = sheet(row("a", instructor="Ari Alder", volunteers="Vi Vale"),
                 row("b", half="PM", volunteers="Sam Sky"),
                 row("c", day=FRI, volunteers="Vi Vale"),
                 row("d", day=FRI, half="PM"))
    found = by_id(skidays.lessons(df, rows, staff=team()))
    assert (found["a"]["staff"], found["a"]["instructor"], found["a"]["need"]) == (["ari-alder"], "Ari Alder", "")
    assert (found["b"]["staff"], found["b"]["instructor"], found["b"]["need"]) == ([], "", "none")
    assert (found["c"]["staff"], found["c"]["instructor"], found["c"]["need"]) == ([], "", "none")
    assert (found["d"]["staff"], found["d"]["instructor"], found["d"]["need"]) == (["kit-kale"], "Someone", "")
    # Without the staff list the sheet says who the volunteers are and names its own instructor.
    bare = by_id(skidays.lessons(df, rows))
    assert (bare["a"]["staff"], bare["a"]["instructor"]) == (["ari-alder"], "Ari Alder")
    assert (bare["c"]["staff"], bare["c"]["need"]) == ([], "none")


def test_a_published_assignment_covers_a_lesson_and_a_decline_uncovers_one():
    df = events(lesson("a"), lesson("b", half="PM", staff=["bo-birch"]))
    rows = sheet(row("a"), row("b", half="PM", instructor="Bo Birch"))
    plans = planning.Plans(
        assignments=pd.DataFrame([assignment(1, "a", "ari-alder")]),
        confirmations=pd.DataFrame([{"id": 1, "event_id": "b", "staff_id": "bo-birch", "state": "declined",
                                     "note": "", "by_role": "Staff member", "status": "active",
                                     "created_at": "2026-12-20 10:00"}]))
    found = lessons_of(df, rows, plans)
    assert (found["a"]["staff"], found["a"]["instructor"], found["a"]["need"]) == (["ari-alder"], "Ari Alder", "")
    assert (found["b"]["staff"], found["b"]["instructor"], found["b"]["need"]) == ([], "", "none")  # off it
    # Without Roundup's plans the sheet's own answer stands.
    raw = lessons_of(df, rows)
    assert (raw["a"]["need"], raw["b"]["need"]) == ("none", "")


def test_a_lesson_only_a_draft_covers_is_a_draft_and_has_none_on_published_plans():
    df = events(lesson("a"), lesson("b", half="PM", staff=["bo-birch"]))
    rows = sheet(row("a"), row("b", half="PM", instructor="Bo Birch"))
    plans = planning.Plans(assignments=pd.DataFrame([
        assignment(1, "a", "ari-alder", "draft"),
        # A draft swap on the lesson Bo teaches: published plans still have Bo on it, so it needs nobody.
        assignment(2, "b", "ari-alder", "draft", replaces="bo-birch")]))
    found = lessons_of(df, rows, plans)
    assert (found["a"]["staff"], found["a"]["need"]) == (["ari-alder"], "draft")
    assert (found["b"]["staff"], found["b"]["need"]) == (["ari-alder"], "")
    # What the TV and a staff member's pages load: published plans only.
    published = lessons_of(df, rows, plans.published_only())
    assert (published["a"]["need"], published["b"]["need"]) == ("none", "")
    # A published instructor beside the draft one covers it.
    both = lessons_of(events(lesson("a", staff=["bo-birch"])), sheet(row("a", instructor="Bo Birch")),
                      planning.Plans(assignments=pd.DataFrame([assignment(1, "a", "ari-alder", "draft")])))
    assert both["a"]["need"] == ""


def test_a_draft_swap_for_an_instructor_on_time_off_is_a_draft():
    """Published plans keep Bo on the lesson, on time off: no instructor there, so the manager's count has it too."""
    rows = sheet(row("b", half="PM", instructor="Bo Birch"))
    swap = planning.Plans(assignments=pd.DataFrame([assignment(1, "b", "ari-alder", "draft", replaces="bo-birch")]))
    df = events(lesson("b", half="PM", staff=["bo-birch"]), time_off("off", "bo-birch", f"{THU} 12:00", f"{THU} 15:30"))
    assert lessons_of(df, rows, swap)["b"]["need"] == "draft"
    assert lessons_of(df, rows, swap.published_only())["b"]["need"] == "none"
    # Time off approved in Roundup isn't in the frame: the caller passes it (planning.off_during).
    bare = events(lesson("b", half="PM", staff=["bo-birch"]))
    assert lessons_of(bare, rows, swap)["b"]["need"] == ""
    assert lessons_of(bare, rows, swap, off=lambda sid, start, end: sid == "bo-birch")["b"]["need"] == "draft"


def test_time_off_approved_in_roundup_leaves_a_lesson_with_no_instructor():
    df = events(lesson("a", staff=["ari-alder"]))
    rows = sheet(row("a", instructor="Ari Alder"))
    plans = planning.Plans(availability_exceptions=pd.DataFrame([{
        "id": 1, "staff_id": "ari-alder", "day": THU, "start_time": None, "end_time": None, "kind": "off",
        "status": "approved"}]))
    found = lessons_of(df, rows, plans)
    assert (found["a"]["staff"], found["a"]["need"]) == (["ari-alder"], "none")  # still on it, on time off
    # The sheet's own time off ("Ari Alder OFF") does the same, through the mark the merge leaves.
    off = events(lesson("a", staff=["ari-alder"]), time_off("off", "ari-alder", f"{THU} 00:00", f"{FRI} 00:00"))
    assert lessons_of(off, rows, planning.Plans())["a"]["need"] == "none"


def test_a_lesson_short_only_of_volunteers_needs_no_instructor_and_a_cancelled_one_isnt_listed():
    df = events(lesson("a", staff=["ari-alder"], notes="Interns/Volunteer: 1 needed"),
                lesson("b", half="PM", status="cancelled"))
    rows = sheet(row("a", instructor="Ari Alder"), row("b", half="PM"))
    found = lessons_of(df, rows, planning.Plans())
    assert list(found) == ["a"] and found["a"]["need"] == ""
    assert skidays.day_lines(skidays.lessons(df, rows, staff=team()), THU, THU) == []


# ---------------------------------------------------------------------------
# needs_instructor on one booking
# ---------------------------------------------------------------------------
def test_needs_instructor_on_one_booking():
    covered = events(lesson("a", staff=["ari-alder"])).iloc[0].to_dict()
    nobody = events(lesson("b")).iloc[0].to_dict()
    assert skidays.needs_instructor(covered) == "" and skidays.needs_instructor(nobody) == "none"
    # `away`, as readiness.status_of takes it: Ari on time off that day.
    assert skidays.needs_instructor(covered, away=lambda sid, day: sid == "ari-alder") == "none"
    # Ari on time off with a volunteer beside them: no instructor, once Roundup knows who the volunteer is.
    with_vol = events(lesson("c", staff=["ari-alder", "vi-vale"])).iloc[0].to_dict()
    ari_off = lambda sid, day: sid == "ari-alder"  # noqa: E731
    assert skidays.needs_instructor(with_vol, away=ari_off, volunteer_ids={"vi-vale"}) == "none"
    assert skidays.needs_instructor(with_vol, away=ari_off) == ""  # unknown, Vi counts as staff
    # Cancelled, or not a staffed program (a shift, time off): never.
    assert skidays.needs_instructor({**nobody, "status": "cancelled"}) == ""
    assert skidays.needs_instructor({**nobody, "event_type": "staff shift"}) == ""
    assert skidays.needs_instructor({**nobody, "event_type": "time off"}) == ""


def test_drafted_reads_the_staff_drafts_and_a_swaps_new_person():
    tagged = {"tags": ["draft:staff:ari-alder instead of bo-birch", "draft", "draft:horse:Duke",
                       "draft:staff:kit-kale"]}
    assert skidays.drafted(tagged) == {"ari-alder", "kit-kale"}
    assert skidays.drafted({"tags": []}) == set() and skidays.drafted({}) == set()


# ---------------------------------------------------------------------------
# One line per day
# ---------------------------------------------------------------------------
def _week() -> pd.DataFrame:
    df = events(lesson("t1"), lesson("t2", half="PM"), lesson("t3", half="PM"),
                lesson("t4", staff=["ari-alder"]),                                   # covered
                lesson("t5", half="PM", staff=["bo-birch"], notes="Interns/Volunteer: 1 needed"),
                lesson("f1", day=FRI),                                               # a draft covers it
                lesson("w1", day=WED), lesson("s1", day=SAT))                        # outside the window
    rows = sheet(row("t1"), row("t2", half="PM", resort="DV"), row("t3", half="PM", resort="CY"),
                 row("t4", instructor="Ari Alder"), row("t5", half="PM", instructor="Bo Birch"),
                 row("f1", day=FRI), row("w1", day=WED), row("s1", day=SAT))
    plans = planning.Plans(assignments=pd.DataFrame([assignment(1, "f1", "ari-alder", "draft")]))
    return skidays.lessons(planning.merge(df, plans, team()), rows, staff=team())


def test_day_lines_one_per_day_soonest_first_by_half_and_offsite_resort():
    lines = skidays.day_lines(_week(), THU, FRI)
    assert lines == [
        skidays.DayLine(date(2026, 12, 31), 3, {"AM": 1, "PM": 2}, {"DV": 1, "CY": 1}, ("t1", "t2", "t3"), 0),
        skidays.DayLine(date(2027, 1, 1), 1, {"AM": 1}, {}, ("f1",), 1)]
    assert list(lines[0].by_resort) == ["DV", "CY"] and list(lines[0].by_half) == ["AM", "PM"]  # config's order
    assert [skidays.line_words(x) for x in lines] == [
        "Thu Dec 31 · 3 lessons need an instructor · AM 1, PM 2 · Deer Valley 1, Canyons 1",
        "Fri Jan 1 · 1 lesson needs an instructor (1 with a draft) · AM 1"]
    # The window takes dates, Timestamps or text, both ends included.
    assert [x.day for x in skidays.day_lines(_week(), pd.Timestamp(WED), date(2027, 1, 2))] == [
        date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 2)]
    assert skidays.day_lines(_week(), FRI, FRI)[0].event_ids == ("f1",)
    assert skidays.day_lines(pd.DataFrame(columns=skidays.COLUMNS), THU, FRI) == []


def test_a_frame_without_the_need_column_counts_the_lessons_nobody_teaches():
    found = skidays.day_lines(_week().drop(columns=skidays.NEED), THU, THU)
    assert [(x.count, x.event_ids, x.drafts) for x in found] == [(3, ("t1", "t2", "t3"), 0)]


def test_line_words_in_plain_words():
    line = skidays.DayLine(date(2026, 12, 31), 3, {"AM": 2, "PM": 1}, {"DV": 1}, ("a", "b", "c"), 0)
    assert skidays.line_words(line) == "Thu Dec 31 · 3 lessons need an instructor · AM 2, PM 1 · Deer Valley 1"
    one = skidays.DayLine(date(2026, 12, 31), 1, {"PM": 1}, {}, ("a",), 0)
    assert skidays.line_words(one) == "Thu Dec 31 · 1 lesson needs an instructor · PM 1"
    drafts = skidays.DayLine(date(2027, 1, 1), 2, {"AM": 2}, {"PCM": 2}, ("a", "b"), 2)
    words = skidays.line_words(drafts)
    assert words == "Fri Jan 1 · 2 lessons need an instructor (2 with a draft) · AM 2 · Park City Mountain 2"
    assert "red" not in words.lower() and "real time" not in words.lower()


def test_cp3a_a_lesson_that_has_ended_needs_nobody_any_more():
    """At 6 PM a lesson that ended at noon with no instructor isn't one to fix (the Short strip, Find someone and AUD-10
    today count what Fix first counts): `now` leaves it out; a lesson still to come stays."""
    lines = skidays.day_lines(_week(), THU, THU, now=pd.Timestamp(f"{THU} 12:00"))
    assert [(x.count, x.by_half) for x in lines] == [(2, {"PM": 2})]  # the AM lesson ended at 11:30
    assert skidays.day_lines(_week(), THU, THU, now=pd.Timestamp(f"{THU} 18:00")) == []
    assert skidays.day_lines(_week(), THU, THU, now=pd.Timestamp(f"{THU} 06:00"))[0].count == 3
