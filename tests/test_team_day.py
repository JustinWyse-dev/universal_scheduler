"""roundup/views/team_day.py: one program's instructors as lanes across the day, the lessons nobody teaches on top.
Invented data only.

The ✕ row sits inside the grid; every bar holds the longest of its words that fits and opens Details; each person's
shift, on call and time off are drawn on their lane (time off never with its entry's words or a reason); a navy line
marks now on today only; Needs you today's numbers pin their bars and the chip filter dims the rest; a tall team scrolls
inside its box; volunteers are counted, never named."""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from .conftest import ev, events, person, staff_df
from roundup import assistant, config as C
from roundup import planning, rules, ui
from roundup.store import Store
from roundup.views import day_panel, team_day

PM = "Program manager"
DAY = date(2026, 12, 9)
D = "2026-12-09"
NEXT = "2026-12-10"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def _staff(extra: int = 0):
    people = [person("pat", name="Pat Example"), person("kim", name="Kim Invented"), person("lee", name="Lee Sample"),
              person("ola", name="Ola Shiftly"), person("sam", name="Sam Oncall"),
              person("val", role="volunteer", name="Val Helper", hourly=False)]
    people += [person(f"p{i:02d}", name=f"Extra Person{i:02d}") for i in range(extra)]
    return staff_df(*people)


def _events(extra: int = 0):
    """Pat's morning group (a volunteer helps), Kim's afternoon group, Lee's noon group and afternoon off (its entry
    names a reason), Ola's shift with nothing in it, Sam on call all day, and a cycling lesson nobody teaches."""
    rows = [
        ev("AR - Morning Group", start=f"{D} 09:00", end=f"{D} 11:00", staff=["pat", "val"], event_id="morning"),
        ev("AR - Afternoon Group", start=f"{D} 13:00", end=f"{D} 14:30", staff=["kim"], event_id="afternoon"),
        ev("AR - Noon Group", start=f"{D} 12:00", end=f"{D} 13:00", staff=["lee"], event_id="noon"),
        ev("Lee Sample OFF (dentist)", start=f"{D} 13:00", end=f"{D} 17:00", event_type="time off", staff=["lee"],
           event_id="off"),
        ev("Ola shift", start=f"{D} 08:00", end=f"{D} 14:30", event_type="staff shift", staff=["ola"],
           event_id="shift"),
        ev("Sam on call", start=f"{D} 00:00", end=f"{NEXT} 00:00", all_day=True, event_type="on call",
           staff=["sam"], event_id="oncall"),
        ev("CY - Cycling", start=f"{D} 14:15", end=f"{D} 15:30", event_type="session", staff=[], event_id="cycling",
           code="CY"),
    ]
    rows += [ev(f"AR - Extra {i:02d}", start=f"{D} 10:00", end=f"{D} 11:00", staff=[f"p{i:02d}"],
                event_id=f"x{i:02d}") for i in range(extra)]
    return events(*rows)


def _ctx(extra: int = 0, violations: pd.DataFrame | None = None, role: str = PM) -> ui.Context:
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    plans = planning.Plans.from_store(db)
    staff = _staff(extra)
    snap = SimpleNamespace(events=planning.merge(_events(extra), plans, staff), staff=staff, mode="sample",
                           window=(None, None))
    view = ui.View(role=role, staff_id="", staff_name="", departments=[])
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS) if violations is None
                      else violations, attention=pd.DataFrame(), view=view, default_day=DAY, store=db, plans=plans)


def _lesson(ctx) -> dict:
    return dict(ctx.by_id["cycling"])


def _html(ctx, people=("pat", "kim", "lee", "ola", "sam"), lessons=None, **kw) -> str:
    lessons = [_lesson(ctx)] if lessons is None else lessons
    markup, _ = team_day.html_of(ctx, DAY, program="Recreation", people=list(people), volunteers=kw.pop("volunteers", 1),
                                 lessons=lessons, off=kw.pop("off", 0), **kw)
    return markup


