"""Calendar: every NAC calendar in one place, Outlook style.

Left rail: a mini month to jump to any day (days with conflicts are
underlined), "My calendars" (each with its own color) to switch calendars on
and off, then more filters and the time grid's scale. Main area: Day, Work
week, Week (the default), Month or Agenda. Click an event for its details;
click a day in Month to open that day. The day is shared with Home and
Program schedules.

Above the calendar, chips count what is on screen ("✕ 2 need an instructor",
"! 3 need people", "✓ 9 ready") and are its key: each looks like the cards
it counts, and picking one shows only those cards (CHIPS). Under each day's
name in Day, Work week and Week one line sums the day up ("14 lessons ·
✕ 2 need an instructor · 18 of 24 volunteers", or "✓ All ready"); zeros are
left out (DayLine), in the words Home's overview uses. That line is drawn in
the calendar's own header, which can't be clicked, so a day with problems
also gets a "✕ 3 to fix" chip at the top of its all-day row, as in Month,
that lists them (fix_chips).

Every card says its status with an icon and words ("✓ Ready", "! Needs 1
volunteer"), never by color alone, and keeps its calendar's color bar even
when it is red, orange or cancelled. Text wraps between words, never with an
automatic hyphen, and a card shows whole lines only; a short card keeps its
program and status. A week card counts volunteers; pointing at it shows
everything in its hover text, with volunteers' names only where the rules
allow them (ui.Context.volunteer_names_ok). The pointer can move onto the
hover text; keyboard focus opens nothing over the next day (Enter opens the
details, with the same words).

The time grid shows the working day stretched to fit what is on screen
(fit_hours), or every hour; 15 minutes, 30 minutes or an hour a row; and
"Fit to screen" fits the whole day and week without scrolling. The now line
has a spoken label, and screen-reader users are pointed to Agenda, a list.

On a phone (ui.is_phone) the rail folds into "Search, calendars and filters"
above the calendar, with a date box instead of the mini month, the view menu
is a drop-down so Today, the arrows and it fit on one line, and the calendar
opens as Agenda, a list, as it does whenever lists are chosen in
Accessibility & display (ui.use_lists).

Each booking shows once (ui.Context.fold_ski): a Salesforce offering sits on
the Outlook or sheet row that says who teaches it, with its sign-ups. Ski
lessons show once, from the ski sheet with the instructor on them; the
Salesforce offerings for the same half days stay off unless "Salesforce ski
sign-ups" is switched on, and the other twins stay folded either way.

Several events on one calendar with the same start and end (a morning of ski
lessons) show as one counted block; click it to list them (GROUP_AT).
"""
from __future__ import annotations

import calendar as pycal
import functools
import hashlib
import html
import re
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd
import streamlit as st
from streamlit_calendar import calendar

from .. import access, assistant, calendars, planning, readiness, theme
from .. import config as C
from .. import help as page_help
from .. import rules, ui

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
# A booking a published Roundup plan changed lately (ui.changes, for C.CHANGED_MARK_DAYS): its card ends with
# "✎ Changed in Roundup" in navy (_changed_css), its hover text says what changed and when, and a chip counts them.
CHANGED = "changed"
DRAFT = "draft"  # a booking a Roundup draft changes: dotted, with "✎ Draft" (seen only by roles that publish)
DRAFT_FLAG = f"{C.STATUSES['draft']['icon']} {C.STATUSES['draft']['label']}"
# The chips above the calendar, in the order they show: what needs fixing first, what changed last.
CHIPS = (readiness.NO_INSTRUCTOR, readiness.NEEDS, CONFLICT, readiness.READY, readiness.UNKNOWN,
         readiness.CANCELLED, CHANGED)
MARKS = {**readiness.ICONS, CONFLICT: CONFLICT_MARK, CHANGED: ui.CHANGED_MARK}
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
    return st.session_state.setdefault("cal_view", "Agenda" if ui.use_lists() else "Week")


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
    if view == "Month":
        first = anchor.replace(day=1)
        return first, first.replace(day=pycal.monthrange(first.year, first.month)[1])
    return anchor, anchor + timedelta(days=6)


def _shifted(view: str, anchor: date, step: int) -> date:
    if view == "Day":
        return anchor + timedelta(days=step)
    if view == "Month":
        y, m = divmod(anchor.month - 1 + step, 12)
        year, month = anchor.year + y, m + 1
        return date(year, month, min(anchor.day, pycal.monthrange(year, month)[1]))
    return anchor + timedelta(days=7 * step)


def _title(view: str, first: date, last: date) -> str:
    if view == "Day":
        return f"{first:%A, %B} {first.day}, {first.year}"
    if view == "Month":
        return f"{first:%B %Y}"
    # As Outlook writes them: "December 14–18, 2026" (a closed en dash inside one month), spaced across months.
    # Word joiners (U+2060, never seen or read out) keep "14–18" whole when a long title wraps.
    if first.year != last.year:
        return f"{first:%B} {first.day}, {first.year} – {last:%B} {last.day}, {last.year}"
    if first.month != last.month:
        return f"{first:%B} {first.day} – {last:%B} {last.day}, {last.year}"
    return f"{first:%B} {first.day}\u2060–\u2060{last.day}, {last.year}"


NEXT_WORK_WEEK = "Next work week"


