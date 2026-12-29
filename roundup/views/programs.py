"""Program schedules: each calendar in the shape its team works in.

Every calendar in config.CALENDARS names a "view". Tailored views:
  ski         one section for the whole team: the managers' Audit (does Salesforce agree with the ski sheet?
              views/ski_audit.py), Day (instructors x AM/PM, with what Salesforce has booked beside it, how many
              instructors are free each half day and Find someone on each lesson that needs an instructor), the
              week at a glance in words, the season by week, volunteer shifts (front or back of house, as seats,
              counted), CE trainings, the team's Outlook calendar (once it is connected) and the managers' Lesson
              coverage. Everyone opens on Day, the volunteer team on Volunteer shifts. Links to the TV board
              (?board=ski-tv), never on a phone.
  equestrian  the session sheet, in five tabs: Day sheet (each day as the sheet lays it out, with GoMeddo's
              readiness, volunteer seats and what's still to fill), Week, Horses (views/horses_view.py: each horse's
              week, its state, marking it out; then horses x days), Volunteer spots and Does it match? (the sheet
              against the NAC Equestrian Outlook calendar and GoMeddo, views/match_view.py)
  rec, adventure  the week, and for the roles that plan Does it match? (Salesforce against the Adventure Schedule)
  school      the school district term: visits, the monthly rotation, room notes
  groups      Groups & holds (views/groups_board.py): Holds, Groups this week and Rooms by night (the Big Picture
              plan against what's reserved in its bottom rows)
  lodge       Lodge (this week's stays as bars, named with head counts, and each day's turnover line), Rooms by
              night (one table, Group reservations' too, with the plan against what's reserved), Turnovers (the
              next 14 days, a line a day) and Vehicles
  interns     interns x days (shifts and duties, hours against each intern's limit), and the week
  vehicles    one row per vehicle by name x days, double-bookings dashed with Find another vehicle under it
  volunteers  bookings with volunteers x days, in counts (a week's board names nobody)
A staff member or volunteer opens on their own program and doesn't get the planners' tabs (the ski Calendar, Does it
match?); only a program manager or Leadership gets the ski Audit and
Lesson coverage. "week" (below) puts 7, 4, 2 or 1 days to a row by the room it has (WEEK_CSS), so a phone or larger
text gets fewer days to a row.
Everything else uses "week": seven day columns of colored cards, one per
event; click a card for its details. To tailor a new program: write a function here, add it to VIEWS and set the calendar's "view" in
config.CALENDARS. The week follows the day shared with Home and Calendar. The open tab is kept in the
address (?tab=), and a week that reaches past where a source's data stops says so in one line.
"""
from __future__ import annotations

import contextlib
import functools
import html
import re
from datetime import date, time, timedelta

import pandas as pd
import streamlit as st

from .. import calendars
from .. import config as C
from .. import help as page_help
from .. import access
from .. import (catalog, data, eqsync, groupsplan, icons, people, planning, readiness, resday, rules, skicover,
                skidays, skiseason, skisync, twins, ui)
from ..sources import equestrian, ski
from ..words import resort as resort_words
from ..words import role as role_words
from .prepare import reader as sf_reader

PAGE = "programs"
# calendar_view.chip_counts' keys -> the chip names Home's views/chips.py uses.
_CHIP_NAMES = {readiness.NO_INSTRUCTOR: "no_instructor", readiness.NEEDS: "need_people", "conflict": "conflicts",
               readiness.UNKNOWN: "staffing_unknown", readiness.READY: "ready"}
NOON, HALF_PAST = time(12, 0), time(12, 30)


# ---------------------------------------------------------------------------
# Which calendar, which week
# ---------------------------------------------------------------------------
def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _week(ctx: ui.Context) -> date:
    return _monday(ui.current_day(ctx))


def _step(n: int) -> None:
    ui.shift_day(7 * n)


def _picked_cal() -> None:
    st.session_state["prog_cal"] = st.session_state.get("prog_pick") or st.session_state.get("prog_cal", "ski")
    st.session_state.pop(UNKNOWN_KEY, None)


# Roles whose work is one program open on it.
_ROLE_CALENDARS = {"Lodge & operations": "lodge", "Group reservations": "groups"}
# Roles that look at their own schedule. Every other role plans or oversees, and gets the planners' tabs.
PERSONAL = ("Staff member", "Volunteer")
# Tabs only planning roles get: Does it match? (Equestrian's sheet against Outlook and GoMeddo, Recreation's and
# Adventure's Salesforce against the Adventure Schedule; views/match_view.py) and the ski team's Outlook calendar.
MATCH_TAB = "Does it match?"
_PLANNER_TABS = ("Calendar", MATCH_TAB)
# The week boards that get a Does it match? tab: the programs Salesforce sells and the Adventure Schedule staffs.
MATCH_CALS = ("rec", "adventure")
# The roles that run programs (an admin viewing as one too), and the tabs only they get: the ski Audit (does
# Salesforce agree with the ski sheet?) and the lesson coverage requests.
MANAGERS = ("Program manager", "Leadership")
_MANAGER_TABS = ("Audit", "Lesson coverage")
# Tabs a volunteer doesn't get: lists of the spots still open, which the volunteer team hasn't offered them (owner,
# Dec 22, 2026: a volunteer sees only what the volunteer team pushes). Staff members keep both.
_VOLUNTEER_HIDDEN = ("Volunteer spots", "Volunteer shifts")


def _plans(ctx: ui.Context) -> bool:
    return ctx.view.role not in PERSONAL


def _manages(ctx: ui.Context) -> bool:
    return ctx.view.role in MANAGERS


# Programs a staff member or volunteer doesn't get: On duty & time off lists every colleague's time off and who is
# on call (privacy.py: a staff member is never shown a co-worker's time off). An address naming it opens their own.
_PLANNER_CALS = ("staff",)


def _may_open(ctx: ui.Context, cal: str) -> bool:
    """May this role open this program on Program schedules? Every one but _PLANNER_CALS for a staff member or
    volunteer; every one for the roles that plan."""
    return cal not in _PLANNER_CALS or _plans(ctx)


def _own_time_off_only(ctx: ui.Context, evs: pd.DataFrame) -> pd.DataFrame:
    """A board's bookings as a staff member or volunteer may see them: their own time off, never a colleague's
    (privacy.py). The roles that plan see every row (and a bare context with no "View as", as a board's helpers get
    in tests)."""
    view = getattr(ctx, "view", None)
    if view is None or view.role not in PERSONAL or evs.empty:
        return evs
    off = (evs["event_type"] == "time off").astype(bool)
    mine = planning.on_mask(evs, view.staff_id) if view.staff_id else False
    return evs[~off | mine]


def _role_tabs(ctx: ui.Context, labels: list[str]) -> list[str]:
    """A view's tabs for this role: a staff member or volunteer doesn't get the planners' own, only a program
    manager or Leadership gets the managers' own, and a volunteer doesn't get the volunteer-spot lists
    (_VOLUNTEER_HIDDEN). An address naming a tab the role lacks opens its first (_tabs)."""
    return [t for t in labels if (t not in _PLANNER_TABS or _plans(ctx)) and (t not in _MANAGER_TABS or _manages(ctx))
            and (t not in _VOLUNTEER_HIDDEN or ctx.view.role != "Volunteer")]


def _role_cal(ctx: ui.Context) -> str | None:
    """The program a role opens on (from "View as"): a program manager's own (the first of My programs),
    Lodge for Lodge & operations, Groups for Group reservations, and a staff member's or volunteer's own."""
    if ctx.view.role == "Program manager" and ctx.view.department:
        return C.DEPARTMENT_CALENDARS.get(ctx.view.department)
    if ctx.view.role in PERSONAL:
        return _own_cal(ctx)
    return _ROLE_CALENDARS.get(ctx.view.role)


def _own_cal(ctx: ui.Context) -> str | None:
    """A staff member's or volunteer's own program: their department's calendar, else the program most of their
    bookings in the next 14 days are on (a spot picked up in Roundup counts), else None (Ski & Snowboard)."""
    sid = ctx.view.staff_id
    if not sid:
        return None
    staff = ctx.snap.staff
    dept = staff.loc[staff["staff_id"] == sid, "department"] if not staff.empty else pd.Series(dtype=str)
    own = C.DEPARTMENT_CALENDARS.get(dept.iloc[0]) if not dept.empty else None
    if own in C.CALENDARS:
        return own
    today = ui.today(ctx)
    soon = ui.in_range(ctx.snap.events, today, today + timedelta(days=13))
    if soon.empty or "cal" not in soon.columns:
        return None
    order = [k for k in C.CALENDARS if k not in ("other", "staff")]  # time off and duty aren't a program
    cals = soon.loc[planning.on_mask(soon, sid), "cal"]
    counts = cals[cals.isin(order)].value_counts()
    return max(counts.index, key=lambda k: (counts[k], -order.index(k))) if not counts.empty else None


def _first_program(ctx: ui.Context) -> str | None:
    """The calendar of the first of My programs, for any role that has picked some."""
    return next((C.DEPARTMENT_CALENDARS[d] for d in ctx.view.departments if d in C.DEPARTMENT_CALENDARS), None)


def _current_cal(ctx: ui.Context) -> str:
    mine = None
    # Worked out again only when someone else is viewing: a person picked by number has the same label.
    who = f"{ctx.view.label}|{ctx.view.staff_id}|{','.join(ctx.view.departments)}"
    if st.session_state.get("_prog_role") != who:
        st.session_state["_prog_role"] = who
        mine = _role_cal(ctx) or _first_program(ctx)
        if mine:
            st.session_state["prog_cal"] = mine
    asked = st.query_params.get("cal")
    if asked in C.CALENDARS and asked != st.session_state.get("_prog_qp") and _may_open(ctx, asked):
        st.session_state["prog_cal"] = asked
    if asked and asked != st.session_state.get("_prog_qp"):  # a new address: one naming no program says so
        if asked in C.CALENDARS:  # one closed to this role opens their own program without a word (_may_open)
            st.session_state.pop(UNKNOWN_KEY, None)
        else:
            st.session_state[UNKNOWN_KEY] = (str(asked), "")
    cal = st.session_state.setdefault("prog_cal", mine or "ski")
    if not _may_open(ctx, cal):  # left open by a role that plans, or named in the address: their own program
        cal = st.session_state["prog_cal"] = _role_cal(ctx) or "ski"
    unknown = st.session_state.get(UNKNOWN_KEY)
    if unknown and not unknown[1]:  # said over the program it opened, while that program is on screen
        st.session_state[UNKNOWN_KEY] = (unknown[0], cal)
    elif unknown and unknown[1] != cal:
        st.session_state.pop(UNKNOWN_KEY, None)
    # The address always names the program on screen, so a link to a program (from Home or Details),
    # Back, refresh and a shared link all open the program they say.
    st.session_state["_prog_qp"] = cal
    if asked != cal:
        st.query_params["cal"] = cal
    return cal


def _go_cal(key: str) -> None:
    st.session_state["prog_cal"] = key
    st.session_state.pop(UNKNOWN_KEY, None)


UNKNOWN_KEY = "_prog_unknown_cal"  # a ?cal= naming no program this viewer may open, said until another is picked


def close_cal(raw: str, keys: list[str]) -> str:
    """The program a mistyped or shortened ?cal= most likely meant ('eq' or 'equestrain' -> 'equestrian'), among
    `keys`: one whose key or name starts with it, else the closest by key or name (difflib); '' when none is close."""
    import difflib
    raw = str(raw or "").strip().lower()
    if not raw:
        return ""
    words: dict[str, str] = {}
    for k in keys:
        words.setdefault(k.lower(), k)
        words.setdefault(calendars.label(k).lower(), k)
    if len(raw) >= 2:
        starts = [k for w, k in words.items() if w.startswith(raw)]
        if len(set(starts)) == 1:
            return starts[0]
    found = difflib.get_close_matches(raw, list(words), n=1, cutoff=0.6)
    return words[found[0]] if found else ""


# "Did you mean Equestrian?" reads as a link (it opens that program), on the line's own baseline.
UNKNOWN_CSS = """<style>
.st-key-prog_cal_unknown { align-items:baseline !important; }
.st-key-prog_cal_near button { min-height:0; padding:0 .1rem; line-height:1.6; }
.st-key-prog_cal_unknown p { line-height:1.6; }
.st-key-prog_cal_near button p { color:var(--rb-link); text-decoration:underline; text-underline-offset:2px; }
</style>"""


def _unknown_cal(ctx: ui.Context, cal: str) -> None:
    """One line above the board when the address named no program this viewer may open, in Home's words ('No program
    called "eq": showing Recreation.'), then 'Did you mean Equestrian?' (a button that opens it) when one is close."""
    raw, shown = st.session_state.get(UNKNOWN_KEY) or ("", "")
    if not raw or shown != cal:
        return
    from .manager_home import unknown_words  # Home says it the same way (manager_home imports this module)
    near = close_cal(raw, _programs_for(ctx))
    st.html(UNKNOWN_CSS)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="prog_cal_unknown"):
        st.markdown(f"<p class='rb-muted' style='margin:0'>{html.escape(unknown_words(raw, calendars.label(cal)))}</p>",
                    unsafe_allow_html=True, width="content")
        if near and near != cal:
            st.button(f"Did you mean {calendars.label(near)}?", key="prog_cal_near", type="tertiary",
                      on_click=_go_cal, args=(near,))


def _out_of_season(key: str, days) -> bool:
    """True when the program runs only in some seasons (CALENDARS' optional "seasons") and none of `days` falls in
    one, by rules.season_for (which judges a sample-world day on its template day). A calendar with no "seasons"
    runs all year, so it is never out of season."""
    runs = C.CALENDARS.get(key, {}).get("seasons")
    return bool(runs) and all(rules.season_for(d) not in runs for d in days)


def _season_line(key: str, day: date) -> str:
    """An empty week out of season, in words: "Moab Rafting runs in spring, summer and fall (Apr 16 to Nov 24):
    nothing is booked in winter." From CALENDARS[key]["seasons"] and config.SEASONS: the first season's start to the
    last one's end, going round the year (Winter runs Nov 25 to Apr 15); no dates when its seasons aren't one run."""
    runs = C.CALENDARS[key]["seasons"]
    order = [s for s in C.SEASONS if s[0] in runs]
    names = [s[0] for s in C.SEASONS]
    firsts = [i for i, n in enumerate(names) if n in runs and names[i - 1] not in runs]
    span = ""
    if len(firsts) == 1:  # one run of seasons: from its first season's start to its last one's end
        order = [C.SEASONS[(firsts[0] + j) % len(names)] for j in range(len(order))]
        (sm, sd), (em, ed) = order[0][1], order[-1][2]
        first = ui.keep_together(f"{date(2000, sm, sd):%b} {sd}")  # each date whole ("Apr 16")
        span = f" ({first} to {ui.keep_together(f'{date(2000, em, ed):%b} {ed}')})"
    words = [s[0].lower() for s in order]
    when = ", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else words[0]
    return f"{calendars.label(key)} runs in {when}{span}: nothing is booked in {rules.season_for(day).lower()}."


def _programs_for(ctx: ui.Context) -> list[str]:
    """The programs this role may open on Program schedules, grouped as "My calendars" on Calendar: every one but
    "other", and for a staff member or volunteer none of _PLANNER_CALS (_may_open). The toolbar's Program picker
    lists exactly these."""
    return [k for keys in calendars.groups().values() for k in keys if k != "other" and _may_open(ctx, k)]


# The order a week's worst count is told in (the chips' order): no instructor, needs people, a conflict, staffing
# unknown; only ready left reads "all ready".
_WORST_ORDER = ("no_instructor", "need_people", "conflicts", "staffing_unknown")


def _week_records(ctx: ui.Context, monday: date) -> list[dict]:
    """The bookings a program's week board shows by default for this week, every program at once: each booking once
    (ctx.fold_ski), no staff shifts, nothing cancelled, and a staff member's or volunteer's own time off only."""
    evs = ctx.fold_ski(ui.in_range(ctx.snap.events, monday, monday + timedelta(days=6)))
    if evs.empty:
        return []
    evs = evs[~evs["event_type"].isin(C.SHIFT_LIKE_TYPES) & (evs["status"] != "cancelled")]
    return _own_time_off_only(ctx, evs).to_dict("records")


def _chip_numbers(records: list[dict], ctx: ui.Context) -> dict[str, int]:
    """The chips' counts (calendar_view.chip_counts, the Calendar's own) under Home's chip names (views/chips.py):
    no_instructor, need_people, conflicts, staffing_unknown, ready."""
    from . import calendar_view as cv
    got = cv.chip_counts(records, ctx)
    return {name: int(got.get(key, 0)) for key, name in _CHIP_NAMES.items()}


def _worst_words(records: list[dict], ctx: ui.Context) -> str:
    """A program's worst count for the week, in the chips' words: "✕ 1 needs an instructor", "! 2 need people",
    "✓ all ready"; "" when nothing on it is a staffed program, "nothing this week" when it holds nothing."""
    from . import chips
    if not records:
        return "nothing this week"
    n = _chip_numbers(records, ctx)
    kind = next((k for k in _WORST_ORDER if n.get(k)), "")
    if kind:
        return chips.label(kind, n[kind])
    return "✓ all ready" if n.get("ready") else ""


# The picked program is drawn in the toolbar's one-line box (340 px, 290 of them for its words), which can't wrap:
# a longer choice is cut off (cp3a layout check: "Group estimates (not booked) · nothing left this week" ran 32 px
# past it at 1366 px). Measured in the browser, a choice of this many characters is at most 287 px wide, "Community
# · ✕ 12 need an instructor this week" the widest. _program_choice drops the name's words in brackets first, then a
# count's "this week".
PICKER_CHARS = 46
_THIS_WEEK = " this week"


def _program_choice(key: str, words: dict[str, str]) -> str:
    """A choice in the Program picker: "Recreation · ✕ 1 needs an instructor this week", "Equestrian · ✓ all ready".
    It shows whole in its one-line box (PICKER_CHARS): a longer one drops the name's words in brackets (picker_name),
    then its "this week" ("SLC School District · ✕ 2 need an instructor"); the week's chips under it say the rest."""
    said = words.get(key, "")
    if not said:
        return calendars.label(key)
    short = said[:-len(_THIS_WEEK)] if said.endswith(_THIS_WEEK) else said
    tries = [f"{calendars.label(key)} · {said}", f"{picker_name(key)} · {said}", f"{picker_name(key)} · {short}"]
    return next((t for t in tries if len(t) <= PICKER_CHARS), tries[-1])


def _picker_words(ctx: ui.Context, monday: date, keys: list[str]) -> dict[str, str]:
    """Each program's worst count for the week shown (_worst_words), worked out once per run; "out of season" for a
    program with nothing that week that doesn't run then (_out_of_season). In this week, what has ended is left out
    (a lesson that ended without an instructor needs nobody now, as Fix first and the Short strip say), and a count
    says its scope: "✕ 2 need an instructor this week". "nothing left this week" only once all of it has ended: a
    program whose bookings still to come need no staffing (estimates, an offering nobody booked) gives its name alone
    (cp3a layout check: Group estimates read "nothing left this week" beside estimates still to come)."""
    week = _week_records(ctx, monday)
    days = [monday + timedelta(days=i) for i in range(7)]
    this_week = monday <= ui.today(ctx) <= days[-1]
    now = pd.Timestamp(_now(ctx))
    left = [e for e in week if pd.Timestamp(e["end"]) > now] if this_week else week
    out = {}
    for k in keys:
        mine = [e for e in week if k in (e.get("cals") or ())]
        words = _worst_words([e for e in left if k in (e.get("cals") or ())], ctx) if mine else "nothing this week"
        if this_week and mine and words == "nothing this week":
            words = "nothing left this week"
        elif this_week and words and words[:1] in ("✕", "!", "\u26a0", "?"):
            words += " this week"
        out[k] = words
    return {k: "out of season" if w == "nothing this week" and _out_of_season(k, days) else w for k, w in out.items()}


# Text sizes past this one (access settings' scale) show the Program picker's choices as names only: "Ski & Snowboard
# · ✕ 12 need an instructor" would be cut in its one-line box (sample-labels, at 375 px with extra-large text), and
# a name's words in brackets go too (picker_name).
SHORT_PICKER = 1.0
# The program picked shows whole. Streamlit (1.68) draws the picked choice as the value of a one-line combobox input,
# which can't wrap, so it is never shortened with "…" and steps down a size in a narrow box (a phone with
# extra-large text), and its words are short enough there to fit (SHORT_PICKER, picker_name: the longest name, "SLC
# School District", is 175 px of the 229 px the box has at 375 px with extra-large text).
PICKER_CSS = """<style>
.st-key-prog_pick [data-testid="stSelectbox"] [role="group"] { container: rb-pick / inline-size; }
.st-key-prog_pick [data-testid="stSelectbox"] input[role="combobox"] { text-overflow: clip !important; min-width: 0;
  overflow-wrap: normal; word-break: normal; }
@container rb-pick (max-width: 17rem) {
  .st-key-prog_pick [data-testid="stSelectbox"] input[role="combobox"] { font-size: .9em; } }
/* One toolbar row on a computer, 1366 px beside the menu (cp3a #21): the picker, Today, the arrows, then the week's
   title with Help. As on the Calendar, its gaps are half the usual, and a title longer than the room left wraps
   between words beside the arrows instead of taking a row of its own. A phone keeps its own layout. */
@media (min-width: """ + str(access.PHONE_MAX_PX + 1) + """px) {
  .st-key-prog_toolbar, .st-key-prog_title { column-gap: .5rem !important; }
  [data-testid="stLayoutWrapper"]:has(> .st-key-prog_title) { min-width: min(100%, 21.5rem) !important; }
}
</style>"""


def picker_name(key: str) -> str:
    """A program's name for the one-line Program picker on a phone or with larger text: the words before a bracket,
    so "Group estimates (not booked)" reads "Group estimates" and the box never cuts it off."""
    name = calendars.label(key)
    return name.split(" (")[0].strip() or name


def _program_picker(ctx: ui.Context, cal: str, monday: date | None = None) -> None:
    """The Program picker: one drop-down of the programs this role may open (_programs_for), each with its worst
    count for the week shown. In the toolbar on a computer, in place of the side list (so seven days fit across
    beside the menu at 1366 px); above the page on a phone, the whole width. The picked one shows in a one-line box
    that can't wrap, so on a phone, with larger text or with the easier-to-read font (wider, its letters spaced) each
    choice is the program's name only (SHORT_PICKER, picker_name): the week's chips under it still count what this
    program needs."""
    if st.session_state.get("prog_pick") != cal:
        st.session_state["prog_pick"] = cal
    keys = _programs_for(ctx)
    phone = ui.is_phone()
    if phone or ui.text_scale() > SHORT_PICKER or ui.settings().readable:
        choice = picker_name
    else:
        words = _picker_words(ctx, monday or _week(ctx), keys)

        def choice(k: str) -> str:
            return _program_choice(k, words)
    st.selectbox("Program", keys, key="prog_pick", on_change=_picked_cal, label_visibility="collapsed",
                 format_func=choice, width="stretch" if phone else 340)
    st.html(PICKER_CSS)


def _selector(ctx: ui.Context, cal: str) -> None:
    """On a phone: one drop-down (a list of programs would fill the screen)."""
    _program_picker(ctx, cal)


def _page_name(cal: str) -> str:
    return f"Program schedules · {calendars.label(cal)}"


def week_span(monday: date) -> str:
    """The week in the title, as the Calendar writes one: "December 14–20, 2026" (a closed en dash inside one
    month, with word joiners, U+2060, never seen or read out, so "14–20" stays whole when a long title wraps),
    "Dec 28 – Jan 3, 2027" across months (each date whole)."""
    sunday = monday + timedelta(days=6)
    if monday.month == sunday.month:
        return f"{monday:%B} {monday.day}\u2060–\u2060{sunday.day}, {sunday.year}"
    return f"{monday:%b}\u00a0{monday.day} – {sunday:%b}\u00a0{sunday.day}, {sunday.year}"


def _week_bar(ctx: ui.Context, monday: date, cal: str, last: date | None = None) -> list[date]:
    """The week's toolbar and title. `last` is the last day this program's data covers: the next-week arrow
    stops there (past it every week would look empty) and says why."""
    today = ui.today(ctx)
    span = week_span(monday)
    stop = last is not None and monday + timedelta(days=7) > last
    why = f"The data ends {last:%a %b} {last.day}" if stop else "Next week"
    if stop:
        ui.name_button("prog_next", f"Next week: {why[0].lower()}{why[1:]}")
    # A row that wraps on a narrow screen (st.columns would stack every button on its own line).
    with st.container(key="prog_toolbar", horizontal=True, vertical_alignment="center", gap="small"):
        if not ui.is_phone():  # a phone has the picker above the page (_selector)
            _program_picker(ctx, cal, monday)
        st.button("Today", key="prog_today", on_click=ui.set_day, args=(today,),
                  help=f"Go to the week of {today:%A, %B} {today.day}")
        st.button("", key="prog_prev", on_click=_step, args=(-1,), icon=":material/chevron_left:",
                  help="Previous week")
        st.button("", key="prog_next", on_click=_step, args=(1,), icon=":material/chevron_right:", help=why,
                  disabled=stop)
        with page_help.title_row("prog_title"):
            page_help.title_beside(PAGE, _page_name(cal), f"Week of {span}")
    ui.had_day_line(ctx, PAGE)  # a fresh visit to a day gone by opens on today's week, and offers that day once
    return [monday + timedelta(days=i) for i in range(7)]


# ---------------------------------------------------------------------------
# Shared bits
# ---------------------------------------------------------------------------
def _cell(text: str, cal: str = "", cls: str = "", small: str = "", tip: str = "", ids=(),
          heading: str = "", *, ctx: ui.Context | None = None, counts: bool = True, marks_only: bool = False,
          pin: int | None = None) -> str:
    """One booking in a board. The hover tip is also written out for screen readers (hover alone
    can't be reached by keyboard or touch). With event ids it is a button that opens them in the
    Details pop-up (several ids open as a list under `heading`). Given this session's `ctx`, it is
    colored by the loudest status among them (roundup/readiness.py), with the status's icon and words:
    never color alone. Without a ctx it shows no status at all, never another session's. A time, a date or a name
    in it is never split across two lines in a narrow column ("9:00 AM", ui.keep_together), nor a count from its
    noun ("2 riders", ui.keep_counts; `counts=False` for a week of narrow day columns whose text is all counts,
    which would then need more width than the screen has). `marks_only`: a board of codes in seven narrow day
    columns (Ski's Week) shows the status's mark and color, and its words go to the hover tip and screen readers
    (the board's key says what each mark means), so no column needs the width of "instructor". `pin`: its number in
    Home's Needs you today (fixfirst.pins), a navy badge before its words and said aloud, as on the Team day's bars."""
    words: list[str] = []
    if ids and ctx is not None:
        worst, conflict = ctx.worst(list(ids))
        marks = []
        if worst is not None:
            cls += f" rb-st-{worst.key}"
            if worst.problem:
                label = worst.label if len(ids) == 1 else f"{worst.label} (and more)"
                marks.append(worst.icon)
                if marks_only:
                    words.append(label)
                else:
                    small = " · ".join(x for x in (label, small) if x)
        if conflict:
            cls += " rb-conflict"
            if marks_only:
                marks.append("\u26a0\ufe0e")
                words.append("Conflict")
            else:
                small = " · ".join(x for x in ("\u26a0\ufe0e Conflict", small) if x)
        # Published Roundup plans changed it lately (ui.changes; a draft keeps its own look): a small mark, last,
        # so it is the first thing a narrow cell can do without.
        if any(ui.changes(ctx, ctx.by_id[i]) for i in dict.fromkeys([*ids, *ctx.kept_ids(ids)]) if i in ctx.by_id):
            cls += " rb-changed"
            if marks_only:
                marks.append(ui.CHANGED_MARK)
                words.append(ui.CHANGED_WORDS)
            else:
                small = " · ".join(x for x in (small, ui.CHANGED_LABEL) if x)
        if marks:  # the status's mark (and with marks_only the conflict's), never on a line of its own
            text = "\u00a0".join([*marks, text])
    # A range of times may wrap after its dash, each time whole ("8:00 AM–" then "9:00 AM", ui.keep_times): a narrow
    # day column at extra-large text never cuts it (cp3a #28).
    sub = f"<small>{html.escape(ui.keep_counts(small).replace('–' + ui.WJ, '–' + ui.ZWSP))}</small>" if small else ""
    hover = " · ".join(x for x in (tip, *words) if x)
    title = f' title="{html.escape(hover)}"' if hover else ""
    extra = tip[len(text):].lstrip(" ·") if tip.startswith(text) else tip
    extra = " · ".join(x for x in (extra, *words) if x)
    said = f"<span class='rb-sr'> · {html.escape(extra)}</span>" if extra else ""
    inner = f"{html.escape(ui.keep_counts(text) if counts else ui.keep_together(text))}{sub}{said}"
    if pin:
        inner = (f'<span class="rb-cell-pin" aria-hidden="true">{int(pin)}</span>{inner}'
                 f"<span class='rb-sr'> · Needs you today {int(pin)}</span>")
    if ids:
        return (f'<button type="button" class="rb-cell rb-cal-{cal or "other"} {cls}"{title}'
                f'{ui.open_attr(ids, heading)}>{inner}</button>')
    return f'<span class="rb-cell rb-cal-{cal or "other"} {cls}"{title}>{inner}</span>'


# A cell's Needs you today number (_cell's `pin`), as the Team day's bars carry theirs (team_day's .rb-td-pin).
PIN_CSS = ("<style>.rb-cell-pin { display:inline-flex; align-items:center; justify-content:center; min-width:1.15em; "
           "padding:0 .2em; margin-right:.3em; border-radius:.6em; background:var(--rb-heading); color:var(--rb-card); "
           "font-weight:700; font-size:.85em; line-height:1.15; vertical-align:.05em; }</style>")


def pin_of(ctx: ui.Context, pins: dict | None, eid: str) -> int | None:
    """A booking's Needs you today number among `pins` (fixfirst.pins), on it or on the row that shows its twin."""
    if not pins:
        return None
    eid = str(eid)
    return pins.get(eid) or pins.get(ctx.twin_of.get(eid, "")) or next(
        (n for k, n in pins.items() if ctx.twin_of.get(str(k)) == eid), None)


