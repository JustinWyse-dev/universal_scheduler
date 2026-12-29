"""Wave 23's research re-check of Home (w23-recheck.json), each fix held by a test: This week never reads "All ready"
beside a picture that marks a problem, a problem's bar keeps its mark, a lane head is one short line, the ski and
Equestrian boards carry Needs you today's numbers, Home's check-in says "All lessons over" once, the boards' Needs you
today keeps one part a line, Open Roundup on is one select, a conflict row says its word once beside its mark, and
Whole center's list names programs as Showing does.

Invented people and bookings only, or the sample (its invented names are never written here). The pages run in sample
mode with data/raw/ pointed at an empty folder and the clock pinned."""
from __future__ import annotations

import html
import re
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import checkin, fixfirst, todo, ui
from roundup.views import center_home, checkin_view, home_rail, manager_home, programs, team_day

from .test_home import LEAD, PM, TODAY, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_home_align import _planned
from .test_manager_boards import _order
from .test_pages import errors, open_as

SKI, EQ = manager_home.SKI, manager_home.EQ


# ---------------------------------------------------------------------------
# The must: This week's counts agree with the picture
# ---------------------------------------------------------------------------
def test_a_day_whose_picture_marks_a_problem_never_reads_all_ready():
    """A day of ready lessons whose picture still marks a conflict (on a meeting, or one that has ended) reads "nothing
    left to fix" or "nothing for you to fix", never "✓ All ready" (research P2: counts that disagree cost trust)."""
    row = {"day": TODAY, "lessons": 4, "no_instructor": 0, "need_people": 0, "ready": 4, "conflicts": 0}
    assert "All ready" in manager_home.week_day_words(row, TODAY)[0]
    for marked, words in (("ended", manager_home.ENDED_LEFT), ("others", manager_home.OTHERS_LEFT)):
        short, said = manager_home.week_day_words({**row, "marked": marked}, TODAY)
        assert "All ready" not in short and "\u2713" not in short and short.endswith(words) and words in said
    short, said = manager_home.week_day_words({**row, "marked": "need"}, TODAY)
    assert short == f"Wed 16 · !{ui.NBSP}needs people" and said.endswith("needs people")
    # A counted problem still leads.
    assert "conflict" in manager_home.week_day_words({**row, "conflicts": 1, "marked": "ended"}, TODAY)[0]


@pytest.mark.parametrize("program", ["Recreation", manager_home.WHOLE])
def test_late_in_the_evening_today_never_says_all_ready_beside_its_marked_picture(monkeypatch, program):
    """The re-check's case: at 10:52 PM every booking today has ended, the conflicts drop out of the counts, and This
    week said "Mon 28 · ✓ All ready" beside six dashed outlines. Every day of the week whose bookings carry a ⚠︎ or ✕
    mark never reads "All ready"."""
    late = pd.Timestamp(TODAY) + pd.Timedelta(hours=22, minutes=52)
    monkeypatch.setattr(todo, "now_for", lambda mode, day: late)
    monkeypatch.setattr(manager_home.st, "session_state", {})
    ctx = _planned(PM, ["Recreation"])
    events = manager_home.scoped(ctx, program) if program != manager_home.WHOLE else ctx.events
    open_conf = manager_home.program_conflicts(ctx, program)
    rows = manager_home.week_rows(ctx, TODAY, program, open_conf, events)
    marks = manager_home.picture_marks(ctx, events, rows[0]["day"], late)
    assert marks.get(TODAY) == "ended"  # the sample has problems today, all over by 10:52 PM
    for row in rows:
        day_events = ui.on_day(events, row["day"])
        flagged = any(e in ctx.conflict_ids or (ctx.status(ev).applies and ctx.status(ev).key in manager_home.PROBLEMS)
                      for ev in day_events.to_dict("records") for e in [ev["event_id"]]
                      if ev["event_type"] not in ui.TIMELINE_HIDE and ev.get("status") != "cancelled")
        short, _ = manager_home.week_day_words(row, TODAY)
        if flagged:
            assert "All ready" not in short, (row["day"], short)


# ---------------------------------------------------------------------------
# A problem's bar keeps its mark; a lane head is one short line
# ---------------------------------------------------------------------------
def test_a_problem_bar_never_shows_its_title_without_its_mark():
    for mark, tail in (("\u26a0\ufe0e", "Conflict"), ("\u2715", "No instructor"), ("!", "Needs staff")):
        steps = team_day.word_steps(mark, "Weekly Scheduling Meeting", "1:00 PM", tail)
        assert all(s.startswith(mark) for s in steps), steps
        assert f"{mark} {tail}" in steps and steps[-1] == f"{mark} Weekly"
    # A narrow conflict bar's words just after it lead with its mark too.
    css: list[str] = []
    out = team_day.after_html(team_day.word_steps("\u26a0\ufe0e", "Partner meeting", "1:30 PM", "Conflict"),
                              (5, 6), 3, 20, False, css)
    shown = re.findall(r'<span class="rb-tw[^"]*">(.*?)</span>', out)
    assert shown and all(html.unescape(s).startswith("\u26a0") for s in shown)


def test_a_lane_head_is_the_name_and_one_short_line():
    from . import test_team_day as ttd
    markup = ttd._html(ttd._ctx())
    heads = re.findall(r'<span class="rb-td-line"[^>]*>.*?</span></span>', markup)
    assert heads
    for h in heads:
        seen = re.sub(r"<span class=\"rb-sr\">.*?</span>", "", h)
        words = html.unescape(re.sub(r"<[^>]+>", "", seen)).replace(ui.NBSP, " ")
        assert len(words) <= 24, words  # "36/40 h · 8–2:30": one line in the head's column
        assert "nothing assigned" not in words
    assert "rb-td-box { --rb-dp-lab:minmax(min-content, clamp(10rem" in team_day.CSS


