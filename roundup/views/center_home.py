"""Whole center's day on Home, for Leadership and a program manager: one picture of every program's day.

`render(ctx, day, shown)` draws, in Home's one day box (home.DAY_BOX), beside Needs you today and This week
(views/manager_home.py draws those and the title row):

- on a computer, the day by program (ui.day_timeline: a row per program's calendar across the day, bookings that
  overlap as one block, each opening its bookings in Details);
- on a phone, with extra-large text or "Show schedules as: Lists" (ui.use_lists), the day as one list in time order
  (day_list): a compact row a booking, "10:30 AM · Recreation · Cycling · ✕ No instructor", each a button that opens
  its Details, a "Now" row on today, the all-day bookings left to the one quiet line above it and Ready in quiet
  words. No program cards and no scoreboard: the day itself.

What each mark means is in Help, never a key on the page. It draws no title and calls neither ui.board_clicks nor
ui.show_details: Home calls ui.board_clicks(PAGE) once and ends with ui.show_details(ctx, PAGE), so every row opens
there. Volunteers are counted, never named. Tests: tests/test_home_w23.py, tests/test_center_home.py.
"""
from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from .. import config as C
from .. import calendars, rules, ui

CSS = """
ul.rb-cday { list-style:none; margin:.2rem 0 .6rem 0; padding:0; }
ul.rb-cday li { margin:0; padding:.3rem 0; border-bottom:1px solid var(--rb-border); line-height:1.45; }
ul.rb-cday button.rb-cday-b { background:none; border:0; margin:0; padding:0; font:inherit; color:var(--rb-ink);
  text-align:left; cursor:pointer; white-space:normal; overflow-wrap:break-word; min-height:24px; }
ul.rb-cday button.rb-cday-b:hover .rb-cday-t { text-decoration:underline; }
ul.rb-cday button.rb-cday-b:focus-visible { outline:2px solid var(--rb-heading); outline-offset:2px; }
.rb-cday-when { font-weight:700; color:var(--rb-heading); white-space:nowrap; }
.rb-cday-t { color:var(--rb-link); text-decoration:underline; text-underline-offset:.15em; }
.rb-cday .rb-st { white-space:nowrap; }
.rb-cday .rb-cday-ok { white-space:nowrap; color:var(--rb-muted); }
ul.rb-cday li.rb-list-now { border-bottom:0; padding:.35rem 0 .1rem 0; }
"""


def rows(ctx: ui.Context, day: date, shown: pd.DataFrame) -> list[dict]:
    """The day's bookings with a start and end time as the list shows them, in time order: {"event_id", "when", "s"
    (its start), "program", "title", "status" ('✕ No instructor', '' when none applies), "look", "conflict"}. The
    bookings the day by program leaves off (shifts, on call, time off, banners: ui.TIMELINE_HIDE) are left off here
    too, and so are the all-day ones (ui.allday_on's: the one quiet line above the list counts them)."""
    if shown is None or shown.empty:
        return []
    found = shown[~shown["event_type"].isin(ui.TIMELINE_HIDE)]
    if not found.empty:
        long = (pd.to_datetime(found["end"]) - pd.to_datetime(found["start"])) >= pd.Timedelta(hours=14)
        found = found[~(found["all_day"].fillna(False).astype(bool) | long)]
    if found.empty:
        return []
    out = []
    conflicted = ctx.conflict_ids
    for ev in found.sort_values(["start", "title"]).to_dict("records"):
        s = ctx.status(ev)
        out.append({"event_id": str(ev["event_id"]), "s": pd.Timestamp(ev["start"]),
                    "when": rules.fmt_time(pd.Timestamp(ev["start"])),
                    "program": program_of(ev),
                    "title": ui.title_words(ev, ctx) or str(ev.get("title") or ""),
                    "status": s.chip if s.applies else "", "look": s.key if s.applies else "",
                    "conflict": str(ev["event_id"]) in conflicted})
    return out


def program_of(ev: dict) -> str:
    """The booking's program as the day by program names its row: its calendar's name ("Camps", never the department
    family "Camps/Community/Education"), else its department; '' for none."""
    cal = str(ev.get("cal") or "")
    if cal and cal != "other" and cal in C.CALENDARS:
        return calendars.label(cal)
    dept = str(ev.get("department") or "")
    return "" if dept in ("", C.UNASSIGNED) else dept


