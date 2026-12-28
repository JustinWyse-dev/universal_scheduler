"""Phase 3: the ski TV board, the season, and the volunteer and CE sheets (counts only). Invented data only."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import readiness, rules, skiseason, skisync, tv, twins
from roundup.sources import ski_extra
from roundup.theme import NEEDS, NO_INSTRUCTOR
from roundup.views import tv as tv_view

from .conftest import SAT, ev, events, person, resources_df, staff_df

DAY = date.fromisoformat(SAT)


def _ski(title, start, end, **kw):
    kw.setdefault("event_type", "individual lesson")
    return ev(title, start=f"{SAT} {start}", end=f"{SAT} {end}", source="ski_schedule", department="Ski & Snowboard",
              location=kw.pop("location", C.SKI_DEFAULT_LOCATION), **kw)


def _crew():
    return staff_df(person("ana", name="Ana Avalanche"), person("ben", name="Ben Bluebird"),
                    person("flo", name="Flo Flurry"), person("vic", name="Vic Volunteer", role="volunteer"))


def _day():
    return events(
        _ski("Ski lesson · A.B.", "09:00", "11:30", staff=["ana", "vic"],
             notes="Requested this instructor; uses a sit-ski", event_id="l1"),
        _ski("Snowboard lesson · C.D.", "09:00", "11:30", staff=[], notes="NOT STAFFED: needs an instructor",
             event_id="l2"),
        _ski("Ski lesson · Erin Example", "12:30", "15:00", staff=["ben"], event_id="l3"),
        _ski("Ski lesson · G.H.", "12:30", "15:00", staff=["ben"], notes="At Canyons", location="Offsite",
             event_id="l4"),
        _ski("Team Flyers", "12:30", "15:00", event_type="session", staff=["ana"], booked=8, event_id="t1"),
        _ski("Ski lesson · Z.Z.", "09:00", "11:30", staff=["ben"], status="cancelled", event_id="gone"),
        _ski("Ski & Snowboard shift", "08:30", "15:30", event_type="staff shift", staff=["ana"], event_id="s1"),
        ev("Flo Flurry · on call (flex)", start=f"{SAT} 00:00", end="2026-12-13 00:00", all_day=True,
           source="ski_schedule", event_type="on call", staff=["flo"], event_id="oc"),
        {**_ski("Ski lesson · J.K.", "09:00", "11:30", staff=["ana"], event_id="sun"),
         "start": "2026-12-13 09:00", "end": "2026-12-13 11:30"},
    )


# ---------------------------------------------------------------------------
# The board
# ---------------------------------------------------------------------------
def test_board_rows_needs_crew_and_places():
    b = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 08:30"))
    assert [r.event_id for r in b.rows] == ["l1", "l2", "l3", "l4", "t1"]  # in time order, cancelled left out
    assert b.total == 5 and b.done == 0
    l1, l2, l3, l4, t1 = b.rows
    assert (l1.lesson, l1.who, l1.instructors, l1.volunteers) == ("Ski lesson", "A.B.", ["Ana Avalanche"], 1)
    assert l2.needs and [r.event_id for r in b.needs] == ["l2"]
    assert l3.who == "E.E."  # a name that slipped into the sheet is cut to initials
    assert (l4.where, l4.offsite) == ("Canyons", True) and (l1.where, l1.offsite) == (C.SKI_DEFAULT_LOCATION, False)
    assert (t1.lesson, t1.who) == ("Team Flyers", "8 people")
    assert b.on_call == ["Flo Flurry"] and b.flex == []
    assert l1.state == "next" and l3.state == "later"  # 9:00 is within TV_NEXT_MINUTES of 8:30


def test_lessons_drop_off_once_over_and_the_next_day_is_named():
    b = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 13:00"))
    assert [r.event_id for r in b.rows] == ["l3", "l4", "t1"] and b.done == 2
    assert all(r.state == "now" for r in b.rows)
    late = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 16:00"))
    assert late.rows == [] and late.next_day == date(2026, 12, 13) and late.next_count == 1


def test_pages_and_states():
    rows = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 08:00")).rows
    # The first lesson has a volunteer under its instructor: a line more, so it weighs 1.5 and has a page alone.
    assert [tv.weight(r) for r in rows] == [1.5, 1, 1, 1, 1]
    assert [len(p) for p in tv.pages(rows, 2)] == [1, 2, 2]
    assert [len(p) for p in tv.pages(rows[1:], 2)] == [2, 2]
    assert tv.pages([], 9) == [[]]
    t = pd.Timestamp
    assert tv.state_of(t(f"{SAT} 09:00"), t(f"{SAT} 10:00"), datetime.fromisoformat(f"{SAT} 06:00")) == "later"
    assert tv.state_of(t(f"{SAT} 09:00"), t(f"{SAT} 10:00"), datetime.fromisoformat(f"{SAT} 10:00")) == "done"


def test_initials():
    assert tv.initials("N.H.") == "N.H." and tv.initials("A.B. & C.D.") == "A.B. & C.D."
    assert tv.initials("Nora Hale") == "N.H." and tv.initials("Nora Hale & Sam Lee") == "N.H. & S.L."


def test_board_html_shows_only_what_the_wall_may_show():
    b = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 08:30"))
    page = tv_view.board_html(b, as_of="Sat Dec 12, 7:00 AM", per_page=3)
    text = re.sub(r"<script>.*?</script>", "", page, flags=re.S)
    for word in ("Ana Avalanche", "Ben Bluebird", "A.B.", "E.E.", "No instructor", "On call", "Flo Flurry",
                 "Offsite", "Canyons", "Starting soon", "Page 1 of 2"):
        assert word in text, word
    # Never notes, support needs, volunteers' names or a participant's name
    for word in ("sit-ski", "Requested", "Vic Volunteer", "Erin", "Example", "NOT STAFFED"):
        assert word not in text, word
    assert "<a " not in text and "<button" not in text and "onclick" not in text  # nothing to click
    assert 'data-reduce="0"' in page and 'data-reduce="1"' in tv_view.board_html(b, as_of="", reduce=True)
    assert "Sample data" in tv_view.board_html(b, as_of="", sample=True)


def test_the_sample_pill_says_sample_data_in_plain_words_never_demo():
    """Roundup is a real tool: the wall says "Sample data", never "demo", and its clock is always Utah's (no day in
    the address sets it, so the pill never says it was set)."""
    b = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 08:30"))
    page = tv_view.board_html(b, as_of="", sample=True)
    seen = re.sub(r"<script>.*?</script>|<style>.*?</style>|<[^>]+>", " ", page, flags=re.S)
    assert "Sample data · invented names" in seen and "demo" not in seen.lower()
    assert "clock set to" not in seen


def test_board_html_says_when_the_day_is_done_or_stale():
    late = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 16:00"))
    page = tv_view.board_html(late, as_of="", stale_minutes=200)
    assert "That's all of today's lessons." in page and "Sunday, December 13" in page
    assert "may be out of date" in page and "3 hours old" in page
    assert "8 days old" in tv_view.board_html(late, as_of="", stale_minutes=8 * 24 * 60)
    # What comes next, and when it starts: "Tomorrow" only for the day after.
    page = tv_view.board_html(late, as_of="", now=datetime.fromisoformat(f"{SAT} 16:00"))
    assert "Next: <b>Tomorrow, Sunday, December 13</b> · 1 lesson from 9:00 AM" in page
    early = tv_view.board_html(late, as_of="", now=datetime.fromisoformat("2026-12-11 16:00"))
    assert "Next: <b>Sunday, December 13</b>" in early and "Tomorrow" not in early
    # The every-program board, once the day's last lesson is over: the next day's lessons, labelled.
    evening = datetime.fromisoformat(f"{SAT} 19:30")
    ahead = tv.board_for(_day(), _crew(), evening)
    assert (ahead.ahead, ahead.day, [r.event_id for r in ahead.rows]) == (True, date(2026, 12, 13), ["sun"])
    page = tv_view.board_html(ahead, as_of="", now=evening, source="Schedule")
    assert "Tomorrow · Sunday, December 13" in page and "next lessons" in page
    assert "Today's 5 lessons are over · <b>1</b> lesson next" in page


def test_stale_only_with_real_data_past_the_limit():
    now = datetime.fromisoformat(f"{SAT} 12:00")
    assert tv.stale(f"{SAT}T07:00:00", now, "real") == 300
    assert tv.stale(f"{SAT}T11:30:00", now, "real") is None
    assert tv.stale(f"{SAT}T07:00:00", now, "sample") is None and tv.stale("", now, "real") is None


def test_no_demo_on_the_board():
    """Roundup is a real tool: with sample data the wall says so in plain words and keeps Utah's clock, with
    no clock of its own and nothing to offset it."""
    for at in ("08:30", "16:00"):  # lessons ahead, and the day done
        now = datetime.fromisoformat(f"{SAT} {at}")
        page = tv_view.board_html(tv.build(_day(), _crew(), DAY, now), as_of="Sat Dec 12, 7:00 AM", sample=True,
                                  now=now)
        assert "Sample data · invented names" in page, at
        assert "demo" not in page.lower() and "data-offset" not in page, at
    assert "demo" not in (tv_view.page_css(True) + tv_view.page_css(False)).lower()


def test_the_clock_follows_the_server():
    """The clock on the wall keeps the server's Utah time (data-now-ms), even when the screen's own clock is
    off, and catches up with it at every reload."""
    from zoneinfo import ZoneInfo
    now = datetime(2026, 12, 12, 8, 0)
    page = tv_view.board_html(tv.build(_day(), _crew(), DAY, now), as_of="", now=now)
    ms = int(datetime(2026, 12, 12, 8, 0, tzinfo=ZoneInfo("America/Denver")).timestamp() * 1000)
    assert f'data-now-ms="{ms}"' in page and '<time id="tv-clock">8:00 AM</time>' in page
    assert "root.dataset.nowMs" in tv_view._SCRIPT and "Date.now() + skew" in tv_view._SCRIPT


def test_with_no_time_given_the_board_reads_utahs_clock(monkeypatch):
    """Never the computer's own clock (a server elsewhere would put the wall in its own time zone)."""
    from roundup import data
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 12, 6, 5))
    page = tv_view.board_html(tv.Board(DAY, [], []), as_of="")
    assert '<time id="tv-clock">6:05 AM</time>' in page and "refreshed 6:05:00 AM" in page


def _lesson_in(days: int) -> dict:
    """A ski sheet lesson `days` after Saturday."""
    d = DAY + timedelta(days=days)
    return {**_ski("Ski lesson · J.K.", "09:00", "11:30", staff=["ana"], event_id=f"in-{days}"),
            "start": f"{d} 09:00", "end": f"{d} 11:30"}


def test_the_next_day_is_named_only_within_the_look_ahead(monkeypatch):
    """Once today's lessons are over the wall names what comes next, within C.TV_LOOK_AHEAD_DAYS: a lesson
    further out isn't "next" on a wall."""
    late = datetime.fromisoformat(f"{SAT} 16:00")
    far = tv.build(events(_lesson_in(9)), _crew(), DAY, late)
    assert far.next_day is None and far.next_first is None
    page = tv_view.board_html(far, as_of="", now=late)
    assert "No lessons on the ski sheet today." in page
    assert f"Nothing on the ski sheet in the next {C.TV_LOOK_AHEAD_DAYS} days." in page
    near = tv.build(events(_lesson_in(6)), _crew(), DAY, late)
    assert (near.next_day, near.next_count) == (date(2026, 12, 18), 1)
    assert "Next: <b>Friday, December 18</b> · 1 lesson from 9:00 AM" in tv_view.board_html(near, as_of="", now=late)
    # The every-program board looks just as far ahead.
    assert tv.board_for(events(_lesson_in(6)), _crew(), late).day == date(2026, 12, 18)
    nothing = tv.board_for(events(_lesson_in(9)), _crew(), late)
    assert nothing.rows == [] and not nothing.ahead
    assert (f"Nothing on the schedule in the next {C.TV_LOOK_AHEAD_DAYS} days."
            in tv_view.board_html(nothing, as_of="", now=late, source="Schedule"))
    # Both follow the setting.
    monkeypatch.setattr(C, "TV_LOOK_AHEAD_DAYS", 2)
    assert tv.build(events(_lesson_in(6)), _crew(), DAY, late).next_day is None
    assert tv.board_for(events(_lesson_in(6)), _crew(), late).rows == []
    assert tv.board_for(events(_lesson_in(2)), _crew(), late).day == date(2026, 12, 14)
    assert "in the next 2 days." in tv_view.board_html(far, as_of="", now=late)