def _text(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", markup)).replace("\u00a0", " ").replace("\u2060", "")


def _opens(markup: str) -> list[list[str]]:
    return [json.loads(html.unescape(p))["ids"] for p in re.findall(r'data-rb-open="([^"]*)"', markup)]


def _bars(markup: str) -> list[str]:
    """Each bar's opening tag."""
    return re.findall(r'<button type="button" class="rb-dp-bar[^"]*"[^>]*>', markup)


def _bar_of(markup: str, event_id: str) -> str:
    for m in re.finditer(r'(<button type="button" class="rb-dp-bar[^"]*"[^>]*>)(.*?)</button>', markup):
        if [event_id] in _opens(m.group(1)):
            return m.group(0)
    raise AssertionError(f"no bar for {event_id}")


def _person_lab(markup: str, name: str) -> str:
    # The name, then its role and hours (Wave 16), then its most useful fact.
    m = re.search(rf'<div class="rb-dp-lab[^"]*"[^>]*><button type="button" class="rb-who"[^>]*>{re.escape(name)}'
                  r'</button>(?:(?!rb-dp-lab).)*?<span class="rb-td-fact">(.*?)</span>', markup)
    assert m, name
    return html.unescape(m.group(1)).replace("\u00a0", " ").replace("\u2060", "")


# a. the pure helpers ------------------------------------------------------------------------------------------
def _row(blocks=(), all_day=(), off=()):
    return assistant.Row("x", "X", "instructor", "Recreation", DAY, blocks=list(blocks), all_day=list(all_day),
                         off=list(off))


def _b(eid, start, end, kind="day group", optional=False):
    return assistant.Block(eid, eid, pd.Timestamp(f"{D} {start}"), pd.Timestamp(f"{D} {end}"), "other", kind,
                           optional=optional)


def test_shifts_on_call_and_an_open_shift():
    shift = _b("s", "08:00", "12:00", "staff shift")
    group = _b("g", "09:00", "10:00")
    later = _b("l", "13:00", "14:00")
    assert assistant.shifts(_row([shift, group])) == [shift]
    assert assistant.open_shift(_row([shift, later]))           # nothing inside the shift
    assert not assistant.open_shift(_row([shift, group]))       # a group in it: assigned
    assert assistant.open_shift(_row([shift, _b("m", "09:00", "10:00", "meeting")]))  # a meeting isn't a lesson
    assert assistant.open_shift(_row([shift, _b("o", "09:00", "10:00", optional=True)]))
    assert not assistant.open_shift(_row([group]))              # no shift, nothing open
    all_day = assistant.Block("oc", "On call", pd.Timestamp(D), pd.Timestamp(NEXT), "other", "on call")
    assert assistant.on_call(_row(all_day=[all_day])) == [(pd.Timestamp(D), pd.Timestamp(NEXT))]
    timed = _b("t", "13:00", "17:00", "on call")
    assert assistant.on_call(_row([timed])) == [(timed.start, timed.end)]
    assert assistant.on_call(_row([group], [assistant.Block("d", "MOD", pd.Timestamp(D), pd.Timestamp(NEXT), "other",
                                                             "MOD")])) == []


# b. the ✕ row -------------------------------------------------------------------------------------------------
def test_the_lessons_nobody_teaches_are_the_first_row_inside_the_grid():
    ctx = _ctx()
    markup = _html(ctx)
    grid = markup[markup.index('class="rb-dp-box'):]
    first_lab = re.search(r'<div class="rb-dp-lab[^"]*"[^>]*>(.*?)</div>', grid).group(1)
    # The gap row is "Open" (Wave 16), as Open needs says it, and says what it holds.
    assert team_day.NEEDS_HEAD == "Open"
    assert "Open" in _text(first_lab) and "1 needs an instructor" in _text(first_lab)
    assert "rb-st-no_instructor" in first_lab
    assert 'grid-row:2;' in re.search(r'<div class="rb-dp-lab[^"]*"([^>]*)>', grid).group(1)
    bar = _bar_of(markup, "cycling")
    assert "rb-st-no_instructor" in bar
    label = html.unescape(re.search(r'aria-label="([^"]*)"', bar).group(1))
    # Home's pictures name the program (readiness.named_title): "CY - Cycling" says "Cycling", once.
    assert label == f"✕ No instructor: Cycling, {rules.fmt_range(pd.Timestamp(f'{D} 14:15'), pd.Timestamp(f'{D} 15:30'))}"
    assert "✕ Cycling 2:15 PM" in html.unescape(bar)
    none = _html(ctx, lessons=[])
    assert "1 needs an instructor" not in _text(none) and "rb-td-need" not in none
    assert ["cycling"] not in _opens(none)


def test_the_row_shows_even_when_nobody_works():
    ctx = _ctx()
    markup = _html(ctx, people=[])
    words = _text(markup)
    assert "1 needs an instructor" in words and ["cycling"] in _opens(markup)
    assert words.index("1 needs an instructor") < words.index("Nobody on the Recreation staff has time")
    empty = _html(ctx, people=[], lessons=[])
    assert "rb-dp-box" not in empty and "Nobody on the Recreation staff has time on the shared calendars on Wed Dec 9." \
        in _text(empty)


# c, d. a person's row -------------------------------------------------------------------------------------------
def test_on_shift_with_nothing_in_it_reads_open():
    markup = _html(_ctx())
    # One short line under the name (Wave 23 recheck); its full words are its hover text and spoken words.
    assert _person_lab(markup, "Ola Shiftly") == "8–2:30"
    assert "On shift 8:00 AM–2:30 PM · nothing assigned: open" in html.unescape(markup).replace("\u00a0", " ")
    assert 'class="rb-td-shift"' in markup
    assert ["shift"] not in _opens(markup.split('class="rb-who"')[0])  # a band, not a bar


def test_back_to_back_shifts_read_as_one_span():
    two = [_b("a", "12:30", "16:30", "staff shift"), _b("b", "16:30", "17:15", "staff shift")]
    assert team_day.fact(_row(two)) == "On shift 12:30 PM–5:15 PM · nothing assigned: open"
    apart = [_b("a", "08:00", "10:00", "staff shift"), _b("b", "13:00", "15:00", "staff shift"),
             _b("g", "13:30", "14:00")]
    assert team_day.fact(_row(apart)) == "On shift 8:00 AM–10:00 AM, 1:00 PM–3:00 PM · nothing assigned: open"
    assert team_day.fact(_row([_b("a", "08:00", "10:00", "staff shift"), _b("g", "09:00", "09:30")])) == \
        "On shift 8:00 AM–10:00 AM"


def test_on_call_and_part_day_time_off():
    markup = _html(_ctx())
    assert _person_lab(markup, "Sam Oncall") == "On call"
    assert re.search(r'class="rb-td-oncall" style="grid-row:\d+;grid-column:2 / -1"', markup)
    assert _person_lab(markup, "Lee Sample") == "Off 1–5"
    block = re.search(r'<div class="rb-td-off[^"]*"[^>]*>.*?</div>', markup).group(0)
    assert "Time off" in _text(block)
    assert "dentist" not in markup and "OFF" not in markup  # never the entry's own words or a reason
    assert ["off"] not in _opens(markup)


# e. pins and only -----------------------------------------------------------------------------------------------
def test_a_pin_sits_on_its_bar_and_the_filter_dims_the_rest():
    ctx = _ctx()
    markup = _html(ctx, pins={"cycling": 1, "noon": 2})
    bar = _bar_of(markup, "cycling")
    assert re.search(r'<span class="rb-td-pin" aria-hidden="true">1</span>', bar)
    assert "Needs you today 1" in html.unescape(re.search(r'aria-label="([^"]*)"', bar).group(1))
    assert '<span class="rb-td-pin" aria-hidden="true">2</span>' in _bar_of(markup, "noon")
    assert "rb-td-pin" not in _bar_of(markup, "morning")
    dimmed = _html(ctx, only=frozenset({"noon"}))
    for eid in ("morning", "afternoon", "cycling"):
        bar = _bar_of(dimmed, eid)
        assert "rb-td-dim" in bar and "data-rb-open" in bar
    assert "rb-td-dim" not in _bar_of(dimmed, "noon")
    assert not re.search(r'class="rb-td-(shift|oncall|off)[^"]*rb-td-dim', dimmed)  # bands are never dimmed
    assert "rb-td-dim" not in _html(ctx)


# f. words that always fit ---------------------------------------------------------------------------------------
def test_the_step_classes_follow_the_words_length():
    assert team_day.bucket("✕ A") == 3 and team_day.bucket("abcd") == 4
    forty = "x" * 40
    assert team_day.bucket(forty) == 40 and team_day.bucket(forty + "x") == 48 and team_day.bucket("x" * 57) is None
    assert team_day.bucket("⚠︎") == 2  # a variation selector takes no room
    steps = team_day.word_steps("✓", "Archery · Morning Group", "10:30 AM", "? Not confirmed")
    # A named title also gives its program's name alone, so a short bar still says what it is ("✓ Archery"), then
    # the program's word alone (cp3a #34), and never a mark alone (Wave 23: a bar too narrow for any words shows its
    # color and outline, its words after it where the gap holds them).
    assert steps == ["✓ Archery · Morning Group 10:30 AM · ? Not confirmed", "✓ Archery · Morning Group 10:30 AM",
                     "✓ Archery · Morning Group", "✓ Archery 10:30 AM", "✓ Archery", "Archery"]
    classes = team_day.step_classes(steps)
    assert classes == ["rb-tw rb-tw-b56", "rb-tw rb-tw-b35 rb-tw-p56", "rb-tw rb-tw-b26 rb-tw-p35",
                       "rb-tw rb-tw-b18 rb-tw-p26", "rb-tw rb-tw-b9 rb-tw-p18", "rb-tw rb-tw-b7 rb-tw-p9"]
    assert team_day.word_steps("✓", "✎ Archery · Morning Group", "10:30 AM")[2:] == ["✓ ✎ Archery 10:30 AM",
                                                                                     "✓ ✎ Archery", "✎ Archery"]
    assert team_day.word_steps("✓", "Nordic", "10:30 AM") == ["✓ Nordic 10:30 AM", "✓ Nordic", "Nordic"]
    for mark in ("✓", "✕", "!", "?", "⚠︎ ✓"):  # never a mark alone, whatever the bar
        assert all(re.search(r"[^\W\d_]", s) for s in team_day.word_steps(mark, "Nordic", "10:30 AM"))
    # A week that isn't this one keeps its date together in the hours line ("Mon Dec 28" never splits).
    assert f"week of Mon{ui.NBSP}Dec{ui.NBSP}28" in team_day.hours_html(8.8, 41, "in the week of Mon Dec 28")
    assert team_day.word_steps("", "Staff meeting", "9:00 AM") == ["Staff meeting 9:00 AM", "Staff meeting"]
    # A longer title with no program in it lets its last words go, whole, down to two (never a word cut, never one).
    long_ = team_day.word_steps("✓", "Weekly Scheduling Meeting", "1:00 PM")
    assert long_[-2:] == ["✓ Weekly Scheduling", "Weekly Scheduling"] and "Weekly" not in long_
    # A problem's bar never drops its mark (Wave 23 recheck): its short steps are its status in words and its first
    # words led by the mark, down to one ("⚠︎ Weekly"), never the bare title.
    long_ = team_day.word_steps("⚠︎", "Weekly Scheduling Meeting", "1:00 PM", "Conflict")
    assert long_[-3:] == ["⚠︎ Weekly Scheduling", "⚠︎ Conflict", "⚠︎ Weekly"]
    assert all(s.startswith("⚠︎") for s in long_)
    for mark in ("✕", "!", "⚠︎", "✕ ⚠︎"):
        assert all(s.startswith(mark) for s in team_day.word_steps(mark, "Archery · Morning Group", "9:00 AM", "Conflict"))
    # The widths at which each step of that bar shows: from its own bucket's up to the longer step's.
    widths = [team_day.room_em(int(c.split("rb-tw-b")[1].split()[0])) for c in classes]
    assert widths == sorted(widths, reverse=True) and widths[-1] < 5
    assert team_day.step_classes(["x" * 60, "abc"]) == ["rb-tw rb-tw-x", "rb-tw rb-tw-b3"]
    # Each bucket shows its own steps from its width on, and hides the shorter step after one from the same width.
    for k in team_day.BUCKETS:
        rule = (f"@container (min-width: {team_day.room_em(k)}em) {{ .rb-tw.rb-tw-b{k} {{ display:inline; }} "
                f".rb-tw.rb-tw.rb-tw-p{k} {{ display:none; }} }}")
        assert rule in team_day.STEP_CSS
        assert team_day.room_em(k) >= k * team_day.EM_PER_CHAR
    assert "<" not in team_day.STEP_CSS + team_day.CSS


def test_a_bar_says_every_word_in_its_title_and_aria_label():
    ctx = _ctx()
    markup = _html(ctx)
    bar = _bar_of(markup, "morning")
    label = html.unescape(re.search(r'aria-label="([^"]*)"', bar).group(1))
    assert label.startswith("Archery · Morning Group, 9:00") and label == html.unescape(
        re.search(r'title="([^"]*)"', bar).group(1))
    shown = [html.unescape(s) for s in re.findall(r'<span class="rb-tw[^"]*">(.*?)</span>', bar)]
    assert shown[0].startswith("✓ Archery · Morning Group 9:00 AM") and shown[-3:] == ["✓ Archery 9:00 AM", "✓ Archery", "Archery"]
    assert "✓" not in shown  # never a mark alone
    assert "Ready" in label
    assert "white-space:nowrap" in team_day.STEP_CSS and "…" not in markup and "ellipsis" not in team_day.CSS


# g. a tall team -------------------------------------------------------------------------------------------------
def test_a_tall_team_folds_past_ten_and_never_scrolls_inside_its_box():
    """Wave 16: no scroll box. Past ROWS_SHOWN people the first ten, then one line that shows the rest in place."""
    assert team_day.ROWS_SHOWN == 10
    people = [f"p{i:02d}" for i in range(14)]
    drawn, more = team_day.folded(people, shown_all=False)
    assert drawn == people[:10] and more == 4
    assert team_day.folded(people, shown_all=True) == (people, 0)
    assert team_day.more_words(4) == "4 more working today · Show"
    ctx = _ctx(extra=12)
    tall = _html(ctx, people=[f"p{i:02d}" for i in range(12)])
    assert "rb-td-scroll" not in tall and "rb-td-scroll" not in team_day.CSS
    assert not hasattr(team_day, "SCROLL_AFTER")
    assert "overflow-y:auto" not in team_day.CSS and "overflow-x:scroll" not in team_day.CSS


def test_another_weeks_hours_and_another_days_lines_say_so():
    """The hours bar names the week it counts ('this week' only for Utah's this week), and the lines under the grid
    say 'that day' on a day that isn't today."""
    assert team_day.week_when(DAY, DAY) == "this week"
    assert team_day.week_when(date(2026, 12, 13), DAY) == "this week"  # its Sunday
    assert team_day.week_when(date(2026, 12, 16), DAY) == "in the week of Mon Dec 14"
    shown, said = team_day.hours_words(8.8, 41, team_day.week_when(date(2026, 12, 30), date(2026, 12, 23)))
    # Hours to the quarter in words, never a decimal (as a staff member's Home says them).
    assert shown == "8¾ of 41 h in the week of Mon Dec 28" and said == "8¾ of 41 hours in the week of Mon Dec 28"
    assert team_day.hours_words(22, 41) == ("22 of 41 h this week", "22 of 41 hours this week")
    assert "in the week of Mon Dec 28" in team_day.hours_html(3, None, "in the week of Mon Dec 28")
    assert team_day.more_words(4, "that day") == "4 more working that day · Show"
    assert team_day.seats_html(2, 3, "that day").startswith("Volunteers that day:")
    assert team_day.seats_html(2, 3).startswith("Volunteers today:")


# h. the now line ------------------------------------------------------------------------------------------------
def test_a_now_line_on_today_only(monkeypatch):
    from roundup import data
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 9, 10, 43))
    ctx = _ctx()
    markup = _html(ctx)
    line = re.search(r'<div class="rb-td-now"[^>]*>', markup).group(0)
    assert 'title="Now, 10:43 AM"' in line and "grid-column:12 / 13" in line  # 10:30 from 8 AM: the 11th quarter
    assert "navy line" not in _text(markup)  # no key line: what the now line means is in Help
    other = team_day.html_of(ctx, date(2026, 12, 10), program="Recreation", people=["pat"], volunteers=0,
                             lessons=[], off=0)[0]
    assert "rb-td-now" not in other and "navy line" not in _text(other)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 9, 21, 5))  # after the hours shown
    assert "rb-td-now" not in _html(ctx)


