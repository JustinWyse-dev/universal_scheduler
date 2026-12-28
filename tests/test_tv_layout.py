"""The TV boards read in two seconds (Wave 20): three pages at most with the rest summed up, rows of one height,
words in place of dashes, no codes, three red lines and a labelled waitlist on the ski board, its lessons grouped by
start and meeting place, one clock, and a chooser that opens each board. Invented data only."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd

from roundup import config as C
from roundup import skidays, tv
from roundup.views import tv as tv_view

from .conftest import SAT, ev, events, person, staff_df

DAY = date.fromisoformat(SAT)            # Sat Dec 12, 2026
MORNING = datetime.fromisoformat(f"{SAT} 07:00")


def words(page: str) -> str:
    """What the board says, as plain words (tags out, no-break spaces and word joiners as plain spaces)."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", page.split("<style")[0])).replace("\u2060", "")
    return " ".join(text.split())


def sections(page: str) -> list[str]:
    """Each page of the board, as its html."""
    return [part.split("</section>")[0] for part in page.split("<section class='tv-page")[1:]]


def lesson(i: int, start: str, **kw) -> tv.Row:
    t0 = pd.Timestamp(f"{SAT} {start}")
    base = dict(event_id=f"r{i}", start=t0, end=t0 + pd.Timedelta(hours=1), lesson="Archery · Morning Group",
                who="6 people", instructors=["Arden Bramble"], volunteers=0, where="Archery Range", offsite=False,
                needs=False, program="Recreation")
    return tv.Row(**{**base, **kw})


# ---------------------------------------------------------------------------
# a) At most three pages; the last one's last line sums up the rest
# ---------------------------------------------------------------------------
def test_a_busy_lobby_board_is_three_pages_at_most_and_sums_up_the_rest():
    rows = [lesson(i, f"{9 + (i * 15) // 60:02d}:{(i * 15) % 60:02d}") for i in range(29)]
    board = tv.Board(DAY, rows, [], total=29)
    page = tv_view.board_html(board, as_of="", now=MORNING)
    parts = sections(page)
    assert 1 < len(parts) <= C.TV_MAX_PAGES == 3
    shown = sum(len(re.findall(r"class='tv-row", p)) for p in parts)
    last = words(parts[-1])
    found = re.search(r"(This afternoon|Later today): (\d+) more lessons$", last)
    assert found, last
    assert int(found.group(2)) == 29 - shown > 0


def test_the_summing_line_says_when_and_counts_trainings_apart():
    late = [lesson(i, "13:00") for i in range(13)] + [lesson(20 + i, "14:00", training=True) for i in range(2)]
    assert tv.left_words(late) == "This afternoon: 13 more lessons and 2 trainings"
    assert tv.left_words([lesson(1, "13:00"), lesson(2, "18:00")]) == "Later today: 2 more lessons"
    assert tv.left_words([lesson(1, "13:00")], "tomorrow") == "Tomorrow afternoon: 1 more lesson"
    assert tv.left_words([]) == ""


# ---------------------------------------------------------------------------
# b) Every lesson row the same height; busy rows say it in fewer words
# ---------------------------------------------------------------------------
def test_every_row_weighs_one_and_a_busy_row_names_two_instructors_and_four_initials():
    busy = lesson(1, "09:00", instructors=["Arden Bramble", "Wren Gale", "Sky Lark"],
                  who="A.B. & C.D. & E.F. & G.H. & I.J. & K.L.", horses=["Biscuit", "Clover", "Juniper"], volunteers=3,
                  lesson="Adaptive Archery Fundamentals for Returning Families")
    plain = lesson(2, "10:00")
    assert tv.weight(busy) == tv.weight(plain) == 1
    assert tv.people_words(busy.instructors) == "Arden B., Wren G. +1 more"
    assert tv.who_words(busy.who) == "A.B. & C.D. & E.F. & G.H. +2 more"
    page = tv_view.board_html(tv.Board(DAY, [busy, plain], [], total=2), as_of="", now=MORNING)
    said = words(page)
    assert "Arden B., Wren G. +1 more" in said and "Sky L" not in said
    assert "A.B. & C.D. & E.F. & G.H. +2 more" in said and "I.J." not in said
    assert "Horses: Biscuit, Clover +1 more" in said and "+ 3 volunteers" in said
    assert "tv-name tv-long" in page  # the long name a step smaller, never cut
    assert "…" not in said and "..." not in said
    assert re.findall(r"style='grid-row:span (\d+)'", page) == ["2", "2"]  # both rows two lines tall