def test_a_lesson_moves_through_later_next_now_and_done(monkeypatch):
    monkeypatch.setattr(C, "TV_NEXT_MINUTES", 75)
    one = events(_ski("Ski lesson · A.B.", "09:00", "10:00", staff=["ana"], event_id="one"))

    def wall(at: str) -> tuple[tv.Board, str]:
        now = datetime.fromisoformat(f"{SAT} {at}")
        board = tv.build(one, _crew(), DAY, now)
        return board, tv_view.board_html(board, as_of="", now=now)

    board, page = wall("07:30")
    assert [r.state for r in board.rows] == ["later"] and "Starting soon" not in page
    board, page = wall("08:00")  # within 75 minutes of the start
    assert [r.state for r in board.rows] == ["next"] and "Starting soon" in page
    board, page = wall("09:05")
    assert [r.state for r in board.rows] == ["now"] and "Under way" in page
    board, page = wall("10:00")
    assert board.rows == [] and board.done == 1 and "1 done" in page
    assert "That's all of today's lessons." in page


def _plain(**kw) -> tv.Row:
    t0 = pd.Timestamp(f"{SAT} 09:00")
    row = tv.Row("p", t0, t0 + pd.Timedelta(hours=1), "Ski lesson", "A.B.", ["Ana Avalanche"], 0,
                 C.SKI_DEFAULT_LOCATION, False, False)
    return replace(row, **kw)


def test_a_page_of_lessons_with_volunteers_and_horses_holds_fewer_rows():
    """Each page had TV_ROWS_PER_PAGE equal rows, so a lesson with volunteers, horses and what it's short under its
    instructor ran onto the lessons above and below it. A row now weighs 1, plus .5 for each line more; a page holds
    rows weighing at most TV_ROWS_PER_PAGE (still the cap), and each row is drawn as tall as its weight."""
    plain = _plain()
    busy = _plain(event_id="b", volunteers=2, horses=["Biscuit", "Clover"], short="Needs 1 more staff")
    named = _plain(event_id="n", lesson="Priority Booking Ski & Snowboard Single Lesson")
    crowd = _plain(event_id="c", instructors=["Ana Avalanche", "Ben Bluebird", "Flo Flurry"])
    assert tv.weight(plain) == 1 and tv.weight(named) == 1.5  # a long name takes a second line (and stops there)
    assert tv.weight(_plain(volunteers=1)) == 1.5 and tv.weight(crowd) == 1.5
    assert tv.weight(busy) == 2  # the line under the instructor is long enough to take two
    cap = C.TV_ROWS_PER_PAGE
    assert [len(p) for p in tv.pages([plain] * 20, cap)] == [cap, cap, 2]
    heavy = tv.pages([busy] * 20, cap)
    assert len(heavy[0]) < cap and all(sum(tv.weight(r) for r in p) <= cap for p in heavy)
    assert sum(len(p) for p in heavy) == 20
    mixed = tv.pages([plain, busy, named, plain] * 4, cap)
    assert all(sum(tv.weight(r) for r in p) <= cap for p in mixed)
    # Drawn: a page is a grid of half-rows (twice the cap) and each row spans twice its weight.
    page = tv_view.board_html(tv.Board(DAY, [plain, busy, named], []), as_of="", per_page=cap)
    assert f"--tv-units:{2 * cap}" in page
    spans = re.findall(r"role='row' style='grid-row:span (\d+)'", page)
    assert spans == ["2", "4", "3"]


def test_what_is_under_the_instructor_is_one_line():
    """Volunteers, horses and what it's still short were a line each; now one line, joined with " · ", with what
    it's short in its own color and mark."""
    busy = _plain(volunteers=2, horses=["Biscuit", "Clover"], short="Needs 1 more staff")
    page = tv_view.board_html(tv.Board(DAY, [busy], []), as_of="")
    [under] = re.findall(r"<small class='tv-under'>(.*?)</small>", page)
    assert under == ("+ 2 volunteers · Horses: Biscuit, Clover · <span class='tv-short'><span aria-hidden='true'>"
                     "! </span>Needs 1 more staff</span>")
    assert tv.extras(_plain(volunteers=1, horses=["Biscuit"])) == ["+ 1 volunteer", "Horse: Biscuit"]  # real plurals
    assert "tv-under" not in tv_view.board_html(tv.Board(DAY, [_plain()], []), as_of="")  # nothing under: no line


def test_no_row_or_shift_is_cut_short_on_the_wall():
    """The rows and the shifts band, as the styles say: a row never draws past its own box, a lesson's name may
    take two lines instead of ending in "…", and a shift line wraps instead of cutting its marks off."""
    css = tv_view.page_css(kiosk=True)

    def rule(selector: str) -> str:
        found = re.search(r"(?m)^" + re.escape(selector) + r" \{(.*?)\}", css, flags=re.S)
        assert found, selector
        return found.group(1)

    assert "overflow: hidden" in rule(".tv-row")
    assert "-webkit-line-clamp: 2" in rule(".tv-name") and "nowrap" not in rule(".tv-name")
    assert "grid-template-rows: repeat(var(--tv-units)" in rule(".tv-page")
    shift = rule(".tv-shifts li")
    assert "-webkit-line-clamp: 2" in shift and "nowrap" not in shift and "ellipsis" not in shift
    assert all("white-space: nowrap" in rule(s) for s in (".tv-want", ".tv-offered", ".tv-upd"))
    # Who it's for and where are smaller type, so a long place name wraps inside a plain row.
    assert "font-size: .8em" in rule(".tv-who, .tv-where")


def test_an_empty_board_on_a_phone_has_room_and_its_totals_at_the_bottom():
    """On a phone the board is as tall as what it holds, so "No lessons on the schedule today." sat right under the
    header and the line of totals part-way down an empty screen. Narrower than a TV, an empty board still fills
    the screen and its message has room around it; nothing holding text gets a fixed height."""
    for kiosk, top in ((True, "0px"), (False, "calc(var(--rb-bar, 68px) + 0.5rem)")):
        css = tv_view.page_css(kiosk=kiosk)
        phone = css.split("@container (max-width: 800px) {", 1)[1].split("\n}\n", 1)[0]
        assert re.search(r"\.tv:has\(> \.tv-empty\) \{ ?min-height: calc\(100vh - " + re.escape(top) + r"\); ?\}", phone)
        empty = re.search(r"\.tv-empty \{(.*?)\}", phone)
        assert empty and "padding: 3em 1em" in empty.group(1)
        assert not re.search(r"(?<![-\w])height:", empty.group(1))  # it grows with its words
    # The message is a child of the board itself (what :has(> .tv-empty) looks for): every box opened before it
    # inside the board is closed again.
    board = tv_view.board_html(tv.Board(DAY, [], []), as_of="", now=datetime.fromisoformat(f"{SAT} 08:00"))
    before = board.split('<div class="tv" ', 1)[1].split("<div class='tv-empty'>", 1)[0]
    assert before.count("<div") == before.count("</div>")


def test_the_tail_of_a_g_is_never_cut_off():
    """A cell, a lesson's name and a shift line cut off what runs past them, and their lines are set tighter than
    the letters are tall, so "Morgan" read "Morqan". Each now keeps room under its last line for the tails."""
    css = tv_view.page_css(kiosk=True)

    def rule(selector: str) -> str:
        found = re.search(r"(?m)^" + re.escape(selector) + r" \{(.*?)\}", css, flags=re.S)
        assert found, selector
        return found.group(1)

    assert "overflow: hidden" in rule(".tv-c") and "padding-bottom: .15em" in rule(".tv-row .tv-c")
    for selector in (".tv-name", ".tv-shifts li"):
        body = rule(selector)
        assert "overflow: hidden" in body and "padding-bottom: .15em" in body and "margin-bottom: -.15em" in body


def test_a_page_holds_one_fewer_lesson_for_each_band():
    """Under "No instructor" above the lessons and "Shifts to pick up" below them, a page of TV_ROWS_PER_PAGE
    plain rows left each lesson's two lines no air above or below. Each band (out of date, no instructor, shifts
    to pick up) now takes one lesson off a page."""
    now = datetime.fromisoformat(f"{SAT} 08:00")
    rows = [_plain(event_id=f"r{i}") for i in range(20)]
    missing = [_plain(event_id="x", instructors=[], needs=True)]
    shift = tv.Shift("s1", pd.Timestamp(f"{SAT} 13:00"), pd.Timestamp(f"{SAT} 14:00"), "Ski lesson",
                     [("instructor", "Needs an instructor")])
    cap = C.TV_ROWS_PER_PAGE

    def first_page(**kw) -> tuple[int, str]:
        html = tv_view.board_html(tv.Board(DAY, rows, kw.pop("needs", [])), as_of="", now=now, **kw)
        page = html.split("<section class='tv-page'")[1]
        return len(re.findall(r"role='row' style=", page)), html

    n, html = first_page()
    assert n == cap and f"--tv-units:{2 * cap}" in html
    n, html = first_page(shifts=[shift])
    assert "tv-shifts" in html and n == cap - 1 and f"--tv-units:{2 * (cap - 1)}" in html
    n, html = first_page(shifts=[shift], needs=missing)
    assert "tv-needs" in html and n == cap - 2 and f"--tv-units:{2 * (cap - 2)}" in html
    n, html = first_page(shifts=[shift], needs=missing, stale_minutes=200)
    assert "tv-stale" in html and n == cap - 3
    n, _ = first_page(shifts=[shift], needs=missing, per_page=4)
    assert n == 4  # a page size asked for is kept
    # The line under the header for a lesson that just left the board takes a lesson's room too.
    left = tv.Gone("cancelled", "Ski lesson", "A.B.", pd.Timestamp(f"{SAT} 10:00"), now, row=True)
    n, html = first_page(changes=tv.Changes(gone=[left]))
    assert "tv-gone" in html and n == cap - 1


def test_just_filled_says_how_many_more_are_still_needed_at_that_time():
    """Two ski lessons at 9:00 AM on the band, one filled: "Just filled: Ski lesson, …" over "✕ Needs an instructor
    … Ski lesson" read as one booking filled and still needed (cp3a #17). The line says how many more at that time
    are still needed, never who took it or whom either is for; with none left, it says nothing more."""
    start = pd.Timestamp(f"{SAT} 09:00")
    now = pd.Timestamp(f"{SAT} 07:00").to_pydatetime()
    gone = tv.Gone("filled", "Ski lesson", "", start, now)
    twin = tv.Shift("s2", start, start + pd.Timedelta(hours=2), "Ski lesson", [("instructor", "Needs an instructor")])
    other = tv.Shift("s3", start, start + pd.Timedelta(hours=2), "Barn chores", [("staff", "Needs 1 staff")])
    said = tv_view._gone_shift(gone, now, [twin, other]).replace(tv_view.ui.NBSP, " ")
    assert "Just filled: Ski lesson, Today 9:00 AM · 1 more still needed</p>" in said, said
    assert "more still needed" not in tv_view._gone_shift(gone, now, [other]).replace(tv_view.ui.NBSP, " ")
    assert "more still needed" not in tv_view._gone_shift(gone, now).replace(tv_view.ui.NBSP, " ")


def test_offsite_says_so_once_and_a_light_row_keeps_its_line():
    """A booking whose place is only "Offsite" read "OFFSITE Offsite"; the program over a lesson with no
    instructor was pale grey on the row's pale red; and two white "Starting soon" rows ran together, their line
    white on white."""
    page = tv_view.board_html(tv.Board(DAY, [_plain(where="Offsite", offsite=True),
                                             _plain(event_id="q", where="Juniper Hollow", offsite=True)], []), as_of="")
    wheres = re.findall(r"<div class='tv-c tv-where' role='cell'>(.*?)</div>", page)
    assert wheres == ["<span class='tv-offsite'>Offsite</span>", "<span class='tv-offsite'>Offsite</span> Juniper Hollow"]
    css = tv_view.page_css(kiosk=True)
    assert re.search(r"\.tv-row\.needs \.tv-prog \{\{? ?color: #5C1F1A", css)
    assert re.search(r"\.tv-row\.is-next, \.tv-row\.needs \{\{? ?border-bottom-color: rgba\(0,33,58,\.2\)", css)


def test_who_and_where_get_the_room_they_need():
    """Where (in smaller type) may take two lines in a plain row ("McGrath Mountain Center" on a narrow board);
    a longer one, or a long "who", makes its row taller instead of being cut off at the row's edge."""
    assert tv.weight(_plain(where="McGrath Mountain Center")) == 1
    assert tv.weight(_plain(where="Somewhere far away", offsite=True)) == 1
    far = "A partner's lodge up the canyon, past the reservoir and the old mill"
    assert tv.weight(_plain(where=far, offsite=True)) > 1
    assert tv.weight(_plain(who="Staff training")) == 1
    assert tv.weight(_plain(who="Two families and their guests from out of town")) > 1


# ---------------------------------------------------------------------------
# Shifts to pick up (the band along the bottom)
# ---------------------------------------------------------------------------
NEXT_MON = "2026-12-14"


