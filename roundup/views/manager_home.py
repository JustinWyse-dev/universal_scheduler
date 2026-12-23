"""Home for a program manager and Leadership: one program at a time (owner, Dec 22, 2026: "one at a time with a
very, very clear switcher").

Under the toolbar, one "Program" switcher (a segmented control on a computer, a select box on a phone or with more
than seven choices): a program manager's My programs (with none picked, and for Leadership, every program with lessons
in the week shown, busiest first), then "Whole center". Beside each program, its worst count for the day as a mark, a
number and words ("Equestrian · ✕ 1 needs an instructor", then "!" needs people, then "⚠︎" conflicts; on a phone the
mark and the number, as its select box shows its choice on one line), never the color alone. The title follows the
pick ("Recreation today · Tuesday, December 22").

One program shows its bookings and its staff's (ui.View.scope, as that program's own manager sees them). A program opens
on its Team day: its staff as lanes across the day (views/day_panel.team_panel), each bar opening its booking,
volunteers counted under it, never named; above the lanes, "✕ Needs an instructor:" and each lesson with nobody to
teach it, each opening Details; under them, how many of its people are on time off, never who or why. Ski & Snowboard
opens on the ski Day tab's board and Equestrian on its Day sheet (DEFAULT_PICTURE; owner answer 4b), with links to the
rest of each on Program schedules. FIRST_PICTURE and DEFAULT_PICTURE are TO CONFIRM with the program managers (owner
answer 4a). Phones, and "Show schedules as: Lists", start on the List. Whole center has its own pictures
(CENTER_PICTURES: By program, Time blocks, List) and a rail that starts with Only Leadership decides (_center, a stub
until the center package's board takes its place).

Which program Home opens on (default_program): the one picked on Home earlier in this visit (it stays while you move
between pages, never across visits), else the address's ?cal=, else for a program manager the program Program
schedules last showed, else Whole center for Leadership (and a program manager with none picked) and the first of My
programs for any other program manager. Picking one opens Program schedules on it too.

The day board (Home, round 2, Dec 23, 2026), top to bottom on a computer: the toolbar and the switcher; one chip line
that counts the day ("Recreation today: 6 lessons", then "✕ 1 needs an instructor", "! 3 need people", "⚠︎ 2
conflicts", "? 2 staffing unknown", "✓ 4 ready"; views/chips.py) and filters the picture in place (Only problems,
Show all; the ski board and the Day sheet can't be filtered, so there each count opens its bookings); the calendars and
"Show the day as"; then the day's picture with the week strip under it, beside the rail (views/home_rail.py): Fix
first (roundup/fixfirst.py: numbered, a shift someone can't make, then no instructor, conflicts yours, staff, a horse,
volunteers, with the best fit approved in place), To approve, the Changed slot, On duty. Under both: To do folded one
click away ("All of To do (N)"; unfolded with its all-clear when there is nothing), the shifts offered and the tabs
Who's working, Vehicles & rooms and Availability. On a phone the problems come first: the chips, Fix first, the day,
To approve, the week strip, the Changed slot, On duty, then the rest.

This render is no longer a copy of home.render: it draws home.py's parts it needs and its own.
"""
from __future__ import annotations

import dataclasses
import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import assistant, avail, data, fixfirst, icons, overview, planning, readiness, rules, rulesettings, todo, ui
from .. import config as C
from .. import needs as needs_mod
from . import chips, day_panel, home, home_rail, programs

