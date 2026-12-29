"""Wave 23's research check of Home (w23-home-check.json), each finding held by a test: Start with opens its program,
This week counts what Needs you today counts (never the ski team's volunteer shifts) and conflicts as conflicts, a
conflict row has one Decide, a best fit's checks are one line each, a decision due today says "today", Whole center's
bars carry Needs you today's numbers, its phone list has a Now row and leaves the all-day bookings to the line above
it, the Team day's lanes are two lines with words after a bar too narrow for them, Equestrian's day with no lesson
offers the next one, the footer is one line and the all-day line names the weeks "Running this week".

Invented people and bookings only, or the sample (its invented names are never written here). The pages run in sample
mode with data/raw/ pointed at an empty folder and the clock pinned."""
from __future__ import annotations

import html
import re
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import data, fixfirst, prefs, rules, todo, ui
from roundup.access import Settings
from roundup.views import center_home, home_rail, manager_home, team_day

from .test_home import LEAD, PM, TODAY, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_home_align import _planned
from .test_manager_home import switcher
from .test_pages import errors, open_as

WHOLE, SKI, EQ = manager_home.WHOLE, manager_home.SKI, manager_home.EQ


def _md(at) -> list[str]:
    return [str(m.value) for m in at.markdown]


# ---------------------------------------------------------------------------
# F14 / L4: Start with
# ---------------------------------------------------------------------------
def test_start_with_one_program_opens_home_on_it_and_the_address_still_wins(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()}, **{prefs.START_SAVED: "program:equestrian"})
    assert errors(at) == [] and switcher(at).value == EQ
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"],
                 **{prefs.START_SAVED: "center"})
    assert errors(at) == [] and switcher(at).value == WHOLE
    # A link still goes where it points.
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat(), "cal": "rec"},
                 **{prefs.START_SAVED: "program:equestrian"})
    assert errors(at) == [] and switcher(at).value == "Recreation"


# ---------------------------------------------------------------------------
# F4 / L1, F7: This week says what Needs you today says, in its units
# ---------------------------------------------------------------------------
# This week's kinds and the looks Needs you today's items carry for them (fixfirst.Item.look).
WEEK_LOOK = {"no_instructor": "no_instructor", "need_people": "needs", "conflicts": "conflict"}


@pytest.mark.parametrize("program", ["Recreation", SKI, EQ])
def test_this_weeks_today_says_the_worst_of_what_needs_you_today_lists(monkeypatch, program):
    """Today's row in This week leads with a kind Needs you today lists (never the ski team's short volunteer shifts,
    which the volunteer team fills), else says the day is fine ("All ready", "3 lessons")."""
    monkeypatch.setattr(manager_home.st, "session_state", {})
    ctx = _planned(PM, [program])
    open_conf = manager_home.program_conflicts(ctx, program)
    events = manager_home.scoped(ctx, program)
    items, _ = manager_home.needs_items(ctx, TODAY, program, events, open_conf)
    [row] = [r for r in manager_home.week_rows(ctx, TODAY, program, open_conf) if r["day"] == TODAY]
    found = [key for key, *_ in manager_home.WEEK_PROBLEMS if int(row.get(key) or 0)]
    looks = {it.look for it in items}
    if found:
        assert WEEK_LOOK[found[0]] in looks, (program, row, looks)
    short, _ = manager_home.week_day_words(row, TODAY)
    assert "with a conflict" not in short  # a conflict count counts conflicts (research F7)


def test_this_week_counts_conflicts_in_conflicts():
    row = {"day": TODAY, "lessons": 4, "no_instructor": 0, "need_people": 0, "ready": 2, "conflicts": 1}
    short, said = manager_home.week_day_words(row, TODAY)
    assert short == f"Wed 16 · \u26a0\ufe0e{ui.NBSP}1 conflict" and said == "Wednesday 16 (today): 1 conflict"
    short, said = manager_home.week_day_words({**row, "conflicts": 2, "no_instructor": 1})
    assert short == f"Wed 16 · \u2715{ui.NBSP}1 needs an instructor" and said.endswith("1 needs an instructor, 2 conflicts")