def title_for(view: str, first: date, last: date, today: date) -> str:
    """The toolbar's title. Work week on a Saturday or Sunday shows the coming week, and says so."""
    words = _title(view, first, last)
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
.fc-event.rb-st-unknown {{ border-top: 1px dashed {p['st_unknown']} !important; border-right: 1px dashed {p['st_unknown']} !important;
  border-bottom: 1px dashed {p['st_unknown']} !important; }}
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
.fc-event.rb-hold, .fc-event.rb-request {{ border-style: dashed !important;
  background-image: repeating-linear-gradient(135deg, transparent 0 6px, rgba(127,127,127,.14) 6px 12px); }}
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


def _card_parts(ev: dict, ctx: ui.Context, names: bool) -> tuple[str, str, list[str]]:
    """(status line, program, the rest) of a card. The status line is the status in an icon and words
    ("✓ Ready", "! Needs 1 volunteer"), a conflict and a booking that isn't confirmed yet, or that a Roundup draft
    changes ("✎ Draft"). The rest ends with the place and any room on it."""
    status = ev["status"]
    st_ = ctx.status(ev)
    conflict = ev["event_id"] in ctx.conflict_ids
    info = C.STATUSES.get(status, {"icon": "•", "label": status})
    booking = "" if status in ("confirmed", "cancelled") else f"{info['icon']} {info['label']}"
    if not booking and change_mark(ev, ctx) == DRAFT:
        booking = DRAFT_FLAG
    bits = readiness.card_bits(ev, ui.who(ev, ctx), st_, vol_names=names, roster=ctx.roster)
    title, rest = bits[0], bits[1:]
    chip = rest.pop(0) if st_.applies and rest else ("– Cancelled" if status == "cancelled" else "")
    flags = " · ".join(x for x in (chip, f"{CONFLICT_MARK} Conflict" if conflict else "", booking) if x)
    rooms = _rooms(ev, title)
    return flags, title, rest + ([", ".join(rooms)] if rooms else [])


def peek_text(ev: dict, ctx: ui.Context) -> str:
    """Everything a week card says, with room to say it (its hover text): calendar and time, status,
    program, who and place, then what Roundup changed on it lately and when ("✎ Changed in Roundup: Emery P. in
    place of Wren G. · 10:45 AM"). Volunteers are named only where the rules allow it, else counted; one who
    picked up a spot is never named in a change."""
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
    """(row, rows): the week a day sits in on Month's grid, which shows only the weeks that touch the month."""
    grid0 = _monday(month.replace(day=1))
    last = month.replace(day=pycal.monthrange(month.year, month.month)[1])
    return (day - grid0).days // 7, (_monday(last) - grid0).days // 7 + 1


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
              hours: tuple[int, int] = (6, 22), month: date | None = None) -> dict:
    """One event for FullCalendar, in the order program managers asked for: status, program,
    instructor (or NO INSTRUCTOR), participants, volunteers, place. Every card leads with its status
    in an icon and words ("✓ Ready", "! Needs 1 volunteer"); Month, one short line, keeps the icon.
    Day and Agenda name confirmed volunteers where the rules allow it; a week counts them and says the
    rest in its hover text. In Agenda (a list with only a colored dot) the calendar's name leads, so
    nothing is told by color alone."""
    cal = ev.get("cal", "other")
    status = ev["status"]
    st_ = ctx.status(ev)
    conflict = ev["event_id"] in ctx.conflict_ids
    names = view in ("Day", "Agenda") and ctx.volunteer_names_ok
    flags, title, rest = _card_parts(ev, ctx, names)
    mark = change_mark(ev, ctx)
    if view == "Agenda":  # a list: the mark in its words (elsewhere the card's last line, _changed_css)
        # No line starts with "·" (ui.keep_together keeps it with the word before it, and a time whole).
        text = ui.keep_together(" · ".join(x for x in (calendars.label(cal), flags, title, *rest,
                                                       ui.CHANGED_LABEL if mark == CHANGED else "") if x))
    elif view == "Month":
        text = (f"{st_.icon} " if st_.applies else "") + (f"{CONFLICT_MARK} " if conflict else "") + title
    else:
        text = LINE_BREAK.join(x for x in (flags, title, " · ".join(rest)) if x)
    fmt = "%Y-%m-%d" if ev["all_day"] else "%Y-%m-%dT%H:%M:%S"
    classes = [f"rb-{status}", f"rb-cal-{cal}", f"rb-st-{st_.key}" if st_.applies else "rb-st-none"]
    if conflict:
        classes.append("rb-conflict")
    if mark == DRAFT and status != DRAFT:
        classes.append("rb-draft")  # dotted, as a draft booking is; never "Changed in Roundup"
    elif mark == CHANGED:
        classes.append("rb-changed")
    if _has_peek(ev, view):
        classes.append(_peek_class(ev["event_id"]))
        if _opens_up(ev, view, hours, month):
            classes.append("rb-pk-up")
    return {"id": ev["event_id"], "title": text, "start": ev["start"].strftime(fmt), "end": ev["end"].strftime(fmt),
            "allDay": bool(ev["all_day"]), **_look(st_, cal, dark, p), "classNames": classes,
            # Problems first wherever events stack or share a day.
            "rank": readiness.RANK[st_.key] - (0.5 if conflict else 0) if st_.applies else 2.5 - (0.5 if conflict else 0)}


