"""Home for a program manager and Leadership: one program at a time (owner, Dec 22, 2026: "one at a time with a
very, very clear switcher").

Under the toolbar, one "Program" switcher (a segmented control on a computer, a select box on a phone or with more
than seven choices): a program manager's My programs (with none picked, and for Leadership, every program with lessons
in the week shown, busiest first), then "Whole center". Beside each program, its worst count for the day as a mark, a
number and words ("Equestrian · ✕ 1 needs an instructor", then "!" needs people, then "⚠︎" conflicts; on a phone the
mark and the number, as its select box shows its choice on one line), never the color alone. The title follows the
pick ("Recreation today · Tuesday, December 22").

One program shows its bookings and its staff's (ui.View.scope, as that program's own manager sees them). A program opens
on its Team day (views/team_day.py): the "Open" row first (lessons nobody teaches, ✕ red, then shifts short of staff
and horse needs, ! orange), then its staff as lanes across the day (each name opening Someone's schedule on that person
and day, with their role, level and the week's hours bar), at most ten before "N more working today · Show";
volunteers counted under it as seats, never named, and how many of its people are on time off, never who or why. Ski &
Snowboard opens on the ski Day tab's board and Equestrian on its Day sheet (DEFAULT_PICTURE; owner answer 4b), with
links to the tabs of each on Program schedules this viewer can open. FIRST_PICTURE and DEFAULT_PICTURE are TO CONFIRM
with the program managers (owner answer 4a). Phones, and "Show schedules as: Lists", start on the List. Whole center
is the center board (views/center_home.py: Programs today, worst first, with its Other and Whole center rows, then the
day By program, Time blocks or List, and the next 14 days), with a rail that starts with Only Leadership decides;
Leadership opens it with the problems picked in the chips (Show all is one click).

Which program Home opens on (default_program): the one picked on Home earlier in this visit (it stays while you move
between pages, never across visits), else the address's ?cal=, else for a program manager the program Program
schedules last showed, else Whole center for Leadership (and a program manager with none picked) and the first of My
programs for any other program manager. Picking one opens Program schedules on it too, and so does a program's name
on the center board's scoreboard (open_program), which keeps it a choice in the switcher while it is picked.

The day board (Home, round 2, Dec 23, 2026; the one design, Wave 16), top to bottom on a computer: the toolbar and the
switcher (a ?cal= naming no program this viewer can pick says so, with "Did you mean …?" when one is close); one chip
line that counts the day ("Recreation today: 6 lessons", then "✕ 1 needs an instructor", "! 3 need people", "⚠︎ 2
with a conflict" (bookings, as the picture shows them), "? 2 staffing unknown", "✓ 4 ready", a zero quiet after them;
views/chips.py) and filters the picture in place (Only problems, Show all; the ski board and the Day sheet can't be
filtered, so there each count opens its bookings); the calendars and "Show the day as"; then the day's picture with
the week strip under it (each day its worst count in words, "Thu 24 · ✕ 1 needs an instructor"), beside the rail
(views/home_rail.py): Fix first (roundup/fixfirst.py: numbered, the best fit with role, level and an hours bar, Fill
this booking, a save settled in place, conflicts decided in Home's pop-up), To approve, Changed since you looked
(views/changed.py), On duty. Under both: To do folded one click away ("All of To do (N)"; unfolded with its all-clear
when there is nothing), the shifts offered, then quiet links with counts to Vehicles & rooms and Team availability
(Whole center keeps Who's working above them). On a phone: the switcher, the week's seven day buttons (wrapping
between days), the chips with their words (wrapping between chips), Fix first (the problems first), then the day (its
calendars and picture in one "Filters (N on)" pop-over), then To approve, Changed since you looked, On duty and the rest.

This render is no longer a copy of home.render: it draws home.py's parts it needs and its own.
"""
from __future__ import annotations

