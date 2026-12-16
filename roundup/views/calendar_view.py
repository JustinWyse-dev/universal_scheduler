"""Calendar: every NAC calendar in one place, Outlook style.

Left rail: a mini month to jump to any day (days with conflicts are
underlined), "My calendars" (each with its own color) to switch calendars on
and off, then more filters. Main area: Day, Work week, Week (the default),
Month or Agenda. Click an event for its details; click a day in Month to open
that day. The day is shared with Home and Program schedules.

On a phone (ui.is_phone) the rail folds into "Search, calendars and filters"
above the calendar, with a date box instead of the mini month, and the
calendar opens as Agenda, a list, as it does whenever lists are chosen in
Accessibility & display (ui.use_lists).

Ski lessons show once, from the ski sheet with the instructor on them; the
Salesforce offerings for the same half days stay off unless "Salesforce ski
sign-ups" is switched on (ui.Context.fold_ski).

Several events on one calendar with the same start and end (a morning of ski
lessons) show as one counted block; click it to list them (GROUP_AT).
"""
from __future__ import annotations

import calendar as pycal
import hashlib
import re
from datetime import date, timedelta

import pandas as pd
import streamlit as st
from streamlit_calendar import calendar

from .. import access, calendars, readiness, theme
from .. import config as C
from .. import data, rules, ui

PAGE = "calendar"
VIEWS = {"Day": "timeGridDay", "Work week": "workWeek", "Week": "timeGridWeek", "Month": "dayGridMonth",
         "Agenda": "agenda"}
# How many events on one calendar with the same start and end become one counted block.
# Day has room for more side by side; Agenda is a list, so it always shows every event.
GROUP_AT = {"Day": 6, "Work week": 3, "Week": 3, "Month": 3}
LINE_BREAK = chr(10)  # who goes on its own line under an event's title


# ---------------------------------------------------------------------------
# Where the calendar is pointed (the shared day, see ui.current_day)
# ---------------------------------------------------------------------------
def _anchor(ctx: ui.Context) -> date:
    return ui.current_day(ctx)


def _view() -> str:
    return st.session_state.setdefault("cal_view", "Agenda" if ui.use_lists() else "Week")


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _range(view: str, anchor: date) -> tuple[date, date]:
    if view == "Day":
        return anchor, anchor
    if view == "Work week":
        return _monday(anchor), _monday(anchor) + timedelta(days=4)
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
    if first.year != last.year:
        return f"{first:%B} {first.day}, {first.year} – {last:%B} {last.day}, {last.year}"
    if first.month != last.month:
        return f"{first:%B} {first.day} – {last:%B} {last.day}, {last.year}"
    return f"{first:%B} {first.day}–{last.day}, {last.year}"


def _go(step: int) -> None:
    ui.set_day(_shifted(_view(), st.session_state[ui.DAY_KEY], step))


def _set_view() -> None:
    st.session_state["cal_view"] = st.session_state.get("cal_view_w") or _view()


def today_for(ctx: ui.Context) -> date:
    return ui.today(ctx)


# ---------------------------------------------------------------------------
# Look (FullCalendar renders in its own frame, so it gets its colors here)
# ---------------------------------------------------------------------------
_REM_SIZE = re.compile(r"font-size: (\d*\.?\d+)rem")


def _scaled(css: str) -> str:
    """Font sizes follow the text-size setting, which access.frame_css passes in as --rb-text."""
    return _REM_SIZE.sub(r"font-size: calc(\1rem * var(--rb-text, 1))", css)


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
  --fc-today-bg-color: {p['today']}; --fc-now-indicator-color: {C.ORANGE}; --fc-non-business-color: {p['surface']}88;
  --fc-list-event-hover-bg-color: {p['surface']}; --fc-highlight-color: {p['today']}; }}
.fc-theme-standard .fc-scrollgrid {{ border: 1px solid {p['border']}; border-radius: 10px; overflow: hidden; }}
.fc .fc-col-header-cell {{ padding: .45rem 0 .35rem; background: {p['card']}; text-align: left; }}
.fc .fc-col-header-cell-cushion {{ color: {p['ink']}; font-weight: 600; text-decoration: none; font-size: .9rem;
  padding-left: .55rem !important; }}
