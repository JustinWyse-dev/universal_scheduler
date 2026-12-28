"""The center board: Home's Whole center, for Leadership and a program manager (roundup/center.py works out the
numbers).

`render(ctx, day, today, *, events=None, rail=None, only=frozenset(), open_program=None)` draws, under the title
and the chips manager_home draws above it:

On a computer
- "Programs today, worst first" (another day: "Programs on Wed Dec 23, worst first"): a scoreboard, one row per
  program (todo.program_lines over every program, center.scoreboard's order). Its columns are Lessons, ✕ No
  instructor, ! Need people, ⚠︎ Conflicts, ? Staffing unknown and ✓ Ready; each count is a button that opens its
  bookings in Details, the conflicts count opens Home's Conflicts pop-up (home._open_conflicts), and a zero is "–",
  words, as is a count with no booking behind it (idle_html: the ski team's short volunteer shifts). The program's
  name opens that program on Home (`open_program`), or is words without it. Then "Other" when a conflict that day
  belongs to no program or department (center.other_row), and "Whole center", the chips' counts (chips.summed: a
  conflict two programs share counts once), with one quiet line saying so.
- The day by program, beside the rail: "Show the day as" By program (ui.day_timeline, one row per program's
  calendar, overlapping bookings as one block), Time blocks or List (home._day_view), in Home's one day box; the
  rail (`rail()`, manager_home's parts) beside it.
- "Next 14 days", under the day in the same column (beside the rail): two HTML tables of a week each, a column a day
  from the day shown and a row a program (the five with the most problems, then "Everything else"), each cell its
  worst count (center.fourteen), a button that opens every booking that needs help that day in Details (words when
  no booking is behind it), its spoken name and hover every count; "–" where nothing needs anyone. Each scrolls
  sideways inside its own box when the column is too narrow. No program folds out of them.

On a phone: the scoreboard as cards (worst first), each with its counts and "Open" ("Open the board" for Ski &
Snowboard and Equestrian), then the rail, then "Days ahead that need help" (center.ahead_lines), each day a button
that opens it. No picture.

It draws no title and no chips, and calls neither ui.board_clicks nor ui.show_details: the page that draws it (Home)
calls ui.board_clicks(PAGE) once and ends with ui.show_details(ctx, PAGE), so every count opens its bookings there.
Volunteers are counted, never named. Tests: tests/test_center_home.py.
"""
from __future__ import annotations

import html
import re
from datetime import date, timedelta
from typing import Callable

import pandas as pd
import streamlit as st

from .. import access, center, overview, todo, ui
from .. import config as C

PICTURES = ["By program", "Time blocks", "List"]
BY_PROGRAM = PICTURES[0]
VIEW_KEY = "home_view"           # manager_home.VIEW_KEY: "Show the day as"
SCOREBOARD = "rb_hold_home_scoreboard"
CACHE = "_rb_center_14"          # one entry: the 14 days last worked out and what they gave
DAYS = 14
OWN_BOARDS = ("Ski & Snowboard", "Equestrian")  # a phone's card says "Open the board" for these
KEY_LINE = ("Each mark is its day's worst count and opens every booking that needs help that day. \u2715 no instructor "
            "\u00b7 ! needs people \u00b7 \u26a0\ufe0e conflicts \u00b7 ? staffing unknown \u00b7 " + center.NOTHING
            + " nothing needs anyone.")
WEEK = 7  # the 14 days as two tables of a week each, so they fit beside the rail (and at extra-large text)
BY_PROGRAM_NOTE = "One row per program. A block holds the bookings that overlap; click it to open them."
NOTHING_AHEAD = "\u2713 Nothing needs help in the next 14 days."
# Each count's look (its status's chip): red and filled, orange, dashed (a conflict's alone), quiet.
LOOK = {"no_instructor": "no_instructor", "need_people": "needs", "conflicts": "conflict",
        "staffing_unknown": "unknown", "ready": "ready"}
WORDS = {"lessons": ("lesson", "lessons"), "no_instructor": ("needs an instructor", "need an instructor"),
         "need_people": ("needs people", "need people"), "conflicts": ("conflict", "conflicts"),
         "staffing_unknown": ("staffing unknown", "staffing unknown"), "ready": ("ready", "ready")}

