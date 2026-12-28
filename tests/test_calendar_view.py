"""The Calendar page (roundup/views/calendar_view.py): cards that never tell their status by color alone,
the line under each day's name, the chips that count what is on screen, and the time grid's hours.

Invented data only. The clock is pinned: sample mode's "now" is 10 AM on the sample's own day."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import calendars, data, people, readiness, theme, ui
from roundup import config as C
from roundup.access import Settings
from roundup.readiness import CANCELLED, NEEDS, NO_INSTRUCTOR, READY, UNKNOWN
from roundup.views import calendar_view as cv

TUE = pd.Timestamp("2026-12-15")
MON, WED, SUN = date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 20)
WARN = "⚠︎"


@pytest.fixture(autouse=True)
def plain_settings(monkeypatch):
    """Default accessibility settings on a computer, whatever this machine's session holds."""
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(ui, "user_agent", lambda: "")


@pytest.fixture(autouse=True)
def pinned_clock(monkeypatch):
    """Utah's clock at 10 AM on the sample's own day (Tuesday): the sample follows today, so its "now" is the
    real time (todo.now_for)."""
    monkeypatch.setattr(data, "mountain_now", lambda: TUE.to_pydatetime() + timedelta(hours=10))


class FakeCtx:
    """What the calendar reads from ui.Context, with invented people."""

    def __init__(self, conflicts=(), names_ok=False):
        self.conflict_ids = set(conflicts)
        self.volunteer_names_ok = names_ok
        self.roster = people.Roster(
            names={"s-sawyer": "Sawyer Tamarack", "v-robin": "Robin Example", "v-kit": "Kit Sample"},
            roles={"s-sawyer": "instructor", "v-robin": "volunteer", "v-kit": "volunteer"})
        self.snap = SimpleNamespace(mode="sample")
        self.default_day = TUE.date()

    def status(self, ev):
        return readiness.status_of(ev, {"v-robin", "v-kit"})


class ChangedCtx(FakeCtx):
    """FakeCtx where published Roundup plans changed some bookings lately (ui.Context.changes)."""

    def __init__(self, changed=(), **kw):
        super().__init__(**kw)
        self.changed = set(changed)

    def changes(self, ev):
        return [("Wren G. in place of Sawyer T.", "10:45 AM", "Program manager")] if ev["event_id"] in self.changed \
            else []


def ev(event_id="e1", hours=(9, 12), day=TUE, **kw):
    base = {"event_id": event_id, "cal": "ski", "source": "ski_schedule", "event_type": "individual lesson",
            "status": "confirmed", "title": "Ski lesson · J.Q.", "notes": "", "staff": ["s-sawyer"],
            "staff_roles": ["instructor"], "location": "McGrath Mountain Center", "all_day": False,
            "program_code": "SKI", "booked": None, "group_name": "",
            "start": day + pd.Timedelta(hours=hours[0]), "end": day + pd.Timedelta(hours=hours[1])}
    base.update(kw)
    return base


NOBODY = dict(staff=[], staff_roles=[], notes="NOT STAFFED: needs an instructor")
CASES = {READY: {}, NO_INSTRUCTOR: NOBODY, NEEDS: dict(notes="Volunteers: 2 needed"),
         UNKNOWN: dict(staff=[], staff_roles=[]), CANCELLED: dict(status="cancelled")}


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("view", list(cv.VIEWS))
@pytest.mark.parametrize("key", list(CASES))
def test_no_card_says_its_status_by_color_alone(view, key):
    ctx = FakeCtx(conflicts={"e1"})
    e = ev(**CASES[key])
    st_ = ctx.status(e)
    assert st_.key == key
    card = cv._fc_event(e, ctx, False, ui.LIGHT, view)
    # The status's mark and the conflict's mark are in the card's own text, whatever its colors: the conflict's
    # beside the status's ("✕ ⚠︎ ..."), one status, never "Ready" beside "Conflict"; a booking otherwise Ready shows
    # the conflict's mark alone, never "✓ ⚠︎" (cp3a #26).
    if key == READY:
        assert WARN in card["title"] and st_.icon not in card["title"], card["title"]
    else:
        assert f"{st_.icon} {WARN}" in card["title"]
    if view != "Month":  # Month has room for one short line: the marks, then the program
        words = "NO INSTRUCTOR" if key == NO_INSTRUCTOR else st_.label
        assert "Conflict" in card["title"]
        if key == READY:
            assert "Ready" not in card["title"]
        else:
            assert words in card["title"]
    assert f"rb-st-{key}" in card["classNames"] and "rb-conflict" in card["classNames"]


