"""The Ski & Snowboard board on Program schedules (roundup/views/programs.py, view_ski): who opens where, the Calendar
tab only once the team's calendar is connected, the Day's strip and its half days' free counts, Find someone on every
lesson that needs an instructor, the Week in words, Volunteer shifts as seats, and the phone's Day by morning and
afternoon.

Invented data only. Page tests run the committed sample with data/raw/ pointed at an empty folder and Utah's clock
pinned to Mon Dec 7, 2026 (the sample's ski sheet covers Mon Dec 7 to Sun Dec 20, 2026). The sample's Tue Dec 8 has
three lessons with no instructor and volunteer spots short.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, skidays, ui
from roundup.views import assign, programs

from .test_pages import errors, run_page

NOW = datetime(2026, 12, 7, 9, 0)  # Mon Dec 7, 2026: the first day of the sample's ski sheet
DAY = "2026-12-07"
NEED_DAY = date(2026, 12, 8)       # three lessons with no instructor, volunteer spots short
PM, LEAD = "Program manager", "Leadership"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _ski(monkeypatch, role: str = PM, tab: str | None = None, day: str = DAY):
    query = {"cal": "ski", "day": day, **({"tab": tab} if tab else {})}
    at = run_page(monkeypatch, "programs", role, query)
    assert errors(at) == []
    return at


def _tab(at, label: str):
    return next(t for t in at.tabs if t.label == label)


def _qp(at, key: str):
    value = at.query_params.get(key)
    return value[0] if isinstance(value, list) else value


def _plain(text: str) -> str:
    return html.unescape(text).replace("\u00a0", " ").replace("\u2060", "").replace("\u200b", "")


def _popovers(block) -> list[str]:
    return [p.proto.popover.label for p in block.get("popover")]


def _ctx(snap, role: str = PM, day: date = NEED_DAY) -> ui.Context:
    return ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(role=role), day)


# ---------------------------------------------------------------------------
# (a) Who opens where
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", [LEAD, PM, "Lodge & operations", "Staff member", "Volunteer"])
def test_everyone_opens_on_day(monkeypatch, role):
    at = _ski(monkeypatch, role)
    assert at.session_state["prog_tab_ski"] == "Day" and _qp(at, "tab") is None


def test_the_volunteer_team_opens_on_volunteer_shifts(monkeypatch):
    at = _ski(monkeypatch, "Volunteer team")
    assert at.session_state["prog_tab_ski"] == "Volunteer shifts" and _qp(at, "tab") is None
    assert "this week" in _plain(" ".join(m.value for m in _tab(at, "Volunteer shifts").markdown))


def test_an_address_naming_a_tab_still_wins(monkeypatch):
    at = _ski(monkeypatch, LEAD, tab="audit")
    assert at.session_state["prog_tab_ski"] == "Audit" and _qp(at, "tab") == "audit"
    at = _ski(monkeypatch, "Volunteer team", tab="day")
    assert at.session_state["prog_tab_ski"] == "Day" and _qp(at, "tab") == "day"


# ---------------------------------------------------------------------------
# (b) The Calendar tab, once the team's calendar is connected
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", [LEAD, PM, "Lodge & operations"])
def test_no_calendar_tab_until_the_ski_calendar_is_connected(monkeypatch, role):
    assert not programs.ski_calendar_connected()  # nac.skiboard isn't shared with Roundup yet
    at = _ski(monkeypatch, role, tab="calendar")
    assert "Calendar" not in [t.label for t in at.tabs]
    assert at.session_state["prog_tab_ski"] == "Day" and _qp(at, "tab") is None  # the address opens Day


def test_the_calendar_tab_shows_once_connected(monkeypatch):
    monkeypatch.setattr(C, "SKI_CALENDAR_SHARED", True)
    assert programs.ski_calendar_connected()
    at = _ski(monkeypatch, PM, tab="calendar")
    assert "Calendar" in [t.label for t in at.tabs] and at.session_state["prog_tab_ski"] == "Calendar"
    staff = _ski(monkeypatch, "Staff member")
    assert "Calendar" not in [t.label for t in staff.tabs]  # a planner's tab only


# ---------------------------------------------------------------------------
# (c) The Day's strip and its half days' free counts
# ---------------------------------------------------------------------------
def test_the_strip_says_need_an_instructor_and_volunteer_spots_short(monkeypatch, sample_snapshot):
    s = programs.ski_shortfalls(_ctx(sample_snapshot), NEED_DAY)
    n, short = len(s["no_instructor"]), int(s["vol_short"]["short"].sum())
    assert n == 3 and short > 0
    at = _ski(monkeypatch, tab="day", day=str(NEED_DAY))
    assert at.button(key=f"rb_strip_r_ski_{NEED_DAY}").label == "✕ 3 lessons need an instructor"
    spots = f"! {short} volunteer spot{'s' if short != 1 else ''} short"
    assert spots in _popovers(_tab(at, "Day"))
    assert not [b for b in _tab(at, "Day").button if "has no instructor" in b.label]
    # A volunteer gets the count, never the list.
    vol = _ski(monkeypatch, "Volunteer", day=str(NEED_DAY))
    day = _tab(vol, "Day")
    assert spots not in _popovers(day)
    assert any(spots in _plain(m.value) for m in day.markdown)


def test_one_lesson_reads_needs():
    assert programs._pill(1, "need an instructor", red=True, one="needs an instructor").endswith(
        "<b>1</b> needs an instructor</span>")


def test_the_days_need_an_instructor_count_is_red_never_orange(monkeypatch):
    """✕ red is for No instructor only; orange (rb-stat-alert) means people short."""
    pill = programs._pill(3, "need an instructor", red=True)
    assert "rb-stat-red" in pill and "rb-stat-alert" not in pill and pill.count("✕") == 1
    assert "rb-stat-red" not in programs._pill(0, "need an instructor", red=True)  # nothing short: quiet
    assert ".rb-stat.rb-stat-red" in programs.SKI_CSS and "--st-no_instructor-border" in programs.SKI_CSS
    at = _ski(monkeypatch, tab="day", day=str(NEED_DAY))
    stats = [m.value for m in _tab(at, "Day").markdown if "rb-stats" in m.value]
    need = [p for p in re.findall(r"<span class='rb-stat[^']*'>.*?</span>", stats[0]) if "need" in p]
    assert need and "rb-stat-red" in need[0] and "rb-stat-alert" not in need[0]


def test_each_half_day_says_how_many_instructors_are_free_to_planners_only(monkeypatch):
    assert programs.free_words(4, 2) == "4 instructors free\u00a0· 2 on call"
    assert programs.free_words(1, 0) == "1 instructor free"
    assert programs.free_words(0, 0) == "No instructors free"
    at = _ski(monkeypatch, tab="day", day=str(NEED_DAY))
    board = next(m.value for m in _tab(at, "Day").markdown if "rb-halves" in m.value)
    subs = re.findall(r"<span class='rb-th-sub'>([^<]*)</span>", board)
    assert len(subs) == 2 and all(re.fullmatch(r"(\d+ instructors? free(\u00a0· \d+ on call)?|No instructors free)",
                                               html.unescape(x)) for x in subs), subs
    assert "volunteer" not in " ".join(subs).lower()
    for role in ("Staff member", "Volunteer"):
        board = next(m.value for m in _tab(_ski(monkeypatch, role, day=str(NEED_DAY)), "Day").markdown
                     if "rb-halves" in m.value)
        assert "rb-th-sub" not in board


def test_the_day_board_grows_with_the_page():
    assert ".rb-board-wrap.rb-halves { max-height:none; }" in programs.SKI_CSS  # no scroll box inside the page


# ---------------------------------------------------------------------------
# (e) Find someone on every lesson that needs an instructor
# ---------------------------------------------------------------------------
def test_a_find_someone_button_on_every_lesson_with_no_instructor(monkeypatch, sample_snapshot):
    ctx = _ctx(sample_snapshot)
    lessons = programs.ski_lessons(ctx)
    need = lessons[(pd.to_datetime(lessons["day"]).dt.date == NEED_DAY)
                   & lessons[skidays.NEED].isin([skidays.NONE, skidays.DRAFT])]
    found = programs.ski_to_find(ctx, NEED_DAY)
    assert sorted(x["event_id"] for x in found) == sorted(need["event_id"]) and len(found) == 3
    assert [x["start"] for x in found] == sorted(x["start"] for x in found)  # soonest first
    for x in found:
        assert re.match(r"\d{1,2}:\d\d [AP]M · ", x["words"]), x["words"]
        assert not re.search(r"\b(DV|PCMR|SB)\b", x["words"]), x["words"]  # a resort by name, never its code
    at = _ski(monkeypatch, tab="day", day=str(NEED_DAY))
    day = _tab(at, "Day")
    finds = [b for b in day.button if b.label == "Find someone"]
    assert [b.key for b in finds] == [f"ski_find_{NEED_DAY}_{i}" for i in range(3)]
    assert "Need an instructor · Tue Dec 8" in _plain(" ".join(m.value for m in day.markdown))
    finds[1].click().run()
    assert errors(at) == []
    shown = at.session_state[assign.ASSIGN]  # Fill this booking, over Program schedules
    assert shown["event_id"] == found[1]["event_id"] and shown["kind"] == "staff" and shown["page"] == "programs"


def test_find_someone_assigns_the_best_fit_in_place_and_says_write_it_on_the_sheet(monkeypatch, sample_snapshot):
    """Find someone opens Fill this booking over the board: its best fit comes from the lesson's Who could cover lists,
    Assign and publish puts them on it right there, the done line says to write it on the ski sheet too, and the lesson
    leaves the list of lessons that need an instructor."""
    from roundup import store
    from roundup.views import fill
    at = _ski(monkeypatch, tab="day", day=str(NEED_DAY))
    found = programs.ski_to_find(_ctx(sample_snapshot), NEED_DAY)
    [b for b in _tab(at, "Day").button if b.label == "Find someone"][0].click().run()
    assert errors(at) == []
    [box] = list(at.get("dialog"))
    go = [b for b in box.button if b.label == "Assign and publish"]
    assert go and not go[0].disabled
    db = at.session_state["_rb_store_sample"]
    go[0].click().run()
    assert errors(at) == []
    row = db.rows("assignments").iloc[-1]
    assert (row["event_id"], row["kind"], row["status"]) == (found[0]["event_id"], "staff", store.PUBLISHED)
    [box] = list(at.get("dialog"))
    said = _plain(" ".join(m.value for m in box.markdown))
    assert re.search(r"✓ (Done|Filled)", said) and said.count(fill.SKI_TAIL) == 1, said
    at.run()  # the pop-up reran on its own; the page's next run draws the board again
    assert errors(at) == []
    left = [b for b in _tab(at, "Day").button if b.label == "Find someone"]
    assert len(left) == len(found) - 1  # filled: no longer a lesson that needs an instructor


@pytest.mark.parametrize("role", ["Staff member", "Volunteer"])
def test_no_find_someone_for_a_role_that_doesnt_plan(monkeypatch, role):
    at = _ski(monkeypatch, role, day=str(NEED_DAY))
    assert not [b for b in _tab(at, "Day").button if b.label == "Find someone"]


def test_never_find_someone_or_free_counts_at_the_front_desk(sample_snapshot):
    ctx = _ctx(sample_snapshot, LEAD)
    assert programs._planner_tools(ctx, "") and programs._planner_tools(ctx, "home")
    assert not programs._planner_tools(ctx, programs.FRONT_DESK_KEY)
    assert programs.FRONT_DESK_KEY == "desk"  # views/front_desk.py's key


def test_a_day_with_nothing_short_has_no_find_list(monkeypatch, sample_snapshot):
    assert programs.ski_to_find(_ctx(sample_snapshot), date.fromisoformat(DAY)) == []
    at = _ski(monkeypatch, tab="day", day=DAY)
    assert not [b for b in _tab(at, "Day").button if b.label == "Find someone"]


# ---------------------------------------------------------------------------
# (g) The Week in words
# ---------------------------------------------------------------------------
def test_week_cells_read_in_words():
    words = programs.week_cell_words
    assert words({"lessons": {"a", "b"}}) == "2 lessons"
    assert words({"lessons": {"a"}, "trainings": {"t"}}) == "1 lesson\u00a0· Training"
    assert words({"on_call": True}) == "On call"
    assert words({"shift": True}) == "On shift"
    assert words({"off": {"AM", "PM"}}) == "Off"
    assert words({"lessons": {"a"}, "off": {"PM"}}) == "1 lesson\u00a0· Off PM"


def test_the_week_board_says_lessons_on_call_and_off(monkeypatch):
    at = _ski(monkeypatch, tab="week")
    board = next(m.value for m in _tab(at, "Week").markdown if "rb-skiweek" in m.value)
    seen = _plain(re.sub(r"<span class='rb-sr'>.*?</span>", "", board))
    assert re.search(r"\b\d+ lessons?\b", seen)
    assert "On call" in seen and "Off" in seen
    assert re.search(r"✕ \d+ needs? an instructor", seen)
    assert not re.search(r">\s*(L|OC|F)\s*<", board)  # no codes left from the old cells
    # Salesforce with bookings the sheet doesn't show is a check (ⓘ, dashed), never a conflict.
    assert "rb-sync-check" in board and "rb-sync-alert" not in board and "ⓘ" in seen


# ---------------------------------------------------------------------------
# Volunteer shifts as seats
# ---------------------------------------------------------------------------
def test_seats_are_filled_first_and_counted():
    assert programs.seats(2, 3) == "●●○"
    assert programs.seats(0, 2) == "○○"
    assert programs.seats(5, 3) == "●●●"
    assert programs.seats(1, programs.SEATS_SHOWN + 1) == ""  # past that, the count alone
    cell = programs._fill_cell(2, 3)
    assert "●●○" in cell and "aria-hidden='true'" in cell and "2\u00a0of\u00a03" in cell and "! 1 short" in cell
    assert "full" in programs._fill_cell(3, 3)


def test_volunteer_shifts_lists_short_shifts_first(monkeypatch):
    at = _ski(monkeypatch, tab="volunteer-shifts")
    board = next(m.value for m in _tab(at, "Volunteer shifts").markdown if "rb-seats" in m.value)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", board.split("<tbody>", 1)[-1], re.S)
    short = [sum(int(n) for n in re.findall(r"! (\d+) short", r)) for r in rows]
    assert short and short == sorted(short, reverse=True) and short[0] > 0
    assert not re.search(r"[A-Z][a-z]+ [A-Z]\.", _plain(re.sub(r"<[^>]+>", " ", board)))  # counted, never named


# ---------------------------------------------------------------------------
# A phone
# ---------------------------------------------------------------------------
def test_on_a_phone_the_day_is_morning_then_afternoon_and_no_tv_link(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = _ski(monkeypatch, tab="day", day=str(NEED_DAY))
    day = _tab(at, "Day")
    text = _plain(" ".join(m.value for m in day.markdown))
    assert text.index("Morning · 9:00 AM") < text.index("Afternoon · 12:30 PM")
    boards = [m.value for m in day.markdown if "rb-halves" in m.value]
    assert len(boards) == 2
    # Each half's lessons that need an instructor come first, before Salesforce's count.
    for b in boards:
        names = re.findall(r"<th scope='row' class='rb-name'>(.*?)</th>", b, re.S)
        assert names and "No instructor" in _plain(names[0]), names[:3]
    assert not [b for b in at.get("link_button") if "board=ski-tv" in str(b.proto.url)]


def test_on_a_phone_at_the_front_desk_the_red_row_comes_first(monkeypatch):
    """Today, for a role that checks people in, the board stays one row a person (each check-in once); on a phone its
    ✕ No instructor row still comes before Salesforce's count."""
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 7, 0))
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = _ski(monkeypatch, LEAD, tab="day", day=str(NEED_DAY))
    boards = [m.value for m in _tab(at, "Day").markdown if "rb-halves" in m.value]
    assert len(boards) == 1  # the desk's board, not the two half-day boards
    names = [_plain(n) for n in re.findall(r"<th scope='row' class='rb-name'>(.*?)</th>", boards[0], re.S)]
    assert "No instructor" in names[0], names[:3]
    assert any("Booked in Salesforce" in n for n in names[1:])