/* Today, as in Outlook: a bar across the top of its column and its name in the heading color. */
.fc .fc-col-header-cell.fc-day-today {{ box-shadow: inset 0 3px 0 {p['heading']}; }}
.fc .fc-col-header-cell.fc-day-today .fc-col-header-cell-cushion {{ color: {p['heading']}; font-weight: 800; }}
.fc .fc-timegrid-now-indicator-line {{ border-color: {C.ORANGE}; border-width: 2px 0 0; border-style: dashed; }}
.fc .fc-timegrid-now-indicator-arrow {{ border: none !important; width: 10px; height: 10px; border-radius: 50%;
  background: {C.ORANGE}; margin-top: -5px !important; right: -5px; left: auto; }}
.fc .fc-timegrid-axis-cushion {{ font-size: .72rem; }}
.fc .fc-timegrid-all-day .fc-daygrid-day-frame, .fc .fc-daygrid-body .fc-timegrid-axis {{ min-height: 0; }}
.fc .fc-timegrid .fc-daygrid-body .fc-daygrid-event {{ margin-top: 1px; margin-bottom: 1px; font-size: .74rem; }}
.fc .fc-daygrid-day-number {{ color: {p['ink']}; text-decoration: none; font-weight: 600; font-size: .85rem; }}
.fc .fc-day-today .fc-daygrid-day-number {{ background: {p['heading']}; color: {p['card']}; border-radius: 999px;
  min-width: 1.6em; text-align: center; margin: 2px; padding: 1px 6px; }}
.fc .fc-day-other .fc-daygrid-day-number {{ color: {p['muted']}; }}
.fc .fc-daygrid-day {{ cursor: pointer; }}
.fc .fc-timegrid-slot {{ height: 1.75em; }}
.fc .fc-timegrid-slot-minor {{ border-top-style: dotted; }}
.fc .fc-timegrid-slot-label-cushion, .fc .fc-timegrid-axis-cushion {{ color: {p['muted']}; font-size: .74rem; }}
.fc-event {{ border-width: 1px !important; border-left-width: 4px !important; border-radius: 5px !important;
  font-size: .78rem; box-shadow: none !important; cursor: pointer; }}
.fc-event.rb-st-no_instructor, .fc-event.rb-st-needs, .fc-event.rb-daycount {{ border-width: 2px !important;
  border-left-width: 6px !important; }}