CSS = """
[class*="st-key-rb_sb_row_"] { border-bottom:1px solid var(--rb-border); padding:.1rem 0; }
.st-key-rb_sb_head { border-bottom:2px solid var(--rb-border); container-type:inline-size; }
/* Each cell keeps Streamlit's own space under it (its markdown box is pulled up by as much), so the words sit
   inside their row, never on its rule. */
p.rb-sb-h { margin:0 0 1rem 0; font-size:min(.85rem, 1.4cqi); font-weight:700; color:var(--rb-muted); line-height:1.3; }
p.rb-sb-zero { margin:0 0 1rem 0; color:var(--rb-muted); padding-left:.55rem; }
p.rb-sb-name { margin:0 0 1rem 0; font-weight:700; color:var(--rb-ink); }
.st-key-rb_sb_row_total { border-top:1px solid var(--rb-border); padding-top:.35rem; }
p.rb-sb-note { margin:.25rem 0 0 0; font-size:.9rem; }
[class*="st-key-home-sb"] button p { color:inherit !important; }
[class*="st-key-home-sb-"][class*="-name"] button { padding-left:0 !important; padding-right:0 !important;
  justify-content:flex-start; text-align:left; }
[class*="st-key-home-sb-"][class*="-name"] button p { font-weight:700; color:var(--rb-link) !important;
  text-decoration:underline; text-underline-offset:.15em; white-space:normal; text-align:left; }
[class*="st-key-home-ahead-"] button { justify-content:flex-start; text-align:left; padding-left:0 !important; }
[class*="st-key-home-ahead-"] button p { text-align:left; white-space:normal; }
[class*="st-key-home-sb"][class*="-no_instructor"] button, [class*="st-key-home-sb"][class*="-need_people"] button,
[class*="st-key-home-sb"][class*="-conflicts"] button, [class*="st-key-home-sb"][class*="-staffing_unknown"] button,
[class*="st-key-home-sb"][class*="-ready"] button {
  border-radius:.9em !important; padding:.05rem .55rem !important; min-height:0 !important; font-weight:700; }
[class*="st-key-home-sb"][class*="-no_instructor"] button { background:var(--st-no_instructor-fill) !important;
  color:var(--st-no_instructor-text) !important; border:1.5px solid var(--st-no_instructor-border) !important; }
[class*="st-key-home-sb"][class*="-need_people"] button { background:var(--st-needs-fill) !important;
  color:var(--st-needs-text) !important; border:1.5px solid var(--st-needs-border) !important; }
[class*="st-key-home-sb"][class*="-conflicts"] button { background:var(--st-conflict-fill) !important;
  color:var(--st-conflict-text) !important; border:1.5px dashed var(--st-conflict-border) !important; }
[class*="st-key-home-sb"][class*="-staffing_unknown"] button { color:var(--rb-muted) !important;
  border:1.5px solid var(--st-unknown-border) !important; }
[class*="st-key-home-sb"][class*="-ready"] button { color:var(--st-ready-mark) !important;
  border:1.5px solid var(--st-ready-border) !important; font-weight:600; }
.rb-c14 { overflow-x:auto; max-width:100%; margin:.2rem 0 .6rem 0; position:relative; }
table.rb-c14-t th, table.rb-c14-t td { position:relative; }
.rb-c14:focus-visible { outline:2px solid var(--rb-heading); outline-offset:2px; }
table.rb-c14-t { border-collapse:collapse; width:100%; font-size:.85rem; }
table.rb-c14-t th, table.rb-c14-t td { border-bottom:1px solid var(--rb-border); padding:.3rem .2rem;
  text-align:left; vertical-align:top; }
table.rb-c14-t thead th { color:var(--rb-muted); font-weight:700; white-space:nowrap; }
table.rb-c14-t thead th.rb-c14-today { color:var(--rb-heading); border-bottom:3px solid var(--rb-heading); }
table.rb-c14-t tbody th { font-weight:700; color:var(--rb-ink); width:30%; }
/* A narrow box (a tablet with large text): the name column gives up its share, so the week's days fit without a
   sideways scroll that hides the last of them. */
.rb-c14 { container-type:inline-size; }
@container (max-width: 46rem) { table.rb-c14-t tbody th { width:auto; } }
table.rb-c14-t td.rb-c14-none { color:var(--rb-muted); text-align:center; }
button.rb-c14-b { background:none; border:0; margin:0; padding:0; font:inherit; cursor:pointer; text-align:left;
  display:flex; flex-wrap:wrap; gap:.2rem; }
button.rb-c14-b .rb-st { font-size:.75rem; padding:0 .35rem; white-space:nowrap; }
button.rb-c14-b:hover .rb-st { text-decoration:underline; }
/* A count with no booking behind it (idle_html; a day ahead's cell too): the same chip as words, no control. */
p.rb-sb-idle { margin:0 0 1rem 0; }
p.rb-sb-idle .rb-st { font-size:.875rem; font-weight:400; padding:.05rem .55rem; line-height:1.6; }
.rb-c14-idle { display:flex; flex-wrap:wrap; gap:.2rem; }
.rb-c14-idle .rb-st { font-size:.75rem; padding:0 .35rem; white-space:nowrap; }
p.rb-c14-key { margin:0 0 1rem 0; font-size:.85rem; }
[class*="st-key-rb_center_card_"] { border:1px solid var(--rb-border); border-radius:8px; padding:.5rem .7rem;
  margin-bottom:.5rem; }
p.rb-cc-head { margin:0 0 .2rem 0; font-weight:700; color:var(--rb-heading); }
.rb-sr { """ + access.SR_ONLY + """ }
"""


