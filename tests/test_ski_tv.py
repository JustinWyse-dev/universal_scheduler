"""The ski TV board (?board=ski-tv; roundup/tv.py ski_board, drawn by roundup/views/tv.py): the ski sheet's lessons
only, under a red band of the days that need an instructor in the posted window and a quieter line of the days with
lessons requested in Salesforce; today's lessons with no instructor first. ?board=tv stays as it was.

Utah's clock is pinned to the committed sample's first day, Mon Dec 7, 2026. Invented data only: hand-made sheet
rows and bookings, and the committed sample."""
from __future__ import annotations

import html
import logging
import math
import re
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import planning, skidays, tv
from roundup.skischema import SHEET_COLUMNS
from roundup.views import tv as tv_view

from .conftest import MON, ev, events, person, resources_df, staff_df

DAY0 = date.fromisoformat(MON)     # Mon Dec 7, 2026
NOW = datetime(2026, 12, 7, 8, 0)  # Utah's clock that morning, before the first lesson
TIMES = {"AM": ("09:00", "11:30"), "PM": ("12:30", "15:00")}
NOT_STAFFED = "NOT STAFFED: needs an instructor"  # what sources/ski.py writes on a lesson with no instructor
SKI = {"source": "ski_schedule", "department": "Ski & Snowboard", "event_type": "individual lesson", "code": "SKI"}


def on(day: int) -> str:
    """The date `day` days after Mon Dec 7, 2026."""
    return (DAY0 + timedelta(days=day)).isoformat()


def after(days: int) -> date:
    return DAY0 + timedelta(days=days)


def lesson(eid: str, day: int = 0, half: str = "AM", staff=(), *, notes: str | None = None,
           title: str = "Ski lesson · N.H.", hours: tuple[str, str] | None = None, **kw) -> dict:
    """A ski sheet lesson's booking (no instructor reads "NOT STAFFED", as the sheet's import writes it)."""
    start, end = hours or TIMES[half]
    staff = list(staff)
    notes = ("" if staff else NOT_STAFFED) if notes is None else notes
    return ev(title, start=f"{on(day)} {start}", end=f"{on(day)} {end}", event_id=eid, staff=staff, notes=notes,
              **{**SKI, "location": C.SKI_DEFAULT_LOCATION, **kw})


def row(eid: str, day: int = 0, half: str = "AM", *, kind: str = "lesson", **kw) -> dict:
    """A row of the ski sheet: skischema.SHEET_COLUMNS plus event_id."""
    r = dict.fromkeys(SHEET_COLUMNS, "")
    r.update(date=on(day), half=half, kind=kind, title="Ski lesson · N.H.", section="Single", lesson_type="Ski",
             event_id=eid)
    r.update(kw)
    return r


def sheet(*rows: dict) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=[*SHEET_COLUMNS, "event_id"])


def offering(eid: str, day: int = 0, half: str = "AM", *, title: str = "Ski & Snowboard Single Lesson",
             booked: int = 1, waitlisted: int = 0, **kw) -> dict:
    """A Salesforce offering (portal), a Ski & Snowboard lesson unless `title` or `department` says otherwise."""
    start, end = TIMES[half]
    return ev(title, start=f"{on(day)} {start}", end=f"{on(day)} {end}", event_id=eid,
              **{"source": "portal", "department": "Ski & Snowboard", "event_type": "offering", "code": "",
                 "capacity": 4, "booked": booked, "waitlisted": waitlisted, **kw})


def crew() -> pd.DataFrame:
    return staff_df(person("ari-alder", name="Ari Alder", department="Ski & Snowboard"),
                    person("bo-birch", name="Bo Birch", department="Ski & Snowboard"),
                    person("cy-cedar", name="Cy Cedar", department="Ski & Snowboard"),
                    person("vi-vale", role="volunteer", name="Vi Vale", department="Ski & Snowboard"))


def merged(*rows: dict) -> pd.DataFrame:
    """The bookings as every page reads them (planning.merge, no Roundup plans): time off marked on each."""
    return planning.merge(events(*rows), planning.Plans(), crew())


def snapshot(df: pd.DataFrame, rows: pd.DataFrame) -> SimpleNamespace:
    """What views/tv.wall reads of a snapshot."""
    return SimpleNamespace(events=df, staff=crew(), resources=resources_df(), ski_rows=rows, mode="sample",
                           refreshed_at=f"{on(0)}T07:00:00", ski_imported_at=f"{on(0)}T07:00:00")


def words(page: str) -> str:
    """What the wall says, in words: no script or style, no tags, no-break spaces as plain ones."""
    body = re.sub(r"<script>.*?</script>|<style>.*?</style>", " ", page, flags=re.S)
    text = html.unescape(re.sub(r"<[^>]+>", " ", body)).replace("\u00a0", " ").replace("\u2060", "")
    return " ".join(text.split())