.fc-event.rb-st-no_instructor .fc-event-title, .fc-event.rb-daycount .fc-event-title {{ font-weight: 700; }}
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
.fc .fc-bg-event.rb-problem {{ background: transparent !important; box-shadow: inset 0 -3px 0 {C.ORANGE}; }}
"""


def _look(ev_status: readiness.Status, cal: str, dark: bool, p: dict) -> dict:
    """Colors for one card: red and orange take the whole card; everything else stays quiet on the
    page's card color with the calendar's bar on the left (roundup/theme.py)."""
    contrast = ui.settings().contrast
    sw = calendars.swatch(cal, dark, contrast)
    if ev_status.applies and ev_status.key in (readiness.NO_INSTRUCTOR, readiness.NEEDS, readiness.CANCELLED):
        c = theme.status_colors(ev_status.key, dark, contrast, p["card"], p["ink"])
        return {"backgroundColor": c["fill"], "borderColor": c["border"], "textColor": c["text"]}
    return {"backgroundColor": p["card"], "borderColor": sw["bar"], "textColor": p["ink"]}


def _fc_event(ev: dict, ctx: ui.Context, dark: bool, p: dict, view: str) -> dict:
    """One event for FullCalendar, in the order program managers asked for: status, program,
    instructor (or NO INSTRUCTOR), participants, volunteers, place. Day and Agenda name confirmed
    volunteers where the rules allow it; Week counts them; Month shows a short colored chip. In Agenda
    (a list with only a colored dot) the calendar's name leads, so nothing is told by color alone."""
    cal = ev.get("cal", "other")
    status = ev["status"]
    st_ = ctx.status(ev)
    conflict = ev["event_id"] in ctx.conflict_ids
    info = C.STATUSES.get(status, {"icon": "•", "label": status})
    booking = "" if status in ("confirmed", "cancelled") else f"{info['icon']} {info['label']}"
    names = view in ("Day", "Agenda") and ctx.volunteer_names_ok
    bits = readiness.card_bits(ev, ui.who(ev, ctx), st_, vol_names=names)
    title, rest = bits[0], bits[1:]
    chip = rest.pop(0) if st_.applies and rest else ("– Cancelled" if status == "cancelled" else "")
    if view in ("Week", "Work week") and st_.applies and st_.key == readiness.READY:
        chip = ""  # a week is busy: a ready card says so with its green edge; only problems spend words
    flags = " · ".join(x for x in (chip, "\u26a0\ufe0e Conflict" if conflict else "", booking) if x)
    if view == "Agenda":
        text = " · ".join(x for x in (calendars.label(cal), flags, title, *rest) if x)
    elif view == "Month":
        text = (f"{st_.icon} " if st_.applies else "") + ("\u26a0\ufe0e " if conflict else "") + title
    else:
        text = LINE_BREAK.join(x for x in (flags, title, " · ".join(rest)) if x)
    fmt = "%Y-%m-%d" if ev["all_day"] else "%Y-%m-%dT%H:%M:%S"
    classes = [f"rb-{status}", f"rb-cal-{cal}", f"rb-st-{st_.key}" if st_.applies else "rb-st-none"]
    if conflict:
        classes.append("rb-conflict")
    return {"id": ev["event_id"], "title": text, "start": ev["start"].strftime(fmt), "end": ev["end"].strftime(fmt),
            "allDay": bool(ev["all_day"]), **_look(st_, cal, dark, p), "classNames": classes,
            # Problems first wherever events stack or share a day.
            "rank": readiness.RANK[st_.key] - (0.5 if conflict else 0) if st_.applies else 2.5 - (0.5 if conflict else 0)}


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
    problems = [f"✕ {counts[readiness.NO_INSTRUCTOR]} no instructor" if counts[readiness.NO_INSTRUCTOR] else "",
                f"! {counts[readiness.NEEDS]} need people" if counts[readiness.NEEDS] else "",
                "\u26a0\ufe0e Conflict" if conflict else ""]
    title = " · ".join(x for x in [f"▦ {_block_label(block)}", *problems,
                                   f"{pending} not confirmed" if pending else ""] if x)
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


def _day_counts(records: list[dict], ctx: ui.Context, dark: bool, p: dict) -> tuple[list[dict], dict[str, dict]]:
    """Month: one chip per day that has problems ("3 to fix"), red when an instructor is missing. Each
    opens the list of that day's problems, like a counted block."""
    by_day: dict[date, list[dict]] = {}
    for ev in records:
        st_ = ctx.status(ev)
        if (st_.applies and st_.problem) or ev["event_id"] in ctx.conflict_ids:
            by_day.setdefault(ev["start"].date(), []).append(ev)
    out, blocks = [], {}
    for d, evs in sorted(by_day.items()):
        red = any(ctx.status(e).key == readiness.NO_INSTRUCTOR for e in evs)
        c = theme.status_colors(readiness.NO_INSTRUCTOR if red else readiness.NEEDS, dark, ui.settings().contrast,
                                p["card"], p["ink"])
        bid = f"day-{d:%Y%m%d}"
        blocks[bid] = {"id": bid, "cal": "other", "start": pd.Timestamp(d), "end": pd.Timestamp(d) + pd.Timedelta(days=1),
                       "events": evs, "all_day": True, "label": f"{len(evs)} to fix"}
        out.append({"id": bid, "title": f"{'✕' if red else '!'} {len(evs)} to fix", "start": d.isoformat(),
                    "end": (d + timedelta(days=1)).isoformat(), "allDay": True, "backgroundColor": c["fill"],
                    "borderColor": c["border"], "textColor": c["text"], "classNames": ["rb-daycount"], "rank": -1})
    return out, blocks