PAGE = home.PAGE  # the same page: every click and Details go through Home's own name
ROLES = ("Program manager", "Leadership")
WHOLE = "Whole center"
KEY = "home_program"   # the Program switcher
VIEW_KEY = "home_view"  # "Show the day as"
TEAM = "Team day"
PICTURES = [TEAM, "Timeline", "Time blocks", "List"]
# Whole center's pictures (the center package's board takes "By program" over, W2): every program's day by calendar,
# Recreation's time blocks, or the List.
BY_PROGRAM = "By program"
CENTER_PICTURES = [BY_PROGRAM, "Time blocks", "List"]
SKI, EQ = "Ski & Snowboard", "Equestrian"
SKI_BOARD, DAY_SHEET = "Ski board", "Day sheet"
# A program with a board of its own (Program schedules' ski Day tab, Equestrian's Day sheet): it comes first among
# that program's pictures (owner answer 4b, Dec 22, 2026: the ski and Equestrian managers land on their own boards).
BOARDS = {SKI: SKI_BOARD, EQ: DAY_SHEET}
# Pictures that show the program's own day rather than its bookings: the calendars and "Only what needs attention"
# don't apply to them.
OWN_PICTURES = (TEAM, SKI_BOARD, DAY_SHEET)
# TO CONFIRM with the program managers (owner answer 4a, Dec 22, 2026): the picture one program opens on, and a
# program's own where it has one. The one place to change it.
FIRST_PICTURE = TEAM
DEFAULT_PICTURE: dict[str, str] = {SKI: SKI_BOARD, EQ: DAY_SHEET}
# Under a board, the ways to the rest of it on Program schedules: (words, calendar, tab, managers only).
BOARD_LINKS = {SKI: (("Ski & Snowboard on Program schedules", "ski", "day", False), ("Audit", "ski", "audit", True)),
               EQ: (("Horses", "equestrian", "horses", False), ("Week", "equestrian", "week", False))}
# Each program's worst count beside its name, in the order every card says it: a missing instructor first.
WORST = ("no_instructor", "need_people", "conflicts")
_WORDS = {key: (one, many) for key, one, many in overview.PART_WORDS}
# A segmented control while its choices fit a row or two; more (Leadership in a busy week), and a phone, a select box.
MOST_SEGMENTS = 7
SWITCH_HELP = ("Pick one program to see its day: its bookings and its staff. Beside each, the day's worst problem "
               "and how many: ✕ lessons that need an instructor, ! bookings that need people, ⚠︎ conflicts. Whole "
               "center shows every program at once.")
_CAL_DEPTS = {cal: dept for dept, cal in C.DEPARTMENT_CALENDARS.items()}
_WHO = "_rb_home_who"      # whose Home the program was picked on (another "View as" starts on its own default)
_SHOWN = "_rb_home_shown"  # the program the day's picture was last set for


# ---------------------------------------------------------------------------
# The switcher (pure parts first)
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


def label_for(program: str, lines: list[dict], short: bool = False) -> str:
    """A choice's words: the program's name, then its worst count for the day shown as a mark, a number and the
    program line's own words (overview.PART_WORDS): "Equestrian · ✕ 1 needs an instructor", "Recreation · ! 2 need
    people", "Adventure · ⚠︎ 1 conflict". From Home's program lines (todo.program_lines): a missing instructor first,
    then needs people, then conflicts. A program with nothing wrong is its name alone, and Whole center never has a
    count. The "·" never starts a line, and the mark keeps its number.

    `short` (a phone's select box, whose chosen value is one line that can't wrap: the words would be cut off at its
    edge): the mark and the number only, "Equestrian · ✕ 1"; the Help beside it says what each mark means, and the
    tiles under it say the same counts in words."""
    if program == WHOLE:
        return WHOLE
    row = next((r for r in lines if r.get("program") == program), None)
    for key in WORST if row else ():
        n = int(row.get(key) or 0)
        if n:
            words = "" if short else f" {_WORDS[key][0 if n == 1 else 1]}"
            return f"{program}{ui.NBSP}· {home.PART_MARKS[key]}{ui.NBSP}{n}{words}"
    return program


def default_program(ctx: ui.Context, options: list[str]) -> str:
    """Which program Home opens on: the one picked here in this visit while it's still a choice; else the address's
    ?cal=, or for a program manager with My programs the program Program schedules last showed (session "prog_cal"),
    when it names a choice; else Whole center for Leadership and a program manager with none picked, and the first of
    My programs for any other program manager. (Program schedules opens on Ski & Snowboard for a role with no program
    of its own, so Leadership's Home doesn't follow it there.)"""
    picked = st.session_state.get(KEY)
    if picked in options:
        return picked
    asked = _CAL_DEPTS.get(str(st.query_params.get("cal") or ""))
    if asked in options:
        return asked
    mine = [p for p in ctx.view.programs if p in options]
    if mine:
        last = _CAL_DEPTS.get(str(st.session_state.get("prog_cal") or ""))
        return last if last in options and last != WHOLE else mine[0]
    return WHOLE


def _with_kept(ctx: ui.Context, options: list[str]) -> list[str]:
    """The choices, keeping the program picked here when the week shown has no lessons for it (Leadership moving a
    day on): it stays picked, so nothing jumps to Whole center. (My programs are always the choices.)"""
    kept = st.session_state.get(KEY)
    if not ctx.view.programs and kept and kept not in options and kept in C.DEPARTMENTS:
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


