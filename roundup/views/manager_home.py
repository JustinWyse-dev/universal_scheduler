"""Home for a program manager and Leadership (Wave 23): three parts. The title row, the day as one picture on the
left, and on the right Needs you today over This week. Nothing under them.

The title row (home._toolbar): the h1 says the program and the day ("Recreation today · Tuesday, December 22",
"Whole center today · …"), a calendar pop-over beside it picks any day, then Help, ‹ Today › and Showing ▾: a plain
select box of the role's programs (a program manager's My programs; with none picked, and for Leadership, every
program with lessons in the week shown, busiest first) and Whole center, names only (what each needs is in Needs you
today and This week), as wide as the program it shows, its word "Showing" spoken, never drawn, so the row stays one
row. The pick lasts this visit and opens Program schedules on the same program too.

The picture, one per program (the role's one picture, nothing to switch):
- one program: its Team day (views/team_day.py: the "Open" row of lessons nobody teaches and shifts short of staff,
  each a still bar with its Needs you today number, then its staff as lanes; fix_buttons=False, so the fixes are in
  Needs you today only); on a phone or with extra-large text its List (home.day_list, without the program's own name
  on every row);
- Ski & Snowboard and Equestrian: their own board at the full width (the ski Day tab's board, programs.ski_day_board,
  and Equestrian's Day sheet, programs.eq_day_sheet, each drawn for Home, `home=True`: the board alone, nothing above
  or under it that Needs you today, This week or Help already says), Needs you today in two lines above it
  (home_rail.needs_compact) and This week under it, no right column;
- Whole center: the day by program (views/center_home.py, Needs you today's numbers pinned on its bars), on a phone
  the day as one list in time order.
A day with nothing on the program says so and offers the next day with lessons (_empty_day); so does a day the ski
board or the session sheet has nothing on.

The right column (views/home_rail.py): Needs you today (N), at most three rows each with its one fix (Leadership's
decisions due today or overdue among them), then "N more", then "Waiting for your yes: …" with Review; This week, the
seven days as a compact list, each its worst count in words ("Tue 29 · ✕ 3 need an instructor", "Mon 28 · ⚠︎ 1
conflict": what a planner fixes, never the volunteer team's short shifts), the day shown in navy, a click opening that
day; then "Changed since you looked (N)", folded, only when something changed. On a computer with large text (or
Lists) the column goes under the picture; on a phone: the title row, Needs you today, the day, This week.

Which program Home opens on (default_program): the one picked here earlier in this visit, else the address's ?cal=,
else for a program manager the program Program schedules last showed, else what Start with says in this browser (the
side menu, prefs.start_choice: one program, or the whole center), else Whole center for Leadership (and a program
manager with none picked) and the first of My programs for any other program manager.
"""
from __future__ import annotations

import dataclasses
import difflib
import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import counts, data, fixfirst, icons, overview, planning, prefs, readiness, rules, todo, ui
from .. import config as C
from .. import needs as needs_mod
from . import center_home, chips, day_panel, home, home_rail, programs, team_day

PAGE = home.PAGE  # the same page: every click and Details go through Home's own name
ROLES = ("Program manager", "Leadership")
WHOLE = "Whole center"
KEY = "home_program"   # Showing ▾
SHOWING = "Showing"
SKI, EQ = "Ski & Snowboard", "Equestrian"
_CAL_DEPTS = {cal: dept for dept, cal in C.DEPARTMENT_CALENDARS.items()}
_WHO = "_rb_home_who"      # whose Home the program was picked on (another "View as" starts on its own default)
_PICKED_HERE = "_rb_home_picked"  # a program was picked on Home in this visit (an unknown ?cal= stops saying so)


# ---------------------------------------------------------------------------
# Showing ▾ (pure parts first)
# ---------------------------------------------------------------------------
def week_programs(ctx: ui.Context, day: date) -> list[str]:
    """Every department with lessons (overview.is_lesson, each booking once) in the week of `day`, Monday to Sunday,
    busiest that week first (then in the departments' usual order)."""
    monday = day - timedelta(days=day.weekday())
    week = ctx.fold_ski(ui.in_range(ctx.snap.events, monday, monday + timedelta(days=6)))
    counts: dict[str, int] = {}
    for ev in week.to_dict("records"):
        dept = ev.get("department")
        if dept and dept != C.UNASSIGNED and overview.is_lesson(ev):
            counts[dept] = counts.get(dept, 0) + 1
    known = list(C.DEPARTMENTS)
    return sorted(counts, key=lambda d: (-counts[d], known.index(d) if d in known else len(known), d))


def programs_for(ctx: ui.Context, day: date) -> list[str]:
    """The switcher's choices: a program manager's My programs in their order; with none picked, and for
    Leadership, every program with lessons in the week shown, busiest first. Whole center always comes last."""
    mine = list(ctx.view.programs)
    return [*(mine or week_programs(ctx, day)), WHOLE]


def asked_for(options: list[str]) -> tuple[str, str]:
    """(what the address's ?cal= says, the program it names when this viewer can pick it, else ''): '' and '' with no
    ?cal=."""
    raw = str(st.query_params.get("cal") or "").strip()
    if not raw:
        return "", ""
    dept = _CAL_DEPTS.get(raw) or next((d for d in options if d != WHOLE and d.lower() == raw.lower()), "")
    return raw, dept if dept in options else ""