import dataclasses
import difflib
import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import avail, counts, data, fixfirst, icons, overview, planning, readiness, rules, todo, ui
from .. import config as C
from .. import needs as needs_mod
from . import center_home, changed, chips, day_panel, home, home_rail, programs, team_day

PAGE = home.PAGE  # the same page: every click and Details go through Home's own name
ROLES = ("Program manager", "Leadership")
WHOLE = "Whole center"
KEY = "home_program"   # the Program switcher
VIEW_KEY = "home_view"  # "Show the day as"
TEAM = "Team day"
PICTURES = [TEAM, "Timeline", "Time blocks", "List"]
# Whole center's pictures (the center board's, views/center_home.py): every program's day a row each, Recreation's
# time blocks, or the List.
BY_PROGRAM = center_home.BY_PROGRAM
CENTER_PICTURES = center_home.PICTURES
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
MOST_SEGMENTS = 8
SWITCH_HELP = ("Pick one program to see its day: its bookings and its staff. Beside each, the day's worst problem "
               "and how many: ✕ lessons that need an instructor, ! bookings that need people, ⚠︎ conflicts. Whole "
               "center shows every program at once.")
_CAL_DEPTS = {cal: dept for dept, cal in C.DEPARTMENT_CALENDARS.items()}
_WHO = "_rb_home_who"      # whose Home the program was picked on (another "View as" starts on its own default)
_SHOWN = "_rb_home_shown"  # the program the day's picture was last set for
_PICKED_HERE = "_rb_home_picked"  # a program was picked on Home in this visit (an unknown ?cal= stops saying so)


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
    """The choices, keeping the program picked here when it isn't one of them: Leadership moving a day on into a
    week with no lessons for it, or a program opened from Whole center's scoreboard that isn't in My programs. It stays
    picked, so nothing jumps to Whole center, until another program is picked."""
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
    st.session_state[_PICKED_HERE] = True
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


SEGMENTS_REM = 50.0  # about the room the switcher's one row has at 1366 px beside the menu, in rem (the text size's)


def segments_rem(labels: list[str]) -> float:
    """About how wide a segmented control with these labels is, in rem: each character, each segment's padding."""
    return round(sum(len(t) * .55 + 1.8 for t in labels), 1)


def as_select_box(options: list[str], phone: bool, labels: list[str] | None = None) -> bool:
    """The switcher is a select box on a phone, with more than MOST_SEGMENTS choices, and when its choices' words
    (`labels`) wouldn't fit one row (SEGMENTS_REM): a segmented control never wraps to a second row."""
    return phone or len(options) > MOST_SEGMENTS or (labels is not None and segments_rem(labels) > SEGMENTS_REM)


def _switcher(ctx: ui.Context, options: list[str], lines: list[dict]) -> None:
    """The Program switcher, on its own row under the toolbar: one track that wraps between its choices (never a
    bar torn in two) on a computer, a select box on a phone or with more than MOST_SEGMENTS choices. Its label always
    shows. It stays picked while you move between pages (persist_state), never across visits."""
    args = (_programs_viewer(ctx), ctx.view.role, ui.use_lists())
    phone = ui.is_phone()
    with st.container(key="home_program_row"):
        if as_select_box(options, phone, [label_for(p, lines) for p in options]):
            st.selectbox("Program", options, key=KEY, format_func=lambda p: label_for(p, lines, short=phone),
                         help=SWITCH_HELP, on_change=_picked, args=args, persist_state="session")
        else:
            st.segmented_control("Program", options, key=KEY, required=True, format_func=lambda p: label_for(p, lines),
                                 help=SWITCH_HELP, on_change=_picked, args=args, persist_state="session")


