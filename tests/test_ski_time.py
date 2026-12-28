"""One time and one name per ski lesson on every page (owner, Dec 23, 2026: the ski sheet's time everywhere,
Salesforce's only in Details and on the Audit), and an instructor's own time off on Ski lessons.

- roundup/sources/ski.py: a lesson's event starts at its row's own start (lesson_window), else at its half day's,
  and its title says its section-level type (lesson_title); the row keeps its own title, so event ids and
  check-in keys (checkin.lesson_keys) stay put.
- roundup/skidays.py: salesforce_start and salesforce_line, Salesforce's time for a sheet lesson when it differs.
- roundup/views/ski_instructor.py: the own time off line, the muted card and My days first.

Invented data only: hand-made rows and bookings, and the committed sample (data/raw/ pointed at an empty folder,
Utah's clock pinned to Mon Dec 7, 2026, the first day of the sample's ski sheet). Lessons are found by what they
are, never by counts of the whole sample.
"""
from __future__ import annotations

import html
import re
from dataclasses import replace
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import away, checkin, data, skidays, ui
from roundup import config as C
from roundup.rules import fmt_range, fmt_time
from roundup.skischema import BOOKING_COLUMNS, SHEET_COLUMNS
from roundup.sources import ski
from roundup.views import ski_instructor as skii

from .conftest import ev, events
from .test_pages import RUNNER, _board, errors

MON = date(2026, 12, 7)
NOW = datetime(2026, 12, 7, 7, 0)
PM_START, PM_END = C.SKI_HALF_DAYS["PM"]
AM_START, AM_END = C.SKI_HALF_DAYS["AM"]


@pytest.fixture
def sample(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: MON)
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", "")
    return data.load_snapshot("sample")


def plain(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\u00a0", " ").replace("\u2060", "")
    text = text.replace("\u200b", "")
    return re.sub(r"\s+", " ", text).strip()


def run(monkeypatch, page: str, role: str | None = None, query: dict | None = None,
        state: dict | None = None) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=180)
    if role:
        at.session_state["view_role"] = role
    for k, v in (state or {}).items():
        at.session_state[k] = v
    for k, v in (query or {}).items():
        at.query_params[k] = v
    at.run()
    assert errors(at) == []
    return at


def said(at: AppTest) -> str:
    """Every word the page's main area shows (its markdown and HTML), read as a person reads them."""
    bits = [m.value for m in at.main.markdown] + [c.value for c in at.main.caption]
    bits += [getattr(getattr(e, "proto", None), "body", "") for e in at.get("html")]
    return plain(" ".join(bits))


def sheet_lesson(snap, *, day: date = MON, half: str | None = None, start: str | None = None,
                 lesson_type: str | None = None, row_kind: str | None = None) -> tuple[dict, dict]:
    """(the sheet row, its event) of the first lesson on `day` with an instructor that fits what's asked."""
    rows = snap.ski_rows
    found = rows[(rows["kind"] == "lesson") & (rows["below_grid"] != "1") & (rows["date"] == day.isoformat())
                 & (rows["instructor"] != "")]
    if half:
        found = found[found["half"] == half]
    if start is not None:
        found = found[found["start"] == start]
    if lesson_type:
        found = found[found["lesson_type"] == lesson_type]
    if row_kind:
        found = found[found["title"].str.startswith(row_kind)]
    assert not found.empty, "the sample has no such lesson"
    row = found.iloc[0].to_dict()
    by_id = snap.events.set_index("event_id")
    return row, {**by_id.loc[row["event_id"]].to_dict(), "event_id": row["event_id"]}


def sheet_row(day: str, half: str, start: str = "", *, title: str = "Ski lesson · Q.R.", instructor: str = "Ash Sample",
              lesson_type: str = "Ski", kind: str = "lesson") -> dict:
    r = dict.fromkeys(SHEET_COLUMNS, "")
    r.update(date=day, half=half, kind=kind, title=title, instructor=instructor, start=start, section="Single",
             lesson_type=lesson_type, initials=title.split(" · ")[-1], location=C.SKI_DEFAULT_LOCATION,
             status="confirmed")
    return r