def close_to(raw: str, options: list[str]) -> str:
    """The program a mistyped ?cal= most likely meant ('equestrain' -> 'Equestrian'), by its name or its calendar's
    key (difflib), among the programs this viewer can pick; '' when none is close."""
    words = {}
    for dept in options:
        if dept == WHOLE:
            continue
        words[dept.lower()] = dept
        cal = C.DEPARTMENT_CALENDARS.get(dept)
        if cal:
            words[str(cal).lower()] = dept
    found = difflib.get_close_matches(raw.lower(), list(words), n=1, cutoff=0.6)
    return words[found[0]] if found else ""


def unknown_words(raw: str, shown: str) -> str:
    """'No program called "xyz": showing Recreation.'"""
    return f"No program called “{raw}”: showing {shown}."


def default_program(ctx: ui.Context, options: list[str]) -> str:
    """Which program Home opens on: the one picked here in this visit while it's still a choice; else the address's
    ?cal=, or for a program manager with My programs the program Program schedules last showed (session "prog_cal"),
    when it names a choice; else what Start with keeps in this browser (prefs.start_choice, cookie rb_start: one
    program, when it is a choice, or the whole center); else Whole center for Leadership and a program manager with none
    picked, and the first of My programs for any other program manager. (Program schedules opens on Ski & Snowboard
    for a role with no program of its own, so Leadership's Home doesn't follow it there.)"""
    picked = st.session_state.get(KEY)
    if picked in options:
        return picked
    asked = _CAL_DEPTS.get(str(st.query_params.get("cal") or ""))
    if asked in options:
        return asked
    mine = [p for p in ctx.view.programs if p in options]
    last = _CAL_DEPTS.get(str(st.session_state.get("prog_cal") or "")) if mine else None
    if last in options and last != WHOLE:
        return last
    start = prefs.start_choice()  # Start with, in the side menu under View as
    dept = ui.PROGRAM_SLUGS.get(prefs.start_program(start))
    if dept in options:
        return dept
    if start == "center" and WHOLE in options:
        return WHOLE
    return mine[0] if mine else WHOLE


def _with_kept(ctx: ui.Context, options: list[str]) -> list[str]:
    """The choices, keeping the program picked here when it isn't one of them (Leadership moving a day on into a
    week with no lessons for it): it stays picked, so nothing jumps to Whole center, until another program is
    picked."""
    kept = st.session_state.get(KEY)
    if kept and kept not in options and kept in C.DEPARTMENTS:
        return [*options[:-1], kept, options[-1]]
    return options


def _forget_another_viewers(ctx: ui.Context) -> None:
    """Another "View as" (a role, or My programs) starts on its own program, not the one picked for the last."""
    who = f"{ctx.view.role}|{','.join(ctx.view.programs)}"
    if st.session_state.get(_WHO, who) != who:
        st.session_state.pop(KEY, None)
    st.session_state[_WHO] = who


def _programs_viewer(ctx: ui.Context) -> str:
    """Whom Program schedules last opened for (programs._current_cal's own key): set with the program picked here,
    so it opens on that program instead of the role's own."""
    return f"{ctx.view.label}|{ctx.view.staff_id}|{','.join(ctx.view.departments)}"


def _picked(viewer: str) -> None:
    """Showing's change (a callback): Program schedules opens on the same program (programs._current_cal). It lasts
    this visit."""
    program = st.session_state.get(KEY)
    st.session_state[_PICKED_HERE] = True
    cal = C.DEPARTMENT_CALENDARS.get(program or "")
    if cal:
        st.session_state["prog_cal"] = cal
        st.session_state["_prog_role"] = viewer


def _pick(name: str, viewer: str) -> None:
    """A program picked from words on Home ("Did you mean Equestrian?"): Showing takes it, then what a pick does."""
    st.session_state[KEY] = name
    _picked(viewer)


def _program(ctx: ui.Context, options: list[str]) -> str:
    """The program on screen, set before anything is drawn (the title and the picture depend on it)."""
    program = default_program(ctx, options)
    if st.session_state.get(KEY) != program:
        st.session_state[KEY] = program
    return program


def showing_px(options: list[str]) -> int:
    """How wide Showing's box is, in px at the default text size: the longest of `options` whole (a picked choice
    can't wrap), with room for the arrow. Showing passes the program it shows, so the box is as wide as that."""
    return round(max((len(o) for o in options), default=12) * 8.6 + 58)


def _showing(ctx: ui.Context, options: list[str], program: str) -> None:
    """Showing ▾ in the title row: a select box of names only, as wide as the program it shows (showing_px), so the
    title row stays one row beside Help and ‹ Today ›; its word "Showing" is its spoken name, never drawn. It lasts
    this visit (persist_state)."""
    width = round(showing_px([program]) * ui.text_scale())
    with st.container(key="home_showing", width="content"):
        st.selectbox(SHOWING, options, key=KEY, label_visibility="collapsed", on_change=_picked,
                     args=(_programs_viewer(ctx),), persist_state="session", width=width)