def default_picture(program: str, role: str, lists: bool = False) -> str:
    """The day's picture a program opens on: the List on a phone or with "Show schedules as: Lists"; Whole center
    By program, for both roles; one program its own (DEFAULT_PICTURE), else FIRST_PICTURE."""
    if lists:
        return "List"
    if program == WHOLE:
        return BY_PROGRAM
    return DEFAULT_PICTURE.get(program, FIRST_PICTURE)


def pictures_for(program: str) -> list[str]:
    """How a program's day may be shown: its own board first where it has one (BOARDS), then the Team day,
    the Timeline, Time blocks and the List; Whole center By program, Time blocks and the List (CENTER_PICTURES)."""
    if program == WHOLE:
        return list(CENTER_PICTURES)
    return [BOARDS[program], *PICTURES] if program in BOARDS else list(PICTURES)


def _picked(viewer: str, role: str, lists: bool) -> None:
    """The switcher's change: Program schedules opens on the same program (programs._current_cal), and the day
    opens on the program's own picture."""
    program = st.session_state.get(KEY)
    cal = C.DEPARTMENT_CALENDARS.get(program or "")
    if cal:
        st.session_state["prog_cal"] = cal
        st.session_state["_prog_role"] = viewer
    if program:
        st.session_state[VIEW_KEY] = default_picture(program, role, lists)
        st.session_state[_SHOWN] = program


_PICK_ARGS = "_rb_home_pick_args"  # what _picked needs, kept for open_program (a scoreboard's click, W2)


def open_program(name: str) -> None:
    """A program's name clicked somewhere on Home (the center's scoreboard): pick it in the switcher, and then what
    a pick does (_picked: Program schedules opens on it too, and the day on its own picture). A callback."""
    st.session_state[KEY] = name
    viewer, role, lists = st.session_state.get(_PICK_ARGS) or ("", "", False)
    _picked(viewer, role, lists)


def _program(ctx: ui.Context, options: list[str]) -> str:
    """The program on screen, set before anything is drawn (the title and the tiles depend on it), and the day's
    picture for it: a new program opens on its own picture."""
    program = default_program(ctx, options)
    if st.session_state.get(KEY) != program:
        st.session_state[KEY] = program
    pictures = pictures_for(program)
    if st.session_state.get(VIEW_KEY) not in pictures or st.session_state.get(_SHOWN, program) != program:
        st.session_state[VIEW_KEY] = default_picture(program, ctx.view.role, ui.use_lists())
    st.session_state[_SHOWN] = program
    return program


def as_select_box(options: list[str], phone: bool) -> bool:
    """The switcher is a select box on a phone, and with more than MOST_SEGMENTS choices; else a segmented control."""
    return phone or len(options) > MOST_SEGMENTS


def _switcher(ctx: ui.Context, options: list[str], lines: list[dict]) -> None:
    """The Program switcher, on its own row under the toolbar: one track that wraps between its choices (never a
    bar torn in two) on a computer, a select box on a phone or with more than MOST_SEGMENTS choices. Its label always
    shows. It stays picked while you move between pages (persist_state), never across visits."""
    args = (_programs_viewer(ctx), ctx.view.role, ui.use_lists())
    phone = ui.is_phone()
    with st.container(key="home_program_row"):
        if as_select_box(options, phone):
            st.selectbox("Program", options, key=KEY, format_func=lambda p: label_for(p, lines, short=phone),
                         help=SWITCH_HELP, on_change=_picked, args=args, persist_state="session")
        else:
            st.segmented_control("Program", options, key=KEY, required=True, format_func=lambda p: label_for(p, lines),
                                 help=SWITCH_HELP, on_change=_picked, args=args, persist_state="session")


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
    keep = [program in rulesettings.hit_departments(v, ctx.by_id, ctx.snap.staff) for v in found.to_dict("records")]
    return found[keep]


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
    return sorted(found, key=lambda s: s not in first)  # a stable sort: each part keeps its order


def program_volunteers(ctx: ui.Context, day: date, program: str) -> int:
    """How many volunteers are on the program's bookings that day (listed on one, or a spot picked up in Roundup):
    counted, never named."""
    evs = rules.active(ui.on_day(ctx.snap.events, day))
    evs = evs[evs["department"] == program] if not evs.empty else evs
    vols = ctx.volunteer_ids
    found = {str(s) for staff in evs["staff"] for s in staff if str(s) in vols} if not evs.empty else set()
    found |= {s for e in evs.to_dict("records") for s in planning.volunteers_added(e)} if not evs.empty else set()
    return len(found)