# ---------------------------------------------------------------------------
# c) Words, never a dash, where nobody is listed
# ---------------------------------------------------------------------------
def test_who_teaches_says_it_in_words_never_a_dash():
    evs = events(
        ev("SD - Sample School (sample)", start=f"{SAT} 10:00", end=f"{SAT} 12:00", source="school_district",
           event_type="day group", staff=[], program_code="REC", calendar="school_district", event_id="school"),
        ev("AR - Archery lesson", start=f"{SAT} 10:00", end=f"{SAT} 11:00", event_type="individual lesson", staff=[],
           program_code="AR", event_id="nobody", notes="NOT STAFFED"),
        ev("PC ALL - Winter Club", start=f"{SAT} 13:00", end=f"{SAT} 15:00", event_type="session", staff=[],
           program_code="SKI", calendar="ski", department="Ski & Snowboard", event_id="unknown"),
    )
    board = tv.build_day(evs, staff_df(person("ana", name="Ana Avalanche")), DAY, MORNING)
    by_id = {r.event_id: r for r in board.rows}
    assert by_id["nobody"].staffing == tv.NEEDS_INSTRUCTOR == "Needs an instructor"
    assert by_id["school"].staffing == tv.OWN_STAFF == "School group, own staff"
    assert by_id["unknown"].staffing == tv.STAFFING_UNKNOWN == "Staffing unknown"
    page = tv_view.board_html(board, as_of="", now=MORNING)
    said = words(page)
    assert "—" not in said and "—" not in page.split("<style")[0]
    for line in ("Needs an instructor", "School group, own staff", "Staffing unknown"):
        assert line in said


# ---------------------------------------------------------------------------
# d) No codes on the every-program board
# ---------------------------------------------------------------------------
def test_the_lobby_board_names_programs_in_full_never_a_code(sample_snapshot):
    snap = sample_snapshot
    seen = 0
    for d in range(7):
        for hour in (7, 12):
            now = datetime.combine(C.SAMPLE_ANCHOR_DATE + timedelta(days=d), datetime.min.time()).replace(hour=hour)
            board = tv.board_for(snap.events, snap.staff, now, horses=tv.horse_names(snap.resources))
            said = words(tv_view.board_html(board, as_of="", now=now))
            seen += len(board.rows)
            for code in ("SKI", "REC", "PC ALL"):
                assert not re.search(rf"\b{code}\b", said), (now, code)
    assert seen  # the sample week has lessons on the wall
    assert tv.no_code("PC ALL - Winter Club") == "Winter Club" and tv.no_code("SOAR - Day 2") == "SOAR - Day 2"


# ---------------------------------------------------------------------------
# e, f) The ski board: three red lines, a labelled waitlist, lessons grouped by start and meeting place
# ---------------------------------------------------------------------------
def _days(n: int) -> list:
    return [skidays.DayLine(DAY + timedelta(days=d), 3, {"AM": 2, "PM": 1}, {"CY": 1}, ("a", "b", "c"), 0)
            for d in range(1, n + 1)]


def _ski_row(i: int, start: str, where: str, offsite: bool, **kw) -> tv.Row:
    kw = {"lesson": "Ski lesson", "who": f"{chr(65 + i)}.Z.", "instructors": ["Ari Alder"], "where": where,
          "offsite": offsite, "program": "Ski & Snowboard", "section": "Ski", **kw}
    return lesson(i, start, **kw)


def _red(page: str) -> list[str]:
    band = page.split("<section class='tv-days'")[1].split("</section>")[0]
    return [words(x) for x in re.findall(r"<li>(.*?)</li>", band)] + [words(x) for x in
                                                                     re.findall(r"<p class='tv-more'>(.*?)</p>", band)]


