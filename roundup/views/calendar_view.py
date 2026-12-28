"""Calendar: every NAC calendar in one place, Outlook style.

Left rail: a mini month to jump to any day (days with conflicts are
underlined), "My calendars" (each with its own color) to switch calendars on
and off, then more filters and the time grid's scale. Main area: Day, Work
week, Week (the default), Month or Agenda. Click an event for its details;
click a day in Month to open that day. The day is shared with Home and
Program schedules.

Above the calendar, "On screen:" then chips count what is on screen ("✕ 2
need an instructor", "! 3 need people", "⚠︎ 1 with a conflict", "✓ 9 ready") in Home's
one chip look, words and order (views/chips.py), then the Calendar's own
Cancelled and "✎ Changed in Roundup"; a problem with nothing on screen is a
quiet zero. They are its key: picking one shows only those cards (CHIPS).
Leadership's Week opens once a session with the problem chips picked, as
Home's Whole center opens on Only problems (preset_attention); Show all clears
it. Under each day's name in Day, Work week and Week one line sums the day up
("14 lessons · ✕ 2 need an instructor · 18 of 24 volunteers", or "✓ All
ready"; DayLine), and in Agenda under each day's heading. Lessons, and their statuses on the chips and the day's line,
are the bookings Home counts (overview.is_lesson: never an offering nobody has
booked or an all-day container). That line is drawn in the calendar's own
header, which can't be clicked, so a day with problems also gets a "✕ 3 to
fix" chip at the top of its all-day row, as in Month, that lists them
(fix_chips); in Agenda it is the day's first row, drawn as a chip.

Every card leads with one status in an icon and words ("✓ Ready", "! Needs 1
volunteer", "✕ ⚠︎ NO INSTRUCTOR · Conflict"; a conflict's mark sits beside the
status's, and never beside "Ready"), then the booking in words
(readiness.named_title: "Archery · Sample Recovery Center", never "AR - "),
who teaches, "6 of 8 signed up", volunteers and the place. A booking a
published Roundup plan changed lately starts with "✎" in its own text. No card
carries a calendar tag: its color bar does, and My calendars is the key. Text
wraps between words, never mid-word. A time-grid card carries its words in
steps (status + booking + who + when; without who; without when; its status;
its marks) and a container query on the card shows the longest that fits
(card_steps, _steps_css): never a word cut or "…", and the full words stay in
its own text and hover text. Dashed is a conflict's alone: staffing unknown has
a solid grey edge, a hold or a request stripes with a solid edge, time off grey
stripes saying "Time off" and whose (never why), a closure grey hatching. A
week wider than its frame scrolls sideways with its hours column kept in place
(axis_css).
A week card counts volunteers; pointing at it shows everything in its hover
text, with volunteers' names only where the rules allow them
(ui.Context.volunteer_names_ok). The hover text never takes the pointer and
hides while a card is dragged; keyboard focus opens nothing over the next day
(Enter opens the details, with the same words).

The time grid shows the working day stretched to fit what is on screen
(fit_hours), or every hour; 15 minutes, 30 minutes or an hour a row; and
"Fit to screen" fits the whole day and week without scrolling. It opens
scrolled to the first booking shown, or with today on screen an hour before
now (scroll_hour). The now line has a spoken label, and screen-reader users
are pointed to Agenda, a list, in strict time order. Month is five weeks from
this Monday. Day has a "Calendar | Staff lanes" switch for a role that plans:
Staff lanes is Home's Team day (views/team_day.py) for the bookings shown.

On a phone (ui.is_phone) the calendar opens as Agenda, one line a booking
("✕ NO INSTRUCTOR · Pickleball · MPR3" after its start), as it does whenever
lists are chosen in Accessibility & display (ui.use_lists). Today, the arrows
and the view's drop-down share a line, and one "Filters" button after them
("Filters (2 on)") opens the chips, search, a date box, calendars, filters and
Download over the page, as Home's Filters does, so the first booking is on the
first screen.

Each booking shows once (ui.Context.fold_ski): a Salesforce offering sits on
the Outlook or sheet row that says who teaches it, with its sign-ups. Ski
lessons show once, from the ski sheet with the instructor on them; the
Salesforce offerings for the same half days stay off unless "Salesforce ski
sign-ups" is switched on, and the other twins stay folded either way.

Several events on one calendar with the same start and end (a morning of ski
lessons) show as one counted block; click it to list them (GROUP_AT). For a
role that assigns, a block with lessons that need an instructor lists those
first, each with Find someone (open_group, fill.open_fill).
"""
from __future__ import annotations

import functools
import hashlib
import html
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta

import pandas as pd
import streamlit as st
from streamlit_calendar import calendar

from .. import access, assistant, calendars, overview, people, planning, readiness, theme
from .. import config as C
from .. import help as page_help
from .. import rules, ui
from . import chips as home_chips

PAGE = "calendar"
VIEWS = {"Day": "timeGridDay", "Work week": "workWeek", "Week": "timeGridWeek", "Month": "dayGridMonth",
         "Agenda": "agenda"}
TIME_GRID = ("Day", "Work week", "Week")  # the views with hours down the side
WEEKS = ("Work week", "Week")
# How many events on one calendar with the same start and end become one counted block.
# Day has room for more side by side; Agenda is a list, so it always shows every event.
GROUP_AT = {"Day": 6, "Work week": 3, "Week": 3, "Month": 3}
LINE_BREAK = chr(10)  # who goes on its own line under an event's title
CONFLICT = "conflict"
CONFLICT_MARK = "\u26a0\ufe0e"
# A booking a published Roundup plan changed lately (ui.changes, for C.CHANGED_MARK_DAYS): its card's text starts
# with "✎" and its status line ends "Changed in Roundup" (_card_parts: first, so a short Week card never cuts it,
# cp2 #27), its hover text says what changed and when, and a chip counts them.
CHANGED = "changed"
DRAFT = "draft"  # a booking a Roundup draft changes: dotted, with "✎ Draft" (seen only by roles that publish)
DRAFT_FLAG = f"{C.STATUSES['draft']['icon']} {C.STATUSES['draft']['label']}"
# The chips above the calendar, in the order they show: Home's one chip order (views/chips.ORDER) for the five kinds
# both share, then the Calendar's own Cancelled and Changed in Roundup.
CHIPS = (readiness.NO_INSTRUCTOR, readiness.NEEDS, CONFLICT, readiness.UNKNOWN, readiness.READY,
         readiness.CANCELLED, CHANGED)
# The Calendar's chip keys -> Home's (views/chips.py), whose words, order and look they share.
HOME_KINDS = {readiness.NO_INSTRUCTOR: "no_instructor", readiness.NEEDS: "need_people", CONFLICT: "conflicts",
              readiness.UNKNOWN: "staffing_unknown", readiness.READY: "ready"}
# The problem chips (Home's chips.PROBLEMS): quiet at 0, never hidden; Leadership's Week opens with them picked.
PROBLEM_CHIPS = tuple(k for k, home in HOME_KINDS.items() if home in home_chips.PROBLEMS)
MARKS = {**readiness.ICONS, CONFLICT: CONFLICT_MARK, CHANGED: ui.CHANGED_MARK}
CHIPS_HEAD = "On screen:"
# Each row of the time grid stands for this much time (in full words, as everywhere on screen).
SCALES = {"15 minutes": "00:15:00", "30 minutes": "00:30:00", "1 hour": "01:00:00"}
SCALE = "30 minutes"  # to start with
WORK_HOURS = assistant.WORK_HOURS  # always shown; the grid stretches past them to fit the events on screen
CARD_LINE_REM = 0.78 * 1.3  # one line of card text (.78rem at a line height of 1.3)
AGENDA_HINT = ("<p class='rb-sr'>Using a screen reader? Agenda, in the view menu, lists the same events "
               "in order, easier to follow than the grid.</p>")
# Under the small month at the side: its one mark, in words (the Key pop-up that said so is gone).
MINI_NOTE = "Underlined: a day with a conflict."
NOTHING_ON = "Nothing on the calendars you have switched on."
NOTHING_PICKED = "Nothing matches the chips you picked. Show all brings every card back."


# ---------------------------------------------------------------------------
# Where the calendar is pointed (the shared day, see ui.current_day)
# ---------------------------------------------------------------------------
def _anchor(ctx: ui.Context) -> date:
    return ui.current_day(ctx)


def _view() -> str:
    """The view: Week to start with; Agenda on a phone (one line a booking, the first on the first screen) and
    whenever lists are chosen in Accessibility & display."""
    return st.session_state.setdefault("cal_view", "Agenda" if ui.use_lists() or ui.is_phone() else "Week")


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _work_monday(anchor: date) -> date:
    """The Monday of the work week a day is in: a Saturday or Sunday has none, so it's the next one."""
    return _monday(anchor) + timedelta(days=7 if anchor.weekday() >= 5 else 0)


def _range(view: str, anchor: date) -> tuple[date, date]:
    if view == "Day":
        return anchor, anchor
    if view == "Work week":
        return _work_monday(anchor), _work_monday(anchor) + timedelta(days=4)
    if view == "Week":
        return _monday(anchor), _monday(anchor) + timedelta(days=6)
    if view == "Month":  # five weeks from this Monday, never two weeks gone by from the 1st
        return _monday(anchor), _monday(anchor) + timedelta(days=7 * MONTH_WEEKS - 1)
    return anchor, anchor + timedelta(days=6)


MONTH_WEEKS = 5  # Month: this week and the four after it
MONTH_STEP = 4  # Back and Forward move Month four weeks, so its last week is the next one's first


def _shifted(view: str, anchor: date, step: int) -> date:
    if view == "Day":
        return anchor + timedelta(days=step)
    if view == "Month":
        return anchor + timedelta(days=7 * MONTH_STEP * step)
    return anchor + timedelta(days=7 * step)


def _title(view: str, first: date, last: date, short: bool = False) -> str:
    if view == "Day":
        # On a phone (`short`) the month is short, "Sunday, Dec 27, 2026": a date never parts from its month or its
        # year (help.title_words), and "December 27, 2026" whole is wider than a phone's title line at extra-large
        # text, so it broke inside its year ("December 27, 20" / "26", cp3a layout check).
        if short:
            return f"{first:%A}, {first:%b}\u00a0{first.day}, {first.year}"
        return f"{first:%A, %B} {first.day}, {first.year}"
    # As Outlook writes them: "December 14–18, 2026" (a closed en dash inside one month); across months as Program
    # schedules writes a week (programs.week_span), "Dec 28 – Jan 1, 2027", each date whole and short enough that the
    # title keeps to one line beside the view more often (cp3a #4). Word joiners (U+2060, never seen or read out)
    # keep "14–18" whole when a long title wraps.
    if first.month != last.month or first.year != last.year:
        return f"{first:%b}\u00a0{first.day} – {last:%b}\u00a0{last.day}, {last.year}"
    return f"{first:%B} {first.day}\u2060–\u2060{last.day}, {last.year}"


NEXT_WORK_WEEK = "Next work week"


def nothing_booked(view: str, records: list[dict], on, day: date, picked: bool = False) -> str:
    """Day's words over an empty grid (cp3a #52): "Nothing booked in Recreation on Sun Dec 27." when the day holds
    no timed booking (a banner only, or nothing), as Staff lanes says it; "" otherwise, in another view, or with
    chips picked (FullCalendar's own words say nothing is picked)."""
    if view != "Day" or picked or any(not r.get("all_day") and r.get("event_type") != "banner" for r in records):
        return ""
    names = [calendars.label(k) for k in sorted(on or ())]
    when = f"{day:%a %b} {day.day}"
    if not names or len(names) > 2:
        return f"Nothing booked on {when} on the calendars you have switched on."
    return f"Nothing booked in {' and '.join(names)} on {when}."


def title_for(view: str, first: date, last: date, today: date, short: bool = False) -> str:
    """The toolbar's title. Work week on a Saturday or Sunday shows the coming week, and says so. `short`: a phone's,
    whose Day names its month short."""
    words = _title(view, first, last, short)
    if view == "Work week" and today.weekday() >= 5 and first == _monday(today) + timedelta(days=7):
        words += f" · {NEXT_WORK_WEEK}"
    return words


def _go(step: int) -> None:
    ui.set_day(_shifted(_view(), st.session_state[ui.DAY_KEY], step))


def _set_view(key: str = "cal_view_w") -> None:
    st.session_state["cal_view"] = st.session_state.get(key) or _view()


def today_for(ctx: ui.Context) -> date:
    return ui.today(ctx)


# ---------------------------------------------------------------------------
# Look (FullCalendar renders in its own frame, so it gets its colors here)
# ---------------------------------------------------------------------------
_REM_SIZE = re.compile(r"font-size: (\d*\.?\d+)rem")


def _scaled(css: str) -> str:
    """Font sizes follow the text-size setting, which access.frame_css passes in as --rb-text."""
    return _REM_SIZE.sub(r"font-size: calc(\1rem * var(--rb-text, 1))", css)


def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def css_text(text: str) -> str:
    """Text for a quoted CSS `content` string: line breaks become \\A, and quotes, backslashes and
    anything a style sheet could read as its own syntax are escaped."""
    out = []
    for ch in str(text):
        if ch == "\n":
            out.append("\\A ")
        elif ch in "\"'\\<>{};/*&" or ord(ch) < 32 or ord(ch) == 127:
            out.append(f"\\{ord(ch):X} ")
        else:
            out.append(ch)
    return "".join(out)


def status_pal(p: dict[str, str], dark: bool) -> dict[str, str]:
    """The page palette plus the status colors the calendar's own frame needs (roundup/theme.py)."""
    hc = ui.settings().contrast
    red = theme.status_colors(readiness.NO_INSTRUCTOR, dark, hc, p["card"], p["ink"])
    needs = theme.status_colors(readiness.NEEDS, dark, hc, p["card"], p["ink"])
    return {**p, "st_ready": theme.status_colors(readiness.READY, dark, hc)["border"],
            "st_unknown": theme.status_colors(readiness.UNKNOWN, dark, hc)["border"],
            "st_conflict": theme.conflict_colors(dark, hc)["border"], "st_red_fill": red["fill"],
            "st_red_text": red["text"], "st_needs_fill": needs["fill"], "st_needs_text": needs["text"]}


def _css(p: dict[str, str]) -> str:
    if "st_ready" not in p:  # a plain page palette: add the status colors
        p = status_pal(p, ui.is_dark())
    return f"""
.fc {{ font-family: {C.BODY_FONT_STACK}; color: {p['ink']}; background: {p['card']};
  --fc-border-color: {p['grid']}; --fc-page-bg-color: {p['card']}; --fc-neutral-bg-color: {p['surface']};
  --fc-today-bg-color: {p['today']}; --fc-now-indicator-color: {p['heading']}; --fc-non-business-color: {p['surface']}88;
  --fc-list-event-hover-bg-color: {p['surface']}; --fc-highlight-color: {p['today']}; }}
.fc .rb-sr {{ {access.SR_ONLY} }}
.fc .fc-timegrid-now-indicator-arrow .rb-sr {{ display: none !important; }}
.fc-theme-standard .fc-scrollgrid {{ border: 1px solid {p['border']}; border-radius: 10px; overflow: hidden; }}
.fc .fc-col-header-cell {{ padding: .45rem 0 .35rem; background: {p['card']}; text-align: left; }}
.fc .fc-col-header-cell-cushion {{ color: {p['ink']}; font-weight: 600; text-decoration: none; font-size: .9rem;
  padding-left: .55rem !important; }}
/* Today, as in Outlook: a bar across the top of its column and its name in the heading color. */
.fc .fc-col-header-cell.fc-day-today {{ box-shadow: inset 0 3px 0 {p['heading']}; }}
.fc .fc-col-header-cell.fc-day-today .fc-col-header-cell-cushion {{ color: {p['heading']}; font-weight: 800; }}
/* The now line runs under the cards (FullCalendar's own is over them, through their words), over the grid. */
.fc .fc-timegrid-now-indicator-line {{ border-color: {p['heading']}; border-width: 2px 0 0; border-style: dashed;
  z-index: 2; }}
.fc .fc-timegrid-now-indicator-arrow {{ border: none !important; width: 10px; height: 10px; border-radius: 50%;
  background: {p['heading']}; margin-top: -5px !important; right: -5px; left: auto; }}
.fc .fc-timegrid-axis-cushion {{ font-size: .72rem; }}
.fc .fc-timegrid-all-day .fc-daygrid-day-frame, .fc .fc-daygrid-body .fc-timegrid-axis {{ min-height: 0; }}
.fc .fc-timegrid .fc-daygrid-body .fc-daygrid-event {{ margin-top: 1px; margin-bottom: 1px; font-size: .74rem; }}
.fc .fc-daygrid-day-number {{ color: {p['ink']}; text-decoration: none; font-weight: 600; font-size: .85rem; }}
.fc .fc-day-today .fc-daygrid-day-number {{ background: {p['heading']}; color: {p['card']}; border-radius: 999px;
  min-width: 1.6em; text-align: center; margin: 2px; padding: 1px 6px; }}
.fc .fc-day-other .fc-daygrid-day-number {{ color: {p['muted']}; }}
/* A day opens on a click only in Month (its dateClick); a week's all-day row and a day's slots open nothing, so
   they keep the plain arrow. */
.fc .fc-dayGridMonth-view .fc-daygrid-day {{ cursor: pointer; }}
/* A card a planner may drag to a new time (Change this booking opens with it filled in; nothing saves on the drop). */
.fc-event.rb-drag {{ cursor: grab; }}
.fc-event.rb-drag.fc-event-dragging, .fc-event.rb-drag.fc-event-resizing {{ cursor: grabbing; }}
.fc .fc-timegrid-slot {{ height: 1.75em; }}
.fc .fc-timegrid-slot-minor {{ border-top-style: dotted; }}
.fc .fc-timegrid-slot-label-cushion, .fc .fc-timegrid-axis-cushion {{ color: {p['muted']}; font-size: .74rem; }}
.fc-event {{ border-width: 1px !important; border-left-width: 4px !important; border-radius: 5px !important;
  font-size: .78rem; box-shadow: none !important; cursor: pointer; }}
.fc-event.rb-st-no_instructor, .fc-event.rb-st-needs, .fc-event.rb-daycount {{ border-width: 2px !important;
  border-left-width: 6px !important; }}
.fc-event.rb-st-no_instructor .fc-event-title, .fc-event.rb-daycount .fc-event-title {{ font-weight: 700; }}
.fc-event.rb-daycount-conflict {{ border-style: dashed !important; }}
.fc-event.rb-st-ready {{ border-top-color: {p['st_ready']} !important; border-right-color: {p['st_ready']} !important;
  border-bottom-color: {p['st_ready']} !important; }}
/* Staffing unknown: a quiet grey edge, solid (dashed is a conflict's alone). */
.fc-event.rb-st-unknown {{ border-top: 1px solid {p['st_unknown']} !important;
  border-right: 1px solid {p['st_unknown']} !important; border-bottom: 1px solid {p['st_unknown']} !important; }}
.fc-event.rb-st-ready .fc-event-title, .fc-event.rb-st-unknown .fc-event-title, .fc-event.rb-st-none .fc-event-title {{
  font-weight: 500; }}
.fc-event.rb-st-cancelled .fc-event-title {{ text-decoration: line-through; }}
.fc-event.rb-conflict {{ outline: 2px dashed {p['st_conflict']}; outline-offset: 1px; }}
.fc .fc-list-event.rb-st-no_instructor td {{ background: {p['st_red_fill']}; color: {p['st_red_text']}; font-weight: 700; }}
.fc .fc-list-event.rb-st-needs td {{ background: {p['st_needs_fill']}; color: {p['st_needs_text']}; }}
.fc .fc-list-event.rb-st-no_instructor:hover td, .fc .fc-list-event.rb-st-needs:hover td {{ filter: brightness(.97); }}
.fc-event .fc-event-main {{ padding: 1px 4px; }}
.fc-event:hover {{ filter: brightness(0.96); }}
.fc-timegrid-event .fc-event-time {{ font-weight: 600; font-size: .72rem; opacity: .9; }}
.fc-timegrid-event .fc-event-title {{ font-weight: 600; }}
.fc-daygrid-block-event .fc-event-time {{ font-weight: 700; }}
/* A hold or a request: striped, with a solid edge (dashed is a conflict's alone). Time off: grey stripes the other
   way, with a grey edge; a closure: grey hatching. Each also says what it is in words. */
.fc-event.rb-hold, .fc-event.rb-request {{ border-style: solid !important;
  background-image: repeating-linear-gradient(135deg, transparent 0 6px, rgba(127,127,127,.14) 6px 12px); }}
.fc-event.rb-timeoff {{ border-style: solid !important; border-color: {p['st_unknown']} !important;
  background-color: {p['surface']} !important;
  background-image: repeating-linear-gradient(45deg, transparent 0 5px, rgba(127,127,127,.24) 5px 8px); }}
.fc-event.rb-closure {{ border-style: solid !important; border-color: {p['st_unknown']} !important;
  background-color: {p['surface']} !important;
  background-image: repeating-linear-gradient(45deg, transparent 0 6px, rgba(127,127,127,.26) 6px 7px),
    repeating-linear-gradient(135deg, transparent 0 6px, rgba(127,127,127,.26) 6px 7px); }}
.fc .fc-list-event.rb-timeoff td {{ background-image: repeating-linear-gradient(45deg, transparent 0 5px,
  rgba(127,127,127,.18) 5px 8px); }}
.fc .fc-list-event.rb-closure td {{ background-image: repeating-linear-gradient(45deg, transparent 0 6px,
  rgba(127,127,127,.2) 6px 7px), repeating-linear-gradient(135deg, transparent 0 6px, rgba(127,127,127,.2) 6px 7px); }}
.fc-event.rb-draft, .fc-event.rb-estimate {{ border-style: dotted !important; }}
.fc-event.rb-cancelled {{ opacity: .7; }}
.fc-event.rb-cancelled .fc-event-title {{ text-decoration: line-through; }}
.fc-event.rb-group {{ border-width: 2px !important; border-left-width: 4px !important; }}
.fc-timegrid-event-harness-inset .fc-timegrid-event {{ box-shadow: 0 0 0 1.5px {p['card']} !important; }}
.fc-event.rb-group .fc-event-title {{ font-weight: 700; }}
.fc .fc-more-link, .fc .fc-timegrid-more-link {{ color: {p['link']}; font-weight: 700; background: {p['surface']};
  border-radius: 4px; }}
.fc .fc-popover {{ background: {p['card']}; border-color: {p['border']}; border-radius: 8px;
  box-shadow: 0 8px 24px rgba(0,0,0,.18); }}
.fc .fc-popover-header {{ background: {p['surface']}; color: {p['ink']}; font-weight: 700; }}
.fc .fc-list {{ border-radius: 10px; overflow: hidden; border-color: {p['border']}; }}
.fc .fc-list-day-cushion {{ background: {p['surface']} !important; color: {p['heading']}; }}
.fc .fc-list-day-text, .fc .fc-list-day-side-text {{ color: {p['heading']}; text-decoration: none; font-weight: 700; }}
.fc .fc-list-event td {{ color: {p['ink']}; border-color: {p['grid']}; }}
.fc .fc-list-event-time {{ color: {p['muted']}; white-space: nowrap; }}
.fc .fc-list-event-dot {{ border-width: 6px; }}
.fc .fc-list-empty {{ background: {p['card']}; color: {p['muted']}; }}
"""