def red_band(page: str) -> list[str]:
    """The red band's lines, in words: a line a day, then "+ N more days" (drawn under the band's heading)."""
    found = re.search(r"<section class='tv-days'[^>]*>(.*?)</section>", page, flags=re.S)
    if not found:
        return []
    more = re.findall(r"<p class='tv-more'>(.*?)</p>", found.group(1), flags=re.S)
    lines = re.findall(r"<li[^>]*>(.*?)</li>", found.group(1), flags=re.S)
    return [words(li) for li in lines] + [words(m) for m in more]


def wait_line(page: str) -> str:
    """The line of days with lessons requested, in words, after its label (tv.WAIT_LABEL)."""
    found = re.search(r"<section class='tv-wait'[^>]*>(.*?)</section>", page, flags=re.S)
    return words(found.group(1)).removeprefix(tv.WAIT_LABEL).strip() if found else ""


def page_rows(page: str) -> list[int]:
    """How many lessons each page of the board holds (the ski board's lineup: a line a lesson)."""
    return [len(re.findall(r"class='tv-row", part)) for part in page.split("<section class='tv-page")[1:]]


def page_units(page: str) -> tuple[int, list[int]]:
    """(the page grid's sixteenths of a row, what each page's headings and lines take of them)."""
    grid = int(re.search(r"--tv-units:(\d+)", page).group(1))
    used = [len(re.findall(r"class='tv-group", part)) * tv.HEAD_UNITS
            + len(re.findall(r"class='tv-row", part)) * tv.LINE_UNITS
            + len(re.findall(r"class='tv-rest", part)) * tv.LINE_UNITS
            for part in page.split("<section class='tv-page")[1:]]
    return grid, used