def test_week_cards_keep_the_ready_check():
    # A ready card says so in words too (the owner's never-color-alone ask beats a busy week).
    for view in ("Week", "Work week", "Day"):
        assert cv._fc_event(ev(), FakeCtx(), False, ui.LIGHT, view)["title"].startswith("✓ Ready")


def test_counted_blocks_say_their_problems_in_words():
    evs = [ev("a"), ev("b", **NOBODY), ev("c", **NOBODY), ev("d", notes="Volunteers: 1 more needed")]
    block = {"id": "grp-1", "cal": "ski", "start": evs[0]["start"], "end": evs[0]["end"], "events": evs}
    card = cv._fc_block(block, FakeCtx(conflicts={"a"}), False, ui.LIGHT)
    assert "✕ 2 need an instructor" in card["title"] and "! 1 needs people" in card["title"]
    assert f"{WARN} Conflict" in card["title"] and "rb-st-no_instructor" in card["classNames"]


def test_week_hover_text_names_volunteers_only_where_allowed():
    e = ev(staff=["s-sawyer", "v-robin"], staff_roles=["instructor", "volunteer"])
    card = cv._fc_event(e, FakeCtx(names_ok=True), False, ui.LIGHT, "Week")
    assert "1 volunteer" in card["title"] and "Robin" not in card["title"]  # the card itself only counts
    assert cv._peek_class("e1") in card["classNames"]
    named = cv.peek_text(e, FakeCtx(names_ok=True))
    assert named.splitlines()[0] == "Ski & Snowboard · 9:00 AM–12:00 PM" and "1 volunteer: Robin E." in named
    counted = cv.peek_text(e, FakeCtx(names_ok=False))
    assert "1 volunteer" in counted and "Robin" not in counted
    css = cv._peeks_css([e], FakeCtx(names_ok=False), "Week", ui.LIGHT)
    assert cv._peek_class("e1") in css and "Robin" not in css
    assert cv._peeks_css([e], FakeCtx(), "Day", ui.LIGHT) == ""  # Day already says it all on the card


def test_hover_text_is_one_short_rule_per_card_and_never_on_cancelled_cards():
    css = cv._peeks_css([ev()], FakeCtx(), "Week", ui.LIGHT)
    assert f'.fc-timegrid-event.{cv._peek_class("e1")} {{ --rb-peek: "Ski & Snowboard' not in css  # escaped
    assert f'.fc-timegrid-event.{cv._peek_class("e1")} {{ --rb-peek: "Ski \\26 ' in css
    assert 'content: var(--rb-peek) / "";' in css  # drawn, not read out a second time
    # FullCalendar draws a focused card's overlay in the same spot: the hover text sizes itself instead.
    assert "right: auto; bottom: auto;" in css
    gone = ev("x", status="cancelled")
    assert not any(c.startswith("rb-pk-") for c in cv._fc_event(gone, FakeCtx(), False, ui.LIGHT, "Week")["classNames"])
    assert cv._peek_class("x") not in cv._peeks_css([gone], FakeCtx(), "Week", ui.LIGHT)


def test_hover_text_opens_on_hover_only_and_never_takes_the_pointer():
    # Keyboard focus opens nothing over the next day (Enter opens Details, with the same words). cp2 #22: a
    # Saturday's hover text opens over Thursday's and Friday's cards, so it never takes the pointer (a press or a
    # drop there reaches the card under it, never grabs the Saturday card), and it is hidden while a card is dragged.
    css = cv._peeks_css([ev()], FakeCtx(), "Week", ui.LIGHT)
    assert ":focus" not in css
    drawn = css.split("}")[0]
    assert "pointer-events: none" in drawn and "pointer-events: auto" not in css and "left: calc(100% - 2px)" in drawn
    assert "{ left: auto; right: calc(100% - 2px); }" in css  # the last days open to the left, touching
    assert ".fc-event:is(.fc-event-dragging, .fc-event-resizing, .fc-event-mirror)" in css
    assert "{ content: none !important; display: none !important; }" in css