def test_the_ski_board_shows_three_days_that_need_an_instructor_and_a_labelled_waitlist():
    assert C.SKI_TV_RED_LINES == 3
    days = _days(6)
    board = tv.Board(DAY, [_ski_row(0, "09:00", C.SKI_DEFAULT_LOCATION, False)], [], ski=True, days=days,
                     waitlist=[(DAY + timedelta(days=14), 2), (DAY + timedelta(days=15), 1)])
    page = tv_view.board_html(board, as_of="", now=MORNING)
    assert _red(page) == [*(skidays.line_words(d) for d in days[:3]), "+ 3 more days"]
    wait = words(page.split("<section class='tv-wait'")[1].split("</section>")[0].split(">", 1)[1])
    assert wait.startswith("Lessons requested (waitlist):")
    assert wait == "Lessons requested (waitlist): Sat Dec 26 · 2 lessons · Sun Dec 27 · 1 lesson"


def test_the_ski_board_groups_lessons_by_start_and_place_and_twelve_in_four_groups_fit_one_page():
    rows = []
    for g, (start, where, offsite) in enumerate([("09:00", C.SKI_DEFAULT_LOCATION, False), ("09:00", "Canyons", True),
                                                 ("12:30", C.SKI_DEFAULT_LOCATION, False),
                                                 ("12:30", "Deer Valley", True)]):
        rows += [_ski_row(3 * g + k, start, where, offsite) for k in range(3)]
    board = tv.Board(DAY, rows, [], ski=True, days=_days(6), total=12,
                     waitlist=[(DAY + timedelta(days=14), 2), (DAY + timedelta(days=15), 1)])
    page = tv_view.board_html(board, as_of="", now=MORNING)
    parts = sections(page)
    assert len(parts) == 1 and "class='tv-rest" not in page  # every lesson, both bands, one page
    heads = [words(h) for h in re.findall(r"<div class='tv-group[^']*'[^>]*>(.*?)</div>", page)]
    assert [h.split(" Offsite")[0] for h in heads] == [
        f"9:00 AM · {C.SKI_DEFAULT_LOCATION}", "9:00 AM · Canyons", f"12:30 PM · {C.SKI_DEFAULT_LOCATION}",
        "12:30 PM · Deer Valley"]
    lines = re.findall(r"<div class='tv-row tv-line", page)
    assert len(lines) == 12
    assert "9:00 AM" not in words(parts[0].split("tv-row tv-line", 1)[1].split("</div></div>")[0])  # no time again
    assert tv.HEAD_UNITS < tv.LINE_UNITS < tv.ROW_UNITS  # a heading and a one-line row weigh less than a row


def test_a_busy_ski_day_of_twelve_lessons_in_eight_groups_still_fits_one_page():
    """A day like the sample's busiest: three lessons nobody teaches, each its own group, and nine more in five, under a
    full red band (a day at Deer Valley, 70 characters, one line on the narrowest board that pages) and a waitlist of
    three days and "+ 1 more day" (one line across the board): every lesson on one page, nothing summed up."""
    nobody = dict(instructors=[], needs=True, staffing=tv.NEEDS_INSTRUCTOR)
    rows = [_ski_row(0, "09:00", "Deer Valley", True, **nobody),
            _ski_row(1, "09:30", C.SKI_DEFAULT_LOCATION, False, **nobody),
            _ski_row(2, "13:00", C.SKI_DEFAULT_LOCATION, False, **nobody)]
    for i, (start, where, offsite) in enumerate([("09:00", C.SKI_DEFAULT_LOCATION, False),
                                                 ("09:30", C.SKI_DEFAULT_LOCATION, False),
                                                 ("09:30", C.SKI_DEFAULT_LOCATION, False),
                                                 ("09:30", "Canyons", True)] + [("13:00", C.SKI_DEFAULT_LOCATION,
                                                                                 False)] * 4 + [
                                                    ("13:00", "Deer Valley", True)], start=3):
        rows.append(_ski_row(i, start, where, offsite))
    days = [skidays.DayLine(DAY + timedelta(days=d), 3, {"AM": 2, "PM": 1}, {"DV": 1}, ("a", "b", "c"), 0)
            for d in range(1, 9)]
    assert len(skidays.line_words(days[0])) == 70
    waitlist = [(DAY + timedelta(days=d), 2) for d in (3, 9, 13, 20)]
    board = tv.Board(DAY, rows, [], ski=True, days=days, total=12, waitlist=waitlist)
    assert len(tv.lineup(rows)) == 8
    page = tv_view.board_html(board, as_of="", now=MORNING)
    assert len(sections(page)) == 1 and "class='tv-rest" not in page
    assert len(re.findall(r"<div class='tv-row tv-line", page)) == 12
    assert "Lessons requested (waitlist):" in words(page) and "+ 5 more days" in words(page)