# ---------------------------------------------------------------------------
# Pure parts
# ---------------------------------------------------------------------------
def heading(day: date, today: date) -> str:
    """The scoreboard's heading: "Programs today, worst first", or "Programs on Wed Dec 23, worst first"."""
    return "Programs today, worst first" if day == today else f"Programs on {day:%a %b} {day.day}, worst first"


def slug(name: str) -> str:
    """A program's name as a key part: "Ski & Snowboard" -> "ski-snowboard"."""
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-") or "program"


def count_key(program: str, kind: str, where: str = "sb") -> str:
    """A count's button: home-sb-<slug>-<kind> (on a phone's card, home-sbp-...)."""
    return f"home-{where}-{slug(program)}-{kind}"


def spoken(program: str, kind: str, n: int) -> str:
    one, many = WORDS[kind]
    return f"{program}: {n} {one if n == 1 else many}"


def cell_html(program: str, cell: dict) -> str:
    """One day of one program in the 14 days: its worst count as a chip (✕ before !, ⚠︎ and ?), a button that opens
    every booking that needs help that day in Details, every count in its spoken name and hover; "–" when nothing
    needs anyone."""
    if not cell["marks"]:
        return f"<td class='rb-c14-none'><span aria-hidden='true'>{center.NOTHING}</span>" \
               f"<span class='rb-sr'>nothing needs anyone</span></td>"
    d = cell["day"]
    words = ", ".join(f"{n} {WORDS[k][0 if n == 1 else 1]}" for k, n in cell["counts"].items() if n)
    kind, mark = next((k, m) for k, m in center.MARKS if cell["counts"].get(k))
    chip = (f"<span class='rb-st rb-st-{LOOK[kind]}'><span aria-hidden='true'>{html.escape(mark)}</span>"
            f"{ui.NBSP}{cell['counts'][kind]}</span>")
    label = f"{program}, {d:%a %b} {d.day}: {words}"
    if not cell["ids"]:  # no booking behind it (the ski team's short volunteer shifts; a week's hit naming none): words
        return (f"<td><span class='rb-c14-idle' title=\"{html.escape(label, quote=True)}\"><span aria-hidden='true'>"
                f"{chip}</span><span class='rb-sr'>{html.escape(label)}</span></span></td>")
    return (f"<td><button type='button' class='rb-c14-b' aria-label=\"{html.escape(label, quote=True)}\" "
            f"title=\"{html.escape(label, quote=True)}\""
            f"{ui.open_attr(cell['ids'], f'{program} · {center.day_words(d)}')}>{chip}</button></td>")