def test_hover_text_is_only_written_for_the_days_on_screen():
    near, far = ev("near"), ev("far", day=TUE + pd.Timedelta(days=14))
    css = cv._peeks_css([near, far], FakeCtx(), "Week", ui.LIGHT, MON, SUN)
    assert cv._peek_class("near") in css and cv._peek_class("far") not in css


def test_hover_text_opens_upward_late_in_the_day():
    late = cv._fc_event(ev(hours=(16, 17)), FakeCtx(), False, ui.LIGHT, "Week", hours=(8, 18))
    early = cv._fc_event(ev(hours=(9, 10)), FakeCtx(), False, ui.LIGHT, "Week", hours=(8, 18))
    assert "rb-pk-up" in late["classNames"] and "rb-pk-up" not in early["classNames"]


def test_hover_text_cannot_break_out_of_its_style_sheet():
    out = cv.css_text('Pat\'s "group" </style> {x}; /* y */ \\ & z\nnext line')
    assert not any(ch in out for ch in "\"'<>{};*&/"), out
    assert out.endswith("\\A next line") and "Pat" in out and "group" in out


def test_cards_wrap_between_words_and_show_whole_lines():
    css = cv._spacing_css("Week")
    assert "hyphens: auto" not in css and "hyphens: manual" in css
    assert "max-height: max(var(--rb-lh), round(down, 100%, var(--rb-lh)))" in css
    assert ".fc-timegrid-event .fc-event-title::before { line-height: var(--rb-lh); }" in css
    fit = cv._spacing_css("Week", fit=True)
    assert "min-width: calc" not in fit and f"height: {cv.FIT_SLOT_EM}em" in fit


def test_a_short_card_keeps_its_status_and_no_card_has_a_calendar_tag():
    css = cv._short_css()
    assert ".fc-timegrid-event-short .fc-event-time { display: none; }" in css
    assert "::before" not in css and "REC" not in css.upper().replace("RB-", "")
    # The status is the card's first line, so it is what a one-line card shows.
    short = cv._fc_event(ev(hours=(9, 9.5), notes="Volunteers: 1 more needed"), FakeCtx(), False, ui.LIGHT, "Week")
    assert short["title"].split(cv.LINE_BREAK)[0] == "! Needs 1 volunteer"
    opts = cv._options(FakeCtx(), "Week", TUE.date())
    assert opts["eventShortHeight"] > opts["eventMinHeight"] > 15  # room for two lines, and at least one


def test_red_orange_and_cancelled_cards_keep_their_calendar_bar():
    css = cv._bar_css(False, False, ui.LIGHT)
    for key in C.CALENDARS:
        bar = calendars.swatch(key)["bar"]
        assert (f".fc-event.rb-cal-{key}:is(.rb-st-no_instructor, .rb-st-needs, .rb-st-cancelled) "
                f"{{ border-left-color: {bar} !important; }}") in css
        assert f".fc .fc-list-event.rb-cal-{key} .fc-list-event-dot {{ border-color: {bar} !important; }}" in css


# ---------------------------------------------------------------------------
# The line under each day's name
# ---------------------------------------------------------------------------
def _week() -> list[dict]:
    return [ev("a"), ev("b", **NOBODY),
            ev("c", notes="Volunteers: 2 needed", staff=["s-sawyer", "v-robin"], staff_roles=["instructor", "volunteer"]),
            ev("van", event_type="vehicle", staff=[], staff_roles=[]),
            ev("gone", status="cancelled", **NOBODY),
            ev("w", day=TUE + pd.Timedelta(days=1), staff=["s-sawyer", "v-kit"], staff_roles=["instructor", "volunteer"]),
            ev("t", day=TUE + pd.Timedelta(days=2), staff=[], staff_roles=[])]