def _mini_css(p: dict[str, str]) -> str:
    return f"""
.fc {{ font-family: {C.BODY_FONT_STACK}; font-size: .76rem; color: {p['ink']}; background: transparent;
  --fc-border-color: transparent; --fc-page-bg-color: transparent; --fc-today-bg-color: transparent; }}
.fc .fc-toolbar.fc-header-toolbar {{ margin-bottom: .2rem; }}
.fc .fc-toolbar-title {{ font-family: {C.HEADING_FONT_STACK}; font-size: .95rem; font-weight: 700;
  color: {p['heading']}; }}
.fc .fc-button, .fc .fc-button-primary {{ background: transparent !important; border: none !important;
  color: {p['ink']} !important; box-shadow: none !important; padding: .1rem .3rem; }}
.fc .fc-button:hover {{ background: {p['surface']} !important; }}
.fc-theme-standard td, .fc-theme-standard th, .fc-theme-standard .fc-scrollgrid {{ border: none !important; }}
.fc .fc-col-header-cell-cushion {{ color: {p['muted']}; font-weight: 600; text-decoration: none; }}
.fc .fc-daygrid-day-frame {{ min-height: 0 !important; }}
.fc .fc-daygrid-day-top {{ justify-content: center; }}
.fc .fc-daygrid-day-number {{ color: {p['ink']}; text-decoration: none; padding: 3px 0; width: 1.9em;
  text-align: center; border-radius: 999px; }}
.fc .fc-daygrid-day:hover .fc-daygrid-day-number {{ background: {p['surface']}; }}
.fc .fc-day-other .fc-daygrid-day-number {{ color: {p['muted']}; opacity: .7; }}
.fc .fc-day-today .fc-daygrid-day-number {{ background: {p['heading']} !important; color: {p['card']}; font-weight: 700; }}
.fc .fc-daygrid-day-events {{ display: none; }}
.fc .fc-daygrid-day {{ cursor: pointer; }}
.fc .fc-bg-event {{ background: {p['today']}; opacity: 1; border-radius: 6px;
  box-shadow: inset 0 0 0 1.5px {p['heading']}; }}
.fc .fc-bg-event.rb-problem {{ background: transparent !important; box-shadow: inset 0 -3px 0 {p['ink']}; }}
"""


def _look(ev_status: readiness.Status, cal: str, dark: bool, p: dict) -> dict:
    """Colors for one card: red and orange take the whole card; everything else stays quiet on the
    page's card color with the calendar's bar on the left (roundup/theme.py). The bar stays on red,
    orange and cancelled cards too (_bar_css)."""
    contrast = ui.settings().contrast
    sw = calendars.swatch(cal, dark, contrast)
    if ev_status.applies and ev_status.key in (readiness.NO_INSTRUCTOR, readiness.NEEDS, readiness.CANCELLED):
        c = theme.status_colors(ev_status.key, dark, contrast, p["card"], p["ink"])
        return {"backgroundColor": c["fill"], "borderColor": c["border"], "textColor": c["text"]}
    return {"backgroundColor": p["card"], "borderColor": sw["bar"], "textColor": p["ink"]}


def _bar_css(dark: bool, high_contrast: bool, p: dict) -> str:
    """Red, orange and cancelled cards keep their calendar's color bar on the left, with a thin line of
    the page's own color between it and the card's fill; Agenda's dot is always the calendar's color."""
    filled = ".rb-st-no_instructor, .rb-st-needs, .rb-st-cancelled"
    css = [f".fc-event:is({filled}) {{ box-shadow: inset 3px 0 0 {p['card']} !important; }}",
           f".fc-timegrid-event-harness-inset .fc-event:is({filled}) {{ box-shadow: 0 0 0 1.5px {p['card']}, "
           f"inset 3px 0 0 {p['card']} !important; }}"]
    for key in C.CALENDARS:
        bar = calendars.swatch(key, dark, high_contrast)["bar"]
        css.append(f".fc-event.rb-cal-{key}:is({filled}) {{ border-left-color: {bar} !important; }}")
        css.append(f".fc .fc-list-event.rb-cal-{key} .fc-list-event-dot {{ border-color: {bar} !important; }}")
    return "\n".join(css)


def change_mark(ev: dict, ctx) -> str:
    """DRAFT for a booking a Roundup draft changes (only a role that publishes sees one: dotted, "✎ Draft"), CHANGED
    for one a published Roundup plan changed lately (ui.changes: "✎ Changed in Roundup"), else "". A draft wins: it
    is nobody's schedule yet."""
    if planning.is_draft(ev):
        return DRAFT
    return CHANGED if ui.changes(ctx, ev) else ""


def _rooms(ev: dict, title: str) -> list[str]:
    """The rooms on a booking that its place and title don't name already (a room put on it in Roundup, say)."""
    found = ev.get("rooms")
    if not isinstance(found, (list, tuple)):
        return []
    where = str(ev.get("location") or "")
    return [str(r) for r in dict.fromkeys(found) if str(r).strip() and str(r) not in where and str(r) not in title]


_SIGN_UPS = re.compile(r"^(\d+ of \d+)( \+\d+ waitlist)?$")


def signed_up(part: str) -> str:
    """'6 of 8' (people.participants' sign-ups) said in full: '6 of 8 signed up' ('6 of 8 signed up +2 waitlist');
    any other part as it is."""
    found = _SIGN_UPS.match(str(part))
    return f"{found.group(1)} signed up{found.group(2) or ''}" if found else part


def status_line(chip: str, st_: readiness.Status, conflict: bool, changed: bool = False) -> str:
    """A card's first words: its marks, then its status in words. One status: a conflict puts "⚠︎" beside the
    status's mark and "Conflict" after its words ("✕ ⚠︎ NO INSTRUCTOR · Conflict"); a booking that is otherwise
    Ready leads with the conflict alone ("⚠︎ Conflict"), never "✓" or "Ready" beside it (cp3a #26, as
    readiness.card_bits and the program boards say it); a booking a published Roundup plan changed lately leads with
    "✎" and says so last ("✎ ✓ Ready · Changed in Roundup"), so the mark is never the part a short card cuts off
    (cp2 #27)."""
    icon = st_.icon if chip and st_.applies and chip.startswith(st_.icon) else ""
    words = chip[len(icon):].strip() if icon else chip
    if conflict and st_.applies and st_.key == readiness.READY:
        icon, words = "", ""  # never "✓ Ready" beside "⚠︎ Conflict"
    marks = " ".join(x for x in (ui.CHANGED_MARK if changed else "", icon, CONFLICT_MARK if conflict else "") if x)
    said = " · ".join(x for x in (words, "Conflict" if conflict else "", ui.CHANGED_WORDS if changed else "") if x)
    return " ".join(x for x in (marks, said) if x)


def _card_parts(ev: dict, ctx: ui.Context, names: bool, changed_first: bool = False) -> tuple[str, str, list[str]]:
    """(status line, the booking in words, the rest) of a card. The status line is its marks and its status in
    words (status_line: "✓ Ready", "! Needs 1 volunteer", "✓ ⚠︎ Conflict"), then a booking that isn't confirmed
    yet, or that a Roundup draft changes ("✎ Draft"); `changed_first`: a booking a published plan changed lately
    leads with "✎" (the time grid's and Month's cards; Agenda says it in words at its end). The booking is its
    title with the program said in words (readiness.named_title: "Archery · Sample Recovery Center", never "AR -
    ..."); the rest is who teaches, the participants ("6 of 8 signed up"), the volunteers, the place and any room on
    it."""
    status = ev["status"]
    st_ = ctx.status(ev)
    conflict = ev["event_id"] in ctx.conflict_ids
    info = C.STATUSES.get(status, {"icon": "•", "label": status})
    mark = change_mark(ev, ctx)
    booking = "" if status in ("confirmed", "cancelled") else f"{info['icon']} {info['label']}"
    if not booking and mark == DRAFT:
        booking = DRAFT_FLAG
    booking = booking.replace(" ", ui.NBSP, 1)  # "✎ Draft", "◐ Hold": the mark never ends a line without its word
    bits = readiness.card_bits(ev, ui.who(ev, ctx), st_, vol_names=names, roster=ctx.roster, named=True)
    title, rest = bits[0], bits[1:]
    chip = rest.pop(0) if st_.applies and rest else ("– Cancelled" if status == "cancelled" else "")
    flags = " · ".join(x for x in (status_line(chip, st_, conflict, changed_first and mark == CHANGED), booking)
                       if x)
    rooms = _rooms(ev, title)
    return flags, title, [signed_up(x) for x in rest] + ([", ".join(rooms)] if rooms else [])


TIME_OFF = "time off"
CLOSURE = "closure"
TIME_OFF_WORDS = "Time off"  # all a time-off card says about it, with whose it is: never its title's words or a reason


def time_off_parts(ev: dict, ctx: ui.Context) -> tuple[str, str]:
    """A time-off entry's words: ("Time off", whose: "Banks C."). Never the entry's own title, which may carry a
    reason; never a volunteer's name."""
    vols = set(getattr(ctx, "volunteer_ids", ()) or ())
    staff = ev.get("staff") if isinstance(ev.get("staff"), (list, tuple)) else []
    names = [people.short_name(ctx.staff_name(str(s))) for s in staff if str(s) not in vols]
    return TIME_OFF_WORDS, ", ".join(n for n in dict.fromkeys(names) if n)


def place_names(ev: dict, ctx: ui.Context) -> list[str]:
    """The rooms and vehicles on a booking by name, from the snapshot's resources ("Board Room", "Bus 05":
    words.vehicle), never an id alone when the resources list names it."""
    from .. import words
    res = getattr(getattr(ctx, "snap", None), "resources", None)
    named: dict[str, str] = {}
    if res is not None and not getattr(res, "empty", True) and {"resource_id", "name"} <= set(res.columns):
        named = {str(i): str(n) for i, n in zip(res["resource_id"], res["name"]) if str(n).strip()}
    rooms = ev.get("rooms") if isinstance(ev.get("rooms"), (list, tuple)) else []
    vans = ev.get("vehicles") if isinstance(ev.get("vehicles"), (list, tuple)) else []
    out = [named.get(str(r), str(r)) for r in rooms if str(r).strip()]
    out += [words.vehicle(str(v), res) for v in vans if str(v).strip()]
    return list(dict.fromkeys(x for x in out if x))


def phone_line(ev: dict, ctx: ui.Context) -> str:
    """A phone's Agenda line after its time: its status, the booking in words and where ('✕ NO INSTRUCTOR ·
    Pickleball · MPR3'); who and the rest are in Details. Its rooms and vehicles by name (place_names: "Board Room",
    "Bus 05") when it has any, else its place. Time off says only "Time off" and whose."""
    if ev.get("event_type") == TIME_OFF:
        return " · ".join(x for x in time_off_parts(ev, ctx) if x)
    flags, title, _ = _card_parts(ev, ctx, names=False)
    where = ", ".join(p for p in place_names(ev, ctx) if p not in title) or readiness.place(ev)
    return " · ".join(x for x in (flags, title, where if where not in title else "") if x)


# ---------------------------------------------------------------------------
# Cards that step down whole (the time grid: Day, Work week, Week)
# ---------------------------------------------------------------------------
# A time-grid card is only as tall and wide as its booking and its column let it be, so it carries its words in steps,
# longest first: its status (mark and word) with the booking, who is on it and when; then without who; then without
# when; then its status alone; then its marks alone. A CSS container query on the card shows the longest step that fits
# (_steps_css), so no word is ever cut or shortened with "…"; the full words stay in the card's own text (read out,
# FullCalendar's title) and its hover text. Each step's room is worked out here: the narrowest of these widths (in em
# of the card's text) it fits, and how many lines it takes there.
STEP_WIDTHS_EM = (2.5, 3, 3.5, 4, 4.75, 5.5, 6.5, 7.5, 9, 11, 13.5, 16.5, 20, 25, 32, 42, 56)
STEP_MOST_LINES = 14
CARD_FONT_REM = 0.78  # a card's text (.fc-event's font size), times the text size
CARD_PAD_PX = (8, 2)  # .fc-event-main's padding: 4px a side across, 1px top and bottom
_NARROW = set(".,:;'|!il·()[]/\u2019")
_NO_ROOM = "\ufe0e\ufe0f\u2060\u200b"


def _char_em(ch: str) -> float:
    """About how wide one character is, in em of its text (a little wide, never narrow: a step only shows where it
    surely fits)."""
    if ch in _NO_ROOM:
        return 0.0
    if ch in (" ", "\u00a0"):
        return 0.3
    if ch in _NARROW:
        return 0.34
    if ch.isdigit():
        return 0.6
    if ch.isupper():
        return 0.72
    if ch.isalpha():
        return 0.58
    if ord(ch) < 128:
        return 0.62
    return 1.05  # a mark: ✕ ✓ ⚠ ✎ ◐ ▦ –


def text_em(text: str) -> float:
    return sum(_char_em(c) for c in str(text))


def lines_at(text: str, width_em: float) -> int | None:
    """How many lines `text` takes in a box `width_em` wide (its lines break at "\\n" and at plain spaces, never at a
    no-break space or inside a word), or None when a word is wider than the box (it would be cut)."""
    total = 0
    for line in str(text).split("\n"):
        n, used = 1, 0.0
        for word in line.split(" "):
            w = text_em(word)
            if w > width_em:
                return None
            if used and used + 0.3 + w > width_em:
                n, used = n + 1, w
            else:
                used = used + (0.3 if used else 0) + w
        total += n
    return total


def marks_of(flags: str) -> str:
    """A status line's marks alone ("✎ ✕ ⚠︎" of "✎ ✕ ⚠︎ NO INSTRUCTOR · Conflict"; "◐" of "◐ Hold"), or
    ""."""
    out = []
    for w in str(flags).replace(ui.NBSP, " ").split(" "):
        if not w:
            continue
        if w == "·" or any(c.isalnum() for c in w):
            break
        out.append(w)
    return " ".join(out)


def card_steps(ev: dict, ctx: ui.Context, view: str) -> list[str]:
    """A time-grid card's words in steps, longest first, each one shorter and different: status + booking + who +
    when; status + booking + when; status + booking; status (mark and word); its marks. A time-off card says only
    "Time off" and whose (never why); a closure its own words."""
    when = rules.fmt_range(ev["start"], ev["end"])
    if ev.get("event_type") == TIME_OFF:
        flags, title = time_off_parts(ev, ctx)
        rest: list[str] = []
    else:
        flags, title, rest = _card_parts(ev, ctx, view == "Day" and ctx.volunteer_names_ok, changed_first=True)
    who = " · ".join(rest)
    marks = marks_of(flags)
    if marks and flags.startswith(marks) and len(flags) > len(marks):
        # The marks and the first word stay together ("✓ Ready", never "✓" over "Ready"): a card too narrow for both
        # shows its marks alone.
        flags = flags[:len(marks)].replace(" ", ui.NBSP) + ui.NBSP + flags[len(marks):].lstrip(" " + ui.NBSP)
    # A time, a name or a date never splits, and no line starts with "·" (ui.keep_together); the lines break only
    # at the plain spaces left, as lines_at counts them.
    # A card with no status of its own (a van trip, a room booking) has no marks to fall back on: its floor is the first
    # part of its title ("Bus 02" of "Bus 02 · Sample Adult Day Program pickup"), so a narrow card never cuts a word.
    head = re.split(r"\s·\s", title)[0] if title and not flags else ""
    flags, title, who, when, marks, head = (ui.keep_together(x) for x in (flags, title, who, when, marks, head))
    lines = lambda *xs: LINE_BREAK.join(x for x in xs if x)  # noqa: E731
    found = [lines(flags, title, who, when), lines(flags, title, when), lines(flags, title), flags or title,
             marks if flags else head]
    return [s for s in dict.fromkeys(x for x in found if x)]