def table_html(f: dict, today: date, part: int | None = None) -> str:
    """The 14 days as an HTML table in its own box, which scrolls sideways inside itself when the screen is narrow;
    `part` 0 or 1: only that week of them (the first seven days, or the rest), every program a row in each."""
    if part is not None:
        days = f["days"][part * WEEK:(part + 1) * WEEK]
        f = {**f, "days": days, "rows": [{**r, "cells": [c for c in r["cells"] if c["day"] in set(days)]}
                                         for r in f["rows"]]}
    head = "".join(f"<th scope='col'{' class=\"rb-c14-today\"' if d == today else ''}>"
                   f"<span aria-hidden='true'>{d:%a}{ui.NBSP}{d.day}</span>"
                   f"<span class='rb-sr'>{d:%A, %B} {d.day}</span></th>" for d in f["days"])
    # A program's name wraps after a slash ("Camps/Community/Education"), so a narrow box keeps all seven days in view.
    body = "".join(f"<tr><th scope='row'>{ui.soft_breaks(html.escape(r['program']))}</th>"
                   + "".join(cell_html(r["program"], c) for c in r["cells"]) + "</tr>" for r in f["rows"])
    if not f["rows"]:
        body = (f"<tr><th scope='row'>Every program</th>"
                + "".join(cell_html("Every program", {"day": d, "marks": [], "ids": [], "counts": {}})
                          for d in f["days"]) + "</tr>")
    first, last = f["days"][0], f["days"][-1]
    name = f"Next 14 days by program, {first:%B} {first.day} to {last:%B} {last.day}"
    return (f"<div class='rb-c14' role='region' tabindex='0' aria-label=\"{html.escape(name, quote=True)}\">"
            f"<table class='rb-c14-t'><thead><tr><th scope='col'>Program</th>{head}</tr></thead>"
            f"<tbody>{body}</tbody></table></div>")


# ---------------------------------------------------------------------------
# The numbers, worked out once
# ---------------------------------------------------------------------------
def every_conflict(ctx: ui.Context) -> pd.DataFrame:
    from . import home
    return home.home_conflicts(ctx, whole=True)


def days_ahead(ctx: ui.Context, day: date, every_conf: pd.DataFrame) -> dict:
    """center.fourteen for the 14 days from `day`, each day's program lines as Home counts them (todo.program_lines
    over every program). Worked out once for each picture of the data and first day, and kept as one entry (CACHE),
    so any other click doesn't work out 14 days again."""
    key = (ctx.plans_key, getattr(ctx.snap, "refreshed_at", ""), id(ctx.snap.events), ui.today(ctx).isoformat(),
           ctx.view.role, tuple(ctx.view.programs), day.isoformat())
    kept = st.session_state.get(CACHE)
    if kept and kept[0] == key:
        return kept[1]
    found = center.fourteen({day + timedelta(days=i): todo.program_lines(ctx, day + timedelta(days=i), every_conf,
                                                                         whole=True) for i in range(DAYS)})
    st.session_state[CACHE] = (key, found)
    return found


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
def _count(row: dict, kind: str, day: date, where: str = "sb", text: str = "") -> None:
    """One count: a button that opens what it counts (its bookings in Details; the conflicts, Home's Conflicts
    pop-up), in its status's look; a zero is "–", words, and a count with no booking behind it its look as words."""
    from . import home
    n = int(row.get(kind) or 0)
    program = str(row["program"])
    if not n:
        st.markdown("<p class='rb-sb-zero'><span aria-hidden='true'>\u2013</span><span class='rb-sr'>none</span></p>",
                    unsafe_allow_html=True)
        return
    mark = center.MARK.get(kind, "")
    # The mark stays with its number: a narrow column (a tablet) never puts "✓" over "7".
    label = text or (f"{mark}{ui.NBSP}{n}" if mark else str(n))
    key = count_key(program, kind, where)
    if kind == "conflicts":
        keys = list(dict.fromkeys(row.get("conflict_keys") or ()))
        st.button(label, key=key, type="tertiary", width="content", on_click=home._open_conflicts,
                  args=(day.isoformat(), keys, program))
    else:
        one, many = WORDS[kind]
        words = f"{n} {one if n == 1 else many}"
        ids = list((row.get("ids") or {}).get(kind, ()))
        if not ids:  # no booking behind it (the ski team's short volunteer shifts): words, never an empty Details
            st.markdown(idle_html(row, kind, label), unsafe_allow_html=True, width="content")
            return
        st.button(label, key=key, type="tertiary", width="content", on_click=ui.open_details,
                  args=(ids, home.PAGE,
                        f"{program} \u00b7 {words[:1].upper()}{words[1:]} \u00b7 {center.day_words(day)}"))
    ui.name_button(key, spoken(program, kind, n))