def test_lessons_nobody_teaches_lead_the_ski_board_in_their_own_look():
    rows = [_ski_row(0, "09:00", C.SKI_DEFAULT_LOCATION, False),
            _ski_row(1, "12:30", "Canyons", True, instructors=[], needs=True, staffing=tv.NEEDS_INSTRUCTOR)]
    page = tv_view.board_html(tv.Board(DAY, rows, rows[1:], ski=True, total=2), as_of="", now=MORNING)
    first = re.search(r"<div class='tv-group([^']*)'", page)
    assert first and "needs" in first.group(1)
    assert "Needs an instructor" in words(page)


# ---------------------------------------------------------------------------
# g) The chooser for "View as: Display (TV board)"
# ---------------------------------------------------------------------------
class _FakeSt:
    def __init__(self, url: str, picked: list[str]):
        self.context = SimpleNamespace(url=url, headers={})
        self.picked, self.drawn = picked, []

    def get_option(self, name):
        return ""

    def multiselect(self, label, options, **kw):
        self.drawn.append(("multiselect", label, list(options)))
        return self.picked

    def link_button(self, label, url, **kw):
        self.drawn.append(("link_button", label, url))

    def code(self, body, **kw):
        self.drawn.append(("code", body))

    def caption(self, body, **kw):
        self.drawn.append(("caption", body))


def test_the_chooser_opens_each_board_and_shows_its_full_address(monkeypatch):
    fake = _FakeSt("https://roundup.example.org/?as=display", [])
    monkeypatch.setattr(tv_view, "st", fake)
    tv_view.chooser(None)
    links = [(x[1], x[2]) for x in fake.drawn if x[0] == "link_button"]
    assert links == [("Open the lobby board", "https://roundup.example.org/?board=tv"),
                     ("Open the ski board", "https://roundup.example.org/?board=ski-tv")]
    codes = [x[1] for x in fake.drawn if x[0] == "code"]
    assert codes == ["https://roundup.example.org/?board=tv", "https://roundup.example.org/?board=ski-tv"]
    assert ("caption", "Open it in the TV's browser and press F11 for full screen.") in fake.drawn
    [pick] = [x for x in fake.drawn if x[0] == "multiselect"]
    assert pick[1] == "Only these programs" and "equestrian" in pick[2] and "lodge" not in pick[2]

    some = _FakeSt("https://roundup.example.org/?as=display", ["equestrian", "rec"])
    monkeypatch.setattr(tv_view, "st", some)
    tv_view.chooser(None)
    assert ("link_button", "Open the lobby board",
            "https://roundup.example.org/?board=tv&programs=equestrian,rec") in some.drawn


def test_view_as_display_shows_the_chooser_under_view_as(monkeypatch):
    """View as: Display (TV board) shows the board, and under View as the chooser: a button for each board and both
    addresses to copy (no more address pieces to type)."""
    from .test_pages import errors, run_page
    at = run_page(monkeypatch, "home", C.DISPLAY_ROLE)
    assert errors(at) == []
    buttons = [b.proto.label for b in at.sidebar.get("link_button")]
    assert buttons == [tv_view.LOBBY_BUTTON, tv_view.SKI_BUTTON]
    codes = [c.value for c in at.sidebar.code]
    assert len(codes) == 2 and codes[0].endswith("?board=tv") and codes[1].endswith("?board=ski-tv")
    assert tv_view.CHOOSER_TIP in [c.value for c in at.sidebar.caption]
    assert "`?board=tv`" not in " ".join(c.value for c in at.sidebar.caption)


def test_with_no_address_from_streamlit_the_chooser_uses_the_host_it_was_opened_at(monkeypatch):
    fake = _FakeSt("", [])
    fake.context = SimpleNamespace(url="", headers={"host": "localhost:9971"})
    monkeypatch.setattr(tv_view, "st", fake)
    assert tv_view.app_address() == "http://localhost:9971/"


# ---------------------------------------------------------------------------
# h) One clock
# ---------------------------------------------------------------------------
def test_the_board_page_hides_the_top_bars_clock():
    for kiosk in (True, False):
        css = tv_view.page_css(kiosk)
        assert re.search(r"#rb-brand \.rb-now \{\{? ?display: none !important; ?\}", css), kiosk