def test_day_lines_count_the_day_and_leave_out_zeros():
    lines = cv.day_lines(_week(), MON, SUN, FakeCtx(conflicts={"van"}))
    assert sorted(lines) == [MON + timedelta(days=i) for i in range(7)]
    tue = lines[TUE.date()]
    # Cancelled events need nothing, a van isn't a lesson (its conflict still counts), zeros are left out.
    # The words are Home's (roundup/overview.py): lessons, and a lesson "needs an instructor".
    assert tue.text == (f"3 lessons · ✕ 1 needs an instructor · ! 1 needs people · {WARN} 1 with a conflict · "
                        "1 of 3 volunteers")
    assert tue.level == "red"
    assert tue.spoken == "3 lessons, 1 needs an instructor, 1 needs people, 1 with a conflict, 1 of 3 volunteers"
    assert lines[WED].text == "1 lesson · ✓ All ready · 1 volunteer" and lines[WED].level == "ok"
    # Staffing nobody can vouch for is never called ready.
    assert lines[WED + timedelta(days=1)].text == "1 lesson · ? 1 staffing unknown"
    assert lines[WED + timedelta(days=1)].level == ""
    assert lines[MON].text == "" and lines[SUN].text == ""


def test_each_day_line_sits_under_its_own_day_name():
    lines = {TUE.date(): cv.DayLine(lessons=14, red=2, needs=3, vols_have=18, vols_need=6), MON: cv.DayLine(),
             WED: cv.DayLine(lessons=4), date(2026, 12, 17): cv.DayLine(lessons=2, conflicts=1)}
    css = cv._day_lines_css(lines, ui.LIGHT, False, False)
    assert '[data-date="2026-12-15"]' in css and '[data-date="2026-12-14"]' not in css  # nothing on Monday
    # A line breaks between words, never inside one: never before a dot, nor between a part's mark, its number
    # and the word after it ("✕ 2 need" / "an instructor").
    nb = "\u00a0"
    assert f"14{nb}lessons{nb}\u00b7 \u2715{nb}2{nb}need an instructor" in css
    assert f"18{nb}of 24 volunteers" in css
    # A screen reader hears the words without the marks.
    assert '/ "14 lessons, 2 need an instructor, 3 need people, 18 of 24 volunteers"' in css
    red = cv.day_bar("red", False, False, ui.LIGHT["card"])
    assert f"border-left-color: {red}; border-left-style: solid; color: {ui.LIGHT['ink']}; font-weight: 700;" in css
    assert f"\u2713{nb}All ready" in css  # a quiet day is said to be ready, in the quiet color
    assert f"border-left-style: dashed; color: {ui.LIGHT['ink']}" in css  # a conflict's bar is dashed, as on cards
    # A part too long for a narrow day (compact spacing, Fit to screen) wraps between its words rather than run
    # into the next day, and never splits a word.
    assert "overflow-wrap: normal" in css.splitlines()[0] and "anywhere" not in css


def test_day_lines_count_volunteers_still_needed_on_red_and_short_staffed_lessons():
    # Each needs 2 more volunteers and has 1: the volunteer team reads every open spot, whatever the status.
    red = ev("r", staff=["v-robin"], staff_roles=["volunteer"], notes="NOT STAFFED | Volunteers: 2 needed")
    short = ev("s", source="outlook", event_type="day group", notes="NOT STAFFED | Volunteers: 2 needed",
               staff=["s-sawyer", "v-kit"], staff_roles=["instructor", "volunteer"])
    ctx = FakeCtx()
    assert (ctx.status(red).key, ctx.status(short).rule_id) == (NO_INSTRUCTOR, "need_staff")
    line = cv.day_lines([red, short], MON, SUN, ctx)[TUE.date()]
    assert line.vols_have == 2 and line.vols_need == 4
    assert line.text.endswith(" · 2 of 6 volunteers")
    for e in (red, short):
        assert "1 of 3 volunteers" in cv._fc_event(e, ctx, False, ui.LIGHT, "Week")["title"]