# ---------------------------------------------------------------------------
# Ski only, today's sheet
# ---------------------------------------------------------------------------
def mixed() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Mon Dec 7 with every kind of booking on it, and the ski sheet's rows: six lessons on the grid (one nobody
    teaches, one whose only instructor is on time off, one at Deer Valley, an equipment lesson with a volunteer),
    a team and a training the sheet lists as programs, a shift, and the rest of the center."""
    df = merged(
        lesson("pm", half="PM", staff=["bo-birch"]),
        lesson("am"),
        lesson("off", half="PM", staff=["cy-cedar"]),
        lesson("two", half="PM", staff=["ari-alder", "cy-cedar"]),
        lesson("eq", staff=["ari-alder", "vi-vale"], title="Equipment lesson · K.L."),
        lesson("dv", staff=["cy-cedar"], notes="At Deer Valley", location="Offsite"),
        ev("Cy Cedar OFF", start=f"{on(0)} 12:00", end=f"{on(0)} 17:00", event_id="cy-off", staff=["cy-cedar"],
           **{**SKI, "event_type": "time off", "code": ""}),
        lesson("team", staff=["ari-alder"], title="Team Flyers", event_type="session", booked=8),
        lesson("train", half="PM", staff=["bo-birch"], title="New Hire Ski Training Day 1", event_type="training"),
        lesson("shift", staff=["ari-alder"], title="Ski & Snowboard shift", event_type="staff shift", code=""),
        lesson("nordic", staff=["bo-birch"], title="Nordic ski lesson · P.Q.", source="outlook", code="NORD"),
        lesson("sled", half="PM", staff=["bo-birch"], title="Sled hockey practice", source="outlook",
               event_type="session", code=""),
        offering("coach", title="Competition Coaching - Alpine Team", booked=6),
        offering("twin"),  # the Salesforce copy of a sheet lesson
        ev("Lodge Room 101", start=f"{on(0)} 15:00", end=f"{on(1)} 11:00", event_id="lodge", source="lodge",
           department="Lodge", event_type="lodge stay"),
        ev("EQ - Riding lesson · R.S.", start=f"{on(0)} 10:00", end=f"{on(0)} 11:00", event_id="ride",
           department="Equestrian", event_type="individual lesson", staff=["bo-birch"]),
    )
    rows = sheet(row("am"), row("pm", half="PM", instructor="Bo Birch"), row("off", half="PM", instructor="Cy Cedar"),
                 row("two", half="PM", instructor="Ari Alder"),
                 row("eq", start="10:00", section="Equipment", lesson_type="Equipment", instructor="Ari Alder",
                     volunteers="Vi Vale", title="Equipment lesson · K.L."),
                 row("dv", resort="DV", instructor="Cy Cedar"),
                 row("team", kind="program", title="Team Flyers"),
                 row("train", half="PM", kind="program", title="New Hire Ski Training Day 1"),
                 row("shift", kind="shift", instructor="Ari Alder"))
    return df, rows


def test_only_the_ski_sheets_lessons_are_on_the_board_and_the_ones_with_no_instructor_lead():
    df, rows = mixed()
    board = tv.ski_board(df, crew(), NOW, rows)
    assert board.ski and board.day == DAY0 and board.total == 6
    assert [r.event_id for r in board.rows] == ["am", "off", "dv", "eq", "pm", "two"]
    am, off, dv, eq, pm, two = board.rows
    assert [r.needs for r in board.rows] == [True, True, False, False, False, False]
    # Nobody on time off then teaches it, and a volunteer is never an instructor or counted.
    assert (off.instructors, two.instructors, eq.instructors) == ([], ["Ari Alder"], ["Ari Alder"])
    assert all(r.volunteers == 0 for r in board.rows)
    # Its section-level type, the rider's initials and where; a resort is offsite.
    assert (eq.lesson, eq.section, eq.who) == ("Equipment lesson", "Equipment", "K.L.")
    assert (pm.lesson, pm.section, pm.where, pm.offsite, pm.resort) == (
        "Ski lesson", "Ski", C.SKI_DEFAULT_LOCATION, False, "")
    assert (dv.where, dv.offsite, dv.resort) == ("Deer Valley", True, "DV")
    # tv.build with the sheet's rows is the same day; without them it is the board it always was.
    built = tv.build(df, crew(), DAY0, NOW, ski_rows=rows)
    assert [r.event_id for r in built.rows] == [r.event_id for r in board.rows]
    assert {"team", "train"} <= {r.event_id for r in tv.build(df, crew(), DAY0, NOW).rows}

    shown = tv_view.wall(snapshot(df, rows), planning.Plans(), NOW, ski=True)
    said = words(shown.html)
    assert [r.event_id for r in shown.board.rows] == [r.event_id for r in board.rows]
    assert said.count("✕ Needs an instructor") == 2 and "Deer Valley Offsite" in said and "Equipment lesson" in said
    for other in ("Team Flyers", "Training", "Nordic", "P.Q.", "Sled", "Competition", "Lodge", "Riding", "R.S.",
                  "Shifts to pick up", "volunteer"):
        assert other.lower() not in said.lower(), other
    assert shown.shifts == [] and "tv-shifts" not in shown.html and "tv-needs" not in shown.html


def test_with_no_sheet_lessons_the_board_says_so_and_never_shows_the_departments_other_bookings():
    others = (lesson("nordic", staff=["bo-birch"], title="Nordic ski lesson · P.Q.", source="outlook", code="NORD"),
              lesson("sled", half="PM", staff=["bo-birch"], title="Sled hockey practice", source="outlook",
                     event_type="session", code=""),
              offering("coach", title="Competition Coaching - Alpine Team", booked=6))
    shown = tv_view.wall(snapshot(merged(*others), sheet()), planning.Plans(), NOW, ski=True)
    said = words(shown.html)
    assert shown.board.rows == [] and shown.board.ski
    assert "No lessons on the ski sheet today." in said and "Nothing on the ski sheet in the next 7 days." in said
    for other in ("Nordic", "Sled", "Competition"):
        assert other not in said, other
    # A lesson on the sheet tomorrow: the board shows it, labelled.
    df = merged(*others, lesson("tue", 1, staff=["ari-alder"]))
    shown = tv_view.wall(snapshot(df, sheet(row("tue", 1, instructor="Ari Alder"))), planning.Plans(), NOW,
                         ski=True)
    said = words(shown.html)
    assert [r.event_id for r in shown.board.rows] == ["tue"] and shown.board.ahead
    assert "Tomorrow · Tuesday, December 8" in said and "Nordic" not in said


# ---------------------------------------------------------------------------
# The days that need an instructor
# ---------------------------------------------------------------------------
def fortnight() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Fifteen days of lessons from Mon Dec 7: covered, nobody to teach them, short only of volunteers, and one on
    day 15."""
    df = merged(lesson("d0", 0, staff=["ari-alder"]),
                lesson("d1a", 1), lesson("d1b", 1, "PM", notes=f"{NOT_STAFFED}; At Deer Valley"),
                lesson("d2", 2, staff=["bo-birch"], notes="Interns/Volunteer: 1 needed"),
                lesson("d3", 3, "PM"),
                lesson("d13", 13),
                lesson("d14", 14))
    rows = sheet(row("d0", 0, instructor="Ari Alder"), row("d1a", 1), row("d1b", 1, "PM", resort="DV"),
                 row("d2", 2, instructor="Bo Birch"), row("d3", 3, "PM"), row("d13", 13), row("d14", 14))
    return df, rows


def test_the_red_band_is_the_posted_windows_days_that_need_an_instructor():
    df, rows = fortnight()
    board = tv.ski_board(df, crew(), NOW, rows)
    first, last = skidays.posted_window(NOW)
    assert (first, last) == (DAY0, after(13))
    assert board.days == skidays.day_lines(skidays.lessons(df, rows, staff=crew()), first, last)
    # Never the day short only of volunteers (Wed), never day 15 (Mon Dec 21).
    assert [line.day for line in board.days] == [after(1), after(3), after(13)]
    page = tv_view.board_html(board, as_of="", now=NOW)
    assert "✕ Days that need an instructor" in words(page)
    assert red_band(page) == ["Tue Dec 8 · 2 lessons need an instructor · AM 1, PM 1 · Deer Valley 1",
                              "Thu Dec 10 · 1 lesson needs an instructor · PM 1",
                              "Sun Dec 20 · 1 lesson needs an instructor · AM 1"]
    assert "Wed Dec 9" not in words(page) and "Dec 21" not in words(page)