# ---------------------------------------------------------------------------
# a, b: the sheet's start is the event's start; a row with none takes its half day's
# ---------------------------------------------------------------------------
def test_a_lesson_starts_at_its_rows_own_start():
    """cp2 #11: a row that starts at 1:00 PM in an afternoon that starts at 12:30 PM makes an event at 1:00 PM, to
    the half day's end; one at 9:30 AM likewise."""
    rows = pd.DataFrame([sheet_row("2026-12-07", "PM", "13:00"), sheet_row("2026-12-07", "AM", "09:30",
                                                                         title="Ski lesson · S.T.")],
                        columns=SHEET_COLUMNS)
    found = ski.events_from_rows(rows)
    lessons = found[found["event_type"] == "individual lesson"].set_index("title")
    pm, am = lessons.loc["Ski lesson · Q.R."], lessons.loc["Ski lesson · S.T."]
    assert (pm["start"], pm["end"]) == (pd.Timestamp("2026-12-07 13:00"), pd.Timestamp.combine(MON, PM_END))
    assert (am["start"], am["end"]) == (pd.Timestamp("2026-12-07 09:30"), pd.Timestamp.combine(MON, AM_END))


def test_a_row_with_no_start_takes_its_half_days():
    rows = pd.DataFrame([sheet_row("2026-12-07", "PM", "")], columns=SHEET_COLUMNS)
    lesson = ski.events_from_rows(rows).query("event_type == 'individual lesson'").iloc[0]
    assert (lesson["start"], lesson["end"]) == (pd.Timestamp.combine(MON, PM_START), pd.Timestamp.combine(MON, PM_END))
    # Nonsense and a start at the half day's end: the half day's start, or the half day's length from it.
    assert ski.lesson_window(MON, "PM", "nope") == ski.lesson_window(MON, "PM", "")
    begin, finish = ski.lesson_window(MON, "PM", PM_END.strftime("%H:%M"))
    length = pd.Timestamp.combine(MON, PM_END) - pd.Timestamp.combine(MON, PM_START)
    assert (begin, finish - begin) == (pd.Timestamp.combine(MON, PM_END), length)


def test_the_event_id_and_the_check_in_key_keep_the_rows_own_title():
    """The title on screen says the lesson's type, but the event id and the check-in key are made from the row's own
    title, so plans and check-ins made before stay on the same lesson."""
    row = sheet_row("2026-12-07", "AM", "09:30", title="Ski lesson · N.H.", lesson_type="Equipment")
    rows = pd.DataFrame([row], columns=SHEET_COLUMNS)
    found, ids = ski.events_from_rows(rows, row_ids=True)
    lesson = found.set_index("event_id").loc[ids[0]]
    assert lesson["title"] == "Equipment lesson · N.H."
    assert ids[0] == ski._eid(MON, "lesson", "AM", "Ash Sample", "Ski lesson · N.H.", 0)
    keys = checkin.lesson_keys(rows.assign(event_id=ids))
    assert keys == checkin.lesson_keys(rows.assign(event_id=ids, title="Ski lesson · N.H."))


def test_the_sample_shows_the_sheets_time_on_every_page(monkeypatch, sample):
    """One lesson that starts at 1:00 PM on the sheet, in an afternoon that starts at 12:30 PM: its event, My
    schedule, Ski lessons, both TV boards and Find all say 1:00 PM."""
    row, lesson = sheet_lesson(sample, half="PM", start="13:00")
    start = pd.Timestamp(f"{row['date']} 13:00")
    assert pd.Timestamp(lesson["start"]) == start
    when = fmt_range(start, pd.Timestamp(lesson["end"]))
    half_day = fmt_range(pd.Timestamp.combine(MON, PM_START), pd.Timestamp(lesson["end"]))
    initials = row["initials"]
    sid = lesson["staff"][0]

    # Ski lessons (everyone's day) and ?board=ski-tv
    at = run(monkeypatch, "ski-instructor")
    cards = [c for c in re.findall(r"<li class='rb-card[^']*'>(.*?)</li>", " ".join(m.value for m in at.main.markdown),
                                   flags=re.S) if initials in plain(c)]
    assert cards and all(plain(c).startswith(when) for c in cards), [plain(c) for c in cards]
    for board in ("ski-tv", "tv"):
        shown = plain(_board(run(monkeypatch, "home", query={"board": board})))
        assert initials in shown, board
        near = shown[max(0, shown.index(initials) - 160):shown.index(initials) + 160]
        assert fmt_time(start) in near and fmt_time(pd.Timestamp.combine(MON, PM_START)) not in near, (board, near)

    # My schedule, a planner looking at that instructor's day
    at = run(monkeypatch, "my", "Program manager", query={"person": sid, "day": row["date"]},
             state={ui.RUNS_KEY: 1})
    shown = said(at)
    assert initials in shown and fmt_time(start) in shown
    theirs = sample.events[sample.events["staff"].map(lambda s: sid in s)]
    theirs = theirs[theirs["start"].dt.date == MON]
    if not any(fmt_range(a, b) == half_day for a, b in zip(theirs["start"], theirs["end"])):
        assert half_day not in shown