@pytest.mark.parametrize("view", ["Day", "Work week", "Week", "Month"])
def test_each_day_with_problems_gets_a_chip_that_opens_them(view, monkeypatch):
    # The line under a day's name is drawn in the calendar's own header and can't be clicked, so the day's
    # problems also get a chip at the top of its all-day row (as in Month) that lists them.
    recs = [ev("a"), ev("b", **NOBODY), ev("c", notes="Volunteers: 1 more needed"),
            ev("w", day=TUE + pd.Timedelta(days=1)), ev("calm", day=TUE + pd.Timedelta(days=2)),
            ev("v", day=TUE + pd.Timedelta(days=3), notes="Volunteers: 1 more needed")]
    ctx = FakeCtx(conflicts={"w"})
    chips, blocks = cv.fix_chips(view, recs, ctx, False, ui.LIGHT)
    # Each looks like the day's loudest problem, as the line's bar does: red, orange, or a conflict's dashes.
    assert [(c["title"], c["start"], c["allDay"]) for c in chips] == [
        ("✕ 2 to fix", "2026-12-15", True), (f"{WARN} 1 to fix", "2026-12-16", True),
        ("! 1 to fix", "2026-12-18", True)]
    assert chips[0]["backgroundColor"] == theme.status_colors(NO_INSTRUCTOR)["fill"]
    assert chips[1]["borderColor"] == theme.conflict_colors()["border"] and "rb-daycount-conflict" in chips[1]["classNames"]
    assert chips[2]["borderColor"] == theme.status_colors(NEEDS)["border"]
    assert all(c["rank"] < 0 for c in chips)  # first in the day
    tue = blocks[chips[0]["id"]]
    assert sorted(e["event_id"] for e in tue["events"]) == ["b", "c"]
    assert cv._block_heading(tue) == "Tue Dec 15 · 2 to fix"  # a day, not a lodge night
    opened = []
    monkeypatch.setattr(cv.ui, "open_details", lambda ids, page, heading="": opened.append((ids, heading)))
    monkeypatch.setattr(cv.ui, "bump", lambda name: None)
    monkeypatch.setattr(cv.st, "rerun", lambda: None)
    cv._handle_click({"callback": "eventClick", "eventClick": {"event": {"id": chips[0]["id"]}}}, blocks)
    assert opened == [(["b", "c"], "Tue Dec 15 · 2 to fix")]
    # Agenda gets them too, each the first row of its day (Wave 22): the same list as in Day and Week.
    agenda, agenda_blocks = cv.fix_chips("Agenda", recs, ctx, False, ui.LIGHT)
    assert [c["title"] for c in agenda] == [c["title"] for c in chips] and set(agenda_blocks) == set(blocks)
    assert all(c.get("first") == 1 for c in agenda)


# ---------------------------------------------------------------------------
# The chips above the calendar
# ---------------------------------------------------------------------------
def test_chips_count_what_is_on_screen():
    recs = [ev("a"), ev("a2"), ev("b", **NOBODY), ev("c", notes="Volunteers: 1 more needed"),
            ev("van", event_type="vehicle"), ev("x", status="cancelled")]
    counts = cv.chip_counts(recs, FakeCtx(conflicts={"b", "van"}))
    assert counts == {NO_INSTRUCTOR: 1, NEEDS: 1, "conflict": 2, READY: 2, UNKNOWN: 0, CANCELLED: 1, cv.CHANGED: 0}
    assert [cv.chip_phrase(k, n) for k, n in counts.items() if n] == [
        "✕ 1 needs an instructor", "! 1 needs people", f"{WARN} 2 with a conflict", "✓ 2 ready", "– 1 cancelled"]
    assert cv.chip_phrase(NEEDS, 3) == "! 3 need people" and cv.chip_phrase(UNKNOWN, 2) == "? 2 staffing unknown"
    assert cv.chip_phrase(NO_INSTRUCTOR, 2) == "✕ 2 need an instructor"
    # Changed in Roundup lately (ui.changes): its own chip, last, counted besides the card's status.
    changed = cv.chip_counts(recs, ChangedCtx(changed={"a", "b"}, conflicts={"b", "van"}))
    assert changed == {**counts, cv.CHANGED: 2}
    assert cv.chip_phrase(cv.CHANGED, 2) == "✎ 2 changed in Roundup"