def _block_heading(block: dict) -> str:
    start = block["start"]
    when = (f"night of {start:%a %b} {start.day}" if block.get("all_day")
            else f"{start:%a %b} {start.day}, {rules.fmt_range(start, block['end'])}")
    return f"{calendars.label(block['cal'])} · {_block_label(block)} · {when}"


# ---------------------------------------------------------------------------
# Pieces of the page
# ---------------------------------------------------------------------------
def _toolbar(ctx: ui.Context, view: str, first: date, last: date):
    today = today_for(ctx)
    if st.session_state.get("cal_view_w") != view:
        st.session_state["cal_view_w"] = view  # e.g. a click on a day in Month opened Day
    # A row that wraps on a narrow screen (st.columns would stack every button on its own line).
    with st.container(key="cal_toolbar", horizontal=True, vertical_alignment="center", gap="small"):
        st.button("Today", key="cal_today", on_click=ui.set_day, args=(today,),
                  help=f"Go to {today:%A, %B} {today.day}")
        st.button("", key="cal_prev", on_click=_go, args=(-1,), icon=":material/chevron_left:", help="Back")
        st.button("", key="cal_next", on_click=_go, args=(1,), icon=":material/chevron_right:", help="Forward")
        with st.container(key="cal_title", width="stretch"):
            ui.show_title("Calendar", _title(view, first, last))
        # A phone has no room for five choices in a row, or for a five-day grid.
        views = [v for v in VIEWS if v != "Work week" or view == v] if ui.is_phone() else list(VIEWS)
        st.segmented_control("View", views, key="cal_view_w", on_change=_set_view, required=True,
                             label_visibility="collapsed")
        st.toggle("Problems only", key="cal_problems",
                  help="Only what needs fixing: no instructor, volunteers or a horse still needed, or a conflict.")
        return st.empty()  # the Key popover goes here once the calendar knows what it shows


def _problem_days(ctx: ui.Context) -> set[date]:
    v = ui.active_violations(ctx)
    return set(v["date"]) if not v.empty else set()


def _mini_month(ctx: ui.Context, anchor: date, first: date, last: date, p: dict, dark: bool) -> None:
    options = {
        "initialView": "dayGridMonth", "initialDate": anchor.isoformat(), "timeZone": "UTC",
        "now": today_for(ctx).isoformat(), "firstDay": 1, "fixedWeekCount": False, "height": 262,
        "headerToolbar": {"left": "title", "center": "", "right": "prev,next"},
        "titleFormat": {"month": "long", "year": "numeric"}, "dayHeaderFormat": {"weekday": "narrow"},
    }
    span = [{"start": first.isoformat(), "end": (last + timedelta(days=1)).isoformat(), "display": "background"}]
    month0 = anchor.replace(day=1) - timedelta(days=7)
    span += [{"start": d.isoformat(), "end": (d + timedelta(days=1)).isoformat(), "display": "background",
              "classNames": ["rb-problem"]} for d in sorted(_problem_days(ctx)) if month0 <= d <= month0 + timedelta(days=50)]
    state = calendar(events=span, options=options, custom_css=access.frame_css(ui.settings()) + _scaled(_mini_css(p)),
                     callbacks=["dateClick"],
                     key=f"mini-{anchor:%Y%m}-{first}-{int(dark)}-{len(span)}-{ui.nonce('mini')}")
    if isinstance(state, dict) and state.get("callback") == "dateClick":
        picked = str(state.get("dateClick", {}).get("date", ""))[:10]
        try:
            ui.set_day(date.fromisoformat(picked))
        except ValueError:
            return
        ui.bump("mini")
        st.rerun()


def _more_filters(events: pd.DataFrame, ctx: ui.Context, folded: bool = True, wide: bool = False) -> pd.DataFrame:
    """Staff, location, status and program filters. Unfolded when the whole rail is already in a
    fold-out: Streamlit doesn't allow one fold-out inside another. Wide puts the four in a row."""
    box = st.expander("More filters", icon=":material/filter_list:") if folded else st.container()
    with box:
        if not folded:
            st.markdown("<div class='rb-calhead'>More filters</div>", unsafe_allow_html=True)
        cols = st.columns(4) if wide else [st.container()] * 4
        staff_ids = sorted({s for ids in events["staff"] for s in ids}, key=ctx.staff_name)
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