def test_this_week_leaves_out_a_conflict_that_has_ended_as_needs_you_today_does(monkeypatch):
    """Needs you today lists nothing that has ended, so This week doesn't count it either: late in the evening today's
    conflicts are over, and only the days still to come keep theirs (research F4: the two said 4 against none)."""
    monkeypatch.setattr(manager_home.st, "session_state", {})
    ctx = _planned(PM, ["Recreation"])
    open_conf = manager_home.program_conflicts(ctx, "Recreation")
    morning = manager_home.week_conflicts(ctx, open_conf, pd.Timestamp(TODAY) + pd.Timedelta(hours=7))
    evening = manager_home.week_conflicts(ctx, open_conf, pd.Timestamp(TODAY) + pd.Timedelta(hours=23, minutes=59))
    day_of = fixfirst._day_of
    assert any(day_of(d) == TODAY for d in morning["date"])          # the sample has some today
    assert not any(day_of(d) == TODAY for d in evening["date"])      # all over by 11:59 PM
    assert {k for k, d in zip(morning["key"], morning["date"]) if day_of(d) > TODAY} <= set(evening["key"])
    # Each one This week counts on a day is in Needs you today when that day is shown: as a conflict, or its booking
    # under a kind that comes first (a lesson whose instructor is on time off reads "No instructor").
    items, _ = manager_home.needs_items(ctx, TODAY, "Recreation", manager_home.scoped(ctx, "Recreation"), open_conf)
    listed = {it.hit["key"] for it in items if it.hit}
    booked = {ctx.twin_of.get(i, i) for it in items for i in it.event_ids}
    for hit in morning[[day_of(d) == TODAY for d in morning["date"]]].to_dict("records"):
        assert hit["key"] in listed or booked & {ctx.twin_of.get(i, i) for i in hit["event_ids"]}, hit["key"]


def test_this_week_counts_leaderships_own_decisions_on_the_day_they_are_due(monkeypatch):
    """Leadership's own decisions (home_rail.lead_hits; a week's hit about someone's hours or days off has no booking)
    are in Needs you today from the day they're due: This week counts each on that day, once, today once overdue
    (research: Needs you today said 2 conflicts against a day of "18 lessons")."""
    from roundup.views import conflicts
    monkeypatch.setattr(manager_home.st, "session_state", {})
    ctx = _planned(LEAD)
    open_conf = manager_home.program_conflicts(ctx, WHOLE)
    now = todo.now_for(ctx.snap.mode, ctx.default_day)
    found = manager_home.week_conflicts(ctx, open_conf, now)
    assert found["key"].is_unique
    on = {k: fixfirst._day_of(d) for k, d in zip(found["key"], found["date"])}
    hits = home_rail.lead_hits(ctx)
    assert any(not h.get("event_ids") for h in hits)  # the sample has a week's hit with no booking
    for h in hits:
        when, _, overdue = conflicts._due(h, ctx, TODAY, now)
        assert on[h["key"]] == (TODAY if overdue else pd.Timestamp(when).date()), h["key"]
    _, lead = manager_home.needs_items(ctx, TODAY, WHOLE, ctx.snap.events, open_conf)
    assert lead and {h["key"] for h in lead} <= {k for k, d in on.items() if d == TODAY}
    # A program manager decides none of them, and their This week counts none.
    pm = _planned(PM, ["Recreation"])
    theirs = manager_home.week_conflicts(pm, manager_home.program_conflicts(pm, "Recreation"), now)
    assert not set(theirs["key"]) & {h["key"] for h in hits}


def test_this_week_is_compact():
    css = manager_home._week_css(2, 1)
    assert "min-height:1.85rem !important" in css and "padding:.15rem .6rem !important" in css
    # The day shown keeps its navy bar and bold words; today stays underlined.
    assert f".st-key-{manager_home.WEEK_KEY}2 button" in css and "box-shadow:inset 3px 0 0 var(--rb-heading)" in css