CHANGED_MARK_EM = 12  # a Month card narrower than this (in its own text's ems) leaves the mark out


def _changed_css(p: dict[str, str]) -> str:
    """"✎ Changed in Roundup" on a changed card (rb-changed), in navy (the heading color: news, never orange), after
    everything else it says, so a card too short for it drops it first (its hover text and Details say it). Its words
    stay together (no-break spaces): in the time grid a line of its own, the last, ending in "…" in a card narrower
    than it, as a long word does; in Month after the title, a whole line's piece or none (an inline block within its
    three lines), left out of a card narrower than it. The all-day row's one line has no room for it. On a red,
    orange or cancelled card it takes the card's own text color, which has the contrast there."""
    mark = css_text(ui.NBSP.join(f"{ui.CHANGED_MARK} {ui.CHANGED_WORDS}".split(" ")))
    filled = ".rb-st-no_instructor, .rb-st-needs, .rb-st-cancelled"
    month = ".fc-dayGridMonth-view .fc-daygrid-event.rb-changed .fc-event-title::after"
    return "\n".join([
        f'.fc-timegrid-event.rb-changed .fc-event-title::after {{ content: "\\A {mark}"; white-space: pre-line; '
        f"color: {p['heading']}; font-weight: 700; }}",
        f'{month} {{ content: "{mark}"; display: inline-block; white-space: nowrap; margin-left: .3em; '
        f"color: {p['heading']}; font-weight: 700; }}",
        f"@container (max-width: {CHANGED_MARK_EM}em) {{ {month} {{ content: none; }} }}",
        f".fc-event.rb-changed:is({filled}) .fc-event-title::after {{ color: inherit; }}"])


def _on_days(ev: dict, first: date, last: date) -> bool:
    """The event touches a day from first to last (both included)."""
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    return start < pd.Timestamp(last) + pd.Timedelta(days=1) and end > pd.Timestamp(first)


def _peeks_css(singles: list[dict], ctx: ui.Context, view: str, p: dict, first: date | None = None,
               last: date | None = None) -> str:
    """A week card's hover text, beside the card. It is drawn, not read out: the card opens its details
    for that, with Enter too. Only the pointer opens it, and the pointer can move onto it without it
    closing (WCAG 1.4.13): it touches its card and takes the pointer, so there is no gap to cross.
    Keyboard focus opens nothing, so tabbing never covers the next day. Each card on screen (first to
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
            "letter-spacing: 0; text-decoration: none; pointer-events: auto; cursor: pointer; }")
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
    (a lesson "needs an instructor", as Home's overview says it)."""
    words = {readiness.NO_INSTRUCTOR: f"{n} {'needs' if n == 1 else 'need'} an instructor",
             readiness.NEEDS: f"{n} {'needs' if n == 1 else 'need'} people",
             CONFLICT: f"{n} with a conflict",
             readiness.READY: f"{n} ready",
             readiness.UNKNOWN: f"{n} staffing unknown",
             readiness.CANCELLED: f"{n} cancelled",
             CHANGED: f"{n} changed in Roundup"}[kind]
    return f"{MARKS[kind]} {words}" if icon else words


def chip_kinds(st_: readiness.Status, conflict: bool, changed: bool = False) -> set[str]:
    """The chips an event counts under: its status (if it is a staffed program), a conflict, and a change a
    published Roundup plan made lately (change_mark)."""
    kinds = {st_.key} if st_.applies else set()
    kinds = kinds | {CONFLICT} if conflict else kinds
    return kinds | {CHANGED} if changed else kinds


def _kinds_of(ev: dict, ctx) -> set[str]:
    return chip_kinds(ctx.status(ev), ev["event_id"] in ctx.conflict_ids, change_mark(ev, ctx) == CHANGED)