def _unknown_cal(ctx: ui.Context, options: list[str], program: str) -> None:
    """One quiet line when the address's ?cal= names no program this viewer can pick, then "Did you mean …?" when one
    is close (a button that picks it)."""
    raw, dept = asked_for(options)
    if not raw or dept or st.session_state.get(_PICKED_HERE):
        return
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_cal_unknown"):
        st.markdown(f"<p class='rb-muted' style='margin:0'>{html.escape(unknown_words(raw, program))}</p>",
                    unsafe_allow_html=True, width="content")
        near = close_to(raw, options)
        if near and near != program:
            st.button(f"Did you mean {near}?", key="home_cal_near", type="tertiary", on_click=_pick,
                      args=(near, _programs_viewer(ctx)))


def heading(program: str, day: date, today: date) -> str:
    """The title: "Recreation today · Tuesday, December 22", "Whole center · Tomorrow · Wednesday, December 23",
    "Equestrian · Friday, December 25". A name with slashes may wrap after one (never inside a word)."""
    name = program.replace("/", "/" + ui.ZWSP)
    when = f"{day:%A, %B} {day.day}"
    if day == today:
        return f"{name} today · {when}"
    near = {today + timedelta(days=1): "Tomorrow · ", today - timedelta(days=1): "Yesterday · "}.get(day, "")
    return f"{name} · {near}{when}"


# ---------------------------------------------------------------------------
# The scope
# ---------------------------------------------------------------------------
def _widen(ctx: ui.Context) -> bool:
    """Whole center for a program manager with My programs reads every program's bookings and conflicts (as the
    old "Whole center" switch did); Leadership and a program manager with none picked already see every program."""
    return bool(ctx.view.programs)


def scoped(ctx: ui.Context, program: str) -> pd.DataFrame:
    """The bookings a program's Home reads: its own and its staff's (as its program manager sees them,
    ui.View.scope); Whole center, every booking."""
    if program == WHOLE:
        return ctx.snap.events
    return ui.View(role="Program manager", departments=[program]).scope(ctx.snap.events, ctx.snap.staff)


def program_conflicts(ctx: ui.Context, program: str) -> pd.DataFrame:
    """The conflicts still open that a program's Home lists, any day: every program's (home.home_conflicts), keeping
    the ones about the program (rulesettings.hit_departments, as Conflicts matches them). Whole center: as Home
    listed them before (every program's for a program manager with My programs, the role's own otherwise)."""
    if program == WHOLE:
        return home.home_conflicts(ctx, _widen(ctx))
    found = home.home_conflicts(ctx, whole=True)
    if found.empty:
        return found
    # The count Conflicts and the menu make for the same scope (counts.open_conflicts).
    kept = counts.open_conflicts(found, ctx.by_id, ctx.snap.staff, first=ctx.first_day, last=ctx.last_day,
                                 programs=[program])
    return found[found["key"].isin(set(kept["key"]))]


def _lens(ctx: ui.Context, program: str) -> ui.Context:
    """The context as the program's own program manager sees it (its bookings and people, ui.View.scope), for the
    parts that read the role's own scope: who's working and who is off. Whole center: the role's own. Nothing heavy
    is worked out again for it (no statuses, no conflicts)."""
    if program == WHOLE:
        return ctx
    return dataclasses.replace(ctx, view=ui.View(role="Program manager", departments=[program]))


# ---------------------------------------------------------------------------
# The day's picture
# ---------------------------------------------------------------------------
PROBLEMS = (readiness.NO_INSTRUCTOR, readiness.NEEDS)


def with_problems(ctx: ui.Context, day_live: pd.DataFrame) -> set[str]:
    """The people on the day's bookings that have a problem: no instructor, needs people (ctx.statuses, the status
    every card shows) or a conflict still open (ctx.conflict_ids)."""
    if day_live is None or day_live.empty:
        return set()
    conflicted = ctx.conflict_ids
    out: set[str] = set()
    for ev in day_live.to_dict("records"):
        s = ctx.status(ev)
        if (s.applies and s.key in PROBLEMS) or ev["event_id"] in conflicted:
            out |= {str(x) for x in ev["staff"]}
    return out


def team_people(ctx: ui.Context, day: date, program: str, day_live: pd.DataFrame | None = None) -> list[str]:
    """The program's staff (department == program) working that day, in the team panel's order. Never a volunteer.
    With the day's bookings (`day_live`), the people on one with a problem (with_problems) come first, each part in
    the team panel's order."""
    staff = ctx.snap.staff
    dept = dict(zip(staff["staff_id"].astype(str), staff["department"].astype(str)))
    found = [s for s in day_panel.team_ids(ctx, day) if dept.get(s) == program]
    if day_live is None:
        return found
    first = with_problems(ctx, day_live)
    # The rest in start order: each person's first booking that day (someone on a shift only keeps the panel's order).
    starts: dict[str, pd.Timestamp] = {}
    if not day_live.empty:
        for ev in day_live.to_dict("records"):
            for sid in ev.get("staff") or ():
                t = pd.Timestamp(ev["start"])
                if str(sid) not in starts or t < starts[str(sid)]:
                    starts[str(sid)] = t
    last = pd.Timestamp.max
    return sorted(found, key=lambda s: (s not in first, starts.get(s, last)))  # stable: ties keep the panel's order


