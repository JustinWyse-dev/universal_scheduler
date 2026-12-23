"""Home for a program manager and Leadership: one program at a time (owner, Dec 22, 2026: "one at a time with a
very, very clear switcher").

Under the toolbar, one "Program" switcher (a segmented control on a computer, a select box on a phone or with more
than seven choices): a program manager's My programs (with none picked, and for Leadership, every program with lessons
in the week shown, busiest first), then "Whole center". Beside each program, its worst count for the day as a mark, a
number and words ("Equestrian · ✕ 1 needs an instructor", then "!" needs people, then "⚠︎" conflicts; on a phone the
mark and the number, as its select box shows its choice on one line), never the color alone. The title follows the
pick ("Recreation today · Tuesday, December 22").

One program shows its bookings and its staff's (ui.View.scope, as that program's own manager sees them): the tiles,
the day's picture, the rail and the tabs under it. To do stays the role's own. A program opens on its Team day: its
staff as lanes across the day (views/day_panel.team_panel), each bar opening its booking, volunteers counted under it,
never named. Above the lanes, "✕ Needs an instructor:" and each lesson with nobody to teach it (a lesson with nobody
on it has no lane), each opening Details; under them, how many of its people are on time off ("1 on time off": anyone
off all day has no lane), never who or why. Whole center is Home as before this wave: every program, with each program's line under To do, Time
blocks for Leadership and the Timeline for a program manager. FIRST_PICTURE and DEFAULT_PICTURE say which picture a
program opens on: TO CONFIRM with the program managers (owner answer 4a: "lets start with your rec then confirm with
them later"). Phones, and "Show schedules as: Lists", start on the List.

Which program Home opens on (default_program): the one picked on Home earlier in this visit (it stays while you move
between pages, never across visits), else the address's ?cal=, else for a program manager the program Program
schedules last showed, else Whole center for Leadership (and a program manager with none picked) and the first of My
programs for any other program manager. Picking one opens Program schedules on it too.

The rest is home.py's own parts, drawn as home.render draws them (this module's render is a copy of its body for
these two roles, changed only in the title, the switcher, the scope, the picture and the filters).
"""
from __future__ import annotations

import dataclasses
import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import assistant, icons, overview, planning, readiness, rules, rulesettings, todo, ui
from .. import config as C
from .. import needs as needs_mod
from . import day_panel, home