def test_a_lesson_that_is_over_leaves_the_band():
    df, rows = fortnight()
    midday = tv.ski_board(df, crew(), datetime(2026, 12, 8, 13, 0), rows)
    assert skidays.line_words(midday.days[0]) == "Tue Dec 8 · 1 lesson needs an instructor · PM 1 · Deer Valley 1"
    evening = tv.ski_board(df, crew(), datetime(2026, 12, 8, 16, 0), rows)
    assert [line.day for line in evening.days] == [after(3), after(13), after(14)]  # its window starts Tue now


def test_the_red_band_lists_its_soonest_days_then_how_many_more(monkeypatch):
    df = merged(*(lesson(f"n{d}", d) for d in range(1, 7)))
    rows = sheet(*(row(f"n{d}", d) for d in range(1, 7)))
    board = tv.ski_board(df, crew(), NOW, rows)
    assert len(board.days) == 6
    lines = [skidays.line_words(line) for line in board.days]
    more = f"+ {6 - C.SKI_TV_RED_LINES} more days"
    assert red_band(tv_view.board_html(board, as_of="", now=NOW)) == [*lines[:C.SKI_TV_RED_LINES], more]
    monkeypatch.setattr(C, "SKI_TV_RED_LINES", 2)
    assert red_band(tv_view.board_html(board, as_of="", now=NOW)) == [*lines[:2], "+ 4 more days"]
    monkeypatch.setattr(C, "SKI_TV_RED_LINES", 5)
    assert red_band(tv_view.board_html(board, as_of="", now=NOW)) == [*lines[:5], "+ 1 more day"]
    # With none, no band.
    covered = tv.ski_board(merged(lesson("c", staff=["ari-alder"])), crew(), NOW, sheet(row("c")))
    assert covered.days == [] and "tv-days" not in tv_view.board_html(covered, as_of="", now=NOW)


# ---------------------------------------------------------------------------
# The days with lessons requested
# ---------------------------------------------------------------------------
def waitlisted() -> pd.DataFrame:
    return merged(offering("w0", 0, waitlisted=2), offering("w0b", 0, "PM", waitlisted=1),
                  offering("w2", 2, waitlisted=1),
                  offering("w5", 5, title="Priority Booking Ski & Snowboard Single Lesson", waitlisted=6),
                  offering("w9", 9, waitlisted=4),
                  offering("w13", 13, waitlisted=2),
                  offering("w14", 14, waitlisted=9),                                  # day 15
                  offering("club", 3, title="Sample Snow Social Club", waitlisted=5),  # a club, not a lesson
                  offering("team", 4, title="Sample Alpine Team", waitlisted=5),       # a team
                  offering("gone", 4, waitlisted=5, status="cancelled"),
                  offering("ride", 6, department="Equestrian", waitlisted=5),
                  offering("none", 7, waitlisted=0))


def test_the_waitlist_line_counts_lessons_requested_soonest_first_up_to_its_cap(monkeypatch):
    df = waitlisted()
    assert tv.waitlist_days(df, *skidays.posted_window(NOW)) == [
        (DAY0, 3), (after(2), 1), (after(5), 6), (after(9), 4), (after(13), 2)]
    board = tv.ski_board(df, crew(), NOW, sheet())
    page = tv_view.board_html(board, as_of="", now=NOW)
    assert wait_line(page) == ("Mon Dec 7 · 3 lessons · Wed Dec 9 · 1 lesson · Sat Dec 12 · 6 lessons · "
                               "+ 2 more days")
    assert words(page).count("Lessons requested (waitlist):") == 1 and "people" not in words(page).lower()
    # No line starts with "·": each day's words stay together, and a "·" stays with the day before it.
    assert re.search(r"<section class='tv-wait'[^>]*><b>Lessons requested \(waitlist\):</b> "
                     r"<span>Mon Dec 7 · 3 lessons</span>&nbsp;· <span>", page)
    monkeypatch.setattr(C, "SKI_TV_WAITLIST_SHOWN", 1)
    assert wait_line(tv_view.board_html(board, as_of="", now=NOW)) == "Mon Dec 7 · 3 lessons · + 4 more days"
    monkeypatch.setattr(C, "SKI_TV_WAITLIST_DAYS", False)
    off = tv.ski_board(df, crew(), NOW, sheet())
    page = tv_view.board_html(off, as_of="", now=NOW)
    assert off.waitlist == [] and "tv-wait" not in page and "requested" not in words(page)