# ---------------------------------------------------------------------------
# The ski and Equestrian boards carry Needs you today's numbers
# ---------------------------------------------------------------------------
def test_a_board_cell_carries_its_needs_you_today_number():
    cell = programs._cell("Private · T.C.", "equestrian", ids=["e1"], pin=2)
    assert "rb-cell-pin" in cell and ">2</span>" in cell and "Needs you today 2" in cell
    assert "rb-cell-pin" not in programs._cell("Private · T.C.", "equestrian", ids=["e1"])
    ctx = SimpleNamespace(twin_of={"sf1": "e1"})
    assert programs.pin_of(ctx, {"e1": 1}, "e1") == 1
    assert programs.pin_of(ctx, {"sf1": 3}, "e1") == 3  # an item on the hidden twin pins the row that shows it
    assert programs.pin_of(ctx, None, "e1") is None


@pytest.mark.parametrize("program", [SKI, EQ])
def test_homes_board_is_given_needs_you_todays_pins(monkeypatch, program):
    got = {}
    monkeypatch.setattr(programs, "ski_day_board", lambda *a, **kw: got.update(kw))
    monkeypatch.setattr(programs, "eq_day_sheet", lambda *a, **kw: got.update(kw))
    monkeypatch.setattr(manager_home.st, "container", lambda **kw: _Null())
    manager_home._board(SimpleNamespace(), TODAY, program, {"e1": 1})
    assert got.get("pins") == {"e1": 1} and got.get("home") is True


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


# ---------------------------------------------------------------------------
# Home's check-in: "All lessons over" once, nothing under each name
# ---------------------------------------------------------------------------
def _desk(home: bool) -> checkin_view.Desk:
    start, end = pd.Timestamp(TODAY) + pd.Timedelta(hours=9), pd.Timestamp(TODAY) + pd.Timedelta(hours=11)
    return checkin_view.Desk(ctx=None, day=TODAY, live=True, now=pd.Timestamp(TODAY) + pd.Timedelta(hours=22),
                             keys={"e1": "lk-1"}, lessons={"e1": {"start": start, "end": end, "initials": "A.B.",
                                                                   "lesson_type": "Private"}},
                             marks={}, home=home, expected={"s1"})


def test_homes_check_in_says_lessons_over_once_on_its_bar():
    start, end = _desk(True).lessons["e1"]["start"], _desk(True).lessons["e1"]["end"]
    home, tab = _desk(True), _desk(False)
    for kind in (checkin.INSTRUCTOR, checkin.PARTICIPANT):
        assert home._chip(kind=kind, lesson_key="lk-1", slot="s1", who="X", el_id="x", start=start, end=end) == ""
        assert "over" in tab._chip(kind=kind, lesson_key="lk-1", slot="s1", who="X", el_id="x", start=start, end=end)
    assert checkin_view.counts_words(home).endswith(checkin_view.ALL_OVER)
    assert checkin_view.ALL_OVER not in checkin_view.counts_words(tab)
    early = _desk(True)
    early.now = start - pd.Timedelta(hours=1)
    assert checkin_view.ALL_OVER not in checkin_view.counts_words(early)


# ---------------------------------------------------------------------------
# The boards' Needs you today: one part a line
# ---------------------------------------------------------------------------
def _inside(node, key: str):
    if (getattr(node, "key", None) or "") == key:
        return node
    for child in getattr(node, "children", {}).values():
        found = _inside(child, key)
        if found is not None:
            return found
    return None


def test_the_boards_more_sits_on_the_needs_line_and_waiting_has_its_own(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat(), "cal": "equestrian"})
    assert errors(at) == []
    first = _inside(at.main, "rb_ff_line_home")
    assert first is not None
    inner = _order(first)
    if any("|rb_ff_show_home|" in p for p in _order(at.main)):
        assert any("|rb_ff_show_home|" in p for p in inner)  # "1 more · Show" belongs to Needs you today's line
    waits = any("|home_wait_home|" in p for p in _order(at.main))
    nothing = any("rb-ok" in p for p in inner)
    if waits:
        # On the first line only when nothing needs you; else on a second line of its own.
        assert any("|home_wait_home|" in p for p in inner) is nothing


# ---------------------------------------------------------------------------
# Open Roundup on; a conflict row's word; names, not families
# ---------------------------------------------------------------------------
def test_a_conflict_rows_mark_says_its_word_beside_it_and_decide_is_said_once(monkeypatch):
    monkeypatch.setattr(home_rail, "due_words", lambda c, h: "due today")
    it = fixfirst.Item(1, fixfirst.CONFLICT, ("e1",), "Casey B. is on two bookings", "Move one", "\u26a0\ufe0e",
                       hit={"key": "k"})
    out = home_rail.item_html(it, SimpleNamespace())
    seen = html.unescape(re.sub(r"<span class='rb-sr'>.*?</span>", "", out)).replace(ui.NBSP, " ")
    assert "Conflict · due today" in re.sub(r"<[^>]+>", "", seen)
    assert "Decide" not in re.sub(r"<[^>]+>", "", seen)  # the row's button is its one "Decide"
    assert "rb-sr'> Conflict" not in out  # never said twice to a screen reader


def test_whole_centers_list_names_a_program_as_its_row_does():
    """The phone list said "Camps/Community/Education" where the day by program's row says "Camps"."""
    assert center_home.program_of({"cal": "camps", "department": "Camps/Community/Education"}) == "Camps"
    assert center_home.program_of({"cal": "rec", "department": "Recreation"}) == "Recreation"
    assert center_home.program_of({"cal": "", "department": "Equestrian"}) == "Equestrian"
    assert center_home.program_of({"cal": "other", "department": ""}) == ""