def test_a_changed_card_is_marked_and_its_hover_text_says_what_changed():
    ctx = ChangedCtx(changed={"e1"})
    for view in ("Day", "Work week", "Week", "Month"):
        card = cv._fc_event(ev(), ctx, False, ui.LIGHT, view)
        assert "rb-changed" in card["classNames"] and "rb-draft" not in card["classNames"]
        plain = cv._fc_event(ev("e2"), ctx, False, ui.LIGHT, view)
        assert "rb-changed" not in plain["classNames"]
    assert cv._fc_event(ev(), ctx, False, ui.LIGHT, "Agenda")["title"].endswith("· ✎ Changed in Roundup")
    peek = cv.peek_text(ev(), ctx)
    assert peek.splitlines()[-1] == "✎ Changed in Roundup: Wren G. in place of Sawyer T. · 10:45 AM"
    assert "Changed in Roundup" not in cv.peek_text(ev("e2"), ctx)
    # A draft on it (tagged by planning.merge) is a draft first: dotted, "✎ Draft", never "Changed in Roundup".
    draft = ev(tags=["draft", "draft:staff:s-sawyer"])
    card = cv._fc_event(draft, ctx, False, ui.LIGHT, "Week")
    assert "rb-draft" in card["classNames"] and "rb-changed" not in card["classNames"]
    assert "✎\u00a0Draft" in card["title"] and "Changed in Roundup" not in cv.peek_text(draft, ctx)
    assert list(cv.only(pd.DataFrame([ev(), ev("e2"), draft]), {cv.CHANGED}, ctx)["event_id"]) == ["e1"]
    # A room on it that its place doesn't name shows on the card and in its hover text.
    roomy = ev("e3", rooms=["Board Room"])
    assert "Board Room" in cv._fc_event(roomy, FakeCtx(), False, ui.LIGHT, "Week")["title"]
    assert "Board Room" in cv.peek_text(roomy, FakeCtx())


def test_an_empty_agenda_says_when_the_chips_hide_everything():
    ctx = FakeCtx()
    assert cv._options(ctx, "Agenda", TUE.date())["noEventsContent"] == "Nothing on the calendars you have switched on."
    picked = cv._options(ctx, "Agenda", TUE.date(), picked=True)["noEventsContent"]
    assert "chips you picked" in picked and "Show all" in picked


def test_picking_chips_shows_only_those_cards():
    ctx = FakeCtx(conflicts={"van"})
    frame = pd.DataFrame([ev("a"), ev("b", **NOBODY), ev("c", notes="Volunteers: 1 more needed"),
                          ev("van", event_type="vehicle")])
    assert list(cv.only(frame, {NO_INSTRUCTOR}, ctx)["event_id"]) == ["b"]
    assert list(cv.only(frame, {"conflict"}, ctx)["event_id"]) == ["van"]
    assert list(cv.only(frame, {NEEDS, READY}, ctx)["event_id"]) == ["a", "c"]  # any of the picked ones
    assert cv.only(frame, set(), ctx) is frame  # nothing picked: everything


def test_each_chip_looks_like_the_cards_it_counts():
    css = cv.legend_css([NO_INSTRUCTOR, "conflict", READY, CANCELLED])
    # Streamlit's pill buttons carry no id, so each chip is found by its place in the row; Home's one chip look
    # (views/chips.css) draws the five kinds both share.
    assert "[id" not in css
    box = f".st-key-{cv.LEGEND_KEY}"
    assert (f"{box} button:nth-of-type(1) {{ background:var(--st-no_instructor-fill) !important; "
            "color:var(--st-no_instructor-text) !important; border:2px solid var(--st-no_instructor-border)") in css
    assert "button:nth-of-type(2) { background:var(--st-conflict-fill)" in css
    assert "2px dashed var(--st-conflict-border)" in css
    assert "button:nth-of-type(3) { background:var(--st-ready-fill)" in css and "2px solid var(--st-ready-border)" in css
    assert "button:nth-of-type(4) { background:var(--st-cancelled-fill)" in css
    assert "2px solid var(--st-cancelled-mark)" in css and "nth-of-type(5)" not in css
    assert "button[data-selected]" in css  # a picked chip gets a ring, not only a color
    assert set(cv.CHIP_LOOK) == set(cv.CHIPS)
    changed = cv.legend_css([READY, cv.CHANGED])
    assert ("button:nth-of-type(2) { background:var(--st-changed-fill) !important; color:var(--st-changed-text) "
            "!important; border:2px solid var(--st-changed-border)") in changed
    assert "--st-changed-fill:#E6ECF0;" in theme.css_vars(False, False, ui.LIGHT["card"], ui.LIGHT["ink"])