# ---------------------------------------------------------------------------
# c: one kind word
# ---------------------------------------------------------------------------
def test_one_kind_word_on_ski_lessons_my_schedule_and_the_tv(monkeypatch, sample):
    """An equipment lesson the sheet titled "Ski lesson · …" reads Equipment on Ski lessons, My schedule and both TV
    boards, and never "Ski lesson · <its initials>"."""
    row, lesson = sheet_lesson(sample, lesson_type="Equipment", row_kind="Ski lesson")
    initials = row["initials"]
    assert lesson["title"] == f"Equipment lesson · {initials}"
    old = f"Ski lesson · {initials}"
    at = run(monkeypatch, "ski-instructor")
    cards = [plain(c) for c in re.findall(r"<li class='rb-card[^']*'>(.*?)</li>",
                                          " ".join(m.value for m in at.main.markdown), flags=re.S)]
    mine = [c for c in cards if initials in c]
    assert mine and all(" Equipment" in c for c in mine), mine
    for board in ("ski-tv", "tv"):
        shown = plain(_board(run(monkeypatch, "home", query={"board": board})))
        assert initials in shown and old not in shown, board
        near = shown[max(0, shown.index(initials) - 120):shown.index(initials) + 40]
        assert "Equipment" in near, (board, near)
    at = run(monkeypatch, "my", "Program manager", query={"person": lesson["staff"][0], "day": row["date"]},
             state={ui.RUNS_KEY: 1})
    shown = said(at)
    assert f"Equipment lesson · {initials}" in shown and old not in shown


# ---------------------------------------------------------------------------
# d, e: Salesforce's time, in Details only
# ---------------------------------------------------------------------------
def _snap(lesson_start: str = "13:00", booking_start: str = "12:30", *, bookings: bool = True, offers=()):
    row = sheet_row("2026-12-07", "PM", lesson_start)
    row.update(pkey="key-qr", event_id="ski:test-qr")
    rows = pd.DataFrame([row], columns=[*SHEET_COLUMNS, "event_id"])
    lesson = ev("Ski lesson · Q.R.", start=f"2026-12-07 {lesson_start}", end="2026-12-07 15:00",
                event_id="ski:test-qr", source="ski_schedule", department="Ski & Snowboard",
                event_type="individual lesson", code="SKI", staff=["ash-sample"])
    sold = [ev("Ski & Snowboard Single Lesson", start=f"2026-12-07 {t}", end="2026-12-07 15:00", event_id=f"sf{i}",
               source="portal", department="Ski & Snowboard", event_type="offering", code="")
            for i, t in enumerate(offers)]
    book = dict.fromkeys(BOOKING_COLUMNS, "")
    book.update(booking_key="skb-1", record_id="a0KS00000000000001", date="2026-12-07", half="PM",
                start=booking_start, section="Single", status="Registered", initials="Q.R.", pkey="key-qr")
    found = pd.DataFrame([book] if bookings else [], columns=list(BOOKING_COLUMNS))
    snap = SimpleNamespace(events=events(lesson, *sold), ski_rows=rows, ski_bookings=found,
                           ski_bookings_fields=frozenset({"start", "resort", "discipline", "equipment"}))
    return snap, snap.events.iloc[0].to_dict()