def test_on_a_computer_the_tv_link_shows(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: False)
    at = _ski(monkeypatch, tab="day")
    assert [b for b in at.get("link_button") if "board=ski-tv" in str(b.proto.url)]


# ---------------------------------------------------------------------------
# L10: each lesson on the Day board says its type in words, as Ski lessons does
# ---------------------------------------------------------------------------
def test_the_day_board_says_each_lessons_type_in_words_as_ski_lessons_does(sample_snapshot):
    ctx = _ctx(sample_snapshot)
    by_section: dict[str, tuple[dict, dict]] = {}
    for r in skidays.lesson_rows(sample_snapshot.ski_rows).to_dict("records"):
        ev = ctx.by_id.get(str(r["event_id"]))
        if ev is not None and ev["event_type"] == "individual lesson" and ev["status"] != "cancelled":
            by_section.setdefault(str(r.get("section") or "").casefold(), (r, ev))
    assert "single" in by_section  # the sample's sheet has private lessons
    for section, (r, ev) in by_section.items():
        label = programs.ski_label(ev, ctx)
        cell = _plain(programs._ski_cell(ev, ctx, set()))
        assert label.startswith(skidays.lesson_words(r, ev.get("booked"))) and label in cell, (section, label)
        assert not re.search(r"\b(Single|Priority Booking)\b", cell), cell  # the sheet's section names stay off it
    assert programs.ski_label(by_section["single"][1], ctx).startswith("Private lesson · ")
    # The Need an instructor list above the board says each lesson the same way.
    found = programs.ski_to_find(ctx, NEED_DAY)
    assert found
    for x in found:
        assert programs.ski_label(ctx.by_id[x["event_id"]], ctx) in x["words"], x["words"]
    # Anything not on the sheet keeps its own title.
    assert programs.ski_label({"event_id": "not-on-the-sheet", "title": "CE training"}, ctx) == "CE training"
    assert skidays.lesson_label({"section": "Session"}, "Session lesson", 3) == "Group lesson · 3 participants"
    assert skidays.lesson_label({"section": "Single", "initials": "R.B."}) == "Private lesson · R.B."
    assert skidays.lesson_label({}, "Ski lesson · N.H.") == "Ski lesson · N.H."  # a sheet from before Wave 4