NEEDS_HEAD = f"{readiness.ICONS[readiness.NO_INSTRUCTOR]} Needs an instructor:"
NEED_KEY = "home-need-"  # a lesson's button on that line: NEED_KEY + its event id


def no_instructor(ctx: ui.Context, day_live: pd.DataFrame) -> list[dict]:
    """The lessons on a program's day with nobody to teach them, by start time: of its bookings that day, each once
    (ctx.fold_ski), the ones the program lines count as lessons (overview.is_lesson) whose status is No instructor
    (ctx.statuses: a row that folds a twin in has the more cautious of the two). The Team day's rows can't show them:
    a lesson with nobody on it has no row."""
    if day_live.empty:
        return []
    found = [e for e in day_live.sort_values(["start", "title"]).to_dict("records") if overview.is_lesson(e)]
    return [e for e in found if (s := ctx.status(e)).applies and s.key == readiness.NO_INSTRUCTOR]


def off_count(ctx: ui.Context, day: date, program: str, events: pd.DataFrame) -> int:
    """How many of the program's people are off that day, as the rail's Time off counts them (home.duty_off over the
    program's bookings: time off on the shared calendars or approved in Roundup, and a booking's away mark). The
    Team day's rows leave out anyone off all day. Counted, never named, never why."""
    return len(home.duty_off(_lens(ctx, program), day, events))


def off_words(n: int) -> str:
    """Under the Team day's rows: "1 on time off", "2 on time off" (as under the No instructor tile); none, nothing."""
    return f"{n} on time off" if n else ""


def _needs_line(lessons: list[dict]) -> None:
    """Above the Team day's rows: "✕ Needs an instructor:", then each lesson with nobody to teach it ("10:00 AM
    Adaptive Climbing"), a button that opens it in Details (with Details' own icon, as on the rail). A time never
    splits from its AM or PM."""
    if not lessons:
        return
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_team_needs"):
        st.markdown(f"<span class='rb-pl-head'>{html.escape(NEEDS_HEAD)}</span>", unsafe_allow_html=True,
                    width="content")
        for ev in lessons:
            words = ui.keep_together(f"{rules.fmt_time(pd.Timestamp(ev['start']))} {ev['title']}")
            key = f"{NEED_KEY}{ev['event_id']}"
            st.button(ui._md(words), key=key, type="tertiary", width="content", icon=":material/open_in_new:",
                      on_click=ui.open_details, args=([ev["event_id"]], PAGE, str(ev["title"])))
            ui.name_button(key, f"Needs an instructor: {words}")


def _team_day(ctx: ui.Context, day: date, program: str, day_live: pd.DataFrame, events: pd.DataFrame, *,
              only: frozenset | None = None, pins: dict | None = None) -> None:
    """The program's staff as lanes across the day (day_panel.team_panel), in the day's one box: each bar opens its
    booking, volunteers are counted under it. What its rows can't show is said around them: above, the lessons with
    nobody to teach them (_needs_line); under, how many of its people are on time off. With nobody on its staff
    working, says so for the program, and both lines still show. `only` (the chips' pick) and `pins` (Fix first's
    numbers) are for the lanes that take this body's place (team_day.draw, the lead's W1); unused here."""
    people = team_people(ctx, day, program, day_live)
    n = program_volunteers(ctx, day, program)
    off = off_words(off_count(ctx, day, program, events))
    with st.container(key=home.DAY_BOX):
        _needs_line(no_instructor(ctx, day_live))
        if people:
            day_panel.team_panel(ctx, day, key="home", ids=people, volunteers=n)
        else:
            words = " ".join(x for x in (f"Nobody on the {program} staff has time on the shared calendars on "
                                         f"{day:%a %b} {day.day}.", assistant.volunteers_line(n)) if x)
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('people')}<span>{home._words(words)}</span></div>",
                        unsafe_allow_html=True)
        if off:
            st.markdown(f"<p class='rb-pline rb-muted rb-team-off'>{icons.icon('unavailable')} {home._words(off)}</p>",
                        unsafe_allow_html=True)