def program_volunteers(ctx: ui.Context, day: date, program: str) -> int:
    """How many volunteers are on the program's bookings that day (listed on one, or a spot picked up in Roundup):
    counted, never named."""
    evs = rules.active(ui.on_day(ctx.snap.events, day))
    evs = evs[evs["department"] == program] if not evs.empty else evs
    vols = ctx.volunteer_ids
    found = {str(s) for staff in evs["staff"] for s in staff if str(s) in vols} if not evs.empty else set()
    found |= {s for e in evs.to_dict("records") for s in planning.volunteers_added(e)} if not evs.empty else set()
    return len(found)


def no_instructor(ctx: ui.Context, day_live: pd.DataFrame) -> list[dict]:
    """The lessons on a program's day with nobody to teach them, by start time: of its bookings that day, each once
    (ctx.fold_ski), the ones the program lines count as lessons (overview.is_lesson) whose status is No instructor
    (ctx.statuses: a row that folds a twin in has the more cautious of the two). The Team day's rows can't show them:
    a lesson with nobody on it has no row."""
    if day_live.empty:
        return []
    now = pd.Timestamp(todo.now_for(ctx.snap.mode, ctx.default_day))  # one that has ended is no longer one to fix
    found = [e for e in day_live.sort_values(["start", "title"]).to_dict("records")
             if overview.is_lesson(e) and pd.Timestamp(e["end"]) > now]
    return [e for e in found if ((s := ctx.status(e)).applies and s.key == readiness.NO_INSTRUCTOR)
            or draft_only(ctx, e)]


def draft_only(ctx: ui.Context, ev: dict) -> bool:
    """A lesson whose only instructor is in a draft: for the roles that plan it still needs one ('(1 with a draft)',
    counts.draft_only; readiness gives it No instructor too)."""
    return ctx.can("publish") and counts.draft_only(ev, volunteer_ids=ctx.volunteer_ids)


def open_needs(ctx: ui.Context, day: date, day_live: pd.DataFrame) -> list[dict]:
    """The Team day's Open row after the lessons nobody teaches: each shift still short of staff and each booking that
    needs a horse that day (needs.open_needs, a twin's needs carried onto its row), by start: {"ev", "kind"}."""
    if day_live is None or day_live.empty:
        return []
    found = needs_mod.open_needs(day_live, day, day, needs_for=ctx.needs_of,
                                 now=todo.now_for(ctx.snap.mode, ctx.default_day))
    if found is None or found.empty:
        return []
    by_id = {e["event_id"]: e for e in day_live.to_dict("records")}
    out = []
    for nd in found.to_dict("records"):
        ev = by_id.get(nd["event_id"])
        if ev is not None and str(nd.get("kind")) in ("staff", "horse"):
            out.append({"ev": ev, "kind": str(nd["kind"])})
    return sorted(out, key=lambda x: (pd.Timestamp(x["ev"]["start"]), str(x["ev"].get("title") or "")))


def program_seats(ctx: ui.Context, day: date, program: str, have: int) -> tuple[int, int] | None:
    """(volunteers on, volunteer seats) for the program's bookings that day when they still ask for volunteers
    (readiness.volunteers_needed), else None: the Team day then counts them ('2 volunteers working')."""
    evs = rules.active(ui.on_day(ctx.snap.events, day))
    evs = evs[evs["department"] == program] if not evs.empty else evs
    need = sum(readiness.volunteers_needed(e) for e in evs.to_dict("records")) if not evs.empty else 0
    return (have, have + need) if need else None


def off_count(ctx: ui.Context, day: date, program: str, events: pd.DataFrame) -> int:
    """How many of the program's people are off that day, as the rail's Time off counts them (home.duty_off over the
    program's bookings: time off on the shared calendars or approved in Roundup, and a booking's away mark). The
    Team day's rows leave out anyone off all day. Counted, never named, never why."""
    return len(home.duty_off(_lens(ctx, program), day, events))


def _team_day(ctx: ui.Context, day: date, program: str, day_live: pd.DataFrame, events: pd.DataFrame, *,
              only: frozenset | None = None, pins: dict | None = None) -> None:
    """The program's Team day in the day's one box (views/team_day.py): the lessons with nobody to teach them as the
    grid's first row, then the program's staff as lanes (people on a booking with a problem first), each bar opening
    its booking; volunteers counted and how many are on time off under it. The Open row's bars are still pictures
    with their Needs you today numbers (`pins`): the fixes are in Needs you today, never twice on one screen."""
    have = program_volunteers(ctx, day, program)
    with st.container(key=home.DAY_BOX):
        team_day.draw(ctx, day, program=program, people=team_people(ctx, day, program, day_live),
                      volunteers=have, lessons=no_instructor(ctx, day_live),
                      off=off_count(ctx, day, program, events), only=frozenset(only or ()), pins=pins,
                      needs=open_needs(ctx, day, day_live), seats=program_seats(ctx, day, program, have),
                      fix_buttons=False)


def _board(ctx: ui.Context, day: date, program: str, pins: dict | None = None) -> None:
    """A program's own board in the day's one box: the ski Day tab's board (with its check-in bar) or Equestrian's
    Day sheet, each drawn for Home (`home=True`: the board alone, never what Needs you today, This week or Help says;
    Program schedules keeps its own); each lesson opens its Details on Home (ui.board_clicks), and a lesson Needs you
    today lists carries its number (`pins`), as the Team day's bars do."""
    with st.container(key=home.DAY_BOX):
        if program == SKI:
            programs.ski_day_board(ctx, day, page=PAGE, key="home", home=True, pins=pins)
        else:
            programs.eq_day_sheet(ctx, day, home=True, pins=pins)