# A cell with nothing in it, or only a muted placeholder ("—"): drawn as cards, such cells are left out.
_BLANK = re.compile(r"""^\s*(?:<span class=['"]rb-muted['"]>[^<]*</span>)?\s*$""")


def _board(first_col: str, header: list[str], rows: list[tuple], totals: str = "", name: str = "",
           cls: str = "", subs: list[str] | None = None, *, closed: list[str] | None = None) -> None:
    """A schedule grid with real row and column headers.

    Rows are (name, cells), (name, cells, css class) or (name, cells, css class, a flag): HTML under the name, such
    as Ski's "ⓘ Two resorts today"; cells None = a section heading. `totals` names a last column that sums the days
    (it isn't a day, so the board's spoken name leaves it out). `name`: what a screen reader calls the board, when
    its columns aren't days or half days; `cls`, a class for its frame. `subs`: a line under each column's heading,
    in `header`'s order (Ski's Day: how many instructors are free that half day). `closed`: each column's closed-day
    words in `header`'s order ("Closed: Christmas Day", closed_heads), said under its heading in grey hatching
    (CLOSED_CSS).
    """
    subs = list(subs or [])
    shut = list(closed or [])

    def _th(i: int, h: str) -> str:
        sub = subs[i - 1] if 0 < i <= len(subs) and subs[i - 1] else ""
        closed_words = shut[i - 1] if 0 < i <= len(shut) and shut[i - 1] else ""
        if closed_words:
            return (f"<th scope='col' class='rb-th-closed'>{html.escape(h)}"
                    f"<span class='rb-th-sub'>{html.escape(ui.keep_together(closed_words))}</span></th>")
        under = f"<span class='rb-th-sub'>{html.escape(sub)}</span>" if sub else ""
        return f"<th scope='col'>{html.escape(h)}{under}</th>"

    th = "".join(_th(i, h) for i, h in enumerate([first_col, *header, *([totals] if totals else [])]))
    # "Instructor schedule, Mon 12/7 to Sun 12/13" or "Instructor schedule: AM and PM"
    if not name:
        name = f"{first_col} schedule"
        if len(header) > 2:
            name += f", {header[0]} to {header[-1]}"
        elif header:
            name += ": " + " and ".join(h.split(" · ")[0] for h in header)
    name = html.escape(name)
    body = []
    # Each cell carries its column's name, so a phone can show the board as stacked cards (one per row).
    labels = [html.escape(re.sub(r"<[^>]+>", "", h), quote=True) for h in [*header, *([totals] if totals else [])]]
    for row in rows:
        label, cells = row[0], row[1]
        row_cls = row[2] if len(row) > 2 else ""
        flag = row[3] if len(row) > 3 else ""
        if cells and all(_BLANK.match(str(c or "")) for c in cells):
            row_cls = f"{row_cls} rb-blank".strip()  # as cards (a phone), it says "None", not an empty card
        if cells is None:
            body.append(f"<tr class='rb-section'><td colspan='{len(header) + 1 + bool(totals)}'>{html.escape(label)}</td></tr>")
        else:
            body.append(f"<tr class='{row_cls}'><th scope='row' class='rb-name'>{html.escape(label)}{flag}</th>"
                        + "".join(f"<td data-label=\"{labels[i] if i < len(labels) else ''}\">{c}</td>"
                                  for i, c in enumerate(cells)) + "</tr>")
    # A wide board scrolls sideways on a phone: the region can take keyboard focus so it can be scrolled
    # with the arrow keys, and is named for screen readers.
    st.markdown(f"<div class='{f'rb-board-wrap {cls}'.strip()}' role='region' aria-label=\"{name}\" tabindex='0'>"
                f"<table class='rb-board'>"
                f"<caption class='rb-sr'>{name}</caption><thead><tr>{th}</tr></thead>"
                f"<tbody>{''.join(body)}</tbody></table></div>", unsafe_allow_html=True)


def _day_head(d: date, today: date) -> str:
    return f"{d:%a} {d.month}/{d.day}" + (" · today" if d == today else "")


def closed_heads(ctx: ui.Context, days: list[date]) -> dict[date, str]:
    """The days shown that are closed, each with its words for the day's head: "Closed: Christmas Day" (a red day,
    or a closure on the calendars that names no place: rules.closed_days, the one source Booking reads too). The
    bookings on a closed day still show under its head; nothing is hidden or flagged for it."""
    if not days:
        return {}
    shut = rules.closed_days(days[0], days[-1], ctx.snap.events)
    return {d: f"{kind}: {name}" if name else kind for d, (kind, name) in shut.items() if kind == rules.CLOSED}


# A closed day said in a day's head: grey hatching with its words (never color alone), on the week's cards and on a
# table board's column head (_board's `closed`).
CLOSED_CSS = """<style>
.rb-closed-day, .rb-board thead th.rb-th-closed .rb-th-sub { display:block; margin:.15rem 0 .1rem; padding:.05rem .35rem;
  border:1px solid var(--rb-border); border-radius:4px; color:var(--rb-ink); font-size:.78rem; font-weight:600;
  line-height:1.35; text-transform:none; letter-spacing:normal; white-space:normal; overflow-wrap:normal;
  word-break:normal; background:repeating-linear-gradient(135deg, var(--rb-surface) 0 4px, var(--rb-card) 4px 8px); }
</style>"""


def _day_pick(d: date, today: date) -> str:
    """A day in a week's day picker (Ski's Day, Equestrian's Day sheet): "Sat 19", "Sat 19 · today". The week is on
    the page already, so the month is left out and all seven days fit one row beside the menu at 1366 px."""
    return f"{d:%a} {d.day}" + (" · today" if d == today else "")


def _tab_slug(label: str) -> str:
    """'Week at a glance' -> 'week-at-a-glance': how the address names a tab."""
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


# A tab that was renamed: a link or a bookmark made with its old name still opens it. Ski's Front of house and Back
# of house are one Volunteer shifts tab now (view_ski opens it on that sheet), and its Salesforce match is in the
# Audit's Half-day totals (a role without the Audit gets its first tab).
_OLD_TABS = {"week-at-a-glance": "week", "front-of-house": "volunteer-shifts", "back-of-house": "volunteer-shifts",
             "salesforce-match": "audit",
             # Equestrian's two comparisons are one Does it match? tab now (views/match_view.py).
             "sheet-and-outlook": "does-it-match", "sheet-and-gomeddo": "does-it-match",
             # Lodge's Plan vs reserved folded into Rooms by night's bottom rows (Groups & holds' old addresses too).
             "plan-vs-reserved": "rooms-by-night", "lodge-rooms-by-night": "rooms-by-night"}
_OLD_SKI_AREAS = {"front-of-house": "front of house", "back-of-house": "back of house"}


def _tabs(view: str, labels: list[str], first: str | None = None):
    """A program view's tabs. The open tab stays open when the week changes, comes back when you return to
    the program, and is kept in the address (?tab=volunteer-spots), so a reload or a shared link opens it.
    Tab names never carry counts: a name that changes would lose the place. `first`: the tab it opens on when
    nothing names one (the first tab when it isn't given or isn't among them); the address leaves it out."""
    key = f"prog_tab_{view}"
    first = first if first in labels else labels[0]
    by_slug = {_tab_slug(t): t for t in labels}
    kept = st.session_state.setdefault("_prog_tabs", {})
    asked = str(st.query_params.get("tab") or "").lower()
    asked = asked if asked in by_slug else _OLD_TABS.get(asked, asked)
    if asked and asked != st.session_state.get("_prog_tab_qp") and asked in by_slug:
        st.session_state[key] = by_slug[asked]  # a link or a reload names the tab
    elif key not in st.session_state and kept.get(view) in labels:
        st.session_state[key] = kept[view]  # back on this program: the tab it was on
    elif st.session_state.get(key) not in labels and first != labels[0]:
        st.session_state[key] = first  # nothing names one: the tab this role opens on
    shown = st.tabs(labels, key=key, on_change="rerun")
    now = st.session_state.get(key)
    now = now if now in labels else first
    kept[view] = now
    slug = "" if now == first else _tab_slug(now)
    st.session_state["_prog_tab_qp"] = slug
    if slug and st.query_params.get("tab") != slug:
        st.query_params["tab"] = slug
    elif not slug and "tab" in st.query_params:
        del st.query_params["tab"]
    return shown


# The sources each view reads (data.SourceTime keys). A week that reaches past where one stops says so in one
# line, and the next-week arrow stops at the last day any of them covers.
_VIEW_SOURCES = {"ski": ("ski", "sf:offerings", "outlook"), "equestrian": ("equestrian", "outlook"),
                 "lodge": ("sf:gomeddo_reservations",), "groups": ("outlook", "sf:group_estimates"),
                 "interns": ("outlook",), "vehicles": ("outlook",), "volunteers": ("outlook", "handson"),
                 "week": ("outlook", "sf:offerings")}


def _data_end(ctx: ui.Context, view: str) -> date | None:
    """The last day any of this view's sources covers (None: not known)."""
    ends = data.source_ends(ctx.snap)
    days = [ends[k] for k in _VIEW_SOURCES.get(view, ()) if k in ends]
    return max(days) if days else None


def _stops_note(line: str) -> None:
    if line:
        st.markdown(f"<div class='rb-note' role='note'>{icons.icon('info')}<span>{html.escape(line)}</span></div>",
                    unsafe_allow_html=True)


def _halves(ev) -> list[str]:
    s, e = ev["start"].time(), ev["end"].time()
    out = ["AM"] if s < NOON else []
    if ev["end"].date() > ev["start"].date() or (e > NOON and (s >= NOON or e > HALF_PAST)):
        out.append("PM")
    return out


# ---------------------------------------------------------------------------
# Ski & Snowboard: the daily board
# ---------------------------------------------------------------------------
def _ski_events(ctx: ui.Context, first: date, last: date) -> pd.DataFrame:
    ev = ui.in_range(ctx.snap.events, first, last)
    return _own_time_off_only(ctx, ev[ev["source"] == "ski_schedule"])


def _ski_offers(ctx: ui.Context, first: date, last: date) -> pd.DataFrame:
    """What Salesforce has for Ski & Snowboard (bookable lesson types with their sign-ups), cancelled left out."""
    ev = rules.active(ui.in_range(ctx.snap.events, first, last))
    return ev[(ev["source"] == "portal") & (ev["cal"] == "ski")]


def _volunteer_ids(ctx: ui.Context) -> set[str]:
    staff = ctx.snap.staff
    return set(staff.loc[staff["role"] == "volunteer", "staff_id"])


def _now(ctx: ui.Context):
    """Utah's clock as the day's lists count from it (todo.now_for): what has ended by then needs nobody."""
    from ..todo import now_for
    return now_for(ctx.snap.mode, ui.today(ctx))


def ski_lessons(ctx: ui.Context) -> pd.DataFrame:
    """The ski sheet's lessons joined to this session's merged events (skidays.lessons, with Roundup's approved time
    off), one row each: what the Day tab's Short strip, its Who could cover and Two resorts today, the Audit's
    AUD-10 and the managers' checks count, so they count the lessons the TV board and the Ski lessons page count.
    Worked out once a run."""
    found = ctx.__dict__.get("_rb_ski_lessons")
    if found is None:
        plans = ctx.plans
        found = skidays.lessons(ctx.snap.events, ctx.snap.ski_rows, staff=ctx.snap.staff,
                                off=lambda sid, start, end: planning.off_during(plans, sid, start, end))
        ctx.__dict__["_rb_ski_lessons"] = found
    return found


def _sheet_rows(ctx: ui.Context) -> dict[str, dict]:
    """The ski sheet's lessons on the grid by event id (skidays.lesson_rows: cancelled ones too, each with its section,
    type and initials): what a board line reads a lesson's type from. Worked out once a run."""
    found = ctx.__dict__.get("_rb_ski_sheet_rows")
    if found is None:
        rows = skidays.lesson_rows(getattr(ctx.snap, "ski_rows", None))
        found = {str(r["event_id"]): r for r in rows.to_dict("records")} if not rows.empty else {}
        ctx.__dict__["_rb_ski_sheet_rows"] = found
    return found


def ski_label(ev: dict, ctx: ui.Context) -> str:
    """A ski sheet lesson as Ski lessons says it: its type in plain words, then the participant's initials ("Private
    lesson · R.B.", "Group lesson · 3 participants"; skidays.lesson_words, never "Single" or a discipline). The ski
    Day board's lines and its Need an instructor list say it so; anything not on the sheet keeps its own title."""
    title = str(ev.get("title") or "")
    row = _sheet_rows(ctx).get(str(ev.get("event_id")))
    return title if row is None else skidays.lesson_label(row, title, ev.get("booked"))


def ski_needs(ctx: ui.Context) -> dict[str, str]:
    """A sheet lesson's event id -> what it needs (skidays: "none", nobody teaches it; "draft", only a draft does)."""
    found = ski_lessons(ctx)
    if found.empty:
        return {}
    return dict(zip(found["event_id"].astype(str), found[skidays.NEED].fillna("").astype(str)))


def _two_resorts(ctx: ui.Context, day: date) -> set[str]:
    """The instructors teaching at two resorts or more on `day` (SKI-PREF-02, skicover.two_resorts): staff ids."""
    found = skicover.two_resorts(ski_lessons(ctx), day, day)
    return set(found["staff_id"].astype(str)) if not found.empty else set()


# Ski's own marks on its boards: a check beside an instructor's name, the Day board's free counts under its half days'
# headings, and the Week's words. Each wraps between words, never inside one. The Day board grows with the page: no
# scroll box inside it.
SKI_CSS = """<style>
.rb-board .rb-name .rb-flag { display:block; white-space:normal; font-weight:600; font-size:.78rem;
  color:var(--rb-ink); margin-top:.1rem; }
.rb-skiweek .rb-board .rb-name { white-space:normal; min-width:6.5rem; }
.rb-board-wrap.rb-halves { max-height:none; }
.rb-stat.rb-stat-red { border:2px solid var(--st-no_instructor-border); }
.rb-cell.rb-sync.rb-sync-check { border-left-style:dashed; border-left-color:var(--st-unknown-border); }
.rb-cell.rb-sync.rb-sync-check small { color:var(--rb-ink); font-weight:700; }
.rb-board thead th .rb-th-sub { display:block; margin-top:.1rem; font-size:.8rem; font-weight:600; text-transform:none;
  letter-spacing:normal;
  color:var(--rb-muted); white-space:normal; }
</style>"""


# How Salesforce's bookings line up with the sheet: checks (ⓘ), never a conflict's ⚠︎.
_SYNC_ICON = {"ok": "✔︎", "note": "ⓘ", "alert": "ⓘ"}


def _sync_cell(ctx: ui.Context, half: dict | None, empty: str = "Nothing in Salesforce") -> str:
    """One half day: what Salesforce has booked, and how that lines up with the ski sheet. Opens the
    half day's Salesforce lesson types."""
    if not half or not half["offerings"]:
        return f"<span class='rb-muted'>{html.escape(empty)}</span>"
    level, verdict = skisync.compare(half)
    small = f"{_SYNC_ICON.get(level, 'ⓘ')} {verdict}"
    if level in ("note", "alert"):
        small += f" (sheet: {skisync.sheet_text(half)})"
    # Salesforce with more than the sheet is a check (ⓘ, a dashed grey bar), never a conflict's colour.
    cls = {"alert": "rb-sync rb-sync-check", "ok": "rb-sync rb-sync-ok"}.get(level, "rb-sync")
    day = half["date"]
    return _cell(skisync.booked_text(half), "", cls, small, ids=list(half.get("offering_ids") or []),
                 heading=f"Booked in Salesforce · {day:%a %b} {day.day} {half['half']}", ctx=ctx, counts=False)


def _sheet_span(ctx: ui.Context) -> str:
    days = sorted(ctx.ski_sheet_days)
    if not days:
        return "No ski sheet has been imported yet."
    return f"The sheet covers {days[0]:%b} {days[0].day} – {days[-1]:%b} {days[-1].day}."


def _ski_stamp(ctx: ui.Context) -> str:
    """When each side was read, since the sheet and Salesforce arrive separately."""
    bits = [f"Salesforce as of {ui.fmt_stamp(ctx.snap.refreshed_at)}"]
    if ctx.snap.ski_imported_at:
        bits.append(f"ski sheet imported {ui.fmt_stamp(ctx.snap.ski_imported_at)}")
    return " · ".join(bits) + "."


def _offer_cell(ctx: ui.Context, ev: dict) -> str:
    cap, booked, left = ev["capacity"], ev["booked"], ev["spots_remaining"]
    text = f"{int(booked)} of {int(cap)} booked" if pd.notna(cap) and pd.notna(booked) else "Bookable"
    bits = []
    if pd.notna(left):
        bits.append(f"overbooked by {int(-left)}" if left < 0 else
                    ("full" if left == 0 else f"{int(left)} spot{'s' if left != 1 else ''} left"))
    if pd.notna(ev.get("waitlisted")) and ev["waitlisted"]:
        bits.append(f"{int(ev['waitlisted'])} waitlisted")
    return _cell(text, "ski", "rb-clash" if pd.notna(left) and left < 0 else "", " · ".join(bits), ev["title"],
                 ids=[ev["event_id"]], ctx=ctx)


def _ski_day_bookings(ctx: ui.Context, day: date) -> None:
    """A day the ski sheet doesn't cover: what Salesforce has booked, by lesson type."""
    offers = ui.on_day(_ski_offers(ctx, day, day), day)
    later = bool(ctx.ski_sheet_days) and day > max(ctx.ski_sheet_days)  # past the sheet's last day: not out yet
    sf_end = data.source_ends(ctx.snap).get("sf:offerings")
    if offers.empty and sf_end is not None and day > sf_end:
        # Past Roundup's copy of Salesforce too: not "nothing booked", just not in Roundup yet.
        st.info(("No sheet yet for this day. " if later else "Nothing on the ski sheet for this day. ")
                + f"Roundup's copy of Salesforce offerings ends {sf_end:%a %b} {sf_end.day}; this day isn't in it "
                f"yet. {_sheet_span(ctx)}")
        return
    if offers.empty:
        st.info(("No sheet yet for this day, and nothing booked in Salesforce." if later else
                 "Nothing on the ski sheet or in Salesforce for this day.") + f" {_sheet_span(ctx)}")
        return
    head = "No sheet yet for this day." if later else "The ski sheet doesn't cover this day."
    st.markdown(f"<div class='rb-banner' role='note'><strong>ⓘ {head}</strong> "
                f"{html.escape(_sheet_span(ctx))} Instructors show here once the sheet covers it. Until then, "
                "this is what is booked in Salesforce.</div>", unsafe_allow_html=True)
    recs = offers.sort_values(["title", "start"]).to_dict("records")
    booked = int(sum(e["booked"] for e in recs if pd.notna(e["booked"])))
    left = int(sum(max(e["spots_remaining"], 0) for e in recs if pd.notna(e["spots_remaining"])))
    waiting = int(sum(e["waitlisted"] for e in recs if pd.notna(e.get("waitlisted"))))
    pills = [_pill(booked, "booked in Salesforce"), _pill(left, "spots left", one="spot left"),
             _pill(waiting, "waitlisted") if waiting else ""]
    st.markdown(f"<div class='rb-stats'>{''.join(pills)}</div>", unsafe_allow_html=True)
    rows: list[tuple] = []
    for title in dict.fromkeys(e["title"] for e in recs):
        rows.append((title, ["".join(_offer_cell(ctx, e) for e in recs if e["title"] == title
                                     and skisync.half_of(e["start"]) == h) for h in skisync.HALVES]))
    rows.append(("All lessons", [_sync_cell(ctx, ctx.ski_sync.get((day, h)), "—") for h in skisync.HALVES],
                 "rb-total"))
    am, pm = C.SKI_HALF_DAYS["AM"], C.SKI_HALF_DAYS["PM"]
    _board("Lesson type", [f"AM · {rules.fmt_range(*_t(day, am))}", f"PM · {rules.fmt_range(*_t(day, pm))}"], rows)
    st.caption("Sign-ups per lesson type, from Salesforce. Salesforce doesn't list instructors: those come from "
               f"the ski sheet. {_ski_stamp(ctx)}")


# Short forms of the ski sheet's notes for the board (the pop-up and exports keep the full text).
_SHORT_NOTES = {ski.REQUESTED_NOTE: "★ requested", ski.REQUESTED_OPEN_NOTE: "★ instructor requested",
                ski.PREFERENCE_NOTE: "◆ preference on file", "Make-up lesson": "make-up"}


def _short_notes(notes: str) -> list[str]:
    out = []
    for part in (x.strip() for x in str(notes or "").split(";")):
        if part and not part.startswith("NOT STAFFED"):
            out.append(_SHORT_NOTES.get(part, part[:1].lower() + part[1:] if part.startswith("At ") else part))
    return out


def _with_volunteers(ids: list[str], ctx: ui.Context) -> str:
    """'with Sam R.' where volunteers may be named (first name and initial, ctx.volunteer_names_ok), else a count:
    'with 1 volunteer'. Never a full name."""
    if not ids:
        return ""
    if ctx.volunteer_names_ok:
        return "with " + ", ".join(people.short_name(ctx.staff_name(s)) for s in ids)
    return f"with {ui.plural(len(ids), 'volunteer')}"


def _ski_cell(ev: dict, ctx: ui.Context, vols: set[str], cls: str = "", cover: bool = False, desk=None,
             pin: int | None = None) -> str:
    """One booking on the ski Day board. A lesson's volunteers are named (first name and initial) only where
    volunteer names may show (ctx.volunteer_names_ok); otherwise counted: "with 1 volunteer" (_with_volunteers).
    `cover`: it needs an instructor (its Find someone is above the board, _ski_find_list). `desk`: check-in
    (views/checkin_view.Desk): its participants' chips go after the cell (Desk.fill puts them on the lesson's first
    copy on the board), and "Only who isn't here yet" folds a lesson where everyone is here."""
    eid = str(ev["event_id"])
    # A lesson that needs an instructor is never folded: the red must still stop the eye.
    if desk is not None and not cover and "rb-unstaffed" not in cls and desk.folds(eid):
        return _cell(f"✓ All here · {desk.initials(eid)}", "ski", f"{cls} rb-ci-folded".strip(), tip=ev["title"],
                     ids=[eid], ctx=ctx, pin=pin)
    cell = _ski_cell_only(ev, ctx, vols, cls, pin=pin)
    return cell + (desk.marker(eid) if desk is not None else "")


def _ski_cell_only(ev: dict, ctx: ui.Context, vols: set[str], cls: str = "", pin: int | None = None) -> str:
    helpers = [s for s in ev["staff"] if s in vols]
    # The note lines as Details shows them: nobody who said they can't make it, volunteers named only where allowed.
    notes = people.shown_notes(ev, ctx.roster, ctx.volunteer_names_ok, plans=ctx.plans)
    label = ski_label(ev, ctx)  # "Private lesson · R.B.", as Ski lessons says it (L10)
    bits = []
    if ev["event_type"] == "individual lesson":
        bits += [_with_volunteers(helpers, ctx), *_short_notes(notes)]
    else:
        if pd.notna(ev.get("booked")) and "participant" not in label:  # "Group lesson · 3 participants" said it
            bits.append(f"{int(ev['booked'])} on the roster")
        crew = len([s for s in ev["staff"] if s not in vols])
        if crew > 1:
            bits.append(f"{crew} instructors")
        if helpers:
            bits.append(f"{len(helpers)} volunteer{'s' if len(helpers) > 1 else ''}")
    if ev["status"] == "cancelled":
        cls += " rb-cancelled"
        bits.insert(0, "cancelled")
    tip = " · ".join(x for x in [label, notes] if x)
    return _cell(label, "ski", cls, " · ".join(b for b in bits if b), tip, ids=[ev["event_id"]], ctx=ctx, pin=pin)


def _after_ski(key: str) -> str:
    """What a ski board's widget keys carry right after their "ski_": nothing on Program schedules, "home_" for
    Home's copy (ski_day_board's `key`), so the two never share a key and SHORT_STRIP_CSS styles both."""
    return f"{key}_" if key else ""


def _ski_day(ctx: ui.Context, day: date, *, key: str = "", desk=None, home: bool = False,
             pins: dict | None = None) -> None:
    """The day's instructors by half day. `key` goes in its widgets' keys (_after_ski). `desk`: front-desk check-in
    (views/checkin_view.Desk; None draws the board as it always was): Check in under each instructor's name and each
    lesson's participants, and "Only who isn't here yet" leaves out the rows and folds the lessons that are done.
    `home` (Home's picture, design 3.5): the board alone, under Home's own all-day line: no all-day row of its own, no
    "Show" picker, no counts above it, no Booked in Salesforce row (the ski Audit's Half-day totals hold it) and no
    "How to read this board" (Help holds it); a lesson Needs you today lists carries its number (`pins`)."""
    evs = ui.on_day(_ski_events(ctx, day, day), day)
    if evs.empty:
        if not home:
            _ski_day_bookings(ctx, day)
        return
    vols = _volunteer_ids(ctx)
    banners = evs[evs["all_day"] & ~evs["event_type"].isin([*calendars.STAFF_TYPES, *C.SHIFT_LIKE_TYPES])]
    if not banners.empty and not home:
        st.markdown("<div class='rb-allday-row'><span class='rb-allday-label'>All day</span>" + "".join(
            f"<span class='rb-allday rb-cal-ski'>{html.escape(t)}</span>" for t in banners["title"]) + "</div>",
            unsafe_allow_html=True)
    timed = evs[~evs["all_day"]]
    shifts = timed[timed["event_type"].isin(C.SHIFT_LIKE_TYPES)]
    off = evs[evs["event_type"] == "time off"]
    on_call = {s for ids in evs.loc[evs["event_type"] == "on call", "staff"] for s in ids}
    flex = on_call | {s for ids in evs.loc[evs["event_type"] == "flex", "staff"] for s in ids}
    work = timed[~timed["event_type"].isin([*C.SHIFT_LIKE_TYPES, *calendars.STAFF_TYPES])]

    cells: dict[str, dict[str, list[str]]] = {}
    on_shift = {s for ids in shifts["staff"] for s in ids}
    supervisors = {s for t, ids in zip(shifts["title"], shifts["staff"]) if "supervisor" in t.lower() for s in ids}
    unstaffed: dict[str, list[str]] = {"AM": [], "PM": []}
    # A lesson that needs an instructor (skidays: nobody teaches it, the one on it is on time off, or only a draft
    # covers it) is never folded at the desk (its Find someone is above the board), and an instructor at two resorts
    # gets a check beside their name: for a role that plans.
    plans = ui.plans_here(ctx)
    needs = ski_needs(ctx) if plans else {}
    for ev in work.sort_values("start").to_dict("records"):
        halves = _halves(ev)
        crew = [s for s in ev["staff"] if s not in vols]
        cover = needs.get(str(ev["event_id"])) in (skidays.NONE, skidays.DRAFT)
        if not crew and ev["event_type"] == "individual lesson":
            if ev["status"] == "cancelled":
                continue  # nobody needs to staff it
            cell = _ski_cell(ev, ctx, vols, "rb-unstaffed", cover=cover, desk=desk,
                             pin=pin_of(ctx, pins, ev["event_id"]))
            for h in halves:
                unstaffed[h].append(cell)
            continue
        cell = _ski_cell(ev, ctx, vols, cover=cover, desk=desk, pin=pin_of(ctx, pins, ev["event_id"]))
        for sid in crew:
            for h in halves:
                cells.setdefault(sid, {"AM": [], "PM": []})[h].append(cell)
    for ev in off.to_dict("records"):
        for sid in ev["staff"]:
            for h in _halves(ev):
                cells.setdefault(sid, {"AM": [], "PM": []})[h].append(_cell("Off", cls="rb-off"))
    for sid in on_shift | flex:
        slot = cells.setdefault(sid, {"AM": [], "PM": []})
        for h in ("AM", "PM"):
            if slot[h]:
                continue
            if sid in on_call:
                slot[h].append(_cell("On call", cls="rb-open", small="free to cover"))
            elif sid in on_shift:
                slot[h].append(_cell("Open", cls="rb-open", small="on shift, nothing assigned"))
            else:
                slot[h].append("<span class='rb-muted' title='Not scheduled'><span aria-hidden='true'>—</span>"
                               "<span class='rb-sr'>Not scheduled</span></span>")

    rows: list[tuple] = []
    halves = [ctx.ski_sync.get((day, h)) for h in skisync.HALVES]
    booked_row = not home and any(h and h["offerings"] for h in halves)
    if booked_row:
        rows.append(("Booked in Salesforce", [_sync_cell(ctx, h) for h in halves], "rb-summary"))
    missing = sum(max(int(h["gap"]), 0) for h in halves if h and pd.notna(h["gap"]))
    if unstaffed["AM"] or unstaffed["PM"]:
        # Red first on a phone, where the board is one long column: before Salesforce's count.
        rows.insert(0 if ui.is_phone() else len(rows),
                    ("✕ No instructor", ["".join(unstaffed["AM"]), "".join(unstaffed["PM"])]))
    who = "Everyone" if home else st.selectbox("Show", ["Everyone", *sorted({ctx.staff_name(s) for s in cells})],
                                               key=f"ski_{_after_ski(key)}who_{day}",
                                               help="Everyone on the sheet, or one instructor's day.", width=320)
    if who != "Everyone":
        cells = {s: v for s, v in cells.items() if ctx.staff_name(s) == who}
        flex = {s for s in flex if s in cells}
        on_call = {s for s in on_call if s in cells}
    # SKI-PREF-02, a check: an instructor teaching at two resorts this day says so beside their name.
    two = _two_resorts(ctx, day) if plans else set()
    flag = ("<span class='rb-flag'>ⓘ\u00a0Two resorts "
            f"{'today' if day == ui.today(ctx) else 'that day'}</span>")
    team = sorted((s for s in cells if s not in flex), key=lambda s: (s not in supervisors, ctx.staff_name(s)))
    # Home on a phone: an instructor off all day is one name in a quiet line under the board, never a card of its own
    # ("2 instructors off today · Show"; design P4, hide what's empty and count it).
    off_cell = _cell("Off", cls="rb-off")
    away_all = [s for s in team if all(cells[s][h] and set(cells[s][h]) == {off_cell} for h in ("AM", "PM"))] \
        if home and ui.is_phone() else []
    team = [s for s in team if s not in away_all]
    chip = desk.instructor_chip if desk is not None else (lambda sid: "")
    for sid in team:
        if desk is not None and desk.hides_row(sid):
            continue
        name = ctx.staff_name(sid) + (f" · {role_words('supervisor')}" if sid in supervisors else "")
        rows.append((name, ["".join(cells[sid]["AM"]), "".join(cells[sid]["PM"])], "",
                     (flag if sid in two else "") + chip(sid)))
    flex_rows = sorted(flex, key=lambda s: (s not in on_call, ctx.staff_name(s)))
    if desk is not None:
        flex_rows = [s for s in flex_rows if not desk.hides_row(s)]
    if flex_rows:
        rows.append((f"Flex instructors ({len(flex)})" + (f" · {len(on_call)} on call" if on_call else ""), None))
        for sid in flex_rows:
            name = ctx.staff_name(sid) + (" · On call" if sid in on_call else "")
            rows.append((name, ["".join(cells[sid]["AM"]), "".join(cells[sid]["PM"])], "",
                         (flag if sid in two else "") + chip(sid)))
    am, pm = C.SKI_HALF_DAYS["AM"], C.SKI_HALF_DAYS["PM"]
    lessons = work[work["event_type"] == "individual lesson"]
    blocks = work[work["event_type"] != "individual lesson"]
    vol_today = {s for ids in work["staff"] for s in ids if s in vols}
    lessons = lessons[lessons["status"] != "cancelled"]
    # How many need an instructor is skidays' count, as the Short strip above says it (nobody on it, the one on it is
    # on time off, or only a draft covers it): each is in the ✕ No instructor row or carries its own mark.
    line = next(iter(skidays.day_lines(ski_lessons(ctx), day, day)), None) if day in ctx.ski_sheet_days else None
    n_need = line.count if line else (0 if day in ctx.ski_sheet_days else len(unstaffed["AM"]) + len(unstaffed["PM"]))
    pills = [_pill(len(lessons), "lessons", one="lesson"),
             _pill(len(blocks), "team & training blocks", one="team or training block"),
             _pill(len(on_shift), "instructors on shift", one="instructor on shift"),
             _pill(len(flex), "flex") if flex else "",
             _pill(len(on_call), "on call") if on_call else "",
             _pill(len(vol_today), "volunteers", one="volunteer"),
             _pill(len({x for ids in off["staff"] for x in ids}), "off"),
             _pill(n_need, "need an instructor", one="needs an instructor", red=True),
             _pill(missing, "booked, not on the sheet", check=True) if missing else ""]
    if not home:  # Home's picture is the board alone: Needs you today and This week say the day's counts
        st.markdown(f"<div class='rb-stats'>{''.join(pills)}</div>", unsafe_allow_html=True)
    st.html(SKI_CSS + (PIN_CSS if pins else ""))
    if desk is not None:
        rows = desk.fill(rows)  # each lesson's participants on its first copy on the board
    heads = [f"AM · {rules.fmt_range(*_t(day, am))}", f"PM · {rules.fmt_range(*_t(day, pm))}"]
    # Under each half day's heading, for a role that plans (never at a Front desk): who is free to cover then.
    tools = _planner_tools(ctx, key) and day in ctx.ski_sheet_days
    subs = [free_words(*skicover.free_counts(skicover.inputs(ctx.snap), day, h, events=ctx.snap.events,
                                             staff=ctx.snap.staff, plans=ctx.plans)) for h in skisync.HALVES] \
        if tools else []
    if ui.is_phone() and desk is None:  # at a desk one row a person, so each check-in shows once
        _ski_day_by_half(day, heads, rows, subs)
    else:
        _board("Instructor", heads, rows, cls="rb-halves", subs=subs)
    if home:
        if away_all:
            when = "today" if day == ui.today(ctx) else "that day"
            with st.expander(f"{ui.plural(len(away_all), 'instructor')} off {when}",
                             key=f"ski_{_after_ski(key)}off_{day}"):
                st.markdown(html.escape(", ".join(ui.keep_together(ctx.staff_name(s)) for s in away_all)))
        return
    with st.expander("How to read this board", icon=":material/help:"):
        st.markdown(
            "- **Lessons** show the participant's initials only. Click a lesson (or a Salesforce count) for its "
            "details: when and where, instructors and volunteers, notes, and any problems.\n"
            + ("- **Find someone**, above the board, beside each lesson that needs an instructor: the best fits for "
               "it, to assign right there.\n" if needs and ctx.can("assignments") and key != FRONT_DESK_KEY else "")
            + ("- **Instructors free** under each half day: who could take a lesson then without breaking a rule "
               "(never a volunteer), and how many of them are on call.\n" if subs else "")
            + "- **★ requested**: the participant asked for this instructor. **◆ preference on file**: check the ski "
            "sheet before reassigning.\n"
            "- **Open**: on shift with nothing assigned. **Flex** instructors work only what they're given; "
            "**On call** means flex with nothing assigned, free to cover.\n"
            + ("- **ⓘ Two resorts**: that instructor teaches at two resorts that day (a check: one resort a day is "
               "preferred).\n" if plans else "")
            + "- **Booked in Salesforce**: people signed up for that half day, next to the lessons on this sheet. "
            "Salesforce doesn't list instructors, so they come from the sheet. ✔︎ the totals match · ⓘ the sheet "
            "has more (make-ups and late bookings do this) · ⓘ Salesforce has bookings the sheet doesn't show (a "
            "check: add them to the sheet).\n"
            "- **Spots** are per lesson type, so one type can be over its limit while another still has room."
            + (" The Audit tab's Half-day totals list each type." if _manages(ctx) else "")
            + ("\n" + desk.how_to_read() if desk is not None else ""))
    if booked_row:
        st.caption(_ski_stamp(ctx))