BOARD_HELP = {SKI: "Ski board: the ski sheet's day, as on Program schedules, with what it is short of. ",
              EQ: "Day sheet: the Equestrian session sheet's day, as on Program schedules. "}


def _filters(ctx: ui.Context, day_live: pd.DataFrame, program: str) -> tuple[set[str], str]:
    """home._filters with this Home's picture control, without the Whole center switch (the Program switcher does
    that) and without "Only what needs attention" (the chips do that): the calendars (folded into one button) and how
    to show the day. Team day lists the program's staff, so the calendars (which pick bookings) are greyed out while it
    shows, and say so."""
    pictures = pictures_for(program)
    picture = st.session_state.get(VIEW_KEY)
    team = picture in OWN_PICTURES and program != WHOLE
    why = ("The Team day lists the program's staff: this applies to the Timeline, Time blocks and the List."
           if picture == TEAM else
           f"The {picture} shows the program's own day: this applies to the Timeline, Time blocks and the List.")
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_filters"):
        pickable = day_live[~day_live["event_type"].isin(ui.TIMELINE_HIDE)]
        counts = ui.calendar_counts(pickable)
        n_cals = len([k for k, n in counts.items() if n])
        n_on = len([k for k in ui.cal_on() if counts.get(k)])
        with st.popover(f"Calendars · {n_on} of {n_cals}", icon=":material/filter_list:", disabled=team,
                        help=why if team else None):
            on = ui.calendar_picker_compact(pickable, key="home_cals")
        center = program == WHOLE
        view = st.segmented_control(
            "Show the day as", pictures, key=VIEW_KEY, required=True,
            help=(BOARD_HELP.get(program, "")
                  + ("Team day: each person on the program's staff working that day, a row each across the day. "
                     if not center else "")
                  + ("By program: a row per calendar across the day. " if center else
                     "Timeline: a row per calendar across the day. ")
                  + "Time blocks: every program in each of Recreation's time blocks, side by side. List: every item "
                    "as a button you can reach with the Tab key.")
        ) or pictures[0]
    return on, view


def _board(ctx: ui.Context, day: date, program: str, view: str) -> None:
    """A program's own board in the day's one box: the ski Day tab's board (what the day and the next are short
    of, then the sheet's lessons) or Equestrian's Day sheet, as Program schedules draws them; each lesson opens its
    Details on Home (ui.board_clicks), and the ski strips' counts open theirs. Under it, the ways to the rest of it
    on Program schedules, each naming the program (cal=) and its tab, so they open there whatever was open last."""
    with st.container(key=home.DAY_BOX):
        if view == SKI_BOARD:
            programs.ski_day_board(ctx, day, page=PAGE, key="home")
        else:
            programs.eq_day_sheet(ctx, day)
    links = [(words, cal, tab) for words, cal, tab, managers in BOARD_LINKS.get(program, ())
             if not managers or programs._manages(ctx)]
    page = ui.PAGES.get("programs")
    if links and page is not None:
        with st.container(horizontal=True, vertical_alignment="center", gap="medium", key="home_board_links"):
            for words, cal, tab in links:
                st.page_link(page, label=words, icon=":material/arrow_forward:", width="content",
                             query_params={"cal": cal, "tab": tab})


def _picture(ctx: ui.Context, view: str, program: str, shown: pd.DataFrame, on, day: date, day_live: pd.DataFrame,
             events: pd.DataFrame, ski_note: str, *, only: frozenset | None = None, pins: dict | None = None) -> None:
    """The day as picked: a program's board, its Team day, or home._day_view's Timeline, Time blocks or List (By
    program is the Timeline until the center's board, W2). The chips' pick (`only`) leaves only its bookings on the
    Timeline, Time blocks and the List; when it leaves none, says so with Show all."""
    if program != WHOLE and view in (SKI_BOARD, DAY_SHEET):
        _board(ctx, day, program, view)
    elif program != WHOLE and view == TEAM:
        _team_day(ctx, day, program, day_live, events, only=only, pins=pins)
    else:
        if only is not None:
            shown = shown[shown["event_id"].isin(only)]
            if shown.empty:
                with st.container(key=home.DAY_BOX):
                    chips.nothing_matches()
                return
        home._day_view(ctx, "Timeline" if view == BY_PROGRAM else view, False, shown, on, day, ski_note)