def test_salesforce_start_is_the_paired_bookings_time_only_when_it_differs():
    snap, lesson = _snap("13:00", "12:30")
    assert skidays.salesforce_start(lesson, snap) == pd.Timestamp("2026-12-07 12:30")
    assert skidays.salesforce_line(lesson, snap) == "Salesforce says 12:30 PM."
    snap, lesson = _snap("13:00", "13:00")
    assert skidays.salesforce_start(lesson, snap) is None and skidays.salesforce_line(lesson, snap) == ""
    # Without Salesforce's bookings (matching off): the half day's one lesson offering, never a guess between two.
    snap, lesson = _snap("13:00", bookings=False, offers=("12:30",))
    assert skidays.salesforce_line(lesson, snap) == "Salesforce says 12:30 PM."
    snap, lesson = _snap("13:00", bookings=False, offers=("12:30", "12:45"))
    assert skidays.salesforce_start(lesson, snap) is None
    snap, lesson = _snap("13:00", bookings=False, offers=("13:00",))
    assert skidays.salesforce_start(lesson, snap) is None


def test_salesforce_says_nothing_about_a_booking_that_isnt_a_sheet_lesson(sample):
    snap, _lesson = _snap("13:00", "12:30")
    rec = ev("AR - Morning Group", start="2026-12-07 12:30", end="2026-12-07 14:00")
    assert skidays.salesforce_start(rec, snap) is None and skidays.salesforce_line(rec, snap) == ""
    # The sample: Salesforce's time shows only for the lessons it has at another time.
    lessons = sample.events[(sample.events["source"] == "ski_schedule")
                            & (sample.events["event_type"] == "individual lesson")
                            & (sample.events["start"].dt.date == date(2026, 12, 8))]
    lines = {e["event_id"]: (skidays.salesforce_line(e, sample), skidays.salesforce_start(e, sample), e["start"])
             for e in lessons.to_dict("records")}
    said_ = [(w, at, start) for w, at, start in lines.values() if w]
    assert said_ and len(said_) < len(lines), lines  # some lessons, never every one
    for w, at, start in said_:
        assert at is not None and at != pd.Timestamp(start) and w == f"Salesforce says {fmt_time(at)}."


def _details(eid: str) -> dict:
    return {"_rb_dialog": {"ids": [eid], "page": "home", "heading": ""}}


@pytest.mark.xfail(strict=True, reason="Details draws skidays.salesforce_line under When once the lead adds it to "
                                       "Wave 17's views/details.py (ski-time's notes for the lead): then drop this mark")
def test_details_says_salesforces_time_only_on_a_ski_lesson_where_it_differs(monkeypatch, sample):
    lessons = sample.events[(sample.events["source"] == "ski_schedule")
                            & (sample.events["event_type"] == "individual lesson")
                            & (sample.events["start"].dt.date == date(2026, 12, 8))]
    said_ = [(e["event_id"], skidays.salesforce_line(e, sample)) for e in lessons.to_dict("records")]
    eid, line = next((i, w) for i, w in said_ if w)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 7, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: date(2026, 12, 8))
    at = run(monkeypatch, "home", "Program manager", state=_details(eid))
    [box] = at.get("dialog")
    assert line in plain(" ".join(m.value for m in box.markdown))
    rec = sample.events[(sample.events["department"] == "Recreation")
                        & (sample.events["start"].dt.date == date(2026, 12, 8))].iloc[0]
    at = run(monkeypatch, "home", "Program manager", state=_details(rec["event_id"]))
    [box] = at.get("dialog")
    assert "Salesforce says" not in plain(" ".join(m.value for m in box.markdown))


# ---------------------------------------------------------------------------
# f: an instructor's own time off on Ski lessons; My days first
# ---------------------------------------------------------------------------
@pytest.fixture
def time_off(monkeypatch, sample):
    """The sample with time off from 12:00 PM to 3:30 PM on Mon Dec 7 for the instructor of an afternoon lesson that
    starts at 1:00 PM (a time-off entry, as Outlook's or the sheet's), marked as data.load_snapshot marks."""
    row, lesson = sheet_lesson(sample, half="PM", start="13:00")
    sid = lesson["staff"][0]
    load = data.load_snapshot

    def snapshot(mode=None, folder=None):
        snap = load(mode) if folder is None else load(mode, folder=folder)
        off = ev("Ski OFF", start="2026-12-07 12:00", end="2026-12-07 15:30", event_id="ski:test-off",
                 source="ski_schedule", department="Ski & Snowboard", event_type="time off", code="", staff=[sid])
        evs = pd.concat([snap.events, events(off)], ignore_index=True)
        return replace(snap, events=away.mark(evs, snap.staff))

    monkeypatch.setattr(data, "load_snapshot", snapshot)
    monkeypatch.setattr(data, "snapshot_stamp", lambda mode=None: 4_200_181.0)
    return row, lesson, sid