def idle_html(row: dict, kind: str, label: str) -> str:
    """A count with no booking behind it (the ski team's short volunteer shifts count under Ski & Snowboard's need
    people but aren't bookings): its words in its status's look, never a button, since Details would find nothing
    ("This event isn't in the current snapshot any more.", Leadership's Whole center, Mon Dec 28, 2026). Its hover and
    spoken words say what it counts: "Ski & Snowboard: 3 need people (3 volunteer shifts)"."""
    n = int(row.get(kind) or 0)
    said = spoken(str(row["program"]), kind, n) + overview.extra(row, kind)
    return (f"<p class='rb-sb-idle'><span class='rb-st rb-st-{LOOK[kind]}' title=\"{html.escape(said, quote=True)}\">"
            f"<span aria-hidden='true'>{html.escape(label)}</span><span class='rb-sr'>{html.escape(said)}</span>"
            f"</span></p>")


def _name(program: str, open_program: Callable[[str], None] | None, key: str, words: str = "") -> None:
    """A program's name, a button that opens it on Home (or `words`, a phone card's "Open"); words alone without
    `open_program`. A name with slashes may wrap after one, never inside a word."""
    if open_program is None:
        st.markdown(f"<p class='rb-sb-name'>{ui.soft_breaks(html.escape(program))}</p>", unsafe_allow_html=True)
        return
    if words:
        st.button(words, key=key, type="secondary", on_click=open_program, args=(program,),
                  icon=":material/arrow_forward:")
    else:
        st.button(ui.soft_breaks(program, mark=ui.ZWSP), key=key, type="tertiary", width="content",
                  on_click=open_program, args=(program,))
    ui.name_button(key, f"Open {program} on Home")


# Ready gets the room of a two-digit count ("✓ 17", Whole center's row) at extra-large text on a tablet: narrower, its
# column wrapped under the row's name.
SB_WIDTHS = [2.0, 0.9, 1.3, 1.3, 1.2, 1.1, 1.3]