# ---------------------------------------------------------------------------
# L10, F16, L13: one Decide, today's due said as today, a check in one line
# ---------------------------------------------------------------------------
def test_a_decision_due_today_says_today_and_never_you_decide(monkeypatch):
    from roundup.views import conflicts
    ctx = SimpleNamespace(snap=SimpleNamespace(mode="sample"), default_day=TODAY)
    at = pd.Timestamp(TODAY) + pd.Timedelta(hours=13)

    def due(when, text, overdue):
        monkeypatch.setattr(conflicts, "_due", lambda hit, c, today, now: (when, text, overdue))
        return home_rail.due_words(ctx, {}, TODAY, at)
    assert due(at, f"Wed Dec 16, {rules.fmt_time(at)}", False) == "due by 1:00 PM today"
    assert due(at, "Wed Dec 16, 1:00 PM", True) == "overdue (due 1:00 PM today)"
    assert due(pd.Timestamp(TODAY), "Wed Dec 16", False) == "due today"
    later = pd.Timestamp(date(2026, 12, 18)) + pd.Timedelta(hours=9)
    assert due(later, "Fri Dec 18, 9:00 AM", False) == "due by Fri Dec 18, 9:00 AM"
    # The mark's word beside it, and the row's Decide button its one "Decide" (Wave 23 recheck).
    monkeypatch.setattr(home_rail, "due_words", lambda c, h: "due today")
    assert home_rail._due_html(ctx, {}).replace(ui.NBSP, " ") == "<span class='rb-ff-due'>Conflict · due today</span>"


def test_the_boards_one_line_need_reads_need_then_best_fit_with_one_full_stop(monkeypatch):
    """Above the ski and Equestrian boards: "No instructor · Best fit: Jo K.", never "No instructor. · Best fit"."""
    it = fixfirst.Item(1, fixfirst.INSTRUCTOR, ("e1",), "Private lesson · T.C., 5:00 PM",
                       fixfirst.need_words(fixfirst.INSTRUCTOR, 1), "\u2715")
    monkeypatch.setattr(ui, "name_or_someone", lambda ctx, sid, short=True: "Jo K.")
    assert home_rail.compact_words(None, it, (None, None, {"staff_id": "s1"}, None, "")) == \
        "No instructor · Best fit: Jo K."
    assert home_rail.compact_words(None, it, None) == "No instructor."  # no one free: the need alone, as a sentence
    cover = fixfirst.Item(1, fixfirst.COVER, ("e1",), "Cycling, 2:15 PM", "Pat E. can't make it.", "!")
    assert home_rail.compact_words(None, cover, (None, None, {"staff_id": "s1"}, None, "")) == \
        "Pat E. can't make it · Best fit: Jo K."


def test_a_best_fits_check_is_one_line_never_the_rules_message():
    hits = pd.DataFrame([{"rule": "Outside the person's weekly hours", "severity": "check",
                          "message": "“Private lesson · T.C.” (Tue Dec 29, 5:00 PM–5:50 PM) is outside their hours.",
                          "recommendation": "Check with them before counting on them."}])
    reason, under = home_rail.check_words(hits, "outside their weekly hours")
    assert (reason, under) == ("\u24d8 Outside their weekly hours", [])  # said once, marked as a check
    reason, under = home_rail.check_words(hits, "usually works then")
    assert reason == "Usually works then" and under == ["\u24d8 Outside their weekly hours"]
    double = pd.DataFrame([{"rule": "Person double-booked", "severity": "conflict", "message": "x", "recommendation": "y"}])
    assert home_rail.check_words(double, "")[1] == ["\u26a0\ufe0e Person double-booked"]
    assert home_rail.check_words(None, "") == ("", [])
    assert "To check" not in " ".join(home_rail.check_words(hits, "")[1])