def block_steps(block: dict, title: str, short: str) -> list[str]:
    """A counted block's words in steps: its line and when; its line; its marks and count."""
    when, title = ui.keep_together(rules.fmt_range(block["start"], block["end"])), ui.keep_together(title)
    return [s for s in dict.fromkeys(x for x in (f"{title}{LINE_BREAK}{when}", title, short) if x)]


def _card_class(cid: str) -> str:
    return "rb-cs-" + hashlib.md5(str(cid).encode()).hexdigest()[:10]


def step_room(steps: list[str], readable: bool = False) -> list[list[tuple[int, int]]]:
    """For each step but the last (which always shows), the (width index, lines) pairs it fits: at each width of
    STEP_WIDTHS_EM where it takes fewer lines than at any narrower one. Empty: it never fits (a word wider than every
    width, or more than STEP_MOST_LINES lines)."""
    widen = 1.1 if readable else 1.0  # the readable font and its letter spacing
    out = []
    for text in steps[:-1]:
        fits, best = [], None
        for i, w in enumerate(STEP_WIDTHS_EM):
            n = lines_at(text, w / widen)
            if n is None or n > STEP_MOST_LINES:
                continue
            if best is None or n < best:
                fits.append((i, n))
                best = n
        out.append(fits)
    return out


def step_classes(cid: str, steps: list[str], readable: bool = False) -> list[str]:
    """A time-grid card's classes for its steps: rb-cs (it steps), its own (its words, _steps_css) and, for each step
    but the last, one per room it fits (rb-s<step>-<width>-<lines>, a shared rule each)."""
    out = ["rb-cs", _card_class(cid)]
    for v, fits in enumerate(step_room(steps, readable), start=1):
        out += [f"rb-s{v}-{i}-{n}" for i, n in fits]
    return out


def step_rule(cls: str, scale: float = 1.0) -> tuple[int, str]:
    """(step, the container query that shows that step on a card with this class): at least the width's room across
    and its lines' height down, in rem at this text size (so with larger text a card steps down sooner)."""
    _, step, i, n = cls.split("-")
    v = int(step[1:])
    font = CARD_FONT_REM * scale
    wide = STEP_WIDTHS_EM[int(i)] * font + CARD_PAD_PX[0] / 16
    tall = int(n) * font * 1.3 + CARD_PAD_PX[1] / 16 - 0.02  # its lines (line height 1.3) and the padding
    sel = (f".fc .fc-timegrid-event-harness > .fc-timegrid-event.{cls} .fc-event-main::before "
           f'{{ content: var(--rb-s{v}) / ""; }}')
    return v, f"@container (min-width: {wide:.3f}rem) and (min-height: {tall:.3f}rem) {{ {sel} }}"


STEP_BASE_CSS = (
    # The card is the box its words are measured in (its size comes from its booking, never from its words).
    ".fc .fc-timegrid-event-harness > .fc-timegrid-event.rb-cs { container-type: size; }\n"
    # FullCalendar's own words stay for screen readers (the card's name); the step that fits is drawn in their place.
    f".fc .fc-timegrid-event-harness > .fc-timegrid-event.rb-cs .fc-event-main-frame {{ {access.SR_ONLY} }}\n"
    ".fc .fc-timegrid-event-harness > .fc-timegrid-event.rb-cs .fc-event-main::before { "
    'content: var(--rb-s0) / ""; display: block; white-space: pre-line; overflow-wrap: normal; word-break: normal; '
    "hyphens: manual; line-height: var(--rb-lh); font-weight: 600; }\n"
    ".fc .fc-timegrid-event-harness > .fc-timegrid-event.rb-cs:is(.rb-st-ready, .rb-st-unknown, .rb-st-none) "
    ".fc-event-main::before { font-weight: 500; }\n"
    ".fc .fc-timegrid-event-harness > .fc-timegrid-event.rb-cs:is(.rb-st-no_instructor, .rb-group) "
    ".fc-event-main::before { font-weight: 700; }\n"
    ".fc .fc-timegrid-event-harness > .fc-timegrid-event.rb-cs.rb-cancelled .fc-event-main::before { "
    "text-decoration: line-through; }")


def _steps_css(fc_events: list[dict], scale: float = 1.0) -> str:
    """The time grid's card steps: each stepping card's words (--rb-s0 the last step, always shown; --rb-s1 the
    longest) and one container query per room a step fits, shortest step first so the longest that fits wins. Takes
    each event's "steps" out (FullCalendar never sees them)."""
    words, rooms = [], set()
    for fc in fc_events:
        steps = fc.pop("steps", None)
        if not steps:
            continue
        names = [f'--rb-s0: "{css_text(steps[-1])}";'] + [f'--rb-s{v}: "{css_text(s)}";'
                                                          for v, s in enumerate(steps[:-1], start=1)]
        words.append(f".fc .fc-timegrid-event.{_card_class(fc['id'])} {{ {' '.join(names)} }}")
        rooms |= {c for c in fc.get("classNames", []) if re.fullmatch(r"rb-s\d+-\d+-\d+", c)}
    if not words:
        return ""
    queries = sorted((step_rule(c, scale) for c in rooms), key=lambda x: -x[0])
    return "\n".join([STEP_BASE_CSS, *words, *(q for _, q in queries)])


def peek_text(ev: dict, ctx: ui.Context) -> str:
    """Everything a week card says, with room to say it (its hover text): calendar and time, status,
    program, who and place, then what Roundup changed on it lately and when ("✎ Changed in Roundup: Emery P. in
    place of Wren G. · 10:45 AM"). Volunteers are named only where the rules allow it, else counted; one who
    picked up a spot is never named in a change."""
    if ev.get("event_type") == TIME_OFF:  # "Time off" and whose, never the entry's own words or a reason
        flags, title, rest = *time_off_parts(ev, ctx), []
    else:
        flags, title, rest = _card_parts(ev, ctx, names=ctx.volunteer_names_ok)
    when = "All day" if ev["all_day"] else rules.fmt_range(ev["start"], ev["end"])
    changed = ui.change_lines(ctx, ev) if change_mark(ev, ctx) == CHANGED else []
    lines = (f"{calendars.label(ev.get('cal', 'other'))} · {when}", flags, title, " · ".join(rest),
             *[f"{ui.CHANGED_LABEL}: {c}" for c in changed[:2]])
    return LINE_BREAK.join(x for x in lines if x)


def _peek_class(event_id: str) -> str:
    return "rb-pk-" + hashlib.md5(str(event_id).encode()).hexdigest()[:10]


def _has_peek(ev: dict, view: str) -> bool:
    """Week cards carry hover text, and so do the one-line cards of Month and the all-day row, whose titles
    end in "…" when the day is narrow. Not a cancelled one: it is dimmed, and its hover text would be."""
    if ev["status"] == "cancelled":
        return False
    return view in WEEKS or view == "Month" or (view == "Day" and bool(ev["all_day"]))


def _low(ev: dict, hours: tuple[int, int]) -> bool:
    """Starts in the lower part of the grid: its hover text opens upward, so it stays on screen."""
    lo, hi = hours
    start = pd.Timestamp(ev["start"])
    return start.hour + start.minute / 60 >= lo + (hi - lo) * 0.55


def _month_row(day: date, month: date) -> tuple[int, int]:
    """(row, rows): the week a day sits in on Month's grid, five weeks from the Monday of `month`'s week (its first
    day: _range)."""
    return (day - _monday(month)).days // 7, MONTH_WEEKS


def _opens_up(ev: dict, view: str, hours: tuple[int, int], month: date | None) -> bool:
    """Its hover text opens upward: a card low in the time grid, or in Month's lower weeks. The all-day row
    opens downward, over the hours."""
    if view == "Month":
        if month is None:
            return False
        row, rows = _month_row(pd.Timestamp(ev["start"]).date(), month)
        return 2 * row >= rows
    return not ev["all_day"] and _low(ev, hours)


def _fc_event(ev: dict, ctx: ui.Context, dark: bool, p: dict, view: str,
              hours: tuple[int, int] = (6, 22), month: date | None = None, phone: bool = False) -> dict:
    """One event for FullCalendar, in the order program managers asked for: status, the booking in words,
    instructor (or NO INSTRUCTOR), participants, volunteers, place. Every card leads with its status
    in an icon and words ("✓ Ready", "! Needs 1 volunteer"); Month, one short line, keeps the marks.
    Day and Agenda name confirmed volunteers where the rules allow it; a week counts them and says the
    rest in its hover text. In Agenda (a list with only a colored dot) the calendar's name leads, so
    nothing is told by color alone; on a phone (`phone`) Agenda is one line a booking (phone_line), its
    program said in its words. No card carries a calendar tag: its color bar does, and My calendars is the key."""
    cal = ev.get("cal", "other")
    status = ev["status"]
    st_ = ctx.status(ev)
    conflict = ev["event_id"] in ctx.conflict_ids
    names = view in ("Day", "Agenda") and ctx.volunteer_names_ok
    mark = change_mark(ev, ctx)
    kind = str(ev.get("event_type") or "")
    if kind == TIME_OFF:  # "Time off" and whose, never the entry's own words or a reason
        flags, title, rest = "", " · ".join(x for x in time_off_parts(ev, ctx) if x), []
    else:
        flags, title, rest = _card_parts(ev, ctx, names, changed_first=view != "Agenda")
    steps: list[str] = []
    if view in TIME_GRID and not ev["all_day"]:
        # Steps, longest first; a container query shows the longest that fits (card_steps, _steps_css). The card's
        # own text is all of it in plain words: read out, and shown whole in a "+2 more" list.
        steps = card_steps(ev, ctx, view)
        text = LINE_BREAK.join(x for x in (flags, title, " · ".join(rest), rules.fmt_range(ev["start"], ev["end"]))
                               if x)
    elif view == "Agenda" and phone:
        text = ui.keep_together(phone_line(ev, ctx) + (f" · {ui.CHANGED_LABEL}" if mark == CHANGED else ""))
    elif view == "Agenda":  # a list: the mark in its words, at its end
        # No line starts with "·" (ui.keep_together keeps it with the word before it, and a time whole).
        text = ui.keep_together(" · ".join(x for x in (calendars.label(cal), flags, title, *rest,
                                                       ui.CHANGED_LABEL if mark == CHANGED else "") if x))
    elif view == "Month":
        ready_clash = conflict and st_.applies and st_.key == readiness.READY  # "⚠︎" alone, never "✓ ⚠︎"
        marks = " ".join(x for x in (ui.CHANGED_MARK if mark == CHANGED else "",
                                     st_.icon if st_.applies and not ready_clash else "",
                                     CONFLICT_MARK if conflict else "") if x)
        if phone:  # a seventh of a phone holds no word: the marks alone (a dot without any), Details says the rest
            text = marks or MONTH_DOT
        else:
            text = f"{marks} {title}" if marks else title
    elif ev["all_day"]:  # the all-day row wraps its words as one paragraph: its parts joined, never run together
        text = ui.keep_together(" · ".join(x for x in (flags, title, *rest) if x))
    else:
        text = LINE_BREAK.join(x for x in (flags, title, " · ".join(rest)) if x)
    fmt = "%Y-%m-%d" if ev["all_day"] else "%Y-%m-%dT%H:%M:%S"
    classes = [f"rb-{status}", f"rb-cal-{cal}", f"rb-st-{st_.key}" if st_.applies else "rb-st-none"]
    if conflict:
        classes.append("rb-conflict")
    if kind == TIME_OFF:
        classes.append("rb-timeoff")  # grey stripes
    elif kind == CLOSURE:
        classes.append("rb-closure")  # grey hatching
    if mark == DRAFT and status != DRAFT:
        classes.append("rb-draft")  # dotted, as a draft booking is; never "Changed in Roundup"
    elif mark == CHANGED:
        classes.append("rb-changed")
    if _has_peek(ev, view):
        classes.append(_peek_class(ev["event_id"]))
        if _opens_up(ev, view, hours, month):
            classes.append("rb-pk-up")
    if steps:
        classes += step_classes(ev["event_id"], steps, ui.settings().readable)
    out = {"id": ev["event_id"], "title": text, "start": ev["start"].strftime(fmt), "end": ev["end"].strftime(fmt),
           "allDay": bool(ev["all_day"]), **_look(st_, cal, dark, p), "classNames": classes,
           # Problems first wherever events stack or share a day.
           "rank": (readiness.RANK[st_.key] if st_.applies else 2.5) - (0.5 if conflict else 0)}
    if steps:
        out["steps"] = steps  # _steps_css takes them out: its words for each step
    return out


CHANGED_MARK_EM = 12  # (kept for older callers) the width under which Month once left the mark out
MONTH_DOT = "\u2022"  # a phone's Month card with no status or change to mark


def _changed_css(p: dict[str, str]) -> str:
    """A changed card (rb-changed) says so in its own text, first ("✎ ✓ Ready · Changed in Roundup", _card_parts), so
    no card is too short for it (cp2 #27: an ::after at the end was cut off Week cards). Its "✎" is drawn in navy
    where it is the first letter of the card's title (the heading color: news, never orange); on a red, orange or
    cancelled card it takes the card's own text color, which has the contrast there."""
    filled = ".rb-st-no_instructor, .rb-st-needs, .rb-st-cancelled"
    return "\n".join([
        f".fc-timegrid-event.rb-changed .fc-event-title::first-letter {{ color: {p['heading']}; font-weight: 800; }}",
        f".fc-event.rb-changed:is({filled}) .fc-event-title::first-letter {{ color: inherit; }}"])


def _on_days(ev: dict, first: date, last: date) -> bool:
    """The event touches a day from first to last (both included)."""
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    return start < pd.Timestamp(last) + pd.Timedelta(days=1) and end > pd.Timestamp(first)


def _peeks_css(singles: list[dict], ctx: ui.Context, view: str, p: dict, first: date | None = None,
               last: date | None = None) -> str:
    """A week card's hover text, beside the card. It is drawn, not read out: the card opens its details
    for that, with Enter too. Only the pointer opens it, and it never takes the pointer (cp2 #22): a Saturday's
    hover text opens over Thursday's and Friday's cards, and a press or a drop there must reach the card under it,
    never grab the Saturday card. It is hidden while a card is dragged or stretched, so it never flickers over a
    drop. Keyboard focus opens nothing, so tabbing never covers the next day. Each card on screen (first to
    last) only sets its words (--rb-peek); one rule draws them.

    Month's cards and the all-day row's (one line each, ending in "…" when the day is narrow) get the same
    hover text, under the card (over it in Month's lower weeks). It grows with the text size and never
    takes more than half the calendar's width, so it stays on screen."""
    cards = [ev for ev in singles if _has_peek(ev, view) and (first is None or _on_days(ev, first, last or first))]
    if not cards:
        return ""
    peek = '.fc-timegrid-event[class*="rb-pk-"]:hover::after'
    line = '.fc-daygrid-event[class*="rb-pk-"]:hover::after'
    flip = {"Week": ("sat", "sun"), "Month": ("sat", "sun"), "Work week": ("thu", "fri")}.get(view, ())
    look = (f"z-index: 20; width: max-content; max-width: min(calc(17rem * var(--rb-text, 1)), 50vw); "
            f"padding: .45rem .6rem; border: 1px solid {p['border']}; border-radius: 8px; "
            f"background: {p['card']}; color: {p['ink']}; box-shadow: 0 8px 24px rgba(0,0,0,.22); font-size: .78rem; "
            "font-weight: 500; line-height: 1.35; white-space: pre-line; text-align: left; text-transform: none; "
            "letter-spacing: 0; text-decoration: none; pointer-events: none; }")
    css = [_scaled(
        # FullCalendar's focus shade is this same ::after stretched over the card: every side is set
        # here, so the hover text takes the size of its words.
        f'{peek} {{ content: var(--rb-peek) / ""; position: absolute; top: -1px; right: auto; bottom: auto; '
        f"left: calc(100% - 2px); {look}"),
        '.fc-timegrid-event.rb-pk-up[class*="rb-pk-"]:hover::after { top: auto; bottom: -1px; }',
        _scaled(f'{line} {{ content: var(--rb-peek) / ""; position: absolute; top: calc(100% - 1px); right: auto; '
                f"bottom: auto; left: 0; {look}"),
        '.fc-daygrid-event.rb-pk-up[class*="rb-pk-"]:hover::after { top: auto; bottom: calc(100% - 1px); }']
    if flip:  # the last days open to the left
        css += [", ".join(f".fc-day-{d} {peek}" for d in flip) + " { left: auto; right: calc(100% - 2px); }",
                ", ".join(f".fc-day-{d} {line}" for d in flip) + " { left: auto; right: 0; }"]
    css += [
        # Never while a card is dragged or stretched (nor on the copy that follows the pointer), so nothing flickers
        # over the drop.
        '.fc-event:is(.fc-event-dragging, .fc-event-resizing, .fc-event-mirror)[class*="rb-pk-"]::after, '
        '.fc:has(.fc-event-dragging, .fc-event-resizing, .fc-event-mirror) .fc-event[class*="rb-pk-"]:hover::after '
        "{ content: none !important; display: none !important; }",
        # The card's hover shade is a filter, which would grey its hover text too.
        '.fc-timegrid-event[class*="rb-pk-"]:hover, .fc-daygrid-event[class*="rb-pk-"]:hover { filter: none; }',
        # Above the next day's cards and the now line.
        ".fc .fc-timegrid-col-events:has(.fc-timegrid-event:hover) { z-index: 6; }",
        ".fc .fc-timegrid-event-harness:has(> .fc-timegrid-event:hover) { z-index: 30 !important; }",
        '.fc .fc-daygrid-event[class*="rb-pk-"]:hover { z-index: 30; }',
        # The all-day row's hover text opens over the hours: its row doesn't scroll, so it needn't clip.
        ".fc .fc-timegrid .fc-scroller-harness:has(> .fc-scroller > .fc-daygrid-body), "
        ".fc .fc-timegrid .fc-scroller:has(> .fc-daygrid-body) { overflow: visible !important; }"]
    css += [f'{".fc-daygrid-event" if view == "Month" or ev["all_day"] else ".fc-timegrid-event"}'
            f'.{_peek_class(ev["event_id"])} {{ --rb-peek: "{css_text(peek_text(ev, ctx))}"; }}' for ev in cards]
    return "\n".join(css)