def _scoreboard(ctx: ui.Context, rows: list[dict], day: date, today: date,
                open_program: Callable[[str], None] | None, *, other: dict | None = None,
                total: dict | None = None) -> None:
    """The scoreboard on a computer: a header row, then a row per program, worst first, in one box; then "Other" (the
    day's conflicts no row counts, center.other_row) and "Whole center" (the chips' counts, center.TOTAL), with one
    quiet line saying a conflict two programs share counts in both their rows."""
    from . import home
    with st.container(key=SCOREBOARD):
        ui.section(heading(day, today))
        if not rows:
            st.markdown(f"<p class='rb-pline rb-muted'>{html.escape(home.NO_LINES)}</p>", unsafe_allow_html=True)
            return
        with st.container(key="rb_sb_head"):
            cols = st.columns(SB_WIDTHS, vertical_alignment="bottom", gap="small")
            cols[0].markdown("<p class='rb-sb-h'>Program</p>", unsafe_allow_html=True)
            for col, (_, words, mark) in zip(cols[1:], center.COLUMNS):
                col.markdown(f"<p class='rb-sb-h'>{html.escape(f'{mark} {words}' if mark else words)}</p>",
                             unsafe_allow_html=True)
        for i, row in enumerate(center.scoreboard(rows)):
            with st.container(key=f"rb_sb_row_{i}"):
                cols = st.columns(SB_WIDTHS, vertical_alignment="center", gap="small")
                with cols[0]:
                    _name(str(row["program"]), open_program, count_key(row["program"], "name"))
                for col, (kind, _, _) in zip(cols[1:], center.COLUMNS):
                    with col:
                        _count(row, kind, day)
        if other is not None:  # conflicts no program's or department's row counts
            with st.container(key="rb_sb_row_other"):
                cols = st.columns(SB_WIDTHS, vertical_alignment="center", gap="small")
                cols[0].markdown(f"<p class='rb-sb-name'>{html.escape(center.OTHER)}</p>", unsafe_allow_html=True)
                for col, (kind, _, _) in zip(cols[1:], center.COLUMNS):
                    with col:
                        _count(other, kind, day, "sbo")
        if total is not None:  # the chips' counts: a conflict two programs share counts once here
            with st.container(key="rb_sb_row_total"):
                cols = st.columns(SB_WIDTHS, vertical_alignment="center", gap="small")
                cols[0].markdown(f"<p class='rb-sb-name rb-sb-total'>{html.escape(center.TOTAL)}</p>",
                                 unsafe_allow_html=True)
                for col, (kind, _, _) in zip(cols[1:], center.COLUMNS):
                    with col:
                        _count({**total, "program": center.TOTAL}, kind, day, "sbt")
            if center.shared(rows):  # only when two rows do count one conflict (cp3a #22)
                st.markdown(f"<p class='rb-pline rb-muted rb-sb-note'>{html.escape(center.SHARED_NOTE)}</p>",
                            unsafe_allow_html=True)


def _picture(ctx: ui.Context, day: date, events: pd.DataFrame, only, rail, after=None) -> None:
    """"Show the day as" By program, Time blocks or List, in Home's day box, with the rail beside it; `after` draws
    under the day in the same column (the next 14 days), so nothing leaves a gap beside a long rail."""
    from . import home
    if st.session_state.get(VIEW_KEY) not in PICTURES:
        st.session_state[VIEW_KEY] = "List" if ui.use_lists() else BY_PROGRAM
    view = st.segmented_control(
        "Show the day as", PICTURES, key=VIEW_KEY, required=True,
        help="By program: a row per program across the day, the bookings that overlap as one block. Time blocks: "
             "every program in each of Recreation's time blocks, side by side. List: every item as a button you can "
             "reach with the Tab key.") or BY_PROGRAM
    day_events = ui.on_day(events, day)
    shown = ctx.fold_ski(day_events)
    if only:
        shown = shown[shown["event_id"].isin(set(only))]
    ski_note = (" Ski lessons come from the ski sheet, each with its instructor; the Salesforce sign-ups for "
                "the same lessons are on the Ski & Snowboard schedule."
                if day_events["event_id"].isin(ctx.ski_duplicates).any() else "")
    left, right = st.columns([2.2, 1], gap="large")
    with left:
        ui.banner_line(day_events, day, home.PAGE)
        if view == BY_PROGRAM:
            from . import chips
            # The chips' pick may leave only all-day entries (drawn above it): say so, with Show all (cp3a #42).
            empty = (lambda: chips.nothing_matches(words=chips.TIMED_EMPTY)) if only else (
                lambda: st.info(f"Nothing with a start and end time on {day:%a %b} {day.day}."))
            with st.container(key=home.DAY_BOX):
                ui.day_timeline(shown, day, ctx, home.PAGE, max_lanes=1, empty=empty)
                st.caption(BY_PROGRAM_NOTE + ski_note)
        else:
            home._day_view(ctx, view, False, shown, set(C.CALENDARS), day, ski_note)
        if after is not None:
            after()
    with right:
        if rail is not None:
            from . import home_rail
            with st.container(key=home_rail.RAIL_BOX):  # keeps its room while a click redraws it (rb_hold_)
                rail()