def test_lessons_requested_for_a_lesson_that_is_over_leave_the_line():
    """As a lesson that is over leaves the red band, so do the lessons requested for one: at 1 PM the morning's are
    gone and the afternoon's (under way) stay; once both are over, today leaves the line."""
    df = waitlisted()
    morning = tv.ski_board(df, crew(), NOW, sheet())
    assert morning.waitlist[0] == (DAY0, 3)
    midday = tv.ski_board(df, crew(), datetime(2026, 12, 7, 13, 0), sheet())
    assert midday.waitlist == [(DAY0, 1), *morning.waitlist[1:]]
    evening = tv.ski_board(df, crew(), datetime(2026, 12, 7, 16, 0), sheet())
    assert evening.waitlist == morning.waitlist[1:]
    assert wait_line(tv_view.board_html(evening, as_of="", now=datetime(2026, 12, 7, 16, 0))).startswith("Wed Dec 9")


# ---------------------------------------------------------------------------
# Rollover
# ---------------------------------------------------------------------------
def test_rollover_shows_the_next_day_from_its_time_only_when_it_is_on(monkeypatch):
    df = merged(lesson("late", 0, "PM", staff=["ari-alder"], hours=("13:00", "16:00")),
                lesson("tue", 1, staff=["bo-birch"]), lesson("tue-pm", 1, "PM"))
    rows = sheet(row("late", 0, "PM", instructor="Ari Alder"), row("tue", 1, instructor="Bo Birch"),
                 row("tue-pm", 1, "PM"))
    at = datetime(2026, 12, 7, 15, 45)
    assert C.SKI_TV_ROLLOVER is False  # off unless asked for
    board = tv.ski_board(df, crew(), at, rows)
    assert (board.day, [r.event_id for r in board.rows], board.ahead) == (DAY0, ["late"], False)
    # Off, after the last lesson: the next day, as before.
    done = tv.ski_board(df, crew(), datetime(2026, 12, 7, 16, 30), rows)
    assert (done.day, done.ahead, done.today_done) == (after(1), True, 1)
    assert "Today's 1 lesson is over · 2 lessons next" in words(
        tv_view.board_html(done, as_of="", now=datetime(2026, 12, 7, 16, 30)))

    monkeypatch.setattr(C, "SKI_TV_ROLLOVER", True)
    monkeypatch.setattr(C, "SKI_TV_ROLLOVER_AT", time(15, 30))
    board = tv.ski_board(df, crew(), at, rows)
    assert (board.day, [r.event_id for r in board.rows], board.ahead) == (after(1), ["tue-pm", "tue"], True)
    said = words(tv_view.board_html(board, as_of="", now=at))
    assert "Tomorrow · Tuesday, December 8" in said and "2 lessons next" in said
    assert "is over" not in said and "are over" not in said  # one of today's is still under way
    assert [line.day for line in board.days] == [after(1)]  # the bands still start today
    # Before its time, today as before.
    early = tv.ski_board(df, crew(), datetime(2026, 12, 7, 15, 0), rows)
    assert (early.day, [r.event_id for r in early.rows], early.ahead) == (DAY0, ["late"], False)


# ---------------------------------------------------------------------------
# Page size
# ---------------------------------------------------------------------------
def _plain(i: int) -> tv.Row:
    t0 = pd.Timestamp(f"{on(0)} 09:00") + pd.Timedelta(minutes=10 * i)
    return tv.Row(f"r{i}", t0, t0 + pd.Timedelta(hours=1), "Ski lesson", "A.B.", ["Ari Alder"], 0,
                  C.SKI_DEFAULT_LOCATION, False, False, section="Ski")