# Inside the calendar's frame the calendar is "100vh" tall: the frame's own height, which the page's CSS sets
# (the component scopes custom CSS to its wrapper, so html and body can't be styled from here).
FILL_CSS = "\n.fc { overflow: hidden; }"

# Roomy: the narrowest a day may get in the time grid, and the height of half an hour (both grow with
# the text size). Past that the grid scrolls instead of squeezing.
DAY_MIN_REM = {"Week": 10, "Work week": 10, "Day": 0}
SLOT_EM = {True: 2.6, False: 1.75}


def _spacing_css(view: str) -> str:
    """Room for events that overlap. FullCalendar sizes itself to the frame, so a minimum width on the
    calendar makes the frame scroll sideways instead of squeezing seven days into a narrow column."""
    roomy = _roomy()
    css = [f".fc .fc-timegrid-slot {{ height: {SLOT_EM[roomy]}em; }}",
           # Titles wrap between words; a word only breaks when it can't fit at all.
           ".fc-timegrid-event .fc-event-title, .fc-timegrid-event .fc-event-time { white-space: pre-line; "
           "overflow-wrap: break-word; word-break: normal; hyphens: auto; }",
           ".fc-timegrid-event .fc-event-main { overflow: hidden; }",
           ".fc .fc-timegrid-more-link { bottom: auto !important; height: auto !important; min-height: 1.5rem; "
           "padding: 0 .5rem; display: flex; align-items: center; justify-content: center; border-radius: 999px; "
           "font-size: .72rem; white-space: nowrap; box-shadow: 0 1px 4px rgba(0,0,0,.3); z-index: 5; }"]
    if roomy and DAY_MIN_REM.get(view):
        days = 5 if view == "Work week" else 7
        css.append(f".fc {{ min-width: calc(({days * DAY_MIN_REM[view]}rem + 4rem) * var(--rb-text, 1)); }}")
    if roomy:
        css.append(".fc-timegrid-event-harness + .fc-timegrid-event-harness .fc-timegrid-event, "
                   ".fc-timegrid-event-harness-inset .fc-timegrid-event { margin-left: 3px; }")
    return "\n".join(css)


def _tag_css() -> str:
    """Every card starts with its program in small capitals ("REC ·", "EQUESTRIAN ·"), so nobody has to
    know the colors to tell programs apart. Agenda, a list, already leads with the calendar's name, and
    a Month day's "to fix" chip spans programs, so neither gets one."""
    # In the time grid the program gets a line of its own that ends in "…" when the card is narrow, so a
    # word is never split; in Month and the all-day row (one line per event) it leads the line.
    css = [".fc-timegrid-event .fc-event-title::before, .fc-daygrid-event .fc-event-title::before { "
           "font-size: .8em; font-weight: 800; letter-spacing: .03em; text-transform: uppercase; }",
           ".fc-timegrid-event .fc-event-title::before { display: block; white-space: nowrap; overflow: hidden; "
           "text-overflow: ellipsis; }"]
    for key in C.CALENDARS:
        text = calendars.tag(key).replace("\\", "").replace('"', "'")
        css.append(f'.fc-timegrid-event.rb-cal-{key} .fc-event-title::before {{ content: "{text}"; }}')
        css.append(f'.fc-daygrid-event.rb-cal-{key} .fc-event-title::before {{ content: "{text} \\00B7  "; }}')
    return "\n".join(css)