# ---------------------------------------------------------------------------
# What is on screen: the chips above the calendar and the line under each day
# ---------------------------------------------------------------------------
def chip_phrase(kind: str, n: int, icon: bool = True) -> str:
    """'✕ 2 need an instructor', '! 1 needs people', '⚠︎ 2 with a conflict', '✓ 9 ready', '✎ 3 changed in Roundup'
    (a lesson "needs an instructor", as Home's overview says it). The five kinds Home's chips have say Home's words
    (views/chips.words)."""
    if kind in HOME_KINDS:
        words = f"{n} {home_chips.words(HOME_KINDS[kind], n)}"
    else:
        words = {readiness.CANCELLED: f"{n} cancelled", CHANGED: f"{n} changed in Roundup"}[kind]
    return f"{MARKS[kind]} {words}" if icon else words


def chip_label(kind: str, n: int) -> str:
    """A chip's words on screen: Home's own (views/chips.label: '✕ 1 needs an instructor', its mark held to its number)
    for the five kinds both share, else chip_phrase with its mark held to its number ('✎ 3 changed in Roundup')."""
    if kind in HOME_KINDS:
        return home_chips.label(HOME_KINDS[kind], n)
    return chip_phrase(kind, n).replace(" ", ui.NBSP, 1)


def counts_as_lesson(ev: dict) -> bool:
    """Its status counts on the chips and the day's line: a lesson as Home's chips and program lines count them
    (overview.is_lesson: never an offering nobody has booked, nor an all-day container), or a cancelled booking (the
    Cancelled chip). cp2 #10: the Calendar said '30 lessons' where Home and the TV board said 29."""
    if ev.get("status") == "cancelled":
        return True
    try:
        return overview.is_lesson(ev)
    except KeyError:  # a stand-in row without a source: a staffed program as readiness says it
        return True


def chip_kinds(st_: readiness.Status, conflict: bool, changed: bool = False) -> set[str]:
    """The chips an event counts under: its status (if it is a staffed program), a conflict, and a change a
    published Roundup plan made lately (change_mark). A booking that is otherwise Ready but in a conflict counts as a
    conflict only, as its card says it ("⚠︎ Conflict", never "✓") and Home's chips count it (cp3a #26)."""
    kinds = {st_.key} if st_.applies and not (conflict and st_.key == readiness.READY) else set()
    kinds = kinds | {CONFLICT} if conflict else kinds
    return kinds | {CHANGED} if changed else kinds


def _kinds_of(ev: dict, ctx) -> set[str]:
    st_ = ctx.status(ev)
    if st_.applies and not counts_as_lesson(ev):
        st_ = replace(st_, applies=False)
    return chip_kinds(st_, ev["event_id"] in ctx.conflict_ids, change_mark(ev, ctx) == CHANGED)


def chip_counts(records: list[dict], ctx: ui.Context) -> dict[str, int]:
    """How many of the bookings on screen fall under each chip: a status only on a lesson (counts_as_lesson, as Home
    counts them), a conflict and a change on any booking."""
    out = dict.fromkeys(CHIPS, 0)
    for ev in records:
        for kind in _kinds_of(ev, ctx):
            out[kind] += 1
    return out


def only(events: pd.DataFrame, picked: set[str], ctx: ui.Context) -> pd.DataFrame:
    """The events under any of the picked chips (all of them when none is picked)."""
    if not picked or events.empty:
        return events
    keep = [bool(_kinds_of(e, ctx) & picked) for e in events.to_dict("records")]
    return events[pd.Series(keep, index=events.index, dtype=bool)]


# Each chip looks like the cards it counts (the page's --st-* colors, roundup/theme.py): red and orange
# filled, conflicts dashed (theirs alone), unknown staffing a quiet grey edge,
# ready quiet with its green edge, cancelled grey, changed in Roundup
# navy (theme.CHANGED).
CHIP_LOOK = {readiness.NO_INSTRUCTOR: ("no_instructor", "border", "solid"),
             readiness.NEEDS: ("needs", "border", "solid"),
             CONFLICT: ("conflict", "border", "dashed"),
             readiness.READY: ("ready", "border", "solid"),
             readiness.UNKNOWN: ("unknown", "border", "solid"),
             readiness.CANCELLED: ("cancelled", "mark", "solid"),
             CHANGED: ("changed", "border", "solid")}


def chip_colors(kind: str, dark: bool, high_contrast: bool, card: str, ink: str) -> dict[str, str]:
    """The colors a chip's CSS variables stand for in this theme (for the contrast tests)."""
    name, edge, _ = CHIP_LOOK[kind]
    if kind == CONFLICT:
        c = theme.conflict_colors(dark, high_contrast)
    elif kind == CHANGED:
        c = theme.changed_colors(dark, high_contrast)
    else:
        c = theme.status_colors(kind, dark, high_contrast, card, ink)
    return {"fill": c["fill"], "text": c["text"], "border": c[edge]}


LEGEND_KEY, PICKED_KEY = "cal_chips_pick", "cal_show"
LEGEND_BOX = LEGEND_KEY.removesuffix("_pick")  # views/chips.css styles the pills keyed "<key>_pick"


def legend_css(options: list[str], zeros_past: float = 0.0) -> str:
    """Colors for the chips, by their place in the row, in Home's one chip look (views/chips.css: each chip like the
    cards it counts, a picked one ringed in navy as well as Streamlit's own pressed state): Streamlit gives a pill's
    button no id or name of its own (its buttons are the only children of the row, in the order of the options).
    The Calendar's own Cancelled and Changed in Roundup chips, after Home's five, in the same look. `zeros_past`: the
    row's width in rem (views/chips.row_rem): in a narrower row the quiet zeros are left out (a container query on
    the legend's row) rather than wrap to a line of their own over the calendar."""
    shared = [HOME_KINDS[k] for k in options if k in HOME_KINDS]
    css = home_chips.css(LEGEND_BOX, shared, phone=ui.is_phone()).removeprefix("<style>").removesuffix("</style>")
    box = f".st-key-{LEGEND_KEY}"
    rules_ = [css]
    for i, kind in enumerate(options, start=1):
        if kind in HOME_KINDS:
            continue
        name, edge, style = CHIP_LOOK[kind]
        rules_.append(f"{box} button:nth-of-type({i}) {{ background:var(--st-{name}-fill) !important; "
                      f"color:var(--st-{name}-text) !important; border:2px {style} var(--st-{name}-{edge}) !important; }}")
    # The head ("On screen:") and the quiet zeros ("✕ 0 need an instructor": words, never a button) look as on Home.
    rules_ += [".st-key-cal_chips_box p.rb-chips-head { margin:0; font-weight:700; color:var(--rb-heading); "
               "white-space:nowrap; }",
               ".st-key-cal_chips_box p.rb-chips-zero { margin:0; font-size:.9rem; line-height:1.6; }",
               ".st-key-cal_chips_box span.rb-chip-zero { display:inline-block; white-space:nowrap; "
               "color:var(--rb-muted); border:1px solid var(--rb-border); border-radius:1rem; padding:.05rem .6rem; "
               "margin:.1rem .35rem .1rem 0; }",
               # Streamlit pulls a markdown block's last line up by 1rem: the zeros, wrapped to a line of their own,
               # then ran over the calendar's top edge (the head too, by a hair).
               ".st-key-cal_chips_box [data-testid='stMarkdownContainer']:has(> p.rb-chips-zero, > p.rb-chips-head) "
               "{ margin-bottom:0 !important; }"]
    if not ui.is_phone():
        # The chips take the room beside "On screen:" and wrap inside it, so the head never sits on a line of its own
        # over them (cp3a #35: at 1366 x 768 Leadership's picked chips took three rows and left the grid 205 px).
        rules_.append(f".st-key-cal_chips_box > .st-key-{LEGEND_KEY} {{ flex:1 1 0 !important; width:auto !important; "
                      "min-width:min(100%, 14rem) !important; }")
    if zeros_past:
        rules_ += [".st-key-cal_legend { container-type:inline-size; }",
                   f"@container (max-width: {zeros_past:g}rem) {{ .st-key-cal_chips_box "
                   "[data-testid='stElementContainer']:has(span.rb-chip-zero) { display:none !important; } }"]
    return "<style>" + "\n".join(rules_) + "</style>"


def _picked_changed() -> None:
    st.session_state[PICKED_KEY] = list(st.session_state.get(LEGEND_KEY) or [])


def _show_all() -> None:
    st.session_state[PICKED_KEY] = []


LEAD_PRESET = "_cal_attention_preset"  # Leadership's Week opened once this session with the problem chips picked


def preset_attention(role: str, view: str, counts: dict[str, int]) -> None:
    """Leadership's Week opens on what needs attention, once a session (as Leadership's Whole center on Home opens
    with 'Only problems'): the problem chips with something to show are picked. Show all clears them, and they stay
    cleared; every other role and view opens on everything."""
    if role != "Leadership" or view != "Week" or st.session_state.get(LEAD_PRESET):
        return
    kinds = [k for k in PROBLEM_CHIPS if counts.get(k)]
    if not kinds:
        return  # nothing needs attention on screen yet: try again when something does
    st.session_state[LEAD_PRESET] = True
    st.session_state[PICKED_KEY] = kinds


def _legend(counts: dict[str, int], phone: bool = False, lead=None, box=None):
    """The chips, in Home's one chip look (views/chips.py): "On screen:", then a count of each kind on screen that is
    also the key to the cards' colors and marks, in Home's order and words. Picking one or more shows only those
    cards. A problem kind with nothing on screen is quiet ("✕ 0 need an instructor": words, never a button, never
    hidden) while anything is on screen. On a computer the row ends with the download's slot, at its right, so it is
    drawn even with no chips (Download always has its place); on a phone the download is at the end of the Filters
    panel. `lead` draws first in the row (Day's "Calendar | Staff lanes" switch on a computer, so the toolbar keeps to
    one row at 1366 px). On a phone (`box`: the top of the Filters panel) the chips are drawn there, as Home's are in
    its Filters pop-over, so the first booking is on the first screen. Returns the picked chips and the download's
    slot (None on a phone)."""
    picked = set(st.session_state.get(PICKED_KEY) or [])
    options = [k for k in CHIPS if counts.get(k) or k in picked]
    zeros = [k for k in PROBLEM_CHIPS if not counts.get(k) and k not in picked] if options else []
    if not options and phone:
        return set(), None
    slot = None
    with box if box is not None else st.container(), \
            st.container(key="cal_legend", horizontal=True, vertical_alignment="center", gap="small"):
        if lead is not None and not phone:
            lead()
        if options:
            # The chips start from the remembered choice on every run (the options change with what's on screen).
            st.session_state[LEGEND_KEY] = [k for k in options if k in picked]
            # In a box of their own, which takes the row's room left of Download: chips that don't fit one line
            # wrap inside it, and Download keeps its place at the right of their first line.
            with st.container(key="cal_chips_box", horizontal=True, vertical_alignment="center", gap="small"):
                st.markdown(f"<p class='rb-chips-head'>{CHIPS_HEAD}</p>", unsafe_allow_html=True, width="content")
                st.pills("Show only", options, selection_mode="multi", key=LEGEND_KEY, on_change=_picked_changed,
                         format_func=lambda k: chip_label(k, counts.get(k, 0)), label_visibility="collapsed")
                if zeros:
                    st.markdown(home_chips.zeros_html([HOME_KINDS[k] for k in zeros]), unsafe_allow_html=True,
                                width="content")
            if picked:
                # Beside Download at the row's right (beside the chips on a phone), never a line of its own under
                # chips that wrapped: Leadership's Week opens with chips picked, and the calendar keeps the height.
                st.button("Show all", key="cal_show_all", on_click=_show_all, type="tertiary",
                          icon=":material/close:", help="Show every card again")
        if not phone:
            # The download goes here once the calendar knows what it shows. A container, not st.empty(): an empty
            # slot took the last run's button away at the start of each run, and the calendar jumped up and back.
            slot = st.container(key="cal_download", width="content")
    if options:
        room = 0.0
        if zeros and not phone:  # a phone's chips are in its Filters panel, where they wrap as they must
            words = [CHIPS_HEAD, *(chip_label(k, counts.get(k, 0)) for k in options),
                     *(home_chips.label(HOME_KINDS[k], 0) for k in zeros)]
            switch = lead is not None and st.session_state.get(DAY_MODE_KEY) in DAY_MODES and \
                getattr(lead, "args", ("", ""))[-1] == "Day"  # Day's "Calendar | Staff lanes" switch shares the row
            room = home_chips.row_rem(words, buttons=1 + bool(picked)) + (14.0 if switch else 0.0)
        st.html(legend_css(options, zeros_past=room))
    return picked & set(options), slot


@dataclass(frozen=True)
class DayLine:
    """What one day holds, for the line under its name in the time grid. "Lessons" are the lessons Home's chips,
    program lines and the TV board count (overview.is_lesson, counts_as_lesson): never an offering nobody has booked
    or an all-day container (cp2 #10)."""
    lessons: int = 0
    red: int = 0
    needs: int = 0
    conflicts: int = 0
    unknown: int = 0
    vols_have: int = 0
    vols_need: int = 0

    @property
    def level(self) -> str:
        """The loudest thing on the day: "red", "orange", "conflict", "ok" (all ready) or ""."""
        if self.red:
            return "red"
        if self.needs:
            return "orange"
        if self.conflicts:
            return CONFLICT
        return "ok" if self.lessons and not self.unknown else ""

    def parts(self, icons: bool = True, short: bool = False) -> list[str]:
        """The line's parts; `short` (a week's narrow days) says each problem as its mark and count ("✕ 2"), the
        chips above being their key, so the line keeps to one or two rows."""
        def said(kind: str, n: int) -> str:
            return f"{MARKS[kind]} {n}" if short and icons else chip_phrase(kind, n, icons)
        out = [ui.plural(self.lessons, "lesson")] if self.lessons else []
        for kind, n in ((readiness.NO_INSTRUCTOR, self.red), (readiness.NEEDS, self.needs),
                        (CONFLICT, self.conflicts)):
            if n:
                out.append(said(kind, n))
        if not (self.red or self.needs or self.conflicts):
            if self.unknown:
                out.append(said(readiness.UNKNOWN, self.unknown))
            elif self.lessons:
                out.append(f"{readiness.ICONS[readiness.READY]} All ready" if icons else "All ready")
        vols = readiness.volunteers_text(self.vols_have, self.vols_need)
        return out + ([vols] if vols else [])

    @property
    def text(self) -> str:
        return " · ".join(self.parts())

    @property
    def short_text(self) -> str:
        """'14 lessons · ✕ 2 · 18 of 24 volunteers': Work week's and Week's narrow days (Day says it in words)."""
        return " · ".join(self.parts(short=True))

    @property
    def spoken(self) -> str:
        return ", ".join(self.parts(icons=False))


def day_lines(records: list[dict], first: date, last: date, ctx: ui.Context) -> dict[date, DayLine]:
    """A DayLine for every day from first to last, from the events on screen (cancelled ones need
    nothing, so they aren't counted). Volunteers still needed count whatever status wins: a lesson with
    no instructor can be short of volunteers too."""
    out = {}
    day = first
    while day <= last:
        lo, hi = pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(days=1)
        n = dict.fromkeys(("lessons", "red", "needs", "conflicts", "unknown", "vols_have", "vols_need"), 0)
        for ev in records:
            if ev["status"] == "cancelled" or not (ev["start"] < hi and ev["end"] > lo):
                continue
            st_ = ctx.status(ev)
            n["conflicts"] += ev["event_id"] in ctx.conflict_ids
            if not st_.applies or not counts_as_lesson(ev):
                continue
            n["lessons"] += 1
            n["red"] += st_.key == readiness.NO_INSTRUCTOR
            n["needs"] += st_.key == readiness.NEEDS
            n["unknown"] += st_.key == readiness.UNKNOWN
            have, need = readiness.volunteer_counts(ui.who(ev, ctx), st_, ev)
            n["vols_have"] += have
            n["vols_need"] += need
        out[day] = DayLine(**n)
        day += timedelta(days=1)
    return out


LEVEL_STATUS = {"red": readiness.NO_INSTRUCTOR, "orange": readiness.NEEDS, "ok": readiness.READY}


def day_bar(level: str, dark: bool, high_contrast: bool, card: str) -> str:
    """The bar beside a day's line: red, orange, the conflict color (dashed) or a quiet green, always
    one that shows against the page (3:1)."""
    if level == CONFLICT:
        return theme.conflict_colors(dark, high_contrast)["border"]
    c = theme.status_colors(LEVEL_STATUS[level], dark, high_contrast, card)
    return c["fill"] if _contrast(c["fill"], card) >= 3 else c["border"]


def _glued(part: str) -> str:
    """A part's mark, number and first word held together ('✕ 2 need', '18 of', '✓ All'); the rest breaks
    at its spaces."""
    words = part.split(" ")
    n = 1 if words and not any(ch.isalnum() for ch in words[0]) else 0  # the mark
    if n < len(words) and words[n][:1].isdigit():  # the number
        n += 1
    n = min(n + 1, len(words))  # and the first word
    return " ".join(["\u00a0".join(words[:n]), *words[n:]])


def _nbsp(text: str) -> str:
    """Line breaks between words, never inside one, and never between a part's mark, its number and the word
    after it ('✕ 2 need' / 'an instructor'), nor before a dot ('14 lessons ·' / '✕ 2 need …')."""
    return " · ".join(_glued(part) for part in text.split(" · ")).replace(" · ", "\u00a0· ")


def _day_lines_css(lines: dict[date, DayLine], p: dict, dark: bool, high_contrast: bool, short: bool = False,
                   agenda: bool = False) -> str:
    """The line under each day's name, drawn in the calendar's own header (`agenda`: under each day's heading in
    Agenda, a phone's view, as Day, Work week and Week have it). Its words are read out with the day's name, without
    the marks. A part too long for a narrow day (compact spacing, Fit to screen, a phone) breaks between its words,
    never inside one, rather than run into the next day's name. `short` (Work week and Week): the problems as their
    marks and counts (DayLine.short_text); read out in words all the same."""
    if agenda:
        line = ".fc .fc-list-day .fc-list-day-cushion::after"
        cell = ".fc .fc-list-day[data-date=\"{}\"] .fc-list-day-cushion::after"
        look = "display: block; clear: both; margin: .3rem 0 0; padding-left: .45rem; font-size: .8rem; "
    else:
        line = ".fc .fc-col-header-cell .fc-scrollgrid-sync-inner::after"
        cell = ".fc .fc-col-header-cell[data-date=\"{}\"] .fc-scrollgrid-sync-inner::after"
        look = "display: block; margin: .25rem .4rem 0 .55rem; padding-left: .4rem; font-size: .72rem; "
    css = [_scaled(f"{line} {{ {look}"
                   f"border-left: 3px solid transparent; font-weight: 500; line-height: 1.3; "
                   f"letter-spacing: 0; white-space: normal; overflow-wrap: normal; word-break: normal; "
                   f"text-align: left; text-transform: none; color: {p['muted']}; }}")]
    for day, summary in sorted(lines.items()):
        if not summary.text:
            continue
        loud = summary.level in ("red", "orange", CONFLICT)
        bar = day_bar(summary.level, dark, high_contrast, p["card"]) if summary.level else "transparent"
        shown, said = css_text(_nbsp(summary.short_text if short else summary.text)), css_text(summary.spoken)
        css.append(f'{cell.format(day.isoformat())} {{ '
                   f'content: "{shown}"; content: "{shown}" / "{said}"; border-left-color: {bar}; '
                   f"border-left-style: {'dashed' if summary.level == CONFLICT else 'solid'}; "
                   f"color: {p['ink'] if loud else p['muted']}; font-weight: {700 if loud else 500}; }}")
    return "\n".join(css)