def free_words(free: int, on_call: int) -> str:
    """A half day's free count, under its heading: "4 instructors free · 2 on call", "1 instructor free", "No
    instructors free". The dot holds to the word before it, so no line starts with it."""
    if not free:
        return "No instructors free"
    return ui.plural(free, "instructor") + " free" + (f"\u00a0· {on_call} on call" if on_call else "")


_HALF_NAMES = {"AM": "Morning", "PM": "Afternoon"}


def _ski_day_by_half(day: date, heads: list[str], rows: list[tuple], subs: list[str]) -> None:
    """A phone's Day board: the morning's cards, then the afternoon's, each half its own board of one column, its
    lessons that need an instructor first (the ✕ No instructor row is first), then each instructor with something
    that half. A row with nothing that half is left out; a section heading only when people follow it."""
    for i, half in enumerate(skisync.HALVES):
        kept: list[tuple] = []
        heading = None
        for row in rows:
            if row[1] is None:
                heading = row
                continue
            cell = row[1][i] if i < len(row[1]) else ""
            if _BLANK.match(str(cell or "")):
                continue
            if heading is not None:
                kept.append(heading)
                heading = None
            kept.append((row[0], [cell], *row[2:]))
        # Red first: the lessons that need an instructor come before Salesforce's count and the instructors.
        kept.sort(key=lambda r: 0 if r[1] is not None and "No instructor" in str(r[0]) else 1)
        sub = subs[i] if i < len(subs) else ""
        ui.subsection(f"{_HALF_NAMES[half]} · {heads[i].split(' · ', 1)[-1]}")
        if sub:
            st.caption(sub)
        if kept:
            _board("Instructor", [heads[i]], kept, cls="rb-halves", name=f"Instructor schedule: {_HALF_NAMES[half]}")
        else:
            st.caption(f"Nothing on the sheet this {_HALF_NAMES[half].lower()}.")


def _t(day: date, pair) -> tuple[pd.Timestamp, pd.Timestamp]:
    return pd.Timestamp.combine(day, pair[0]), pd.Timestamp.combine(day, pair[1])


def _pill(n, text: str, alert: bool = False, one: str = "", check: bool = False, red: bool = False) -> str:
    """A count. `alert`: people short (orange); `check`: something to check that isn't people short (dashed); `red`:
    lessons with no instructor (✕ and a red border, never orange: SKI_CSS's rb-stat-red)."""
    if red and n:
        return (f"<span class='rb-stat rb-stat-red'>✕\u00a0<b>{int(n)}</b> "
                f"{html.escape(one if int(n) == 1 and one else text)}</span>")
    cls = "rb-stat rb-stat-alert" if alert and n else "rb-stat rb-stat-check" if check and n else "rb-stat"
    return f"<span class='{cls}'><b>{int(n)}</b> {html.escape(one if int(n) == 1 and one else text)}</span>"


def week_cell_words(slot: dict) -> str:
    """One instructor's day on the ski Week, in words: "2 lessons", "1 lesson · Training", "On call", "On shift",
    "Off", "1 lesson · Off PM". `slot`: {"off": the halves off, "lessons" and "trainings": their event ids,
    "on_call", "shift"}. The dot holds to the word before it."""
    off = set(slot.get("off") or ())
    lessons, trainings = len(slot.get("lessons") or ()), len(slot.get("trainings") or ())
    bits = [ui.plural(lessons, "lesson") if lessons else "",
            ("Training" if trainings == 1 else f"{trainings} trainings") if trainings else ""]
    if not any(bits):
        if {"AM", "PM"} <= off:
            return "Off"
        bits.append("On call" if slot.get("on_call") else "On shift" if slot.get("shift") else "")
    if off and not {"AM", "PM"} <= off:
        bits.append("Off " + "".join(sorted(off)))
    elif off:
        bits.append("Off")
    return "\u00a0· ".join(b for b in bits if b) or "—"


def _pair(am, pm) -> str:
    # "AM 4 · PM 6", each half said (cp3a #37: a bare "4 | 6" said nothing); in a narrow day column it wraps after
    # its "·", never before it (no line starts with "·"), and never between a half and its number.
    return f"AM\u00a0{am}\u00a0· PM\u00a0{pm}"


def _ski_week(ctx: ui.Context, days: list[date], today: date) -> None:
    evs = _ski_events(ctx, days[0], days[-1])
    evs = evs[~evs["all_day"] | evs["event_type"].isin(["time off", "on call"])]
    sync = {(d, h): ctx.ski_sync.get((d, h)) for d in days for h in skisync.HALVES}
    booked_any = any(r and r["offerings"] for r in sync.values())
    if evs.empty and not booked_any:
        st.info(f"Nothing on the ski sheet or in Salesforce this week. {_sheet_span(ctx)}")
        return
    vols = _volunteer_ids(ctx)
    grid: dict[str, dict[date, dict]] = {}
    grid_ids: dict[str, dict[date, list[str]]] = {}
    for ev in evs.to_dict("records"):
        d = ev["start"].date()
        kind = ev["event_type"]
        for sid in ev["staff"]:
            if sid in vols:
                continue
            grid_ids.setdefault(sid, {}).setdefault(d, []).append(ev["event_id"])
            slot = grid.setdefault(sid, {}).setdefault(d, {"off": set(), "lessons": set(), "trainings": set(),
                                                           "on_call": False, "shift": False})
            if kind == "time off":
                slot["off"].update(_halves(ev))
            elif kind in C.SHIFT_LIKE_TYPES:
                slot["shift"] = True
            elif kind == "on call":
                slot["on_call"] = True
            elif ev["status"] != "cancelled":
                slot["trainings" if kind == "training" else "lessons"].add(str(ev["event_id"]))
    rows: list[tuple] = []
    covered = ctx.ski_sheet_days
    if booked_any:
        cells = []
        for d in days:
            am, pm = sync[(d, "AM")], sync[(d, "PM")]
            if not ((am and am["offerings"]) or (pm and pm["offerings"])):
                cells.append("<span class='rb-muted'>—</span>")
                continue
            gap = sum(max(int(r["gap"]), 0) for r in (am, pm) if r and pd.notna(r["gap"]))
            small = f"ⓘ {gap} not on the sheet" if gap else ("" if d in covered else "sheet not posted")
            cells.append(_cell(_pair(am["booked"] if am else 0, pm["booked"] if pm else 0), "",
                               "rb-sync rb-sync-check" if gap else "rb-sync", small,
                               ids=[i for r in (am, pm) if r for i in r["offering_ids"]],
                               heading=f"Booked in Salesforce · {d:%a %b} {d.day}", ctx=ctx, marks_only=True))
        rows.append(("Booked in Salesforce", cells, "rb-summary"))
    if covered & set(days):
        # Each day's lessons that need an instructor are skidays' (as the Day tab's Short strip, the Audit's AUD-10
        # and the TV board count them), on a row of their own whose name says it, so a day's cell is a mark and a
        # number: seven columns of "need an instructor" were wider than the frame beside the menu at 1366 px.
        lines = {x.day: x for x in skidays.day_lines(ski_lessons(ctx), days[0], days[-1])}
        cells, need = [], []
        for d in days:
            if d not in covered:
                cells.append("<span class='rb-muted'>—</span>")
                need.append("<span class='rb-muted'>—</span>")
                continue
            am, pm = sync[(d, "AM")], sync[(d, "PM")]
            cells.append(_cell(_pair(am["people"] if am else 0, pm["people"] if pm else 0), "", "rb-sync",
                               ids=[i for r in (am, pm) if r for i in r["lesson_ids"]],
                               heading=f"Lessons on the ski sheet · {d:%a %b} {d.day}", ctx=ctx, marks_only=True))
            line = lines.get(d)
            # Its mark is skidays' own answer (a lesson only a draft covers counts too), never the lessons' status.
            need.append(_cell(f"✕\u00a0{line.count} need{'s' if line.count == 1 else ''} an instructor", "",
                              "rb-st-no_instructor", f"{line.drafts} with a draft" if line.drafts else "",
                              ids=list(line.event_ids), heading=f"Need an instructor · {d:%a %b} {d.day}", ctx=None)
                        if line else "<span class='rb-muted'>None</span>")
        rows.append(("People in lessons (sheet)", cells, "rb-summary"))
        rows.append(("✕ Need an instructor", need, "rb-summary"))
    for sid in sorted(grid, key=ctx.staff_name):
        cells = []
        for d in days:
            slot = grid[sid].get(d)
            if not slot:
                cells.append("<span class='rb-muted'>—</span>")
                continue
            text = week_cell_words(slot)
            cls = "rb-off" if text == "Off" else "rb-open" if text in ("On call", "On shift") else ""
            cells.append(_cell(text, "ski", cls, ids=grid_ids[sid].get(d, []),
                               heading=f"{ctx.staff_name(sid)} · {d:%a %b} {d.day}", ctx=ctx, marks_only=True))
        rows.append((ctx.staff_name(sid), cells))
    st.html(SKI_CSS + CLOSED_CSS)
    shut = closed_heads(ctx, days)
    board_fold(days, today, "ski",
               lambda: _board("Instructor", [_day_head(d, today) for d in days], rows, cls="rb-skiweek rb-fold",
                              closed=[shut.get(d, "") for d in days]))
    st.caption("Each instructor's day in words: their lessons, a training, On call (flex, free to cover), On shift "
               "(nothing assigned yet), Off, or — when not scheduled. A mark says what one of that day's bookings "
               "still needs: ✕ an instructor, ! people, ? staffing unknown, ⚠︎ a conflict (open the cell to see "
               "which). The top rows count people, booked in Salesforce and in lessons on the sheet (morning | "
               "afternoon), then the lessons that need an instructor.")


def _ski_workload(ctx: ui.Context, days: list[date]) -> None:
    """Managers only: each instructor's lessons and equipment lessons this week (skicover.week_counts, staff only),
    flagged ⓘ only once the Rules tab's most equipment lessons a week is above 0 (SKI-PREF-03, a check)."""
    ui.subsection("Lessons per instructor this week")
    counts = skicover.week_counts(ski_lessons(ctx), days[0])
    if counts.empty:
        st.caption("No lessons on the ski sheet this week.")
        return
    flagged = skicover.workload(counts)
    words = dict(zip(flagged["staff_id"], flagged["words"])) if not flagged.empty else {}
    table = pd.DataFrame({"Instructor": counts["instructor"], "Lessons": counts["lessons"].astype(int),
                          "Equipment lessons": counts["equipment_lessons"].astype(int)})
    if words:
        table["Check"] = [f"ⓘ Check: {words[s]}" if s in words else "" for s in counts["staff_id"]]
    st.markdown(ui.table_html(table, "Lessons per instructor this week"), unsafe_allow_html=True)
    most = skicover.workload_threshold()
    rule = catalog.rule("ski_pref_03")
    name = rule.name if rule is not None else "Equipment lessons shared out over the week"
    st.caption("From the ski sheet: staff only, never a volunteer. "
               + (f"Flagged: more than {ui.plural(most, 'equipment lesson')} in the week ({name}, a check)."
                  if most else f"Nobody is flagged: the most equipment lessons a week isn't set yet (Conflicts > "
                               f"Rules, {name})."))


def _ski_bookings_week(ctx: ui.Context, days: list[date], today: date) -> None:
    """The week's Salesforce side: totals per half day against the sheet, then every lesson type."""
    offers = _ski_offers(ctx, days[0], days[-1]).sort_values(["start", "title"])
    if offers.empty:
        st.info("Salesforce has no Ski & Snowboard offerings this week.")
        return
    st.html(SKI_CSS)
    _board("Half day", [_day_head(d, today) for d in days],
           [(h, [_sync_cell(ctx, ctx.ski_sync.get((d, h)), "—") for d in days]) for h in skisync.HALVES])
    st.caption("People booked in Salesforce each half day, against the lessons on the ski sheet. ✔︎ the totals "
               "match · ⓘ the sheet has more · ⓘ Salesforce has bookings the sheet doesn't show (a check). "
               f"{_sheet_span(ctx)} {_ski_stamp(ctx)}")
    ui.subsection("Lesson types this week")
    table = pd.DataFrame({
        "Day": offers["start"].dt.date, "Half": offers["start"].apply(skisync.half_of), "Lesson type": offers["title"],
        "Booked": offers["booked"], "Spots": offers["capacity"], "Left": offers["spots_remaining"],
        "Waitlisted": offers["waitlisted"], "Notes": offers["notes"].str.replace(" | ", " · ", regex=False)})
    key = f"ski-offers-{ui.nonce('skioffers')}"
    st.dataframe(table, hide_index=True, width="stretch", height=min(520, 38 + 35 * len(table)),
                 on_select=functools.partial(_open_ticked, key, list(offers["event_id"]), "skioffers"),
                 selection_mode="single-row", key=key,
                 column_config={"Day": st.column_config.DateColumn(format="ddd MMM D"),
                                "Booked": st.column_config.NumberColumn(format="%d"),
                                "Spots": st.column_config.NumberColumn(format="%d"),
                                "Left": st.column_config.NumberColumn(format="%d", help="Negative = overbooked"),
                                "Waitlisted": st.column_config.NumberColumn(format="%d"),
                                "Notes": st.column_config.TextColumn(width="medium")})
    st.caption("Tick a row to open it, with who the ski sheet has teaching that half day.")


def _ticked(key: str) -> list[int]:
    """The rows ticked in a table (its state, read in its on_select)."""
    state = st.session_state.get(key)
    sel = state.get("selection") if isinstance(state, dict) else getattr(state, "selection", None)
    rows = sel.get("rows") if isinstance(sel, dict) else getattr(sel, "rows", None)
    return [int(r) for r in rows or []]


def _open_ticked(key: str, ids: list[str], nonce: str) -> None:
    """A ticked row opens its booking's Details in the same run (on_select runs before the page does, so no
    second run). Bumping the table's key unticks it, so the same row can be ticked again."""
    rows = [r for r in _ticked(key) if 0 <= r < len(ids)]
    if rows:
        ui.open_details([ids[rows[0]]], PAGE)
        ui.bump(nonce)


def _week_ticked(key: str, weeks: list) -> None:
    """A ticked week of the season: Day and Week go to it, in the same run."""
    rows = [r for r in _ticked(key) if 0 <= r < len(weeks)]
    if rows:
        ui.set_day(weeks[rows[0]])
        ui.bump("skiseason")


def _picked_ski_day() -> None:
    if st.session_state.get("ski_day"):
        ui.set_day(st.session_state["ski_day"])


def _needs_export(what: str, kind: str, ask: str,
                  kept: str = "names are dropped on the way in; only counts are kept") -> None:
    """A tab whose export hasn't come in yet: say so, who has it, and the one command that brings it in."""
    st.markdown(f"<div class='rb-banner' role='note'><strong>ⓘ No {html.escape(what)} yet.</strong> "
                f"{html.escape(ask)} Then bring it in ({html.escape(kept)}):"
                "</div>", unsafe_allow_html=True)
    st.code(f'.\\.venv\\Scripts\\python.exe -m roundup.import_schedule {kind} "<the downloaded file>.xlsx"',
            language="powershell")


def _imported(ctx: ui.Context, key: str) -> str:
    for s in data.source_times(ctx.snap):
        if s.key == key and s.as_of:
            return f"Imported {ui.fmt_stamp(s.as_of)}."
    return ""


SEATS_SHOWN = 8  # a shift with more spots says its count without a seat each


def seats(filled: int, needed: int) -> str:
    """A shift's spots as seats, filled first: "●●○" for 2 of 3 (counted, never named); "" past SEATS_SHOWN."""
    if not needed or needed > SEATS_SHOWN:
        return ""
    have = max(0, min(filled, needed))
    return "●" * have + "○" * (needed - have)


def _fill_cell(filled: int, needed: int) -> str:
    """One shift's day on Volunteer shifts: its seats and "2 of 3" ("! 1 short" while it is), counted, never named.
    The seats are a picture: a screen reader hears the words."""
    if not needed:
        return "<span class='rb-muted'>—</span>"
    have = min(filled, needed)
    gap = max(needed - filled, 0)
    said = f"{have} of {needed} spots filled" + (f", {gap} short" if gap else "")
    dots = seats(filled, needed)
    pic = f"<span class='rb-seats-dots' aria-hidden='true'>{dots}</span> " if dots else ""
    small = f"! {gap} short" if gap else "full"
    return (f"<span class=\"rb-cell rb-cal-volunteers {'rb-unstaffed rb-st-needs' if gap else ''}\" "
            f"title=\"{html.escape(said)}\">{pic}{html.escape(f'{have}\u00a0of\u00a0{needed}')}"
            f"<small>{html.escape(small)}</small><span class='rb-sr'> · {html.escape(said)}</span></span>")


# The ski team's Volunteer shifts draw seats as dots ("●●○"), with a class of their own: the volunteer team's squares
# (SEATS_CSS, below) style .rb-seats.
SKI_SEATS_CSS = """<style>
.rb-board .rb-seats-dots { letter-spacing:.08em; white-space:nowrap; font-size:.95rem; }
</style>"""


def _ski_volunteers(ctx: ui.Context, days: list[date], today: date, area: str = "front of house") -> None:
    """One of the Ski & Snowboard team's two volunteer sheets: front of house (two weeks out) or back of house
    (the season)."""
    vols = ctx.snap.ski_volunteers
    if vols is None:
        _needs_export("volunteer shift export", "ski-volunteers",
                      f"Ask the Ski & Snowboard team for the {area} sheet, downloaded as Excel. Until then this "
                      "tab has nothing to show; sample mode has invented shifts.")
        return
    vols = vols[vols["area"] == area]
    if vols.empty:
        st.info(f"No {area} shifts on the sheet yet.")
        return
    filled, needed = skiseason.totals(vols, days[0], days[-1]).get(area, (0, 0))
    soon = skiseason.short(vols, today, today + timedelta(days=13))
    pills = [f"<span class='rb-stat'><b>{filled} of {needed}</b> spots filled this week</span>"] if needed else []
    n_short = int(soon["short"].sum()) if not soon.empty else 0
    pills.append(_pill(n_short, "spots short in the next two weeks", alert=True, one="spot short in the next two weeks"))
    st.markdown(f"<div class='rb-stats'>{''.join(pills)}</div>", unsafe_allow_html=True)
    if not soon.empty:
        ui.subsection("Short in the next two weeks")
        items = []
        for d, g in soon.groupby("date", sort=True):
            n = int(g["short"].sum())
            parts = ", ".join(f"{html.escape(r['role'])} {html.escape(r['shift'])}"
                              + (f" ×{int(r['short'])}" if r["short"] > 1 else "") for r in g.to_dict("records"))
            items.append(f"<li><b>{d:%a %b} {d.day}</b> · <span class='rb-st rb-st-needs'>! {n} spot"
                         f"{'s' if n != 1 else ''} short</span> {parts}</li>")
        st.markdown(f"<ul class='rb-shortlist'>{''.join(items)}</ul>", unsafe_allow_html=True)
    # Short shifts first (the most spots short this week), then the sheet's own order.
    grid = sorted(skiseason.week_grid(vols, days, area),
                  key=lambda row: -sum(max(n - f, 0) for f, n in row[1].values()))
    ui.subsection(area.capitalize() + " this week")
    if not grid:
        st.caption(f"No {area} shifts on the sheet this week.")
    else:
        st.html(SKI_SEATS_CSS)
        _board("Role and shift", [_day_head(d, today) for d in days],
               [(label, [_fill_cell(*cells.get(d, (0, 0))) for d in days]) for label, cells in grid])
    back = skiseason.by_month(vols, "back of house") if area == "back of house" else pd.DataFrame()
    if not back.empty:
        with st.expander("Back of house, the season by month", icon=":material/calendar_view_month:"):
            st.dataframe(pd.DataFrame({"Month": back["month"], "Shifts": back["shifts"], "Spots": back["needed"],
                                       "Filled": back["filled"], "Short": back["short"]}),
                         hide_index=True, width="stretch",
                         column_config={"Month": st.column_config.DateColumn(format="MMMM YYYY")})
    st.caption("Counts only: the volunteer sheets list names, and Roundup keeps how many, never who. "
               f"Volunteers sign up through the team's sheets. {_imported(ctx, 'ski_volunteers')}")


def _ski_ce(ctx: ui.Context, today: date) -> None:
    ce = ctx.snap.ski_ce
    if ce is None:
        _needs_export("CE training sign-up export", "ski-ce",
                      "Ask the Ski & Snowboard team for the CE training sign-up sheet, downloaded as Excel.")
        return
    coming, held = skiseason.ce_split(ce, today)
    full = int((coming["left"] <= 0).sum()) if not coming.empty else 0
    seats = int(coming["left"].clip(lower=0).sum()) if not coming.empty else 0
    st.markdown("<div class='rb-stats'>" + _pill(len(coming), "trainings coming up", one="training coming up")
                + _pill(seats, "seats open", one="seat open") + _pill(full, "full") + "</div>",
                unsafe_allow_html=True)

    def table(df: pd.DataFrame) -> pd.DataFrame:
        when = [f"{rules.fmt_range(*_t(d, (pd.Timestamp(a).time(), pd.Timestamp(b).time())))}" if a and b else ""
                for d, a, b in zip(df["date"], df["start"], df["end"])]
        status = ["Full" if pd.notna(x) and x <= 0 else (f"{int(x)} open" if pd.notna(x) else "")
                  for x in df["left"]]
        return pd.DataFrame({"Date": df["date"], "Time": when, "Training": df["title"],
                             "Signed up": df["signed_up"], "Seats": df["capacity"], "Status": status})

    if coming.empty:
        st.info("No CE trainings coming up on the sign-up sheet.")
    else:
        st.dataframe(table(coming), hide_index=True, width="stretch",
                     column_config={"Date": st.column_config.DateColumn(format="ddd MMM D"),
                                    "Signed up": st.column_config.NumberColumn(format="%d"),
                                    "Seats": st.column_config.NumberColumn(format="%d")})
    if not held.empty:
        with st.expander(f"Already held ({len(held)})", icon=":material/history:"):
            st.dataframe(table(held), hide_index=True, width="stretch",
                         column_config={"Date": st.column_config.DateColumn(format="ddd MMM D")})
    st.caption(f"Counts only: who signed up stays on the team's sheet. {_imported(ctx, 'ski_ce')}")


def _go_week(day: date) -> None:
    ui.set_day(day)


def _ski_season(ctx: ui.Context, days: list[date], today: date) -> None:
    from .. import sampleshift
    first, last = C.SKI_SEASON
    # The moving sample is judged on its December template days (sampleshift.seasons): once its weeks leave the real
    # season, its season is the weeks it covers, never the real season's empty weeks.
    own = (ctx.first_day, ctx.last_day - timedelta(days=1)) if sampleshift.seasons(ctx.snap.mode) else None
    repeats = bool(own) and not (first <= own[0] and own[1] <= last)
    if repeats:
        first, last = own
    weeks = skiseason.season_weeks(ctx.snap.ski_sync, ctx.snap.ski_volunteers, ctx.snap.ski_ce, season=(first, last))
    if weeks.empty:
        st.info("No ski season is set (SKI_SEASON in roundup/config.py).")
        return
    if repeats:
        st.caption("The sample data is a winter that repeats: each week is one of two December weeks, so its season "
                   "is the weeks it covers.")
    this = skiseason.monday(today)
    n = len(weeks)
    at = next((i for i, w in enumerate(weeks["week"]) if w == this), None)
    where = (f"week {at + 1} of {n}" if at is not None else
             ("starts soon" if today < first else "over"))
    st.markdown("<div class='rb-stats'>"
                f"<span class='rb-stat'><b>{first:%b} {first.day}, {first.year} – {last:%b} {last.day}, {last.year}</b>"
                f" · {where}</span>"
                + _pill(int(weeks["booked"].sum()), "booked in Salesforce this season")
                + _pill(int(weeks["open"].sum()), "lessons need an instructor", alert=True, one="lesson needs an instructor")
                + "</div>", unsafe_allow_html=True)
    vol = ctx.snap.ski_volunteers is not None
    table = pd.DataFrame({
        "Week of": weeks["week"],
        "When": ["This week" if w == this else ("Past" if w < this else "") for w in weeks["week"]],
        "Booked in Salesforce": weeks["booked"],
        "Spots left": weeks["spots_left"],
        "People in lessons (sheet)": [p if d else None for p, d in zip(weeks["people"], weeks["sheet_days"])],
        "Need an instructor": weeks["open"],
        "Booked, not on the sheet": weeks["gap"],
        "Volunteer spots": [f"{f} of {v}" if v else "" for f, v in zip(weeks["vol_filled"], weeks["vol_needed"])],
        "CE trainings": weeks["ce"],
    })
    if not vol:
        table = table.drop(columns=["Volunteer spots"])
    key = f"ski-season-{ui.nonce('skiseason')}"
    st.dataframe(table, hide_index=True, width="stretch", height=min(640, 38 + 35 * len(table)),
                 on_select=functools.partial(_week_ticked, key, list(weeks["week"])),
                 selection_mode="single-row", key=key,
                 column_config={"Week of": st.column_config.DateColumn(format="ddd MMM D"),
                                "People in lessons (sheet)": st.column_config.NumberColumn(
                                    format="%d", help="Blank: the ski sheet doesn't reach that week yet")})
    st.caption("Tick a week to go to it: Day and Week then show that week. "
               f"{_sheet_span(ctx)} Weeks it doesn't reach show Salesforce bookings only. {_ski_stamp(ctx)}")