def test_needs_you_today_has_one_decide_per_conflict_and_no_fix_it(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    labels = [b.label for b in at.button]
    assert "Fix it" not in labels and "Ways to fix it" not in labels
    text = " ".join(_md(at))
    assert "You decide" not in text.replace(ui.NBSP, " ")


# ---------------------------------------------------------------------------
# F10 / L16: Whole center's bars carry Needs you today's numbers
# ---------------------------------------------------------------------------
def _chart(monkeypatch, pins):
    from .test_names_marks import DAY, _ctx, _group
    ctx = _ctx(_group(), _group(event_id="two", title="AR - Afternoon Group", start="13:00", end="14:00"))
    drawn = {}
    monkeypatch.setattr(ui.st, "session_state", {})
    monkeypatch.setattr(ui, "_allday_strip", lambda *a, **kw: None)
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(data, "mountain_now", lambda: pd.Timestamp("2026-12-01 09:00"))
    monkeypatch.setattr(ui.st, "altair_chart", lambda chart, **kw: drawn.update(chart=chart))
    ui.day_timeline(ctx.snap.events, DAY, ctx, "home", pins=pins)
    return drawn["chart"].to_dict()


def _marks(spec) -> list[str]:
    return [layer["mark"]["type"] if isinstance(layer["mark"], dict) else layer["mark"] for layer in spec["layer"]]


def test_whole_centers_bars_carry_needs_you_todays_numbers(monkeypatch):
    plain = _chart(monkeypatch, None)
    assert "circle" not in _marks(plain)  # no number, no disc: the chart as it was
    pinned = _chart(monkeypatch, {"two": 2})
    assert _marks(pinned).count("circle") == 1 and _marks(pinned).count("text") == 3
    rows = {r["key"]: r for d in pinned["datasets"].values() for r in d if "key" in r and "fillc" in r}
    assert sorted((r["pin"], r["pinned"]) for r in rows.values()) == [("", False), ("2", True)]
    [disc] = [layer for layer in pinned["layer"] if layer["mark"]["type"] == "circle"]
    assert disc["mark"]["color"] == ui.pal()["heading"]  # navy, never orange
    # A pinned bar's words start after the disc, so they never sit on it.
    words = [layer for layer in pinned["layer"] if layer["mark"]["type"] == "text" and layer["mark"]["align"] == "left"]
    assert "datum.pinned" in str(words[0]["mark"]["dx"])


# ---------------------------------------------------------------------------
# F13 / L11, F17: the phone lists
# ---------------------------------------------------------------------------
def test_whole_centers_phone_list_has_a_now_row_and_ready_in_quiet_words():
    found = [{"event_id": "a", "s": pd.Timestamp("2026-12-16 09:00"), "when": "9:00 AM", "program": "Recreation",
              "title": "Cycling", "status": "\u2713 Ready", "look": "ready", "conflict": False},
             {"event_id": "b", "s": pd.Timestamp("2026-12-16 13:00"), "when": "1:00 PM", "program": "Adventure",
              "title": "Climbing", "status": "\u2715 No instructor", "look": "no_instructor", "conflict": True}]
    out = center_home.list_html(found, TODAY, pd.Timestamp("2026-12-16 10:43"))
    assert out.index("9:00 AM") < out.index("Now, 10:43") < out.index("1:00 PM")
    assert "rb-cday-ok" in out and "rb-st rb-st-ready" not in out  # Ready is quiet: a problem stands out
    assert "rb-st rb-st-no_instructor" in out
    assert "Now," not in center_home.list_html(found, TODAY)  # another day: no Now row


def test_whole_centers_phone_list_leaves_the_all_day_bookings_to_the_line_above(monkeypatch):
    from .test_names_marks import _ctx, _group
    ctx = _ctx(_group(), _group(event_id="long", title="AR - Camp", start="00:00", end="23:59"))
    ctx.snap.events.loc[ctx.snap.events["event_id"] == "long", "all_day"] = True
    found = center_home.rows(ctx, date(2026, 12, 9), ctx.snap.events)
    assert [r["event_id"] for r in found] == ["grp"] and found[0]["s"] == pd.Timestamp("2026-12-09 10:30")


def test_one_programs_list_leaves_out_its_own_name_and_the_all_day_rows(monkeypatch):
    shown = []
    monkeypatch.setattr(ui, "day_list_entries", lambda events, day, ctx: [
        {"cal": "rec", "when": "All day", "what": "Camp", "status": "confirmed", "ids": ["c"]},
        {"cal": "rec", "when": "9:00 AM–10:00 AM", "what": "Archery · Morning Group", "status": "confirmed",
         "ids": ["x"], "s": pd.Timestamp("2026-12-16 09:00")}])
    monkeypatch.setattr(ui, "todo_now", lambda ctx, day: None)
    monkeypatch.setattr(ui.st, "button", lambda label, **kw: shown.append(label))
    ctx = SimpleNamespace(by_id={}, worst=lambda ids: (None, False))
    ui.day_list(pd.DataFrame(), TODAY, ctx, "home", program="Recreation", all_day=False)
    assert len(shown) == 1 and "Recreation" not in shown[0] and "Archery" in shown[0]
    shown.clear()
    ui.day_list(pd.DataFrame(), TODAY, ctx, "home")  # anywhere else, as it was
    assert len(shown) == 2 and all("Recreation" in s for s in shown)


# ---------------------------------------------------------------------------
# F0 / L4: the Team day's lanes and bars
# ---------------------------------------------------------------------------
def test_a_lane_head_is_two_lines_its_hours_in_words_on_the_second():
    assert team_day.lane_hours(36, 40) == "36 of 40 h"
    assert team_day.lane_hours(44, 41) == "44 of 41 h, over by 3 h"
    assert team_day.lane_hours(22.5, None) == "22\u00bd h"
    assert team_day.lane_hours(8.8, 41, "in the week of Mon Dec 28") == "8\u00be of 41 h in the week of Mon Dec 28"
    bar = team_day.lane_hours_html(36, 40)
    assert 'aria-hidden="true"' in bar and "role=\"img\"" not in bar  # the line under it says the hours
    assert team_day.lane_hours_html(22, None) == ""
    # The bar leads the fact line, beside the hours it pictures: never squeezed beside a name that wraps under it.
    assert ".rb-dp-lab.rb-td-lab { gap:" in team_day.CSS and "grid-template-columns" not in team_day.CSS


def test_a_lane_heads_bar_starts_its_fact_line():
    from . import test_team_day as ttd
    markup = ttd._html(ttd._ctx())
    heads = re.findall(r'<div class="rb-dp-lab rb-td-lab"[^>]*>(.*?)</div>', markup)
    assert heads and all(re.search(r'<span class="rb-td-line"[^>]*><span class="rb-hrs rb-td-hbar', h) for h in heads
                         if "rb-td-hbar" in h)
    assert any("rb-td-hbar" in h for h in heads)


def test_a_bar_too_narrow_for_its_words_names_itself_just_after_it():
    steps = team_day.word_steps("\u2713", "Archery · Morning Group", "10:30 AM")
    css: list[str] = []
    out = team_day.after_html(steps, (5, 7), 3, 20, False, css)
    assert 'grid-column:7 / 20' in out and 'grid-row:3' in out and 'aria-hidden="true"' in out
    assert len(css) == 1 and css[0].startswith("@container (max-width: ") and "display:block" in css[0]
    assert all(re.search(r"[^\W\d_]", s) for s in re.findall(r'<span class="rb-tw[^"]*">(.*?)</span>', out))
    # No room after it (the next bar starts where it ends): nothing.
    assert team_day.after_html(steps, (5, 7), 3, 7, False, []) == ""
    # The room ends at the next bar in its lane, or a time-off block on its row, or the grid's end.
    assert team_day.room_end((5, 7), [(5, 7), (10, 12)], [], 40) == 10
    assert team_day.room_end((5, 7), [(5, 7)], [(9, 11)], 40) == 9
    assert team_day.room_end((5, 7), [(5, 7)], [], 40) == 42
    assert team_day.room_end((5, 7), [(5, 7)], [(4, 9)], 40) == 7  # a block over its end: no room


# ---------------------------------------------------------------------------
# F12 / L12: a program board's empty day offers the next day with lessons
# ---------------------------------------------------------------------------
def test_an_equestrian_day_with_no_lesson_offers_the_next_one(monkeypatch):
    monkeypatch.setattr(manager_home.programs, "eq_sheet_empty", lambda ctx, day: True)
    assert manager_home.board_empty(None, EQ, TODAY, pd.DataFrame())
    monkeypatch.setattr(manager_home.programs, "eq_sheet_empty", lambda ctx, day: False)
    assert not manager_home.board_empty(None, EQ, TODAY, pd.DataFrame())
    timed = pd.DataFrame([{"all_day": False, "event_type": "meeting", "title": "Staff meeting"}])
    assert not manager_home.board_empty(None, SKI, TODAY, timed)
    assert manager_home.board_empty(None, SKI, TODAY, timed.assign(all_day=True))


def test_home_draws_the_ski_and_equestrian_boards_alone(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[EQ])
    assert errors(at) == []
    text = " ".join(_md(at))
    assert "rb-daysheet-home" in text and "GoMeddo" not in text
    assert "Click a lesson to open it" not in " ".join(str(c.value) for c in at.caption)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[SKI])
    assert errors(at) == []
    assert not [e for e in at.expander if e.label == "How to read this board"]
    assert not [s for s in at.selectbox if s.label == "Show"]
    # None of Program schedules' strips above the board (lead item L10's words, on the ski Home).
    shown = " ".join([*_md(at), *(str(c.value) for c in at.caption)])
    for words in ("Short today", "Short tomorrow", "Flex and offsite", "Booked in Salesforce", "Tap a name to check"):
        assert words not in shown, words