# i. volunteers --------------------------------------------------------------------------------------------------
def test_volunteers_are_counted_never_named():
    ctx = _ctx()
    markup = _html(ctx, people=["pat", "val", "kim"], volunteers=1, off=2)
    assert "Val" not in html.unescape(markup)
    words = _text(markup)
    assert "1 volunteer working" in words  # counted, never named (Wave 16: seats when the bookings ask for them)
    assert "2 on time off" in words and "rb-team-off" in markup


# the marks and looks ----------------------------------------------------------------------------------------------
def _hit(event_id: str) -> pd.DataFrame:
    return pd.DataFrame([{"key": "c1", "rule_id": "staff_double_booking", "rule": "Double-booked", "date": DAY,
                          "event_ids": (event_id,), "subject": "Kim Invented", "message": "m", "recommendation": "r",
                          "request_only": False, "severity": "conflict", "approved_by": "", "review_state": "",
                          "review_note": "", "reviewed_by": "", "reviewed_at": ""}], columns=rules.VIOLATION_COLUMNS)


def test_a_conflict_is_dashed_and_marked_and_no_key_line_explains_it():
    ctx = _ctx(violations=_hit("afternoon"))
    markup = _html(ctx)
    bar = _bar_of(markup, "afternoon")
    assert "rb-dp-conflict" in bar and "⚠︎ Archery · Afternoon Group" in html.unescape(bar)
    # Wave 23: no legend on the page (Help says what each mark means); each bar says its own in words.
    assert "rb-td-key" not in markup and "dotted: draft" not in _text(markup)
    assert not hasattr(team_day, "key_line")