# ---------------------------------------------------------------------------
# The week strip
# ---------------------------------------------------------------------------
WEEK_CACHE = "_rb_week_strip"  # one entry: the week last worked out and what it gave
WEEK_KEY = "home_wk_"          # a day's button: WEEK_KEY + its place in the week (0 is Monday)
WEEK_LEGEND = (f"{home.PART_MARKS['no_instructor']} needs an instructor · {home.PART_MARKS['need_people']} needs "
               f"people · {home.PART_MARKS['conflicts']} conflicts")


def week_rows(ctx: ui.Context, day: date, program: str, violations: pd.DataFrame) -> list[dict]:
    """The program's week, Monday to Sunday around `day` (overview.week: each day its program lines summed; Whole
    center every program). Worked out once for each picture of the data, program and week, and kept as one entry
    (WEEK_CACHE), so moving a day inside the week, or any other click, doesn't work it out seven times again."""
    monday = day - timedelta(days=day.weekday())
    key = (ctx.plans_key, getattr(ctx.snap, "refreshed_at", ""), id(ctx.snap.events), ui.today(ctx).isoformat(),
           ctx.view.role, tuple(ctx.view.programs), program, monday.isoformat())
    kept = st.session_state.get(WEEK_CACHE)
    if kept and kept[0] == key:
        return kept[1]
    rows = overview.week(ctx.snap.events, ctx.statuses, violations, monday,
                         programs=None if program == WHOLE else [program], volunteer_ids=ctx.volunteer_ids,
                         staff=ctx.snap.staff)
    st.session_state[WEEK_CACHE] = (key, rows)
    return rows


def _week_css(shown: int) -> str:
    """The day shown in navy (the heading color) and bold, never orange; the others in the link color."""
    return ("<style>p.rb-week-key { margin:0 0 .5rem 0; font-size:.9rem; }"
            f".st-key-{WEEK_KEY}{shown} button p {{ color:var(--rb-heading); font-weight:700; }}"
            f".st-key-{WEEK_KEY}{shown} button {{ text-decoration:underline; text-underline-offset:.25em; }}"
            "</style>")