def _week():
    return events(
        _ski("Snowboard lesson · C.D.", "13:00", "15:30", staff=[], notes="NOT STAFFED: needs an instructor",
             event_id="pm"),
        _ski("Ski lesson · A.B.", "09:00", "11:30", staff=[], notes="NOT STAFFED", event_id="early"),
        ev("AR - Rocky Ridge Rotary", start=f"{NEXT_MON} 10:00", end=f"{NEXT_MON} 12:00", staff=["ana"],
           booked=12, notes="Volunteers: 2 needed", event_id="grp"),
        ev("Therapeutic riding", start=f"{NEXT_MON} 13:00", end=f"{NEXT_MON} 14:00", event_type="session",
           department="Equestrian", staff=["ben"], notes="Interns/Volunteer: 1 more needed", event_id="eq"),
        ev("Barn chores", start=f"{NEXT_MON} 07:00", end=f"{NEXT_MON} 09:00", source="roundup", event_type="duty",
           program="Barn chores", department="Equestrian", notes="NOT STAFFED", event_id="duty-1"),
        ev("AR - Cancelled Club", start=f"{NEXT_MON} 09:00", end=f"{NEXT_MON} 10:00", status="cancelled",
           notes="NOT STAFFED", event_id="gone"),
        ev("AR - Far Away Group", start="2026-12-22 09:00", end="2026-12-22 10:00", notes="NOT STAFFED",
           event_id="far"),
        ev("All-staff meeting", start=f"{NEXT_MON} 08:00", end=f"{NEXT_MON} 09:00", event_type="meeting",
           notes="NOT STAFFED", event_id="mtg"),
        ev("AR - Fully Staffed Club", start=f"{NEXT_MON} 14:00", end=f"{NEXT_MON} 15:00", staff=["ana"],
           event_id="ok"),
    )


def test_shifts_to_pick_up_are_what_still_needs_someone_soonest_first():
    now = datetime.fromisoformat(f"{SAT} 10:00")
    shifts = tv.open_shifts(_week(), now)
    # Not one under way, cancelled, past the week ahead, a meeting, or one with everything it needs
    assert [s.event_id for s in shifts] == ["pm", "duty-1", "grp", "eq"]
    pm, duty, grp, eq = shifts
    assert (pm.what, pm.needs, pm.urgent) == ("Snowboard lesson", [("instructor", "Needs an instructor")], True)
    assert (duty.what, duty.needs, duty.urgent) == ("Barn chores", [("staff", "Needs staff")], True)
    assert (grp.what, grp.needs, grp.urgent) == ("Archery · group", [("volunteers", "Needs 2 volunteers")], False)
    assert eq.needs == [("volunteers", "Needs 1 volunteer")]
    # The red band already names the board's lessons with no instructor; a board for some programs keeps to them
    assert [s.event_id for s in tv.open_shifts(_week(), now, skip={"pm"})] == ["duty-1", "grp", "eq"]
    assert [s.event_id for s in tv.open_shifts(_week(), now, departments=["Equestrian"])] == ["duty-1", "eq"]
    assert [s.event_id for s in tv.open_shifts(_week(), now, days=1)] == ["pm"]
    assert tv.need_words("staff", 2) == "Needs 2 staff" and tv.need_words("instructor", 1) == "Needs an instructor"


def test_the_board_lists_shifts_to_pick_up_without_names():
    now = datetime.fromisoformat(f"{SAT} 10:00")
    board = tv.build(_day(), _crew(), DAY, now)
    page = tv_view.board_html(board, as_of="", now=now, shifts=tv.open_shifts(_week(), now))
    band = re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)
    for words in ("Shifts to pick up", "Today 1:00 PM", "Mon Dec 14 7:00 AM", "Barn chores", "Archery · group",
                  "Needs an instructor", "Needs 2 volunteers", "Needs 1 volunteer",
                  "Can you help? Ask the volunteer team or a program manager."):
        assert words in band, words
    assert "Home page" not in band  # nothing here was offered in Roundup, so nobody can pick it up there
    # What it is and what it needs: never who it's for, a note, or a volunteer's name
    for words in ("Rocky Ridge", "Rotary", "C.D.", "NOT STAFFED", "Volunteers:", "Ana", "Ben"):
        assert words not in band, words
    assert "<a " not in band and "<button" not in band  # nothing to click on a wall
    assert "tv-shifts" not in tv_view.board_html(board, as_of="", now=now)  # nothing open: no band
    many = tv.open_shifts(_week(), now) * 2
    page = tv_view.board_html(board, as_of="", now=now, shifts=many)
    assert f"8 shifts in the next {C.TV_SHIFT_DAYS} days · {C.TV_SHIFTS_SHOWN} soonest shown" in page
    band = re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)
    assert band.count("<li>") == C.TV_SHIFTS_SHOWN
    assert "Offered on Home" not in band  # nothing offered in Roundup yet


def test_a_shift_leads_with_what_it_needs_so_the_mark_is_never_cut_off():
    """The band cut each line at its end with "…", and the end was the "✕ Needs an instructor" mark. Each shift
    now leads with its marks, then when and what it is, and takes a second line when it's long."""
    now = datetime.fromisoformat(f"{SAT} 10:00")
    shifts = tv.open_shifts(_week(), now)
    shifts[0] = replace(shifts[0], offered=True)
    page = tv_view.board_html(tv.Board(DAY, [], []), as_of="", now=now, shifts=shifts,
                              changes=tv.Changes(shifts={shifts[0].event_id: now}))
    items = re.findall(r"<li[^>]*>(.*?)</li>", re.search(r"<section class='tv-shifts'.*?</section>", page,
                                                          flags=re.S).group(0))
    assert len(items) == len(shifts[:C.TV_SHIFTS_SHOWN])
    for s, item in zip(shifts, items):
        marks, _, rest = item.partition(" <b>")
        assert marks.startswith("<span class='tv-want") and rest.startswith(tv_view._when(s.start, now)), item
        assert all(words in marks for _, words in s.needs) and s.what in rest
    first = items[0].partition(" <b>")[0]
    assert "Offered on Home" in first and "Just updated" in first


def test_offered_shifts_say_so_never_to_whom_and_leave_the_band_once_taken():
    """What is offered in Roundup (roundup/offers.py: a program manager's shift, a volunteer spot the volunteer team
    sends out) shows on the wall as "Offered on Home"; once someone picks it up it's filled, so the next reload
    (every C.TV_REFRESH_SECONDS) drops it."""
    from roundup import offers, planning
    from roundup.store import Store
    now = datetime.fromisoformat(f"{SAT} 10:00")
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    db.offer_shift("Program manager", "duty-1", "staff", ["flo"])
    db.offer_shift("Volunteer team", "grp", "volunteers", ["vic"])

    def wall():
        # What views/tv.py _live_board reads: the published plans and the offers still open.
        plans = planning.Plans.from_store(db).published_only()
        shifts = tv.open_shifts(planning.merge(_week(), plans, _crew()), now, offered=offers.open_event_ids(plans))
        page = tv_view.board_html(tv.build(_day(), _crew(), DAY, now), as_of="", now=now, shifts=shifts)
        return shifts, re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)

    shifts, band = wall()
    assert [(s.event_id, s.offered) for s in shifts] == [("pm", False), ("duty-1", True), ("grp", True),
                                                         ("eq", False)]
    assert band.count("<span class='tv-offered'>Offered on Home</span>") == 2
    for words in ("Flo", "Flurry", "Vic"):  # never who was asked
        assert words not in band, words
    # Flo picks up the barn chores on Home: filled, so they leave the band; Vic hasn't answered yet.
    assert db.take_offer("Staff member", "flo", int(db.rows("shift_offers", staff_id="flo").iloc[0]["id"])) == "ok"
    shifts, band = wall()
    assert [(s.event_id, s.offered) for s in shifts] == [("pm", False), ("grp", True), ("eq", False)]
    assert band.count("<span class='tv-offered'>Offered on Home</span>") == 1
    assert "Barn chores" not in band and "Flo" not in band
    # Vic says not now: still open to anyone walking past, but no longer offered in Roundup.
    db.pass_offer("Volunteer", "vic", int(db.rows("shift_offers", staff_id="vic").iloc[0]["id"]))
    shifts, band = wall()
    assert [(s.event_id, s.offered) for s in shifts] == [("pm", False), ("grp", False), ("eq", False)]
    assert "Offered on Home" not in band


# ---------------------------------------------------------------------------
# The wall agrees with Roundup: each booking once, horses only, readiness's words, where to pick a shift up
# ---------------------------------------------------------------------------
FRI = "2026-12-11"


def _twinned(**sf):
    """A Saturday with two bookings seen twice (an archery session in Outlook and in Salesforce, a ski lesson
    on the sheet and in Salesforce), an offering with no twin, and an offering nobody booked. `sf`: more
    about the archery session's Salesforce offering."""
    return events(
        ev("AR - Winter Session 1", start=f"{SAT} 15:45", end=f"{SAT} 17:00", event_type="session", staff=["ana"],
           notes="Volunteers: 2 needed", event_id="ar"),
        ev("Archery - Winter Session 1", start=f"{SAT} 15:45", end=f"{SAT} 17:00", source="portal",
           event_type="offering", code="AR", department="Adventure", booked=6, capacity=8, calendar="Salesforce",
           event_id="ar-sf", **sf),
        _ski("Ski lesson · A.B.", "09:00", "11:30", staff=["ben"], event_id="ski"),
        ev("Ski & Snowboard Single Lesson", start=f"{SAT} 09:00", end=f"{SAT} 11:30", source="portal",
           event_type="offering", department="Ski & Snowboard", code="SKI", booked=1, capacity=3,
           calendar="Salesforce", event_id="ski-sf"),
        ev("Cycling - Open Ride", start=f"{SAT} 13:00", end=f"{SAT} 14:00", source="portal", event_type="offering",
           code="CY", booked=4, capacity=6, calendar="Salesforce", event_id="cy-sf"),
        ev("Pickleball - Drop In", start=f"{SAT} 10:00", end=f"{SAT} 11:00", source="portal", event_type="offering",
           code="PB", booked=0, capacity=8, calendar="Salesforce", event_id="pb-sf"),
    )


def test_a_booking_and_its_salesforce_twin_are_one_row_on_the_board_and_in_the_band():
    now = datetime.fromisoformat(f"{SAT} 08:00")
    board = tv.board_for(_twinned(), _crew(), now)
    # The Outlook and sheet rows stay (they say who teaches); an offering with no twin stays too; one nobody
    # booked isn't happening.
    assert [r.event_id for r in board.rows] == ["ski", "cy-sf", "ar"]
    ar = board.rows[-1]
    assert (ar.lesson, ar.instructors) == ("Archery · Winter Session 1", ["Ana Avalanche"])
    # Folded before the programs are picked, as Open needs does: Salesforce files the session under Adventure,
    # but it is the Recreation session Outlook has, so it shows on Recreation's board and never alone elsewhere.
    assert [r.event_id for r in tv.board_for(_twinned(), _crew(), now, ["Recreation"]).rows] == ["cy-sf", "ar"]
    assert tv.board_for(_twinned(), _crew(), now, ["Adventure"]).rows == []
    assert [r.event_id for r in tv.board_for(_twinned(), _crew(), now, ["Ski & Snowboard"]).rows] == ["ski"]
    # The band, the evening before: the session once, with what it needs.
    shifts = tv.open_shifts(_twinned(), datetime.fromisoformat(f"{FRI} 18:00"))
    assert [(s.event_id, s.needs) for s in shifts] == [("ar", [("volunteers", "Needs 2 volunteers")])]


def test_a_folded_booking_keeps_its_salesforce_head_count():
    """twins.fold carries an offering's sign-ups onto the row it keeps ('6 of 8'): the wall counts them."""
    group = {"title": "AR - Pine Club", "event_type": "day group", "program_code": "AR", "source": "outlook",
             "booked": float("nan"), "booked_of": "6 of 8"}
    assert tv.label(group) == ("Archery · group", "6 people")
    assert tv.label({**group, "booked_of": None}) == ("Archery · group", "Group")
    assert tv.label({**group, "booked": 1})[1] == "1 person"  # the booking's own count comes first
    # On the wall: Salesforce's six signed up, on the row Outlook has.
    board = tv.board_for(_twinned(), _crew(), datetime.fromisoformat(f"{SAT} 08:00"))
    assert {r.event_id: r.who for r in board.rows}["ar"] == "6 people"