def _unknown_cal(options: list[str], program: str) -> None:
    """One quiet line when the address's ?cal= names no program this viewer can pick, then "Did you mean …?" when one
    is close (a link that picks it)."""
    raw, dept = asked_for(options)
    if not raw or dept or st.session_state.get(_PICKED_HERE):
        return
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_cal_unknown"):
        st.markdown(f"<p class='rb-muted' style='margin:0'>{html.escape(unknown_words(raw, program))}</p>",
                    unsafe_allow_html=True, width="content")
        near = close_to(raw, options)
        if near and near != program:
            st.button(f"Did you mean {near}?", key="home_cal_near", type="tertiary", on_click=open_program,
                      args=(near,))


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
    its booking; volunteers counted and how many are on time off under it. `only` (the chips' pick) dims every other
    bar; `pins` (Fix first's numbers) badge theirs."""
    have = program_volunteers(ctx, day, program)
    with st.container(key=home.DAY_BOX):
        team_day.draw(ctx, day, program=program, people=team_people(ctx, day, program, day_live),
                      volunteers=have, lessons=no_instructor(ctx, day_live),
                      off=off_count(ctx, day, program, events), only=frozenset(only or ()), pins=pins,
                      needs=open_needs(ctx, day, day_live), seats=program_seats(ctx, day, program, have))


BOARD_HELP = {SKI: "Ski board: the ski sheet's day, as on Program schedules, with what it is short of. ",
              EQ: "Day sheet: the Equestrian session sheet's day, as on Program schedules. "}


def filters_on(ctx: ui.Context, day_live: pd.DataFrame, program: str) -> int:
    """How many filters are on, for a phone's 'Filters (N on)': the program's own calendars turned off, and 1 when the
    day isn't shown as it opens (the program's first picture, or the List on a phone)."""
    pickable = day_live[~day_live["event_type"].isin(ui.TIMELINE_HIDE)] if not day_live.empty else day_live
    counts_ = ui.calendar_counts(pickable)
    own = set(ui.program_calendars([program]))  # the program's own calendars: the ones it starts with on
    off = len([k for k, n in counts_.items() if n and k in own and k not in ui.cal_on()])
    picture = st.session_state.get(VIEW_KEY)
    return off + (1 if picture and picture != default_picture(program, ctx.view.role, ui.use_lists()) else 0)


def _filters(ctx: ui.Context, day_live: pd.DataFrame, program: str) -> tuple[set[str], str]:
    """home._filters with this Home's picture control, without the Whole center switch (the Program switcher does
    that) and without "Only what needs attention" (the chips do that): the calendars (folded into one button) and how
    to show the day. The calendars button is drawn only where it can pick something: never beside the Team day (it
    lists the program's staff) or a program's own board, nor on a day with one calendar or none. On a phone both
    fold into one "Filters (N on)" pop-over, so the first screen keeps the switcher, the day buttons, the chips and
    the day."""
    pictures = pictures_for(program)
    picture = st.session_state.get(VIEW_KEY)
    team = picture in OWN_PICTURES and program != WHOLE
    pickable = day_live[~day_live["event_type"].isin(ui.TIMELINE_HIDE)]
    center = program == WHOLE
    show_help = (BOARD_HELP.get(program, "")
                 + ("Team day: each person on the program's staff working that day, a row each across the day. "
                    if not center else "")
                 + ("By program: a row per calendar across the day. " if center else
                    "Timeline: a row per calendar across the day. ")
                 + "Time blocks: every program in each of Recreation's time blocks, side by side. List: every item "
                   "as a button you can reach with the Tab key.")
    counts_ = ui.calendar_counts(pickable)
    day_cals = {k for k, n in counts_.items() if n}
    # Nothing to pick: the Team day and a program's own board list what they list whatever the calendars say, and one
    # calendar (or none) is no choice. The Calendars button isn't drawn then, and every calendar of the day shows.
    pick = not team and len(day_cals) > 1
    everything = set(ui.cal_on()) | day_cals
    if ui.is_phone():
        n = filters_on(ctx, day_live, program)
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_filters"):
            with st.popover(f"Filters ({n} on)" if n else "Filters", icon=":material/filter_list:"):
                view = st.segmented_control("Show the day as", pictures, key=VIEW_KEY, required=True,
                                            help=show_help) or pictures[0]
                on = ui.calendar_picker_compact(pickable, key="home_cals") if pick else everything
        return on, view
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_filters"):
        if pick:
            n_on = len([k for k in ui.cal_on() if counts_.get(k)])
            with st.popover(f"Calendars · {n_on} of {len(day_cals)}", icon=":material/filter_list:"):
                on = ui.calendar_picker_compact(pickable, key="home_cals")
        else:
            on = everything
        view = st.segmented_control("Show the day as", pictures, key=VIEW_KEY, required=True,
                                    help=show_help) or pictures[0]
    return on, view


def may_open_tab(ctx: ui.Context, tab: str) -> bool:
    """May this viewer open that tab of Program schedules (programs._role_tabs for their role; the ski Calendar only
    once the team's calendar is connected, programs.ski_calendar_connected)? A link to a tab they can't open is never
    drawn."""
    label = {"day": "Day", "week": "Week", "audit": "Audit", "horses": "Horses"}.get(tab, tab[:1].upper() + tab[1:])
    if label == "Calendar" and not programs.ski_calendar_connected():
        return False
    return bool(programs._role_tabs(ctx, [label]))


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
             if (not managers or programs._manages(ctx)) and may_open_tab(ctx, tab)]
    page = ui.PAGES.get("programs")
    if links and page is not None:
        with st.container(horizontal=True, vertical_alignment="center", gap="medium", key="home_board_links"):
            for words, cal, tab in links:
                st.page_link(page, label=words, icon=":material/arrow_forward:", width="content",
                             query_params={"cal": cal, "tab": tab})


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


def _picture(ctx: ui.Context, view: str, program: str, shown: pd.DataFrame, on, day: date, day_live: pd.DataFrame,
             events: pd.DataFrame, ski_note: str, *, only: frozenset | None = None, pins: dict | None = None) -> None:
    """One program's day as picked: its board, its Team day, or home._day_view's Timeline, Time blocks or List (Whole
    center's day is the center board's, _center). The chips' pick (`only`) leaves only its bookings on the Timeline,
    Time blocks and the List; when it leaves none, says so with Show all. A day with nothing on the program's
    calendars says so and offers the next day with lessons (_empty_day), never "Nothing on the calendars that are
    switched on"."""
    # What the picture would draw: timed bookings (an all-day entry, a session's weeks, is the banner line above it).
    timed = day_live[~day_live["event_type"].isin(ui.TIMELINE_HIDE)
                     & ~day_live["all_day"].fillna(False).astype(bool)] if not day_live.empty else day_live
    if (program != WHOLE and view not in (SKI_BOARD, DAY_SHEET) and timed.empty
            and (view != TEAM or not team_people(ctx, day, program, day_live))):
        _empty_day(ctx, program, day, events)  # (a Team day with people on shift still shows them)
        return
    if program != WHOLE and view in (SKI_BOARD, DAY_SHEET):
        _board(ctx, day, program, view)
    elif program != WHOLE and view == TEAM:
        _team_day(ctx, day, program, day_live, events, only=only, pins=pins)
    else:
        empty = None
        if only is not None:
            shown = shown[shown["event_id"].isin(only)]
            if shown.empty:
                with st.container(key=home.DAY_BOX):
                    chips.nothing_matches()
                return
            empty = lambda: chips.nothing_matches(words=chips.TIMED_EMPTY)  # noqa: E731 - only all-day ones left
        home._day_view(ctx, "Timeline" if view == BY_PROGRAM else view, False, shown, on, day, ski_note, empty=empty)


# ---------------------------------------------------------------------------
# The week strip
# ---------------------------------------------------------------------------
WEEK_CACHE = "_rb_week_strip"  # one entry: the week last worked out and what it gave
WEEK_KEY = "home_wk_"          # a day's button: WEEK_KEY + its place in the week (0 is Monday)
WEEK_LEGEND = (f"{home.PART_MARKS['no_instructor']} needs an instructor · {home.PART_MARKS['need_people']} needs "
               f"people · {home.PART_MARKS['conflicts']} with a conflict")
# A day's problems, worst first, as the chips say them: (the row's key, the chip's kind).
WEEK_PROBLEMS = (("no_instructor", "no_instructor"), ("need_people", "need_people"),
                 ("conflict_bookings", "conflicts"))


def week_rows(ctx: ui.Context, day: date, program: str, violations: pd.DataFrame,
              events: pd.DataFrame | None = None) -> list[dict]:
    """The program's week, Monday to Sunday around `day` (overview.week: each day its program lines summed; Whole
    center every program), each day with "conflict_bookings": the bookings with a conflict that the chips would count
    on that day's picture (`events`: the bookings the Home reads), so a day's button and the chips say the same number.
    Worked out once for each picture of the data, program and week, and kept as one entry (WEEK_CACHE), so moving a
    day inside the week, or any other click, doesn't work it out seven times again."""
    monday = day - timedelta(days=day.weekday())
    key = (ctx.plans_key, getattr(ctx.snap, "refreshed_at", ""), id(ctx.snap.events), ui.today(ctx).isoformat(),
           ctx.view.role, tuple(ctx.view.programs), program, monday.isoformat(), events is not None)
    kept = st.session_state.get(WEEK_CACHE)
    if kept and kept[0] == key:
        return kept[1]
    progs = None if program == WHOLE else [program]
    now = todo.now_for(ctx.snap.mode, ctx.default_day)  # a lesson over before it was staffed isn't one to fix
    rows = overview.week(ctx.snap.events, ctx.statuses, violations, monday, programs=progs,
                         volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff,
                         spots=todo.ski_shifts(ctx, monday, monday + timedelta(days=6)), now=now)
    for row in rows:
        d = row["day"]
        lines = overview.program_lines(ctx.snap.events, ctx.statuses, violations, d, progs,
                                       volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff, now=now)
        ids = [i for r in lines for i in (r.get("ids", {}).get("conflicts") or ())]
        if program == WHOLE:
            ids += [i for v in overview.day_conflicts(violations, d) for i in v["event_ids"]]
        ids = set(ctx.kept_ids(list(dict.fromkeys(str(i) for i in ids))))
        if events is not None:
            ids &= set(ctx.fold_ski(ui.on_day(events, d))["event_id"].astype(str))
        row["conflict_bookings"] = len(ids)
    st.session_state[WEEK_CACHE] = (key, rows)
    return rows


def week_day_words(row: dict, today: date | None = None, compact: bool = False) -> tuple[str, str]:
    """What one day's button says, worst first, and what it says aloud: ("Thu 24 · ✕ 1 needs an instructor",
    "Thursday 24: 1 needs an instructor, 2 with a conflict"); "Fri 25 · ✓ All ready", "Fri 25 · 3 lessons", "Sat 26 ·
    No lessons". `compact` (a phone's row of seven): the day and the worst mark, "Thu 24 ✕"."""
    d = row["day"]
    short, spoken = f"{d:%a} {d.day}", f"{d:%A} {d.day}"
    if today is not None and d == today:
        spoken += " (today)"
    found = [(kind, int(row.get(key) or 0)) for key, kind in WEEK_PROBLEMS if int(row.get(key) or 0)]
    if found:
        kind, n = found[0]
        said = ", ".join(f"{m} {chips.words(k, m)}" for k, m in found)
        return (f"{short}{ui.NBSP}{chips.MARKS[kind]}" if compact else f"{short} · {chips.label(kind, n)}",
                f"{spoken}: {said}")
    n = int(row.get("lessons") or 0)
    if not n:
        return (short if compact else f"{short} · No lessons"), f"{spoken}: no lessons"
    if int(row.get("ready") or 0) == n:
        return (f"{short}{ui.NBSP}{chips.MARKS['ready']}" if compact else f"{short} · {chips.MARKS['ready']} All ready",
                f"{spoken}: all ready")
    said = ui.plural(n, "lesson")
    return (short if compact else f"{short} · {said}"), f"{spoken}: {said}"


def _week_css(shown: int, today_at: int, phone: bool) -> str:
    """The day shown outlined in navy (the heading color), today's words navy and bold, never orange; on a phone the
    seven compact buttons wrap between days (nothing scrolls sideways)."""
    out = ["p.rb-week-key { margin:0 0 .5rem 0; font-size:.9rem; }",
           f".st-key-{WEEK_KEY}{shown} button {{ outline:2px solid var(--rb-heading); outline-offset:1px; "
           "border-radius:.4rem; }",
           f".st-key-{WEEK_KEY}{today_at} button p {{ color:var(--rb-heading); font-weight:700; }}"]
    if phone:
        out += [".st-key-home_week_strip { flex-wrap:wrap !important; row-gap:.15rem; }",
                ".st-key-home_week_strip button { min-height:2.25rem; }",
                ".st-key-home_week_strip button p { white-space:nowrap; }"]
    return "<style>" + "\n".join(out) + "</style>"


def _week_strip(ctx: ui.Context, day: date, program: str, violations: pd.DataFrame,
                events: pd.DataFrame | None = None) -> None:
    """The program's week, one button a day that opens it ("Thu 24 · ✕ 1 needs an instructor", "Fri 25 · ✓ All
    ready", "Sat 26 · No lessons"), wrapping between days and never inside one; on a phone one row of seven compact
    buttons ("Thu 24 ✕") right under the switcher, wrapping between days, each saying its day in full aloud, with a
    key line under it. One line when the week runs past where Roundup's copy of the data stops. Each
    button is keyed by its place in the week, so a new week redraws the same buttons."""
    phone = ui.is_phone()
    today = ui.today(ctx)
    rows = week_rows(ctx, day, program, violations, events)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_week_strip"):
        for i, row in enumerate(rows):
            short, spoken = week_day_words(row, today, compact=phone)
            key = f"{WEEK_KEY}{i}"
            st.button(ui._md(short.replace(" ", ui.NBSP)), key=key, type="tertiary", width="content",
                      on_click=ui.set_day, args=(row["day"],))
            ui.name_button(key, spoken + (" (the day shown)" if row["day"] == day else ""))
    last = rows[-1]["day"]
    depts = None if program == WHOLE else [program]
    stops = data.where_data_stops(ctx.snap, needs_mod.sources_for(needs_mod.NEEDS_SOURCES, depts), last)
    shown = next((i for i, r in enumerate(rows) if r["day"] == day), -1)
    today_at = next((i for i, r in enumerate(rows) if r["day"] == today), -1)
    words = " ".join(x for x in ((WEEK_LEGEND if phone else ""), stops or "") if x)
    st.markdown(_week_css(shown, today_at, phone)
                + (f"<p class='rb-week-key rb-muted'>{html.escape(words)}</p>" if words else ""),
                unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _changed(ctx: ui.Context, day: date, scope_ids: set[str] | None) -> None:
    """The rail's Changed slot: Changed since you looked (views/changed.py: Roundup's own changes to the Home's
    bookings, `scope_ids`; every booking for Whole center), then "Your changes today (N)" (home._rail_changes)."""
    changed.changed_since(ctx, day, key="home", scope_ids=scope_ids)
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


DOUBLE_RULES = ("vehicle_double_booked", "room_double_booked")  # what Vehicles & rooms' link counts


def double_booked(every_conf: pd.DataFrame, day: date) -> int:
    """The day's double-booked vehicles and rooms (Vehicles & rooms' link): the open conflicts of those two rules dated
    `day`, every department's (a vehicle is shared by the whole center)."""
    return sum(1 for v in overview.day_conflicts(every_conf, day) if v["rule_id"] in DOUBLE_RULES)


def under_links(ctx: ui.Context, day: date, every_conf: pd.DataFrame) -> list[tuple[str, str, str]]:
    """The quiet links under the day, each with its count: ("resources", "Vehicles & rooms: 1 double-booked today",
    icon), ("team", "Team availability: 3 waiting for approval", icon). Only pages this role may open (ui.PAGES has
    them); never a second copy of either page on Home."""
    today = ui.today(ctx)
    when = "today" if day == today else f"{day:%a %b} {day.day}"
    out = []
    if ui.PAGES.get("resources") is not None:
        n = double_booked(every_conf, day)
        out.append(("resources", f"Vehicles & rooms: {n} double-booked {when}" if n
                    else f"Vehicles & rooms: nothing double-booked {when}", ":material/airport_shuttle:"))
    if ui.PAGES.get("team") is not None:
        n = avail.to_approve(home._waiting(ctx))
        out.append(("team", f"Team availability: {n} waiting for approval" if n
                    else "Team availability: nothing waiting for approval", ":material/event_available:"))
    return out


def _links(ctx: ui.Context, day: date, every_conf: pd.DataFrame) -> None:
    """One row of quiet links, each saying what waits there; Vehicles & rooms opens on the day shown."""
    found = under_links(ctx, day, every_conf)
    if not found:
        return
    with st.container(horizontal=True, gap="medium", key="home_under_links"):
        for page, words, icon in found:
            args = {"query_params": {"day": day.isoformat()}} if page == "resources" else {}
            st.page_link(ui.PAGES[page], label=words, icon=icon, **args)


def _under(ctx: ui.Context, lens: ui.Context, day: date, day_live: pd.DataFrame, found: list, *,
           every_conf: pd.DataFrame | None = None, whole: bool = False) -> None:
    """Under the day: To do (folded), the shifts offered, then quiet links with their counts to Vehicles & rooms and
    Team availability (the tabs became links: Home never keeps a second copy of either page). One program has no Who's
    working: its Team day shows the same people. Whole center keeps Who's working above the links, since no other
    page lists everyone working today."""
    _todo_fold(ctx, found)
    home._offered(ctx)  # in the place right under To do, offers or none (nothing under it moves)
    if whole:
        ui.section("Who's working")
        home._working(lens, day)
    _links(ctx, day, every_conf if every_conf is not None else home.home_conflicts(ctx, whole=True))


def _center(ctx: ui.Context, day: date, today: date, *, events: pd.DataFrame, rail, only: frozenset | None) -> None:
    """Whole center's day: the center board (views/center_home.py): Programs today, worst first (each count opens
    what it counts, each name opens that program here), the day by program, Time blocks or the List beside `rail`, and
    the next 14 days; on a phone the programs as cards, the rail, then the days ahead that need help."""
    center_home.render(ctx, day, today, events=events, rail=rail, only=frozenset(only or ()),
                       open_program=open_program)


def chip_row(ctx: ui.Context, program: str, day: date, open_conf: pd.DataFrame) -> dict:
    """The chips' counts: one program's line for the day (overview.program_lines, as the switcher and the week strip
    count it), or for Whole center every program's lines summed (chips.summed), its conflicts every one open that
    day (`open_conf` dated `day`), as the Conflicts pop-up lists them."""
    if program == WHOLE:
        return chips.summed(todo.program_lines(ctx, day, open_conf, whole=True),
                            conflicts=overview.day_conflicts(open_conf, day))
    rows = overview.program_lines(ctx.snap.events, ctx.statuses, open_conf, day, [program],
                                  volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff, spots=todo.ski_shifts(ctx, day),
                                  now=todo.now_for(ctx.snap.mode, ctx.default_day))
    return rows[0] if rows else chips.summed([], program)


def picture_row(ctx: ui.Context, row: dict) -> dict:
    """`row` with its conflicts' bookings said as the rows the picture shows (a hidden Salesforce twin's conflict is
    its kept row's, ctx.kept_ids), so the conflicts chip counts the bookings picking it leaves on the picture."""
    ids = dict(row.get("ids") or {})
    ids["conflicts"] = ctx.kept_ids(str(i) for i in (ids.get("conflicts") or ()))
    return {**row, "ids": ids}


def render(ctx: ui.Context) -> None:
    """A program manager's and Leadership's Home: the day board (the Dec 22 benchmark). The toolbar and the switcher,
    the chip line that filters the day, the calendars and "Show the day as", then the day's picture with the week strip
    under it and the rail beside it (Fix first, To approve, the Changed slot, On duty), then To do one click away, the
    shifts offered and quiet links to Vehicles & rooms and Team availability. Whole center: the chips summed (Leadership
    opens on its problems), then its own day and rail (_center), Who's working and the links. On a phone the first
    screen is the switcher, the week's day buttons, the chips and the day (its calendars and picture in one Filters
    pop-over), then Fix first, To approve, the Changed slot, On duty and the rest."""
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
    _unknown_cal(options, program)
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
    # On a phone the week's day buttons come right after the switcher (one program; Whole center has no week strip).
    if phone and not whole:
        _week_strip(ctx, day, program, open_conf, events)
    on_picture = set(shown["event_id"].astype(str))
    leadership_center = whole and ctx.view.role == "Leadership"
    only = chips.line(ctx, picture_row(ctx, chip_row(ctx, program, day, open_conf)), day=day, today=today,
                      key="home_chips", filter=filterable, on_picture=on_picture,
                      preset=chips.PROBLEMS if leadership_center else ())

    found = todo.items(ctx, dismissed=ui.dismissed())  # once: To do's fold and Only Leadership decides
    if whole:
        def rail() -> None:
            home_rail.only_leadership(ctx, key="home", found=found)
            home_rail.to_approve(ctx, key="home")
            _changed(ctx, day, None)
            _duty(ctx, lens, day, events, whole)

        _center(ctx, day, today, events=events, rail=rail, only=only)
        _under(ctx, lens, day, day_live, found, every_conf=every_conf, whole=True)
    else:
        items = fixfirst.items(ctx, day, scope=fixfirst.PROGRAM, program=program, events=events)
        pins = fixfirst.pins(items)
        nxt = overview.program_lines(ctx.snap.events, ctx.statuses, open_conf, day + timedelta(days=1), [program],
                                     volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff,
                                     spots=todo.ski_shifts(ctx, day + timedelta(days=1)))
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

        if phone:  # the switcher, the day buttons and the chips came first; then Fix first (the problems first), the
            fix_first()  # day (its Filters), then the rest of the rail
            the_day()
            home_rail.to_approve(ctx, key="home")
            _changed(ctx, day, scope_ids)
            _duty(ctx, lens, day, events, whole)
        else:
            on, view = _filters(ctx, day_live, program)
            left, right = st.columns([2.1, 1], gap="large")
            with left:
                ui.banner_line(day_events, day, PAGE)
                _picture(ctx, view, program, shown, on, day, day_live, events, ski_note, only=only, pins=pins)
                _week_strip(ctx, day, program, open_conf, events)
            # The rail in one holding box (rb_hold_): a click in it redraws it without what's under it jumping.
            with right, st.container(key=home_rail.RAIL_BOX):
                fix_first()
                home_rail.to_approve(ctx, key="home")
                _changed(ctx, day, scope_ids)
                _duty(ctx, lens, day, events, whole)
        _under(ctx, lens, day, day_live, found, every_conf=every_conf)
    st.session_state[home.CONF_SETS] = sets
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)  # once: the boards, the Team day, Time blocks grid, Fix first, Who's working and the counts
    team_day.person_clicked(PAGE)  # ... a Team day name its person's schedule
    home._conflicts_clicked()   # ... and a count of conflicts its conflicts
    # Whole center's scoreboard counts every program's conflicts (home.home_conflicts(whole=True)): its ⚠︎ opens them.
    home._show_conflicts(ctx, every_conf if whole else open_conf)
    ui.show_details(ctx, PAGE)