def test_an_instructor_on_time_off_sees_it_on_ski_lessons_and_their_card_is_muted(monkeypatch, time_off):
    row, lesson, sid = time_off
    at = run(monkeypatch, "ski-instructor", "Staff member", state={"view_person": sid})
    assert at.toggle(key=skii.MINE_KEY).value is True  # My days first for their own page
    body = " ".join(m.value for m in at.main.markdown)
    assert ("You're on time off 12:00 PM–3:30 PM: your program manager will find cover for your 1:00 PM lesson."
            in plain(body)), plain(body)
    cards = re.findall(r"<li class='(rb-card[^']*)'>(.*?)</li>", body, flags=re.S)
    [(cls, card)] = [(c, x) for c, x in cards if row["initials"] in plain(x) and "1:00 PM" in plain(x)]
    assert "rb-skii-off" in cls and "Time off: your program manager will find cover." in plain(card)
    assert "on time off" not in plain(card).replace("Time off:", "")  # never counted as "1 instructor on time off"
    others = [(c, x) for c, x in cards if (c, x) != (cls, card)]
    assert others and not any("rb-skii-off" in c for c, _x in others)  # their morning lessons aren't muted
    assert not [b for b in at.main.button if "Confirm" in str(b.label)]  # the page asks nobody to confirm
    for word in ("reason", "sick", "medical"):
        assert word not in plain(body).casefold()


def test_someone_elses_time_off_is_only_counted(monkeypatch, time_off):
    row, lesson, sid = time_off
    at = run(monkeypatch, "ski-instructor")  # Leadership, everyone's day
    body = plain(" ".join(m.value for m in at.main.markdown))
    assert "You're on time off" not in body and "1 instructor on time off" in body


def test_the_own_time_off_words():
    day = MON
    row = {"event_id": "ski:a", "start": pd.Timestamp("2026-12-07 13:00"), "end": pd.Timestamp("2026-12-07 15:00"),
           "staff": ["ash-sample"]}
    two = {**row, "event_id": "ski:b", "start": pd.Timestamp("2026-12-07 09:30"),
           "end": pd.Timestamp("2026-12-07 11:30")}
    off = events(ev("Ash OFF", start="2026-12-07 00:00", end="2026-12-08 00:00", event_id="off", event_type="time off",
                    staff=["ash-sample"]))
    plans = SimpleNamespace(availability_exceptions=pd.DataFrame())
    by_id = {"ski:a": {"away": ["ash-sample"]}, "ski:b": {"away": ["ash-sample"]}}
    words = skii.own_time_off(pd.DataFrame([two, row]), by_id, off, plans, "ash-sample", day)
    assert words == ("You're on time off all day: your program manager will find cover for your 9:30 AM and "
                     "1:00 PM lessons.")
    # Approved in Roundup, part of the day; someone else's lesson, or one they aren't away for, says nothing.
    plans = SimpleNamespace(availability_exceptions=pd.DataFrame([
        {"staff_id": "ash-sample", "day": "2026-12-07", "kind": "off", "status": "approved", "start_time": "12:00",
         "end_time": "15:30"}]))
    words = skii.own_time_off(pd.DataFrame([row]), by_id, events(), plans, "ash-sample", day)
    assert words == "You're on time off 12:00 PM–3:30 PM: your program manager will find cover for your 1:00 PM lesson."
    assert skii.own_time_off(pd.DataFrame([row]), {"ski:a": {"away": []}}, off, plans, "ash-sample", day) == ""
    assert skii.own_time_off(pd.DataFrame([row]), by_id, off, plans, "bo-sample", day) == ""
    assert skii.own_time_off(pd.DataFrame([row]), by_id, off, plans, "", day) == ""