def _ski_consistency(ctx: ui.Context, today: date) -> None:
    """Managers only: SKI-PREF-01, a check. Participants with more different instructors in the next two weeks than
    the most preferred (skicover.consistency), as initials and counts, each opening its lessons; one line instead
    while lesson-by-lesson matching is off (no participant keys) or the check is turned off."""
    ui.subsection("Participants with many instructors")
    if not catalog.state("ski_pref_01")["enabled"]:
        st.caption("This check is turned off on Conflicts > Rules.")
        return
    lessons = ski_lessons(ctx)
    keyed = not lessons.empty and lessons["pkey"].fillna("").astype(str).str.strip().ne("").any()
    if not keyed:
        st.caption("This needs lesson-by-lesson matching, which isn't turned on here: the ski sheet's lessons can't "
                   "be told apart by participant yet.")
        return
    first, last = skidays.posted_window(today)
    most = int(catalog.setting("ski_pref_01", "max_instructors", C.SKI_MAX_INSTRUCTORS_PER_VISITOR))
    found = skicover.consistency(lessons, first, last)
    if found.empty:
        st.markdown(f"<span class='rb-st rb-st-ready'>✓ No participant has more than "
                    f"{html.escape(ui.plural(most, 'instructor'))} in the next two weeks.</span>",
                    unsafe_allow_html=True)
        return
    days = lessons.set_index(lessons["event_id"].astype(str))["day"]
    for r in found.to_dict("records"):
        ids = [i for i in r["event_ids"] if i in days.index]
        span = sorted(pd.Timestamp(d).date() for d in days.loc[ids]) if ids else []
        when = (f"{span[0]:%b} {span[0].day}" + (f" – {span[-1]:%b} {span[-1].day}" if span[-1] != span[0] else "")
                if span else "")
        who = f"{r['initials'] or 'A participant'}" + (f" ({when})" if when else "")
        st.markdown(f"<div class='rb-attn rb-attn-check'><span class='rb-kind'>ⓘ Check:</span> "
                    f"{html.escape(ui.keep_together(who))}: {ui.plural(int(r['instructors']), 'instructor')} in "
                    f"{ui.plural(int(r['lessons']), 'lesson')} in the next two weeks (at most {most} preferred).</div>",
                    unsafe_allow_html=True)
        key = ui.wkey("ski-pref-01", r["pkey"])
        st.button(f"Open the {ui.plural(len(r['event_ids']), 'lesson')}", key=key, type="tertiary",
                  icon=":material/event:", on_click=ui.open_details,
                  args=(list(r["event_ids"]), PAGE, f"{who} · {ui.plural(len(r['event_ids']), 'lesson')}"))
        ui.name_button(key, f"Open the lessons for {who}")
    st.caption(f"Initials and counts only. One participant with few instructors is preferred (at most {most} in two "
               "weeks); this is a check, never a conflict.")


# The two volunteer sheets, as the Volunteer shifts tab's choice names them. On a phone with large text a choice
# wraps before its "(", never inside it, and is never cut with "…" (SKI_AREA_CSS).
_SKI_AREAS = {"front of house": "Front of house (two\u00a0weeks\u00a0out)", "back of house": "Back of house (season)"}
SKI_AREA_CSS = """<style>
.st-key-ski_vol_area button { max-width:100%; height:auto !important; }
.st-key-ski_vol_area button div, .st-key-ski_vol_area button p { min-width:0; white-space:normal !important;
  overflow:visible !important; text-overflow:clip !important; overflow-wrap:normal !important;
  word-break:normal !important; }
</style>"""


def _ski_area() -> str:
    """Volunteer shifts: which sheet (front of house first; an old Front of house or Back of house link picks its
    own, view_ski)."""
    if st.session_state.get("ski_vol_area") not in _SKI_AREAS:
        st.session_state["ski_vol_area"] = "front of house"
    st.html(SKI_AREA_CSS)
    st.segmented_control("Volunteer sheet", list(_SKI_AREAS), key="ski_vol_area", required=True,
                         format_func=lambda a: _SKI_AREAS.get(a, a), label_visibility="collapsed")
    st.caption("Front of house comes from the team's sign-up sheet for the next two weeks; back of house from its "
               "sheet for the whole season.")
    return st.session_state.get("ski_vol_area") or "front of house"


def _ski_calendar(ctx: ui.Context, days: list[date], today: date) -> None:
    if not C.SKI_CALENDAR_SHARED:
        admin = " The Roundup administrator can connect it." if _plans(ctx) else ""
        st.markdown(
            "<div class='rb-banner' role='note'><strong>ⓘ The Ski & Snowboard Outlook calendar isn't connected to "
            "Roundup yet,</strong> so this tab shows ski bookings from the other shared calendars."
            f"{admin}</div>", unsafe_allow_html=True)
    view_week(ctx, "ski", days, today, sources=("outlook",))


def _tv_link() -> None:
    # The live board, as the screen upstairs shows it: today, now, on Utah's clock, in both modes (the board
    # never takes `?day=`).
    st.link_button("Open the TV board", "./?board=ski-tv", icon=":material/tv:",
                   help="Today's lessons for the screen upstairs: pages by itself and reloads every "
                        f"{ui.plural(C.TV_REFRESH_SECONDS, 'second')}. Opens in a new tab.")


def ski_shortfalls(ctx: ui.Context, day: date) -> dict:
    """What a day is short of, from the sheets Roundup reads (read-only): lessons that need an instructor, half days
    where Salesforce has more people booked than the sheet shows, and volunteer spots.

    On a day the ski sheet covers, the lessons that need an instructor are skidays' (day_lines: nobody teaches it, the
    one on it is on time off, or only a draft covers it; `drafts` counts the last), so the strip counts the lessons
    the Audit's AUD-10, the TV board and the Ski lessons page count. A day the sheet doesn't cover goes by each
    booking's status, as before."""
    drafts = 0
    now = _now(ctx)  # a lesson that has ended needs nobody any more (Fix first counts the same)
    if day in ctx.ski_sheet_days:
        line = next(iter(skidays.day_lines(ski_lessons(ctx), day, day, now=now)), None)
        no_inst = list(line.event_ids) if line else []
        drafts = line.drafts if line else 0
    else:
        evs = ui.on_day(_ski_events(ctx, day, day), day)
        no_inst = [e["event_id"] for e in evs.to_dict("records") if e["status"] != "cancelled"
                   and pd.Timestamp(e["end"]) > pd.Timestamp(now)
                   and ctx.status(e).applies and ctx.status(e).key == readiness.NO_INSTRUCTOR]
    gaps = []
    for h in skisync.HALVES:
        r = ctx.ski_sync.get((day, h))
        if r and r.get("gap") is not None and pd.notna(r["gap"]) and int(r["gap"]) > 0:
            gaps.append((h, int(r["gap"]), list(r.get("offering_ids") or [])))
    vols = ctx.snap.ski_volunteers
    short = skiseason.short(vols, day, day) if vols is not None else pd.DataFrame()
    return {"no_instructor": no_inst, "drafts": drafts, "gaps": gaps, "vol_short": short}


def _offsite_at(ev: dict) -> str:
    """Where a ski lesson away from the mountain is: the resort its sheet note names ("At Canyons"), else its
    location. "" for a lesson on the mountain."""
    for part in str(ev.get("notes") or "").split(";"):
        part = part.strip()
        if part.startswith("At ") and part[3:] in C.SKI_RESORTS.values():
            return part[3:]
    loc = ev.get("location")
    if loc in C.OFFSITE_LOCATIONS:
        return "another site" if loc == "Offsite" else str(loc)
    return ""


_OFFSITE_KINDS = ("individual lesson", "session")  # lessons, not the team's own trainings


def ski_flex_offsite(ctx: ui.Context, day: date) -> dict:
    """A day's flex instructors (and which of them are on call, free to cover) and its lessons away from the
    mountain, by resort, from the ski sheet. `sheet` is False on a day the sheet doesn't cover."""
    evs = ui.on_day(_ski_events(ctx, day, day), day)
    evs = evs[evs["status"] != "cancelled"]
    flexing = evs[evs["event_type"].isin(["flex", "on call"])]
    on_call = {s for ids in flexing.loc[flexing["event_type"] == "on call", "staff"] for s in ids}
    offsite: dict[str, list[str]] = {}
    for ev in evs[evs["event_type"].isin(_OFFSITE_KINDS)].sort_values("start").to_dict("records"):
        where = _offsite_at(ev)
        if where:
            offsite.setdefault(where, []).append(ev["event_id"])
    return {"sheet": not evs.empty, "flex": {s for ids in flexing["staff"] for s in ids}, "on_call": on_call,
            "flex_ids": list(flexing["event_id"]), "offsite": offsite}


def flex_text(x: dict) -> str:
    """'3 flex instructors, 1 on call', or 'No flex instructors'."""
    if not x["flex"]:
        return "No flex instructors"
    return ui.plural(len(x["flex"]), "flex instructor") + (f", {len(x['on_call'])} on call" if x["on_call"] else "")


def offsite_text(x: dict) -> str:
    """'2 offsite lessons at Canyons', '3 offsite lessons: 2 at Canyons, 1 at Deer Valley', or 'No offsite
    lessons'."""
    if not x["offsite"]:
        return "No offsite lessons"
    places = sorted(x["offsite"].items(), key=lambda kv: (-len(kv[1]), kv[0]))
    total = ui.plural(sum(len(ids) for _, ids in places), "offsite lesson")
    if len(places) == 1:
        return f"{total} at {places[0][0]}"
    return f"{total}: " + ", ".join(f"{len(ids)} at {where}" for where, ids in places)


def _ski_flex_line(ctx: ui.Context, day: date, *, page: str = PAGE, key: str = "") -> None:
    """One line: the day's flex instructors and its lessons away from the mountain. Each count opens what it
    counts (never a dead end), in `page`'s Details; a day the sheet doesn't reach has nothing to say. `key` goes in
    its widgets' keys (_after_ski)."""
    x = ski_flex_offsite(ctx, day)
    if not x["sheet"]:
        return
    when = f"{day:%a %b} {day.day}"
    away = [i for ids in x["offsite"].values() for i in ids]
    k = _after_ski(key)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"ski_{k}flexline_{day}"):
        st.markdown(f"**{html.escape(f'Flex and offsite · {when}')}:**")
        for kind, text, ids, heading in (
                ("flex", flex_text(x), x["flex_ids"] if x["flex"] else [], f"Flex instructors · {when}"),
                ("offsite", offsite_text(x), away, f"Offsite lessons · {when}")):
            if ids:
                st.button(text, key=f"ski_{k}{kind}_{day}", on_click=ui.open_details, args=(ids, page, heading))
            else:
                st.markdown(f"<span class='rb-muted'>{html.escape(text)}</span>", unsafe_allow_html=True)


# A day's "short" line: a long count ("! PM: 2 booked in Salesforce, not on the sheet") wraps between its words
# inside its button, never ending in "…".
SHORT_STRIP_CSS = """<style>
[class*="st-key-rb_strip_ski_"] [data-testid="stButton"] { max-width: 100%; min-width: 0; }
[class*="st-key-rb_strip_ski_"] button { max-width: 100%; height: auto !important; text-align: left; }
[class*="st-key-rb_strip_ski_"] button div, [class*="st-key-rb_strip_ski_"] button p {
  min-width: 0; white-space: normal !important; overflow: visible !important; text-overflow: clip !important;
  overflow-wrap: normal !important; word-break: normal !important; }
</style>"""


def _ski_short_strip(ctx: ui.Context, day: date, label: str, *, page: str = PAGE, key: str = "") -> None:
    """One line: what a day is short of ("Short · Thu Dec 24: ✕ 3 lessons need an instructor, ! 3 volunteer spots
    short", and ⓘ a half day Salesforce has more bookings for than the sheet shows, a check). Every count opens its
    list (never a dead end), in `page`'s Details. `key` goes in its widgets' keys (_after_ski:
    rb_strip_ski_home_<day> for Home's)."""
    s = ski_shortfalls(ctx, day)
    n_vol = int(s["vol_short"]["short"].sum()) if not s["vol_short"].empty else 0
    head = f"{label} · {day:%a %b} {day.day}"
    k = _after_ski(key)
    st.html(SHORT_STRIP_CSS)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"rb_strip_ski_{k}{day}"):
        # The date holds together ("Sat Dec 19"): a narrow window breaks the line after its dot.
        st.markdown(f"**{html.escape(label)} · {html.escape(f'{day:%a %b} {day.day}'.replace(' ', NBSP))}:**")
        if not (s["no_instructor"] or s["gaps"] or n_vol):
            st.markdown("<span class='rb-st rb-st-ready'>✓ Nothing short</span>", unsafe_allow_html=True)
            return
        if s["no_instructor"]:
            n = len(s["no_instructor"])
            drafts = f" ({s['drafts']} with a draft)" if s.get("drafts") else ""
            st.button(f"✕ {n} {'lesson needs' if n == 1 else 'lessons need'} an instructor{drafts}",
                      key=f"rb_strip_r_ski_{k}{day}", on_click=ui.open_details,
                      args=(s["no_instructor"], page, f"No instructor · {head}"))
        for h, gap, ids in s["gaps"]:
            # A check, not people short: Salesforce has bookings the sheet doesn't show yet.
            st.button(f"ⓘ {h}: {gap} booked in Salesforce, not on the sheet", key=f"rb_strip_o_ski_{k}{day}_{h}",
                      on_click=ui.open_details, args=(ids, page, f"Salesforce bookings, {h} · {head}"),
                      disabled=not ids)
        if n_vol and ctx.view.role == "Volunteer":
            # A volunteer gets the count (a status, like a booking's), never the list of spots: the volunteer team
            # decides which spots go out to them (owner answer 1, Dec 22, 2026).
            st.markdown(f"<span class='rb-st rb-st-needs'>! {n_vol} volunteer spot{'s' if n_vol != 1 else ''} "
                        "short</span>", unsafe_allow_html=True)
        elif n_vol:
            with st.popover(f"! {n_vol} volunteer spot{'s' if n_vol != 1 else ''} short"):
                for r in s["vol_short"].to_dict("records"):
                    st.markdown(f"- {r['area'].capitalize()}: {r['role']} ({r['shift']}), {int(r['short'])} short")


def _ski_mismatches(ctx: ui.Context, today: date, days: int = 14, when: str = "next two weeks") -> None:
    """Half days from `today` for `days` days (`when` in words) where Salesforce and the sheet disagree (totals, never
    booking by booking). The Audit's Half-day totals show it for the Audit's days."""
    rows = []
    for i in range(days):
        d = today + timedelta(days=i)
        for h in skisync.HALVES:
            r = ctx.ski_sync.get((d, h))
            if not r or not r["offerings"] or not r["on_sheet"]:
                continue
            gap = 0 if r["gap"] is None or pd.isna(r["gap"]) else int(r["gap"])
            if gap:
                rows.append({"day": d, "half": h, "booked": int(r["booked"]), "people": int(r["people"]), "gap": gap,
                             "ids": list(r.get("offering_ids") or []) + list(r.get("lesson_ids") or [])})
    ui.subsection(f"Salesforce and the sheet disagree, {when}")
    if not rows:
        st.markdown("<span class='rb-st rb-st-ready'>✓ The sheet and Salesforce agree on every half day it "
                    "covers.</span>", unsafe_allow_html=True)
        return
    # What to check comes before the numbers, in a few words, so it shows whole beside the menu at 1366 px and on a
    # phone (a canvas table cuts what doesn't fit, or hides it past the screen's edge).
    table = pd.DataFrame({
        "Day": [r["day"] for r in rows], "Half": [r["half"] for r in rows],
        "What to check": [f"ⓘ {r['gap']} not on the sheet" if r["gap"] > 0 else f"ⓘ sheet has {-r['gap']} more"
                          for r in rows],
        "Booked in Salesforce": [r["booked"] for r in rows], "People on the sheet": [r["people"] for r in rows]})
    ui.event_table(table, [r["ids"] for r in rows], "ski-mismatch", PAGE,
                   headings=[f"{r['half']} · {r['day']:%a %b} {r['day'].day}" for r in rows],
                   hint="Tick a row to open that half day's bookings and lessons. Not on the sheet: booked in "
                        "Salesforce, missing from the sheet. A sheet with more is usually make-ups or late bookings.",
                   width="stretch", column_config={"Day": st.column_config.DateColumn(format="ddd MMM D")})


def _sheet_link() -> None:
    url = C.SHEET_LINKS.get("ski", "")
    if url:
        st.link_button("Open the ski sheet", url, icon=":material/table_view:",
                       help="The Ski & Snowboard team's sheet, where changes are made. Opens in a new tab; Roundup "
                            "only reads it.")


FRONT_DESK_KEY = "desk"  # views/front_desk.py's key for the board: never Find someone or the free counts there


def _planner_tools(ctx: ui.Context, key: str) -> bool:
    """Find someone and the half days' free counts: for a role that plans, never at a Front desk."""
    return ui.plans_here(ctx) and key != FRONT_DESK_KEY


def ski_to_find(ctx: ui.Context, day: date) -> list[dict]:
    """The day's sheet lessons that need an instructor, soonest first, as the Short strip counts them (skidays.day_lines:
    nobody teaches it, the one on it is on time off, or only a draft covers it): each {"event_id", "words", "draft"}.
    The words say the time, the lesson's type in words, the participant's initials and, away from the home mountain, the
    resort by name ("9:00 AM · Private lesson · L.H. · Deer Valley", ski_label); a draft names who it puts on it
    ("Draft: Kai M.")."""
    found = ski_lessons(ctx)
    line = (next(iter(skidays.day_lines(found, day, day, now=_now(ctx))), None) if day in ctx.ski_sheet_days
            else None)
    if line is None:
        return []
    rows = {str(r["event_id"]): r for r in found.to_dict("records")}
    out = []
    for eid in line.event_ids:
        r, ev = rows.get(eid, {}), ctx.by_id.get(eid)
        if ev is None:
            continue
        start = pd.Timestamp(r.get("start") if r.get("start") is not None and pd.notna(r.get("start")) else ev["start"])
        code = str(r.get("resort") or "").strip()
        bits = [rules.fmt_time(start), ski_label(ev, ctx), resort_words(code) if code else ""]
        draft = str(r.get(skidays.NEED) or "") == skidays.DRAFT
        if draft:
            who = ", ".join(people.short_name(ctx.staff_name(s)) for s in sorted(skidays.drafted(ev)))
            bits.append(f"Draft: {who}" if who else "Only a draft covers it")
        out.append({"event_id": eid, "words": " · ".join(b for b in bits if b), "draft": draft, "start": start})
    return sorted(out, key=lambda x: x["start"])


FIND_CSS = """<style>
[class*="st-key-ski_"][class*="findrow_"] { padding:.3rem .6rem; border:1px solid var(--rb-border);
  border-left:6px solid var(--st-no_instructor-border); border-radius:6px; background:var(--rb-card); }
[class*="st-key-ski_"][class*="findrow_"] [data-testid="stMarkdownContainer"] p { margin:0; }
[class*="st-key-ski_"][class*="findrow_"] [data-testid="stButton"] button { white-space:nowrap; }
</style>"""


def _ski_find_list(ctx: ui.Context, day: date, *, page: str = PAGE, key: str = "") -> None:
    """Find someone on every lesson of the day that needs an instructor, red ones first and soonest first: each opens
    Fill this booking on it (views/fill.open_fill; its picks are the lesson's Who could cover lists, and its done line
    says to write it on the ski sheet too). For a role that assigns, never at a Front desk. Drawn outside the board, so
    it works whatever the check-in around the board does."""
    if not _planner_tools(ctx, key) or not ctx.can("assignments"):
        return
    found = ski_to_find(ctx, day)
    if not found:
        return
    from . import fill  # it imports views that import this module
    k = _after_ski(key)
    st.html(FIND_CSS)
    when = f"{day:%a %b} {day.day}"
    st.markdown(f"**{html.escape('Need an instructor · ' + when.replace(' ', NBSP))}**")
    for i, x in enumerate(found):
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"ski_{k}findrow_{day}_{i}"):
            st.markdown("<span class='rb-st rb-st-no_instructor'>✕\u00a0No instructor</span> "
                        f"{html.escape(ui.keep_together(x['words']))}", unsafe_allow_html=True, width="stretch")
            bkey = f"ski_{k}find_{day}_{i}"
            st.button("Find someone", key=bkey, icon=":material/person_search:", on_click=fill.open_fill,
                      args=(x["event_id"], "staff"), kwargs={"page": page})
            ui.name_button(bkey, f"Find someone: {x['words']}")


def _ski_lines(ctx: ui.Context, day: date, *, page: str = PAGE, key: str = "") -> None:
    """What the day and the day after are short of, and the day's flex and offsite line. Each strip names its day:
    "Short today" and "Short tomorrow" on today, "Short" and "Short the next day" on another day (cp3a #22)."""
    today = ui.today(ctx)
    _ski_short_strip(ctx, day, "Short today" if day == today else "Short", page=page, key=key)
    _ski_short_strip(ctx, day + timedelta(days=1), "Short tomorrow" if day == today else "Short the next day",
                     page=page, key=key)
    _ski_flex_line(ctx, day, page=page, key=key)


def ski_short_words(s: dict) -> str:
    """A day's shortfalls (ski_shortfalls) in one line: "✕ 3 need an instructor · ! 2 volunteer spots short · ⓘ 4
    booked, not on the sheet", or "✓ Nothing short"; each mark held to its number."""
    parts = []
    n = len(s.get("no_instructor") or ())
    if n:
        parts.append(f"✕{NBSP}{n} {'needs' if n == 1 else 'need'} an instructor")
    vol = s.get("vol_short")
    n_vol = int(vol["short"].sum()) if vol is not None and not vol.empty else 0
    if n_vol:
        parts.append(f"!{NBSP}{n_vol} volunteer {'spot' if n_vol == 1 else 'spots'} short")
    gap = sum(int(g) for _h, g, _ids in s.get("gaps") or ())
    if gap:
        parts.append(f"ⓘ{NBSP}{gap} booked, not on the sheet")
    return " · ".join(parts) or f"✓{NBSP}Nothing short"


def ski_short_label(ctx: ui.Context, day: date) -> str:
    """A phone's one line for the day's Short and flex lines: "Short · Tue Dec 29: ✕ 3 need an instructor", "Short
    today · …" on today, as the strips it folds name their day."""
    label = "Short today" if day == ui.today(ctx) else "Short"
    return f"{label} · {day:%a %b}{NBSP}{day.day}: {ski_short_words(ski_shortfalls(ctx, day))}"


def ski_day_board(ctx: ui.Context, day: date, *, page: str = PAGE, key: str = "", home: bool = False,
                  pins: dict | None = None) -> None:
    """What the ski Day tab draws under its day bar, in its order: what the day and the day after are short of, the
    day's flex and offsite line, Find someone on each lesson that needs an instructor (a role that assigns), then its
    board. Home draws it too: its counts open `page`'s Details (a lesson on the board reaches whichever page calls
    ui.board_clicks), and `key` goes in its widgets' keys right after their "ski_" (ski_home_ci_bar), so Home's copy
    never shares a key with Program schedules'. With the defaults its keys, words and clicks are the Day tab's. On a
    phone, Program schedules' copy folds the two Short lines and the flex line into one (ski_short_words), so the first
    lesson that needs an instructor, or the board, is on the first screen. `home` (Home's picture, design 3.5): the
    check-in bar and the board alone (_ski_day's `home`), with no Short lines, no flex line and no Find someone: Needs
    you today holds the day's fixes and This week the days ahead."""
    if home:
        from . import checkin_view  # it is drawn from here
        checkin_view.board(ctx, day, page=page, key=key, lessons=ski_lessons, home=True,
                           draw=lambda desk: _ski_day(desk.ctx if desk is not None else ctx, day, key=key, desk=desk,
                                                      home=True, pins=pins))
        return
    if ui.is_phone() and not key:
        with st.expander(ski_short_label(ctx, day), key=f"ski_short_fold_{day}"):
            _ski_lines(ctx, day, page=page, key=key)
    else:
        _ski_lines(ctx, day, page=page, key=key)
    _ski_find_list(ctx, day, page=page, key=key)
    # Front-desk check-in for the roles that may check people in (views/checkin_view.py); the board as before for
    # everyone else.
    from . import checkin_view  # it is drawn from here
    checkin_view.board(ctx, day, page=page, key=key, lessons=ski_lessons,
                       draw=lambda desk: _ski_day(desk.ctx if desk is not None else ctx, day, key=key, desk=desk))


def ski_calendar_connected() -> bool:
    """Is the Ski & Snowboard team's Outlook calendar connected (its mailbox in C.OUTLOOK_CALENDARS, or
    C.SKI_CALENDAR_SHARED)? Until it is, the ski Calendar tab isn't drawn, and an address naming it opens Day."""
    return "nac.skiboard" in C.OUTLOOK_CALENDARS or bool(C.SKI_CALENDAR_SHARED)


def ski_first_tab(ctx: ui.Context) -> str:
    """The ski tab a role opens on when nothing names one: Day for everyone, Leadership and program managers too
    (the Audit is a tab away); Volunteer shifts for the volunteer team, whose work it is."""
    return "Volunteer shifts" if ctx.view.role == "Volunteer team" else "Day"


def view_ski(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    shared = ui.current_day(ctx)
    day = shared if days[0] <= shared <= days[-1] else days[0]
    if st.session_state.get("ski_day") != day:
        st.session_state["ski_day"] = day
    # Short names, so the eight fit one row beside the program list at 1366 px (and with larger text). A staff
    # member or volunteer doesn't get the planners' tabs, and only a program manager or Leadership gets Audit and
    # Lesson coverage (_role_tabs). The Calendar shows only once the team's Outlook calendar is connected.
    labels = _role_tabs(ctx, ["Audit", "Day", "Week", "Season", "Volunteer shifts", "CE trainings", "Calendar",
                              "Lesson coverage"])
    if not ski_calendar_connected():
        labels = [t for t in labels if t != "Calendar"]
    asked = str(st.query_params.get("tab") or "").lower()
    if asked in _OLD_SKI_AREAS and asked != st.session_state.get("_prog_tab_qp"):
        st.session_state["ski_vol_area"] = _OLD_SKI_AREAS[asked]  # an old Front of house or Back of house link
    tabs = dict(zip(labels, _tabs("ski", labels, ski_first_tab(ctx))))
    if "Audit" in tabs:
        with tabs["Audit"]:
            if tabs["Audit"].open:  # worked out only while it is open (picking another tab runs the page again)
                from . import ski_audit  # it imports this module
                ski_audit.render_audit(ctx, days)
    with tabs["Day"]:
        tomorrow = today + timedelta(days=1)
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="ski_daybar"):
            st.segmented_control("Day", days, key="ski_day", required=True, label_visibility="collapsed",
                                 on_change=_picked_ski_day, format_func=lambda d: _day_pick(d, today))
            st.button("Tomorrow", key="ski_tomorrow", on_click=ui.set_day, args=(tomorrow,),
                      help=f"Go to {tomorrow:%A, %B} {tomorrow.day}")
            if not ui.is_phone():  # the TV board is for the screen upstairs, never a phone
                _tv_link()
            _sheet_link()
        picked = st.session_state.get("ski_day") or day
        from . import checkin_view  # no timed check-in refresh while another tab is open
        with checkin_view.no_timer(not tabs["Day"].open):
            ski_day_board(ctx, picked)
    with tabs["Week"]:
        _ski_week(ctx, days, today)
        if _manages(ctx):
            _ski_workload(ctx, days)
    with tabs["Season"]:
        _ski_season(ctx, days, today)
        if _manages(ctx):
            _ski_consistency(ctx, today)
    if "Volunteer shifts" in tabs:  # never a volunteer's (_VOLUNTEER_HIDDEN)
        with tabs["Volunteer shifts"]:
            _ski_volunteers(ctx, days, today, _ski_area())
    with tabs["CE trainings"]:
        _ski_ce(ctx, today)
    if "Calendar" in tabs:
        with tabs["Calendar"]:
            _ski_calendar(ctx, days, today)
    if "Lesson coverage" in tabs:
        with tabs["Lesson coverage"]:
            if tabs["Lesson coverage"].open:
                from . import ski_audit
                ski_audit.render_coverage(ctx)