# ---------------------------------------------------------------------------
# Hours of the time grid
# ---------------------------------------------------------------------------
# (first hour, last hour) of the time grid: the working day, stretched to every timed event on screen between first
# and last; one that runs past midnight stretches it only to the hours it starts and ends in, where those days are
# on screen, so one overnight trip doesn't turn the whole week into midnight to midnight. The day panel's too.
fit_hours = assistant.fit_hours


def now_label(now) -> str:
    """'Now, 10:42 AM': what a screen reader says at the now line."""
    return f"Now, {rules.fmt_time(pd.Timestamp(now))}"


def _kept(key: str, default):
    """A choice that outlives its widget: the time controls show only with the time grid."""
    return st.session_state.get(f"_{key}", default)


def _keep(key: str) -> None:
    st.session_state[f"_{key}"] = st.session_state.get(key)


def _scale() -> str:
    """The kept scale, or the one to start with if it is no longer a choice (an older name)."""
    kept = _kept("cal_scale", SCALE)
    return kept if kept in SCALES else SCALE


TIME_DEFAULTS = {"cal_scale": SCALE, "cal_all_hours": False, "cal_fit": False}


def _time_controls(wide: bool) -> None:
    for key, default in TIME_DEFAULTS.items():
        st.session_state[key] = _scale() if key == "cal_scale" else _kept(key, default)
    st.markdown("<div class='rb-calhead'>Time</div>", unsafe_allow_html=True)
    row = st.columns(3, vertical_alignment="bottom") if wide else [st.container()] * 3
    row[0].segmented_control("Scale", list(SCALES), key="cal_scale", on_change=_keep, args=("cal_scale",),
                             required=True, help="How much time each row of the grid stands for.")
    row[1].toggle("All hours", key="cal_all_hours", on_change=_keep, args=("cal_all_hours",),
                  help="Midnight to midnight. Off: the working day, 8 AM to 5 PM, stretched to fit what's on the "
                       "calendar.")
    row[2].toggle("Fit to screen", key="cal_fit", on_change=_keep, args=("cal_fit",),
                  help="The whole day and week on the screen, with smaller rows and no scrolling sideways. Off: "
                       + ("every hour and day gets room, and a week wider than the screen scrolls sideways (Shift "
                          "and the mouse wheel)." if _roomy() else "rows keep their height, and a long day scrolls."))


# ---------------------------------------------------------------------------
# Counted blocks and Month's day chips
# ---------------------------------------------------------------------------
def grouped_events(records: list[dict], need: int | None, first: date | None = None,
                   last: date | None = None) -> tuple[list[dict], list[dict]]:
    """Split events into the ones shown singly and the counted blocks.

    A block is `need` or more live, timed events on one calendar with the same start and end.
    Lodge stays run for nights on end, one bar per room; when `need` or more rooms are booked on
    any night between `first` and `last` they become one block per night instead.
    Returns (single events, blocks); a block is {"id", "cal", "start", "end", "events"}, plus
    "all_day" and "label" for a lodge night.
    """
    if not need:
        return records, []
    slots: dict[tuple, list[dict]] = {}
    singles: list[dict] = []
    stays: list[dict] = []
    for ev in records:
        if ev["status"] == "cancelled":
            singles.append(ev)
        elif ev["event_type"] == "lodge stay" and ev["all_day"] and first and last:
            stays.append(ev)
        elif ev["all_day"]:
            singles.append(ev)
        else:
            slots.setdefault((ev.get("cal", "other"), ev["start"], ev["end"]), []).append(ev)
    blocks = []
    for (cal, start, end), evs in slots.items():
        if len(evs) < need:
            singles += evs
            continue
        digest = hashlib.md5("|".join(sorted(e["event_id"] for e in evs)).encode()).hexdigest()[:10]
        blocks.append({"id": f"grp-{digest}", "cal": cal, "start": start, "end": end, "events": evs})
    nights: dict[pd.Timestamp, list[dict]] = {}
    for ev in stays:
        night = max(ev["start"].normalize(), pd.Timestamp(first))
        while night < ev["end"] and night <= pd.Timestamp(last):
            nights.setdefault(night, []).append(ev)
            night += pd.Timedelta(days=1)
    if nights and max(len(evs) for evs in nights.values()) >= need:
        for night, evs in sorted(nights.items()):
            blocks.append({"id": f"grp-lodge-{night:%Y%m%d}", "cal": "lodge", "start": night,
                           "end": night + pd.Timedelta(days=1), "events": evs, "all_day": True,
                           "label": f"{len(evs)} lodge room{'' if len(evs) == 1 else 's'}"})
    else:
        singles += stays
    return singles, blocks


def _block_label(block: dict) -> str:
    return block.get("label") or ui.cluster_label(block["events"])


def _block_status(block: dict, ctx: ui.Context) -> tuple[readiness.Status, dict[str, int], bool]:
    sts = [ctx.status(e) for e in block["events"]]
    worst = min((x for x in sts if x.applies), key=lambda x: readiness.RANK[x.key], default=None)
    counts = {k: sum(1 for x in sts if x.applies and x.key == k) for k in (readiness.NO_INSTRUCTOR, readiness.NEEDS)}
    conflict = any(e["event_id"] in ctx.conflict_ids for e in block["events"])
    return worst or readiness.Status(readiness.UNKNOWN, "", applies=False), counts, conflict


def _fc_block(block: dict, ctx: ui.Context, dark: bool, p: dict, name_calendar: bool = False,
              short: bool = False, stepped: bool = False) -> dict:
    """A counted block's card. `short` (Month on a phone, a seventh of its width): its marks and count alone
    ("✕ ⚠︎ ▦ 6", plain spaces, so with extra-large text the count wraps under its marks rather than end in "…");
    its list says the rest. `stepped` (the time grid): its words in steps, as a booking's card (block_steps): its
    line and when, its line, its marks and count."""
    worst, counts, conflict = _block_status(block, ctx)
    pending = sum(1 for e in block["events"] if e["status"] in C.PENDING_STATUSES)
    problems = [chip_phrase(k, counts[k]) for k in (readiness.NO_INSTRUCTOR, readiness.NEEDS) if counts[k]]
    # A booking in it a published Roundup plan changed lately: counted in words, last (its own card, once the chip
    # picks it out, says what changed).
    changed = sum(1 for e in block["events"] if change_mark(e, ctx) == CHANGED)
    # Its problems first, as every card leads with its status ("✕ 2 need an instructor · ▦ 6 ski lessons").
    title = " · ".join(x for x in [*problems, f"{CONFLICT_MARK} Conflict" if conflict else "", f"▦ {_block_label(block)}",
                                   f"{pending} not confirmed" if pending else "",
                                   chip_phrase(CHANGED, changed) if changed else ""] if x)
    if name_calendar:
        title = f"{calendars.label(block['cal'])} · {title}"
    marks = " ".join(x for x in [*(MARKS[k] for k in (readiness.NO_INSTRUCTOR, readiness.NEEDS) if counts[k]),
                                 CONFLICT_MARK if conflict else "", f"▦ {len(block['events'])}"] if x)
    if short:
        title = marks
    steps = block_steps(block, title, marks) if stepped and not block.get("all_day") else []
    fmt = "%Y-%m-%d" if block.get("all_day") else "%Y-%m-%dT%H:%M:%S"
    loud = worst.applies and worst.problem
    classes = ["rb-confirmed", f"rb-cal-{block['cal']}", "rb-group", f"rb-st-{worst.key}" if loud else "rb-st-none"]
    if conflict:
        classes.append("rb-conflict")
    if steps:
        classes += step_classes(block["id"], steps, ui.settings().readable)
    when = f"{LINE_BREAK}{rules.fmt_range(block['start'], block['end'])}" if steps else ""
    out = {"id": block["id"], "title": title + when, "start": block["start"].strftime(fmt),
           "end": block["end"].strftime(fmt), "allDay": bool(block.get("all_day")),
           **_look(worst, block["cal"], dark, p), "classNames": classes,
           "rank": readiness.RANK[worst.key] if loud else 2.5}
    if steps:
        out["steps"] = steps
    return out


def fix_chips(view: str, records: list[dict], ctx: ui.Context, dark: bool,
              p: dict, phone: bool = False) -> tuple[list[dict], dict[str, dict]]:
    """One chip per day that has problems ("✕ 3 to fix"), at the top of the day in Month and at the top of
    its all-day row in the time grid, just under the line that counts them (that line is drawn in the
    calendar's own header, which can't be clicked). It looks like the day's loudest problem, as the
    line's bar does: red when an instructor is missing, orange when people are, else a conflict's dashed
    edge. Each opens the list of that day's problems, like a counted block. In Agenda it is the first row of its day,
    under the day's summary line (_day_lines_css, agenda=True), drawn as a chip in the same look (FIX_LIST_CSS). A day
    gone by gets none (Utah's today, ui.today; cp3a #35). In Month on a phone (`phone`), a seventh of its width, it
    says its mark and count alone ("✕ 3"); its list says the rest."""
    today = ui.today(ctx)
    by_day: dict[date, list[dict]] = {}
    for ev in records:
        if ev["start"].date() < today:  # a day gone by has nothing left to fix (cp3a #35)
            continue
        st_ = ctx.status(ev)
        if (st_.applies and st_.problem and counts_as_lesson(ev)) or ev["event_id"] in ctx.conflict_ids:
            by_day.setdefault(ev["start"].date(), []).append(ev)
    hc = ui.settings().contrast
    out, blocks = [], {}
    for d, evs in sorted(by_day.items()):
        keys = {ctx.status(e).key for e in evs if ctx.status(e).applies and counts_as_lesson(e)}
        kind = next((k for k in (readiness.NO_INSTRUCTOR, readiness.NEEDS) if k in keys), CONFLICT)
        c = (theme.conflict_colors(dark, hc) if kind == CONFLICT
             else theme.status_colors(kind, dark, hc, p["card"], p["ink"]))
        bid = f"day-{d:%Y%m%d}"
        blocks[bid] = {"id": bid, "cal": "other", "start": pd.Timestamp(d), "end": pd.Timestamp(d) + pd.Timedelta(days=1),
                       "events": evs, "all_day": True, "day": True, "label": f"{len(evs)} to fix"}
        # A phone's seventh with extra-large text holds "✕" but not always "✕ 12": the count may wrap under its mark
        # (a plain space), never end in "…".
        words = f"{MARKS[kind]} {len(evs)}" if phone and view == "Month" else f"{MARKS[kind]} {len(evs)} to fix"
        out.append({"id": bid, "title": words, "start": d.isoformat(),
                    "end": (d + timedelta(days=1)).isoformat(), "allDay": True, "backgroundColor": c["fill"],
                    "borderColor": c["border"], "textColor": c["text"],
                    "classNames": ["rb-daycount", f"rb-fix-{kind}"] + (["rb-daycount-conflict"] if kind == CONFLICT
                                                                       else []), "rank": -1,
                    "first": 1})  # Agenda's eventOrder: the first row of its day
    return out, blocks


def fix_list_css(dark: bool, high_contrast: bool, p: dict) -> str:
    """Agenda's "3 to fix" row: its words as a chip in the day's loudest look (red filled, orange filled, a conflict's
    dashed edge), as in Day and Week, on a row that wraps whole."""
    css = [".fc .fc-list-event.rb-daycount, .fc .fc-list-event.rb-daycount.rb-daycount-conflict { "
           "border-width: 0 !important; outline: none; }",
           ".fc .fc-list-event.rb-daycount .fc-list-event-title a { display: inline-block; padding: .05rem .6rem; "
           "border-radius: 999px; border-width: 2px; border-style: solid; font-weight: 700; white-space: normal; "
           "text-decoration: none; }"]
    for kind in (readiness.NO_INSTRUCTOR, readiness.NEEDS, CONFLICT):
        c = (theme.conflict_colors(dark, high_contrast) if kind == CONFLICT
             else theme.status_colors(kind, dark, high_contrast, p["card"], p["ink"]))
        css.append(f".fc .fc-list-event.rb-fix-{kind} .fc-list-event-title a {{ background: {c['fill']}; "
                   f"color: {c['text']}; border-color: {c['border']}; "
                   f"border-style: {'dashed' if kind == CONFLICT else 'solid'}; }}")
    return "\n".join(css)


def _block_heading(block: dict) -> str:
    start = block["start"]
    if block.get("day"):  # a day's "to fix" chip: 'Tue Dec 15 · 3 to fix'
        return f"{start:%a %b} {start.day} · {_block_label(block)}"
    when = (f"night of {start:%a %b} {start.day}" if block.get("all_day")
            else f"{start:%a %b} {start.day}, {rules.fmt_range(start, block['end'])}")
    return f"{calendars.label(block['cal'])} · {_block_label(block)} · {when}"


# ---------------------------------------------------------------------------
# Pieces of the page
# ---------------------------------------------------------------------------
DAY_MODES = ("Calendar", "Staff lanes")  # Day's switch: the calendar, or the staff as lanes (views/team_day.py)
DAY_MODE_KEY = "cal_day_mode"
FILTERS = "Filters"  # a phone's one button for the view, search, calendars and filters


def day_mode(ctx: ui.Context, view: str) -> str:
    """Day's picture: "Staff lanes" when picked, for a role that plans (the Team day shows nothing to anyone else);
    "Calendar" otherwise."""
    if view != "Day" or not ui.plans_here(ctx):
        return DAY_MODES[0]
    picked = st.session_state.get(DAY_MODE_KEY)
    return picked if picked in DAY_MODES else DAY_MODES[0]


def _day_switch(ctx: ui.Context, view: str) -> None:
    if view != "Day" or not ui.plans_here(ctx):
        return
    if st.session_state.get(DAY_MODE_KEY) not in DAY_MODES:
        st.session_state[DAY_MODE_KEY] = DAY_MODES[0]
    st.segmented_control("Show the day as", list(DAY_MODES), key=DAY_MODE_KEY, required=True,
                         label_visibility="collapsed",
                         help="Calendar: the day's bookings. Staff lanes: each person on them a row across the day, "
                              "with the lessons nobody teaches pinned above.")


def filters_on() -> int:
    """How many of the panel's choices aren't as they start: a search, each chip picked, each More filter in use, and
    the switches turned on (a phone's 'Filters (2 on)', as Home's)."""
    ss = st.session_state
    n = int(bool(str(ss.get("cal_q") or "").strip())) + len(ss.get(PICKED_KEY) or [])
    n += sum(1 for k in ("cal_staff", "cal_loc", "cal_status", "cal_prog") if ss.get(k))
    n += sum(1 for k in ("cal_shifts", "cal_cancelled", "cal_ski_signups") if ss.get(k))
    return n


def _toolbar(ctx: ui.Context, view: str, first: date, last: date, phone: bool):
    """Today, back, forward, the title and the view, on one row on a computer (ui.inject_css says how it fits at
    1366 px with the menu open; Download is at the end of the chips' row, _legend, and Day's "Calendar | Staff lanes"
    switch at its start, so the toolbar never wraps for it). On a phone Today, the arrows, the view's drop-down and
    one "Filters" button follow the title: the button opens the chips, search, calendars and filters (and Day's
    switch), as Home's Filters does, so the first booking is on the first screen. Returns that panel on a phone (None
    on a computer)."""
    today = today_for(ctx)
    panel = None
    # A row that wraps on a narrow screen (st.columns would stack every button on its own line).
    with st.container(key="cal_toolbar", horizontal=True, vertical_alignment="center", gap="small"):
        st.button("Today", key="cal_today", on_click=ui.set_day, args=(today,),
                  help=f"Go to {today:%A, %B} {today.day}")
        st.button("", key="cal_prev", on_click=_go, args=(-1,), icon=":material/chevron_left:", help="Back")
        st.button("", key="cal_next", on_click=_go, args=(1,), icon=":material/chevron_right:", help="Forward")
        with page_help.title_row("cal_title"):
            page_help.title_beside(PAGE, "Calendar", title_for(view, first, last, today, short=phone),
                                   "" if view == "Agenda" else AGENDA_HINT)
        # A phone has no room for five choices in a row, or for a five-day grid.
        views = [v for v in VIEWS if v != "Work week" or view == v] if phone else list(VIEWS)
        key = "cal_view_menu" if phone else "cal_view_w"
        if st.session_state.get(key) != view:
            st.session_state[key] = view  # e.g. a click on a day in Month opened Day
        if phone:
            # The view stays a drop-down in the toolbar, where it always was (Today, the arrows and it on one line);
            # the Filters button after it holds what the folded panel held (it wraps under them where it must).
            st.selectbox("View", views, key=key, on_change=_set_view, args=(key,), label_visibility="collapsed")
            n = filters_on()
            panel = st.popover(f"{FILTERS} ({n} on)" if n else FILTERS, icon=":material/filter_list:")
            with panel:
                _day_switch(ctx, view)
        else:
            st.segmented_control("View", views, key=key, on_change=_set_view, args=(key,), required=True,
                                 label_visibility="collapsed")
    return panel


def _download(slot, in_view: pd.DataFrame, ctx: ui.Context, first: date, phone: bool) -> None:
    if slot is None:
        return
    if phone:  # at the end of the folded panel, so the toolbar keeps to one line
        with slot.container():
            st.markdown("<div class='rb-calhead'>Download this view</div>", unsafe_allow_html=True)
            ui.downloads(in_view.sort_values("start"), ctx, f"calendar-{first:%Y%m%d}", key="cal")
        return
    # At the right end of the chips' row (_legend), so the toolbar keeps to one row.
    with slot, st.popover("Download", icon=":material/download:",
                          help="What this view shows, as a spreadsheet or a calendar file"):
        ui.downloads(in_view.sort_values("start"), ctx, f"calendar-{first:%Y%m%d}", key="cal")


def _problem_days(ctx: ui.Context) -> set[date]:
    v = ui.active_violations(ctx)
    return set(v["date"]) if not v.empty else set()


MINI_HEIGHT = 262  # px, the small month's frame

# A calendar whose key changes (another day, or a click) is drawn again in a new frame, and Streamlit shows a
# short placeholder until it is ready. Its box keeps its height meanwhile, so what is below it doesn't jump up
# and back. (The big calendar's frame height is the page's: ui.py's .st-key-cal_frame iframe rule.)
HOLD_CSS = (f"<style>.st-key-cal_mini {{ min-height: {MINI_HEIGHT}px; }}\n"
            "@media (min-width: 768px) { .st-key-cal_frame { "
            "min-height: max(420px, calc(100dvh - var(--rb-cal-top, 300px) - 14px)); } }</style>")