def test_a_salesforce_staff_gap_on_a_folded_booking_reaches_the_wall():
    """Salesforce expects two staff on a session Outlook has one instructor on. The row that stays says so,
    short (orange) rather than "No instructor", on the every-program wall and on its own program's wall; so
    does the band the evening before, where an offer made on the hidden Salesforce row shows as offered."""
    day = _twinned(staff_expected=2, staff_assigned=0)
    friday = datetime.fromisoformat(f"{FRI} 18:00")
    for programs in (None, ["Recreation"]):
        rows = {r.event_id: r for r in tv.board_for(day, _crew(), datetime.fromisoformat(f"{SAT} 08:00"),
                                                     programs).rows}
        assert (rows["ar"].short, rows["ar"].needs) == ("Needs 1 more staff", False), programs
        shifts = tv.open_shifts(day, friday, departments=programs, offered={"ar-sf"})
        assert [(s.event_id, s.needs, s.offered, s.urgent) for s in shifts] == [
            ("ar", [("staff", "Needs 1 more staff"), ("volunteers", "Needs 2 volunteers")], True, False)], programs
        page = tv_view.board_html(tv.Board(DAY, [], []), as_of="", now=friday, shifts=shifts)
        assert "Offered on Home" in page
    # With nobody teaching it, the gap is the whole of it, and nobody is on it: red.
    lone = day[day["event_id"] != "ar"]
    assert [r.event_id for r in tv.board_for(lone, _crew(), datetime.fromisoformat(f"{SAT} 08:00")).rows
            if r.needs] == ["ar-sf"]
    [shift] = [s for s in tv.open_shifts(lone, friday) if s.event_id == "ar-sf"]
    assert shift.needs == [("staff", "Needs 2 staff")] and shift.urgent


def _sample_wall(snap, now: datetime) -> tuple[tv.Board, list[tv.Shift]]:
    """What the lobby board (?board=tv) shows at `now`: its rows, and the band under them."""
    board = tv.board_for(snap.events, snap.staff, now, horses=tv.horse_names(snap.resources))
    vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"])
    return board, tv.open_shifts(snap.events, now, skip={r.event_id for r in board.rows}, volunteer_ids=vols)


# A week of the sample schedule, each morning and afternoon (a set clock, never the real time of day).
SAMPLE_TIMES = [datetime.combine(C.SAMPLE_ANCHOR_DATE + timedelta(days=d), time(h)) for d in range(7) for h in (8, 13)]


def test_the_band_lists_the_bookings_open_needs_lists(sample_snapshot):
    """On the sample data the band asks for what Open needs lists over the same days (views/needs.py: each
    booking once with ctx.fold_ski, then needs.open_needs), the same booking with the same needs, less what
    the band leaves to others: the board's own rows (each says what it needs), bookings under way, offerings
    nobody booked, horses, and kinds of event the wall doesn't show."""
    from roundup import needs, ui
    snap = sample_snapshot
    ctx = ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                     view=ui.View(role="Program manager"), default_day=C.SAMPLE_ANCHOR_DATE)
    by_id = snap.events.set_index("event_id")
    asked = 0
    for now in SAMPLE_TIMES:
        board, band = _sample_wall(snap, now)
        rows = {r.event_id: r for r in board.rows}
        first, last = now.date(), now.date() + timedelta(days=C.TV_SHIFT_DAYS - 1)
        listed = needs.open_needs(ctx.fold_ski(ui.in_range(snap.events, first, last)), first, last)
        want = {}
        for eid, grp in listed[listed["kind"].isin(tv.SHIFT_KINDS)].groupby("event_id", sort=False):
            e = by_id.loc[eid]
            if eid in rows:
                assert rows[eid].needs or rows[eid].short, eid
            elif (e["event_type"] in tv.SHIFT_TYPES and not e["all_day"] and e["start"] > pd.Timestamp(now)
                  and (e["source"] != "portal" or e["booked"] > 0)):
                want[eid] = list(zip(grp["kind"], grp["count"]))
        assert {s.event_id for s in band} == set(want), now
        for s in band:
            assert s.needs == [(k, tv.need_words(k, int(n), s.has_instructor)) for k, n in want[s.event_id]]
        asked += len(band)
    assert asked  # the sample week has shifts to pick up


def test_no_booking_is_on_the_wall_twice(sample_snapshot):
    """On the sample data each booking is on the wall once: no Salesforce offering whose Outlook or sheet
    twin says who teaches it (twins.pairs), and no Salesforce copy of a ski sheet lesson
    (skisync.duplicate_ids). An offering of another program at the same time, such as a ski club beside the
    ski lessons (one code for the whole department), is no one's twin and stays."""
    snap = sample_snapshot
    hidden = twins.hidden(snap.events)
    assert skisync.duplicate_ids(snap.events) <= hidden
    for now in SAMPLE_TIMES:
        board, band = _sample_wall(snap, now)
        ids = [r.event_id for r in board.rows] + [s.event_id for s in band]
        assert len(ids) == len(set(ids)) and not set(ids) & hidden, now
        assert twins.pairs(snap.events[snap.events["event_id"].isin(ids)]) == {}, now


def test_only_horses_on_the_roster_are_named_as_horses():
    now = datetime.fromisoformat(f"{SAT} 08:00")
    day = events(
        ev("Private lesson · A.B.", start=f"{SAT} 15:00", end=f"{SAT} 16:00", source="equestrian_schedule",
           event_type="individual lesson", department="Equestrian", staff=["ben"], booked=1,
           equipment=["Biscuit", "Mounting ramp"], event_id="one"),
        ev("Group lesson · 2 riders", start=f"{SAT} 16:00", end=f"{SAT} 17:00", source="equestrian_schedule",
           event_type="session", department="Equestrian", staff=["ben"], booked=2,
           equipment=["Pepper", "HORSE-03"], event_id="two"),
        ev("CY - Pine Valley School", start=f"{SAT} 10:00", end=f"{SAT} 12:00", staff=["ana"],
           equipment=["BIKE-ADAPT"], event_id="bikes"),
    )
    roster = tv.horse_names(resources_df(("Biscuit", "Biscuit", "horse"), ("Pepper", "Pepper", "horse"),
                                         ("HORSE-03", "Horse 3", "horse"),
                                         ("BIKE-ADAPT", "Adaptive bike fleet", "bike fleet")))
    board = tv.board_for(day, _crew(), now, horses=roster)
    rows = {r.event_id: r for r in board.rows}
    assert (rows["one"].horses, rows["two"].horses, rows["bikes"].horses) == (["Biscuit"], ["Pepper", "Horse 3"], [])
    page = tv_view.board_html(board, as_of="", now=now)
    assert "Horse: Biscuit" in page and "Horses: Pepper, Horse 3" in page  # real plurals
    for words in ("Mounting ramp", "BIKE", "bike fleet", "HORSE-03", "Pine Valley"):
        assert words not in page, words
    # Without the roster nothing on a lesson is called a horse.
    assert all(not r.horses for r in tv.board_for(day, _crew(), now).rows)


def test_the_wall_says_what_a_booking_needs_in_readinesss_words():
    vols = {"vic"}
    day = events(
        ev("Private lesson · C.D.", start=f"{SAT} 15:00", end=f"{SAT} 16:00", source="equestrian_schedule",
           event_type="individual lesson", department="Equestrian", staff=["ben"], booked=1, equipment=["Biscuit"],
           notes="Volunteers: 2 needed", event_id="vols"),
        ev("Group lesson · 3 riders", start=f"{SAT} 16:00", end=f"{SAT} 17:00", source="equestrian_schedule",
           event_type="session", department="Equestrian", staff=["ben"], booked=3, equipment=["Biscuit"],
           event_id="horses"),
        # In the red "Not Staffed" category: one with an instructor on it, one with only a volunteer.
        ev("AR - Maple Club", start=f"{SAT} 10:00", end=f"{SAT} 12:00", staff=["ana", "vic"], notes="NOT STAFFED",
           event_id="short"),
        ev("AR - Birch Club", start=f"{SAT} 13:00", end=f"{SAT} 14:00", staff=["vic"], notes="NOT STAFFED",
           event_id="nobody"),
    )
    by_id = {e["event_id"]: e for e in day.to_dict("records")}
    rows = {r.event_id: r for r in tv.board_for(day, _crew(), datetime.fromisoformat(f"{SAT} 08:00"),
                                                horses={"Biscuit": "Biscuit"}).rows}
    for eid, r in rows.items():  # each lesson's row says what readiness says, every page alike
        status = readiness.status_of(by_id[eid], vols)
        assert (r.short, r.needs) == (status.label if status.key == NEEDS else "", status.key == NO_INSTRUCTOR), eid
    assert rows["horses"].short == "Needs 2 horses" and rows["nobody"].needs and rows["short"].volunteers == 1
    # The band, the evening before: readiness's words, and its red or orange with the mark that says which.
    band = {s.event_id: s for s in tv.open_shifts(day, datetime.fromisoformat(f"{FRI} 18:00"), volunteer_ids=vols)}
    assert band["short"].needs == [("staff", readiness.status_of(by_id["short"], vols).label)]
    assert band["short"].needs == [("staff", "Needs 1 more staff")] and not band["short"].urgent
    assert band["nobody"].needs == [("staff", "Needs staff")] and band["nobody"].urgent
    assert band["vols"].needs == [("volunteers", "Needs 2 volunteers")] and "horses" not in band
    # The band says a need in the words the lesson's own row says it in (readiness), never a second wording.
    assert band["vols"].needs[0][1] == readiness.status_of(by_id["vols"], vols).label
    page = tv_view.board_html(tv.Board(DAY, [], []), as_of="", now=datetime.fromisoformat(f"{FRI} 18:00"),
                              shifts=list(band.values()))
    assert "<span class='tv-want'><span aria-hidden='true'>! </span>Needs 1 more staff</span>" in page
    assert "<span class='tv-want is-red'><span aria-hidden='true'>✕ </span>Needs staff</span>" in page
    assert [tv.need_words("volunteers", n) for n in (1, 3)] == ["Needs 1 volunteer", "Needs 3 volunteers"]
    assert [tv.need_words("horse", n) for n in (1, 2)] == ["Needs 1 horse", "Needs 2 horses"]


def test_the_band_says_how_to_pick_a_shift_up_and_where():
    """An offered shift is picked up on Roundup's Home, at its short address (to read and type into a phone:
    nothing to click). With no offered shift in the band, it gives neither."""
    from dataclasses import replace
    assert tv_view.home_address("roundup.example.org") == "roundup.example.org/home"
    assert tv_view.home_address("Roundup.Example.org:8443") == "roundup.example.org:8443/home"
    assert tv_view.home_address("roundup.example.org", "/nac/roundup/") == "roundup.example.org/nac/roundup/home"
    for here in ("localhost:8501", "127.0.0.1:8501", "[::1]:8501", "wall.localhost", ""):
        assert tv_view.home_address(here) == "", here  # this computer's own address: no phone could open it
    assert tv_view.home_address("localhost:8501", setting="https://go.example.org/roundup/") == "go.example.org/roundup"
    now = datetime.fromisoformat(f"{SAT} 10:00")
    board, shifts = tv.build(_day(), _crew(), DAY, now), tv.open_shifts(_week(), now)
    offered = [replace(s, offered=s.event_id == "grp") for s in shifts]
    page = tv_view.board_html(board, as_of="", now=now, shifts=offered, home="roundup.example.org/home")
    band = re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)
    assert "<p class='tv-how'>Offered on Home: if you were asked, pick it up on your Roundup Home page.</p>" in band
    assert "<p class='tv-addr'>roundup.example.org/home</p>" in band
    assert "<a " not in band and "<button" not in band
    assert "tv-addr" not in tv_view.board_html(board, as_of="", now=now, shifts=offered)  # no address: no line
    # Nothing offered: nobody can pick a shift up in Roundup, so the band sends nobody to Home.
    plain = tv_view.board_html(board, as_of="", now=now, shifts=shifts, home="roundup.example.org/home")
    assert "Home page" not in plain and "tv-addr" not in plain


def test_the_band_says_whom_to_ask():
    """Only the people a program manager asked can pick an offered shift up in Roundup (roundup/offers.py).
    Anyone else walking past is told whom to ask: the volunteer team for volunteer spots, a program manager
    for an instructor or staff."""
    from dataclasses import replace
    pm, duty, grp, eq = tv.open_shifts(_week(), datetime.fromisoformat(f"{SAT} 10:00"))
    assert tv_view.how_to_help([grp, eq]) == ["Can you help? Ask the volunteer team."]
    assert tv_view.how_to_help([pm]) == tv_view.how_to_help([duty]) == ["Can you help? Ask a program manager."]
    assert tv_view.how_to_help([eq, pm, duty]) == ["Can you help? Ask the volunteer team or a program manager."]
    assert tv_view.how_to_help([pm, replace(grp, offered=True)]) == [
        "Can you help? Ask the volunteer team or a program manager.",
        "Offered on Home: if you were asked, pick it up on your Roundup Home page."]
    assert tv_view.how_to_help([]) == []
    # Only what the band shows counts: an offer past the soonest few isn't explained beside the others.
    shown = C.TV_SHIFTS_SHOWN
    many = ([pm, duty, grp, eq] * shown)[:shown] + [replace(eq, offered=True)]
    page = tv_view.board_html(tv.Board(DAY, [], []), as_of="", now=datetime.fromisoformat(f"{SAT} 10:00"),
                              shifts=many, home="roundup.example.org/home")
    assert "Offered on Home" not in page and "tv-addr" not in page