def _options(ctx: ui.Context, view: str, anchor: date) -> dict:
    now = data.mountain_now() if ctx.snap.mode == "real" else pd.Timestamp(ctx.default_day) + pd.Timedelta(hours=10)
    month = view == "Month"
    roomy = _roomy()
    tall = min(ui.text_scale(), 1.3)  # bigger text needs a taller calendar
    first, last = _range(view, anchor)
    # Open at the current time when today is in view (an hour before it), else at the start of the day.
    here = first <= pd.Timestamp(now).date() <= last
    scroll = (pd.Timestamp(now) - pd.Timedelta(hours=1)).strftime("%H:00:00") if here else "07:30:00"
    scroll = max(scroll, "06:00:00")
    return {
        "initialView": VIEWS[view], "initialDate": (_monday(anchor) if view == "Work week" else anchor).isoformat(),
        "headerToolbar": False, "timeZone": "UTC", "now": pd.Timestamp(now).strftime("%Y-%m-%dT%H:%M:%S"),
        # On a computer the calendar fills the window below the header (its frame is sized by the page's CSS);
        # on a phone it is a list as tall as it needs.
        "nowIndicator": True, "firstDay": 1,
        "height": "auto" if ui.is_phone() else "100vh",
        "slotMinTime": "06:00:00", "slotMaxTime": "22:00:00", "scrollTime": scroll, "scrollTimeReset": False,
        # Roomy keeps each half hour tall and scrolls; compact stretches the rows to fill the height.
        "slotDuration": "00:30:00", "expandRows": not roomy, "allDaySlot": True, "allDayText": "All day",
        # "8 AM" and "9:30 AM", as Outlook writes them (the browser's own format, no FullCalendar "8a").
        "slotLabelFormat": {"hour": "numeric"},
        "eventTimeFormat": {"hour": "numeric", "minute": "2-digit"},
        # "Mon 14": the weekday and the date, left-aligned, as in Outlook.
        "dayHeaderFormat": {"weekday": "short"} if month else {"weekday": "short", "day": "numeric", "omitCommas": True},
        # In a week a card's place in the grid already says when it is, so it carries no time (as in Outlook);
        # Day and Agenda keep the times.
        "displayEventTime": view in ("Day", "Agenda", "Month"),
        "businessHours": {"daysOfWeek": [1, 2, 3, 4, 5], "startTime": "08:00", "endTime": "17:00"},
        "eventDisplay": "block", "dayMaxEvents": 4 if month else 3,
        # Problems first wherever events stack or share a day (rank: red, orange, then the rest).
        "eventOrder": "rank,start,-duration,title",
        # Day has room for several events side by side, a week for two. Past that, the rest are behind a
        # small "+2 more" at the top (a list that opens in place).
        "eventMaxStack": (4 if roomy else 5) if view == "Day" else 2, "slotEventOverlap": False,
        "moreLinkClick": "popover", "moreLinkText": "more",
        # A week shows when each event starts (one short line); Day and Agenda show the end too.
        "fixedWeekCount": False, "navLinks": False, "displayEventEnd": view in ("Day", "Agenda"),
        # Events can be reached with Tab and opened with Enter, not only clicked.
        "eventInteractive": True,
        "views": {
            "workWeek": {"type": "timeGrid", "duration": {"days": 7}, "hiddenDays": [0, 6]},
            "agenda": {"type": "list", "duration": {"days": 7}, "listDayFormat": {"weekday": "long"},
                       "listDaySideFormat": {"month": "long", "day": "numeric"}},
        },
        "noEventsContent": "Nothing on the calendars you have switched on.",
    }


def _handle_click(state, blocks: dict[str, dict]) -> None:
    if not isinstance(state, dict):
        return
    if state.get("callback") == "eventClick":
        eid = state.get("eventClick", {}).get("event", {}).get("id")
        if eid in blocks:
            ui.open_details([e["event_id"] for e in blocks[eid]["events"]], PAGE, _block_heading(blocks[eid]))
        elif eid:
            ui.open_details([eid], PAGE)
        if eid:
            ui.bump("cal")
            st.rerun()
    if state.get("callback") == "dateClick":
        picked = str(state.get("dateClick", {}).get("date", ""))[:10]
        try:
            ui.set_day(date.fromisoformat(picked))
            st.session_state["cal_view"] = "Day"
        except ValueError:
            pass
        ui.bump("cal")
        st.rerun()


def _picked() -> None:
    if st.session_state.get("cal_pick"):
        ui.set_day(st.session_state["cal_pick"])