def test_not_confirmed_shows_in_the_words_on_a_booking_still_to_come(monkeypatch):
    from roundup import data
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 9, 7, 0))
    ctx = _ctx()
    bar = html.unescape(_bar_of(_html(ctx), "morning"))
    assert "? Not confirmed" in re.search(r'title="([^"]*)"', bar).group(1)
    assert re.search(r'<span class="rb-tw[^"]*">[^<]*· \? Not confirmed</span>', bar)


def test_a_booking_someone_cant_make_is_muted_with_words(monkeypatch):
    ctx = _ctx()
    row = assistant.day_rows(ctx.snap.events, ctx.snap.staff, ctx.plans, DAY, ["kim"])[0]
    block = row.blocks[0]
    bar = team_day.lane_bar(ctx, block, True, "kim", at="", heading="Wed Dec 9", now=pd.Timestamp(f"{D} 07:00"))
    assert "rb-dp-cant" in bar and "Can't make it" in html.unescape(bar)


def test_a_role_that_doesnt_plan_gets_nothing():
    for role in ("Staff member", "Volunteer", C.DISPLAY_ROLE):
        assert team_day.html_of(_ctx(role=role), DAY, program="Recreation", people=["pat"], volunteers=0,
                                lessons=[], off=0) == ("", 0)