def _week_strip(ctx: ui.Context, day: date, program: str, violations: pd.DataFrame) -> None:
    """Under the switcher: the program's week, one button a day that opens it ("Thu 24 · ✕ 1 · ⚠︎ 2", "Fri 25 · ✓ All
    ready", "Sat 26 · No lessons"), wrapping between days and never inside one; a key line under it, and one line
    when the week runs past where Roundup's copy of the data stops. Each button is keyed by its place in the week, so
    a new week redraws the same buttons."""
    rows = week_rows(ctx, day, program, violations)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_week_strip"):
        for i, row in enumerate(rows):
            short, spoken = overview.week_day_words(row)
            key = f"{WEEK_KEY}{i}"
            st.button(ui._md(short.replace(" ", ui.NBSP)), key=key, type="tertiary", width="content",
                      on_click=ui.set_day, args=(row["day"],))
            ui.name_button(key, spoken + (" (the day shown)" if row["day"] == day else ""))
    last = rows[-1]["day"]
    depts = None if program == WHOLE else [program]
    stops = data.where_data_stops(ctx.snap, needs_mod.sources_for(needs_mod.NEEDS_SOURCES, depts), last)
    shown = next((i for i, r in enumerate(rows) if r["day"] == day), -1)
    st.markdown(_week_css(shown) + f"<p class='rb-week-key rb-muted'>{html.escape(WEEK_LEGEND)}"
                + (f" {html.escape(stops)}" if stops else "") + "</p>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _changed(ctx: ui.Context, day: date, scope_ids: set[str] | None) -> None:
    """The rail's Changed slot: "Your changes today (N)" (home._rail_changes) until Changed since you looked takes
    its place (the lead's W5: changed.changed_since(ctx, day, key='home', scope_ids=scope_ids))."""
    home._rail_changes(ctx)


def _duty(ctx: ui.Context, lens: ui.Context, day: date, events: pd.DataFrame, whole: bool) -> None:
    home._rail_duty(lens, day, events, whole and _widen(ctx))


def _availability_tab(ctx: ui.Context) -> None:
    """The Availability tab: how open requests are going and what waits for a yes (home._rail_availability), or one
    line saying there is nothing, so the tab is never blank."""
    reqs = ctx.plans.availability_requests
    has_open = reqs is not None and not reqs.empty and bool((reqs["status"] == "open").any())
    if has_open or avail.to_approve(home._waiting(ctx)):
        home._rail_availability(ctx)
        return
    st.markdown(f"<p class='rb-muted'>{icons.icon('available')} No availability requests are open, and no answers "
                "are waiting.</p>", unsafe_allow_html=True)
    if ui.PAGES.get("team") is not None:
        st.page_link(ui.PAGES["team"], label="Team availability", icon=":material/arrow_forward:")


def _todo_fold(ctx: ui.Context, found: list) -> None:
    """To do, one click away: "All of To do (N)" folded, its short form inside (todo.SHOWN rows, then Show all).
    With nothing to do, its all-clear (and the napping barn cat) shows unfolded."""
    if found:
        with st.expander(f"All of To do ({len(found)})", expanded=False, icon=":material/checklist:"):
            home._todo_panel(ctx, found, rows=todo.SHOWN)
    else:
        home._todo_panel(ctx, found)


def _under(ctx: ui.Context, lens: ui.Context, day: date, day_live: pd.DataFrame, found: list) -> None:
    """Under the day: To do (folded), the shifts offered, then Who's working, Vehicles & rooms and Availability in
    tabs."""
    _todo_fold(ctx, found)
    home._offered(ctx)  # in the place right under To do, offers or none (nothing under it moves)
    more = st.tabs(["Who's working", "Vehicles & rooms", "Availability"], key="home_more")
    with more[0]:
        home._working(lens, day)
    with more[1]:
        home._resources(ctx, day_live, day)
    with more[2]:
        _availability_tab(ctx)


def _center(ctx: ui.Context, day: date, today: date, *, events: pd.DataFrame, rail, only: frozenset | None,
            open_conf: pd.DataFrame, sets: dict) -> None:
    """Whole center's day (a stub until the center package's board takes its place, the lead's W2): the calendars and
    "Show the day as" (CENTER_PICTURES), the day by program (the Timeline), Time blocks or the List with `rail` beside
    it (under it on a phone, the rail first), the week strip under the day, then each program's line."""
    day_events = ui.on_day(events, day)
    shown = ctx.fold_ski(day_events)
    day_live = rules.active(shown)
    ski_note = (" Ski lessons come from the ski sheet, each with its instructor; the Salesforce sign-ups for "
                "the same lessons are on the Ski & Snowboard schedule."
                if day_events["event_id"].isin(ctx.ski_duplicates).any() else "")
    if st.session_state.get(VIEW_KEY) not in CENTER_PICTURES:
        st.session_state[VIEW_KEY] = default_picture(WHOLE, ctx.view.role, ui.use_lists())
    on, view = _filters(ctx, day_live, WHOLE)
    if ui.is_phone():
        rail()
        ui.banner_line(day_events, day, PAGE)
        _picture(ctx, view, WHOLE, shown, on, day, day_live, events, ski_note, only=only)
        _week_strip(ctx, day, WHOLE, open_conf)
    else:
        left, right = st.columns([2.2, 1], gap="large")
        with left:
            ui.banner_line(day_events, day, PAGE)
            _picture(ctx, view, WHOLE, shown, on, day, day_live, events, ski_note, only=only)
            _week_strip(ctx, day, WHOLE, open_conf)
        with right:
            rail()
    home._program_lines(ctx, todo.program_lines(ctx, day, open_conf, whole=True), day, sets)


def chip_row(ctx: ui.Context, program: str, day: date, open_conf: pd.DataFrame) -> dict:
    """The chips' counts: one program's line for the day (overview.program_lines, as the switcher counts it), or for
    Whole center every program's lines summed (chips.summed)."""
    if program == WHOLE:
        return chips.summed(todo.program_lines(ctx, day, open_conf, whole=True))
    rows = overview.program_lines(ctx.snap.events, ctx.statuses, open_conf, day, [program],
                                  volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff)
    return rows[0] if rows else chips.summed([], program)


def render(ctx: ui.Context) -> None:
    """A program manager's and Leadership's Home: the day board (the Dec 22 benchmark). The toolbar and the switcher,
    the chip line that filters the day, the calendars and "Show the day as", then the day's picture with the week strip
    under it and the rail beside it (Fix first, To approve, the Changed slot, On duty), then To do one click away, the
    shifts offered and the tabs. Whole center: the chips summed, then its own day and rail (_center). On a phone the
    problems come first: chips, Fix first, the day, To approve, the week strip, then the rest."""
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    _forget_another_viewers(ctx)
    options = _with_kept(ctx, programs_for(ctx, day))
    program = _program(ctx, options)
    st.session_state[_PICK_ARGS] = (_programs_viewer(ctx), ctx.view.role, ui.use_lists())
    home._toolbar(ctx, day, shown=heading(program, day, today))
    # Each program's worst count, from every program's conflicts (the program lines Whole center shows).
    every_conf = home.home_conflicts(ctx, whole=True)
    _switcher(ctx, options, todo.program_lines(ctx, day, every_conf, whole=True))
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                   f"{ctx.last_day.day}, {ctx.last_day.year}; this day may be incomplete.")
    st.html(f"<style>{home.HOME_CSS}</style>")  # the program lines' and counts' looks
    whole = program == WHOLE
    events = (ctx.snap.events if _widen(ctx) else ctx.events) if whole else scoped(ctx, program)
    lens = _lens(ctx, program)
    day_events = ui.on_day(events, day)
    open_conf = program_conflicts(ctx, program)
    # From here on each ski lesson counts once (the sheet's row, not its Salesforce copy).
    shown = ctx.fold_ski(day_events)
    day_live = rules.active(shown)
    sets: dict = {}  # the conflicts each count of conflicts on the page opens (home._conflicts_clicked)
    phone = ui.is_phone()
    view = st.session_state.get(VIEW_KEY)
    # The ski board and the Day sheet can't be filtered: their counts open what they count instead.
    filterable = whole or view not in (SKI_BOARD, DAY_SHEET)
    only = chips.line(ctx, chip_row(ctx, program, day, open_conf), day=day, today=today, key="home_chips",
                      filter=filterable)

    found = todo.items(ctx, dismissed=ui.dismissed())  # once: To do's fold and Only Leadership decides
    if whole:
        def rail() -> None:
            home_rail.only_leadership(ctx, key="home", found=found)
            home_rail.to_approve(ctx, key="home")
            _changed(ctx, day, None)
            _duty(ctx, lens, day, events, whole)

        _center(ctx, day, today, events=events, rail=rail, only=only, open_conf=open_conf, sets=sets)
        _under(ctx, lens, day, day_live, found)
    else:
        items = fixfirst.items(ctx, day, scope=fixfirst.PROGRAM, program=program, events=events)
        pins = fixfirst.pins(items)
        nxt = overview.program_lines(ctx.snap.events, ctx.statuses, open_conf, day + timedelta(days=1), [program],
                                     volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff)
        tomorrow = nxt[0] if nxt else None
        scope_ids = set(events["event_id"])
        # Only where a ski lesson's Salesforce copy was folded: a Recreation session folding its twin says nothing.
        ski_note = (" Ski lessons come from the ski sheet, each with its instructor; the Salesforce sign-ups for "
                    "the same lessons are on the Ski & Snowboard schedule."
                    if day_events["event_id"].isin(ctx.ski_duplicates).any() else "")

        def fix_first() -> None:
            home_rail.fix_first(ctx, day, items, key="home", tomorrow=tomorrow, program=program)

        def the_day() -> None:
            on, view_ = _filters(ctx, day_live, program)
            ui.banner_line(day_events, day, PAGE)
            _picture(ctx, view_, program, shown, on, day, day_live, events, ski_note, only=only, pins=pins)

        if phone:
            fix_first()
            the_day()
            home_rail.to_approve(ctx, key="home")
            _week_strip(ctx, day, program, open_conf)
            _changed(ctx, day, scope_ids)
            _duty(ctx, lens, day, events, whole)
        else:
            on, view = _filters(ctx, day_live, program)
            left, right = st.columns([2.1, 1], gap="large")
            with left:
                ui.banner_line(day_events, day, PAGE)
                _picture(ctx, view, program, shown, on, day, day_live, events, ski_note, only=only, pins=pins)
                _week_strip(ctx, day, program, open_conf)
            with right:
                fix_first()
                home_rail.to_approve(ctx, key="home")
                _changed(ctx, day, scope_ids)
                _duty(ctx, lens, day, events, whole)
        _under(ctx, lens, day, day_live, found)
    st.session_state[home.CONF_SETS] = sets
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)  # once: the boards, the Team day, Time blocks grid, Fix first, Who's working and the counts
    home._conflicts_clicked()   # ... and a count of conflicts its conflicts
    home._show_conflicts(ctx, open_conf)
    ui.show_details(ctx, PAGE)