def render(ctx: ui.Context) -> None:
    anchor, view = _anchor(ctx), _view()
    first, last = _range(view, anchor)
    key_slot = _toolbar(ctx, view, first, last)
    dark, p = ui.is_dark(), ui.pal()
    phone = ui.is_phone()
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
    events = _search(events, query)

    with rail:
        if side:
            _mini_month(ctx, anchor, first, last, p, dark)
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

    shown = calendars.visible(events, on)
    if st.session_state.get("cal_problems", False) and not shown.empty:
        keep = [(ctx.status(e).applies and ctx.status(e).problem) or e["event_id"] in ctx.conflict_ids
                for e in shown.to_dict("records")]
        shown = shown[pd.Series(keep, index=shown.index, dtype=bool)]
    p = status_pal(p, dark)
    with main:
        if last < ctx.first_day - timedelta(days=1) or first > ctx.last_day + timedelta(days=1):
            st.info(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                    f"{ctx.last_day.day}, {ctx.last_day.year}. Nothing outside it is loaded yet.")
        singles, blocks = grouped_events(shown.to_dict("records"), GROUP_AT.get(view), first - pad, last + pad)
        named = view == "Agenda"
        fc_events = ([_fc_event(ev, ctx, dark, p, view) for ev in singles]
                     + [_fc_block(b, ctx, dark, p, named) for b in blocks])
        clickable = {b["id"]: b for b in blocks}
        if view == "Month":
            chips, day_blocks = _day_counts(shown.to_dict("records"), ctx, dark, p)
            fc_events += chips
            clickable.update(day_blocks)
        callbacks = ["eventClick", "dateClick"] if view == "Month" else ["eventClick"]
        digest = hashlib.md5("|".join(sorted(shown["event_id"])).encode()).hexdigest()[:8]
        # frame_css first: it may start with an @import
        look = access.frame_css(ui.settings()) + _scaled(_css(p) + _spacing_css(view)) + _tag_css() + FILL_CSS
        with st.container(key="cal_frame"):
            state = calendar(events=fc_events, options=_options(ctx, view, anchor), custom_css=look,
                             callbacks=callbacks,
                             key=f"fc-{view}-{anchor}-{int(dark)}-{digest}-{ui.wkey(look)}-{ui.nonce('cal')}")
        _handle_click(state, clickable)

        in_view = ui.in_range(shown, first, last)
        n_cals = len({c for cs in in_view["cals"] for c in cs} & on) if not in_view.empty else 0
    # The key and the download sit in the toolbar, so nothing under the calendar makes the page scroll.
    with key_slot.container(), st.popover("Key", icon=":material/info:", help="What the colors and marks mean, "
                                          "and a download of this view"):
        st.caption(f"{ui.plural(len(in_view), 'event')} on {ui.plural(n_cals, 'calendar')} · "
                   "Red ✕ = no instructor · orange ! = needs volunteers or a horse · quiet with ✓ = ready · "
                   "dashed ? = staffing unknown · ⚠\ufe0e Conflict = a rule is broken · struck through = cancelled. "
                   "Each card: status, program, instructor, participants, volunteers (Vols filled/needed), place. "
                   "Dashed outline = on hold or requested · dotted = draft or estimate. "
                   + ("▦ = several at the same time on one calendar (or a night of lodge rooms): click to "
                      "list them. " if blocks else "")
                   + "Click an event for details" + ("; click a day to open it." if view == "Month" else ".")
                   + (" Events at the same time on one day: the first shows, \"+\" lists the rest. If the week is "
                      "wider than your screen, scroll sideways (Shift and the mouse wheel), or choose Compact "
                      "calendar spacing under Accessibility & display." if _roomy() and DAY_MIN_REM.get(view)
                      else "")
                   + ("" if phone else " In the small month, an orange underline marks a day with a conflict."))
        st.markdown("**Download this view**")
        ui.downloads(in_view.sort_values("start"), ctx, f"calendar-{first:%Y%m%d}", key="cal")
    ui.keep_day_in_address(anchor)
    ui.show_details(ctx, PAGE)