def _fourteen(ctx: ui.Context, f: dict, today: date) -> None:
    """The next 14 days under the day, beside the rail: two tables of a week each, every program a row (the five
    with most problems, then Everything else), each day's worst count opening that day's bookings, then the key."""
    ui.section("Next 14 days")
    weeks = "".join(table_html(f, today, part) for part in range((len(f["days"]) + WEEK - 1) // WEEK))
    st.markdown(weeks + f"<p class='rb-c14-key rb-muted'>{html.escape(KEY_LINE)}</p>", unsafe_allow_html=True)


def _cards(ctx: ui.Context, rows: list[dict], day: date, today: date,
           open_program: Callable[[str], None] | None) -> None:
    """The scoreboard on a phone: a card per program, worst first: its name and lessons, its counts (each opening
    what it counts), then a way to open it."""
    from . import home
    with st.container(key=SCOREBOARD):
        ui.section(heading(day, today))
        if not rows:
            st.markdown(f"<p class='rb-pline rb-muted'>{html.escape(home.NO_LINES)}</p>", unsafe_allow_html=True)
            return
        for i, row in enumerate(center.scoreboard(rows)):
            program = str(row["program"])
            head, parts = center.card_words(row)
            with st.container(key=f"rb_center_card_{i}"):
                st.markdown(f"<p class='rb-cc-head'>{home._words(head)}</p>", unsafe_allow_html=True)
                with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                    for kind, text in parts:
                        # People, not bookings: counted, never opened. Lessons that ended short-staffed are said in
                        # words, as the chips say them: no longer one to fix (cp3a walk: the card broke on them).
                        if kind in ("on_time_off", overview.ENDED):
                            st.markdown(f"<p class='rb-sb-zero'>{html.escape(text)}</p>", unsafe_allow_html=True,
                                        width="content")
                        elif kind == "lessons":  # "✓ All 6 lessons ready": every lesson is ready
                            _count(row, "ready", day, "sbp", text)
                        else:
                            _count(row, kind, day, "sbp", text)
                if open_program is not None and program != center.OTHER:
                    _name(program, open_program, count_key(program, "open", "sbp"),
                          "Open the board" if program in OWN_BOARDS else "Open")


def _ahead(f: dict) -> None:
    ui.section("Days ahead that need help")
    lines = center.ahead_lines(f)
    with st.container(key="rb_hold_home_ahead"):
        if not lines:
            st.markdown(f"<p class='rb-pline rb-muted'>{html.escape(NOTHING_AHEAD)}</p>", unsafe_allow_html=True)
            return
        for d, text, _ in lines:
            key = f"home-ahead-{d.isoformat()}"
            st.button(ui.soft_breaks(ui.keep_together(text), mark=ui.ZWSP), key=key, type="tertiary", on_click=ui.set_day, args=(d,),
                      icon=":material/arrow_forward:")
            ui.name_button(key, f"Open {d:%A, %B} {d.day}: {text}")


def render(ctx: ui.Context, day: date, today: date, *, events: pd.DataFrame | None = None,
           rail: Callable[[], None] | None = None, only=frozenset(),
           open_program: Callable[[str], None] | None = None) -> None:
    """The center board (see the module's docstring). `events`: the bookings Whole center shows (None: ctx.events);
    `rail`: draws the rail's parts; `only`: the chips' ids (empty: everything); `open_program`: an on_click callback
    that takes a program's name and opens it on Home (None: names are words)."""
    events = ctx.events if events is None else events
    st.html(f"<style>{CSS}</style>")
    every_conf = every_conflict(ctx)
    rows = todo.program_lines(ctx, day, every_conf, whole=True)
    day_conf = overview.day_conflicts(every_conf, day)
    other = center.other_row(rows, day_conf)
    f = days_ahead(ctx, day, every_conf)
    if ui.is_phone():
        _cards(ctx, rows + ([other] if other else []), day, today, open_program)
        if rail is not None:
            rail()
        _ahead(f)
        return
    from . import chips
    _scoreboard(ctx, rows, day, today, open_program, other=other,
                total=chips.summed(rows, conflicts=day_conf) if rows else None)
    _picture(ctx, day, events, only, rail, after=lambda: _fourteen(ctx, f, today))