def board_empty(ctx: ui.Context, program: str, day: date, day_live: pd.DataFrame) -> bool:
    """A day the program's own board has nothing on: Equestrian's session sheet has no lesson that day (while it is
    imported and reaches the day: its own line says so otherwise) and no other lesson is booked, Ski & Snowboard has
    no booking with a time."""
    timed = (day_live[~day_live["all_day"].fillna(False).astype(bool)] if day_live is not None and not day_live.empty
             else pd.DataFrame())
    if program == EQ:
        lessons = timed[timed.apply(overview.is_lesson, axis=1)] if not timed.empty else timed
        return programs.eq_sheet_empty(ctx, day) and lessons.empty
    return timed.empty


def next_lesson_day(ctx: ui.Context, events: pd.DataFrame, day: date, days: int = 14) -> tuple[date, int] | None:
    """(the next day after `day` with a lesson in these bookings, how many lessons it has), within `days`; None."""
    if events.empty:
        return None
    later = ctx.fold_ski(events)
    later = later[later.apply(overview.is_lesson, axis=1)] if not later.empty else later
    if later.empty:
        return None
    starts = pd.to_datetime(later["start"]).dt.date
    found = sorted(d for d in set(starts) if day < d <= day + timedelta(days=days))
    return (found[0], int((starts == found[0]).sum())) if found else None


def empty_day_words(program: str, day: date, nxt: tuple[date, int] | None, days: int = 14) -> str:
    """'No Recreation lessons on Sun Dec 27.' ('… or in the 14 days after it.' with none ahead either)."""
    when = f"{day:%a %b} {day.day}"
    return f"No {program} lessons on {when}." if nxt else f"No {program} lessons on {when} or in the {days} days after it."


def _empty_day(ctx: ui.Context, program: str, day: date, events: pd.DataFrame) -> None:
    """A day the program has nothing on, in the day's one box: what is empty, and the next day with lessons."""
    nxt = next_lesson_day(ctx, events, day)
    with st.container(key=home.DAY_BOX):
        st.markdown(f"<p class='rb-pline'>{html.escape(ui.keep_together(empty_day_words(program, day, nxt)))}</p>",
                    unsafe_allow_html=True)
        if nxt is not None:
            d, n = nxt
            st.button(f"Go to {d:%a %b} {d.day} · {ui.plural(n, 'lesson')}", key="home_next_lessons",
                      type="tertiary", icon=":material/arrow_forward:", on_click=ui.set_day, args=(d,))


def _picture(ctx: ui.Context, program: str, shown: pd.DataFrame, day: date, day_live: pd.DataFrame,
             events: pd.DataFrame, *, pins: dict | None = None) -> None:
    """The role's one picture of the day: Whole center the day by program (a list on a phone or with large text), Ski &
    Snowboard its board, Equestrian its Day sheet, any other program its Team day (its List where lists are wanted). A
    day with nothing on the program says so and offers the next day with lessons (_empty_day), never "Nothing on the
    calendars that are switched on" nor "Nothing on the session sheet"."""
    if program == WHOLE:
        center_home.render(ctx, day, shown, pins=pins)
        return
    if program in (SKI, EQ):
        if board_empty(ctx, program, day, day_live):
            _empty_day(ctx, program, day, events)
        else:
            _board(ctx, day, program, pins)
        return
    # What the picture would draw: timed bookings (an all-day entry, a session's weeks, is the banner line above it).
    timed = day_live[~day_live["event_type"].isin(ui.TIMELINE_HIDE)
                     & ~day_live["all_day"].fillna(False).astype(bool)] if not day_live.empty else day_live
    lists = ui.use_lists()
    if timed.empty and (lists or not team_people(ctx, day, program, day_live)):
        _empty_day(ctx, program, day, events)  # (a Team day with people on shift still shows them)
    elif lists:
        home.day_list(ctx, shown, day, program)
    else:
        _team_day(ctx, day, program, day_live, events, pins=pins)


# ---------------------------------------------------------------------------
# This week
# ---------------------------------------------------------------------------
WEEK_CACHE = "_rb_week_strip"  # one entry: the week last worked out and what it gave
WEEK_KEY = "home_wk_"          # a day's row: WEEK_KEY + its place in the week (0 is Monday)
WEEK_BOX = "home_week"         # This week's box
# A day's problems, worst first, each with its mark: (the row's key, the mark's kind, one, many). A conflict counts
# conflicts, as Needs you today and Conflicts count them ("⚠︎ 1 conflict"), never the bookings in them.
WEEK_PROBLEMS = (("no_instructor", "no_instructor", "needs an instructor", "need an instructor"),
                 ("need_people", "need_people", "needs people", "need people"),
                 ("conflicts", "conflicts", "conflict", "conflicts"))