# ---------------------------------------------------------------------------
# F2 / L2, L14, F18 / L17: the frame's lines
# ---------------------------------------------------------------------------
def test_the_all_day_line_says_running_this_week_and_an_estimate_once(monkeypatch):
    chips = ui.allday_chips(pd.DataFrame([{"cal": "groups", "start": pd.Timestamp("2026-12-16"), "event_id": "e1",
                                           "title": "Sample School - Group (90 Min) (estimate)",
                                           "status": "estimate"}]))
    assert chips[0]["text"].endswith("Group (90 Min)") and chips[0]["text"].count("stimate") == 1
    drawn = []
    monkeypatch.setattr(ui.st, "session_state", {})
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: drawn.append(body))
    banner = pd.DataFrame([{"event_type": "banner", "status": "confirmed", "title": "Winter Internship Week 2",
                            "cal": "interns", "event_id": "w2", "all_day": True,
                            "start": pd.Timestamp("2026-12-14"), "end": pd.Timestamp("2026-12-19")}])
    ui._allday_strip(None, "home", TODAY, None, events=banner)
    line = html.unescape(" ".join(drawn))
    assert "Running this week:" in line and "This week:" not in line.replace("Running this week:", "")


def test_the_footer_is_the_organizations_one_line_and_help_says_what_roundup_never_changes(monkeypatch):
    drawn = []
    monkeypatch.setattr(ui.st, "session_state", {})
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: drawn.append(body))
    ui.footer()
    assert "<br>" not in drawn[-1] and "never changes" not in drawn[-1]
    from roundup import help as page_help
    assert page_help.NEVER_CHANGES_LINE in page_help.HELP["home"].source
    assert "Marks:" not in page_help.HELP["home"].answers  # the marks are Help's key, under the page's lines


def test_homes_help_describes_the_home_on_screen():
    from roundup import help as page_help
    h = page_help.HELP["home"]
    said = " ".join([h.answers, *h.do, h.source])
    for words in ("Showing", "Needs you today", "Waiting for your yes", "Review", "This week", "Open Roundup on",
                  "Data as of", "Decide"):
        assert words in said, words
    for gone in ("Fix first", "To approve", "Only Leadership decides", "Program (beside", "chips above the day",
                 "Show all"):
        assert gone not in said, gone