def test_my_days_starts_on_for_their_own_page_with_lessons_and_off_for_me_in_the_address(monkeypatch, sample):
    row, lesson = sheet_lesson(sample, half="PM", start="13:00")
    sid = lesson["staff"][0]
    at = run(monkeypatch, "ski-instructor", "Staff member", state={"view_person": sid})
    assert at.toggle(key=skii.MINE_KEY).value is True
    cards = re.findall(r"<li class='rb-card[^']*'>", " ".join(m.value for m in at.main.markdown))
    assert cards  # their lessons over the posted window
    at = run(monkeypatch, "ski-instructor", query={"me": sid})  # &me= in the address: everyone's day first
    assert at.toggle(key=skii.MINE_KEY).value is False
    lessons = skidays.lessons(sample.events, sample.ski_rows, staff=sample.staff)
    assert skii.mine_first(lessons, sid, True, MON, date(2026, 12, 20))
    assert not skii.mine_first(lessons, sid, False, MON, date(2026, 12, 20))
    assert not skii.mine_first(lessons, sid, True, date(2027, 3, 1), date(2027, 3, 14))  # no lessons then


def test_twins_and_skisync_still_pair_by_day_and_half_day(sample):
    """The sheet's lessons keep their half day: a lesson that starts at 1:00 PM is still an afternoon's, so skisync
    and the twins pair the same lessons as before (tests/test_twins.py and tests/test_skisync.py run unchanged)."""
    from roundup import skisync
    lessons = sample.events[(sample.events["source"] == "ski_schedule")
                            & (sample.events["event_type"] == "individual lesson")]
    half = dict(zip(sample.ski_rows["event_id"], sample.ski_rows["half"]))
    moved = 0
    for e in lessons.to_dict("records"):
        assert skisync.key_for(e) == (pd.Timestamp(e["start"]).date(), half[e["event_id"]]), e["title"]
        moved += pd.Timestamp(e["start"]).time() not in (AM_START, PM_START)
    assert moved  # some start at the sheet's own time, and keep their half day


# ---------------------------------------------------------------------------
# The same time on Find and on Home (SK7: a staff member's My day reads the merged events too)
# ---------------------------------------------------------------------------
def test_find_and_a_staff_members_home_show_the_sheets_time(monkeypatch, sample):
    """The afternoon lesson that starts at 1:00 PM on the sheet: Find's line for it and its instructor's own Home
    (My day) say 1:00 PM, never the afternoon's 12:30 PM start."""
    from roundup import search
    from .test_pages import open_as
    row, lesson = sheet_lesson(sample, half="PM", start="13:00")
    sid = lesson["staff"][0]
    finder = search.Finder(sample.events, sample.staff, sample.resources)
    found = finder.booking_result(lesson, MON, pd.Timestamp(NOW), MON)
    assert fmt_range(pd.Timestamp(lesson["start"]), pd.Timestamp(lesson["end"])) in found.detail
    assert "1:00 PM" in found.detail and "12:30 PM" not in found.detail

    at = open_as(monkeypatch, "home", "Staff member", {"day": MON.isoformat()}, view_person=sid)
    assert errors(at) == []
    shown = said(at)
    assert row["initials"] in shown and "1:00 PM" in shown, shown
    theirs = sample.events[sample.events["staff"].map(lambda s: sid in s)]
    if not (theirs["start"] == pd.Timestamp.combine(MON, PM_START)).any():
        assert fmt_time(pd.Timestamp.combine(MON, PM_START)) not in shown


@pytest.mark.xfail(strict=True, reason="My day and My schedule read only time off kept in Roundup (my_schedule.time_off_spans), "
                                       "not the away marks (the ski sheet's OFF, Outlook's): the lead's one-line fix in "
                                       "views/my_day.py and views/my_schedule.py (ski-time's notes), then drop this mark")
def test_no_confirm_on_home_for_a_lesson_on_their_own_time_off(monkeypatch, time_off):
    """The instructor on time off over their 1:00 PM lesson (the sheet's or Outlook's time off): their Home asks
    nothing about it (no Confirm, no Can't make it) and says a program manager will find cover, as Ski lessons and
    To do (todo.on_time_off) already do."""
    from roundup.views import my_day
    from .test_pages import open_as
    row, lesson, sid = time_off
    at = open_as(monkeypatch, "home", "Staff member", {"day": MON.isoformat()}, view_person=sid)
    assert errors(at) == []
    asks = [b.key for b in at.main.button if lesson["event_id"] in str(b.key)]
    assert not asks, asks
    assert my_day.TIME_OFF_LINE in said(at)