def week_rows(ctx: ui.Context, day: date, program: str, violations: pd.DataFrame,
              events: pd.DataFrame | None = None) -> list[dict]:
    """The program's week, Monday to Sunday around `day` (overview.week: each day its program lines summed; Whole
    center every program): what a planner fixes, the same things the picture and Needs you today count (its conflicts
    the ones Needs you today lists, week_conflicts; never the ski team's short volunteer shifts, which the volunteer
    team fills from Open needs). Worked out once for each
    picture of the data, program and week, and kept as one entry (WEEK_CACHE), so moving a day inside the week, or any
    other click, doesn't work it out seven times again.

    Each row also says what the day's picture still marks that the counts leave out (`marked`, picture_marks): a
    booking with a conflict or a problem status that has ended, or that is another team's to decide. Such a day never
    reads "✓ All ready" (week_day_words): the picture beside it would contradict the ✓ (research P2)."""
    monday = day - timedelta(days=day.weekday())
    if events is None:
        events = (ctx.snap.events if _widen(ctx) else ctx.events) if program == WHOLE else scoped(ctx, program)
    now = todo.now_for(ctx.snap.mode, ctx.default_day)  # a lesson over before it was staffed isn't one to fix
    found = week_conflicts(ctx, violations, now)
    key = (ctx.plans_key, getattr(ctx.snap, "refreshed_at", ""), id(ctx.snap.events), ui.today(ctx).isoformat(),
           ctx.view.role, tuple(ctx.view.programs), program, monday.isoformat(), pd.Timestamp(now).floor("15min"),
           frozenset(found["key"]) if found is not None and not found.empty else frozenset(), len(events))
    kept = st.session_state.get(WEEK_CACHE)
    if kept and kept[0] == key:
        return kept[1]
    progs = None if program == WHOLE else [program]
    rows = overview.week(ctx.snap.events, ctx.statuses, found, monday, programs=progs,
                         volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff, now=now)
    marks = picture_marks(ctx, events, monday, now)
    rows = [{**r, "marked": marks.get(r["day"], "")} for r in rows]
    st.session_state[WEEK_CACHE] = (key, rows)
    return rows


ENDED_LEFT = "nothing left to fix"     # every problem the day's picture marks has ended
OTHERS_LEFT = "nothing for you to fix"  # the picture marks a conflict still open that another team decides
# What a day's picture still marks, loudest first (picture_marks), and what This week says for it.
MARK_ORDER = ("need", "others", "ended")


def picture_marks(ctx: ui.Context, events: pd.DataFrame, monday: date, now) -> dict[date, str]:
    """{day: what its picture still marks} for each day of the week whose picture marks a booking (✕ no instructor, !
    needs people or ⚠︎ a conflict still open, ctx.statuses and ctx.conflict_ids, as every card and bar marks them),
    loudest first (MARK_ORDER): "need", a booking still to come with a problem status that isn't a lesson (a shift
    short of staff: the lesson counts leave it out); "others", a conflict still to come (one the counts leave out is
    another team's to decide); "ended", all of them over by `now`. Days with none are left out."""
    if events is None or events.empty:
        return {}
    start = pd.Timestamp(monday)
    week = events[(pd.to_datetime(events["start"]) < start + pd.Timedelta(days=7))
                  & (pd.to_datetime(events["end"]) > start)]
    week = rules.active(ctx.fold_ski(week)) if not week.empty else week
    if week.empty:
        return {}
    week = week[~week["event_type"].isin(ui.TIMELINE_HIDE)]
    conflicted, at = ctx.conflict_ids, pd.Timestamp(now)
    at = at.tz_localize(None) if at.tzinfo is not None else at
    out: dict[date, str] = {}
    for ev in week.to_dict("records"):
        s = ctx.status(ev)
        problem = s.applies and s.key in PROBLEMS
        if not (problem or ev["event_id"] in conflicted):
            continue
        d = pd.Timestamp(ev["start"]).date()
        if d < monday:
            continue
        if pd.Timestamp(ev["end"]) <= at:
            kind = "ended"
        elif problem and not overview.is_lesson(ev):
            kind = "need"
        else:
            kind = "others"
        out[d] = min(kind, out.get(d, kind), key=MARK_ORDER.index)
    return out


def week_conflicts(ctx: ui.Context, violations: pd.DataFrame | None, now) -> pd.DataFrame | None:
    """The conflicts This week counts, each on the day Needs you today lists it: still open (todo._open_conflicts) and
    this role's to decide (todo._yours); on its own day while one of its bookings that day isn't over (fixfirst._hits,
    fixfirst._live), and Leadership's own decisions (home_rail.lead_hits: a week's hit about someone's hours or days
    off has no booking) on the day they're due, today once overdue (home_rail.lead_due). So a day's worst count is one
    Needs you today lists when that day is shown."""
    if violations is None or violations.empty:
        return violations
    v = todo._open_conflicts(violations, ui.dismissed())
    v = todo._yours(ctx, v) if not v.empty else v
    if v.empty:
        return v
    by_id, twin_of = ctx.by_id, ctx.twin_of

    def live(hit: dict) -> bool:
        on = fixfirst._day_of(hit.get("date"))
        return on is not None and any(fixfirst._live(by_id.get(twin_of.get(str(i), str(i))), on, now)
                                      for i in (hit.get("event_ids") or ()))
    due = lead_due_days(ctx, v, now) if ctx.view.role == "Leadership" else {}
    keep = [str(r.get("key") or "") in due or live(r) for r in v.to_dict("records")]
    out = v[pd.Series(keep, index=v.index, dtype=bool)]
    if due and not out.empty:
        out = out.copy()
        out["date"] = [pd.Timestamp(due[k]) if k in due else d for k, d in zip(out["key"].astype(str), out["date"])]
    return out