def _mini_month(ctx: ui.Context, anchor: date, first: date, last: date, p: dict, dark: bool) -> None:
    options = {
        "initialView": "dayGridMonth", "initialDate": anchor.isoformat(), "timeZone": "UTC",
        "now": today_for(ctx).isoformat(), "firstDay": 1, "fixedWeekCount": False, "height": MINI_HEIGHT,
        "headerToolbar": {"left": "title", "center": "", "right": "prev,next"},
        "titleFormat": {"month": "long", "year": "numeric"}, "dayHeaderFormat": {"weekday": "narrow"},
    }
    span = [{"start": first.isoformat(), "end": (last + timedelta(days=1)).isoformat(), "display": "background"}]
    month0 = anchor.replace(day=1) - timedelta(days=7)
    span += [{"start": d.isoformat(), "end": (d + timedelta(days=1)).isoformat(), "display": "background",
              "classNames": ["rb-problem"]} for d in sorted(_problem_days(ctx)) if month0 <= d <= month0 + timedelta(days=50)]
    key = f"mini-{anchor:%Y%m}-{first}-{int(dark)}-{len(span)}-{ui.nonce('mini')}"
    calendar(events=span, options=options, custom_css=access.frame_css(ui.settings()) + _scaled(_mini_css(p)),
             callbacks=["dateClick"], key=key, on_change=functools.partial(_mini_clicked, key))


def _mini_clicked(key: str) -> None:
    """A day picked in the small month: the calendar goes there in the same run (on_change runs before it).
    Bumping the key gives the small month a fresh state, so the same day can be picked again."""
    state = st.session_state.get(key)
    if not (isinstance(state, dict) and state.get("callback") == "dateClick"):
        return
    picked = str(state.get("dateClick", {}).get("date", ""))[:10]
    try:
        ui.set_day(date.fromisoformat(picked))
    except ValueError:
        return
    ui.bump("mini")


PLACEHOLDERS = {"cal_staff": "Everyone", "cal_loc": "Every place", "cal_status": "Every kind",
                "cal_prog": "All programs"}
# The search box's hint; on a phone with larger text a shorter one, since the longer was cut in the Filters panel.
SEARCH_HINT, SEARCH_HINT_SHORT = "Search titles, groups, places", "Search bookings"


def _more_filters(events: pd.DataFrame, ctx: ui.Context, folded: bool = True, wide: bool = False) -> pd.DataFrame:
    """Staff, location, status and program filters. Unfolded when the whole rail is already in a
    fold-out: Streamlit doesn't allow one fold-out inside another. Wide puts the four in a row."""
    box = st.expander("More filters", icon=":material/filter_list:") if folded else st.container()
    with box:
        if not folded:
            st.markdown("<div class='rb-calhead'>More filters</div>", unsafe_allow_html=True)
        cols = st.columns(4) if wide else [st.container()] * 4
        # Staff only: a list of names isn't one of the places a volunteer may be named (Day and Agenda, a Week
        # card's hover text, Details), so volunteers are never among its choices.
        vols = ctx.volunteer_ids
        staff_ids = sorted({s for ids in events["staff"] for s in ids if s not in vols}, key=ctx.staff_name)
        # Each says in words what it shows with nothing picked, never Streamlit's own "Choose options".
        people = cols[0].multiselect("Staff", staff_ids, format_func=ctx.staff_name, key="cal_staff",
                                     placeholder=PLACEHOLDERS["cal_staff"])
        locs = cols[1].multiselect("Location", sorted(x for x in events["location"].unique() if x), key="cal_loc",
                                   placeholder=PLACEHOLDERS["cal_loc"])
        statuses = cols[2].multiselect("Status", [s for s in C.STATUSES if s in set(events["status"])],
                                       format_func=ui.status_text, key="cal_status",
                                       placeholder=PLACEHOLDERS["cal_status"])
        codes = sorted({code for pc in events["program_code"] for code in pc.split("/") if code},
                       key=lambda k: (readiness.program_name(k) or k).casefold())
        # A program by its name ("Archery"), never its code alone.
        progs = cols[3].multiselect("Program", codes, format_func=lambda k: readiness.program_name(k) or k,
                                    key="cal_prog", placeholder=PLACEHOLDERS["cal_prog"])
    if people:
        events = events[events["staff"].apply(lambda s: bool(set(s) & set(people)))]
    if locs:
        events = events[events["location"].isin(locs)]
    if statuses:
        events = events[events["status"].isin(statuses)]
    if progs:
        events = events[events["program_code"].apply(lambda pc: bool(set(pc.split("/")) & set(progs)))]
    return events


def _search(events: pd.DataFrame, query: str) -> pd.DataFrame:
    if not query or events.empty:
        return events
    hay = (events["title"] + " " + events["group_name"] + " " + events["location"] + " " + events["program"] + " "
           + events["notes"]).str.lower()
    return events[hay.str.contains(query.lower(), regex=False)]


def _roomy() -> bool:
    return ui.settings().calendar == "roomy"


def _day_stack(roomy: bool) -> int:
    """How many cards Day puts side by side before "+2 more". A phone's one column has room for three, or two
    with larger text, so a card's time never shrinks to "1…"."""
    if ui.is_phone():
        return 3 if ui.text_scale() < 1.25 else 2
    return 4 if roomy else 5


# Inside the calendar's frame the calendar is "100vh" tall: the frame's own height, which the page's CSS sets
# (the component scopes custom CSS to its wrapper, so html and body can't be styled from here).
FILL_CSS = "\n.fc { overflow: hidden; }"

# Roomy: the narrowest a day may get in the time grid, and the height of one row (both grow with the text
# size). Past that the grid scrolls instead of squeezing. Fit to screen makes the rows small enough for the
# whole day to fit, and the calendar stretches them to fill the frame.
DAY_MIN_REM = {"Week": 10, "Work week": 10, "Day": 0}
# A frame that holds the week's seven days at this width shows them all, narrower (beside the menu at 1366 px:
# 56.5rem of a 59rem frame). A narrower frame (a phone, a tablet, bigger text) scrolls sideways with roomy days.
DAY_FIT_REM = {"Week": 7.5}
SLOT_EM = {True: 2.6, False: 1.75}
FIT_SLOT_EM = 0.85
MORE_LANE = "calc(2rem * var(--rb-text, 1))"  # the time grid's "+2", beside the cards it stands for


def _spacing_css(view: str, fit: bool = False, scale: float = 1.0) -> str:
    """Room for events that overlap. FullCalendar sizes itself to the frame, so a minimum width on the
    calendar makes the frame scroll sideways instead of squeezing seven days into a narrow column. `scale`: the
    text size, by which a frame wide enough for the whole week (DAY_FIT_REM) grows (the frame's rem is 16px)."""
    roomy = _roomy() and not fit
    css = [f".fc .fc-timegrid-slot {{ height: {FIT_SLOT_EM if fit else SLOT_EM[roomy]}em; }}",
           # Titles wrap between words, never inside one and never with a hyphen the browser adds, and never end
           # in "…": a card in the grid shows the longest of its steps that fits (_steps_css), and one in a "+2
           # more" list grows to hold its words.
           ".fc-timegrid-event .fc-event-title, .fc-timegrid-event .fc-event-time { white-space: pre-line; "
           "overflow-wrap: normal; word-break: normal; hyphens: manual; }",
           # Whole lines only: every line of a card is the same height, and a card shows as many whole lines
           # as fit (at least one), never the top half of the next.
           ".fc-timegrid-event .fc-event-main { overflow: hidden; --rb-lh: calc(.78rem * 1.3 * var(--rb-text, 1)); "
           "line-height: var(--rb-lh); }",
           ".fc-timegrid-event .fc-event-time, .fc-timegrid-event .fc-event-title, "
           ".fc-timegrid-event .fc-event-title::before { line-height: var(--rb-lh); }",
           ".fc-timegrid-event .fc-event-time { margin: 0; }",
           ".fc-timegrid-event .fc-event-main-frame { overflow: hidden; "
           "max-height: max(var(--rb-lh), round(down, 100%, var(--rb-lh))); }",
           # "+2" (more side by side than fit) sits in a narrow lane of its own at the column's right edge,
           # never on a card: the cards in that column make room for it.
           f".fc .fc-timegrid-col-events:has(> .fc-timegrid-more-link) {{ margin-right: {MORE_LANE}; }}",
           ".fc .fc-timegrid-more-link { bottom: auto !important; height: auto !important; min-height: 1.5rem; "
           f"left: auto !important; right: calc(-1 * {MORE_LANE}) !important; width: calc({MORE_LANE} - 2px); "
           "padding: 0; display: flex; align-items: center; justify-content: center; border-radius: 999px; "
           "font-size: .72rem; white-space: nowrap; box-shadow: 0 1px 4px rgba(0,0,0,.3); z-index: 5; }"]
    if roomy and DAY_MIN_REM.get(view):
        days = 5 if view == "Work week" else 7
        css.append(f".fc {{ min-width: calc(({days * DAY_MIN_REM[view]}rem + 4rem) * var(--rb-text, 1)); }}")
        if DAY_FIT_REM.get(view):
            whole = days * DAY_FIT_REM[view] + 4
            css.append(f"@media (min-width: {round(whole * 16 * scale)}px) {{ "
                       f".fc {{ min-width: calc(({days * DAY_FIT_REM[view]}rem + 4rem) * var(--rb-text, 1)); }} }}")
    if roomy:
        css.append(".fc-timegrid-event-harness + .fc-timegrid-event-harness .fc-timegrid-event, "
                   ".fc-timegrid-event-harness-inset .fc-timegrid-event { margin-left: 3px; }")
    return "\n".join(css)


def _short_css() -> str:
    """A card too short for two lines (FullCalendar's fc-timegrid-event-short) shows its status line, which leads its
    text, and leaves out the time its place in the grid already gives. No card carries a calendar tag ("REC", "SKI"):
    its color bar does, and My calendars is the key."""
    return "\n".join([".fc-timegrid-event-short .fc-event-time { display: none; }",
                      ".fc-timegrid-event-short .fc-event-title { font-size: 1em; }",
                      # CARD_FIT_JS leaves the time out of a card too small for it and its status and title.
                      '.fc-event[data-rb-fit~="notime"] .fc-event-time { display: none; }'])


LINE_NO_TIME_EM = 8.5  # narrower than this, Month's cards leave out the time (the hover text has it)
# A word wider than its card ends in "…" on its own line (text-overflow marks each line that runs past the box that
# holds the lines, here the card's own text), never cut part-way: the box still grows with its lines.
WORD_END = "overflow: hidden; text-overflow: ellipsis;"


def _daygrid_css(view: str) -> str:
    """Month's cards and the all-day row's grow to hold their words, which wrap between words, never inside one and
    never cut with "…" (the Dec 18 polish bar: cards grow to fit their text). In Month a card's marks, time and
    title run on as one short paragraph; the time stays whole ("10:30 AM", never "10:30" / "AM"), and a card too
    narrow for it leaves it out (the hover text has it), so its marks and title always show. A day's "to fix" chip
    wraps between its words too. Only a single word wider than its card (a long name in a narrow day, large text)
    ends in "…" at the card's edge (WORD_END), never cut part-way or broken: no line is ever hidden."""
    if view not in ("Month", *TIME_GRID):
        return ""
    css = [".fc .fc-daygrid-event { container-type: inline-size; }",
           ".fc .fc-daygrid-event .fc-event-time { flex: none; max-width: none; overflow: visible; "
           "margin-right: .25em; }",
           ".fc .fc-daygrid-event .fc-event-title-container { flex: 1 1 0%; min-width: 0; }",
           ".fc .fc-daygrid-event .fc-event-title { display: block; max-width: 100%; white-space: normal; "
           "overflow: visible; overflow-wrap: normal; word-break: normal; hyphens: manual; }",
           ".fc .fc-daygrid-event .fc-event-main-frame { align-items: baseline; }",
           # The card is the words' box: it grows to hold them (nothing is hidden), and a card across several days
           # holds its words across them, never past its first day's edge.
           ".fc .fc-daygrid-event .fc-event-main { overflow: hidden; }",
           f".fc .fc-daygrid-event .fc-event-title {{ {WORD_END} }}"]
    if view == "Month":
        css += [".fc .fc-dayGridMonth-view .fc-daygrid-event .fc-event-main-frame { display: block; "
                f"white-space: normal; {WORD_END} }}",
                ".fc .fc-dayGridMonth-view .fc-daygrid-event :is(.fc-event-time, .fc-event-title-container, "
                ".fc-event-title) { display: inline; white-space: normal; overflow: visible; overflow-wrap: normal; "
                "word-break: normal; }",
                # Each as specific as the rule above, and after it, so they win.
                ".fc .fc-dayGridMonth-view .fc-daygrid-event .fc-event-time { white-space: nowrap; }",
                f"@container (max-width: {LINE_NO_TIME_EM}em) {{ .fc .fc-dayGridMonth-view .fc-daygrid-event "
                ".fc-event-time { display: none; } }"]
    return "\n".join(css)


def _agenda_css(scale: float) -> str:
    """Agenda in a narrow frame (a phone, or a small window with big text): the time wraps after its dash
    ("10:30 AM -" / "11:45 AM") and the cells take less padding, so titles and each day's heading keep to
    the frame instead of running past its edge."""
    # The cell's width counts its padding (.5rem a side): 5.2em is "10:30 AM -" in the text's own size.
    return (f"@media (max-width: {round(560 * scale)}px) {{ "
            ".fc .fc-list-table .fc-list-event-time { white-space: normal; text-wrap: balance; "
            "width: calc(5.2em + 1rem); } "
            ".fc .fc-list-table td, .fc .fc-list-table .fc-list-day-cushion { padding-left: .5rem; "
            "padding-right: .5rem; } }")


def scroll_hour(records: list[dict], first: date, last: date, hours: tuple[int, int], now) -> int:
    """The hour the time grid opens scrolled to: the first booking shown (a timed one, not cancelled, from first to
    last), never a fixed 8 AM. With today on screen, an hour before now, so the now line and the soonest thing still to
    come are on the first screen (what is running now has started above it, and everything later is below). Within the
    grid's hours."""
    lo, hi = hours
    now = pd.Timestamp(now)
    lo_t, hi_t = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    timed = [ev for ev in records if not ev.get("all_day") and ev.get("status") != "cancelled"
             and pd.Timestamp(ev["start"]) < hi_t and pd.Timestamp(ev["end"]) > lo_t]
    if first <= now.date() <= last:
        top = now.hour - 1
    elif timed:
        # A booking that began the evening before (an overnight trip) counts from the hour its day on screen starts.
        top = min(max(pd.Timestamp(ev["start"]), lo_t).hour for ev in timed)
    else:
        top = lo
    return max(lo, min(hi - 1, top))


def _options(ctx: ui.Context, view: str, anchor: date, *, scale: str = SCALE,
             hours: tuple[int, int] = (6, 22), fit: bool = False, picked: bool = False,
             records: list[dict] | None = None) -> dict:
    """FullCalendar's options. `picked`: chips are picked, so an empty list says that is why. `records`: the bookings
    on screen, so the time grid opens on the first of them (scroll_hour)."""
    # Utah's clock, in sample mode too while the sample shows today (else the start of its day): todo.now_for.
    from ..todo import now_for
    now = pd.Timestamp(now_for(ctx.snap.mode, ctx.default_day))
    month = view == "Month"
    roomy = _roomy() and not fit
    phone = ui.is_phone()
    first, last = _range(view, anchor)
    lo, hi = hours
    top = scroll_hour(records or [], first, last, hours, now)
    line_px = CARD_LINE_REM * 16 * ui.text_scale()  # the frame's rem is 16px
    # FullCalendar reads initialDate only when it is drawn. Each view keeps one calendar (see calendar_key): its valid
    # range is the days on screen, and FullCalendar moves to a new one when it changes (Month too: five weeks from
    # this Monday, so no day in it is another month's, greyed out).
    valid = {"validRange": {"start": first.isoformat(), "end": (last + timedelta(days=1)).isoformat()}}
    agenda = _range("Agenda", anchor)
    return valid | {
        "initialView": VIEWS[view], "initialDate": (first if view == "Work week" else anchor).isoformat(),
        "headerToolbar": False, "timeZone": "UTC", "now": now.strftime("%Y-%m-%dT%H:%M:%S"),
        # On a computer the calendar fills the window below the header (its frame is sized by the page's CSS);
        # on a phone it is a list as tall as it needs.
        "nowIndicator": True, "firstDay": 1,
        # The now line says what it is to a screen reader (the dot beside the hours stays silent).
        "nowIndicatorContent": {"html": f"<span class='rb-sr'>{html.escape(now_label(now))}</span>"},
        "height": "auto" if phone else "100vh",
        "slotMinTime": f"{lo:02d}:00:00", "slotMaxTime": f"{hi:02d}:00:00", "scrollTime": f"{top:02d}:00:00",
        "scrollTimeReset": False,
        # Roomy keeps each row tall and scrolls; compact and Fit to screen stretch the rows to fill the height.
        "slotDuration": SCALES.get(scale, SCALES[SCALE]), "expandRows": not roomy, "allDaySlot": True,
        "allDayText": "All day",
        # A card is at least one line tall; one too short for two lines puts its program and status on one.
        "eventMinHeight": round(line_px + 4), "eventShortHeight": round(2 * line_px + 6),
        # "8 AM" and "9:30 AM", as Outlook writes them (the browser's own format, no FullCalendar "8a").
        "slotLabelFormat": {"hour": "numeric"},
        "eventTimeFormat": {"hour": "numeric", "minute": "2-digit"},
        # "Mon 14": the weekday and the date, left-aligned, as in Outlook. Month's days are a seventh of the
        # width: on a phone or with extra-large text their names are one letter ("M"), as in the small month.
        "dayHeaderFormat": ({"weekday": "narrow" if ui.is_phone() or ui.text_scale() >= 1.5 else "short"} if month
                            else {"weekday": "short", "day": "numeric", "omitCommas": True}),
        # The time grid's cards say when in their own words, as their last step (card_steps): a week's card drops it
        # before its title, as in Outlook. Agenda and Month keep FullCalendar's times.
        "displayEventTime": view in ("Agenda", "Month"),
        "businessHours": {"daysOfWeek": [1, 2, 3, 4, 5], "startTime": f"{WORK_HOURS[0]:02d}:00",
                          "endTime": f"{WORK_HOURS[1]:02d}:00"},
        "eventDisplay": "block", "dayMaxEvents": 4 if month else 3,
        # Nothing moves by default: a planner's own cards say they can (drag_events), and a drop only opens
        # Change this booking with the new time filled in. On the quarter hour, as the pop-up's From and To.
        "editable": False, "snapDuration": "00:15:00",
        # Problems first wherever events stack or share a day (rank: red, orange, then the rest); Agenda, a list, in
        # strict time order.
        # Agenda's day starts with its "3 to fix" row (fix_chips: first), then strict time order.
        "eventOrder": "first,start,-duration,title" if view == "Agenda" else "rank,start,-duration,title",
        # Day has room for several events side by side, a week for two. Past that, the rest are behind a
        # small "+2 more" at the top (a list that opens in place).
        "eventMaxStack": _day_stack(roomy) if view == "Day" else 2, "slotEventOverlap": False,
        # On a phone a day in Month is too narrow for "+3 more": "+3" (it is still read out "Show 3 more events").
        "moreLinkClick": "popover", "moreLinkText": "" if ui.is_phone() else "more",
        # A week shows when each event starts (one short line); Day and Agenda show the end too.
        # On a phone Agenda is one line a booking: its start alone, in the time column.
        "fixedWeekCount": False, "navLinks": False,
        "displayEventEnd": view == "Day" or (view == "Agenda" and not phone),
        # Events can be reached with Tab and opened with Enter, not only clicked.
        "eventInteractive": True,
        "views": {
            # Month's one-line cards: "9 AM" and "9:30 AM", so the title keeps more of its room.
            # Five weeks from this Monday (a duration in weeks starts on the week's Monday, firstDay).
            # The 1st of a month (and the grid's first day, a Monday now) names its month short, "Jan 1" ("January 1"
            # ran past a narrow day); a phone's seventh holds the number alone.
            "dayGridMonth": {"duration": {"weeks": MONTH_WEEKS},
                             "monthStartFormat": {"day": "numeric"} if phone else {"month": "short", "day": "numeric"},
                             "eventTimeFormat": {"hour": "numeric", "minute": "2-digit", "omitZeroMinute": True}},
            # A week ("weeks", not 7 days): moved back into an earlier valid range, it starts on that Monday.
            "workWeek": {"type": "timeGrid", "duration": {"weeks": 1}, "hiddenDays": [0, 6]},
            # Seven days from the day picked, whatever weekday that is: its days are given, not counted from a date.
            "agenda": {"type": "list", "visibleRange": {"start": agenda[0].isoformat(),
                                                        "end": (agenda[1] + timedelta(days=1)).isoformat()},
                       "listDayFormat": {"weekday": "long"},
                       "listDaySideFormat": {"month": "long", "day": "numeric"}},
        },
        "noEventsContent": NOTHING_PICKED if picked else NOTHING_ON,
    }