def test_a_copy_with_real_data_and_no_sign_in_never_shows_its_own_address():
    """Anyone typing a real-data copy's address would get Roundup with no login: the band gives the address
    the board is open at only with invented data or with sign-in on, else only ROUNDUP_TV_HOME_ADDRESS."""
    assert tv_view.shows_own_address("sample", sign_in="off")
    assert tv_view.shows_own_address("real", sign_in="azure")
    assert not tv_view.shows_own_address("real", sign_in="off")
    # Other addresses of this computer, or of the local link: no phone walking past could open them.
    for here in ("127.0.0.2:8501", "[fe80::1]:8501", "0.0.0.0:8501", "[::]:8501"):
        assert tv_view.home_address(here) == "", here
    assert tv_view.home_address("", setting="HTTPS://go.example.org/roundup/") == "go.example.org/roundup"


# ---------------------------------------------------------------------------
# Volunteer and CE sheets: counts in, names out
# ---------------------------------------------------------------------------
def test_volunteer_sheet_with_counts():
    raw = pd.DataFrame({"Date": ["2026-12-12", "2026-12-12"], "Area": ["FOH", "back"], "Shift": ["pm", ""],
                        "Position": ["Lift assist", "Equipment tuning"], "Spots": ["3", "2"], "Filled": ["1", "2"],
                        "Volunteer": ["Erin Example", "Sam Sample"]})
    out = ski_extra.clean_volunteers(raw)
    assert list(out.columns) == ski_extra.VOLUNTEER_COLUMNS
    assert out.to_dict("records")[1] == {"date": DAY, "area": "front of house", "shift": "PM", "role": "Lift assist",
                                         "needed": 3, "filled": 1}
    assert out.iloc[0]["area"] == "back of house" and out.iloc[0]["shift"] == "Day"
    assert "Erin" not in out.to_csv()


def test_volunteer_sheet_with_one_name_per_row_is_counted():
    raw = pd.DataFrame({"date": ["2026-12-12"] * 3, "area": ["front of house"] * 3, "shift": ["AM"] * 3,
                        "role": ["Check-in desk"] * 3, "volunteer name": ["Erin Example", "", "Sam Sample"]})
    out = ski_extra.clean_volunteers(raw)
    assert out[["needed", "filled"]].values.tolist() == [[3, 2]]
    assert "Erin" not in out.to_csv() and "Sam" not in out.to_csv()


def test_ce_sheet_counts_sign_ups():
    raw = pd.DataFrame({"Date": ["2026-12-15"] * 3, "Start time": ["17:30"] * 3, "End time": ["19:30"] * 3,
                        "Training": ["Teaching Progressions"] * 3, "Max": ["10"] * 3,
                        "Name": ["Erin Example", "Sam Sample", ""]})
    out = ski_extra.clean_ce(raw)
    assert out.to_dict("records") == [{"date": date(2026, 12, 15), "start": "17:30", "end": "19:30",
                                       "title": "Teaching Progressions", "capacity": 10, "signed_up": 2}]
    assert "Erin" not in out.to_csv()


def test_missing_exports_load_as_none(tmp_path):
    assert ski_extra.load_volunteers(tmp_path) is None and ski_extra.load_ce(tmp_path) is None


# ---------------------------------------------------------------------------
# The season and the volunteer sums
# ---------------------------------------------------------------------------
def _vols():
    return pd.DataFrame([
        {"date": DAY, "area": "front of house", "shift": "PM", "role": "Lift assist", "needed": 3, "filled": 1},
        {"date": DAY, "area": "front of house", "shift": "AM", "role": "Lift assist", "needed": 2, "filled": 3},
        {"date": date(2026, 12, 14), "area": "back of house", "shift": "Day", "role": "Tuning", "needed": 2,
         "filled": 2},
    ])


def test_volunteer_sums():
    v = _vols()
    assert skiseason.totals(v, date(2026, 12, 7), DAY) == {"front of house": (3, 5), "back of house": (0, 0)}
    s = skiseason.short(v, date(2026, 12, 7), date(2026, 12, 20))
    assert s[["role", "shift", "short"]].values.tolist() == [["Lift assist", "PM", 2]]
    grid = skiseason.week_grid(v, [date(2026, 12, 7 + i) for i in range(7)], "front of house")
    assert [g[0] for g in grid] == ["Lift assist · AM", "Lift assist · PM"] and grid[1][1][DAY] == (1, 3)
    month = skiseason.by_month(v, "back of house")
    assert month[["needed", "filled", "short"]].values.tolist() == [[2, 2, 0]]


def test_season_weeks():
    sync = pd.DataFrame([
        {"date": DAY, "half": "AM", "on_sheet": True, "lessons": 3, "people": 3, "open": 1, "booked": 5,
         "spots_left": 2, "gap": 2},
        {"date": date(2027, 1, 5), "half": "PM", "on_sheet": False, "lessons": 0, "people": 0, "open": 0,
         "booked": 4, "spots_left": 1, "gap": None},
    ])
    ce = pd.DataFrame({"date": [date(2026, 12, 10)], "title": ["CE"]})
    weeks = skiseason.season_weeks(sync, _vols(), ce, (date(2026, 12, 1), date(2027, 1, 10)))
    assert weeks["week"].iloc[0] == date(2026, 11, 30) and len(weeks) == 6
    wk = weeks.set_index("week")
    assert wk.loc[date(2026, 12, 7), ["booked", "people", "open", "gap", "sheet_days", "ce"]].tolist() == [5, 3, 1, 2, 1, 1]
    assert wk.loc[date(2026, 12, 7), ["vol_needed", "vol_filled"]].tolist() == [5, 3]  # 3 filled counts as 2
    assert wk.loc[date(2027, 1, 4), ["booked", "people", "sheet_days"]].tolist() == [4, 0, 0]


def test_ce_split():
    ce = pd.DataFrame({"date": [date(2026, 12, 1), date(2026, 12, 20)], "start": ["", ""], "end": ["", ""],
                       "title": ["Held", "Coming"], "capacity": pd.array([10, 8], "Int64"),
                       "signed_up": pd.array([10, 8], "Int64")})
    coming, held = skiseason.ce_split(ce, DAY)
    assert list(coming["title"]) == ["Coming"] and int(coming["left"].iloc[0]) == 0
    assert list(held["title"]) == ["Held"]


# ---------------------------------------------------------------------------
# Live: a change made in Roundup is seen to land on the wall
# ---------------------------------------------------------------------------
def _live_parts():
    from dataclasses import replace
    from datetime import timedelta
    row = tv.Row("e1", pd.Timestamp(f"{SAT} 10:00"), pd.Timestamp(f"{SAT} 11:00"), "Ski lesson", "A.B.", [], 0,
                 "Mountain", False, True)
    shift = tv.Shift("e2", pd.Timestamp(f"{SAT} 15:00") + pd.Timedelta(days=1),
                     pd.Timestamp(f"{SAT} 16:00") + pd.Timedelta(days=1), "Cycling · group",
                     [("instructor", "Needs an instructor")])
    evs = pd.DataFrame({"event_id": ["e1", "e2"], "status": ["confirmed", "confirmed"],
                        "start": [row.start, shift.start]})
    return replace, timedelta, row, shift, evs


def _flat(page: str) -> str:
    """The page as it reads: the no-break spaces and word joiners that keep a time or a date on one line
    (ui.keep_together) as plain spaces."""
    return page.replace("\u00a0", " ").replace("\u2060", "")


def test_the_wall_marks_what_changed_in_roundup_and_what_was_just_filled():
    replace, timedelta, row, shift, evs = _live_parts()
    now = datetime.fromisoformat(f"{SAT}T09:00")
    seen, changes = tv.track(None, tv.Board(DAY, [row], [row]), [shift], evs, now)
    assert not changes.rows and not changes.shifts and not changes.filled  # the first look marks nothing
    # Someone is assigned to the lesson, and the shift is picked up: it leaves the band.
    taught = replace(row, instructors=["Ana Avalanche"], needs=False)
    later = now + timedelta(seconds=15)
    seen, changes = tv.track(seen, tv.Board(DAY, [taught], []), [], evs, later)
    assert changes.rows == {"e1": later}
    assert [(what, start) for what, start, _ in changes.filled] == [("Cycling · group", shift.start)]
    html_out = _flat(tv_view.board_html(tv.Board(DAY, [taught], []), as_of="Mon 7:00 AM", sample=True, now=later,
                                        changes=changes, last_change="Last change in Roundup 9:00 AM", shifts=[]))
    assert "Just updated" in html_out and "Just filled: Cycling · group, Tomorrow 3:00 PM" in html_out
    assert "Every shift is filled" in html_out and "Last change in Roundup 9:00 AM" in html_out
    assert "is-fresh" in html_out  # it flashes once, when it lands
    assert " as of " not in html_out  # the invented schedule's date would make a live wall look old
    assert "Schedule as of Mon 7:00 AM" in tv_view.board_html(tv.Board(DAY, [taught], []), as_of="Mon 7:00 AM",
                                                              source="Schedule", now=later)
    # A minute on it is still marked but no longer flashes; a few minutes on it is no longer news.
    seen, changes = tv.track(seen, tv.Board(DAY, [taught], []), [], evs, later + timedelta(minutes=1))
    assert changes.rows and "is-fresh" not in tv_view.board_html(
        tv.Board(DAY, [taught], []), as_of="x", sample=True, now=later + timedelta(minutes=1), changes=changes)
    seen, changes = tv.track(seen, tv.Board(DAY, [taught], []), [], evs, later + timedelta(minutes=4))
    assert not changes.rows and not changes.filled


def test_a_shift_that_was_cancelled_or_started_is_not_called_filled():
    replace, timedelta, row, shift, evs = _live_parts()
    now = datetime.fromisoformat(f"{SAT}T09:00")
    seen, _ = tv.track(None, tv.Board(DAY, [row], []), [shift], evs, now)
    cancelled = evs.assign(status=["confirmed", "cancelled"])
    _, changes = tv.track(seen, tv.Board(DAY, [row], []), [], cancelled, now + timedelta(seconds=15))
    assert not changes.filled
    # It says so instead, in the band, never as filled.
    assert [(g.kind, g.what, g.row) for g in changes.gone] == [("cancelled", "Cycling · group", False)]
    page = _flat(tv_view.board_html(tv.Board(DAY, [row], []), as_of="", now=now + timedelta(seconds=15),
                                    changes=changes))
    assert "Cancelled: Cycling · group, Tomorrow 3:00 PM" in page and "Just filled" not in page
    # One that started left the band because it's under way: nothing to say.
    soon = replace(shift, start=pd.Timestamp(f"{SAT} 09:30"), end=pd.Timestamp(f"{SAT} 10:30"))
    today = evs.assign(start=[row.start, soon.start])
    before, _ = tv.track(None, tv.Board(DAY, [row], []), [soon], today, now)
    _, changes = tv.track(before, tv.Board(DAY, [row], []), [], today, now + timedelta(minutes=31))
    assert not changes.gone and not changes.filled
    # A shift whose people changed says so in the band.
    more = replace(shift, needs=[("instructor", "Needs an instructor"), ("volunteers", "Needs 1 volunteer")])
    _, changes = tv.track(seen, tv.Board(DAY, [row], []), [more], evs, now + timedelta(seconds=15))
    assert set(changes.shifts) == {"e2"} and not changes.filled


def _gone_line(page: str) -> str:
    """The line under the header for a lesson that left the board, in words ("" with none)."""
    found = re.search(r"<p class='tv-gone[^']*'>(.*?)</p>", page, flags=re.S)
    return _flat(re.sub(r"<[^>]+>", "", found.group(1))) if found else ""