def test_the_chips_replace_the_problems_only_switch_and_the_key():
    src = Path(cv.__file__).read_text(encoding="utf-8")
    assert "Problems only" not in src and 'popover("Key"' not in src and "Vols " not in src
    assert 'st.pills("Show only"' in src


# ---------------------------------------------------------------------------
# Hours, scale and the now line
# ---------------------------------------------------------------------------
def test_hours_fit_the_events_on_screen():
    assert cv.fit_hours([], MON, SUN) == cv.WORK_HOURS == (8, 17)  # the working day at least
    assert cv.fit_hours([ev("a", hours=(6.5, 9)), ev("b", hours=(16, 19.25))], MON, SUN) == (6, 20)
    # One that runs past midnight shows where it starts and where it ends; the grid clips the night between,
    # so one overnight trip doesn't turn the whole week into midnight to midnight.
    assert cv.fit_hours([ev("n", hours=(22, 26))], MON, SUN) == (1, 23)
    assert cv.fit_hours([ev("t", hours=(18, 34))], MON, SUN) == (8, 19)  # 6 PM to 10 AM the next day
    assert cv.fit_hours([ev("o", hours=(18, 34), day=pd.Timestamp(SUN))], MON, SUN) == (8, 19)  # ends next week
    assert cv.fit_hours([ev("p", hours=(20, 29), day=pd.Timestamp(MON) - pd.Timedelta(days=1))], MON, SUN) == (4, 17)
    assert cv.fit_hours([ev("m", hours=(20, 24))], MON, SUN) == (8, 24)  # ends at midnight
    assert cv.fit_hours([ev("x", hours=(5, 7), day=TUE + pd.Timedelta(days=14))], MON, SUN) == (8, 17)  # not shown
    assert cv.fit_hours([ev("d", hours=(0, 24), all_day=True)], MON, SUN) == (8, 17)  # above the grid


def test_scale_hours_and_a_spoken_now_line():
    ctx = FakeCtx()
    assert list(cv.SCALES) == ["15 minutes", "30 minutes", "1 hour"]  # in full words
    opts = cv._options(ctx, "Week", TUE.date(), scale="15 minutes", hours=(6, 20))
    assert (opts["slotDuration"], opts["slotMinTime"], opts["slotMaxTime"]) == ("00:15:00", "06:00:00", "20:00:00")
    assert cv._options(ctx, "Week", TUE.date(), scale="30 min")["slotDuration"] == "00:30:00"  # an older name
    assert opts["scrollTime"] == "09:00:00"  # today is in view: an hour before now (10 AM in the sample)
    assert opts["nowIndicatorContent"] == {"html": "<span class='rb-sr'>Now, 10:00 AM</span>"}
    assert opts["expandRows"] is False  # roomy rows scroll
    whole = cv._options(ctx, "Week", TUE.date(), scale="1 hour", hours=(0, 24))
    assert (whole["slotDuration"], whole["slotMinTime"], whole["slotMaxTime"]) == ("01:00:00", "00:00:00", "24:00:00")
    later = cv._options(ctx, "Week", TUE.date() + timedelta(days=14), hours=(7, 17))
    assert later["scrollTime"] == "07:00:00"  # today isn't in view: the top of the grid
    assert cv._options(ctx, "Week", TUE.date(), fit=True)["expandRows"] is True
    assert cv.now_label(pd.Timestamp("2026-12-15 13:05")) == "Now, 1:05 PM"
    assert "Agenda" in cv.AGENDA_HINT and "rb-sr" in cv.AGENDA_HINT  # screen readers are pointed to the list
    assert ".fc .fc-timegrid-now-indicator-arrow .rb-sr { display: none !important; }" in cv._css(ui.LIGHT)


def _pointing_days(css: str) -> list[str]:
    """Each selector of a rule that gives a whole day (.fc-daygrid-day, not its number or frame) the hand."""
    import re
    return [sel.strip() for sels, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if "cursor: pointer" in body
            for sel in sels.split(",") if re.search(r"\.fc-daygrid-day(?![\w-])", sel)]