def lead_due_days(ctx: ui.Context, v: pd.DataFrame, now) -> dict[str, date]:
    """{key: the day it's due} for Leadership's own decisions among `v` (home_rail.lead_hits), today once overdue
    (conflicts._due, as home_rail.lead_due dates them); one the page can't date is left out, as Needs you today
    leaves it."""
    from . import conflicts
    keys, today, out = set(v["key"].astype(str)), ui.today(ctx), {}
    for h in home_rail.lead_hits(ctx):
        k = str(h.get("key") or "")
        if k not in keys:
            continue
        try:
            when, _, overdue = conflicts._due(h, ctx, today, now)
        except Exception:  # noqa: BLE001 - a hit the page can't date: it waits on Conflicts
            continue
        out[k] = today if overdue else pd.Timestamp(when).date()
    return out


def week_day_words(row: dict, today: date | None = None, compact: bool = False) -> tuple[str, str]:
    """What one day's button says, worst first, and what it says aloud: ("Thu 24 · ✕ 1 needs an instructor",
    "Thursday 24: 1 needs an instructor, 2 conflicts"); "Fri 25 · ✓ All ready", "Fri 25 · 3 lessons", "Sat 26 · No
    lessons". `compact` (a phone's row of seven): the day and the worst mark, "Thu 24 ✕"."""
    d = row["day"]
    short, spoken = f"{d:%a} {d.day}", f"{d:%A} {d.day}"
    if today is not None and d == today:
        spoken += " (today)"
    found = [(kind, int(row.get(key) or 0), one, many) for key, kind, one, many in WEEK_PROBLEMS
             if int(row.get(key) or 0)]
    if found:
        kind, n, one, many = found[0]
        said = ", ".join(f"{m} {o if m == 1 else p}" for _, m, o, p in found)
        return (f"{short}{ui.NBSP}{chips.MARKS[kind]}" if compact else
                f"{short} · {chips.MARKS[kind]}{ui.NBSP}{n} {one if n == 1 else many}", f"{spoken}: {said}")
    marked = row.get("marked")
    if marked == "need":  # a shift short of staff on the picture: said with its mark, never "✓ All ready" beside it
        mark = chips.MARKS["need_people"]
        return (f"{short}{ui.NBSP}{mark}" if compact else f"{short} · {mark}{ui.NBSP}needs people"), \
            f"{spoken}: needs people"
    if marked:  # the picture still marks a problem the counts leave out (ended, or another team's)
        words = ENDED_LEFT if marked == "ended" else OTHERS_LEFT
        return (short if compact else f"{short} · {words}"), f"{spoken}: {words}"
    n = int(row.get("lessons") or 0)
    if not n:
        return (short if compact else f"{short} · No lessons"), f"{spoken}: no lessons"
    if int(row.get("ready") or 0) == n:
        return (f"{short}{ui.NBSP}{chips.MARKS['ready']}" if compact else f"{short} · {chips.MARKS['ready']} All ready",
                f"{spoken}: all ready")
    said = ui.plural(n, "lesson")
    return (short if compact else f"{short} · {said}"), f"{spoken}: {said}"


def _week_css(shown: int, today_at: int) -> str:
    """This week as a compact list (about 30 px a row, so the whole week sits under Needs you today on the first
    screen): each day a full-width row, its words on the left; the day shown navy and bold (the heading color, never
    orange) with a navy bar at its start; today underlined. The box has no gap, so Streamlit's -1rem under each
    markdown block (its heading, the line where the data stops) is taken back: nothing slides under the next row."""
    return ("<style>"
            f".st-key-{WEEK_BOX} [data-testid='stMarkdownContainer'], .st-key-{WEEK_BOX} "
            "[data-testid='stCaptionContainer'] { margin-bottom:0 !important; }\n"
            f".st-key-{WEEK_BOX} .stButton button {{ justify-content:flex-start !important; text-align:left; "
            "width:100%; padding:.15rem .6rem !important; min-height:1.85rem !important; }\n"
            f".st-key-{WEEK_BOX} .stButton button p {{ line-height:1.3; }}\n"
            f".st-key-{WEEK_BOX} .stButton button > div, .st-key-{WEEK_BOX} .stButton button "
            '[data-testid="stMarkdownContainer"] { justify-content:flex-start !important; text-align:left; width:100%; }\n'
            f".st-key-{WEEK_BOX} .stButton button p {{ text-align:left; white-space:normal; }}\n"
            f".st-key-{WEEK_KEY}{shown} button {{ box-shadow:inset 3px 0 0 var(--rb-heading) !important; "
            "background:var(--rb-today) !important; }\n"
            f".st-key-{WEEK_KEY}{shown} button p {{ color:var(--rb-heading) !important; font-weight:700; }}\n"
            f".st-key-{WEEK_KEY}{today_at} button p {{ text-decoration:underline; text-underline-offset:.15em; }}\n"
            "p.rb-week-key { margin:.2rem 0 0 0; font-size:.9rem; }"
            "</style>")