# A week wider than its frame (1211 px beside the menu, extra-large text, a tablet) scrolls sideways and opened on
# Monday, so a Saturday was off to the right. Each calendar, when it is first drawn (a new frame; the same calendar
# moved by Back, Forward or a rerun keeps its place), opens scrolled so today's column is on screen, as the first
# column shown when it would otherwise be off it. The hours opened near now already (scrollTime, _options).
# The hours column then stays put while the week scrolls sideways (AXIS_CSS): the frame's page scrolls, and a sticky
# cell can't stick to it from inside FullCalendar's own scrollers, so the frame is told how far it has scrolled
# (--rb-sx, on its root) and the hours move back by that much.
TODAY_IN_VIEW_JS = """<script>
(function () {
  var W = window;
  if (W.__rbCalToday) return;
  W.__rbCalToday = true;
  function keepAxis(d, box) {
    if (d.__rbAxis === box) return;
    d.__rbAxis = box;
    var root = d.documentElement;
    function set() {
      // How far the week has scrolled, and (once it has) where the hours column ends: the cards are clipped there,
      // so they pass out of sight under the hours rather than behind them.
      var sx = box ? box.scrollLeft : 0, a = d.querySelector('.fc-timegrid-slot-label');
      root.style.setProperty('--rb-sx', sx + 'px');
      root.style.setProperty('--rb-cl', (sx > 0 && a ? sx + a.offsetWidth : 0) + 'px');
    }
    if (box) (box === d.scrollingElement ? d : box).addEventListener('scroll', set, {passive: true});
    if (!d.__rbColsStill) {  // the cards' layer never scrolls on its own (a hover text past its edge can't move it)
      d.__rbColsStill = true;
      d.addEventListener('scroll', function (e) {
        var t = e.target;
        if (t && t.classList && t.classList.contains('fc-timegrid-cols')) { t.scrollLeft = 0; t.scrollTop = 0; }
      }, true);
    }
    set();
  }
  function scroller(el) {
    for (var e = el.parentElement; e; e = e.parentElement) {
      var s = e.ownerDocument.defaultView.getComputedStyle(e);
      if (e.scrollWidth > e.clientWidth + 1 && /(auto|scroll)/.test(s.overflowX)) return e;
    }
    var d = el.ownerDocument.scrollingElement;
    return d && d.scrollWidth > d.clientWidth + 1 ? d : null;
  }
  function look() {
    var frames = document.querySelectorAll('.st-key-cal_frame iframe');
    for (var i = 0; i < frames.length; i++) {
      var f = frames[i];
      var d = null;
      try { d = f.contentDocument; } catch (e) { continue; }
      if (!d || !d.querySelector('.fc-view')) continue;  // not drawn yet
      var head = d.querySelector('.fc-timegrid .fc-col-header-cell');
      keepAxis(d, head ? scroller(head) : null);  // a week that came to fit, or no longer fits, too
      if (f.__rbTodayDone) continue;
      f.__rbTodayDone = true;
      var col = d.querySelector('.fc-timegrid .fc-col-header-cell.fc-day-today');
      if (!col) continue;  // Month, Agenda, or today isn't in this week
      var box = scroller(col);
      if (!box) continue;  // the whole week fits
      var r = col.getBoundingClientRect(), b = box === d.scrollingElement
        ? {left: 0, width: d.documentElement.clientWidth} : box.getBoundingClientRect();
      var width = box === d.scrollingElement ? b.width : box.clientWidth;
      if (r.left >= b.left && r.right <= b.left + width) continue;  // on screen already
      box.scrollLeft += r.left - b.left;
    }
  }
  setInterval(look, 250);
})();
</script>"""


# A time grid card holds as much as fits, in whole words (cp3a #27). A timed card that steps (rb-cs, card_steps:
# the container queries of _steps_css draw the longest step that fits) is the CSS's; this script, in the page as
# TODAY_IN_VIEW_JS is, fits every other card of the Day, Work week and Week grids (their all-day row, a card with no
# steps) the moment it is drawn or resized. In
# order it leaves out the card's last line (who, sign-ups, place: its parts from the end), then the time, then the
# status's second part ("· Conflict" stays in its mark), then the title's last words (an ellipsis after the last
# word kept), then the status's words (its marks and the title), and a card narrower than its first word shows its
# marks alone. Never a word cut part-way and never a line hidden: the hover text, the card's spoken name
# (aria-label) and Details say it all. The card's own words stay what FullCalendar drew until a fit is needed.
CARD_FIT_JS = r"""<script>
(function () {
  var W = window;
  if (W.__rbCalFit) return;
  W.__rbCalFit = true;
  var SEP = /[ \u00a0]\u00b7[ \u00a0]/, MARK = /^[^\p{L}\p{N}]+$/u, WORD = /[\p{L}\p{N}]/u;
  function toks(s) { return s.split(' ').filter(function (x) { return x; }); }
  function lines(a) { return a.filter(function (x) { return x; }).join('\n'); }
  function parse(full) {
    var all = full.split('\n'), first = toks(all[0] || ''), marks = [];
    for (var i = 0; i < first.length && MARK.test(first[i]); i++) marks.push(first[i]);
    var rest = marks.length ? all.slice(1) : all, more = rest.slice(1).join(' \u00b7 ');
    return {marks: marks.join(' '), status: marks.length ? all[0] : '', title: rest[0] || '',
            more: more ? more.split(SEP) : []};
  }
  function cut(words, n) {
    var kept = words.slice(0, n);
    while (kept.length > 1 && !WORD.test(kept[kept.length - 1])) kept.pop();
    kept[kept.length - 1] = kept[kept.length - 1].replace(/[\u00a0 ]*[\u00b7,:;\u2013-]+$/, '') + '\u2026';
    return kept.join(' ');
  }
  function candidates(p) {
    var out = [], k, w, sp = p.status ? p.status.split(SEP) : [], words = toks(p.title);
    for (k = p.more.length; k >= 0; k--) out.push([lines([p.status, p.title, p.more.slice(0, k).join(' \u00b7 ')]), false]);
    out.push([lines([p.status, p.title]), true]);
    for (k = sp.length - 1; k >= 1; k--) out.push([lines([sp.slice(0, k).join(' \u00b7 '), p.title]), true]);
    for (w = words.length - 1; w >= 1; w--) out.push([lines([sp.length ? sp[0] : '', cut(words, w)]), true]);
    if (p.marks) {
      out.push([lines([p.marks, p.title]), true]);
      for (w = words.length - 1; w >= 1; w--) out.push([lines([p.marks, cut(words, w)]), true]);
      out.push([p.marks, true]);
    } else {
      out.push(['', true]);
    }
    return out;
  }
  // The boxes that clip an element's words, up to its card (each one's inside, as the layout check reads them).
  function boxes(card, el) {
    var out = [], win = el.ownerDocument.defaultView;
    for (var a = el; a; a = a.parentElement) {
      var s = win.getComputedStyle(a);
      if ((s.overflowX !== 'visible' || s.overflowY !== 'visible') && s.display !== 'inline' && s.display !== 'contents') {
        var r = a.getBoundingClientRect(), l = r.left + (parseFloat(s.borderLeftWidth) || 0),
            t = r.top + (parseFloat(s.borderTopWidth) || 0);
        out.push({l: l, t: t, r: l + a.clientWidth, b: t + a.clientHeight});
      }
      if (a === card) break;
    }
    return out;
  }
  // Every line of an element's words is inside every box that clips it (a pixel of slack).
  function inside(el, card, rng) {
    var n = el && el.firstChild;
    if (!n || n.nodeType !== 3 || !/\S/.test(n.data)) return true;
    var s = el.ownerDocument.defaultView.getComputedStyle(el);
    if (s.display === 'none' || s.visibility !== 'visible') return true;
    var fs = parseFloat(s.fontSize) || 12, bx = boxes(card, el);
    rng.selectNodeContents(n);
    var rs = rng.getClientRects();
    for (var i = 0; i < rs.length; i++) {
      var q = rs[i];
      if (q.width < 1 || q.height < 1) continue;
      var pad = Math.max(0, (q.height - fs) / 2), top = q.top + pad, bot = q.bottom - pad;
      for (var j = 0; j < bx.length; j++) {
        var c = bx[j];
        if (q.left < c.l - 1 || q.right > c.r + 1 || top < c.t - 1 || bot > c.b + 1) return false;
      }
    }
    return true;
  }
  function fit(card, t, rng) {
    var full = t.__rbFull, time = card.querySelector('.fc-event-time');
    function show(text, notime) {
      if (t.firstChild.data !== text) t.firstChild.data = text;
      t.__rbShown = text;
      if (notime) card.setAttribute('data-rb-fit', 'notime'); else card.removeAttribute('data-rb-fit');
    }
    function ok() { return inside(t, card, rng) && inside(time, card, rng); }
    show(full, false);
    if (ok()) {
      if (card.__rbLabel) { card.removeAttribute('aria-label'); card.__rbLabel = false; }
      return;
    }
    var c = candidates(parse(full));
    for (var i = 1; i < c.length; i++) { show(c[i][0], c[i][1]); if (ok()) break; }
    card.setAttribute('aria-label', full.split('\n').join(' \u00b7 '));
    card.__rbLabel = true;
  }
  function pass(d) {
    var rng = d.createRange(), cards = d.querySelectorAll('.fc-timegrid .fc-event'),
        dpr = d.defaultView.devicePixelRatio || 1;
    for (var i = 0; i < cards.length; i++) {
      var card = cards[i];
      if (card.classList.contains('fc-event-mirror') || card.classList.contains('rb-cs') || !card.clientWidth) continue;
      var t = card.querySelector('.fc-event-title');
      if (!t || t.childNodes.length !== 1 || t.firstChild.nodeType !== 3) continue;
      var now = t.firstChild.data;
      if (t.__rbShown !== now) { t.__rbFull = now; t.__rbKey = ''; }  // new, or FullCalendar drew it again
      var key = card.clientWidth + 'x' + (card.classList.contains('fc-timegrid-event') ? card.clientHeight : 0) + 'x' + dpr;
      if (key === t.__rbKey) continue;
      fit(card, t, rng);
      t.__rbKey = key;
    }
  }
  function hook(f) {
    var d = null;
    try { d = f.contentDocument; } catch (e) { return; }
    if (!d || !d.body || !d.querySelector('.fc-view')) return;  // not drawn yet
    if (f.__rbFitDoc === d) { try { pass(d); } catch (e) {} return; }  // fonts or anything else that moved a card
    f.__rbFitDoc = d;
    var busy = false, mo = null;
    function run() {
      if (busy) return;
      busy = true;
      try { pass(d); } catch (e) {}
      if (mo) mo.takeRecords();  // its own changes start nothing
      busy = false;
    }
    mo = new MutationObserver(run);
    mo.observe(d.body, {childList: true, subtree: true, characterData: true, attributes: true,
                        attributeFilter: ['style', 'class']});
    d.defaultView.addEventListener('resize', run);
    if (d.fonts && d.fonts.ready) d.fonts.ready.then(run);
    run();
  }
  function look() {
    var frames = document.querySelectorAll('.st-key-cal_frame iframe');
    for (var i = 0; i < frames.length; i++) hook(frames[i]);
  }
  look();
  setInterval(look, 400);
})();
</script>"""


def axis_css(view: str, p: dict) -> str:
    """The hours column stays put while a week scrolls sideways: TODAY_IN_VIEW_JS tells the frame how far it has
    scrolled (--rb-sx) and the hours and the corner above them move back by that much, on the card color. The days'
    cards are clipped where the hours end (--rb-cl: the cards' layer starts there and its table moves back by as much,
    so every card stays where it was), so a card goes out of sight at the hours' edge and nothing is drawn under them.
    The all-day row scrolls with its days. (FullCalendar keeps the hours' rows in a layer of their own under the cards;
    it is opened up here so the hours can sit above them.)"""
    if view not in WEEKS:
        return ""
    return "\n".join([
        ".fc .fc-timegrid-slots { z-index: auto; }",
        ".fc .fc-timegrid-slot-label, .fc th.fc-timegrid-axis { position: relative; z-index: 7; "
        "transform: translateX(var(--rb-sx, 0px)); }",
        f".fc .fc-timegrid-slot-label, .fc th.fc-timegrid-axis "
        f"{{ background: {p['card']}; box-shadow: 1px 0 0 {p['grid']}; }}",
        # The cards' layer ends where the week's own scrolling does (it hides, as the week's scroller does, and is
        # never scrolled itself: TODAY_IN_VIEW_JS puts it back at once, and it shows no scroll bar).
        ".fc .fc-timegrid-body .fc-timegrid-cols { left: var(--rb-cl, 0px); right: 0; overflow: auto; "
        "scrollbar-width: none; }",
        ".fc .fc-timegrid-body .fc-timegrid-cols > table { margin-left: calc(-1 * var(--rb-cl, 0px)); }"])


def calendar_key(view: str, anchor: date, dark: bool, phone: bool, content: str) -> str:
    """The big calendar's key. A new key draws a new calendar in a new frame: the old one goes, the area is blank
    while the new one loads, and the page under it moves. So on a computer a day, a week or the agenda keeps one
    calendar per view, and Back, Forward, Today and new events or colors move or redraw it in place (its
    validRange, _options); Month too, since its five weeks from a Monday hold no day of another month to grey
    out. A phone's list is as tall as it needs, and a frame takes its height only when it is
    drawn, so there each range and each change of what is on it (`content`) gets a new one. The nonce ends it
    (bumped after a click, so the same card can be clicked again)."""
    where = str(anchor) + "-" + content if phone else ""
    return f"fc-{view}-{where}-{int(dark)}-{ui.nonce('cal')}" if where else f"fc-{view}-{int(dark)}-{ui.nonce('cal')}"


def can_drag(ctx: ui.Context, view: str) -> bool:
    """Do cards move on this calendar? Only for a role that assigns, on a computer, in Day, Work week or Week."""
    return (view in TIME_GRID and not ui.is_phone() and ctx.store is not None and ctx.can("assignments")
            and ui.plans_here(ctx))


def drag_events(fc_events: list[dict], ctx: ui.Context, view: str) -> list[dict]:
    """The cards a planner may drag to a new time or stretch (editable), on a booking whose time Roundup can change
    (edit.changeable, edit.fields_for: not a Salesforce offering, a lodge stay, an all-day entry, time off, a
    closure, a banner, or a booking cancelled or over). Counted blocks and day chips never move."""
    if not can_drag(ctx, view):
        return fc_events
    from . import edit
    from ..todo import now_for
    now = pd.Timestamp(now_for(ctx.snap.mode, ui.today(ctx)))
    out = []
    for fc in fc_events:
        ev = ctx.by_id.get(str(fc.get("id")))
        if ev is not None and edit.changeable(ev, now) and edit.fields_for(ev)["when"] == edit.EDITS:
            fc = {**fc, "editable": True, "classNames": [*fc.get("classNames", []), "rb-drag"]}
        out.append(fc)
    return out


def drag_whys(fc_events: list[dict], ctx: ui.Context) -> dict[str, tuple[str, str]]:
    """What a drag is likely made to fix: for each card a planner may drag (editable) with an open conflict, or else
    a check, on it or a twin it shows, that hit's headline and rule, so Change this booking opens saying it ("⚠︎
    Conflict: Move one of Rowan D.'s two bookings at 12:45 PM.", edit.top_line). Worked out as the calendar is drawn:
    the drop's callback has no context."""
    v = ctx.violations
    if v is None or v.empty:
        return {}
    from .. import clash
    gone = ui.dismissed()
    hits: dict[str, list[dict]] = {}
    for h in v[v["severity"].isin(("conflict", "check"))].to_dict("records"):
        if h.get("key") not in gone:
            for i in h.get("event_ids") or ():
                hits.setdefault(str(i), []).append(h)
    out = {}
    names = None
    for fc in fc_events:
        if not fc.get("editable"):
            continue
        eid = str(fc.get("id"))
        found = [h for i in (eid, *ctx.twin_pairs.get(eid, ())) for h in hits.get(str(i), ())]
        if found:
            h = min(found, key=lambda x: x["severity"] != "conflict")  # a conflict before a check
            names = clash.staff_names(ctx.snap.staff) if names is None else names  # never a volunteer's name
            out[eid] = (clash.headline(h, ctx.by_id, names=names, resources=ctx.snap.resources),
                        str(h.get("rule_id") or ""))
    return out


def _handle_click(state, blocks: dict[str, dict], needy: dict[str, list[str]] | None = None,
                  whys: dict[str, tuple[str, str]] | None = None) -> None:
    """A card, a counted block or a day's chip opens Details; a day in Month opens that day. A counted block with
    lessons that need an instructor (`needy`: its id -> those lessons, for a role that assigns) opens its own list
    with those first, each with Find someone (open_group). A card dropped at a new time (eventChange) opens Change
    this booking with that time filled in: nothing is saved on the drop, and Cancel puts the card back
    (edit.close_edit bumps the calendar). Bumping the key gives the calendar a fresh state, so the same card can be
    clicked again."""
    if not isinstance(state, dict):
        return
    if state.get("callback") == "eventChange":
        moved = state.get("eventChange", {}).get("event", {}) or {}
        eid = moved.get("id")
        if eid and eid not in blocks and moved.get("start") and moved.get("end"):
            from . import edit
            why, rule = (whys or {}).get(str(eid), ("", ""))  # drag_whys: what it was likely moved to fix
            edit.open_edit(str(eid), field="when", start=moved["start"], end=moved["end"], page=PAGE, why=why,
                           rule=rule)
        else:
            ui.bump("cal")
        return
    if state.get("callback") == "eventClick":
        eid = state.get("eventClick", {}).get("event", {}).get("id")
        if eid in blocks and (needy or {}).get(eid):
            open_group([e["event_id"] for e in blocks[eid]["events"]], needy[eid], _block_heading(blocks[eid]))
        elif eid in blocks:
            ui.open_details([e["event_id"] for e in blocks[eid]["events"]], PAGE, _block_heading(blocks[eid]))
        elif eid:
            ui.open_details([eid], PAGE)
        if eid:
            ui.bump("cal")
    if state.get("callback") == "dateClick":
        picked = str(state.get("dateClick", {}).get("date", ""))[:10]
        try:
            ui.set_day(date.fromisoformat(picked))
            st.session_state["cal_view"] = "Day"
        except ValueError:
            pass
        ui.bump("cal")