def chip_counts(records: list[dict], ctx: ui.Context) -> dict[str, int]:
    """How many of the events on screen fall under each chip."""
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
# filled, conflicts and unknown staffing dashed, ready quiet with its green edge, cancelled grey, changed in Roundup
# navy (theme.CHANGED).
CHIP_LOOK = {readiness.NO_INSTRUCTOR: ("no_instructor", "border", "solid"),
             readiness.NEEDS: ("needs", "border", "solid"),
             CONFLICT: ("conflict", "border", "dashed"),
             readiness.READY: ("ready", "border", "solid"),
             readiness.UNKNOWN: ("unknown", "border", "dashed"),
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


def legend_css(options: list[str]) -> str:
    """Colors for the chips, by their place in the row: Streamlit gives a pill's button no id or name of its
    own (its buttons are the only children of the row, in the order of the options)."""
    box = ".st-key-cal_chips"
    rules_ = [f"{box} button {{ font-weight: 600 !important; }}",
              f"{box} button p {{ color: inherit !important; font-weight: inherit !important; }}",
              f"{box} button:hover {{ filter: brightness(.95); }}",
              # Picked: a ring around the chip as well as Streamlit's own pressed state.
              f"{box} button[data-selected] {{ box-shadow: 0 0 0 2px var(--rb-card), 0 0 0 4px var(--rb-heading) "
              "!important; font-weight: 800 !important; }"]
    for i, kind in enumerate(options, start=1):
        name, edge, style = CHIP_LOOK[kind]
        rules_.append(f"{box} button:nth-of-type({i}) {{ background: var(--st-{name}-fill) !important; "
                      f"color: var(--st-{name}-text) !important; border: 2px {style} var(--st-{name}-{edge}) !important; }}")
    return "<style>" + "\n".join(rules_) + "</style>"


LEGEND_KEY, PICKED_KEY = "cal_chips", "cal_show"


def _picked_changed() -> None:
    st.session_state[PICKED_KEY] = list(st.session_state.get(LEGEND_KEY) or [])


def _show_all() -> None:
    st.session_state[PICKED_KEY] = []


def _legend(counts: dict[str, int], phone: bool = False):
    """The chips: a count of each status on screen that is also the key to the cards' colors and
    marks. Picking one or more shows only those cards. On a computer the row ends with the download's slot, at its
    right, so it is drawn even with no chips (Download always has its place); on a phone the download is at the end
    of the folded panel. Returns the picked chips and the download's slot (None on a phone)."""
    picked = set(st.session_state.get(PICKED_KEY) or [])
    options = [k for k in CHIPS if counts.get(k) or k in picked]
    if not options and phone:
        return set(), None
    slot = None
    with st.container(key="cal_legend", horizontal=True, vertical_alignment="center", gap="small"):
        if options:
            # The chips start from the remembered choice on every run (the options change with what's on screen).
            st.session_state[LEGEND_KEY] = [k for k in options if k in picked]
            # In a box of their own, which takes the row's room left of Download: chips that don't fit one line
            # wrap inside it, and Download keeps its place at the right of their first line.
            with st.container(key="cal_chips_box", horizontal=True, vertical_alignment="center", gap="small"):
                st.pills("Show only", options, selection_mode="multi", key=LEGEND_KEY, on_change=_picked_changed,
                         format_func=lambda k: chip_phrase(k, counts.get(k, 0)), label_visibility="collapsed")
                if picked:
                    st.button("Show all", key="cal_show_all", on_click=_show_all, type="tertiary",
                              icon=":material/close:", help="Show every card again")
        if not phone:
            # The download goes here once the calendar knows what it shows. A container, not st.empty(): an empty
            # slot took the last run's button away at the start of each run, and the calendar jumped up and back.
            slot = st.container(key="cal_download", width="content")
    if options:
        st.html(legend_css(options))
    return picked & set(options), slot


@dataclass(frozen=True)
class DayLine:
    """What one day holds, for the line under its name in the time grid. "Lessons" are the staffed
    programs (readiness.applies), as Home's overview counts them."""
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

    def parts(self, icons: bool = True) -> list[str]:
        out = [ui.plural(self.lessons, "lesson")] if self.lessons else []
        for kind, n in ((readiness.NO_INSTRUCTOR, self.red), (readiness.NEEDS, self.needs),
                        (CONFLICT, self.conflicts)):
            if n:
                out.append(chip_phrase(kind, n, icons))
        if not (self.red or self.needs or self.conflicts):
            if self.unknown:
                out.append(chip_phrase(readiness.UNKNOWN, self.unknown, icons))
            elif self.lessons:
                out.append(f"{readiness.ICONS[readiness.READY]} All ready" if icons else "All ready")
        vols = readiness.volunteers_text(self.vols_have, self.vols_need)
        return out + ([vols] if vols else [])

    @property
    def text(self) -> str:
        return " · ".join(self.parts())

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
            if not st_.applies:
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


def _day_lines_css(lines: dict[date, DayLine], p: dict, dark: bool, high_contrast: bool) -> str:
    """The line under each day's name, drawn in the calendar's own header. Its words are read out with
    the day's name, without the marks. A part too long for a narrow day (compact spacing, Fit to screen)
    breaks between its words, never inside one, rather than run into the next day's name."""
    line = ".fc .fc-col-header-cell .fc-scrollgrid-sync-inner::after"
    css = [_scaled(f"{line} {{ display: block; margin: .25rem .4rem 0 .55rem; padding-left: .4rem; "
                   f"border-left: 3px solid transparent; font-size: .72rem; font-weight: 500; line-height: 1.3; "
                   f"letter-spacing: 0; white-space: normal; overflow-wrap: normal; word-break: normal; "
                   f"text-align: left; color: {p['muted']}; }}")]
    for day, summary in sorted(lines.items()):
        if not summary.text:
            continue
        loud = summary.level in ("red", "orange", CONFLICT)
        bar = day_bar(summary.level, dark, high_contrast, p["card"]) if summary.level else "transparent"
        shown, said = css_text(_nbsp(summary.text)), css_text(summary.spoken)
        css.append(f'.fc .fc-col-header-cell[data-date="{day.isoformat()}"] .fc-scrollgrid-sync-inner::after {{ '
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


def _fc_block(block: dict, ctx: ui.Context, dark: bool, p: dict, name_calendar: bool = False) -> dict:
    worst, counts, conflict = _block_status(block, ctx)
    pending = sum(1 for e in block["events"] if e["status"] in C.PENDING_STATUSES)
    problems = [chip_phrase(k, counts[k]) for k in (readiness.NO_INSTRUCTOR, readiness.NEEDS) if counts[k]]
    # A booking in it a published Roundup plan changed lately: counted in words, last (its own card, once the chip
    # picks it out, says what changed).
    changed = sum(1 for e in block["events"] if change_mark(e, ctx) == CHANGED)
    title = " · ".join(x for x in [f"▦ {_block_label(block)}", *problems, f"{CONFLICT_MARK} Conflict" if conflict else "",
                                   f"{pending} not confirmed" if pending else "",
                                   chip_phrase(CHANGED, changed) if changed else ""] if x)
    if name_calendar:
        title = f"{calendars.label(block['cal'])} · {title}"
    fmt = "%Y-%m-%d" if block.get("all_day") else "%Y-%m-%dT%H:%M:%S"
    loud = worst.applies and worst.problem
    classes = ["rb-confirmed", f"rb-cal-{block['cal']}", "rb-group", f"rb-st-{worst.key}" if loud else "rb-st-none"]
    if conflict:
        classes.append("rb-conflict")
    return {"id": block["id"], "title": title, "start": block["start"].strftime(fmt),
            "end": block["end"].strftime(fmt), "allDay": bool(block.get("all_day")),
            **_look(worst, block["cal"], dark, p), "classNames": classes,
            "rank": readiness.RANK[worst.key] if loud else 2.5}


def fix_chips(view: str, records: list[dict], ctx: ui.Context, dark: bool,
              p: dict) -> tuple[list[dict], dict[str, dict]]:
    """One chip per day that has problems ("✕ 3 to fix"), at the top of the day in Month and at the top of
    its all-day row in the time grid, just under the line that counts them (that line is drawn in the
    calendar's own header, which can't be clicked). It looks like the day's loudest problem, as the
    line's bar does: red when an instructor is missing, orange when people are, else a conflict's dashed
    edge. Each opens the list of that day's problems, like a counted block. Agenda, a list, already
    shows every event, so it gets none."""
    if view == "Agenda":
        return [], {}
    by_day: dict[date, list[dict]] = {}
    for ev in records:
        st_ = ctx.status(ev)
        if (st_.applies and st_.problem) or ev["event_id"] in ctx.conflict_ids:
            by_day.setdefault(ev["start"].date(), []).append(ev)
    hc = ui.settings().contrast
    out, blocks = [], {}
    for d, evs in sorted(by_day.items()):
        keys = {ctx.status(e).key for e in evs if ctx.status(e).applies}
        kind = next((k for k in (readiness.NO_INSTRUCTOR, readiness.NEEDS) if k in keys), CONFLICT)
        c = (theme.conflict_colors(dark, hc) if kind == CONFLICT
             else theme.status_colors(kind, dark, hc, p["card"], p["ink"]))
        bid = f"day-{d:%Y%m%d}"
        blocks[bid] = {"id": bid, "cal": "other", "start": pd.Timestamp(d), "end": pd.Timestamp(d) + pd.Timedelta(days=1),
                       "events": evs, "all_day": True, "day": True, "label": f"{len(evs)} to fix"}
        out.append({"id": bid, "title": f"{MARKS[kind]} {len(evs)} to fix", "start": d.isoformat(),
                    "end": (d + timedelta(days=1)).isoformat(), "allDay": True, "backgroundColor": c["fill"],
                    "borderColor": c["border"], "textColor": c["text"],
                    "classNames": ["rb-daycount"] + (["rb-daycount-conflict"] if kind == CONFLICT else []), "rank": -1})
    return out, blocks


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
def _toolbar(ctx: ui.Context, view: str, first: date, last: date, phone: bool) -> None:
    """Today, back, forward, the title and the view, on one row on a computer (ui.inject_css says how it fits at
    1366 px with the menu open; Download is at the end of the chips' row, _legend). On a phone the view is a
    drop-down, so the first four share one line under the title."""
    today = today_for(ctx)
    # A row that wraps on a narrow screen (st.columns would stack every button on its own line).
    with st.container(key="cal_toolbar", horizontal=True, vertical_alignment="center", gap="small"):
        st.button("Today", key="cal_today", on_click=ui.set_day, args=(today,),
                  help=f"Go to {today:%A, %B} {today.day}")
        st.button("", key="cal_prev", on_click=_go, args=(-1,), icon=":material/chevron_left:", help="Back")
        st.button("", key="cal_next", on_click=_go, args=(1,), icon=":material/chevron_right:", help="Forward")
        with page_help.title_row("cal_title"):
            page_help.title_beside(PAGE, "Calendar", title_for(view, first, last, today),
                                   "" if view == "Agenda" else AGENDA_HINT)
        # A phone has no room for five choices in a row, or for a five-day grid.
        views = [v for v in VIEWS if v != "Work week" or view == v] if phone else list(VIEWS)
        key = "cal_view_menu" if phone else "cal_view_w"
        if st.session_state.get(key) != view:
            st.session_state[key] = view  # e.g. a click on a day in Month opened Day
        if phone:
            st.selectbox("View", views, key=key, on_change=_set_view, args=(key,), label_visibility="collapsed")
        else:
            st.segmented_control("View", views, key=key, on_change=_set_view, args=(key,), required=True,
                                 label_visibility="collapsed")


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
        people = cols[0].multiselect("Staff", staff_ids, format_func=ctx.staff_name, key="cal_staff")
        locs = cols[1].multiselect("Location", sorted(x for x in events["location"].unique() if x), key="cal_loc")
        statuses = cols[2].multiselect("Status", [s for s in C.STATUSES if s in set(events["status"])],
                                       format_func=ui.status_text, key="cal_status")
        codes = sorted({code for pc in events["program_code"] for code in pc.split("/") if code})
        progs = cols[3].multiselect("Program", codes, format_func=lambda k: f"{k} · {C.PROGRAMS[k]['name']}"
                                    if k in C.PROGRAMS else k, key="cal_prog")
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
           # Titles wrap between words, never inside one and never with a hyphen the browser adds; a word
           # too long for a narrow card ends in "…" (the hover text and Details say it whole).
           ".fc-timegrid-event .fc-event-title, .fc-timegrid-event .fc-event-time { white-space: pre-line; "
           "overflow-wrap: normal; word-break: normal; hyphens: manual; overflow: hidden; text-overflow: ellipsis; }",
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


def _tag_css() -> str:
    """Every card starts with its program in small capitals ("REC ·", "EQUESTRIAN ·"), so nobody has to
    know the colors to tell programs apart. Agenda, a list, already leads with the calendar's name, and
    a day's "to fix" chip spans programs, so neither gets one."""
    # In the time grid the program gets a line of its own that ends in "…" when the card is narrow, so a
    # word is never split; in Month and the all-day row (one line per event) it leads the line. A short
    # card (too short for two lines) puts it in front of the status instead, and leaves out the time,
    # which its place in the grid already gives.
    css = [".fc-timegrid-event .fc-event-title::before, .fc-daygrid-event .fc-event-title::before { "
           "font-size: .8em; font-weight: 800; letter-spacing: .03em; text-transform: uppercase; }",
           ".fc-timegrid-event .fc-event-title::before { display: block; white-space: nowrap; overflow: hidden; "
           "text-overflow: ellipsis; }",
           ".fc-timegrid-event-short .fc-event-title::before { display: inline; }",
           ".fc-timegrid-event-short .fc-event-time { display: none; }",
           ".fc-timegrid-event-short .fc-event-title { font-size: 1em; }"]
    for key in C.CALENDARS:
        text = calendars.tag(key).replace("\\", "").replace('"', "'")
        css.append(f'.fc-timegrid-event.rb-cal-{key} .fc-event-title::before {{ content: "{text}"; }}')
        css.append(f'.fc-timegrid-event-short.rb-cal-{key} .fc-event-title::before {{ content: "{text} \\00B7  "; }}')
        css.append(f'.fc-daygrid-event.rb-cal-{key} .fc-event-title::before {{ content: "{text} \\00B7  "; }}')
    return "\n".join(css)


# Month and the all-day row, in ems of a card's own text: the room a card's status mark takes, its time in
# bold ("12:45 PM", with its gap), its padding, and the least of its title worth showing beside a program.
LINE_MARK_EM, LINE_TIME_EM, LINE_PAD_EM, LINE_TITLE_EM = 1.1, 4.8, 0.7, 4.0
LINE_NO_TIME_EM = 8.5  # narrower than this, Month's cards leave out the time (the hover text has it)


def _tag_em(key: str) -> float:
    """About how wide a card's program tag is ("EQUESTRIAN · "), in ems of the card's text: small capitals
    at .8em, a little spaced (measured in the browser: from 2.4em for "SKI ·" to 9.3em for "SCHOOL
    DISTRICT ·"; this errs wide)."""
    return round(0.66 * len(calendars.tag(key)) + 0.8, 2)


def _daygrid_css(view: str) -> str:
    """Month's cards and the all-day row's are one line each. The time keeps its whole width in bold, never
    cut; the program and title end in "…" at the card's edge (the hover text says it all). A card too
    narrow for its program as well leaves the program out, then (in Month) the time, so its status mark
    always shows. A day's "to fix" chip has no program: in a narrow day it wraps between its words."""
    if view not in ("Month", *TIME_GRID):
        return ""
    month = view == "Month"
    scope = ".fc-dayGridMonth-view" if month else ".fc-timegrid"
    css = [".fc .fc-daygrid-event { container-type: inline-size; }",
           ".fc .fc-daygrid-event .fc-event-time { flex: none; max-width: none; overflow: visible; "
           "margin-right: .25em; }",
           ".fc .fc-daygrid-event .fc-event-title-container { flex: 1 1 0%; min-width: 0; overflow: hidden; }",
           ".fc .fc-daygrid-event .fc-event-title { display: block; max-width: 100%; overflow: hidden; "
           "white-space: nowrap; text-overflow: ellipsis; }",
           ".fc .fc-daygrid-event.rb-daycount .fc-event-title { white-space: normal; overflow-wrap: normal; }"]
    if month:
        # A seventh of the width holds no line like "9 AM ✓ CY - Sample Rehab Partners": in Month a card's time,
        # status and title run on as one short paragraph, broken between words, up to three lines (the month
        # scrolls inside its frame). Only a longer one ends in "…".
        css += [".fc .fc-dayGridMonth-view .fc-daygrid-event .fc-event-main-frame { display: -webkit-box; "
                "-webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; white-space: normal; }",
                ".fc .fc-dayGridMonth-view .fc-daygrid-event :is(.fc-event-time, .fc-event-title-container, "
                ".fc-event-title) { display: inline; white-space: normal; overflow: visible; overflow-wrap: normal; "
                "word-break: normal; }",
                # The time stays whole ("10:30 AM", never "10:30" / "AM"), and a card too narrow for it leaves it
                # out: each as specific as the rule above and after it, so they win.
                ".fc .fc-dayGridMonth-view .fc-daygrid-event .fc-event-time { white-space: nowrap; }",
                f"@container (max-width: {LINE_NO_TIME_EM}em) {{ .fc .fc-dayGridMonth-view .fc-daygrid-event "
                ".fc-event-time { display: none; } }"]
    for key in C.CALENDARS:
        room = LINE_PAD_EM + (LINE_TIME_EM if month else 0) + _tag_em(key) + LINE_MARK_EM + LINE_TITLE_EM
        css.append(f"@container (max-width: {room:.2f}em) {{ {scope} .fc-daygrid-event.rb-cal-{key} "
                   ".fc-event-title::before { content: none; } }")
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


def _options(ctx: ui.Context, view: str, anchor: date, *, scale: str = SCALE,
             hours: tuple[int, int] = (6, 22), fit: bool = False, picked: bool = False) -> dict:
    """FullCalendar's options. `picked`: chips are picked, so an empty list says that is why."""
    # Utah's clock, in sample mode too while the sample shows today (else the start of its day): todo.now_for.
    from ..todo import now_for
    now = pd.Timestamp(now_for(ctx.snap.mode, ctx.default_day))
    month = view == "Month"
    roomy = _roomy() and not fit
    first, last = _range(view, anchor)
    lo, hi = hours
    # Open at the current time when today is in view (an hour before it), else at the start of the grid.
    top = max(lo, min(hi - 1, now.hour - 1)) if first <= now.date() <= last else lo
    line_px = CARD_LINE_REM * 16 * ui.text_scale()  # the frame's rem is 16px
    # FullCalendar reads initialDate only when it is drawn. A day or week keeps one calendar (see calendar_key):
    # its valid range is the days on screen, and FullCalendar moves to a new one when it changes.
    valid = {} if month else {"validRange": {"start": first.isoformat(),
                                             "end": (last + timedelta(days=1)).isoformat()}}
    agenda = _range("Agenda", anchor)
    return valid | {
        "initialView": VIEWS[view], "initialDate": (first if view == "Work week" else anchor).isoformat(),
        "headerToolbar": False, "timeZone": "UTC", "now": now.strftime("%Y-%m-%dT%H:%M:%S"),
        # On a computer the calendar fills the window below the header (its frame is sized by the page's CSS);
        # on a phone it is a list as tall as it needs.
        "nowIndicator": True, "firstDay": 1,
        # The now line says what it is to a screen reader (the dot beside the hours stays silent).
        "nowIndicatorContent": {"html": f"<span class='rb-sr'>{html.escape(now_label(now))}</span>"},
        "height": "auto" if ui.is_phone() else "100vh",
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
        # In a week a card's place in the grid already says when it is, so it carries no time (as in Outlook);
        # Day and Agenda keep the times.
        "displayEventTime": view in ("Day", "Agenda", "Month"),
        "businessHours": {"daysOfWeek": [1, 2, 3, 4, 5], "startTime": f"{WORK_HOURS[0]:02d}:00",
                          "endTime": f"{WORK_HOURS[1]:02d}:00"},
        "eventDisplay": "block", "dayMaxEvents": 4 if month else 3,
        # Nothing moves by default: a planner's own cards say they can (drag_events), and a drop only opens
        # Change this booking with the new time filled in. On the quarter hour, as the pop-up's From and To.
        "editable": False, "snapDuration": "00:15:00",
        # Problems first wherever events stack or share a day (rank: red, orange, then the rest).
        "eventOrder": "rank,start,-duration,title",
        # Day has room for several events side by side, a week for two. Past that, the rest are behind a
        # small "+2 more" at the top (a list that opens in place).
        "eventMaxStack": _day_stack(roomy) if view == "Day" else 2, "slotEventOverlap": False,
        # On a phone a day in Month is too narrow for "+3 more": "+3" (it is still read out "Show 3 more events").
        "moreLinkClick": "popover", "moreLinkText": "" if ui.is_phone() else "more",
        # A week shows when each event starts (one short line); Day and Agenda show the end too.
        "fixedWeekCount": False, "navLinks": False, "displayEventEnd": view in ("Day", "Agenda"),
        # Events can be reached with Tab and opened with Enter, not only clicked.
        "eventInteractive": True,
        "views": {
            # Month's one-line cards: "9 AM" and "9:30 AM", so the title keeps more of its room.
            "dayGridMonth": {"eventTimeFormat": {"hour": "numeric", "minute": "2-digit", "omitZeroMinute": True}},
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
TODAY_IN_VIEW_JS = """<script>
(function () {
  var W = window;
  if (W.__rbCalToday) return;
  W.__rbCalToday = true;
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
      if (f.__rbTodayDone) continue;
      var d = null;
      try { d = f.contentDocument; } catch (e) { f.__rbTodayDone = true; continue; }
      if (!d || !d.querySelector('.fc-view')) continue;  // not drawn yet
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


def calendar_key(view: str, anchor: date, dark: bool, phone: bool, content: str) -> str:
    """The big calendar's key. A new key draws a new calendar in a new frame: the old one goes, the area is blank
    while the new one loads, and the page under it moves. So on a computer a day, a week or the agenda keeps one
    calendar per view, and Back, Forward, Today and new events or colors move or redraw it in place (its
    validRange, _options). Month gets one per month: moved in place, the days before the 1st and after the last
    would be greyed out. A phone's list is as tall as it needs, and a frame takes its height only when it is
    drawn, so there each range and each change of what is on it (`content`) gets a new one. The nonce ends it
    (bumped after a click, so the same card can be clicked again)."""
    where = str(anchor) + "-" + content if phone else (f"{anchor:%Y-%m}" if view == "Month" else "")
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


def _handle_click(state, blocks: dict[str, dict]) -> None:
    """A card, a counted block or a day's chip opens Details; a day in Month opens that day. A card dropped at a new time (eventChange) opens Change this booking with that time filled in: nothing is saved
    on the drop, and Cancel puts the card back (edit.close_edit bumps the calendar). Bumping the key gives the
    calendar a fresh state, so the same card can be clicked again."""
    if not isinstance(state, dict):
        return
    if state.get("callback") == "eventChange":
        moved = state.get("eventChange", {}).get("event", {}) or {}
        eid = moved.get("id")
        if eid and eid not in blocks and moved.get("start") and moved.get("end"):
            from . import edit
            edit.open_edit(str(eid), field="when", start=moved["start"], end=moved["end"], page=PAGE)
        else:
            ui.bump("cal")
        return
    if state.get("callback") == "eventClick":
        eid = state.get("eventClick", {}).get("event", {}).get("id")
        if eid in blocks:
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


def _clicked(key: str, blocks: dict[str, dict]) -> None:
    """The calendar's on_change: it runs before the page does, so a click takes one run, not two."""
    _handle_click(st.session_state.get(key), blocks)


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
    _toolbar(ctx, view, first, last, phone)
    ui.had_day_line(ctx, PAGE)  # a fresh visit opened on today in place of the address's day gone by
    download_slot = None  # the chips' row's end (a phone: the end of the folded panel)
    dark, p = ui.is_dark(), ui.pal()
    grid = view in TIME_GRID
    side = not phone and st.session_state.get("cal_side", False)
    if side:
        rail, main = st.columns([1.05, 4], gap="medium")
    else:
        # Folded above the calendar, so the calendar gets the whole width (always on a phone).
        q = str(st.session_state.get("cal_q") or "").strip()
        label = "Search, calendars and filters" + (f" · searching “{q}”" if q else "")
        rail, main = st.expander(label, icon=":material/filter_list:"), st.container()
    # Folded on a computer, the panel is as wide as the page: lay it out in rows, not one long column.
    wide = not side and not phone
    search_box, day_box = rail.columns([3, 1], vertical_alignment="bottom") if wide else (rail, rail)
    query = search_box.text_input("Search", key="cal_q", placeholder="Search titles, groups, places",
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

    st.html(HOLD_CSS + TODAY_IN_VIEW_JS, unsafe_allow_javascript=True)  # one element, drawn on every run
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
        picked, legend_slot = _legend(chip_counts(on_screen, ctx), phone)
        if legend_slot is not None:
            download_slot = legend_slot
        shown = only(shown, picked, ctx)
        singles, blocks = grouped_events(shown.to_dict("records"), GROUP_AT.get(view), first - pad, last + pad)
        named = view == "Agenda"
        fc_events = ([_fc_event(ev, ctx, dark, p, view, hours, month=first if view == "Month" else None)
                      for ev in singles]
                     + [_fc_block(b, ctx, dark, p, named) for b in blocks])
        clickable = {b["id"]: b for b in blocks}
        chips, day_blocks = fix_chips(view, shown.to_dict("records"), ctx, dark, p)
        fc_events += chips
        clickable.update(day_blocks)
        fc_events = drag_events(fc_events, ctx, view)
        callbacks = ["eventClick", "dateClick"] if view == "Month" else ["eventClick"]
        callbacks += ["eventChange"] if can_drag(ctx, view) else []
        digest = hashlib.md5("|".join(sorted(shown["event_id"])).encode()).hexdigest()[:8]
        # frame_css first: it may start with an @import
        look = (access.frame_css(ui.settings()) + _scaled(_css(p) + _spacing_css(view, fit, ui.text_scale()))
                + _tag_css() + "\n" + _daygrid_css(view) + ("\n" + _agenda_css(ui.text_scale()) if view == "Agenda" else "")
                + "\n" + _bar_css(dark, hc, p) + "\n" + _changed_css(p)
                + ("\n" + _day_lines_css(day_lines(on_screen, first, last, ctx), p, dark, hc) if grid else "")
                + "\n" + _peeks_css(singles, ctx, view, p, first, last) + access.FRAME_PHONE_CSS + FILL_CSS)
        key = calendar_key(view, anchor, dark, phone, digest + ui.wkey(look))
        with st.container(key="cal_frame"):
            calendar(events=fc_events, options=_options(ctx, view, anchor, scale=scale, hours=hours, fit=fit,
                                                        picked=bool(picked)),
                     custom_css=look, callbacks=callbacks, key=key,
                     on_change=functools.partial(_clicked, key, clickable))
        in_view = ui.in_range(shown, first, last)
    # The download sits at the end of the chips' row (a phone: under the panel), so nothing under the calendar makes
    # the page scroll.
    _download(download_slot, in_view, ctx, first, phone)
    ui.keep_day_in_address(anchor)
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)