def test_a_lesson_whose_time_changed_is_marked_and_one_that_left_the_board_says_why():
    """The wall compared a lesson's people and needs only, so a lesson moved an hour sat there unmarked, and one that
    left the board just vanished. Now a lesson whose time or place changed is marked "Just updated", and one that left
    says why on a line under the header: moved (and to when), cancelled, or off the schedule. Never who changed it.
    One that is over, or folded into its Salesforce twin, says nothing; one put back says nothing more."""
    replace, timedelta, row, shift, evs = _live_parts()
    now = datetime.fromisoformat(f"{SAT}T09:00")
    later = now + timedelta(seconds=15)
    seen, _ = tv.track(None, tv.Board(DAY, [row], []), [shift], evs, now)
    # An hour later the same day: still on the board, marked.
    hour = pd.Timedelta(hours=1)
    on = replace(row, start=row.start + hour, end=row.end + hour)
    _, changes = tv.track(seen, tv.Board(DAY, [on], []), [shift], evs.assign(start=[on.start, shift.start]), later)
    assert changes.rows == {"e1": later} and not changes.gone
    # So is one whose place changed.
    _, changes = tv.track(seen, tv.Board(DAY, [replace(row, where="Canyons", offsite=True)], []), [shift], evs, later)
    assert changes.rows == {"e1": later}
    # To tomorrow: it left the board, and the line says where it went.
    sunday = row.start + pd.Timedelta(days=1)
    empty = tv.Board(DAY, [], [])
    _, changes = tv.track(seen, empty, [shift], evs.assign(start=[sunday, shift.start]), later)
    assert [(g.kind, g.what, g.who, g.start, g.new_start, g.row) for g in changes.gone] == [
        ("moved", "Ski lesson", "A.B.", row.start, sunday, True)]
    page = tv_view.board_html(empty, as_of="", now=later, changes=changes)
    assert _gone_line(page) == "↻ Moved: 10:00 AM Ski lesson · A.B., now Tomorrow 10:00 AM"
    assert "<p class='tv-gone is-fresh'>" in page  # it flashes once, when it lands
    assert "10:00\u00a0AM Ski lesson\u00a0· A.B." in page  # it may wrap, never inside a time
    assert "now Tomorrow\u00a010:00\u00a0AM" in page  # nor between a day and its time
    assert "Just filled" not in page and not changes.filled
    # Still needing an instructor, it comes onto the band for tomorrow: the line stays while it is news.
    on_band = tv.Shift("e1", sunday, sunday + hour, "Ski lesson", [("instructor", "Needs an instructor")])
    moved = evs.assign(start=[sunday, shift.start])
    picture, changes = tv.track(seen, empty, [shift, on_band], moved, later)
    assert [g.kind for g in changes.gone] == ["moved"] and not changes.shifts  # it says why it left: not new
    _, changes = tv.track(picture, empty, [shift, on_band], moved, later + timedelta(seconds=15))
    assert [g.kind for g in changes.gone] == ["moved"]
    # Cancelled, or off the schedule altogether.
    _, changes = tv.track(seen, empty, [shift], evs.assign(status=["cancelled", "confirmed"]), later)
    assert [(g.kind, g.row) for g in changes.gone] == [("cancelled", True)]
    assert _gone_line(tv_view.board_html(empty, as_of="", now=later, changes=changes)) == (
        "↻ Cancelled: 10:00 AM Ski lesson · A.B.")
    picture, changes = tv.track(seen, empty, [shift], evs[evs["event_id"] != "e1"], later)
    assert [(g.kind, g.row) for g in changes.gone] == [("removed", True)]
    assert _gone_line(tv_view.board_html(empty, as_of="", now=later, changes=changes)) == (
        "↻ Off the schedule: 10:00 AM Ski lesson · A.B.")
    # A few minutes on it is no longer news; put back before then, the line goes and the lesson is marked.
    _, changes = tv.track(picture, empty, [shift], evs[evs["event_id"] != "e1"], later + timedelta(minutes=1))
    assert [g.kind for g in changes.gone] == ["removed"]
    _, changes = tv.track(picture, empty, [shift], evs[evs["event_id"] != "e1"], later + timedelta(minutes=4))
    assert not changes.gone
    _, changes = tv.track(picture, tv.Board(DAY, [row], []), [shift], evs, later + timedelta(minutes=1))
    assert not changes.gone and changes.rows == {"e1": later + timedelta(minutes=1)}
    # Over: a lesson that has ended leaves the board whatever the schedule says of it now.
    _, changes = tv.track(seen, empty, [shift], evs[evs["event_id"] != "e1"], datetime.fromisoformat(f"{SAT}T11:00"))
    assert not changes.gone
    assert _gone_line(tv_view.board_html(empty, as_of="", now=later, changes=changes)) == ""


def test_a_booking_folded_into_its_twin_leaves_the_wall_without_a_word():
    """Salesforce had an archery session at 2:00 PM, Outlook at 3:45 PM: two rows. Salesforce moves it to 3:45 PM,
    and it is one booking (twins.fold keeps the Outlook row). The Salesforce row left the board, but nothing about
    the session moved or was cancelled: no line under the header. The same on the band the evening before."""
    def early(**sf):
        out = _twinned(**sf)
        at = out["event_id"] == "ar-sf"
        out.loc[at, "start"], out.loc[at, "end"] = pd.Timestamp(f"{SAT} 14:00"), pd.Timestamp(f"{SAT} 15:15")
        return out

    now = datetime.fromisoformat(f"{SAT} 08:00")
    before = tv.board_for(early(), _crew(), now)
    assert {"ar", "ar-sf"} <= {r.event_id for r in before.rows}
    seen, _ = tv.track(None, before, [], early(), now)
    later = now + timedelta(seconds=15)
    after = tv.board_for(_twinned(), _crew(), later)
    assert "ar-sf" not in {r.event_id for r in after.rows}
    _, changes = tv.track(seen, after, [], _twinned(), later, hidden_of=tv.folded_in(_twinned()))
    assert not changes.gone and "tv-gone" not in tv_view.board_html(after, as_of="", now=later, changes=changes)
    assert tv.folded_in(_twinned())(["ar-sf", "ar", "cy-sf"]) == {"ar-sf"}
    # The band, the evening before: Salesforce's staff gap was a shift of its own; folded, the Outlook row carries it.
    friday = datetime.fromisoformat(f"{FRI} 18:00")
    gap = {"staff_expected": 2, "staff_assigned": 0}
    shifts = tv.open_shifts(early(**gap), friday)
    assert {"ar", "ar-sf"} <= {s.event_id for s in shifts}
    seen, _ = tv.track(None, tv.Board(DAY, [], []), shifts, early(**gap), friday)
    shifts = tv.open_shifts(_twinned(**gap), friday + timedelta(seconds=15))
    assert "ar-sf" not in {s.event_id for s in shifts}
    _, changes = tv.track(seen, tv.Board(DAY, [], []), shifts, _twinned(**gap), friday + timedelta(seconds=15),
                          hidden_of=tv.folded_in(_twinned(**gap)))
    assert not changes.gone


def test_a_new_shift_is_marked_and_one_that_left_the_band_says_why():
    """The band marked only a shift whose needs changed, and called every shift that left it "Just filled", even one
    moved ten days out or taken off the schedule. Now a shift new to the band is marked "Just updated", and one that
    left says why: moved (to when), cancelled, no longer needed, or else filled. Never by whom."""
    replace, timedelta, row, shift, evs = _live_parts()
    now = datetime.fromisoformat(f"{SAT}T09:00")
    later = now + timedelta(seconds=15)
    board = tv.Board(DAY, [row], [])
    duty = tv.Shift("duty-9", pd.Timestamp(f"{NEXT_MON} 07:00"), pd.Timestamp(f"{NEXT_MON} 09:00"), "Barn chores",
                    [("staff", "Needs staff")])
    planned = pd.concat([evs, pd.DataFrame({"event_id": ["duty-9"], "status": ["confirmed"], "start": [duty.start]})],
                        ignore_index=True)
    seen, _ = tv.track(None, board, [shift], evs, now, store_key="store-1")
    # A duty planned in Roundup with nobody on it comes onto the band: marked.
    picture, changes = tv.track(seen, board, [shift, duty], planned, later, store_key="store-1")
    assert changes.shifts == {"duty-9": later} and not changes.rows and not changes.gone
    page = tv_view.board_html(board, as_of="", now=later, shifts=[shift, duty], changes=changes)
    [item] = [li for li in re.findall(r"<li[^>]*>.*?</li>", page) if "Barn chores" in li]
    # Fresh, and tagged so its time and what it is keep a line of their own after "Just updated".
    assert "Just updated" in item and item.startswith("<li class='is-fresh tv-tagged'>")
    # One an hour later, still on the band: marked too.
    hour = pd.Timedelta(hours=1)
    _, changes = tv.track(seen, board, [replace(shift, start=shift.start + hour, end=shift.end + hour)],
                          evs.assign(start=[row.start, shift.start + hour]), later, store_key="store-1")
    assert changes.shifts == {"e2": later} and not changes.gone
    # A first look marks nothing: Roundup's store started over, another day on the board or on the clock (past
    # midnight the band looks a day further out), or a picture of another kind.
    for again in (tv.track(seen, board, [shift, duty], planned, later, store_key="store-2"),
                  tv.track(seen, tv.Board(DAY + timedelta(days=1), [row], []), [shift, duty], planned, later,
                           store_key="store-1"),
                  tv.track(seen, board, [shift, duty], planned, later + timedelta(days=1), store_key="store-1"),
                  tv.track({**seen, "picture": tv.PICTURE - 1}, board, [shift, duty], planned, later,
                           store_key="store-1")):
        assert not again[1].shifts and not again[1].rows and not again[1].gone
    # The duty is taken off the schedule: no longer needed, never "Just filled".
    gone_at = later + timedelta(seconds=15)
    _, changes = tv.track(picture, board, [shift], evs, gone_at, store_key="store-1")
    assert [(g.kind, g.what, g.row) for g in changes.gone] == [("removed", "Barn chores", False)]
    raw = tv_view.board_html(board, as_of="", now=gone_at, shifts=[shift], changes=changes)
    page = _flat(raw)
    assert "↻ No longer needed: Barn chores, Mon Dec 14 7:00 AM" in re.sub(r"<[^>]+>", "", page)
    assert "Just filled" not in page and not changes.filled
    assert "Mon\u00a0Dec\u00a014\u00a07:00\u00a0AM" in raw  # it may wrap, never inside when it was
    # A shift moved ten days out leaves the band (past its days): moved, and to when.
    far = shift.start + pd.Timedelta(days=10)
    _, changes = tv.track(seen, board, [], evs.assign(start=[row.start, far]), later, store_key="store-1")
    assert [(g.kind, g.new_start) for g in changes.gone] == [("moved", far)]
    page = _flat(tv_view.board_html(board, as_of="", now=later, shifts=[], changes=changes))
    assert "↻ Moved: Cycling · group, Tomorrow 3:00 PM, now Wed Dec 23 3:00 PM" in re.sub(r"<[^>]+>", "", page)
    assert "Just filled" not in page and not changes.filled


def test_the_wall_keeps_the_newest_few_of_what_left():
    """Five lessons cancelled and five shifts taken at once: the wall keeps the newest GONE_KEPT of each."""
    replace, timedelta, row, shift, evs = _live_parts()
    now = datetime.fromisoformat(f"{SAT}T08:00")
    rows = [replace(row, event_id=f"r{i}", start=row.start + pd.Timedelta(minutes=10 * i)) for i in range(5)]
    shifts = [replace(shift, event_id=f"s{i}", start=shift.start + pd.Timedelta(minutes=10 * i)) for i in range(5)]
    evs = pd.DataFrame({"event_id": [x.event_id for x in rows + shifts], "status": "confirmed",
                        "start": [x.start for x in rows + shifts]})
    seen, _ = tv.track(None, tv.Board(DAY, rows, []), shifts, evs, now)
    _, changes = tv.track(seen, tv.Board(DAY, [], []), [], evs.assign(status=["cancelled"] * 5 + ["confirmed"] * 5),
                          now + timedelta(seconds=15))
    kept = tv.GONE_KEPT
    assert [g.event_id for g in changes.gone if g.row] == [f"r{i}" for i in range(5 - kept, 5)]
    assert [g.event_id for g in changes.gone if not g.row] == [f"s{i}" for i in range(5 - kept, 5)]
    assert {g.kind for g in changes.gone} == {"cancelled", "filled"}


def test_a_changed_shift_further_out_than_the_soonest_few_still_shows():
    """The band shows the soonest C.TV_SHIFTS_SHOWN, so a change to a shift further out was marked where nobody could
    see it. Up to two marked shifts now take a place, whatever their day, and the count says what is shown."""
    now = datetime.fromisoformat(f"{SAT} 10:00")
    shifts = [tv.Shift(f"s{i}", pd.Timestamp(f"{NEXT_MON} 07:00") + pd.Timedelta(hours=i),
                       pd.Timestamp(f"{NEXT_MON} 08:00") + pd.Timedelta(hours=i), f"Barn chores {i}",
                       [("staff", "Needs staff")]) for i in range(9)]

    def band(marked: dict) -> tuple[list[str], str]:
        page = tv_view.board_html(tv.Board(DAY, [], []), as_of="", now=now, shifts=shifts,
                                  changes=tv.Changes(shifts=marked))
        part = re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)
        return re.findall(r"Barn chores \d", part), part

    shown, part = band({"s8": now})
    assert shown == ["Barn chores 0", "Barn chores 1", "Barn chores 2", "Barn chores 8"]
    assert f"9 shifts in the next {C.TV_SHIFT_DAYS} days · {C.TV_SHIFTS_SHOWN} shown" in part
    assert part.count("Just updated") == 1
    # Three marked: the two newest marks show, in time order.
    shown, _ = band({"s6": now - timedelta(seconds=30), "s7": now, "s5": now - timedelta(seconds=15)})
    assert shown == ["Barn chores 0", "Barn chores 1", "Barn chores 5", "Barn chores 7"]
    # Marks among the soonest change nothing.
    shown, part = band({"s1": now})
    assert shown == [f"Barn chores {i}" for i in range(C.TV_SHIFTS_SHOWN)] and "soonest shown" in part