# draw in a page ---------------------------------------------------------------------------------------------------
def _draw_app():
    from datetime import date as _date
    from types import SimpleNamespace as _NS

    import pandas as _pd

    from tests.conftest import ev as _ev
    from tests.conftest import events as _events
    from tests.conftest import person as _person
    from tests.conftest import staff_df as _staff_df
    from roundup import config as _C
    from roundup import planning as _planning
    from roundup import rules as _rules
    from roundup import ui as _ui
    from roundup.store import Store as _Store
    from roundup.views import team_day as _td

    day = _date(2026, 12, 9)
    staff = _staff_df(_person("pat", name="Pat Example"), _person("kim", name="Kim Invented"))
    evs = _events(_ev("AR - Morning Group", start="2026-12-09 09:00", end="2026-12-09 11:00", staff=["pat"],
                      event_id="morning"),
                  _ev("CY - Cycling", start="2026-12-09 14:15", end="2026-12-09 15:30", staff=[], event_id="cycling",
                      event_type="session", code="CY"))
    db = _Store.open("sample", seed=_C.ROOT / "does-not-exist.json")
    plans = _planning.Plans.from_store(db)
    snap = _NS(events=_planning.merge(evs, plans, staff), staff=staff, mode="sample", window=(None, None))
    ctx = _ui.Context(snap=snap, violations=_pd.DataFrame(columns=_rules.VIOLATION_COLUMNS), attention=_pd.DataFrame(),
                      view=_ui.View(role="Program manager", staff_id="", staff_name="", departments=[]),
                      default_day=day, store=db, plans=plans)
    _td.draw(ctx, day, program="Recreation", people=["pat", "kim"], volunteers=0,
             lessons=[dict(ctx.by_id["cycling"])], off=1, pins={"cycling": 1})


def test_draw_puts_it_in_a_page_as_one_block(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(ui, "PAGES", {})
    at = AppTest.from_function(_draw_app, default_timeout=60).run()
    assert not at.exception
    assert len(at.markdown) == 1
    shown = at.markdown[0].value
    assert "1 needs an instructor" in _text(shown) and ["cycling"] in _opens(shown)
    assert "1 on time off" in _text(shown) and "Pat Example" in shown