def _clicked(key: str, blocks: dict[str, dict], needy: dict[str, list[str]] | None = None,
             whys: dict[str, tuple[str, str]] | None = None) -> None:
    """The calendar's on_change: it runs before the page does, so a click takes one run, not two."""
    _handle_click(st.session_state.get(key), blocks, needy, whys)


# ---------------------------------------------------------------------------
# A counted block's lessons that need an instructor, first, each with Find someone
# ---------------------------------------------------------------------------
GROUP_KEY = "_cal_group"


def needs_instructor(ev: dict, ctx) -> bool:
    """A lesson nobody teaches, as the chips count it (No instructor, on a lesson: counts_as_lesson)."""
    st_ = ctx.status(ev)
    return st_.applies and st_.key == readiness.NO_INSTRUCTOR and counts_as_lesson(ev)


def needy_blocks(blocks: list[dict], ctx: ui.Context) -> dict[str, list[str]]:
    """Each counted block (a morning of ski lessons: '✕ 2 need an instructor · ▦ 6 ski lessons') -> its lessons
    that need an instructor, by start, for a role that assigns; {} for anyone else (their click opens Details)."""
    if ctx.store is None or not ctx.can("assignments") or not ui.plans_here(ctx):
        return {}
    out = {}
    for b in blocks:
        ids = [e["event_id"] for e in sorted(b["events"], key=lambda e: (e["start"], str(e.get("title") or "")))
               if needs_instructor(e, ctx)]
        if ids:
            out[b["id"]] = ids
    return out


def open_group(ids: list[str], need: list[str], heading: str) -> None:
    """Open a counted block's list (a callback): the lessons that need an instructor first. One pop-up at a time."""
    for k in ("_rb_dialog", ui.ASSIGN, ui.EDIT):
        st.session_state.pop(k, None)
    st.session_state[GROUP_KEY] = {"ids": [str(i) for i in ids], "need": [str(i) for i in need], "heading": heading}


def _close_group() -> None:
    st.session_state.pop(GROUP_KEY, None)


def _find_someone(event_id: str) -> None:
    """Find someone: Fill this booking for its instructor, in this list's place (views/fill.py)."""
    from . import fill
    _close_group()
    fill.open_fill(event_id, "staff", page=PAGE)


def _one_booking(event_id: str) -> None:
    _close_group()
    ui.open_details([event_id], PAGE)


def _all_bookings(ids: list[str], heading: str) -> None:
    """Open in Details: every booking in the block, as a click on a block with nothing to find opens them."""
    _close_group()
    ui.open_details([str(i) for i in ids], PAGE, heading)


GROUP_FOOTER = "cal_grp_footer"
# The list's footer stays on screen at the pop-up's bottom however long the list is, as Fill this booking's does
# (views/fill.py, rb_fill_footer).
GROUP_FOOTER_CSS = (
    f'<style>[data-testid="stDialog"] div:has(.st-key-{GROUP_FOOTER}) {{ overflow: visible !important; }}\n'
    f'[data-testid="stDialog"] div:has(> [role="dialog"]):has(.st-key-{GROUP_FOOTER}) {{ overflow: clip !important; }}\n'
    f'[data-testid="stDialog"] section[role="dialog"]:has(.st-key-{GROUP_FOOTER}):focus {{ outline: none; }}\n'
    f'[data-testid="stDialog"] [data-testid="stLayoutWrapper"]:has(> .st-key-{GROUP_FOOTER}) {{ position: sticky; '
    f"bottom: -2rem; z-index: 10; }}\n"
    f'[data-testid="stDialog"] .st-key-{GROUP_FOOTER} {{ background: var(--rb-card, #fff); '
    f"border-top: 1px solid var(--rb-border); padding: .45rem 0 2.3rem 0; margin: .3rem 0 -2rem 0; }}</style>")


@st.dialog("Details", width="large", on_dismiss=_close_group)
def _group_dialog(ctx: ui.Context) -> None:
    group = st.session_state.get(GROUP_KEY)
    if not group or ui.pop_up_open():
        # A button here opened Fill this booking or one booking's Details: a click in a pop-up runs only the pop-up,
        # and Streamlit draws one at a time, so the page runs again and draws it in this one's place.
        st.rerun()
    ctx = ui.fresh(ctx)  # after a fill saved elsewhere, the list shows the schedule with it in
    ui.subsection(group["heading"])
    by_id = ctx.by_id
    need = [by_id[i] for i in group["need"] if i in by_id and needs_instructor(by_id[i], ctx)]
    if need:
        st.markdown(f"**{html.escape(chip_phrase(readiness.NO_INSTRUCTOR, len(need)))}**")
        for n, ev in enumerate(need):
            with st.container(border=True, key=f"cal_grp_need_{n}"):
                st.markdown(ui.expander_label(ev, ctx))
                with st.container(horizontal=True, gap="small"):
                    st.button("Find someone", key=f"cal_grp_find_{n}", icon=":material/person_search:",
                              type="primary", on_click=_find_someone, args=(ev["event_id"],))
                    st.button("Details", key=f"cal_grp_open_{n}", icon=":material/open_in_new:", type="tertiary",
                              on_click=_one_booking, args=(ev["event_id"],))
    shown = {ev["event_id"] for ev in need}
    rest = [i for i in group["ids"] if i not in shown]
    others = ctx.snap.events[ctx.snap.events["event_id"].isin(ctx.kept_ids(rest))]
    if not others.empty:
        if need:
            st.markdown(f"**The other {ui.plural(len(others), 'booking')}**")
        ui.event_expanders(others.sort_values(["start", "title"]), ctx, key="calgrp", limit=80)
    # The list's own buttons, in a footer that stays on screen at the pop-up's bottom (each lesson's Find someone stays
    # on its row).
    st.html(GROUP_FOOTER_CSS)
    with st.container(key=GROUP_FOOTER):
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            n = len(group["ids"])
            st.button(f"Open all {n} in Details" if n > 1 else "Open in Details", key="cal_grp_all",
                      icon=":material/open_in_new:", type="secondary", on_click=_all_bookings,
                      args=(group["ids"], group["heading"]), help="Every booking in this block, each with its details.")
            st.button("Close", key="cal_grp_close", icon=":material/close:", type="tertiary", on_click=_close_group,
                      help="Closes this list.")


def show_group(ctx: ui.Context) -> None:
    """Draw a counted block's list when it is open and no other pop-up is (ui.show_details goes first)."""
    if st.session_state.get(GROUP_KEY) and not ui.pop_up_open():
        _group_dialog(ctx)


# ---------------------------------------------------------------------------
# Day's Staff lanes: the staff on the day's bookings as lanes (views/team_day.py)
# ---------------------------------------------------------------------------
def lanes_for(records: list[dict], day: date, ctx: ui.Context) -> dict:
    """team_day.draw's arguments for the bookings shown on `day`: the staff on them (never a volunteer) in the order
    their first booking starts; volunteers counted; the lessons nobody teaches, by start, for the Open row above the
    lanes; how many of the staff on them are on time off (counted, never named or why); and the program, when one
    department holds them all, else the center."""
    from .. import away
    lo, hi = pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(days=1)
    recs = sorted((ev for ev in records if ev.get("status") != "cancelled"
                   and pd.Timestamp(ev["start"]) < hi and pd.Timestamp(ev["end"]) > lo),
                  key=lambda ev: (pd.Timestamp(ev["start"]), str(ev.get("title") or "")))
    vols = set(ctx.volunteer_ids)
    first_start: dict[str, pd.Timestamp] = {}
    on_vols: set[str] = set()
    for ev in recs:
        for sid in ev.get("staff") or ():
            sid = str(sid)
            if sid in vols:
                on_vols.add(sid)
            elif sid not in first_start:
                first_start[sid] = pd.Timestamp(ev["start"])
        on_vols |= set(planning.volunteers_added(ev))
    away_ids = {sid for ev in recs for sid in away.who(ev) if sid not in vols}
    depts = {str(ev.get("department") or "") for ev in recs if overview.is_lesson(ev)} - {"", C.UNASSIGNED}
    return {"program": next(iter(depts)) if len(depts) == 1 else "center",
            "people": sorted(first_start, key=first_start.get), "volunteers": len(on_vols),
            "lessons": [ev for ev in recs if needs_instructor(ev, ctx)], "off": len(away_ids)}


def _staff_lanes(ctx: ui.Context, day: date, records: list[dict], only_ids: frozenset[str]) -> None:
    from . import manager_home, team_day
    args = lanes_for(records, day, ctx)
    frame = pd.DataFrame(records) if records else ctx.snap.events.iloc[0:0]
    needs = manager_home.open_needs(ctx, day, ui.on_day(frame, day)) if not frame.empty else []
    with st.container(key="cal_lanes"):
        team_day.draw(ctx, day, only=only_ids, key="cal", needs=needs, **args)


def _picked() -> None:
    if st.session_state.get("cal_pick"):
        ui.set_day(st.session_state["cal_pick"])


def render(ctx: ui.Context) -> None:
    if ctx.view.role in ui.PERSONAL_ROLES and not ctx.view.staff_id:
        # Signed in, but Roundup can't match them to a schedule: none of the center (ui.View.scope), and why.
        from .my_schedule import UNMATCHED
        page_help.title(PAGE, "Calendar")
        st.info(UNMATCHED, icon=":material/link_off:")
        return
    anchor, view = _anchor(ctx), _view()
    first, last = _range(view, anchor)
    phone = ui.is_phone()
    panel = _toolbar(ctx, view, first, last, phone)
    ui.had_day_line(ctx, PAGE)  # a fresh visit opened on today in place of the address's day gone by
    download_slot = None  # the chips' row's end (a phone: the end of the Filters panel)
    chips_box = None  # a phone: the top of the Filters panel, where the chips go
    dark, p = ui.is_dark(), ui.pal()
    grid = view in TIME_GRID
    side = not phone and st.session_state.get("cal_side", False)
    if side:
        rail, main = st.columns([1.05, 4], gap="medium")
    elif phone:  # the toolbar's Filters button: the panel opens over the page, so the first booking stays on screen
        rail, main = panel, st.container()
        chips_box = panel.container(key="cal_phone_chips")  # the chips, first in the panel (as Home's Filters)
    else:
        # Folded above the calendar, so the calendar gets the whole width (always on a phone).
        q = str(st.session_state.get("cal_q") or "").strip()
        label = "Search, calendars and filters" + (f" · searching “{q}”" if q else "")
        rail, main = st.expander(label, icon=":material/filter_list:"), st.container()
    # Folded on a computer, the panel is as wide as the page: lay it out in rows, not one long column.
    wide = not side and not phone
    search_box, day_box = rail.columns([3, 1], vertical_alignment="bottom") if wide else (rail, rail)
    hint = ui.hint(SEARCH_HINT, SEARCH_HINT, SEARCH_HINT_SHORT)  # shorter on a phone with larger text
    query = search_box.text_input("Search", key="cal_q", placeholder=hint,
                                  label_visibility="collapsed", icon=":material/search:").strip()

    pad = timedelta(days=7)
    events = ui.in_range(ctx.events, first - pad, last + pad)
    if not st.session_state.get("cal_shifts", False):
        events = events[~events["event_type"].isin(C.SHIFT_LIKE_TYPES)]
    if not st.session_state.get("cal_cancelled", False):
        events = events[events["status"] != "cancelled"]
    if not st.session_state.get("cal_ski_signups", False):
        events = ctx.fold_ski(events)
    else:  # the ski sheet's Salesforce copies too, but every other booking still once (its twin's sign-ups on it)
        events = ctx.with_sign_ups(events[~events["event_id"].isin(set(ctx.twin_of))])
    events = _search(events, query)

    st.html(HOLD_CSS + TODAY_IN_VIEW_JS + CARD_FIT_JS, unsafe_allow_javascript=True)  # one element, every run
    with rail:
        if side:
            with st.container(key="cal_mini"):
                _mini_month(ctx, anchor, first, last, p, dark)
            st.caption(MINI_NOTE)
        else:
            if st.session_state.get("cal_pick") != anchor:
                st.session_state["cal_pick"] = anchor
            day_box.date_input("Go to a day", value=None, key="cal_pick", on_change=_picked, format="MM/DD/YYYY")
        cal_box, filter_box = st.container(), st.container()
        with filter_box:  # shown under the calendar list, but applied first so the counts match
            events = _more_filters(events, ctx, folded=side, wide=wide)
        with cal_box:
            on = ui.calendar_list(ui.in_range(events, first, last), columns=3 if wide else 1)
        st.divider()
        row = st.columns(4) if wide else [st.container()] * 4
        row[0].toggle("Staff shifts", key="cal_shifts",
                      help="Instructor and staff shifts (the ski schedule has one per person per day). Off keeps "
                           "the calendar readable.")
        row[1].toggle("Cancelled", key="cal_cancelled", help="Show cancelled events, struck through.")
        if ctx.ski_duplicates:
            row[2].toggle("Salesforce ski sign-ups", key="cal_ski_signups",
                          help="Ski lessons show once, from the ski sheet, with the instructor on them. Switch this "
                               "on to also see the Salesforce offerings for the same half days (spots and sign-ups; "
                               "Salesforce doesn't list instructors). The Ski & Snowboard schedule compares the two.")
        if not phone:
            row[3].toggle("Keep this panel at the side", key="cal_side",
                          help="On: search, the small month and your calendars stay to the left of the calendar. "
                               "Off: they fold into a panel above it, and the calendar gets the whole width.")
        if grid:
            _time_controls(wide)
        if phone:
            download_slot = st.container(key="cal_download")

    shown = calendars.visible(events, on)
    on_screen = ui.in_range(shown, first, last).to_dict("records")
    scale, fit = _scale(), bool(_kept("cal_fit", False))
    hours = (0, 24) if _kept("cal_all_hours", False) else fit_hours(on_screen, first, last)
    hc = ui.settings().contrast
    p = status_pal(p, dark)
    with main:
        if last < ctx.first_day - timedelta(days=1) or first > ctx.last_day + timedelta(days=1):
            st.info(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                    f"{ctx.last_day.day}, {ctx.last_day.year}. Nothing outside it is loaded yet.")
        counts = chip_counts(on_screen, ctx)
        preset_attention(ctx.view.role, view, counts)
        picked, legend_slot = _legend(counts, phone, lead=functools.partial(_day_switch, ctx, view),
                                      box=chips_box)
        if legend_slot is not None:
            download_slot = legend_slot
        shown = only(shown, picked, ctx)
        lanes = day_mode(ctx, view) == DAY_MODES[1]
        singles, blocks = grouped_events(shown.to_dict("records"), GROUP_AT.get(view), first - pad, last + pad)
        named = view == "Agenda"
        fc_events = ([_fc_event(ev, ctx, dark, p, view, hours, month=first if view == "Month" else None, phone=phone)
                      for ev in singles]
                     + [_fc_block(b, ctx, dark, p, named, short=phone and view == "Month", stepped=grid)
                        for b in blocks])
        if view == "Agenda":  # strict time order (FullCalendar's eventOrder too)
            fc_events.sort(key=lambda e: (str(e["start"])[:10], not e.get("allDay"), str(e["start"])))
        clickable = {b["id"]: b for b in blocks}
        needy = needy_blocks(blocks, ctx)
        chips, day_blocks = fix_chips(view, shown.to_dict("records"), ctx, dark, p, phone=phone)
        fc_events += chips
        clickable.update(day_blocks)
        fc_events = drag_events(fc_events, ctx, view)
        steps_css = _steps_css(fc_events, ui.text_scale())  # takes each card's steps out of what FullCalendar gets
        callbacks = ["eventClick", "dateClick"] if view == "Month" else ["eventClick"]
        callbacks += ["eventChange"] if can_drag(ctx, view) else []
        digest = hashlib.md5("|".join(sorted(shown["event_id"])).encode()).hexdigest()[:8]
        # frame_css first: it may start with an @import
        look = (access.frame_css(ui.settings()) + _scaled(_css(p) + _spacing_css(view, fit, ui.text_scale()))
                + _short_css() + "\n" + _daygrid_css(view) + ("\n" + _agenda_css(ui.text_scale()) if view == "Agenda" else "")
                + "\n" + _bar_css(dark, hc, p) + "\n" + _changed_css(p) + "\n" + axis_css(view, p)
                + ("\n" + _day_lines_css(day_lines(on_screen, first, last, ctx), p, dark, hc,
                                         short=view in ("Work week", "Week"), agenda=view == "Agenda")
                   if grid or view == "Agenda" else "")
                + ("\n" + fix_list_css(dark, hc, p) if view == "Agenda" else "")
                + "\n" + _peeks_css(singles, ctx, view, p, first, last) + "\n" + steps_css
                + access.FRAME_PHONE_CSS + FILL_CSS)
        key = calendar_key(view, anchor, dark, phone, digest + ui.wkey(look))
        if lanes:  # Day > Staff lanes: the Team day for the bookings shown, the lessons nobody teaches pinned above
            _staff_lanes(ctx, anchor, ui.in_range(shown, first, last).to_dict("records"),
                         frozenset(shown["event_id"]) if picked else frozenset())
        else:
            none = nothing_booked(view, ui.in_range(shown, first, last).to_dict("records"), on, anchor, bool(picked))
            if none:
                st.markdown(f"<p class='rb-cal-none'>{html.escape(none)}</p>", unsafe_allow_html=True)
            with st.container(key="cal_frame"):
                calendar(events=fc_events, options=_options(ctx, view, anchor, scale=scale, hours=hours, fit=fit,
                                                            picked=bool(picked), records=on_screen),
                         custom_css=look, callbacks=callbacks, key=key,
                         on_change=functools.partial(_clicked, key, clickable, needy,
                                                     drag_whys(fc_events, ctx) if "eventChange" in callbacks else {}))
        in_view = ui.in_range(shown, first, last)
    # The download sits at the end of the chips' row (a phone: under the panel), so nothing under the calendar makes
    # the page scroll.
    _download(download_slot, in_view, ctx, first, phone)
    ui.keep_day_in_address(anchor)
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    from . import team_day
    team_day.person_clicked(PAGE)  # ... and a name on Staff lanes opens that person's schedule
    ui.show_details(ctx, PAGE)
    show_group(ctx)