# ---------------------------------------------------------------------------
# SLC School District: the term
# ---------------------------------------------------------------------------
def view_school(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    evs = ctx.snap.events[ctx.snap.events["source"] == "school_district"].sort_values("start")
    if evs.empty:
        st.info(f"No {C.SCHOOL_DISTRICT_LABEL} schedule loaded. It comes in as data/raw/{C.SCHOOL_DISTRICT_FILE}.")
        return
    visits = evs[evs["event_type"] != rules.CLOSURE]
    closures = evs[evs["event_type"] == rules.CLOSURE]
    upcoming = visits[(visits["start"].dt.date >= today) & (visits["status"] != "cancelled")]
    if not upcoming.empty:
        nxt = upcoming.iloc[0]
        st.markdown(f"<div class='rb-banner'><strong>Next visit:</strong> {html.escape(ui.when_text(nxt))} · "
                    f"{html.escape(nxt['group_name'])} · {html.escape(nxt['program'])}</div>", unsafe_allow_html=True)
    levels = [lv for lv in ("Elementary", "Middle", "High") if any(lv in t for t in visits["tags"])]
    chosen = st.pills("Level", levels, selection_mode="multi", default=levels, key="school_levels")
    if chosen:
        visits = visits[visits["tags"].apply(lambda t: bool(set(t) & set(chosen)))]
    tab_term, tab_rot, tab_rooms = _tabs("school", ["Term schedule", "Monthly rotation", "Room notes"])
    with tab_term:
        table = pd.DataFrame({
            "Date": visits["start"].dt.date, "Day": visits["start"].dt.strftime("%a"),
            "Time": [rules.fmt_range(s, e) for s, e in zip(visits["start"], visits["end"])],
            "School": visits["group_name"],
            # The district's level only: Roundup's own tags (a draft, "changed:<id>") are never words on screen.
            "Level": visits["tags"].apply(lambda t: ", ".join(x for x in t if x in ("Elementary", "Middle", "High"))),
            "Programs": visits["program"], "Codes": visits["program_code"],
            "Status": visits["status"].map(ui.status_text), "Notes": visits["notes"]})
        key = f"school-term-{ui.nonce('schoolterm')}"
        st.dataframe(table, hide_index=True, width="stretch", height=520,
                     on_select=functools.partial(_open_ticked, key, list(visits["event_id"]), "schoolterm"),
                     selection_mode="single-row", key=key,
                     column_config={"Date": st.column_config.DateColumn(format="MMM D, YYYY"),
                                    "Notes": st.column_config.TextColumn(width="large")})
        st.caption("Tick a row to open the visit. Read from the district's Jan–Apr schedule. Visits set their own "
                   "times, so the Recreation time-block rules don't apply to them.")
    with tab_rot:
        live = visits[visits["status"] != "cancelled"]
        if live.empty:
            st.caption("No visits for these levels.")
        else:
            pivot = (live.assign(Month=live["start"].dt.strftime("%m %b"))
                     .groupby(["group_name", "Month"])["program_code"]
                     .apply(lambda s: " · ".join(dict.fromkeys(s))).unstack(fill_value=""))
            pivot.columns = [c.split(" ", 1)[1] for c in pivot.columns]
            st.dataframe(pivot.rename_axis("School"), width="stretch")
            st.caption("Program codes per school per month: IC = indoor climbing, TB = teambuilding (life skills), "
                       "SS = snowshoeing, NS = Nordic skiing, EAL = equestrian.")
    with tab_rooms:
        if closures.empty:
            st.caption("No room notes.")
        else:
            st.caption(ui.plural(len(closures), "room note") + " on the district's schedule.")
        for ev in closures.to_dict("records"):
            st.markdown(f"<div class='rb-check'><strong>{html.escape(ui.when_text(pd.Series(ev)))}</strong> · "
                        f"{html.escape(ev['title'])}" + (f" · {html.escape(ev['notes'])}" if ev["notes"] else "")
                        + "</div>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Equestrian: the session sheet
# ---------------------------------------------------------------------------
# A lesson's kind in words; Equine Assisted Learning by its name, never its code alone.
_EQ_KINDS = {"private": "Private", "group lesson": "Group lesson", "group": "Group", "eal": "Equine Assisted Learning"}
NO_RIDER = "ⓘ No rider yet"  # a check, never a conflict's ⚠︎
EQ_TABS = ("Day sheet", "Week", "Horses", "Volunteer spots", MATCH_TAB)
# The sheet against Outlook on the Week's cards: a check (ⓘ), never a conflict's ⚠︎ (Does it match? lists them all).
_EQ_CHECKS = {"times differ": "ⓘ Times differ", "only in Outlook": "ⓘ Only in Outlook"}
_ROLE_SHORT = {"Leader": "Leaders", "Sidewalker": "Sidewalkers", "Spotter": "Spotters",
               "Leader shadow": "Shadows", "Sidewalker shadow": "Shadows", "EAL assist": "EAL assists"}


def _eq_checks(ctx: ui.Context) -> dict[str, str]:
    """event id -> "ⓘ Times differ" or "ⓘ Only in Outlook" for the lessons the sheet and the NAC Equestrian Outlook
    calendar don't agree on (Snapshot.eq_sync), for the Week's cards."""
    sync = ctx.snap.eq_sync
    if sync is None or sync.empty:
        return {}
    out: dict[str, str] = {}
    for status, sheet_id, outlook_id in zip(sync["status"], sync["sheet_event_id"], sync["outlook_event_id"]):
        words = _EQ_CHECKS.get(status)
        if words:
            for i in (sheet_id, outlook_id):
                if isinstance(i, str) and i:
                    out[i] = words
    return out


def _px(n: int) -> int:
    """A table column width that grows with the text size setting."""
    return int(n * ui.text_scale())


def _eq_kind(ev) -> str:
    return next((_EQ_KINDS[t] for t in ev["tags"] if t in _EQ_KINDS), "")


def _eq_who(title: str) -> str:
    """'Private lesson · A.B.' -> 'A.B.'; a group's title is its name."""
    return title.split(" · ", 1)[1] if " · " in title else title


def _eq_rows(ctx: ui.Context, first: date, last: date) -> pd.DataFrame:
    """The sheet's cleaned lesson rows in [first, last], each with the event it became."""
    rows = ctx.snap.eq_rows
    if rows is None or rows.empty:
        return pd.DataFrame(columns=[*equestrian.SNAPSHOT_COLUMNS, "event_id", "day"])
    rows = rows[rows["kind"] != "mod"].copy()
    rows["day"] = pd.to_datetime(rows["date"]).dt.date
    rows = rows[(rows["day"] >= first) & (rows["day"] <= last)]
    rows["event_id"] = [equestrian.row_event_id(r) for r in rows.to_dict("records")]
    return rows.sort_values(["day", "start"])


def _eq_stamp(ctx: ui.Context) -> str:
    bits = []
    if ctx.snap.eq_imported_at:
        bits.append(f"Session sheet imported {ui.fmt_stamp(ctx.snap.eq_imported_at)}")
    if ctx.snap.refreshed_at:
        bits.append(f"Outlook as of {ui.fmt_stamp(ctx.snap.refreshed_at)}")
    return " · ".join(bits) + "." if bits else ""


def _roles(text: str) -> list[str]:
    return [r for r in str(text).split("; ") if r]


def _eq_filled(ev, sheet_filled: int, spots: int) -> int:
    """A sheet lesson's volunteer spots filled, as Open needs counts them (needs.needs_of): the sheet's count, plus
    spots picked up in Roundup, less a listed volunteer who can't make it; never below 0 or above its spots. `ev` is
    the lesson's event (a dict or a row); None (a row with no event) keeps the sheet's count."""
    if ev is None:
        return min(spots, max(0, sheet_filled))
    tags = ev.get("tags") if isinstance(ev, dict) else ev["tags"]
    tags = tags if isinstance(tags, (list, tuple)) else []
    declined = sum(str(t).startswith(planning.DECLINED_VOL_TAG + ":") for t in tags)
    return min(spots, max(0, sheet_filled + len(planning.volunteers_added(ev)) - declined))


# Volunteer seats as the volunteer team's board draws them (team_home.seats_html: a square a seat, navy once filled,
# then "2 of 3"): its own rules, so the Day sheet (which Home draws too) and Volunteer spots show them anywhere.
SEATS_CSS = """<style>
.rb-seats-row { display:flex; flex-wrap:wrap; align-items:center; gap:.4rem; margin:0; }
.rb-seats { display:inline-flex; flex-wrap:wrap; gap:3px; max-width:9rem; }
.rb-seat { display:inline-block; width:.8rem; height:.8rem; box-sizing:border-box; border-radius:2px;
  border:2px solid var(--st-needs-border); background:transparent; }
.rb-seat.rb-seat-on { background:var(--rb-heading); border-color:var(--rb-heading); }
.rb-seats-n { white-space:nowrap; color:var(--rb-ink); }
.rb-seats-roles { display:block; color:var(--rb-muted); font-size:.85rem; line-height:1.4; margin-bottom:.4rem; }
.rb-board-wrap.rb-daysheet-home { max-height:none; }
</style>"""


def seats_html(have: int, need: int) -> str:
    """'■■□ 2 of 3 volunteers' ('1 of 1 volunteer') as squares and words (team_home.seats_html, the one seats look),
    counted, never named; read out as '2 of 3 volunteer spots filled'."""
    from .team_home import seats_html as drawn
    word = "volunteer" if need == 1 else "volunteers"
    return drawn(have, need).replace("</span></div>", f" {word}</span></div>", 1)


def seats_cell(have: int, need: int, roles: str = "") -> str:
    """A lesson's volunteer seats, with its roles under them ('Leader, 2 Sidewalkers')."""
    return seats_html(have, need) + (f"<span class='rb-seats-roles'>{html.escape(ui.keep_counts(roles))}</span>"
                                     if roles else "")


def _eq_day(ctx: ui.Context, day: date, *, home: bool = False, pins: dict | None = None) -> None:
    """One day the way the sheet lays it out: time, lesson (type and rider or group), instructor, horses,
    volunteers. A board like the program's others, so its words wrap in their cells and nothing is cut off or left
    in a sideways scroll (a table did that to the volunteer line at 1366 px); a phone shows each lesson as a card,
    and a lesson opens its details. `home`: eq_day_sheet's."""
    evs = ui.on_day(ctx.snap.events[ctx.snap.events["source"] == equestrian.SOURCE], day)
    mod = evs[evs["event_type"] == "MOD"]
    lessons = evs[evs["event_type"] != "MOD"].sort_values("start")
    if not mod.empty:
        names = ", ".join(ctx.staff_name(s) for ids in mod["staff"] for s in ids)
        st.markdown(f"<p><strong>Manager on duty:</strong> {html.escape(names)}</p>", unsafe_allow_html=True)
    if lessons.empty:
        st.info(f"Nothing on the session sheet for {day:%A, %B} {day.day}.")
        return
    rows = _eq_rows(ctx, day, day).set_index("event_id")
    gm = _eq_gomeddo(ctx) if not home else pd.DataFrame()
    ready = dict(zip(gm["sheet_event_id"], gm["readiness"])) if not gm.empty else {}

    def words(text: str) -> str:
        return html.escape(ui.keep_together(text)) if text else "<span class='rb-muted'>—</span>"

    board = []
    for ev in lessons.to_dict("records"):
        r = rows.loc[ev["event_id"]] if ev["event_id"] in rows.index else None
        roles = _roles(r["volunteer_roles"]) if r is not None else []
        filled = _eq_filled(ev, int(float(r["volunteers_filled"] or 0)), len(roles)) if r is not None and roles else 0
        notes = ["Outlook: " + n.split(": ", 1)[1] for n in str(ev["notes"]).split(" | ") if n.startswith("Outlook has: ")]
        if equestrian.NO_RIDER_NOTE in str(ev["notes"]):
            notes.insert(0, NO_RIDER)
        # Type and rider together, first, so a phone's card leads with them; the lesson's notes under them (a
        # column of its own, mostly dashes, took the room the others need).
        cells = [_cell(ui.keep_together(f"{_eq_kind(ev)} · {_eq_who(ev['title'])}"), "equestrian",
                       small=ui.keep_together(" · ".join(notes)), ids=[ev["event_id"]], ctx=ctx,
                       pin=pin_of(ctx, pins, ev["event_id"])),
                 words(", ".join(people.short_name(ctx.staff_name(s)) for s in ev["staff"])),
                 words(", ".join(ev["equipment"])),
                 seats_cell(filled, len(roles), equestrian.role_summary(roles)) if roles else words("")]
        if ready:
            cells.append(words(eqsync.readiness_label(ready.get(ev["event_id"], "")) or "Not in GoMeddo"))
        # A time may wrap after its dash, never inside "10:50 AM" (the board's .rb-daysheet rule).
        board.append((ui.keep_together(rules.fmt_range(ev["start"], ev["end"])), cells))
    st.html(SEATS_CSS + (PIN_CSS if pins else ""))
    _board("Time", ["Lesson", "Instructor", "Horses", "Volunteers", *(["GoMeddo"] if ready else [])], board,
           name=f"Day sheet, {day:%A, %B} {day.day}", cls="rb-daysheet rb-daysheet-home" if home else "rb-daysheet")
    if home:
        return
    st.caption("Click a lesson to open it. Riders show as initials; volunteers are counted, never named."
               + (" GoMeddo: how ready GoMeddo says the lesson is"
                  + (" (see Does it match?)." if _plans(ctx) else ".") if ready else ""))


def _eq_horses(ctx: ui.Context, days: list[date], today: date) -> None:
    """Horses x days: which lessons each horse is in (under each horse's state and week, views/horses_view.py)."""
    from .horses_view import reason_words
    evs = rules.active(ui.in_range(ctx.snap.events, days[0], days[-1]))
    evs = evs[(evs["source"] == equestrian.SOURCE) & (evs["equipment"].apply(len) > 0)]
    herd = sorted(set(ctx.snap.resources.loc[ctx.snap.resources["resource_type"] == "horse", "name"])
                  | {h for hs in evs["equipment"] for h in hs})
    if not herd:
        st.info("No horses on the session sheet this week.")
        return
    recs = evs.to_dict("records")
    rows, idle = [], []
    for horse in herd:
        cells, total = [], 0
        for d in days:
            hits = sorted((e for e in recs if horse in e["equipment"] and e["start"].date() == d),
                          key=lambda e: e["start"])
            total += len(hits)
            out = planning.horse_out(ctx.plans, horse, d)
            # A day the horse is out: said in words, and each lesson it's still booked for is marked.
            cell = f'<span class="rb-cell rb-off">Out · {html.escape(reason_words(out).lower())}</span>' if out else ""
            cell += "".join(_cell(("⚠︎ " if out else "") + rules.fmt_time(e["start"]), "equestrian",
                                  cls="rb-unstaffed" if out else "",
                                  small=f"{_eq_kind(e)} · {_eq_who(e['title'])}" + (" · needs another horse" if out else ""),
                                  ids=[e["event_id"]], ctx=ctx) for e in hits)
            cells.append(cell)
        # A horse with no lesson and no day out all week folds under the board (fold_empty).
        (rows if any(cells) else idle).append((horse, [*cells, f"<strong>{total}</strong>"]))
    ui.subsection("Lessons by day")
    shown = fold_empty(rows, idle, "horses")
    shut = closed_heads(ctx, days)
    st.html(CLOSED_CSS)
    board_fold(days, today, "horses",
               lambda: _board("Horse", [_day_head(d, today) for d in days], shown, totals="Week", cls="rb-fold",
                              closed=[shut.get(d, "") for d in days]))
    if rows:
        _empty_toggle(idle, "horses", "horse", "horses")
    st.caption("One row per horse on the session sheet; click a lesson to open it. \"Out\" is a day the horse "
               "rests, sees the farrier or the vet, is out of work or retired (marked out above); ⚠︎ marks a lesson "
               "it is still booked for, a conflict. A horse in two lessons at once shows on Conflicts. The daily and "
               "weekly lesson limits are checked there too.")


def _eq_volunteers(ctx: ui.Context, days: list[date], today: date) -> None:
    """Volunteer spots the sheet asks for: per day by role, and the lessons that still need someone. Titled
    with the week it shows, which isn't always this week."""
    first = f"{days[0]:%a %b} {days[0].day}"
    week = f"the week of {first}"
    ui.section(f"Week of {first}")
    rows = _eq_rows(ctx, days[0], days[-1])
    rows = rows[rows["volunteer_roles"] != ""]
    if rows.empty:
        st.info("No sheet yet for this week." if _past_sheet(ctx, days[0])
                else f"The session sheet asks for no volunteers in {week}.")
        return
    rows = rows.assign(n=rows["volunteer_roles"].map(lambda v: len(_roles(v))),
                       filled=pd.to_numeric(rows["volunteers_filled"], errors="coerce").fillna(0).astype(int))
    # Spots picked up in Roundup count too: each row's merged event carries them.
    rows = rows.assign(filled=[_eq_filled(ctx.by_id.get(eid), int(f), int(n))
                               for eid, f, n in zip(rows["event_id"], rows["filled"], rows["n"])])
    spots, filled = int(rows["n"].sum()), int(rows["filled"].sum())
    no_rider = rows[(rows["kind"].isin(["private", "group lesson"])) & (rows["riders"].isin(["0", ""]))]
    st.markdown("<div class='rb-stats'>" + _pill(spots, "volunteer spots", one="volunteer spot")
                + _pill(filled, "filled") + _pill(spots - filled, "still open", alert=True)
                + _pill(len(no_rider), "lessons ask for volunteers but have no rider yet", check=True,
                        one="lesson asks for volunteers but has no rider yet") + "</div>", unsafe_allow_html=True)
    ui.subsection("By day")
    order = list(dict.fromkeys(_ROLE_SHORT.values()))
    per_day = []
    for d in days:
        today_rows = rows[rows["day"] == d]
        if today_rows.empty:
            continue
        counts = {k: 0 for k in order}
        for v in today_rows["volunteer_roles"]:
            for r in _roles(v):
                counts[_ROLE_SHORT.get(r, "Other")] = counts.get(_ROLE_SHORT.get(r, "Other"), 0) + 1
        n, f = int(today_rows["n"].sum()), int(today_rows["filled"].sum())
        per_day.append({"Day": _day_head(d, today), **{k: v for k, v in counts.items() if v or k in order},
                        "Spots": n, "Filled": f, "Open": n - f})
    st.dataframe(pd.DataFrame(per_day), hide_index=True, width="stretch")
    ui.subsection("Lessons that still need volunteers")
    need = rows[rows["filled"] < rows["n"]]
    if need.empty:
        st.caption(f"Every volunteer spot in {week} is filled.")
        return
    # Only what is still to come: from today on, and today only lessons that haven't started.
    from ..todo import now_for
    now = now_for(ctx.snap.mode, today)
    need = need[[d > now.date() or (d == now.date() and (not s or pd.Timestamp(f"{d} {s}") > now))
                 for d, s in zip(need["day"], need["start"])]]
    if need.empty:
        st.caption(f"No lesson still to come in {week} needs volunteers.")
        return
    items = []
    for r in need.to_dict("records"):
        day = r["day"]
        start, end = pd.Timestamp(f"{day} {r['start']}"), pd.Timestamp(f"{day} {r['end']}")
        flags = []
        vol_time = ""
        if r["volunteer_start"] and r["volunteer_end"]:
            vs, ve = pd.Timestamp(f"{day} {r['volunteer_start']}"), pd.Timestamp(f"{day} {r['volunteer_end']}")
            vol_time = f"Volunteers {rules.fmt_range(vs, ve)}"
            if vs > start or ve < end:
                flags.append("volunteer time doesn't cover the lesson")
        else:
            flags.append("no volunteer time on the sheet")
        if r["kind"] in ("private", "group lesson") and r["riders"] in ("0", ""):
            flags.append("no rider yet")
        items.append({"event_id": r["event_id"], "when": f"{_day_head(day, today)}, {rules.fmt_time(start)}",
                      "what": r["title"], "have": int(r["filled"]), "need": int(r["n"]),
                      "roles": equestrian.role_summary(_roles(r["volunteer_roles"])), "detail": vol_time,
                      "checks": flags, "kinds": ["volunteers"]})
    _eq_need_rows(ctx, items, "eq_need")
    st.caption("Counts come from the sheet's Volunteers assigned column, plus spots picked up in Roundup; names are "
               "never read. Click a lesson to open it.")


# ---------------------------------------------------------------------------
# What a lesson still needs, with the way to fill it in place (the Day sheet and Volunteer spots)
# ---------------------------------------------------------------------------
EQ_FILL_WORDS = {"instructor": "Find an instructor", "staff": "Find an instructor", "horse": "Find a horse"}
EQ_ASK = "Ask the volunteer team"  # a program manager's or Leadership's volunteer spot (store.needs_sign_off)
EQ_OFFER = "Offer it"  # the volunteer team's own (team_home.OFFER_IT)
EQ_OFFER_KEY = "_rb_eq_offer"  # the lesson whose volunteer pop-up is open (plain values)
EQ_NEED_CSS = """<style>
[class*="st-key-rb_eqneed_"] { border-bottom:1px solid var(--rb-border); padding:.15rem 0; }
/* Streamlit pulls a markdown block up by a paragraph's margin (-1rem): these paragraphs have none, so the words
   stay inside their row, never on its rule. */
[class*="st-key-rb_eqneed_"] [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"] { margin-bottom:0; }
p.rb-eqneed-when { margin:0 0 .3rem 0; font-weight:700; color:var(--rb-ink); }
p.rb-eqneed-sub { margin:0 0 .3rem 0; color:var(--rb-muted); line-height:1.45; }
p.rb-eqneed-state { margin:0 0 .3rem 0; color:var(--rb-ink); }
[class*="st-key-eq_see_"] button { padding-left:0 !important; padding-right:0 !important; min-height:0;
  justify-content:flex-start; }
[class*="st-key-eq_see_"] button p { color:var(--rb-link); text-align:left; text-decoration:underline;
  text-underline-offset:.15em; }
@media (max-width: 640px) {
  [class*="st-key-rb_eqneed_"] { border:1px solid var(--rb-border); border-radius:8px; padding:.4rem .7rem;
    margin-bottom:.5rem; }
}
</style>"""


def _vol_state(ctx: ui.Context, event_id: str) -> str:
    """Where this lesson's volunteer spots stand in Roundup: 'Offered to volunteers' (an offer still open), 'Asked the
    volunteer team' (an ask waiting for their yes), or '' (nobody asked yet)."""
    from .. import offers, signoffs
    for b in offers.batches(ctx.plans):
        # Only an offer someone may still take: one partly taken with nobody left to ask ("part") is over
        if b["event_id"] == str(event_id) and b["kind"] == "volunteers" and b["state"] == "open":
            return "Offered to volunteers"
    asks = signoffs.rows(ctx.plans)
    if not asks.empty:
        mine = asks[(asks["event_id"].astype(str) == str(event_id)) & (asks["kind"] == signoffs.KIND)
                    & asks["state"].isin(signoffs.OPEN)]
        if not mine.empty and any(signoffs.asker(r) for r in mine.to_dict("records")):
            return "Asked the volunteer team"
    return ""


def _open_eq_offer(need: dict) -> None:
    """Ask the volunteer team or Offer it: the volunteer pop-up for this lesson (one pop-up at a time)."""
    ui._close_details()
    st.session_state[EQ_OFFER_KEY] = dict(need)


def _close_eq_offer() -> None:
    st.session_state.pop(EQ_OFFER_KEY, None)


@st.dialog("Ask the volunteer team", width="large", on_dismiss=_close_eq_offer)
def _eq_ask_dialog(ctx: ui.Context, need: dict) -> None:
    from . import needs as needs_view
    needs_view._volunteer_body(ctx, need)  # it starts with ctx = ui.fresh(ctx); offer.offer_form asks the team


@st.dialog("Offer to volunteers", width="large", on_dismiss=_close_eq_offer)
def _eq_offer_dialog(ctx: ui.Context, need: dict) -> None:
    from . import needs as needs_view
    needs_view._volunteer_body(ctx, need)


def eq_offer_pop_up(ctx: ui.Context) -> None:
    """The volunteer pop-up a lesson's Ask the volunteer team or Offer it opened, while no other pop-up is open."""
    from .. import store as rstore
    need = st.session_state.get(EQ_OFFER_KEY)
    if not need:
        return
    if ui.pop_up_open():
        _close_eq_offer()
        return
    (_eq_ask_dialog if rstore.needs_sign_off(ctx.view.role, "volunteers") else _eq_offer_dialog)(ctx, need)


def _eq_steps(ctx: ui.Context, item: dict, key: str) -> None:
    """The ways to fill what the lesson still needs, in place: Find an instructor and Find a horse open Fill this
    booking (a role that assigns); a volunteer spot short gets Ask the volunteer team (a program manager or
    Leadership) or Offer it (the volunteer team), or says where it stands."""
    from .. import store as rstore
    from . import fill
    ev = ctx.by_id.get(item["event_id"])
    shown = False
    for kind in item["kinds"]:
        if kind in EQ_FILL_WORDS and ev is not None and fill.fillable(ctx, ev):
            k = f"{key}_find_{kind}_{ui.wkey(item['event_id'])}"
            st.button(EQ_FILL_WORDS[kind], key=k, type="secondary",
                      icon=":material/pets:" if kind == "horse" else ":material/person_search:",
                      on_click=fill.open_fill, args=(item["event_id"], "horse" if kind == "horse" else "staff"),
                      kwargs={"page": PAGE, "replaces": item.get("replaces", "") if kind == "horse" else ""})
            ui.name_button(k, f"{EQ_FILL_WORDS[kind]}: {item['what']}, {item['when']}")
            shown = True
        elif kind == "volunteers" and ev is not None and ctx.store is not None \
                and rstore.can_offer(ctx.view.role, "volunteers"):
            state = _vol_state(ctx, item["event_id"])
            verb = EQ_ASK if rstore.needs_sign_off(ctx.view.role, "volunteers") else EQ_OFFER
            if state:
                st.markdown(f"<p class='rb-eqneed-state'>{html.escape(state)}</p>", unsafe_allow_html=True)
            start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
            need = {"event_id": str(ev["event_id"]), "kind": "volunteers", "title": str(ev["title"]),
                    "start": start.isoformat(), "end": end.isoformat(),
                    "count": max(1, int(item["need"]) - int(item["have"]))}
            k = f"{key}_vol_{ui.wkey(item['event_id'])}"
            st.button("See where it stands" if state else verb, key=k, type="tertiary" if state else "secondary",
                      icon=":material/campaign:", on_click=_open_eq_offer, args=(need,))
            ui.name_button(k, f"{'See where it stands' if state else verb}: {item['what']}, {item['when']}")
            shown = True
    if not shown:
        st.markdown("<p class='rb-eqneed-sub'>Open</p>", unsafe_allow_html=True)


def _eq_need_rows(ctx: ui.Context, items: list[dict], key: str) -> None:
    """One row per lesson still to fill: when, the lesson (it opens Details) with its checks ("ⓘ no rider yet"),
    its volunteer seats ("2 of 3 volunteers", counted, never named) and the way to fill it (_eq_steps). On a phone
    each is a card."""
    st.html(SEATS_CSS)
    st.html(EQ_NEED_CSS)
    phone = ui.is_phone()
    for i, it in enumerate(items):
        with st.container(key=f"rb_eqneed_{key}_{i}"):
            cols = [st.container()] * 4 if phone else st.columns([1.3, 2.6, 1.7, 1.8], vertical_alignment="center",
                                                                  gap="small")
            cols[0].markdown(f"<p class='rb-eqneed-when'>{html.escape(ui.keep_together(it['when']))}</p>",
                             unsafe_allow_html=True)
            with cols[1]:
                k = f"eq_see_{key}_{ui.wkey(it['event_id'], i)}"
                st.button(ui._md(ui.keep_together(it["what"])), key=k, type="tertiary", on_click=ui.open_details,
                          args=([it["event_id"]], PAGE, it["what"]))
                ui.name_button(k, f"Details: {it['what']}, {it['when']}")
                sub = [*([it["detail"]] if it.get("detail") else []),
                       *([f"ⓘ {'; '.join(it['checks'])}"] if it.get("checks") else [])]
                if sub:
                    st.markdown("<p class='rb-eqneed-sub'>" + " · ".join(html.escape(ui.keep_together(s)) for s in sub)
                                + "</p>", unsafe_allow_html=True)
            if it.get("need"):
                cols[2].markdown(seats_cell(it["have"], it["need"], it.get("roles", "")), unsafe_allow_html=True)
            else:
                cols[2].markdown("<p class='rb-eqneed-sub'>No volunteer spots</p>", unsafe_allow_html=True)
            with cols[3]:
                _eq_steps(ctx, it, key)


def _eq_day_to_fill(ctx: ui.Context, day: date, today: date) -> None:
    """Under the Day sheet, for a role that assigns or offers: the day's lessons still to come that need an instructor,
    a horse or volunteers, each with its way to fill it in place (_eq_need_rows). Nothing when nothing does."""
    from .. import needs as needs_mod
    from .. import store as rstore
    from ..todo import now_for
    assigns = ctx.store is not None and ctx.can("assignments")
    offers = ctx.store is not None and rstore.can_offer(ctx.view.role, "volunteers")
    if not (assigns or offers) or day < today:
        return
    now = pd.Timestamp(now_for(ctx.snap.mode, today))
    evs = ui.on_day(ctx.snap.events[ctx.snap.events["source"] == equestrian.SOURCE], day)
    evs = rules.active(evs[evs["event_type"] != "MOD"]) if not evs.empty else evs
    rows = _eq_rows(ctx, day, day).set_index("event_id") if not evs.empty else None
    items = []
    for ev in evs.sort_values("start").to_dict("records") if not evs.empty else []:
        if pd.Timestamp(ev["end"]) <= now:
            continue
        kinds = [k for k, _, _ in needs_mod.needs_of(ev) if k in ("instructor", "staff", "horse", "volunteers")]
        # A horse booked on a day it is out (views/horses_view.py) needs another in its place
        out = next(((h, planning.horse_out(ctx.plans, h, day)) for h in ev.get("equipment") or []
                    if planning.horse_out(ctx.plans, h, day)), None)
        if out:
            kinds.append("horse")
        kinds = [k for k in dict.fromkeys(kinds) if (k == "volunteers" and offers) or (k != "volunteers" and assigns)]
        if not kinds:
            continue
        r = rows.loc[ev["event_id"]] if rows is not None and ev["event_id"] in rows.index else None
        roles = _roles(r["volunteer_roles"]) if r is not None else []
        have = _eq_filled(ev, int(float(r["volunteers_filled"] or 0)), len(roles)) if r is not None and roles else 0
        checks = ["no rider yet"] if equestrian.NO_RIDER_NOTE in str(ev["notes"]) else []
        detail = ""
        if out:  # a conflict (rule horse_unavailable), said as one, never as a check
            from .horses_view import reason_words
            detail = f"⚠︎ Conflict: {out[0]} is out ({reason_words(out[1]).lower()})"
        items.append({"event_id": ev["event_id"], "replaces": out[0] if out else "",
                      "when": rules.fmt_range(ev["start"], ev["end"]),
                      "what": f"{_eq_kind(ev)} · {_eq_who(ev['title'])}".strip(" ·"), "have": have,
                      "need": len(roles), "roles": equestrian.role_summary(roles) if roles else "", "detail": detail,
                      "checks": checks, "kinds": kinds})
    if not items:
        return
    ui.subsection(f"Still to fill, {day:%a %b} {day.day}")
    _eq_need_rows(ctx, items, "eq_day")


def _eq_gomeddo(ctx: ui.Context) -> pd.DataFrame:
    """The session sheet's lessons against GoMeddo's (empty when GoMeddo has no Equestrian lessons in this mode)."""
    try:
        records = sf_reader(ctx).gomeddo_reservations(resource_types=C.GOMEDDO_EQ_RESOURCE_TYPES)
    except Exception:  # a reader that can't answer (live mode not set up): the sheet still shows
        records = []
    lessons = eqsync.gomeddo_lessons(records)
    if lessons.empty:
        return pd.DataFrame(columns=eqsync.GOMEDDO_COLUMNS)
    return eqsync.compare_gomeddo(ctx.snap.eq_rows, lessons)


def _picked_eq_day() -> None:
    if st.session_state.get("eq_day"):
        ui.set_day(st.session_state["eq_day"])


def _past_sheet(ctx: ui.Context, day: date) -> bool:
    """True for a day after the last one on the Equestrian session sheet (it isn't on it yet)."""
    end = data.source_ends(ctx.snap).get("equestrian")
    return end is not None and day > end


def eq_sheet_empty(ctx: ui.Context, day: date) -> bool:
    """True for a day the imported session sheet reaches and has no lesson on (Home then says so and offers the next
    day with lessons); False while no sheet is imported or past its last day, where eq_day_sheet's own line says so."""
    if ctx.snap.eq_rows is None or ctx.snap.eq_rows.empty or _past_sheet(ctx, day):
        return False
    evs = ui.on_day(ctx.snap.events[ctx.snap.events["source"] == equestrian.SOURCE], day)
    return evs[evs["event_type"] != "MOD"].empty


def eq_day_sheet(ctx: ui.Context, day: date, *, home: bool = False, pins: dict | None = None) -> None:
    """The Day sheet tab's body for one day, which Home draws too: the session sheet's day (_eq_day), "No sheet yet
    for this day." past its last day, and one line when no sheet is imported (no command: Home shows it too). Its
    lessons are open_attr buttons, which reach whichever page calls ui.board_clicks, and it has no widget of its own,
    so it needs no page or key. `home` (Home's picture at the full width): the sheet grows to fit, never a scroll box
    of its own, without the GoMeddo column (Does it match? holds it) and without the line under it (Help holds it)."""
    if ctx.snap.eq_rows is None or ctx.snap.eq_rows.empty:
        st.info("The Equestrian session sheet isn't imported yet.")
        return
    if _past_sheet(ctx, day):
        st.info("No sheet yet for this day.")  # Program schedules' own line says where the sheet ends
        return
    _eq_day(ctx, day, home=home, pins=pins)


def view_equestrian(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    if ctx.snap.eq_rows is None or ctx.snap.eq_rows.empty:
        view_week(ctx, cal, days, today)
        st.caption("The Equestrian session sheet isn't imported yet. Download it from Google Sheets "
                   "(File → Download → Microsoft Excel), then run "
                   "`.\\.venv\\Scripts\\python.exe -m roundup.import_schedule equestrian \"<the .xlsx>\"`.")
        return
    shared = ui.current_day(ctx)
    day = shared if days[0] <= shared <= days[-1] else days[0]
    if st.session_state.get("eq_day") != day:
        st.session_state["eq_day"] = day
    stamp = _eq_stamp(ctx)
    if stamp:
        st.caption(stamp)
    # Five tabs (a staff member or volunteer doesn't get Does it match?, a volunteer not Volunteer spots: _role_tabs).
    labels = _role_tabs(ctx, list(EQ_TABS))
    tabs = dict(zip(labels, _tabs("equestrian", labels)))
    with tabs["Day sheet"]:
        st.segmented_control("Day", days, key="eq_day", required=True, label_visibility="collapsed",
                             on_change=_picked_eq_day, format_func=lambda d: _day_pick(d, today))
        picked = st.session_state.get("eq_day") or day
        eq_day_sheet(ctx, picked)
        if not _past_sheet(ctx, picked):
            _eq_day_to_fill(ctx, picked, today)  # Find an instructor, Find a horse, the volunteer spots, in place
    with tabs["Week"]:
        view_week(ctx, cal, days, today, checks=_eq_checks(ctx))
    with tabs["Horses"]:
        from . import horses_view
        shown = st.session_state.get("eq_day") or day
        horses_view.render(ctx, shown if days[0] <= shown <= days[-1] else day)
        _eq_horses(ctx, days, today)
    if "Volunteer spots" in tabs:  # never a volunteer's (_VOLUNTEER_HIDDEN)
        with tabs["Volunteer spots"]:
            _eq_volunteers(ctx, days, today)
    if MATCH_TAB in tabs:
        with tabs[MATCH_TAB]:
            if tabs[MATCH_TAB].open:  # worked out only while it is open
                from . import match_view
                match_view.render(ctx, "equestrian", days[0], days[-1])
    eq_offer_pop_up(ctx)  # Ask the volunteer team or Offer it, from the Day sheet or Volunteer spots


# ---------------------------------------------------------------------------
# Lodge, vehicles, volunteers: resource x day boards
# ---------------------------------------------------------------------------
def _overlaps_day(ev, d: date) -> bool:
    return ev["start"] < pd.Timestamp(d) + pd.Timedelta(days=1) and ev["end"] > pd.Timestamp(d)


_TURN_DAYS = 14  # Turnovers lists this many days from today, across weeks


def _lodge_room_count(ctx: ui.Context) -> int:
    return int((ctx.snap.resources["resource_type"] == "lodge room").sum())


def turnover_list(turns: pd.DataFrame, rooms: int, every_day: bool = False) -> list[dict]:
    """The days in `turns` (groupsplan.turnovers) with rooms checking out or in (`every_day`: all of them), each
    with what to watch: a day all `rooms` lodge rooms check out is a whole-lodge turnover, and a day over what
    housekeeping can turn says by how many."""
    out = []
    for r in turns.to_dict("records"):
        if not (r["out"] or r["in"] or every_day):
            continue
        whole = bool(rooms) and r["out"] >= rooms
        watch = [f"Whole lodge turns over (all {ui.plural(rooms, 'room')})"] if whole else []
        if r["over"]:
            watch.append(f"{ui.plural(r['out'] - r['capacity'], 'room')} more than housekeeping can turn")
        out.append({**r, "whole": whole, "watch": ("⚠︎ " + "; ".join(watch)) if watch else ""})
    return out


def _plan_missing() -> None:
    _needs_export("Big Picture plan", "bigpicture",
                  "Ask Groups & Military for the Big Picture sheet, downloaded from Google Sheets as Excel.",
                  kept="group names, days, head counts and room counts are kept; people are never read")


# ---------------------------------------------------------------------------
# Lodge & operations' boards: Lodge (stays as bars), Rooms by night, Turnovers, Vehicles
# ---------------------------------------------------------------------------
LODGE_TABS = ["Lodge", "Rooms by night", "Turnovers", "Vehicles"]
WARN = "\u26a0\ufe0e"
DOUBLE = f"{WARN} Double-\u2060booked"  # a word joiner: never "Double-" at the end of a line
# ...but in a night's cell (6.5rem across: Rooms by night, the Lodge tab's bars) "Double-booked" is wider than the
# cell's words at 768 px, so there it may break at its hyphen rather than run past the cell's edge.
DOUBLE_CELL = f"{WARN} Double-booked"
_DOUBLED = re.compile(f"{WARN}[ \u00a0]Double-")  # a card that says either: a double-booking goes first
_NIGHT_HOUR = 20  # a room's night is who is in it at 8 PM
# The boards' own looks, scoped to them. No "<" inside (Streamlit drops a style block that has one).
LODGE_CSS = """<style>
.rb-board-wrap.rb-lb-full { max-height:none; }
.rb-lb-full .rb-board { table-layout:fixed; }
/* Each night or day across keeps 6.5rem, as the Lodge grid's columns do: narrower than that (768 px on a Monday, with
   no day before today to fold) the board scrolls sideways in its frame instead of pushing a stay's words past its
   cell. The days folded before today (board_fold) leave the count, --rb-days. Drawn as cards (a phone, or a frame of
   36rem or less: ui's week_board), it keeps no width. */
@container rb-bd (min-width: 36.01rem) { .rb-lb-full .rb-board { min-width:calc(6.5rem + var(--rb-days, 7) * 6.5rem); } }
@media (max-width: 640px) { .rb-lb-full .rb-board { min-width:0; } }
.rb-lb-full .rb-board thead th:first-child { width:6.5rem; }
.rb-lb-full .rb-board td, .rb-lb-full .rb-board thead th { padding-left:.25rem; padding-right:.25rem; }
.rb-lb-full .rb-board tbody th { padding-left:.4rem; padding-right:.25rem; }
.rb-lb-full .rb-board .rb-name { white-space:normal; overflow-wrap:normal; word-break:normal; }
.rb-lb-full .rb-board td { overflow-wrap:normal; word-break:normal; }
/* position:relative: the screen-reader words in a bar (.rb-sr, position:absolute) scroll inside the frame with it,
   never widening the page past a narrow window (the grid is wider than 768 px). */
.rb-lb-wrap { overflow-x:auto; border:1px solid var(--rb-border); border-radius:8px; padding:.25rem .35rem;
  position:relative; }
.rb-lb-grid { display:grid; grid-template-columns:minmax(5.5rem, 7.5rem) repeat(7, minmax(6.5rem, 1fr));
  gap:.15rem .3rem; align-items:start; min-width:min-content; }
.rb-lb-head { font-size:.8rem; font-weight:700; color:var(--rb-muted); text-transform:uppercase; letter-spacing:.05em;
  padding:.3rem .2rem; border-bottom:2px solid var(--rb-border); }
.rb-lb-head.rb-lb-today { color:var(--rb-heading); box-shadow:inset 0 -3px 0 var(--rb-heading); }
.rb-lb-name { font-weight:700; padding:.3rem .2rem; color:var(--rb-ink); }
.rb-lb-track { border-bottom:1px solid var(--rb-border); align-self:stretch; }
.rb-lb-slot { min-width:0; padding:.1rem 0; }
.rb-lb-slot .rb-cell, .rb-lb-card .rb-cell { overflow-wrap:normal; word-break:normal; }
.rb-cell.rb-lb-held { border-left-style:solid; background:
  repeating-linear-gradient(135deg, var(--fill) 0 4px, var(--rb-card) 4px 8px); }
.rb-cell.rb-lb-closed { border-left:4px solid var(--rb-muted); color:var(--rb-ink);
  background:repeating-linear-gradient(135deg, var(--rb-grid) 0 .3rem, transparent .3rem .6rem); }
.rb-lb-open { color:var(--rb-muted); }
p.rb-lb-note { margin:.35rem 0; color:var(--rb-ink); }
p.rb-lb-quiet { margin:0 0 1rem 0; padding:.2rem 0; color:var(--rb-muted); line-height:1.4; font-size:.875rem;
  min-height:2.5rem; display:flex; align-items:center; }
.rb-lb-card { border:1px solid var(--rb-border); border-radius:8px; padding:.4rem .55rem; margin:.3rem 0; }
.rb-lb-card-name { font-weight:700; margin-bottom:.2rem; color:var(--rb-ink); }
[class*="st-key-rb_lb_lines_"] [data-testid="stBaseButton-tertiary"] { justify-content:flex-start !important;
  text-align:left; padding-left:0 !important; min-height:2.5rem !important; }
[class*="st-key-rb_lb_lines_"] [data-testid="stBaseButton-tertiary"] p { text-align:left; white-space:normal;
  overflow-wrap:normal; word-break:normal; }
</style>"""


def _lodge_css() -> None:
    st.html(LODGE_CSS)


def _plan(ctx: ui.Context):
    """The Big Picture plan, or None when it isn't loaded."""
    plan = getattr(ctx.snap, "big_picture", None)
    return plan if plan is not None and not plan.empty else None


def stay_words(ev, plan=None, night: date | None = None) -> str:
    """A lodge stay in words, the same on Lodge's Home and every Lodge board (resday.stay_words): "Sample Ski Club ·
    5 guests" (a Program stay on a night the Big Picture plan has exactly one group, groupsplan.plan_group),
    "Program stay · 5 guests", "Guest", "Guests · 3", "◐ On hold · ...". Never a guest's name. `night` defaults to
    the stay's first night. Groups & holds calls it too (keep its name)."""
    from .. import resday
    return resday.stay_words(ev, plan, night)


def _room_label(room: str) -> str:
    return re.sub(r"^Lodge Room\b", "Room", str(room))


def _lodge_room_names(ctx: ui.Context, evs: pd.DataFrame) -> list[str]:
    from .. import resday
    res = ctx.snap.resources
    names = set(res.loc[res["resource_type"] == "lodge room", "name"]) if not res.empty else set()
    names |= {r for rs in evs["rooms"] for r in rs if str(r).lower().startswith("lodge room")} if not evs.empty else set()
    return sorted(names, key=resday._name_key)


def _night_ts(d: date) -> pd.Timestamp:
    return pd.Timestamp(d) + pd.Timedelta(hours=_NIGHT_HOUR)


def _stays_in(ctx: ui.Context, days: list[date]) -> pd.DataFrame:
    evs = rules.active(ui.in_range(ctx.snap.events, days[0], days[-1] + timedelta(days=1)))
    return evs[evs["event_type"] == "lodge stay"]


def _on_night(stays: list[dict], room: str, d: date) -> list[dict]:
    t = _night_ts(d)
    return [e for e in stays if room in (e.get("rooms") or []) and pd.Timestamp(e["start"]) <= t < pd.Timestamp(e["end"])]


def _open_hits(ctx: ui.Context, rule_id: str) -> list[dict]:
    """The open hits of one rule (ui.active_violations: approved and cleared ones left out)."""
    v = ui.active_violations(ctx)
    if v is None or v.empty:
        return []
    return v[v["rule_id"] == rule_id].to_dict("records")


def _clashing(ctx: ui.Context, rule_id: str) -> set[frozenset]:
    """Pairs of bookings an open double-booking of this rule is about."""
    return {frozenset(str(i) for i in h["event_ids"]) for h in _open_hits(ctx, rule_id)}


_GENERIC_CONFLICT = re.compile(f"{WARN} Conflict(?:[\\s\u00a0\u2060]*·[\\s\u00a0\u2060]*)?")


def _double_said(cell: str, words: str = "") -> str:
    """A cell already says what is wrong ("⚠︎ Double-booked 1:30–2:00 PM"): the generic "⚠︎ Conflict" _cell adds for
    the same hit (and the "·" after it) is left out, so each fact is said once."""
    return _GENERIC_CONFLICT.sub("", cell, count=1)


def _only_double(ctx: ui.Context, event_id: str, rule_id: str) -> bool:
    """Is every open conflict this booking is in a double-booking of this rule? Then a night (or a bar) it isn't
    double-booked on says nothing of it: the night it is says "⚠︎ Double-booked"."""
    v = ui.active_violations(ctx)
    if v is None or v.empty:
        return True
    mine = v[(v["severity"] == "conflict") & v["event_ids"].apply(lambda ids: str(event_id) in [str(i) for i in ids])]
    return bool((mine["rule_id"] == rule_id).all())


def _quiet_night(ctx: ui.Context, cell: str, event_id: str) -> str:
    """A stay's cell on a night it is alone in its room: no conflict look for a double-booking on another night."""
    if not _only_double(ctx, event_id, "room_double_booked"):
        return cell
    return _double_said(cell).replace(" rb-conflict", "", 1)


def _stay_cell(ctx: ui.Context, room: str, stays: list[dict], night: date, plan, clashes: set[frozenset],
               heading: str) -> str:
    """One room on one night, or one stay across its nights: the stay in words (stay_words), on hold striped, two
    stays at once "⚠︎ Double-booked" with the conflict's dashed look."""
    from .. import resday
    ids = [e["event_id"] for e in stays]
    if len(stays) > 1:
        clash = any(frozenset({str(a), str(b)}) <= c for c in clashes for a in ids for b in ids if a != b)
        words = " / ".join(resday.stay_words(e, plan, night) for e in stays)
        cls = "rb-conflict" if clash else ""
        cell = _cell(DOUBLE_CELL if clash else f"{len(stays)} stays", "lodge", cls, words,
                     f"{_room_label(room)}: {words}", ids=ids, heading=heading, ctx=ctx)
        return _double_said(cell, DOUBLE_CELL) if clash else cell
    e = stays[0]
    words, named, held = resday.stay_bits(e, plan, night)
    tip = " · ".join(x for x in (words, resday.PLAN_TIP if named else "") if x)
    return _quiet_night(ctx, _cell(words, "lodge", "rb-lb-held" if held else "", tip=tip, ids=ids, heading=heading,
                                   ctx=ctx), e["event_id"])


# --- Turnovers: one line a day, the same words on Lodge's Home ------------------------------------------------
def _turn_rows(ctx: ui.Context, first: date, last: date) -> list[dict]:
    turns = groupsplan.turnovers(ctx.snap.events, first, last)
    rooms = _lodge_room_count(ctx)
    return turnover_list(turns, rooms, every_day=True)


def turnover_words(r: dict, hours: int | None = None) -> str:
    """A day's turnover line (resday.turnover_line), with "whole lodge" when every lodge room checks out."""
    from .. import resday
    line = resday.turnover_line(r, hours)
    return line + (" · whole lodge" if r.get("whole") and r.get("out") else "")


def _turnover_lines(ctx: ui.Context, rows: list[dict], key: str, *, quiet: bool = False) -> None:
    """Each day's turnover line, a quiet button that opens that day's stays together in Details (never one item per
    room). `quiet`: a day nothing turns over says so in grey; else it is left out."""
    hours = rules.turnover_limit()[1]
    with st.container(key=f"rb_lb_lines_{key}", gap="small"):
        for r in rows:
            d = r["day"]
            words = turnover_words(r, hours)
            if not (r["out"] or r["in"]):
                if quiet:
                    st.markdown(f"<p class='rb-lb-quiet'>{html.escape(ui.keep_together(words))}</p>",
                                unsafe_allow_html=True)
                continue
            if not r["out"]:
                words = f"{d:%a %b} {d.day}: no rooms turn over · {ui.plural(r['in'], 'room')} checking in"
            k = f"lb_turn_{key}_{d.isoformat()}"
            st.button(ui._md(ui.keep_together(words)), key=k, type="tertiary",
                      on_click=ui.open_details, args=(list(r["event_ids"]), PAGE, f"{d:%a %b} {d.day} · turnovers"))
            ui.name_button(k, words)


def _lodge_turnovers(ctx: ui.Context, days: list[date], today: date) -> None:
    """The next 14 days, one line a day against what housekeeping can turn, each opening its stays."""
    last = today + timedelta(days=_TURN_DAYS - 1)
    cap, hours, check_in = rules.turnover_limit()  # the lodge_turnover rule's own numbers, as on Conflicts > Rules
    ui.section(f"Next {_TURN_DAYS} days")
    line = data.where_data_stops(ctx.snap, _VIEW_SOURCES["lodge"], last)
    if line != data.where_data_stops(ctx.snap, _VIEW_SOURCES["lodge"], days[-1]):  # else the page says it already
        _stops_note(line)
    rows = _turn_rows(ctx, today, last)
    if not any(r["out"] or r["in"] for r in rows):
        st.info(f"No lodge rooms check out or in from {today:%a %b} {today.day} to {last:%a %b} {last.day}.")
        return
    _turnover_lines(ctx, rows, "ahead", quiet=True)
    st.caption(f"Housekeeping can turn {ui.plural(cap, 'room')} in the {ui.plural(hours, 'hour')} before the "
               f"{check_in} check-in (rules catalog, still to be confirmed). ⓘ marks a day more rooms check out than "
               "that. Click a day to see its stays.")


# --- Day picker and cards on a phone ---------------------------------------------------------------------------
def _phone_pick(ctx: ui.Context, days: list[date], today: date, clash_days: set[date]) -> date:
    """One day at a time (the week boards' day buttons), a day with a double-booking marked ⚠︎."""
    from types import SimpleNamespace
    lines = {d: SimpleNamespace(level="conflict") for d in clash_days}
    return _phone_day(ctx, days, today, lines)


def _lane_cards(rows: list[tuple[str, str]], empty: str) -> None:
    """Each lane a card: its name, then its bookings that day (buttons that open Details)."""
    if not rows:
        st.markdown(f"<p class='rb-lb-quiet'>{html.escape(empty)}</p>", unsafe_allow_html=True)
        return
    st.markdown("".join(f"<div class='rb-lb-card'><div class='rb-lb-card-name'>{html.escape(ui.keep_together(n))}"
                        f"</div>{cells}</div>" for n, cells in rows), unsafe_allow_html=True)


# --- Lodge: each stay a bar across its nights -------------------------------------------------------------------
def _closures_on(ctx: ui.Context, days: list[date], room: str) -> list[dict]:
    evs = ui.in_range(ctx.snap.events, days[0], days[-1])
    evs = evs[evs["event_type"] == rules.CLOSURE]
    return [e for e in evs.to_dict("records") if room in (e.get("rooms") or [])]


def _span_cols(e: dict, days: list[date], closure: bool = False) -> tuple[int, int] | None:
    """(first, last) index of the week's nights a stay covers (a closure: the days it touches)."""
    on = []
    for i, d in enumerate(days):
        if closure:
            hit = pd.Timestamp(e["start"]) < pd.Timestamp(d) + pd.Timedelta(days=1) and pd.Timestamp(e["end"]) > pd.Timestamp(d)
        else:
            hit = pd.Timestamp(e["start"]) <= _night_ts(d) < pd.Timestamp(e["end"])
        if hit:
            on.append(i)
    return (on[0], on[-1]) if on else None


def lodge_week_html(ctx: ui.Context, days: list[date], today: date) -> tuple[str, int]:
    """(the Lodge tab's board as HTML, how many lodge rooms are open all week). Rooms with a stay or a closure this
    week down, nights across; each stay one bar across its nights in the week (stay_words), on hold striped, two
    stays in one room on one night dashed with "⚠︎ Double-booked", a closure hatched with its reason."""
    from .. import resday
    stays_df = _stays_in(ctx, days)
    rooms = _lodge_room_names(ctx, stays_df)
    stays = stays_df.to_dict("records")
    plan = _plan(ctx)
    clashes = _clashing(ctx, "room_double_booked")
    head = ["<div class='rb-lb-head'>Room</div>"] + [
        f"<div class='rb-lb-head{' rb-lb-today' if d == today else ''}'>{html.escape(_day_head(d, today))}</div>"
        for d in days]
    body: list[str] = []
    row = 2
    shown = 0
    for room in rooms:
        bars = []
        for e in stays:
            if room not in (e.get("rooms") or []):
                continue
            cols = _span_cols(e, days)
            if cols:
                bars.append(("stay", e, cols))
        for e in _closures_on(ctx, days, room):
            cols = _span_cols(e, days, closure=True)
            if cols:
                bars.append(("closure", e, cols))
        if not bars:
            continue
        shown += 1
        bars.sort(key=lambda b: (b[2][0], b[2][1]))
        lanes: list[int] = []  # each sub-row's last column taken
        placed = []
        for b in bars:
            a, z = b[2]
            sub = next((i for i, end in enumerate(lanes) if end < a), None)
            if sub is None:
                lanes.append(z)
                sub = len(lanes) - 1
            else:
                lanes[sub] = z
            placed.append((b, sub))
        k = max(1, len(lanes))
        body.append(f"<div class='rb-lb-name' style='grid-row:{row} / span {k};grid-column:1'>"
                    f"{html.escape(ui.keep_together(_room_label(room)))}</div>"
                    f"<div class='rb-lb-track' style='grid-row:{row} / span {k};grid-column:1 / -1'></div>")
        for (kind, e, (a, z)), sub in placed:
            night = days[a]
            heading = f"{_room_label(room)} · {night:%a %b} {night.day}"
            if kind == "closure":
                words = resday.closed_words(e)
                cell = _cell(words, "other", "rb-lb-closed", tip=f"{_room_label(room)}: {words}", ids=[e["event_id"]],
                             heading=heading, ctx=ctx)
            else:
                others = [o for o in stays if o is not e and room in (o.get("rooms") or [])
                          and any(_on_night([o], room, days[i]) for i in range(a, z + 1))]
                clash = any(frozenset({str(e["event_id"]), str(o["event_id"])}) <= c for o in others for c in clashes)
                words, named, held = resday.stay_bits(e, plan, night)
                nights = sum(1 for i in range(a, z + 1))
                tip = " · ".join(x for x in (words, ui.plural(nights, "night") + " this week",
                                             resday.PLAN_TIP if named else "") if x)
                if clash:
                    cell = _double_said(_cell(DOUBLE_CELL, "lodge", "rb-conflict", words, tip, ids=[e["event_id"]],
                                              heading=heading, ctx=ctx), DOUBLE_CELL)
                else:
                    cell = _quiet_night(ctx, _cell(words, "lodge", "rb-lb-held" if held else "", tip=tip,
                                                   ids=[e["event_id"]], heading=heading, ctx=ctx), e["event_id"])
            body.append(f"<div class='rb-lb-slot' style='grid-row:{row + sub};grid-column:{a + 2} / {z + 3}'>{cell}</div>")
        row += k
    name = f"Lodge rooms, nights of {days[0]:%a %b} {days[0].day} to {days[-1]:%a %b} {days[-1].day}"
    cols = "" if len(days) == 7 else (f" style='grid-template-columns:minmax(5.5rem, 7.5rem) "
                                      f"repeat({len(days)}, minmax(6.5rem, 1fr))'")
    grid = (f"<div class='rb-lb-wrap' role='region' aria-label=\"{html.escape(name)}\" tabindex='0'>"
            f"<div class='rb-lb-grid'{cols}>{''.join(head)}{''.join(body)}</div></div>") if shown else ""
    return grid, len(rooms) - shown


def _rooms_open_line(n: int, when: str = "all week") -> str:
    if not n:
        return ""
    return f"<p class='rb-lb-note'>{html.escape(ui.plural(n, 'room'))} open {when}</p>"


def _lodge_week(ctx: ui.Context, days: list[date], today: date) -> None:
    """The Lodge tab: this week's stays named with their head counts, then each day's turnover line."""
    if ui.is_phone() or ui.use_lists():  # a phone, or text too large for bars: one day at a time, each room a card
        _lodge_week_phone(ctx, days, today)
    else:
        grid, open_n = lodge_week_html(ctx, days, today)
        if grid:
            _lodge_fold(ctx, days, today, grid)
        else:
            st.info("No lodge stays this week.")
        if open_n:
            st.markdown(_rooms_open_line(open_n), unsafe_allow_html=True)
    rows = [r for r in _turn_rows(ctx, days[0], days[-1]) if r["out"]]
    if rows:
        ui.subsection("Turnovers this week")
        _turnover_lines(ctx, rows, "week")
    st.caption("Each stay runs across its nights. A group's name comes from the Big Picture plan when exactly one "
               "group is planned that night; guests are never named. ◐ striped: on hold. ⚠︎ dashed: double-booked.")


LODGE_FOLD = "rb_foldbox_lodge_grid"


def _lodge_fold(ctx: ui.Context, days: list[date], today: date, grid: str) -> None:
    """The Lodge board where its box is too narrow for the whole week (BOARD_FITS_REM['lodge']: a tablet, larger
    text): the nights before today fold under "Earlier this week · Show", as the other boards' days do (board_fold),
    so today is on the first screen. A stay's bar spans its nights, so the folded board is drawn again from today on,
    never cut. Only this week; a week other than this one, or one whose first night is today, shows every night."""
    t = days.index(today) if today in days else 0
    with st.container(key=LODGE_FOLD):
        if not t:
            st.markdown(grid, unsafe_allow_html=True)
            return
        shown = bool(st.session_state.get(EARLY_KEY))
        k = "prog_early_b_lodge_grid"
        st.button(early_label(days, t, shown), key=k, type="tertiary", on_click=_toggle_early,
                  icon=":material/expand_less:" if shown else ":material/expand_more:")
        later = lodge_week_html(ctx, days[t:], today)[0] or (
            f"<p class='rb-lb-note'>No lodge stays from {today:%a %b} {today.day} to {days[-1]:%a %b} "
            f"{days[-1].day}.</p>")
        st.markdown(f"<div class='rb-lb-all'>{grid}</div><div class='rb-lb-later'>{later}</div>",
                    unsafe_allow_html=True)
        scope = f".st-key-{LODGE_FOLD}"
        narrow = "" if shown else (f" {scope} .rb-lb-all {{ display: none; }} {scope} .rb-lb-later "
                                   "{ display: block; }")
        st.html("<style>" + "\n".join([
            f"{scope} {{ container-type: inline-size; }}",
            f".st-key-{k} {{ display: none !important; }}",
            f"{scope} .rb-lb-later {{ display: none; }}",
            f"@container (max-width: {BOARD_FITS_REM['lodge']}rem) {{ .st-key-{k} {{ display: block !important; }}"
            f"{narrow} }}"]) + "</style>")


def _lodge_week_phone(ctx: ui.Context, days: list[date], today: date) -> None:
    stays = _stays_in(ctx, days).to_dict("records")
    rooms = _lodge_room_names(ctx, _stays_in(ctx, days))
    clashes = _clashing(ctx, "room_double_booked")
    clash_days = {d for d in days for room in rooms if len(_on_night(stays, room, d)) > 1}
    d = _phone_pick(ctx, days, today, clash_days)
    plan = _plan(ctx)
    cards = []
    for room in rooms:
        on = _on_night(stays, room, d)
        if on:
            heading = f"{_room_label(room)} · {d:%a %b} {d.day} night"
            cards.append((_room_label(room), _stay_cell(ctx, room, on, d, plan, clashes, heading)))
    cards.sort(key=lambda c: not _DOUBLED.search(c[1]))  # a double-booking first
    _lane_cards(cards, f"No lodge stays on {d:%a %b} {d.day}.")
    st.markdown(_rooms_open_line(len(rooms) - len(cards), "that night"), unsafe_allow_html=True)


# --- Rooms by night: one table for Lodge & operations and Group reservations ------------------------------------
def rooms_by_night(ctx: ui.Context, days: list[date], today: date, *, key: str) -> None:
    """Nights across (the week shown), lodge rooms down: each cell the stay in words (stay_words) or "Open", two
    stays "⚠︎ Double-booked" dashed; rooms with nothing all week fold into one line. At the bottom, rooms reserved
    of all lodge rooms, rooms on the Big Picture plan, and the plan against what's reserved for programs in words
    (ⓘ a check, never ⚠︎). Lodge & operations' and Group reservations' boards both draw it (keep its name)."""
    _lodge_css()
    stays_df = _stays_in(ctx, days)
    rooms = _lodge_room_names(ctx, stays_df)
    if not rooms:
        st.info("No lodge rooms in the snapshot.")
        return
    stays = stays_df.to_dict("records")
    plan = _plan(ctx)
    clashes = _clashing(ctx, "room_double_booked")
    nights = groupsplan.by_night(plan, ctx.snap.events, days[0], days[-1]) if plan is not None else None
    by_night = {r["night"]: r for r in nights.to_dict("records")} if nights is not None else {}
    used = [room for room in rooms if any(_on_night(stays, room, d) for d in days)]
    reserved = [sum(1 for room in rooms if _on_night(stays, room, d)) for d in days]
    if ui.is_phone():
        clash_days = {d for d in days for room in used if len(_on_night(stays, room, d)) > 1}
        d = _phone_pick(ctx, days, today, clash_days)
        cards = []
        for room in used:
            on = _on_night(stays, room, d)
            if on:
                heading = f"{_room_label(room)} · {d:%a %b} {d.day} night"
                cards.append((_room_label(room), _stay_cell(ctx, room, on, d, plan, clashes, heading)))
        cards.sort(key=lambda c: not _DOUBLED.search(c[1]))
        _lane_cards(cards, f"No lodge stays on {d:%a %b} {d.day} night.")
        i = days.index(d)
        st.markdown(_rooms_open_line(len(rooms) - len(cards), "that night")
                    + f"<p class='rb-lb-note'>{html.escape(_night_totals(reserved[i], len(rooms), by_night.get(d), plan))}"
                    "</p>", unsafe_allow_html=True)
        return
    rows = []
    for room in used:
        cells = []
        for d in days:
            on = _on_night(stays, room, d)
            heading = f"{_room_label(room)} · {d:%a %b} {d.day} night"
            cells.append(_stay_cell(ctx, room, on, d, plan, clashes, heading) if on
                         else "<span class='rb-lb-open'>Open</span>")
        rows.append((_room_label(room), cells))
    rows.append(("Reserved", [f"<strong>{n}</strong> <span class='rb-muted'>of {len(rooms)}</span>" for n in reserved],
                 "rb-total"))
    rows.append(("Planned", [str(by_night[d]["planned_rooms"]) if d in by_night else
                             ("0" if plan is not None else "<span class='rb-muted'>—</span>") for d in days], "rb-total"))
    checks = [plan_vs_reserved(by_night.get(d)) for d in days]
    if any(checks):  # a row of nothing says nothing
        rows.append(("Plan vs reserved", [html.escape(c) for c in checks], "rb-total"))
    board_fold(days, today, f"rooms_{key}",
               lambda: _board("Lodge room", [f"{_day_head(d, today)} night" for d in days], rows,
                              name=f"Lodge rooms by night, {days[0]:%a %b} {days[0].day} to {days[-1]:%a %b} "
                                   f"{days[-1].day}", cls="rb-fold rb-lb-full"))
    notes = _rooms_open_line(len(rooms) - len(used))
    if notes:
        st.markdown(notes, unsafe_allow_html=True)
    if plan is None:
        _plan_missing()
    st.caption("Who is in each room each night (at 8 PM); guests are never named. Planned rooms come from the Big "
               "Picture plan and are compared with the rooms reserved for programs that night. " + _imported(ctx, "big_picture"))


def plan_vs_reserved(night: dict | None) -> str:
    """The plan against Program rooms reserved that night (groupsplan.by_night's row): "✓ Matches", "ⓘ 2 more
    planned than reserved", "ⓘ 1 more reserved than planned"; "" when neither has a room."""
    if not night:
        return ""
    planned, got = int(night["planned_rooms"]), int(night["reserved_rooms"])
    if night["status"] == groupsplan.MATCHES:
        return "✓ Matches"
    if planned > got:
        return f"\u24d8 {planned - got} more planned than reserved"
    return f"\u24d8 {got - planned} more reserved than planned"


def _night_totals(reserved: int, rooms: int, night: dict | None, plan) -> str:
    planned = f"Planned {int(night['planned_rooms'])}" if night else ("Planned 0" if plan is not None else "")
    check = plan_vs_reserved(night)
    return " · ".join(x for x in (f"Reserved {reserved} of {rooms}", planned, check) if x)


# --- Vehicles: one row per vehicle, by the name on its side -----------------------------------------------------
_TRIP_PREFIX = re.compile(r"^\s*[A-Z]{1,3}\d+\s*-\s*")
_TRIP_PROGRAM = re.compile(r"^(?P<code>[A-Z]{2,4})\s+(?P<rest>[A-Za-z0-9].*)$")


def _trip_title(ev: dict) -> str:
    """A booking on a vehicle's row, without the vehicle the row already names ("B05- Sample School pickup" reads
    "Sample School pickup"), and a program code leading what is left said in words ("B05- SH Winter Session 1
    transport" reads "Sled Hockey · Winter Session 1 transport"): never a code alone on screen."""
    rest = _TRIP_PREFIX.sub("", str(ev.get("title") or "")).strip()
    named = str(readiness.named_title({**ev, "title": rest})).strip() if rest else ""
    if named and named == rest:
        lead = _TRIP_PROGRAM.match(rest)
        said = readiness.programs_said(lead.group("code")) if lead else ""
        if said:
            named = f"{said} · {lead.group('rest').strip()}"
    return named or str(ev.get("title") or "")


def vehicle_rows(ctx: ui.Context, evs: pd.DataFrame) -> list[tuple[str, str, list[dict]]]:
    """[(row id, the vehicle's name, its bookings)]: one row per vehicle, the tokens on bookings ("B05") and the
    resources' names ("Bus 05") joined through rules.resource_lookup; a token with no resource is named by
    words.vehicle ("Van 03"). Every vehicle in the resources has a row; by name, as a person reads it."""
    from .. import resday
    res = ctx.snap.resources
    vehicles = res[res["resource_type"] == "vehicle"] if not res.empty else res
    lookup = rules.resource_lookup(res, ("vehicle",)) if not res.empty else {}
    names = dict(zip(vehicles["resource_id"], vehicles["name"])) if not vehicles.empty else {}
    rows: dict[str, list[dict]] = {rid: [] for rid in names}
    for e in evs.to_dict("records"):
        for token in e.get("vehicles") or []:
            rid = lookup.get(token, token)
            got = rows.setdefault(rid, [])
            if e not in got:
                got.append(e)

    def name_of(rid: str) -> str:
        return str(names.get(rid) or resday.lane_name(rid, rid, "vehicle", res))

    out = [(rid, name_of(rid), sorted(b, key=lambda e: e["start"])) for rid, b in rows.items()]
    return sorted(out, key=lambda r: resday._name_key(r[1]))


def moved_of(a: dict, b: dict) -> dict:
    """Of two clashing bookings, the one the booking order moves: the one rules.recommend_resolution doesn't keep
    (on a tie it keeps the first, so the second moves, as its "move or decline" line says)."""
    return b if rules._keep_order(a) <= rules._keep_order(b) else a


def vehicle_clashes(ctx: ui.Context, evs: pd.DataFrame, days: list[date]) -> list[dict]:
    """The week's open vehicle double-bookings: each {"hit", "vehicle", "day", "span", "a", "b", "move", "start"},
    `move` the booking the booking order moves (the one rules.recommend_resolution doesn't keep)."""
    from .. import resday
    by_id = {e["event_id"]: e for e in evs.to_dict("records")}
    out = []
    for h in _open_hits(ctx, "vehicle_double_booked"):
        pair = [by_id.get(i) or ctx.by_id.get(i) for i in h["event_ids"]]
        pair = [dict(p) for p in pair if p is not None]
        if len(pair) < 2:
            continue
        a, b = pair[0], pair[1]
        lo, hi = max(pd.Timestamp(a["start"]), pd.Timestamp(b["start"])), min(pd.Timestamp(a["end"]), pd.Timestamp(b["end"]))
        if hi <= lo or not (days[0] <= lo.date() <= days[-1]):
            continue
        move = moved_of(a, b)
        out.append({"hit": h, "vehicle": resday.lane_name(str(h.get("subject") or ""), str(h.get("subject") or ""),
                                                          "vehicle", ctx.snap.resources),
                    "day": lo.date(), "span": resday.span(lo, hi), "a": a, "b": b, "move": move, "start": lo})
    return sorted(out, key=lambda c: c["start"])


def _may_move(ctx: ui.Context) -> bool:
    """Roles that may put another vehicle on a booking: those that assign, and Lodge & operations once it has the
    'places' right (ctx.can is False for a right that doesn't exist)."""
    return (ctx.can("assignments") or ctx.can("places")) and getattr(ctx, "store", None) is not None


def _find_vehicle(event_id: str, replaces: str, why: str, hit: str) -> None:
    """Find another vehicle (a callback): Fill this booking on the vehicle in the double-booking."""
    from . import assign, fill
    opener = getattr(fill, "open_fill", None)
    if callable(opener):
        opener(event_id, "vehicle", replaces, why, page=PAGE, hit=hit)
    else:
        assign._open_assign(event_id, "vehicle", replaces, why, page=PAGE, hit=hit)


def clash_words(c: dict) -> str:
    """'Bus 05, Thu Dec 24, 1:30–2:00 PM: Ski transport and Comp team trip'."""
    d = c["day"]
    return f"{c['vehicle']}, {d:%a %b} {d.day}, {c['span']}: {_trip_title(c['a'])} and {_trip_title(c['b'])}"


def _clash_list(ctx: ui.Context, clashes: list[dict], key: str, phone: bool) -> None:
    """'⚠︎ Double-booked this week (2)', then a line per double-booking (opening both bookings) and, for a role that
    may, "Find another vehicle for ..." on the booking that moves."""
    from .. import fixes
    if not clashes:
        return
    ui.subsection(f"{DOUBLE} this week ({len(clashes)})")
    may = _may_move(ctx)
    today = ui.today(ctx)
    with st.container(key=f"rb_lb_lines_veh_{key}", gap="small"):
        for i, c in enumerate(clashes):
            words = clash_words(c)
            k = f"lb_veh_{key}_{i}"
            ids = [c["a"]["event_id"], c["b"]["event_id"]]
            st.button(ui._md(ui.keep_together(words)), key=k, type="tertiary", on_click=ui.open_details,
                      args=(ids, PAGE, f"{c['vehicle']} · {c['day']:%a %b} {c['day'].day}"))
            ui.name_button(k, words)
            move = c["move"]
            if may and pd.Timestamp(move["end"]).date() >= today:
                h = c["hit"]
                repl = fixes.replaces_of(h, move, "vehicle", ctx.snap.staff, ctx.snap.resources)
                why = fixes.why_of(h, "vehicle", repl or c["vehicle"])
                label = f"Find another vehicle for {_trip_title(move)}"
                st.button(ui._md(label), key=f"{k}_find", icon=":material/airport_shuttle:",
                          width="stretch" if phone else "content", on_click=_find_vehicle,
                          args=(move["event_id"], repl, why, str(h.get("key") or "")))
                ui.name_button(f"{k}_find", label)


def _trip_time(e: dict, d: date) -> str:
    """'8:00–10:45 AM' (resday.span: one AM or PM when both are), 'all day' for a trip of a day or more."""
    from .. import resday
    if e["all_day"] or pd.Timestamp(e["start"]).date() != pd.Timestamp(e["end"]).date():
        return "all day"
    return resday.span(e["start"], e["end"])


def _vehicle_cell(ctx: ui.Context, e: dict, d: date, marked: dict[str, str]) -> str:
    """A booking on a vehicle's row; its words wrap between words (counts=False: in a narrow day column "Session 1
    transport" may not stay on one line)."""
    small = _trip_time(e, d) + ("" if e["status"] == "confirmed" else f" · {ui.status_text(e['status'])}")
    small = small.replace("–", "–" + ui.ZWSP)  # a range may wrap after its dash, each time whole
    heading = f"{_trip_title(e)} · {d:%a %b} {d.day}"
    span = marked.get(e["event_id"])
    tip = f"{_trip_title(e)} · {rules.fmt_range(e['start'], e['end'])}" if small != "all day" else _trip_title(e)
    if span:
        # The trip's own time first, then the double-booking with its overlap; the mark never on a line of its own.
        said = f"{DOUBLE.replace(' ', ui.NBSP, 1)} {span.replace('–', '–' + ui.ZWSP)}"
        cell = _cell(_trip_title(e), e["cal"], "rb-conflict", f"{small} · {said}", tip, ids=[e["event_id"]],
                     heading=heading, ctx=ctx, counts=False)
        return _double_said(cell, said)
    return _cell(_trip_title(e), e["cal"], "" if e["status"] == "confirmed" else "rb-open", small, tip,
                 ids=[e["event_id"]], heading=heading, ctx=ctx, counts=False)


def vehicles_board(ctx: ui.Context, days: list[date], today: date, *, key: str) -> None:
    """One row per vehicle by the name on its side, days across; each booking in its program's color, opening
    Details; the two bookings of a double-booking dashed with "⚠︎ Double-booked 1:30–2:00 PM", and under the board
    "⚠︎ Double-booked this week (N)" with Find another vehicle. On a phone (or with text too large for the table)
    the double-bookings come first, then one day at a time, each vehicle a card. Lodge's Vehicles tab and the Vehicles program both draw it."""
    _lodge_css()
    evs = rules.active(ui.in_range(ctx.snap.events, days[0], days[-1]))
    evs = evs[evs["vehicles"].apply(len) > 0]
    rows = vehicle_rows(ctx, evs)
    if not rows:
        st.info("No vehicles in the snapshot.")
        return
    clashes = vehicle_clashes(ctx, evs, days)
    marked: dict[str, str] = {}
    for c in clashes:
        for e in (c["a"], c["b"]):
            marked.setdefault(e["event_id"], c["span"])
    phone = ui.is_phone() or ui.use_lists()  # a phone, or text too large for a seven-day table: one day at a time
    if phone:
        _clash_list(ctx, clashes, key, phone)
        d = _phone_pick(ctx, days, today, {c["day"] for c in clashes})
        cards = []
        for _, name, booked in rows:
            on = [e for e in booked if _overlaps_day(e, d)]
            if on:
                cards.append((name, "".join(_vehicle_cell(ctx, e, d, marked) for e in on)))
        cards.sort(key=lambda c: not _DOUBLED.search(c[1]))
        _lane_cards(cards, f"No vehicle is booked on {d:%a %b} {d.day}.")
        return
    board = []
    for _, name, booked in rows:
        board.append((name, ["".join(_vehicle_cell(ctx, e, d, marked) for e in booked if _overlaps_day(e, d))
                             for d in days]))
    board_fold(days, today, f"veh_{key}",
               lambda: _board("Vehicle", [_day_head(d, today) for d in days], board, cls="rb-fold rb-lb-full"))
    _clash_list(ctx, clashes, key, phone)
    st.caption("Each booking takes the color of the program using the vehicle.")


def view_lodge(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    """Lodge & operations' board: Lodge (this week's stays, named, and each day's turnovers), Rooms by night,
    Turnovers (the next 14 days) and Vehicles. Only the open tab is worked out."""
    _lodge_css()
    tabs = dict(zip(LODGE_TABS, _tabs("lodge", LODGE_TABS)))
    with tabs["Lodge"]:
        if tabs["Lodge"].open:
            _lodge_week(ctx, days, today)
    with tabs["Rooms by night"]:
        if tabs["Rooms by night"].open:
            rooms_by_night(ctx, days, today, key="lodge")
    with tabs["Turnovers"]:
        if tabs["Turnovers"].open:
            _lodge_turnovers(ctx, days, today)
    with tabs["Vehicles"]:
        if tabs["Vehicles"].open:
            vehicles_board(ctx, days, today, key="lodge")


# ---------------------------------------------------------------------------
# Groups & Military: the week, and the Big Picture plan against what's reserved
# ---------------------------------------------------------------------------


def _span(first: date, last: date) -> str:
    if first == last:
        return f"{first:%a %b} {first.day}"
    if first.month == last.month:
        return f"{first:%b} {first.day} – {last.day}"
    return f"{first:%b} {first.day} – {last:%b} {last.day}"


def view_groups(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    """Group reservations' Groups & Military board is Groups & holds (views/groups_board.py: Holds, Groups this
    week, Rooms by night; its tabs go through _tabs). Imported here: it imports this module."""
    from . import groups_board
    groups_board.view(ctx, cal, days, today)


# ---------------------------------------------------------------------------
# Interns: who is where each day, and hours against each intern's limit
# ---------------------------------------------------------------------------
_DUTY = re.compile(r"\b(administrivia|meeting|huddle|training|orientation|check-?in)\b", re.I)


def _intern_ids(ctx: ui.Context, evs: pd.DataFrame) -> list[str]:
    on_cal = {s for ids in evs[evs["cals"].apply(lambda cs: "interns" in cs).astype(bool)]["staff"] for s in ids}
    roles = dict(zip(ctx.snap.staff["staff_id"], ctx.snap.staff["role"]))
    named = {sid for sid, r in roles.items() if r == "intern"}
    return sorted((on_cal | named) & set(roles), key=ctx.staff_name)


# Over the weekly limit: a navy clock with "42 h of 40" (the design language's over-hours mark: never orange, never
# a conflict's ⚠︎); the cell around it stays neutral.
OVER_CSS = """<style>
.rb-over { display:inline-flex; align-items:center; gap:.2rem; color:var(--rb-heading); white-space:nowrap; }
.rb-over strong { color:var(--rb-heading); }
.rb-over .rb-ms { font-size:1.15em; }
</style>"""


def hours_total(worked: float, limit) -> str:
    """An intern's week in the Hours column: "17.75 h of 29", or over the limit a navy clock with "42 h of 40", read
    out "Over the limit: 42 hours of 40" (never "⚠︎ 42 h")."""
    has = limit is not None and pd.notna(limit)
    if has and worked > limit:
        said = f"Over the limit: {worked:g} hours of {limit:g}"
        return (f"<span class='rb-over' role='img' aria-label=\"{said}\" title=\"{said}\">{icons.icon('time')}"
                f"<strong>{worked:g} h</strong>{NBSP}of{NBSP}{limit:g}</span>")
    return f"<strong>{worked:g} h</strong>" + (f" <span class='rb-muted'>of {limit:g}</span>" if has else "")


EMPTY_OPEN = "prog_empty_open"  # the boards whose rows with nothing that week are shown ("· Show"), for the session


def empty_label(n: int, one: str, many: str, shown: bool) -> str:
    """"6 more interns with nothing this week · Show" ("· Hide" once shown)."""
    return f"{n} more {one if n == 1 else many} with nothing this week · {'Hide' if shown else 'Show'}"


def _toggle_empty(key: str) -> None:
    open_ = set(st.session_state.get(EMPTY_OPEN) or ())
    open_ ^= {key}
    st.session_state[EMPTY_OPEN] = sorted(open_)


def empty_shown(key: str) -> bool:
    return key in set(st.session_state.get(EMPTY_OPEN) or ())


def fold_empty(rows: list[tuple], empty: list[tuple], key: str) -> list[tuple]:
    """A board's rows, its rows with nothing that week after them only once shown (empty_shown): as Lodge's rooms
    with nothing all week fold, the board keeps to who or what has something. Every row is shown when none has."""
    if not rows:
        return empty
    return rows + (empty if empty_shown(key) else [])


def _empty_toggle(empty: list[tuple], key: str, one: str, many: str) -> None:
    """Under the board: one quiet line that shows (or hides) its rows with nothing that week."""
    if not empty:
        return
    shown = empty_shown(key)
    st.button(empty_label(len(empty), one, many, shown), key=f"prog_empty_{key}", type="tertiary",
              on_click=_toggle_empty, args=(key,), icon=":material/expand_less:" if shown else ":material/expand_more:")


def view_interns(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    tab_board, tab_week = _tabs("interns", ["Board", "Week"])
    with tab_week:
        view_week(ctx, cal, days, today)
    with tab_board:
        week = ui.in_range(ctx.snap.events, days[0], days[-1])
        banners = week[(week["event_type"] == "banner") & week["cals"].apply(lambda cs: "interns" in cs).astype(bool)]
        if not banners.empty:
            ui.banner_line(banners, max(days[0], min(banners["start"]).date()), PAGE)
        evs = _own_time_off_only(ctx, rules.active(week))  # a staff member or volunteer: their own time off only
        evs = evs[evs["event_type"] != "banner"]
        interns = _intern_ids(ctx, evs)
        if not interns:
            st.info("No interns scheduled this week.")
            return
        summary = rules.staff_week_summary(evs, ctx.snap.staff[ctx.snap.staff["staff_id"].isin(interns)],
                                           weeks=[days[0]])
        hours = {r["staff_id"]: r for r in summary.to_dict("records")}
        plans = _plans(ctx)  # only the roles that plan see each intern's weekly hours
        recs = evs.to_dict("records")
        rows, idle, duties = [], [], 0
        for sid in interns:
            cells = []
            for d in days:
                hits = sorted((e for e in recs if sid in e["staff"] and _overlaps_day(e, d)), key=lambda e: e["start"])
                out = []
                for e in hits:
                    if e["event_type"] == "time off":
                        out.append(_cell("Time off", "staff", "rb-open", ids=[e["event_id"]], ctx=ctx))
                        continue
                    duty = bool(_DUTY.search(str(e["title"])))
                    duties += duty
                    when = "all day" if e["all_day"] else rules.fmt_range(e["start"], e["end"])
                    # The booking in words ("Archery · Open Group"), never a code alone (ui.title_words).
                    out.append(_cell(ui.title_words(e, ctx), e["cal"], "rb-open" if duty else "",
                                     f"duty · {when}" if duty else when, ids=[e["event_id"]], ctx=ctx))
                cells.append("".join(out))
            into = rows if any(cells) else idle  # nothing all week: folded under the board (fold_empty)
            if not plans:  # a staff member or volunteer: no one's hours (privacy.py)
                into.append((ctx.staff_name(sid), cells))
                continue
            h = hours.get(sid, {})
            into.append((ctx.staff_name(sid), [*cells, hours_total(h.get("hours", 0), h.get("limit"))]))
        shown = fold_empty(rows, idle, "interns")
        shut = closed_heads(ctx, days)
        st.html(OVER_CSS + CLOSED_CSS)
        board_fold(days, today, "interns", lambda: _board("Intern", [_day_head(d, today) for d in days], shown,
                                                           totals="Hours" if plans else "", cls="rb-fold",
                                                           closed=[shut.get(d, "") for d in days]))
        if rows:
            _empty_toggle(idle, "interns", "intern", "interns")
        st.caption("Every shift, program and duty each intern is on this week, from any calendar; click one to "
                   "open it. Duties (administrivia, meetings, trainings) have a dotted edge and say \"duty\"."
                   + (" Hours count toward each intern's weekly limit (a navy clock marks one over it); days off and "
                      "limits are checked on Conflicts." if plans else ""))


def view_vehicles(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    """Vehicles x days: one row per vehicle by name, a double-booking dashed with its fix under the board."""
    vehicles_board(ctx, days, today, key="vehicles")


def _vehicle_time(ev, d: date) -> str:
    if ev["all_day"] or ev["start"].date() != ev["end"].date():
        return "all day"
    return rules.fmt_range(ev["start"], ev["end"])


def _volunteers_on(ev: dict, vols: set[str]) -> set[str]:
    """The volunteers on a booking (ids, never shown): listed on it, or a spot picked up in Roundup."""
    return {s for s in ev["staff"] if s in vols} | set(planning.volunteers_added(ev))


def volunteer_count(have: int, need: int) -> tuple[str, str]:
    """A cell of the Volunteers board: the count alone, on one line ("2", or "1 of 3" while it asks for more), and
    the same in full for a hover and a screen reader ("1 of 3 volunteers", readiness.volunteers_text). The board,
    its Volunteers row and its caption say what is counted, so each day keeps the narrow column a number needs and
    the whole week stays in view."""
    count = f"{have}{NBSP}of{NBSP}{have + need}" if need else str(have)
    return count, readiness.volunteers_text(have, need).replace(" ", NBSP, 2 if need else 0)


def _volunteer_cell(ev: dict, vols: set[str], ctx: ui.Context) -> str:
    count, full = volunteer_count(len(_volunteers_on(ev, vols)), readiness.volunteers_needed(ev))
    when = " / ".join(_halves(ev)) if ev["source"] == "ski_schedule" else rules.fmt_range(ev["start"], ev["end"])
    return _cell(count, ev["cal"], small=when, tip=full, ids=[ev["event_id"]], ctx=ctx)


def _handson_loaded(ctx: ui.Context) -> bool:
    return any(s.key == "handson" and s.as_of for s in data.source_times(ctx.snap))


def view_volunteers(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    """Bookings with volunteers x days, in counts: a week's board isn't a Day or Agenda view, so it names nobody.
    One row per booking (one that comes back under the same name keeps its row), and each day's total."""
    vols = _volunteer_ids(ctx)
    evs = rules.active(ui.in_range(ctx.snap.events, days[0], days[-1]))
    recs = [e for e in evs.sort_values("start").to_dict("records") if _volunteers_on(e, vols)]
    if not recs:
        load = (" HandsOn Connect shifts show once the volunteer team's export is loaded."
                if _plans(ctx) and not _handson_loaded(ctx) else "")
        st.info("No volunteer shifts this week." + load)
        return
    rows = []
    for title in dict.fromkeys(e["title"] for e in recs):
        cells = []
        for d in days:
            hits = [e for e in recs if e["title"] == title and _overlaps_day(e, d)]
            cells.append("".join(_volunteer_cell(e, vols, ctx) for e in hits))
        # The booking in words ("Archery · Open Group"), never a code alone (ui.title_words).
        rows.append((ui.title_words(next(e for e in recs if e["title"] == title), ctx), cells))
    per_day = [len({s for e in recs if _overlaps_day(e, d) for s in _volunteers_on(e, vols)}) for d in days]
    rows.append(("Volunteers", [f"<strong>{n}</strong>" for n in per_day], "rb-total"))
    week = len({s for e in recs for s in _volunteers_on(e, vols)})
    st.markdown(f"<div class='rb-stats'>{_pill(week, 'volunteers this week', one='volunteer this week')}</div>",
                unsafe_allow_html=True)
    shut = closed_heads(ctx, days)
    st.html(CLOSED_CSS)
    _board("Booking", [_day_head(d, today) for d in days], rows, closed=[shut.get(d, "") for d in days])
    st.caption("Volunteers are counted here, never named. Click a booking to open it.")


# ---------------------------------------------------------------------------
# Everything else: the week, day by day
# ---------------------------------------------------------------------------
def _plain(text: str) -> str:
    """Event text safe inside a button label (which reads Markdown)."""
    return str(text).replace("*", "").replace("_", " ").replace("[", "(").replace("]", ")").replace("$", "")


def _card_label(ev: dict, ctx: ui.Context, *, vehicles: dict[str, str] | None = None,
                checks: dict[str, str] | None = None) -> str:
    """A week card's words, status first, as the Calendar's cards say it: "✕ No instructor · **10:30 AM** Pickleball ·
    Winter Session 1 · 6 of 8 signed up", "! Needs 1 more staff · **9:00 AM** Archery · Morning Group · Sawyer T.";
    one status a card, and a conflict beside it ("⚠︎ Conflict", or "⚠︎ Conflict: Bus 05 is double-booked" for a
    vehicle it rides in), never "Ready" and "Conflict" together. The booking in words (readiness.named_title); who
    teaches by first name and initial; volunteers counted, never named; sign-ups said as sign-ups. `vehicles`: the
    vehicle a booking's double-booking is about, by event id (_vehicle_hits); `checks`: a check's words by event id
    ("ⓘ Times differ", Equestrian's Week). A bare context (no statuses, some tests') gives the time and title only."""
    # The time holds together ("10:30 AM", "All day"): a narrow day wraps the label between words only.
    when = "All day" if ev["all_day"] else rules.fmt_time(ev["start"])
    head = f"**{when.replace(' ', NBSP)}**"
    if ev["status"] != "confirmed":
        head = f"{ui.status_text(ev['status'])} · {head}"
    if not callable(getattr(ctx, "status", None)):
        return f"{head} {_plain(ev['title'])}"
    st_ = ctx.status(ev)
    bits = readiness.card_bits(ev, ui.who(ev, ctx), st_, vol_names=False, roster=getattr(ctx, "roster", None),
                               named=True)
    title, rest = bits[0], bits[1:]
    if st_.applies and rest:
        rest = rest[1:]  # the status: said first, below
    rest = [_signed_up(b) for b in rest]
    eid = ev.get("event_id")
    veh = (vehicles or {}).get(eid, "")
    conflict = bool(veh) or eid in (getattr(ctx, "conflict_ids", None) or set())
    lead = []
    if st_.applies and not (conflict and st_.key == readiness.READY):
        lead.append(st_.chip)
    if conflict:  # first on the card, beside its status (cp3a #1), its mark held to its word
        lead.append(f"\u26a0\ufe0e{NBSP}Conflict: {veh} is double-booked" if veh else f"\u26a0\ufe0e{NBSP}Conflict")
    gap = "" if st_.rule_id == "need_staff" else _staff_gap(ev, ctx)
    tail = [gap] if gap else []
    if (checks or {}).get(eid):
        tail.append(checks[eid])
    if ui.changes(ctx, ev):
        tail.append(ui.CHANGED_LABEL)
    return " · ".join([*(_plain(x) for x in lead), f"{head} {_plain(title)}", *(_plain(x) for x in [*rest, *tail])])


_BARE_SIGNUPS = re.compile(r"(\d+ of \d+)( \+\d+ waitlist)?")


def _signed_up(bit: str) -> str:
    """A booking's sign-ups say what they count: "6 of 8" -> "6 of 8 signed up" ("+2 waitlist" kept after it)."""
    found = _BARE_SIGNUPS.fullmatch(bit)
    return f"{found.group(1)} signed up{found.group(2) or ''}" if found else bit


def _staff_gap(ev: dict, ctx) -> str:
    """"! Needs 1 more staff" when Salesforce expects more staff than a booking has: its own numbers, or, on a row
    that shows a Salesforce twin, the twin's, counting who teaches on the row (twins.staff_short). Orange means it
    needs people (⚠︎ is only a conflict)."""
    if pd.notna(ev["staff_expected"]) and pd.notna(ev["staff_assigned"]) and ev["staff_assigned"] < ev["staff_expected"]:
        return _more_staff(int(ev["staff_expected"]) - int(ev["staff_assigned"]))
    hidden = (getattr(ctx, "twin_pairs", None) or {}).get(ev.get("event_id"), ())
    if not hidden:
        return ""
    by_id = getattr(ctx, "by_id", None) or {}
    teaching = len(twins.teachers(ev, getattr(ctx, "volunteer_ids", None) or frozenset()))
    for twin in (by_id[h] for h in hidden if h in by_id):
        short = twins.staff_short(twin, teaching)
        if short:
            return _more_staff(int(short))
    return ""


def _more_staff(n: int) -> str:
    return f"! Needs {n} more staff"


def _vehicle_hits(ctx: ui.Context, records: list[dict]) -> dict[str, str]:
    """event id -> the vehicle ("Bus 05") an open double-booking is about, for each booking on the board that is in
    the hit or rides on a vehicle trip that is (rules.same_trip): the program's own card says it."""
    v = ui.active_violations(ctx)
    if v is None or v.empty:
        return {}
    v = v[v["rule_id"] == "vehicle_double_booked"]
    out: dict[str, str] = {}
    by_id = ctx.by_id
    for subject, ids in zip(v["subject"], v["event_ids"]):
        trips = [by_id[i] for i in ids if i in by_id and by_id[i].get("event_type") == "vehicle"]
        for e in records:
            if e["event_id"] in ids or any(rules.same_trip(t, e) for t in trips):
                out.setdefault(e["event_id"], str(subject))
    return out


def _flag(status: str) -> str:
    return "x" if status == "cancelled" else ("p" if status in C.PENDING_STATUSES else "c")


NBSP = "\u00a0"
# The week, day by day. Each day keeps at least 7.5rem (a card's words never break inside a word): seven across
# when they fit (1366 px beside the menu), else four then three, two a row, or one under another on a narrow phone.
# Things running this week are tiles of one height a row. Scoped to the board (st-key-rb_week), and !important where
# Streamlit's own column sizes or the app's button labels would win.
WEEK_7_REM, WEEK_4_REM, WEEK_2_REM = 55.5, 37.5, 18.5  # the widths (in rem, so text-sized) under which fewer fit
WEEK_CSS = f"""<style>
.st-key-rb_week_days {{ container-type: inline-size; }}
.st-key-rb_week_days [data-testid="stHorizontalBlock"] {{ display: grid !important;
  grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 1rem .5rem !important; }}
.st-key-rb_week_days [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ width: auto !important;
  min-width: 0 !important; max-width: none !important; flex: none !important; }}
@container (max-width: {WEEK_7_REM}rem) {{ .st-key-rb_week_days [data-testid="stHorizontalBlock"] {{
  grid-template-columns: repeat(4, minmax(0, 1fr)); }} }}
@container (max-width: {WEEK_4_REM}rem) {{ .st-key-rb_week_days [data-testid="stHorizontalBlock"] {{
  grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
@container (max-width: {WEEK_2_REM}rem) {{ .st-key-rb_week_days [data-testid="stHorizontalBlock"] {{
  grid-template-columns: minmax(0, 1fr); }} }}
.st-key-rb_week .rb-dayhead {{ flex-wrap: wrap; row-gap: 0; }}
.st-key-rb_week .rb-dayhead .rb-muted, .st-key-rb_week .rb-empty {{ white-space: nowrap; }}
.st-key-rb_week [class*="st-key-evb-"] [data-testid="stButton"] button p,
.st-key-rb_week [class*="st-key-evb-"] button [data-testid="stMarkdownContainer"] p {{
  overflow-wrap: normal !important; word-break: normal !important; hyphens: manual !important; }}
.st-key-rb_week_span {{ display: grid !important; gap: .5rem !important; align-items: stretch;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 14rem), 1fr)); }}
.st-key-rb_week_span > div {{ width: auto !important; min-width: 0 !important; margin: 0 !important; height: 100%; }}
.st-key-rb_week_span [data-testid="stButton"], .st-key-rb_week_span [data-testid="stButton"] > div,
.st-key-rb_week_span [data-testid="stButton"] button {{ height: 100%; }}
.st-key-rb_week .rb-wkhead {{ padding: .15rem .3rem .25rem; border-radius: 6px; border: 2px solid transparent; }}
.st-key-rb_week .rb-wkhead.rb-wk-today {{ border-color: var(--rb-heading); }}
.st-key-rb_week .rb-wkhead .rb-dayhead {{ border-bottom: none; }}
.st-key-rb_week .rb-wk-today .rb-dayhead {{ color: var(--rb-heading); }}
.st-key-rb_week .rb-dayline {{ font-size: .78rem; line-height: 1.35; color: var(--rb-muted); white-space: normal;
  overflow-wrap: normal; word-break: normal; }}
.st-key-prog_chips_row p.rb-chips-head, .st-key-prog_need_strip p.rb-chips-head {{ margin: 0; font-weight: 700;
  color: var(--rb-heading); white-space: nowrap; }}
.st-key-prog_need_strip button p {{ white-space: normal !important; overflow-wrap: normal; word-break: normal;
  text-align: left; }}
[class*="st-key-prog_early_"] button {{ min-height: 0 !important; }}
</style>"""


def view_week(ctx: ui.Context, cal: str, days: list[date], today: date, sources: tuple[str, ...] = (), *,
              checks: dict[str, str] | None = None) -> None:
    st.html(WEEK_CSS + CLOSED_CSS)
    with st.container(key="rb_week"):
        _week_board(ctx, cal, days, today, sources, checks=checks)


# ---------------------------------------------------------------------------
# Today on the first screen: the days before today's row fold away
# ---------------------------------------------------------------------------
EARLY_KEY = "prog_early"  # this session's "Earlier this week · Show" (one choice for every board)


def _toggle_early() -> None:
    st.session_state[EARLY_KEY] = not st.session_state.get(EARLY_KEY, False)


def _days_said(first: date, last: date) -> str:
    return f"{first:%a}" if first == last else f"{first:%a}\u2013{last:%a}"


def early_label(days: list[date], upto: int, shown: bool) -> str:
    """"Earlier this week (Mon–Thu) · Show" (or "· Hide" once shown): the days before today's row."""
    return f"Earlier this week ({_days_said(days[0], days[upto - 1])}) · {'Hide' if shown else 'Show'}"


def fold_rows(days: list[date], today: date) -> dict[int, int]:
    """Days to a row (4, 2 or 1, as WEEK_CSS lays a week out when seven don't fit) -> how many days come before
    the row that holds today. Only this week folds (a week other than this one shows every day); a layout whose
    first row holds today folds nothing, so it isn't listed."""
    if today not in days:
        return {}
    t = days.index(today)
    return {n: (t // n) * n for n in (4, 2, 1) if (t // n) * n}


def _fold_week(days: list[date], today: date) -> None:
    """The week's grid when seven days don't fit one row: the rows start with the row that holds today, and the
    days before it fold under one quiet toggle, remembered for the session. Which row holds today depends on the
    room the grid has (WEEK_CSS's container queries), so each layout has its own toggle and rule, and only the one
    for the room there is shows. Days keep their order inside each row."""
    rows = fold_rows(days, today)
    if not rows:
        return
    shown = bool(st.session_state.get(EARLY_KEY))
    ranges = {4: f"({WEEK_4_REM}rem < width <= {WEEK_7_REM}rem)", 2: f"({WEEK_2_REM}rem < width <= {WEEK_4_REM}rem)",
              1: f"(width <= {WEEK_2_REM}rem)"}
    css = []
    for n, upto in rows.items():
        st.button(early_label(days, upto, shown), key=f"prog_early_{n}", type="tertiary", on_click=_toggle_early,
                  icon=":material/expand_less:" if shown else ":material/expand_more:")
        css.append(f".st-key-prog_early_{n} {{ display: none !important; }}")
        hide = ("" if shown else f" .st-key-rb_week_days [data-testid=\"stHorizontalBlock\"] > "
                f"[data-testid=\"stColumn\"]:nth-child(-n+{upto}) {{ display: none !important; }}")
        css.append(f"@container {ranges[n]} {{ .st-key-prog_early_{n} {{ display: block !important; }}{hide} }}")
    st.html("<style>" + "\n".join(css) + "</style>")


# How wide (in rem, so text-sized) each board of seven day columns must be to show its whole week without scrolling
# sideways; narrower, the days before today fold (board_fold).
BOARD_FITS_REM = {"interns": 72, "lodge": 56, "ski": 56, "horses": 56}


def board_fold(days: list[date], today: date, key: str, draw=None) -> None:
    """A program board of seven day columns (Lodge, Interns, the ski Week), drawn by `draw` in a box of its own: where
    the box is too narrow for the whole week (BOARD_FITS_REM; a phone, where each row is a card of its days, or larger
    text), the days before today fold under the same toggle as the week's, so today is on the first screen. Today's
    column is marked in navy at any width. Only this week; a week other than this one shows every day."""
    box = f"rb_foldbox_{key}"
    with st.container(key=box):
        if today in days:
            _board_fold_parts(days, today, key, box)
        if draw is not None:
            draw()


def _board_fold_parts(days: list[date], today: date, key: str, box: str) -> None:
    t = days.index(today)
    scope = f".st-key-{box}"
    css = [f"{scope} {{ container-type: inline-size; }}",
           f"{scope} .rb-board thead th:nth-child({t + 2}) {{ color: var(--rb-heading) !important; "
           f"box-shadow: inset 0 -3px 0 var(--rb-heading); }}",
           f"{scope} .rb-board tbody tr > td:nth-child({t + 2})::before {{ color: var(--rb-heading) !important; }}"]
    if t:
        shown = bool(st.session_state.get(EARLY_KEY))
        k = f"prog_early_b_{key}"
        st.button(early_label(days, t, shown), key=k, type="tertiary", on_click=_toggle_early,
                  icon=":material/expand_less:" if shown else ":material/expand_more:")
        css.append(f".st-key-{k} {{ display: none !important; }}")
        hide = ("" if shown else f" {scope} .rb-board thead th:nth-child(-n+{t + 1}):not(:first-child), "
                f"{scope} .rb-board tbody tr:not(.rb-section) > td:nth-child(-n+{t + 1}) {{ display: none !important; }}"
                f" {scope} .rb-board {{ --rb-days: {len(days) - t}; }}")  # the days left, for LODGE_CSS's least width
        css.append(f"@container (max-width: {BOARD_FITS_REM.get(key, 56)}rem) {{ .st-key-{k} {{ display: block "
                   f"!important; }}{hide} }}")
    st.html("<style>" + "\n".join(css) + "</style>")


# ---------------------------------------------------------------------------
# The chips, the strip, the days
# ---------------------------------------------------------------------------
CHIPS_KEY, SHOW_KEY = "prog_chips", "prog_show"


def _picked_chips() -> None:
    st.session_state[SHOW_KEY] = list(st.session_state.get(f"{CHIPS_KEY}_pick") or [])


def _show_all_chips() -> None:
    st.session_state[SHOW_KEY] = []


def filters_label(picked: int) -> str:
    """A phone's one button for the week's chips, as Home's: "Filters", or "Filters (2 on)" with chips picked."""
    return f"Filters ({picked} on)" if picked else "Filters"


def _week_chips(ctx: ui.Context, records: list[dict], cal: str, days: list[date], today: date, *,
                folded: bool = False) -> set[str]:
    """The chips row under the toolbar: "This week:" then a chip per count above 0 (calendar_view.chip_counts' counts,
    in Home's chips' words, order and look: chips.label, chips.ORDER, chips.css), and "Show all" once some are
    picked. Picking chips keeps only their cards on the board (session key prog_show); a zero is quiet and can't be
    picked. Returns the calendar_view chip keys picked (calendar_view.only filters by them). `folded` (a phone): the
    row goes inside one "Filters (N on)" pop-over (filters_label), as Home's chips do, so the day's first card is on
    the first screen."""
    from . import chips
    n = _chip_numbers(records, ctx)
    kinds = [k for k in chips.ORDER if n.get(k)]
    if st.session_state.get(f"{SHOW_KEY}_for") != cal:  # another program starts with nothing picked
        st.session_state[f"{SHOW_KEY}_for"] = cal
        st.session_state[SHOW_KEY] = []
    picked = [k for k in (st.session_state.get(SHOW_KEY) or []) if k in kinds]
    st.session_state[SHOW_KEY] = picked
    st.session_state[f"{CHIPS_KEY}_pick"] = list(picked)  # the chips start from the remembered choice
    said = "This week:" if today in days else f"Week of {days[0]:%b} {days[0].day}:"
    box = (st.popover(filters_label(len(picked)), icon=":material/filter_list:") if folded
           else contextlib.nullcontext())
    with box, st.container(key="prog_chips_row", horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(f"<p class='rb-chips-head'>{html.escape(said)}</p>", unsafe_allow_html=True, width="content")
        if kinds:
            st.pills("Show only", kinds, selection_mode="multi", key=f"{CHIPS_KEY}_pick", on_change=_picked_chips,
                     format_func=lambda k: chips.label(k, n[k]), label_visibility="collapsed")
            if picked:
                st.button("Show all", key="prog_show_all", type="tertiary", on_click=_show_all_chips,
                          icon=":material/close:", help="Show every card again")
        else:
            st.markdown("<p class='rb-muted' style='margin:0'>nothing that needs staff</p>", unsafe_allow_html=True,
                        width="content")
    if kinds:
        st.html(chips.css(CHIPS_KEY, kinds))
    return {key for key, name in _CHIP_NAMES.items() if name in picked}


def _find_someone(event_id: str) -> None:
    """Find someone on the strip: Fill this booking (fill.open_fill)."""
    from . import fill
    fill.open_fill(event_id, "staff", page=PAGE)


STRIP_MOST = 6  # bookings named on the needs-an-instructor strip before "+ N more"


NEED_OPEN = "prog_need_open"  # a phone's folded strip opened ("· Show"), for the session
NEED_FOLD_CSS = """<style>
.st-key-prog_phone_bar { column-gap:.5rem !important; }
.st-key-prog_phone_bar button { padding-left:.6rem !important; padding-right:.6rem !important; }
.st-key-prog_need_fold button { border:1px solid var(--rb-border) !important;
  border-left:6px solid var(--st-no_instructor-border) !important; background:var(--rb-card) !important;
  min-height:2.5rem; height:auto !important; max-width:100%; }
.st-key-prog_need_fold button p { white-space:normal !important; overflow-wrap:normal; word-break:normal;
  text-align:left; color:var(--rb-ink); font-weight:600; }
</style>"""


def _no_instructor(ctx: ui.Context, records: list[dict], today: date) -> list[dict]:
    """This week's bookings still to come that nobody teaches, soonest first (the strip's and its folded line's)."""
    from ..todo import now_for
    now = pd.Timestamp(now_for(ctx.snap.mode, today))
    return sorted((e for e in records if e["status"] != "cancelled" and pd.Timestamp(e["end"]) > now
                   and ctx.status(e).applies and ctx.status(e).key == readiness.NO_INSTRUCTOR),
                  key=lambda e: e["start"])


def need_fold_label(n: int, shown: bool) -> str:
    """A phone's one line for the strip: "✕ 2 need an instructor · Show" ("· Hide" once open), the mark held to its
    number."""
    return f"✕{NBSP}{n} {'needs' if n == 1 else 'need'} an instructor · {'Hide' if shown else 'Show'}"


def _toggle_need() -> None:
    st.session_state[NEED_OPEN] = not st.session_state.get(NEED_OPEN, False)


def _needs_strip(ctx: ui.Context, records: list[dict], today: date, *, folded: bool = False,
                 need: list[dict] | None = None) -> None:
    """"✕ Needs an instructor:" and a button per booking this week still to come that nobody teaches ("Pickleball ·
    Winter Session 1, Tue 10:30 AM · Find someone"), which opens Fill this booking for a role that assigns, else its
    Details. Nothing when every booking has someone. `folded` (a phone): one line, "✕ 2 need an instructor · Show"
    (need_fold_label), that opens the strip under it. `need`: the bookings, when the caller has them (_no_instructor)."""
    need = _no_instructor(ctx, records, today) if need is None else need
    if not need:
        return
    if folded:
        shown = bool(st.session_state.get(NEED_OPEN))
        # No icon: its "· Show" says it opens, and the line fits beside Filters at 375 px.
        st.button(need_fold_label(len(need), shown), key="prog_need_fold", on_click=_toggle_need,
                  help="The bookings this week that nobody teaches yet.")
        return
    assigns = ctx.can("assignments") and getattr(ctx, "store", None) is not None
    with st.container(key="prog_need_strip", horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown("<p class='rb-chips-head'>✕ Needs an instructor:</p>", unsafe_allow_html=True, width="content")
        for e in need[:STRIP_MOST]:
            start = pd.Timestamp(e["start"])
            when = f"{start:%a}" + ("" if e["all_day"] else f" {rules.fmt_time(start)}")
            what = f"{readiness.named_title(e)}, {when}"
            key = f"prog_find_{ui.wkey(e['event_id'])}"
            if assigns and ctx.status(e).rule_id != readiness.DRAFT_RULE:
                st.button(_plain(f"{what}{NBSP}· Find someone"), key=key, on_click=_find_someone,
                          args=(e["event_id"],))
            elif assigns:  # its only instructor is in a draft: Details says to publish it
                st.button(_plain(f"{what}{NBSP}· In a draft"), key=key, on_click=ui.open_details,
                          args=([e["event_id"]], PAGE))
            else:
                st.button(_plain(what), key=key, on_click=ui.open_details, args=([e["event_id"]], PAGE))
        if len(need) > STRIP_MOST:
            st.markdown(f"<p class='rb-muted' style='margin:0'>+ {len(need) - STRIP_MOST} more: pick the ✕ chip to "
                        "see them all</p>", unsafe_allow_html=True, width="content")


_LEVEL_MARK = {"red": "✕", "orange": "!", "conflict": "\u26a0\ufe0e", "ok": "✓"}


def _day_line_words(line, count: int) -> str:
    """The line under a day's name ("6 lessons · ✕ 1 needs an instructor", "✓ All ready"), each mark held to its
    number and first word; a day of other bookings only counts them."""
    from . import calendar_view as cv
    parts = line.parts() if line is not None else []
    if not parts:
        return ui.plural(count, "booking") if count else ""
    return " · ".join(cv._glued(p) for p in parts)


def _day_heading(d: date, today: date, line, count: int, *, closed: str = "") -> str:
    """A day's header: the day ("Tue Dec 22") over its summary; today's outlined in navy (never orange). `closed`: the
    day is closed (closed_heads: "Closed: Christmas Day", "Closed: Building maintenance"), said under the day in grey
    hatching; its bookings still show under it. `count` never counts a closure as a booking (cp3a #2): a room's
    closure is its own card, in words ("MPR2 · Closed: floor refinishing")."""
    cls = "rb-wkhead rb-wk-today" if d == today else "rb-wkhead"
    said = "<span class='rb-sr'>, today</span>" if d == today else ""
    words = _day_line_words(line, count)
    shut = f"<div class='rb-closed-day'>{html.escape(ui.keep_together(closed))}</div>" if closed else ""
    under = f"<div class='rb-dayline'>{html.escape(words)}</div>" if words else ""
    return (f"<div class='{cls}'><div class='rb-dayhead'>{d:%a} {d:%b}{NBSP}<b>{d.day}</b>{said}</div>"
            f"{shut}{under}</div>")


def _set_week_day() -> None:
    picked = st.session_state.get("prog_wk_day")
    if picked:
        ui.set_day(picked)


def _phone_day(ctx: ui.Context, days: list[date], today: date, lines: dict) -> date:
    """On a phone, one day at a time: seven day buttons across, each with its worst mark ("✕ Tue"), the shared day
    picked (today, when it is in the week). Returns the day to draw."""
    shared = ui.current_day(ctx)
    day = shared if shared in days else (today if today in days else days[0])
    if st.session_state.get("prog_wk_day") != day:
        st.session_state["prog_wk_day"] = day

    def said(d: date) -> str:
        mark = _LEVEL_MARK.get(getattr(lines.get(d), "level", ""), "")
        return f"{mark}{NBSP}{d:%a}" if mark else f"{d:%a}"

    st.segmented_control("Day", days, key="prog_wk_day", required=True, label_visibility="collapsed",
                         on_change=_set_week_day, format_func=said)
    return st.session_state.get("prog_wk_day") or day


def said_on_head(day: pd.DataFrame, d: date, closed: str) -> pd.DataFrame:
    """The day's bookings without the closure its head already says ("Closed: Building maintenance", closed_heads): a
    closure that names no place and lasts the whole day gets no card of its own under it, which only said it again in
    a program's color. A room's closure keeps its card ("MPR2 · Closed: floor refinishing")."""
    if not closed or day.empty or "event_type" not in day:
        return day
    start, end = pd.Timestamp(d), pd.Timestamp(d) + pd.Timedelta(days=1)
    rooms = day["rooms"].apply(bool) if "rooms" in day else pd.Series(False, index=day.index)
    whole = ((day["event_type"] == rules.CLOSURE) & ~rooms
             & (pd.to_datetime(day["start"]) <= start) & (pd.to_datetime(day["end"]) >= end))
    return day[~whole]


def _cards(ctx: ui.Context, day: pd.DataFrame, d: date, vehicles: dict[str, str], checks: dict[str, str] | None,
           closed: bool = False) -> None:
    if day.empty and not closed:  # a closed day's head already says why nothing is on
        st.markdown("<div class='rb-muted rb-empty'>Nothing</div>", unsafe_allow_html=True)
    for ev in day.head(40).to_dict("records"):
        home = ev["cal"] if ev["cal"] in C.CALENDARS else "other"
        # The note lines as Details shows them (people.shown_notes): nobody who said they can't make it is
        # named back on, and volunteers only where they may be named.
        notes = people.shown_notes(ev, ctx.roster, ctx.volunteer_names_ok, plans=ctx.plans)
        conflict = ev["event_id"] in ctx.conflict_ids or ev["event_id"] in vehicles
        st.button(_card_label(ev, ctx, vehicles=vehicles, checks=checks),
                  key=f"evb-{home}-{_flag(ev['status'])}-{ui.status_flag(ctx.status(ev), conflict)}-"
                      f"{ui.wkey(d, ev['event_id'])}",
                  on_click=ui.open_details, args=([ev["event_id"]], PAGE), width="stretch",
                  help=" · ".join(x for x in [ev["title"], ev["location"], notes] if x))
    if len(day) > 40:
        st.caption(f"+{len(day) - 40} more: see Calendar.")


def _week_switches(cal: str) -> tuple[bool, bool]:
    """Include staff shifts, Include cancelled: a row that wraps, each switch keeping its whole label."""
    with st.container(key="rb_week_toggles", horizontal=True, gap="medium", vertical_alignment="center"):
        shifts = st.toggle("Include staff shifts", key=f"prog_shifts_{cal}", value=False)
        cancelled = st.toggle("Include cancelled", key=f"prog_cancelled_{cal}", value=False)
    return shifts, cancelled


def _week_board(ctx: ui.Context, cal: str, days: list[date], today: date, sources: tuple[str, ...], *,
                checks: dict[str, str] | None = None) -> None:
    from . import calendar_view as cv
    # Each booking once: a Salesforce class on the session that staffs it, with its sign-ups (ui.Context.fold_ski).
    evs = ctx.fold_ski(ui.in_range(ctx.snap.events, days[0], days[-1]))
    # astype(bool): an empty week's mask would otherwise be read as a list of columns
    evs = evs[evs["cals"].apply(lambda cs: cal in cs).astype(bool)]
    if sources:
        evs = evs[evs["source"].isin(sources)]
    evs = _own_time_off_only(ctx, evs)  # a staff member or volunteer: their own time off only
    phone = ui.is_phone()
    if phone:  # the switches go under the day's cards, so the first card is on the first screen (_week_switches)
        show_shifts = bool(st.session_state.get(f"prog_shifts_{cal}", False))
        show_cancelled = bool(st.session_state.get(f"prog_cancelled_{cal}", False))
    else:
        show_shifts, show_cancelled = _week_switches(cal)
    if not show_shifts:
        evs = evs[~evs["event_type"].isin(C.SHIFT_LIKE_TYPES)]
    if not show_cancelled:
        evs = evs[evs["status"] != "cancelled"]
    if evs.empty:  # out of season, the week says when the program runs (_season_line)
        st.info(_season_line(cal, days[0]) if _out_of_season(cal, days)
                else f"Nothing on {calendars.label(cal)} this week.")
        if phone:
            _week_switches(cal)
        return
    week_all = evs
    records = week_all.to_dict("records")
    need = _no_instructor(ctx, records, today)
    if phone:  # the chips in one Filters pop-over and the strip one line beside it: the first card on the first screen
        st.html(NEED_FOLD_CSS)
        with st.container(key="prog_phone_bar", horizontal=True, vertical_alignment="center", gap="small"):
            picked = _week_chips(ctx, records, cal, days, today, folded=True)
            _needs_strip(ctx, records, today, folded=True, need=need)
        if need and st.session_state.get(NEED_OPEN):
            _needs_strip(ctx, records, today, need=need)
    else:
        picked = _week_chips(ctx, records, cal, days, today)
        _needs_strip(ctx, records, today, need=need)
    vehicles = _vehicle_hits(ctx, records)
    # Things that run for days (a 9-week session, an intern week) show once, above the days: each day's line counts
    # the cards under it.
    long = (week_all["end"] - week_all["start"]) > pd.Timedelta(hours=24)
    by_day = week_all[~long]
    lines = cv.day_lines(by_day.to_dict("records"), days[0], days[-1], ctx)
    evs = cv.only(evs, picked, ctx)  # the chips picked: only their cards
    span = evs[(evs["end"] - evs["start"]) > pd.Timedelta(hours=24)].sort_values("start")
    evs = evs[~evs["event_id"].isin(span["event_id"])]
    def running() -> None:  # things that run for days: above the days on a computer, under the day on a phone
        if not span.empty:
            st.markdown("<div class='rb-allday-label'>Running this week</div>", unsafe_allow_html=True)
            with st.container(key="rb_week_span"):
                for ev in span.head(12).to_dict("records"):
                    last = (ev["end"] - pd.Timedelta(seconds=1)).date()
                    label = (f"**{ev['start']:%b}{NBSP}{ev['start'].day}{NBSP}– {last:%b}{NBSP}{last.day}** "
                             f"{_plain(readiness.named_title(ev))}")
                    home = ev["cal"] if ev["cal"] in C.CALENDARS else "other"
                    st.button(label, key=f"evb-{home}-{_flag(ev['status'])}-{ui.wkey('span', ev['event_id'])}",
                              on_click=ui.open_details, args=([ev["event_id"]], PAGE), width="stretch")
            if len(span) > 12:
                st.caption(f"+{len(span) - 12} more running this week: see Calendar, or download the week below.")

    if not phone:
        running()
    # A closure is never a booking (Closed is closed, cp3a #2): the day's count leaves it out, a closed day says so on
    # its head, and a room's closure is its own card, in words.
    counts = {d: len(ui.on_day(by_day[by_day["event_type"] != rules.CLOSURE], d)) for d in days}
    closed = closed_heads(ctx, days)  # a red day, or a closure that names no place: said on its head
    if ui.is_phone():
        d = _phone_day(ctx, days, today, lines)
        with st.container(key="rb_week_day"):
            st.markdown(_day_heading(d, today, lines.get(d), counts[d], closed=closed.get(d, "")),
                        unsafe_allow_html=True)
            day = said_on_head(ui.on_day(evs, d), d, closed.get(d, ""))
            _cards(ctx, day.sort_values(["all_day", "start"], ascending=[False, True]), d, vehicles, checks,
                   closed=bool(closed.get(d)))
        running()
        _week_switches(cal)
    else:
        with st.container(key="rb_week_days"):
            _fold_week(days, today)
            cols = st.columns(7, gap="small")
        for col, d in zip(cols, days):
            day = said_on_head(ui.on_day(evs, d), d, closed.get(d, ""))
            day = day.sort_values(["all_day", "start"], ascending=[False, True])
            with col:
                st.markdown(_day_heading(d, today, lines.get(d), counts[d], closed=closed.get(d, "")),
                            unsafe_allow_html=True)
                _cards(ctx, day, d, vehicles, checks, closed=bool(closed.get(d)))
    with st.expander("Download this week", icon=":material/download:"):
        ui.downloads(week_all.sort_values("start"), ctx, f"{cal}-{days[0]:%Y%m%d}", key=f"prog-{cal}")


def view_matched_week(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    """Recreation's and Adventure's board for the roles that plan: the week, and Does it match? (Salesforce against
    the Adventure Schedule for the week shown, views/match_view.py), worked out only while open."""
    tabs = dict(zip(["Week", MATCH_TAB], _tabs(cal, ["Week", MATCH_TAB])))
    with tabs["Week"]:
        view_week(ctx, cal, days, today)
    with tabs[MATCH_TAB]:
        if tabs[MATCH_TAB].open:
            from . import match_view
            match_view.render(ctx, cal, days[0], days[-1])


VIEWS = {"ski": view_ski, "equestrian": view_equestrian, "school": view_school, "lodge": view_lodge,
         "groups": view_groups, "interns": view_interns, "vehicles": view_vehicles,
         "volunteers": view_volunteers, "week": view_week}


def render(ctx: ui.Context) -> None:
    cal = _current_cal(ctx)
    phone = ui.is_phone()
    ui.board_clicks(PAGE)
    if phone:  # the picker first; the week's own toolbar follows (today's cards stay on the first screen)
        _selector(ctx, cal)
    today = ui.today(ctx)
    vkey = C.CALENDARS[cal].get("view", "week")
    vkey = vkey if vkey in VIEWS else "week"
    view = VIEWS[vkey]
    if view is view_week and cal in MATCH_CALS and _role_tabs(ctx, [MATCH_TAB]):
        view = view_matched_week  # the week, and Does it match? for the roles that plan
    if view is view_school:  # a term, not a week: the program's name as the title, Help beside it
        days = []
        if not phone:
            _program_picker(ctx, cal)
        with page_help.title_row("prog_term_title"):  # styled as prog_title, but no toolbar to sit above
            page_help.title_beside(PAGE, _page_name(cal), calendars.label(cal))
    else:
        days = _week_bar(ctx, _week(ctx), cal, _data_end(ctx, vkey))
    # The schedule takes the page's whole width: on a computer the Program picker sits in the toolbar (_week_bar), so
    # a week has seven days across beside the menu at 1366 px.
    # Held at its height while a program, week or tab is drawn anew (an rb_hold_ box, ui._theme_marker), so what is
    # under it never jumps up and back down.
    main = st.container(key="rb_hold_prog_board")
    with main:
        _unknown_cal(ctx, cal)  # the address named a program Roundup doesn't know
        if days:  # a week that reaches past where this program's data stops says so, once
            _stops_note(data.where_data_stops(ctx.snap, _VIEW_SOURCES.get(vkey, ()), days[-1]))
        view(ctx, cal, days, today)
    ui.keep_day_in_address(ui.current_day(ctx))
    ui.show_details(ctx, PAGE)