def test_what_left_the_wall_names_no_volunteer_role_or_note():
    """The lines that say what left the board or the band say what its row or the band said, nothing more: no
    volunteer's name, no instructor, no role (whoever made the change), no note and no "NOT STAFFED"."""
    now = datetime.fromisoformat(f"{SAT} 08:30")
    week = _week()
    week = week[week["event_id"] != "gone"]
    both = pd.concat([_day(), week], ignore_index=True)
    board, shifts = tv.build(_day(), _crew(), DAY, now), tv.open_shifts(week, now)
    seen, _ = tv.track(None, board, shifts, both, now)
    later = now + timedelta(seconds=15)
    cancelled = both.assign(status="cancelled")
    _, gone_rows = tv.track(seen, tv.Board(DAY, [], []), shifts, cancelled, later)
    _, gone_shifts = tv.track(seen, board, [], both[~both["event_id"].isin([s.event_id for s in shifts])], later)
    lines = []
    for g in gone_rows.gone + gone_shifts.gone:
        page = tv_view.board_html(tv.Board(DAY, [], []), as_of="", now=later, changes=tv.Changes(gone=[g]))
        found = re.search(r"<p class='tv-(?:gone|left|filled)[^']*'>(.*?)</p>", page, flags=re.S)
        lines.append(_flat(re.sub(r"<[^>]+>", "", found.group(1))))
    assert len(lines) == 2 * tv.GONE_KEPT
    for line in lines:
        for words in ("Vic", "Volunteer", "Ana", "Ben", "Flo", "Erin", "Example", "sit-ski", "Requested", "NOT STAFFED",
                      "Volunteers:", "Interns", "Rocky Ridge", "Rotary", *C.VIEW_ROLES):
            assert words not in line, (words, line)


# ---------------------------------------------------------------------------
# The ski team's volunteer shifts on the every-program band: counted, as Open needs lists them
# ---------------------------------------------------------------------------
def test_the_band_lists_the_ski_shifts_still_short_of_volunteers_as_counts():
    """The ski team's front- and back-of-house shifts still short (the ski volunteer sheet, as Open needs' Volunteers
    tab lists them) are on the every-program band: what it is, what it needs and its part of the day, never a name or a
    clock time. Only when Ski & Snowboard is shown, and only with the sheet imported."""
    now = datetime.fromisoformat(f"{SAT} 10:00")
    sheet = _vols()  # Saturday's afternoon lift assist is 2 short; its morning is over-filled; Monday's tuning is full
    [ski] = tv.ski_shifts(sheet, now)
    assert (ski.what, ski.needs, ski.part, ski.urgent) == (
        "Ski front of house: Lift assist", [("volunteers", "Needs 2 volunteers")], "PM", False)
    assert (ski.start, ski.end) == (pd.Timestamp(f"{SAT} 12:00"), pd.Timestamp(f"{SAT} 15:30"))
    assert ski.event_id == tv.ski_shift_id(DAY, "front of house", "PM", "Lift assist")
    shifts = tv.open_shifts(_week(), now, ski_volunteers=sheet)
    assert [s.event_id for s in shifts] == [ski.event_id, "pm", "duty-1", "grp", "eq"]
    page = tv_view.board_html(tv.build(_day(), _crew(), DAY, now), as_of="", now=now, shifts=shifts)
    band = re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)
    assert "Needs 2 volunteers</span> <b>Today afternoon</b> Ski front of house: Lift assist</li>" in band
    assert "Ask the volunteer team" in band and "12:00 PM" not in band
    # Some programs: the ski shifts only with Ski & Snowboard among them. No sheet: none, and nothing breaks.
    assert ski.event_id not in {s.event_id for s in tv.open_shifts(_week(), now, departments=["Equestrian"],
                                                                     ski_volunteers=sheet)}
    assert [s.event_id for s in tv.open_shifts(_week(), now, departments=["Ski & Snowboard"],
                                               ski_volunteers=sheet)] == [ski.event_id, "pm"]
    assert [s.event_id for s in tv.open_shifts(_week(), now, ski_volunteers=None)] == ["pm", "duty-1", "grp", "eq"]
    assert tv.ski_shifts(None, now) == [] and tv.ski_shift_ids(None, now) == set()
    assert [s.event_id for s in tv.open_shifts(_week().iloc[0:0], now, ski_volunteers=sheet)] == [ski.event_id]
    # Under way it is still listed (as Open needs lists it); over, it isn't.
    assert len(tv.ski_shifts(sheet, datetime.fromisoformat(f"{SAT} 13:00"))) == 1
    assert tv.ski_shifts(sheet, datetime.fromisoformat(f"{SAT} 15:30")) == []
    # An all-day shift says so; one further out says its day.
    sunday = pd.DataFrame([{"date": date(2026, 12, 13), "area": "back of house", "shift": "Day", "role": "Tuning",
                            "needed": 3, "filled": 0}])
    [day] = tv.ski_shifts(sunday, now)
    assert tv_view._when(day.start, now, day.part) == "Tomorrow, all day" and day.needs[0][1] == "Needs 3 volunteers"
    assert tv_view._when(day.start, datetime.fromisoformat("2026-12-10 10:00"), day.part) == "Sun Dec 13, all day"


def test_a_ski_shift_that_left_the_band_was_filled_if_the_sheet_still_has_it():
    """A ski shift has no booking to ask: it left the band filled while the sheet still lists it, and no longer needed
    once the sheet doesn't. Without the sheet, or once the shift is over, nothing is said."""
    now = datetime.fromisoformat(f"{SAT} 10:00")
    later = now + timedelta(seconds=15)
    sheet = _vols()
    empty = tv.Board(DAY, [], [])
    seen, _ = tv.track(None, empty, tv.ski_shifts(sheet, now), _week(), now, on_sheet=tv.ski_shift_ids(sheet, now))
    full = sheet.assign(filled=[3, 3, 2])
    assert tv.ski_shifts(full, later) == [] and tv.ski_shift_ids(full, later) == tv.ski_shift_ids(sheet, now)
    _, changes = tv.track(seen, empty, [], _week(), later, on_sheet=tv.ski_shift_ids(full, later))
    assert [(g.kind, g.what, g.part, g.row) for g in changes.gone] == [
        ("filled", "Ski front of house: Lift assist", "PM", False)]
    raw = tv_view.board_html(empty, as_of="", now=later, shifts=[], changes=changes)
    page = re.sub(r"<[^>]+>", "", _flat(raw))
    assert "✓ Just filled: Ski front of house: Lift assist, Today afternoon" in page
    assert "Today\u00a0afternoon" in raw  # one line, as the band's own lines keep it: never "Today" then "afternoon"
    off = sheet[sheet["role"] != "Lift assist"]
    _, changes = tv.track(seen, empty, [], _week(), later, on_sheet=tv.ski_shift_ids(off, later))
    assert [g.kind for g in changes.gone] == ["removed"]
    page = re.sub(r"<[^>]+>", "", _flat(tv_view.board_html(empty, as_of="", now=later, shifts=[], changes=changes)))
    assert "↻ No longer needed: Ski front of house: Lift assist, Today afternoon" in page
    _, changes = tv.track(seen, empty, [], _week(), later, on_sheet=None)
    assert not changes.gone
    # Under way it is still on the band (as on Open needs): filled then, it says so. Over, it just goes.
    noon = datetime.fromisoformat(f"{SAT} 12:00:15")
    on, _ = tv.track(seen, empty, tv.ski_shifts(sheet, noon), _week(), noon, on_sheet=tv.ski_shift_ids(sheet, noon))
    _, changes = tv.track(on, empty, [], _week(), noon + timedelta(seconds=15), on_sheet=tv.ski_shift_ids(full, noon))
    assert [g.kind for g in changes.gone] == ["filled"]
    over = datetime.fromisoformat(f"{SAT} 15:30:15")
    _, changes = tv.track(on, empty, tv.ski_shifts(sheet, over), _week(), over, on_sheet=tv.ski_shift_ids(sheet, over))
    assert not changes.gone


def test_the_band_counts_the_ski_shifts_open_needs_counts_and_names_no_volunteer(sample_snapshot):
    """On the sample, the lobby wall's band lists the ski shifts Open needs' Volunteers tab lists over the same days
    (needs.volunteer_spots, the rows with no booking), with the same counts; and no volunteer's name is anywhere on the
    wall, the band included. The ski board has no volunteer content at all."""
    from collections import Counter

    from roundup import needs, planning, store
    snap = sample_snapshot
    assert snap.ski_volunteers is not None
    plans = planning.Plans.from_store(store.Store.open("sample")).published_only()
    names = [str(n) for n in snap.staff.loc[snap.staff["role"] == "volunteer", "name"]]
    names += [f"{n.split()[0]} {n.split()[-1][0]}." for n in names if len(n.split()) > 1]
    assert names
    listed = 0
    for now in SAMPLE_TIMES:
        shown = tv_view.wall(snap, plans, now)
        first, last = now.date(), now.date() + timedelta(days=C.TV_SHIFT_DAYS - 1)
        spots = needs.volunteer_spots(None, snap.ski_volunteers, first, last, now=now)
        ski = spots[spots["event_id"] == ""]
        band = [s for s in shown.shifts if s.event_id.startswith(tv.SKI_SHIFT)]
        assert Counter((s.start, s.needs[0][1]) for s in band) == Counter(
            (pd.Timestamp(r["start"]), tv.need_words("volunteers", int(r["spots"]))) for r in ski.to_dict("records")), now
        assert all(s.needs == [("volunteers", s.needs[0][1])] and s.part in tv.PART_WORDS for s in band)
        for name in names:
            assert name not in shown.html, now
        listed += len(band)
    assert listed  # the sample's weeks have ski shifts short of volunteers
    ski_board = tv_view.wall(snap, plans, SAMPLE_TIMES[0], ski=True)
    assert ski_board.shifts == [] and "tv-shifts" not in ski_board.html


# ---------------------------------------------------------------------------
# The footer, the red band, the address and real data that stops
# ---------------------------------------------------------------------------
def _foot(page: str) -> str:
    return re.search(r'<footer class="tv-foot"><div>(.*?)</div>', page, flags=re.S).group(1)


def test_the_footer_counts_lessons_and_trainings_apart_and_leaves_out_a_zero():
    now = datetime.fromisoformat(f"{SAT} 08:00")
    day = events(
        ev("AR - Maple Club", start=f"{SAT} 10:00", end=f"{SAT} 12:00", staff=["ana"], event_id="grp"),
        ev("New Hire Ski Training Day 1", start=f"{SAT} 13:00", end=f"{SAT} 16:00", event_type="training",
           staff=["ben"], event_id="tr"),
        ev("AR - Pine Club", start="2026-12-13 10:00", end="2026-12-13 12:00", staff=["ana"], event_id="sun"),
    )
    board = tv.board_for(day, _crew(), now)
    assert (board.total, board.trainings) == (2, 1)
    assert _foot(tv_view.board_html(board, as_of="", now=now)) == "<b>1</b> lesson · <b>1</b> training today"

    def foot(**kw) -> str:
        return _foot(tv_view.board_html(tv.Board(DAY, [], [], **kw), as_of="", now=now))

    assert foot(total=5) == "<b>5</b> lessons today"
    assert foot(total=2, trainings=2) == "<b>2</b> trainings today"
    assert foot(total=4, trainings=1, done=2) == "<b>3</b> lessons · <b>1</b> training today · 2 done"
    assert foot() == "<b>0</b> lessons today"
    # Once today is over: what today had, then what comes next.
    evening = datetime.fromisoformat(f"{SAT} 18:00")
    ahead = tv.board_for(day, _crew(), evening)
    assert (ahead.ahead, ahead.today_done, ahead.today_trainings) == (True, 2, 1)
    assert _foot(tv_view.board_html(ahead, as_of="", now=evening)) == (
        "Today's 1 lesson and 1 training are over · <b>1</b> lesson next")
    assert foot(ahead=True, today_done=1, today_trainings=1, total=3) == (
        "Today's 1 training is over · <b>3</b> lessons next")
    assert foot(ahead=True, total=1) == "<b>1</b> lesson next"


def test_the_no_instructor_band_says_whom_a_lesson_is_for_only_when_it_says_more():
    """"Cycling · group · Group" said the lesson's type twice: whom it is for shows only when it says more than its
    name (rider initials, a head count, a group named apart from its type)."""
    assert tv.who_beside("Cycling · group", "Group") == ""
    assert tv.who_beside("New Hire Ski Training Day 1", "Staff training") == ""
    assert tv.who_beside("Ski lesson", "A.B.") == "A.B." and tv.who_beside("Team Flyers", "8 people") == "8 people"
    assert tv.who_beside("Archery · Winter Session 1", "Group") == "Group" and tv.who_beside("Ski lesson", "") == ""
    rows = [_plain(event_id="a", lesson="Cycling · group", who="Group", instructors=[], needs=True),
            _plain(event_id="b", lesson="Ski lesson", who="A.B.", instructors=[], needs=True)]
    page = tv_view.board_html(tv.Board(DAY, rows, rows), as_of="")
    band = re.search(r"<section class='tv-needs'.*?</section>", page, flags=re.S).group(0)
    assert "<b>9:00 AM</b> Cycling · group</li>" in band and "<b>9:00 AM</b> Ski lesson · A.B.</li>" in band
    assert "· Group" not in band