def _this_week(ctx: ui.Context, day: date, program: str, violations: pd.DataFrame,
               events: pd.DataFrame | None = None) -> None:
    """This week: the program's seven days as a list, one row a day that opens it ("Tue 29 · ✕ 3 need an instructor",
    "Fri 25 · ✓ All ready", "Sat 26 · No lessons"), the day shown in navy, each saying its day in full aloud. One
    line when the week runs past where Roundup's copy of the data stops. Each row is keyed by its place in the week,
    so a new week redraws the same rows."""
    today = ui.today(ctx)
    rows = week_rows(ctx, day, program, violations, events)
    shown = next((i for i, r in enumerate(rows) if r["day"] == day), -1)
    today_at = next((i for i, r in enumerate(rows) if r["day"] == today), -1)
    with st.container(key=WEEK_BOX, gap=None):
        st.markdown(f"<div class='rb-rail-head'>{icons.icon('date')}This week</div>"
                    + _week_css(shown, today_at), unsafe_allow_html=True)
        for i, row in enumerate(rows):
            short, spoken = week_day_words(row, today)
            key = f"{WEEK_KEY}{i}"
            st.button(ui._md(short), key=key, type="tertiary", width="stretch", on_click=ui.set_day,
                      args=(row["day"],))
            ui.name_button(key, spoken + (" (the day shown)" if row["day"] == day else ""))
        last = rows[-1]["day"]
        depts = None if program == WHOLE else [program]
        stops = data.where_data_stops(ctx.snap, needs_mod.sources_for(needs_mod.NEEDS_SOURCES, depts), last)
        if stops:
            st.markdown(f"<p class='rb-week-key rb-muted'>{html.escape(stops)}</p>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def needs_items(ctx: ui.Context, day: date, program: str, events: pd.DataFrame,
                open_conf: pd.DataFrame | None = None) -> tuple[list, list[dict]]:
    """(the day's problems that are this role's to fix, fixfirst.items over the bookings the Home reads; Leadership's
    decisions due that day or overdue that aren't among them, home_rail.lead_due: on one program only the ones about
    it, `open_conf`)."""
    items = fixfirst.items(ctx, day, scope=fixfirst.PROGRAM, program=program, events=events)
    lead = home_rail.lead_due(ctx, day, items=items) if ctx.view.role == "Leadership" else []
    if lead and program != WHOLE and open_conf is not None:
        keys = set(open_conf["key"]) if not open_conf.empty else set()
        lead = [h for h in lead if h.get("key") in keys]
    return items, lead


def render(ctx: ui.Context) -> None:
    """A program manager's and Leadership's Home: the title row (with Showing ▾), then the day's one picture beside
    Needs you today and This week (and Changed since you looked, folded, when something changed); the ski and
    Equestrian boards at the full width with Needs you today in two lines above and This week under. On a computer
    with large text the day comes first and the column under it; on a phone: the title row, Needs you today, the day,
    This week. Nothing under them."""
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    _forget_another_viewers(ctx)
    options = _with_kept(ctx, programs_for(ctx, day))
    program = _program(ctx, options)
    home._toolbar(ctx, day, shown=heading(program, day, today), showing=lambda: _showing(ctx, options, program))
    _unknown_cal(ctx, options, program)
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                   f"{ctx.last_day.day}, {ctx.last_day.year}; this day may be incomplete.")
    st.html(f"<style>{home.HOME_CSS}</style>")
    whole = program == WHOLE
    events = (ctx.snap.events if _widen(ctx) else ctx.events) if whole else scoped(ctx, program)
    day_events = ui.on_day(events, day)
    open_conf = program_conflicts(ctx, program)
    # From here on each ski lesson counts once (the sheet's row, not its Salesforce copy).
    shown = ctx.fold_ski(day_events)
    day_live = rules.active(shown)
    items, lead = needs_items(ctx, day, program, events, open_conf)
    pins = fixfirst.pins(items)
    scope_ids = None if whole else set(events["event_id"])

    def needs_part() -> None:
        home_rail.needs_today(ctx, day, items, key="home", program="" if whole else program, lead=lead)

    def the_day() -> None:
        ui.banner_line(day_events, day, PAGE)
        _picture(ctx, program, shown, day, day_live, events, pins=pins)

    def week_part() -> None:
        _this_week(ctx, day, program, open_conf, events)
        home.changed_fold(ctx, day, key="home", scope_ids=scope_ids)

    if program in (SKI, EQ):  # a board wants the full width: Needs you today in two lines above it, This week under it
        home_rail.needs_compact(ctx, day, items, key="home", program=program, lead=lead)
        the_day()
        week_part()
    elif ui.is_phone():  # one column, the problems first: Needs you today, the day, This week
        needs_part()
        the_day()
        week_part()
    elif ui.use_lists():  # a computer with large text (or Lists): the day first, the column under it
        the_day()
        needs_part()
        week_part()
    else:
        left, right = st.columns([2.1, 1], gap="large")
        with left:
            the_day()
        # The column in one holding box (rb_hold_): a click in it redraws it without what's under it jumping.
        with right, st.container(key=home_rail.RAIL_BOX):
            needs_part()
            week_part()
    st.session_state[home.CONF_SETS] = {}
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)  # once: the boards, the Team day, the day's list and Needs you today
    team_day.person_clicked(PAGE)  # ... a Team day name its person's schedule
    home._conflicts_clicked()   # ... and a count of conflicts its conflicts
    home._show_conflicts(ctx, home.home_conflicts(ctx, whole=True) if whole else open_conf)
    ui.show_details(ctx, PAGE)