PAGE = home.PAGE  # the same page: every click and Details go through Home's own name
ROLES = ("Program manager", "Leadership")
WHOLE = "Whole center"
KEY = "home_program"   # the Program switcher
VIEW_KEY = "home_view"  # "Show the day as"
TEAM = "Team day"
PICTURES = [TEAM, "Timeline", "Time blocks", "List"]
# TO CONFIRM with the program managers (owner answer 4a, Dec 22, 2026): the picture one program opens on, and a
# program's own where it has one (w12-manager-boards adds the ski and Equestrian boards). The one place to change it.
FIRST_PICTURE = TEAM
DEFAULT_PICTURE: dict[str, str] = {}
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
    as before (Time blocks for Leadership, the Timeline for a program manager); one program its own (DEFAULT_PICTURE),
    else FIRST_PICTURE."""
    if lists:
        return "List"
    if program == WHOLE:
        return "Time blocks" if role == "Leadership" else "Timeline"
    return DEFAULT_PICTURE.get(program, FIRST_PICTURE)


def pictures_for(program: str) -> list[str]:
    return list(home.VIEWS) if program == WHOLE else list(PICTURES)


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
def team_people(ctx: ui.Context, day: date, program: str) -> list[str]:
    """The program's staff (department == program) working that day, in the team panel's order. Never a volunteer."""
    staff = ctx.snap.staff
    dept = dict(zip(staff["staff_id"].astype(str), staff["department"].astype(str)))
    return [s for s in day_panel.team_ids(ctx, day) if dept.get(s) == program]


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


def _team_day(ctx: ui.Context, day: date, program: str, day_live: pd.DataFrame, events: pd.DataFrame) -> None:
    """The program's staff as lanes across the day (day_panel.team_panel), in the day's one box: each bar opens its
    booking, volunteers are counted under it. What its rows can't show is said around them: above, the lessons with
    nobody to teach them (_needs_line); under, how many of its people are on time off. With nobody on its staff
    working, says so for the program, and both lines still show."""
    people = team_people(ctx, day, program)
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


def _filters(ctx: ui.Context, day_live: pd.DataFrame, program: str) -> tuple[set[str], str, bool]:
    """home._filters with this Home's picture control and without the Whole center switch (the Program switcher
    does that): calendars (folded into one button), how to show the day, and "Only what needs attention". Team day
    lists the program's staff, so the calendars and "Only what needs attention" (which pick bookings) are greyed out
    while it shows, and say so."""
    pictures = pictures_for(program)
    team = st.session_state.get(VIEW_KEY) == TEAM
    why = "The Team day lists the program's staff: this applies to the Timeline, Time blocks and the List."
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_filters"):
        pickable = day_live[~day_live["event_type"].isin(ui.TIMELINE_HIDE)]
        counts = ui.calendar_counts(pickable)
        n_cals = len([k for k, n in counts.items() if n])
        n_on = len([k for k in ui.cal_on() if counts.get(k)])
        with st.popover(f"Calendars · {n_on} of {n_cals}", icon=":material/filter_list:", disabled=team,
                        help=why if team else None):
            on = ui.calendar_picker_compact(pickable, key="home_cals")
        view = st.segmented_control(
            "Show the day as", pictures, key=VIEW_KEY, required=True,
            help=("Team day: each person on the program's staff working that day, a row each across the day. "
                  if program != WHOLE else "")
                 + "Timeline: a row per calendar across the day. Time blocks: every program in each of Recreation's "
                   "time blocks, side by side. List: every item as a button you can reach with the Tab key."
        ) or pictures[0]
        focus = st.toggle("Only what needs attention", key="home_focus", disabled=team,
                          help=why if team else "Show only the programs with a conflict or a need (an instructor, "
                                                "staff, a horse or volunteers).")
    return on, view, focus


def _next_day(ctx: ui.Context, events: pd.DataFrame, day: date, open_conf: pd.DataFrame, program: str,
              sets: dict) -> None:
    """The next day's tab: Whole center as home._next_day; one program, its counts as its tiles count them and its
    own line, then a way to open it."""
    if program == WHOLE:
        home._next_day(ctx, events, day, open_conf, _widen(ctx), sets)
        return
    nxt = day + timedelta(days=1)
    rows = overview.program_lines(ctx.snap.events, ctx.statuses, open_conf, nxt, [program],
                                  volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff)
    st.markdown(home.counts_html(home.next_day_tiles(ctx, events, nxt, open_conf), nxt, sets)
                + home.lines_html(rows, nxt, "", sets), unsafe_allow_html=True)
    st.button(f"Open {nxt:%A}", key="home_nextday", on_click=ui.shift_day, args=(1,), icon=":material/arrow_forward:",
              type="tertiary")


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def render(ctx: ui.Context) -> None:
    """home.render's body for a program manager and Leadership, one program at a time."""
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    _forget_another_viewers(ctx)
    options = _with_kept(ctx, programs_for(ctx, day))
    program = _program(ctx, options)
    home._toolbar(ctx, day, shown=heading(program, day, today))
    # Each program's worst count, from every program's conflicts (the program lines Whole center shows).
    every_conf = home.home_conflicts(ctx, whole=True)
    _switcher(ctx, options, todo.program_lines(ctx, day, every_conf, whole=True))
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                   f"{ctx.last_day.day}, {ctx.last_day.year}; this day may be incomplete.")
    whole = program == WHOLE
    events = (ctx.snap.events if _widen(ctx) else ctx.events) if whole else scoped(ctx, program)
    lens = _lens(ctx, program)
    day_events = ui.on_day(events, day)
    open_conf = program_conflicts(ctx, program)
    conflicts = open_conf[open_conf["date"] == day] if not open_conf.empty else open_conf
    attention = ctx.attention
    if not attention.empty:
        attention = attention[(attention["date"] == day) & attention["event_id"].isin(set(day_events["event_id"]))]
    # From here on each ski lesson counts once (the sheet's row, not its Salesforce copy).
    shown = ctx.fold_ski(day_events)
    day_live = rules.active(shown)
    found = needs_mod.open_needs(day_live, day, day, needs_for=ctx.needs_of)  # with a hidden twin's needs
    tiles = home.day_tiles(ctx, day_live, conflicts, found, day, events)
    sets: dict = {}  # the conflicts each count of conflicts on the page opens (home._conflicts_clicked)
    home._styles(tiles)
    home._todo_panel(ctx, rows=home.LEAD_TODO_ROWS if ctx.view.role == "Leadership" and not ui.is_phone()
                     else todo.SHOWN)
    home._offered(ctx)  # in the place right under To do, offers or none (nothing under it moves)
    if whole:
        home._program_lines(ctx, todo.program_lines(ctx, day, open_conf, whole=True), day, sets)
    else:
        st.empty()  # the lines' place: nothing under it moves when Whole center is picked
    home._tiles(tiles, day)
    on, view, focus = _filters(ctx, day_live, program)
    team = view == TEAM and not whole
    if focus and not team:
        ids = set(found["event_id"]) | {i for v in conflicts["event_ids"] for i in v} | set(attention["event_id"])
        shown = shown[shown["event_id"].isin(ids)]
    items = home._items(ctx, conflicts, attention)
    # Only where a ski lesson's Salesforce copy was folded: a Recreation session folding its twin says nothing.
    ski_note = (" Ski lessons come from the ski sheet, each with its instructor; the Salesforce sign-ups for "
                "the same lessons are on the Ski & Snowboard schedule."
                if day_events["event_id"].isin(ctx.ski_duplicates).any() else "")

    phone = ui.is_phone()
    # Leadership's day takes the page's width, so every program's time blocks fit side by side without scrolling;
    # the rail's parts sit side by side under it.
    wide = not phone and ctx.view.role == "Leadership"
    if phone:
        # One column: what needs attention first, then the day, then who's on duty.
        with st.container():
            home._rail_attention(ctx, items, day)
        main, rail = st.container(), st.container()
    elif wide:
        main, rail = st.container(), None
    else:
        main, rail = st.columns([3.1, 1], gap="large")
    with main:
        ui.banner_line(day_events, day, PAGE)
        if team:
            _team_day(ctx, day, program, day_live, events)
        else:
            home._day_view(ctx, view, focus, shown, on, day, ski_note)
        if wide:
            attention_col, duty_col, avail_col = st.columns(3, gap="large")
            with attention_col:
                home._rail_attention(ctx, items, day)
            with duty_col:
                home._rail_duty(lens, day, events, whole and _widen(ctx))
            with avail_col:
                home._rail_availability(ctx)
        more = st.tabs(["Tomorrow" if day == today else "Next day", "Who's working", "Vehicles & rooms"],
                       key="home_more")
        with more[0]:
            _next_day(ctx, events, day, open_conf, program, sets)
        with more[1]:
            home._working(lens, day)
        with more[2]:
            home._resources(ctx, day_live, day)
    if rail is not None:
        with rail:
            if not phone:
                home._rail_attention(ctx, items, day)
            home._rail_duty(lens, day, events, whole and _widen(ctx))
            home._rail_availability(ctx)
    st.session_state[home.CONF_SETS] = sets
    ui.keep_day_in_address(day)
    home._show_more(items, day)
    ui.board_clicks(PAGE)  # once: the Team day, Time blocks grid, Who's working and the counts open Details
    home._conflicts_clicked()   # ... and a count of conflicts its conflicts
    home._show_conflicts(ctx, open_conf)
    ui.show_details(ctx, PAGE)