def row_words(r: dict) -> str:
    """'10:30 AM · Recreation · Cycling · ✕ No instructor' ('… · ⚠︎ Conflict' with a conflict)."""
    parts = [r["when"], r["program"], r["title"], r["status"], "\u26a0\ufe0e Conflict" if r["conflict"] else ""]
    return " · ".join(p for p in parts if p)


def now_html(now) -> str:
    """The list's "Now, 12:40 PM" row (ui._now_row's look), between what has started and what hasn't."""
    return (f"<li class='rb-list-now' role='separator'><span>Now, {html.escape(ui.keep_together(rules.fmt_time(now)))}"
            "</span></li>")


def list_html(found: list[dict], day: date, now=None) -> str:
    """The day as one list a screen reader counts: each row a button that opens its booking in Details (ui.open_attr),
    its time first, then the program, the booking and its status as a mark and words (Ready as quiet grey words, so a
    problem stands out). On today a "Now, 12:40 PM" row sits where now is (`now`, ui.todo_now), as home.day_list
    has it."""
    name = f"Every program, {day:%A, %B} {day.day}"
    items = []
    at = ui.now_row_at(found, now)
    for n, r in enumerate(found):
        if n == at:
            items.append(now_html(now))
        head = f"{r['title']} · {day:%a %b} {day.day}"
        status = ("" if not r["status"] else
                  f" · <span class='rb-cday-ok'>{html.escape(r['status'])}</span>" if r["look"] == "ready" else
                  f" · <span class='rb-st rb-st-{html.escape(r['look'])}'>{html.escape(r['status'])}</span>")
        conflict = " · <span class='rb-st rb-st-conflict'>\u26a0\ufe0e Conflict</span>" if r["conflict"] else ""
        program = f" · {html.escape(r['program'])}" if r["program"] else ""
        items.append(f"<li><button type='button' class='rb-cday-b' aria-label=\"{html.escape(row_words(r), quote=True)}\""
                     f"{ui.open_attr([r['event_id']], head)}><span class='rb-cday-when'>{html.escape(r['when'])}"
                     f"</span>{program} · <span class='rb-cday-t'>{html.escape(r['title'])}</span>{status}{conflict}"
                     "</button></li>")
    if at is not None and at >= len(found):
        items.append(now_html(now))
    return f"<ul class='rb-cday' aria-label=\"{html.escape(name, quote=True)}\">{''.join(items)}</ul>"


def nothing_words(day: date) -> str:
    return f"Nothing is booked with a start and end time on {day:%a %b} {day.day}."


def day_list(ctx: ui.Context, day: date, shown: pd.DataFrame) -> None:
    """Whole center's day as one list in time order, in Home's one day box (a phone, extra-large text, Lists)."""
    from . import home
    st.html(f"<style>{CSS}</style>")
    found = rows(ctx, day, shown)
    with st.container(key=home.DAY_BOX):
        if not found:
            st.markdown(f"<p class='rb-pline rb-muted'>{html.escape(nothing_words(day))}</p>", unsafe_allow_html=True)
            return
        st.markdown(list_html(found, day, ui.todo_now(ctx, day)), unsafe_allow_html=True)


def by_program(ctx: ui.Context, day: date, shown: pd.DataFrame, pins: dict | None = None) -> None:
    """Whole center's day by program (ui.day_timeline, a row per program's calendar, overlapping bookings as one
    block), in Home's one day box; `pins`, Needs you today's numbers on their bars."""
    from . import home
    with st.container(key=home.DAY_BOX):
        ui.day_timeline(shown, day, ctx, home.PAGE, max_lanes=1, pins=pins,
                        empty=lambda: st.markdown(f"<p class='rb-pline rb-muted'>{html.escape(nothing_words(day))}</p>",
                                                  unsafe_allow_html=True))


def render(ctx: ui.Context, day: date, shown: pd.DataFrame, pins: dict | None = None) -> None:
    """Whole center's one picture: the list where lists are wanted (ui.use_lists: a phone, extra-large text, Lists),
    else the day by program with Needs you today's numbers (`pins`) on their bars. `shown`: the day's bookings, each
    once (ctx.fold_ski)."""
    if ui.use_lists():
        day_list(ctx, day, shown)
    else:
        by_program(ctx, day, shown, pins)