def test_a_day_shows_the_hand_only_where_a_click_on_it_opens_the_day():
    """A day opens on a click only in Month (dateClick is wired there alone): a week's all-day row and a day's
    slots open nothing, so they keep the plain arrow; a hand there promised a click that went nowhere. The little
    month to pick a day from opens one anywhere, and keeps its hand."""
    days = _pointing_days(cv._css(ui.LIGHT))
    assert days and all("fc-dayGridMonth-view" in sel for sel in days), days
    assert _pointing_days(cv._mini_css(ui.LIGHT)) == [".fc .fc-daygrid-day"]
    source = Path(cv.__file__).read_text(encoding="utf-8")
    assert 'callbacks = ["eventClick", "dateClick"] if view == "Month" else ["eventClick"]' in source


def test_the_now_line_is_utahs_clock_in_sample_mode_too(monkeypatch):
    """The sample follows today, so its now line is the real time: on Tuesday afternoon it said "Now, 10:00
    AM". A sample showing another day (following it off) starts from the top of its day."""
    ctx = FakeCtx()
    monkeypatch.setattr(data, "mountain_now", lambda: TUE.to_pydatetime() + timedelta(hours=14, minutes=30))
    opts = cv._options(ctx, "Day", TUE.date(), hours=(6, 22))
    assert opts["nowIndicatorContent"] == {"html": "<span class='rb-sr'>Now, 2:30 PM</span>"}
    assert opts["scrollTime"] == "13:00:00" and opts["now"] == "2026-12-15T14:30:00"
    monkeypatch.setattr(data, "mountain_now", lambda: TUE.to_pydatetime() + timedelta(days=40, hours=14))
    frozen = cv._options(ctx, "Day", TUE.date(), hours=(6, 22))
    assert frozen["now"] == "2026-12-15T00:00:00" and frozen["scrollTime"] == "06:00:00"


def test_a_week_says_its_day_lines_short_and_no_day_gone_by_gets_a_to_fix_chip():
    """cp3a #35: Work week's and Week's narrow days say each problem as its mark and count (the chips above are their
    key; a screen reader still hears the words); a day gone by keeps its line but gets no "to fix" chip; and the
    Calendar's quiet zeros never wrap to a line of their own."""
    line = cv.DayLine(lessons=14, red=2, needs=3, vols_have=18, vols_need=6)
    assert line.short_text == "14 lessons · ✕ 2 · ! 3 · 18 of 24 volunteers"
    assert line.text.startswith("14 lessons · ✕ 2 need an instructor")
    css = cv._day_lines_css({TUE.date(): line}, ui.LIGHT, False, False, short=True)
    assert "need an instructor" not in css.split(" / ")[0] and '/ "14 lessons, 2 need an instructor' in css
    ctx = FakeCtx()
    ctx.default_day = TUE.date() + timedelta(days=1)  # Wednesday: Tuesday has gone by
    chips, _ = cv.fix_chips("Week", [ev(**NOBODY), ev("later", day=TUE + pd.Timedelta(days=2), **NOBODY)], ctx,
                            False, ui.LIGHT)
    assert [c["start"] for c in chips] == [(TUE + pd.Timedelta(days=2)).date().isoformat()]
    looks = cv.legend_css(["ready"], zeros_past=40.5)
    assert ".st-key-cal_legend { container-type:inline-size; }" in looks and "@container (max-width: 40.5rem)" in looks
    assert "@container" not in cv.legend_css(["ready"])


def test_the_chips_sit_beside_on_screen_on_a_computer(monkeypatch):
    """cp3a #35: on a computer the chips take the room beside "On screen:" and wrap inside it, so the head never takes a
    line of its own over them (Leadership's picked chips took three rows at 1366 x 768 and left the grid 205 px tall);
    a phone's chips are in its Filters panel, where they wrap as they must."""
    beside = f".st-key-cal_chips_box > .st-key-{cv.LEGEND_KEY} {{ flex:1 1 0 !important"
    monkeypatch.setattr(ui, "is_phone", lambda: False)
    assert beside in cv.legend_css([NO_INSTRUCTOR, READY])
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    assert beside not in cv.legend_css([NO_INSTRUCTOR, READY])