def _band_units(page: str) -> int:
    """What the bands take of a page, in sixteenths of a row (tv.ROW_UNITS), counted from what is drawn: the stale
    banner and the note under the clock a row each; the red band and the waitlist line what their lines take
    (tv.band_units), a red band line a day (each fits one) and the waitlist line, its label in it, one a
    tv.WAIT_CHARS characters."""
    taken = tv.ROW_UNITS * sum(1 for mark in ("class='tv-stale'", "class='tv-note'", "class='tv-shifts'")
                               if mark in page)
    lines = len([x for x in red_band(page) if not x.startswith("+ ")])
    taken += tv.band_units(max(lines, 2) if any(x.startswith("+ ") for x in red_band(page)) else lines)
    wait = wait_line(page)
    taken += tv.band_units(-(-len(f"{tv.WAIT_LABEL} {wait}") // tv.WAIT_CHARS)) if wait else 0
    return taken


def _crowded(**kw) -> tuple[list, str]:
    """A board of 20 plain lessons with the stale banner on, 6 days that need an instructor and 14 waitlist days."""
    # Canyons: each day's line fits one line of the band (tv.DAY_CHARS), so each weighs one.
    days = [skidays.DayLine(after(d), 3, {"AM": 2, "PM": 1}, {"CY": 1}, ("a", "b", "c"), 0) for d in range(1, 7)]
    board = tv.Board(DAY0, [_plain(i) for i in range(20)], [], ski=True, days=days,
                     waitlist=[(after(d), 6) for d in range(14)])
    return days, tv_view.board_html(board, as_of="", now=NOW, stale_minutes=200, **kw)


def test_a_day_at_one_resort_is_one_line_of_the_red_band_and_two_resorts_may_take_two():
    """A red band line holds 86 characters on a 16:9 TV and 70 on the narrowest board that pages, so a day with
    lessons at one resort is one line and weighs one; a longer one (two resorts by name, "Deer Valley 1, Canyons 1")
    counts as two, never less than it takes."""
    one = skidays.DayLine(after(3), 3, {"AM": 1, "PM": 2}, {"CY": 1}, ("a", "b", "c"), 0)
    assert 60 < len(skidays.line_words(one)) <= tv.DAY_CHARS and tv.red_lines([one], 1) == 1
    two = skidays.DayLine(after(3), 3, {"AM": 1, "PM": 2}, {"DV": 1, "CY": 1}, ("a", "b", "c"), 0)
    assert skidays.line_words(two).endswith("· Deer Valley 1, Canyons 1")
    assert tv.DAY_CHARS < len(skidays.line_words(two)) <= 86 and tv.red_lines([two], 1) == 2
    many = skidays.DayLine(after(3), 12, {"AM": 6, "PM": 6}, {"DV": 2, "CY": 1, "PCM": 1}, tuple("abcdefghijkl"), 0)
    assert len(skidays.line_words(many)) > tv.DAY_CHARS and tv.red_lines([many], 1) == 2
    assert tv.red_lines([one, many, one], 3) == 4
    # "+ 2 more days" sits under the band's heading: no line of its own beside two days or more, one beside one.
    assert tv.red_lines([one] * 6, 4) == 4 and tv.red_lines([one] * 6, 1) == 2 and tv.red_lines([one], 1) == 1


def test_a_page_holds_its_bands_and_at_least_four_lessons():
    days, page = _crowded()
    (grid, used), taken = page_units(page), _band_units(page)
    assert "class='tv-stale'" in page
    assert grid == round(tv.ROW_UNITS * C.TV_ROWS_PER_PAGE) - taken  # the page's grid is what the bands leave
    assert all(u <= grid for u in used)  # a heading and its one-line lessons never run past it
    assert grid >= C.SKI_TV_MIN_ROWS * tv.ROW_UNITS and page_rows(page)[0] >= C.SKI_TV_MIN_ROWS  # room for lessons
    assert red_band(page)[0] == skidays.line_words(days[0])  # the soonest day stays on the band


@pytest.mark.parametrize("per_page, note, shown, wait", [
    (None, "", 4, True),                     # 9 rows: everything
    (None, tv_view.PRIVATE_NOTE, 4, True),   # a note under the clock too: still room for both
    (7, "", 4, False),                       # the waitlist line goes first
    (6, "", 2, False),                       # then the red band shortens a day at a time
    (5, "", 1, False),                       # never below one day and how many more
])
def test_the_waitlist_line_goes_first_then_the_red_band_shortens(monkeypatch, per_page, note, shown, wait):
    monkeypatch.setattr(C, "SKI_TV_BAND_LINE_ROWS", 0.5)  # a band line weighs half a lesson row
    monkeypatch.setattr(C, "SKI_TV_RED_LINES", 4)
    monkeypatch.setattr(C, "SKI_TV_MIN_ROWS", 4)
    monkeypatch.setattr(C, "TV_ROWS_PER_PAGE", per_page or 9)
    days, page = _crowded(note=note)
    (grid, used), taken = page_units(page), _band_units(page)
    assert grid == round(tv.ROW_UNITS * C.TV_ROWS_PER_PAGE) - taken and all(u <= grid for u in used)
    assert red_band(page) == [skidays.line_words(d) for d in days[:shown]] + [f"+ {6 - shown} more days"]
    assert bool(wait_line(page)) is wait
    if wait:
        assert wait_line(page).endswith("+ 11 more days")


def test_the_red_bands_lines_are_the_boards_body_size():
    """Read from across the room, what the red band says is its lines: they are the board's body size (at least
    32 px on a 1920x1080 TV), as its heading is; the waitlist line under it is quieter, and smaller."""
    css = tv_view.page_css(kiosk=True)

    def size(selector: str) -> float:
        found = re.search(r"(?m)^" + re.escape(selector) + r" \{(.*?)\}", css, flags=re.S)
        assert found, selector
        return float(re.search(r"font-size: ([\d.]+)em", found.group(1)).group(1))

    assert size(".tv-days h2") == size(".tv-days ul") == 1
    assert size(".tv-wait") < 1


# ---------------------------------------------------------------------------
# What the wall may show
# ---------------------------------------------------------------------------
SEEDED = ("bi-ski", "mono-ski", "VI guide", "DSC-4471", "Appt-904512", "A-0042-7781", "HOC 66120", "66120",
          "Wren Willow", "Vi Vale", "Erin Example", "sit-ski", "tether", "Requested this instructor", "s-0001",
          "Snow Day Fund")


def test_the_wall_never_shows_a_discipline_a_number_a_support_need_or_a_volunteer():
    df = merged(
        lesson("a", staff=["ari-alder", "vi-vale"], title="Ski lesson · Erin Example",
               notes="Requested this instructor; uses a sit-ski; Appt-904512"),
        lesson("b", half="PM", title="Equipment lesson · Q.R.", notes=f"{NOT_STAFFED}; tether; HOC 66120"),
        lesson("c", 1, staff=["bo-birch"], notes="Interns/Volunteer: Wren Willow; A-0042-7781"),
        offering("o", 1, title="Ski & Snowboard Single Lesson", waitlisted=2, notes="Snow Day Fund"))
    rows = sheet(row("a", instructor="Ari Alder", volunteers="Vi Vale; Wren Willow", discipline="mono-ski",
                     hoc="HOC 66120", pkey="Appt-904512", notes="bi-ski; DSC-4471", title="Ski lesson · Erin Example"),
                 row("b", half="PM", section="Equipment", lesson_type="Equipment", discipline="bi-ski", hoc="1",
                     pkey="s-0001", initials="Q.R.", notes="VI guide", title="Equipment lesson · Q.R."),
                 row("c", 1, instructor="Bo Birch", volunteers="Wren Willow", discipline="DSC-4471",
                     pkey="A-0042-7781"))
    shown = tv_view.wall(snapshot(df, rows), planning.Plans(), NOW, ski=True)
    said = words(shown.html)
    drawn = re.sub(r"<script>.*?</script>|<style>.*?</style>", " ", shown.html, flags=re.S)
    assert "Ari A." in said and "E.E." in said and "Q.R." in said and "Equipment lesson" in said
    assert "Lessons requested (waitlist): Tue Dec 8 · 2 lessons" in said  # Tuesday's, counted
    for seeded in SEEDED:
        assert seeded.lower() not in drawn.lower(), seeded
    assert "volunteer" not in said.lower()


# ---------------------------------------------------------------------------
# The lobby board, the picture kept between refreshes, and the log
# ---------------------------------------------------------------------------
def _sample_wall(sample_snapshot, **kw):
    from roundup import store
    plans = planning.Plans.from_store(store.Store.open("sample")).published_only()
    snap = replace(sample_snapshot, events=planning.merge(sample_snapshot.events, plans, sample_snapshot.staff))
    return snap, tv_view.wall(snap, plans, NOW, **kw)


def test_the_lobby_board_is_as_it_was(sample_snapshot):
    snap, lobby = _sample_wall(sample_snapshot)
    assert not lobby.board.ski and lobby.board.days == [] and lobby.board.waitlist == []
    every = tv.board_for(snap.events, snap.staff, NOW, None, horses=tv.horse_names(snap.resources))
    assert [r.event_id for r in lobby.board.rows] == [r.event_id for r in every.rows]
    assert "Every program" in lobby.html and "tv-days" not in lobby.html and "tv-wait" not in lobby.html
    assert lobby.shifts and "Shifts to pick up" in lobby.html
    # Its "no instructor" band is the one it always had.
    nobody = replace(_plain(0), instructors=[], needs=True)
    page = tv_view.board_html(tv.Board(DAY0, [nobody], [nobody]), as_of="", now=NOW)
    assert "1 lesson has no instructor" in words(page) and "tv-days" not in page


def test_the_sample_ski_board_on_its_first_day(sample_snapshot):
    snap, shown = _sample_wall(sample_snapshot, ski=True)
    lessons = skidays.lessons(snap.events, snap.ski_rows, staff=snap.staff)
    first, last = skidays.posted_window(NOW)
    assert shown.board.day == DAY0 and shown.board.rows and shown.board.ski
    assert {r.event_id for r in shown.board.rows} <= set(lessons["event_id"])
    assert shown.board.days == skidays.day_lines(lessons, first, last)
    assert len(shown.board.days) > C.SKI_TV_RED_LINES and shown.board.waitlist
    said = words(shown.html)
    assert red_band(shown.html)[0] == skidays.line_words(shown.board.days[0])
    assert red_band(shown.html)[-1] == f"+ {len(shown.board.days) - C.SKI_TV_RED_LINES} more days"
    assert wait_line(shown.html).startswith(tv.waitlist_words(shown.board.waitlist[0]))
    assert shown.shifts == [] and "Shifts to pick up" not in said and "volunteer" not in said.lower()
    # Lessons with no instructor lead.
    needs = [r.needs for r in shown.board.rows]
    assert needs == sorted(needs, reverse=True)


def test_a_change_of_type_or_resort_is_marked_and_a_picture_from_older_code_marks_nothing():
    lesson_row = _plain(0)
    evs = pd.DataFrame({"event_id": ["r0"], "status": ["confirmed"], "start": [lesson_row.start]})
    seen, changes = tv.track(None, tv.Board(DAY0, [lesson_row], [], ski=True), [], evs, NOW)
    assert seen["picture"] == tv.PICTURE and not changes.rows
    later = NOW + timedelta(seconds=15)
    for changed in (replace(lesson_row, section="Equipment"), replace(lesson_row, resort="DV")):
        _, changes = tv.track(seen, tv.Board(DAY0, [changed], [], ski=True), [], evs, later)
        assert changes.rows == {"r0": later}
    # A wall left up while Roundup's code was updated kept a picture of another kind: nothing is "Just updated".
    older = {"day": DAY0, "rows": {"r0": (("Ari Alder",), 0, "", False, ())}, "shifts": {}, "about": {},
             "changed_rows": {}, "changed_shifts": {}, "filled": []}
    _, changes = tv.track(older, tv.Board(DAY0, [lesson_row], [], ski=True), [], evs, later)
    assert not changes.rows and not changes.shifts and not changes.filled


def test_salesforce_ski_lessons_with_no_sheet_lesson_are_logged_as_counts_and_never_shown(caplog):
    df = merged(lesson("tue", 1, staff=["ari-alder"]),                         # the sheet covers Tuesday only
                offering("m1", 0, booked=2), offering("m2", 0, "PM", booked=1),
                offering("m3", 0, title="Priority Booking Ski & Snowboard Single Lesson", booked=1),
                offering("m4", 0, booked=0),                                    # nobody booked
                offering("club", 0, title="Sample Snow Social Club", booked=5),  # a club, not a lesson
                offering("t1", 1, booked=3))                                    # Tuesday's: the sheet lesson's twin
    found = {"Priority Booking Ski & Snowboard Single Lesson": (1, 1), "Ski & Snowboard Single Lesson": (2, 3)}
    assert tv.unmatched_offerings(df, DAY0) == found and tv.unmatched_offerings(df, after(1)) == {}
    shown = tv_view.wall(snapshot(df, sheet(row("tue", 1, instructor="Ari Alder"))), planning.Plans(), NOW,
                         ski=True)
    assert shown.board.day == after(1) and shown.unmatched == {DAY0: found}  # today's, though it shows Tuesday
    assert "Single Lesson" not in words(shown.html) and "Social Club" not in words(shown.html)
    with caplog.at_level(logging.INFO, logger=tv_view.__name__):
        mark = tv_view.note_unmatched(shown.unmatched)
        again = tv_view.note_unmatched(shown.unmatched, mark)  # the next refresh: said once
    said = [(r.levelno, r.getMessage()) for r in caplog.records if r.name == tv_view.__name__]
    assert said == [(logging.WARNING,  # kept by a server with no logging set up
                     "Ski TV board, 2026-12-07: Salesforce has ski lessons booked with no lesson on the ski sheet, "
                     "not shown (Priority Booking Ski & Snowboard Single Lesson: 1 offering, 1 booked; "
                     "Ski & Snowboard Single Lesson: 2 offerings, 3 booked).")]
    assert again == mark and tv_view.note_unmatched({}, mark) is None


# ---------------------------------------------------------------------------
# On its own address
# ---------------------------------------------------------------------------
def test_the_ski_board_on_its_own_address_shows_today_whatever_the_address_says(monkeypatch, tmp_path):
    from roundup import data

    from .test_pages import _board, errors, run_page
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    at = run_page(monkeypatch, "home", query={"board": "ski-tv", "day": "2026-12-19"})
    assert errors(at) == []
    board = _board(at)
    assert "Monday, December 7" in board and "Saturday, December 19" not in board
    assert "Days that need an instructor" in board and "class='tv-wait'" in board
    assert "Shifts to pick up" not in board and "Sample data" in board


# ---------------------------------------------------------------------------
# Resorts by name, never a code alone (roundup/words.py)
# ---------------------------------------------------------------------------
RESORT_CODE = re.compile(r"(?<![\w-])(" + "|".join(sorted(C.SKI_RESORTS, key=len, reverse=True)) + r")(?![\w-])")


def test_the_red_band_and_an_offsite_lesson_say_the_resort_by_name(monkeypatch, tmp_path):
    """?board=ski-tv on the sample's Tue Dec 8: the red band's line for the day ends 'Deer Valley 1' and the lesson
    there says 'Deer Valley'; no resort's code alone anywhere on the board."""
    from roundup import data

    from .test_pages import _board, errors, run_page
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 7, 0))
    at = run_page(monkeypatch, "home", query={"board": "ski-tv"})
    assert errors(at) == []
    board = _board(at)
    band = red_band(board)
    assert any(line.startswith("Tue Dec 8 ·") and line.endswith("· Deer Valley 1") for line in band), band
    heads = [words(chunk.split("</div>")[0]) for chunk in re.split(r"(?=<div class='tv-group)", board)[1:]]
    assert any(re.fullmatch(r"\d+:\d\d [AP]M · Deer Valley Offsite.*", h) for h in heads), heads
    assert RESORT_CODE.findall(words(board)) == [], words(board)