def test_an_address_naming_no_program_roundup_knows_says_the_board_shows_every_program(sample_snapshot):
    """?board=tv&programs=… with no program Roundup knows shows every program, and says so in small type under the
    title, so nobody takes it for the programs they asked for. Not on the ski board, nor with programs Roundup knows."""
    from roundup import planning, store
    note = tv_view.SCOPE_NOTE
    assert tv_view.scope_note("nonsense", None) == note and tv_view.scope_note("archery,nonsense", []) == note
    assert tv_view.scope_note("", None) == "" and tv_view.scope_note(" , ", None) == ""
    assert tv_view.scope_note("equestrian,nonsense", ["Equestrian"]) == ""
    page = tv_view.board_html(tv.Board(DAY, [], []), as_of="", scope=note)
    assert f"<small class='tv-scope'>{note}</small>" in page and "demo" not in note.lower()
    assert "class='tv-scope'" not in tv_view.board_html(tv.Board(DAY, [], []), as_of="")
    plans = planning.Plans.from_store(store.Store.open("sample")).published_only()
    now = SAMPLE_TIMES[0]
    assert note in tv_view.wall(sample_snapshot, plans, now, scope=note).html
    assert note not in tv_view.wall(sample_snapshot, plans, now, ski=True, scope=note).html
    css = tv_view.page_css(kiosk=True)
    assert re.search(r"\.tv-top \.tv-scope \{[^}]*font-size: \.6em", css)


def test_with_real_data_a_day_past_where_the_copy_stops_is_not_loaded_yet(sample_snapshot, monkeypatch):
    """Real data stops where Roundup's copy does: a day past it isn't loaded yet, which is never "No lessons on the
    schedule today", and a look ahead past it says where it stops. Sample data never says so."""
    from roundup import data, planning, store
    feb = datetime(2027, 2, 1, 8, 0)
    copy_ends = date(2027, 1, 31)
    page = _flat(tv_view.board_html(tv.Board(feb.date(), [], []), as_of="", now=feb, source="Schedule",
                                    loaded_to=copy_ends))
    assert "The schedule for Mon Feb 1 isn't loaded yet." in page and "No lessons" not in page
    ski = _flat(tv_view.board_html(tv.Board(feb.date(), [], []), as_of="", now=feb, loaded_to=copy_ends))
    assert "The ski sheet for Mon Feb 1 isn't loaded yet." in ski
    now = datetime.fromisoformat(f"{SAT} 16:00")
    page = _flat(tv_view.board_html(tv.Board(DAY, [], [], total=0), as_of="", now=now, source="Schedule",
                                    loaded_to=date(2026, 12, 15)))
    assert "No lessons on the schedule today." in page
    assert "Nothing on the schedule through Tue Dec 15; later days aren't loaded yet." in page
    # A copy that covers the whole look ahead says what it always said.
    page = tv_view.board_html(tv.Board(DAY, [], []), as_of="", now=now, source="Schedule", loaded_to=date(2027, 1, 31))
    assert f"Nothing on the schedule in the next {C.TV_LOOK_AHEAD_DAYS} days." in page
    # The wall itself, with real data whose copy stops the day before.
    plans = planning.Plans.from_store(store.Store.open("sample")).published_only()
    monkeypatch.setattr(data, "source_ends", lambda snap: {"outlook": copy_ends, "ski": copy_ends})
    real = replace(sample_snapshot, mode="real")
    for ski_board in (False, True):
        shown = _flat(tv_view.wall(real, plans, feb, ski=ski_board).html)
        assert "for Mon Feb 1 isn't loaded yet." in shown and "No lessons on" not in shown, ski_board
    assert "isn't loaded yet" not in _flat(tv_view.wall(sample_snapshot, plans, feb).html)


def test_the_wall_counts_volunteers_who_picked_up_a_spot_in_roundup_and_says_when_roundup_changed():
    assert tv._volunteers({"staff": ["vic", "ana"], "tags": ["vol-added:val"]}, {"vic", "val"}) == 2
    now = datetime.fromisoformat(f"{SAT}T18:00")
    assert tv_view.change_words(f"{SAT}T17:58:04", now) == "Last change in Roundup 5:58 PM"
    # Nothing written today: no line at all ("No changes in Roundup yet today" was noise on a two-second glance).
    assert tv_view.change_words("2020-01-01T08:00:00", now) == ""
    assert tv_view.change_words("", now) == ""
    page = tv_view.board_html(tv.Board(DAY, [_plain()], []), as_of="", now=now, last_change="")
    assert "tv-changed" not in page and "No changes" not in page


def test_a_change_made_today_is_the_last_change_whatever_the_seed_plants_later(monkeypatch):
    """The sample's seed plants audit lines in the coming days (moved with the sample to follow today): the
    wall still names the change made now."""
    from roundup import data, store
    now = datetime.fromisoformat(f"{SAT}T10:42")
    monkeypatch.setattr(data, "mountain_now", lambda: now)
    db = store.Store.open("sample")
    with db._lock:
        db.conn.execute("INSERT INTO audit_log (at, role, action, table_name, record_id, summary) "
                        "VALUES (?, 'Program manager', 'added', 'assignments', 1, 'Planted for next week')",
                        ((now + timedelta(days=3)).isoformat(),))
        db.conn.commit()
    assert db.last_change() < now.isoformat()  # the planted line is ahead: left out
    db.add("assignments", "Program manager", "Ana on the morning lesson", check=False, event_id="e1",
           kind="staff", value="ana")
    assert tv_view.change_words(db.last_change(), now) == "Last change in Roundup 10:42 AM"


def test_a_wall_that_stops_refreshing_says_so_and_never_live():
    """The board carries when it was built (data-refreshed-ms, on the server's clock like data-now-ms) and how
    often it refreshes (data-refresh-seconds). Once three refreshes are missed, the clock's script marks it
    tv-offline and puts "Not refreshed since 4:25 PM" in place of "Live · refreshed …", and the pulse goes."""
    from zoneinfo import ZoneInfo
    now = datetime(2026, 12, 12, 16, 25, 30)
    page = tv_view.board_html(tv.build(_day(), _crew(), DAY, now), as_of="", now=now)
    ms = int(now.replace(tzinfo=ZoneInfo("America/Denver")).timestamp() * 1000)
    every = int(C.TV_REFRESH_SECONDS)
    assert f'data-now-ms="{ms}" data-refreshed-ms="{ms}" data-refresh-seconds="{every}"' in page
    assert "<span class='tv-live-words'>Live · refreshed 4:25:30 PM</span>" in page
    script = tv_view._SCRIPT
    assert "root.dataset.refreshedMs" in script and "root.dataset.refreshSeconds" in script
    assert "t - built > 3 * every" in script and "classList.add('tv-offline')" in script
    assert "words.textContent = 'Not refreshed since ' + fmt.format(new Date(built))" in script
    # The same board drawn again (a refresh that failed keeps the last one up) keeps counting from its own time.
    assert "W.__rbTvAt !== at" in script
    assert ".tv-offline .tv-live i { display: none; }" in tv_view.page_css(True)


def test_on_a_wall_the_board_says_it_stopped_and_streamlits_box_never_covers_it():
    """With the server out of reach, Streamlit puts a "Connection error" box over the middle of the board, and on a
    wall nobody can close it. The TV (kiosk) hides it, as it hides Streamlit's status corner: the board says "Not
    refreshed since …" itself, and the box would go again once the board is back. In the Display role a person
    is at the computer, so Streamlit's box stays."""
    def hidden(css: str) -> str:
        return css.split("{ display: none !important; }", 1)[0]

    assert "[data-testid='stDialog']" in hidden(tv_view.page_css(True))
    assert "[data-testid='stStatusWidget']" in hidden(tv_view.page_css(True))
    assert "stDialog" not in tv_view.page_css(False)


def test_the_private_sample_note_sits_under_the_clock_and_takes_a_rows_room():
    """Where each visitor has their own sample (C.DEMO_STORE "private"), the TV says changes made elsewhere don't
    reach it: a small line in the clock's box, which takes a lesson off each page as a band does."""
    now = datetime.fromisoformat(f"{SAT} 08:00")
    board = tv.Board(DAY, [_plain(event_id=f"r{i}") for i in range(20)], [])
    page = tv_view.board_html(board, as_of="", now=now, note=tv_view.PRIVATE_NOTE)
    assert (f"<small class='tv-note'>This copy gives each visitor their own sample, so changes made elsewhere don't "
            f"reach this board.</small></div>") in page
    first = page.split("<section class='tv-page'")[1]
    assert len(re.findall(r"role='row' style=", first)) == C.TV_ROWS_PER_PAGE - 1
    assert "tv-note" not in tv_view.board_html(board, as_of="", now=now)
    assert "demo" not in tv_view.PRIVATE_NOTE.lower()


def test_the_wall_leaves_the_snapshot_every_page_shares_as_it_was(sample_snapshot):
    """views/tv.wall builds one refresh of the board from the snapshot with Roundup's plans in it (ui.load_planned
    caches it for every page) and changes nothing in it: every frame in it comes through as it was."""
    from dataclasses import fields

    from roundup import planning, store
    plans = planning.Plans.from_store(store.Store.open("sample")).published_only()
    snap = replace(sample_snapshot, events=planning.merge(sample_snapshot.events, plans, sample_snapshot.staff))
    frames = {f.name: getattr(snap, f.name).astype(str) for f in fields(snap)
              if isinstance(getattr(snap, f.name), pd.DataFrame)}
    now = datetime.fromisoformat(f"{SAT} 08:00")
    first = tv_view.wall(snap, plans, now)
    ski = tv_view.wall(snap, plans, now, ski=True, last_change="Last change in Roundup 7:58 AM")
    for name, frame in frames.items():
        pd.testing.assert_frame_equal(getattr(snap, name).astype(str), frame, obj=name)
    assert first.board.rows and 'id="rb-tv"' in first.html and "Every program" in first.html
    assert "Ski &amp; Snowboard" in ski.html and "Last change in Roundup 7:58 AM" in ski.html
    # What it keeps for the next refresh (tv.track): the same schedule again changes nothing.
    again = tv_view.wall(snap, plans, now + timedelta(seconds=15), seen=first.picture)
    assert not again.changes.rows and not again.changes.shifts and not again.changes.filled


# ---------------------------------------------------------------------------
# Names, not codes (roundup/words.py)
# ---------------------------------------------------------------------------
def test_the_lobby_board_says_programs_and_kinds_in_words(monkeypatch, tmp_path):
    """?board=tv on a sample weekday: each row's program word is the calendar's name in full ("Recreation", never
    "Rec"), no kind of booking by its code ("GF shift") and no program or resort code alone; its rows' text changed,
    so tv.PICTURE went up (a wall left up across the update marks nothing)."""
    import html as html_mod

    from roundup import data

    from .test_pages import _board, errors, run_page
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 7, 0))
    at = run_page(monkeypatch, "home", query={"board": "tv"})
    assert errors(at) == []
    board = _board(at)
    progs = [html_mod.unescape(re.sub(r"<[^>]+>", "", p)) for p in re.findall(r"<span class='tv-prog'>(.*?)</span>",
                                                                             board, flags=re.S)]
    assert "Recreation" in progs and "Rec" not in progs, progs
    shown = " ".join(html_mod.unescape(re.sub(r"<script>.*?</script>|<style>.*?</style>|<[^>]+>", " ", board,
                                              flags=re.S)).split())
    assert "GF shift" not in shown
    codes = sorted({*C.PROGRAMS, *C.SKI_RESORTS}, key=len, reverse=True)
    assert re.findall(r"(?<![\w-])(" + "|".join(codes) + r")(?![\w-])", shown) == [], shown
    assert tv.PICTURE == 4


def test_a_lesson_s_title_and_place_read_in_words_on_the_lobby_board():
    """A title that starts with its program code reads in words ("Archery · Winter Session 1"), and an offsite
    lesson at a resort says the resort's name, never 'DV'."""
    assert tv.label({"title": "AR - Morning Club", "event_type": "training", "program_code": "AR"})[0] == (
        "Archery · Morning Club")
    assert tv.label({"title": "AR - Teen Night", "event_type": "meeting", "program_code": "AR"})[0] == (
        "Archery · Teen Night")
    assert tv.label({"title": "EAL · S.E.S.", "event_type": "session", "program_code": ""}) == (
        "Equine Assisted Learning", "S.E.S.")  # the session sheet's program code, in words
    off = ev("SKI - Offsite day", "2026-12-12T09:00", "2026-12-12T11:00", event_type="session", program_code="SKI",
             notes="At Deer Valley")
    board = tv.build_day(events(off), staff_df(), DAY, datetime(2026, 12, 12, 7, 0))
    assert [(r.where, r.offsite) for r in board.rows] == [("Deer Valley", True)]
