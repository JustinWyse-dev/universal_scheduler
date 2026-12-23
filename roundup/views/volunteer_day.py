"""A volunteer's Home (views/home.py routes them here): the spots the volunteer team asks them to pick up first, then
their next shift, then To do, their day and what's coming up.

- Spots that need you (_spots): the open offers made to this volunteer (todo._offers' rows, keys "offer-…"), which
  only the volunteer team makes (w12 sign-off: a program manager's or Leadership's offer of volunteer spots waits
  for the team). Each is To do's own row (Pick it up, No thanks) with "! Urgent · The volunteer team asks for help
  with this one." under it; "Taken: …" and "Filled: …" follow, muted. An answer shows in its row's place, as To
  do's do, and To do doesn't list them again. Nothing here lists or counts a spot the team hasn't offered.
- Your next shift (_next_card): when it is, what it is and where, who leads it (staff, first name and initial),
  how many other volunteers are on it (counted, never named), whether it's confirmed, and Details. Confirm stays in
  To do: one place to answer.

No check-in, nothing sends, and "Can't make it" asks no reason.
"""
from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from .. import icons, people, planning, readiness, rules, todo, ui
from . import answer, home
from .my_day import _and, place_words

PAGE = home.PAGE
SPOTS = "spots"           # the list a spot's answer belongs to (answer.take_done)
SPOTS_BOX = "home_spots_list"
NEXT_BOX = "rb_hold_next"
NEXT_KEY = "home-next-see"
URGENT = f"{readiness.ICONS[readiness.NEEDS]} Urgent"
ASKS = "The volunteer team asks for help with this one."


def is_spot(t: todo.Todo) -> bool:
    """A spot offered to this volunteer (open, taken by someone else first, or filled another way)."""
    return str(t.key).startswith("offer-")


def keep(t: todo.Todo) -> bool:
    """keep hook: To do lists everything but the spots, which are listed first, under Spots that need you."""
    return not is_spot(t)


def urgent_html() -> str:
    """Under an open spot: the needs-people mark and the word (never red: red is a lesson with no instructor), then
    who asks."""
    return (f"<div class='rb-todo-meta'><span class='rb-chip-status rb-st-needs'>{html.escape(URGENT)}</span>"
            f"{ui.NBSP}· {html.escape(ASKS)}</div>")


def _spots(ctx: ui.Context, found: list[todo.Todo]) -> bool:
    """'Spots that need you', drawn as Home's lists are (one keyed block whose rows keep their places, an answer in
    its row's place). True when drawn."""
    rows = [t for t in found if is_spot(t)]
    rows = [t for t in rows if t.action == "offer"] + [t for t in rows if t.action != "offer"]  # open ones first
    done = answer.take_done(SPOTS)
    kept = home._answers(SPOTS, done)
    if not rows and not kept:
        st.session_state.pop(f"_rb_places_{SPOTS}", None)
        return False
    with st.container(key=SPOTS_BOX):
        ui.section("Spots that need you")
        keyed = {ui.wkey(SPOTS, t.key): t for t in rows}
        for p in home._places(SPOTS, list(keyed), kept):
            if p in keyed:
                t = keyed[p]
                d = kept.get(p)  # an answer given on a row that is still here: it didn't go through
                note = (urgent_html() if t.action == "offer" else "") + (answer.done_html(d.ok, d.words) if d else "")
                home._todo_row(ctx, t, p, note, where=SPOTS)
            elif p.startswith(home.DONE_AT):
                home._todo_done(ctx, kept[p.removeprefix(home.DONE_AT)], p.removeprefix(home.DONE_AT))
            else:
                st.empty()
    return True


def when_words(start, today: date, all_day: bool = False) -> str:
    """'Today, 9:00 AM', 'Tomorrow, 9:00 AM', 'Thursday, 9:00 AM' (this week), 'Thu Dec 31, 9:00 AM' later."""
    start = pd.Timestamp(start)
    d = start.date()
    at = "all day" if all_day else rules.fmt_time(start)
    if d == today:
        day = "Today"
    elif (d - today).days == 1:
        day = "Tomorrow"
    elif 0 < (d - today).days < 7:
        day = f"{d:%A}"
    else:
        day = f"{d:%a %b} {d.day}"
    return f"{day}, {at}"


def program_of(ev: dict) -> str:
    """The program in words: its department, or its program codes named in full."""
    dept = str(ev.get("department") or "").strip()
    if dept and dept.lower() not in ("nan", "unassigned"):
        return dept
    code = ev.get("program_code")
    codes = code if isinstance(code, (list, tuple)) else [code] if code and str(code).lower() != "nan" else []
    return ui.program_words(codes)


def crew(ctx: ui.Context, ev: dict, me: str) -> tuple[list[str], int]:
    """(who leads it: the staff on it, first name and initial, by name; how many other volunteers are on it).
    Volunteers are counted, never named."""
    vols = set(ctx.volunteer_ids)
    staff = [str(s) for s in (ev.get("staff") or [])]
    leads = [s for s in dict.fromkeys(staff) if s != me and s not in vols and s in ctx._names]
    names = [people.short_name(ctx.staff_name(s)) for s in sorted(leads, key=lambda s: ctx.staff_name(s))]
    others = ({s for s in staff if s in vols} | set(planning.volunteers_added(ev))) - {me}
    return names, len(others)


def crew_words(names: list[str], others: int) -> str:
    """'Led by Pat E., with 2 other volunteers' (either part alone; '' with neither)."""
    vol = f"{others} other {'volunteer' if others == 1 else 'volunteers'}" if others else ""
    if names:
        return f"Led by {_and(names)}" + (f", with {vol}" if vol else "")
    return f"With {vol}" if vol else ""


def next_html(ctx: ui.Context, ev: dict, me: str) -> str:
    """The card's words. HTML."""
    head = f"Your next shift{ui.NBSP}· {when_words(ev['start'], ui.today(ctx), bool(ev.get('all_day')))}"
    where = f"{ui.NBSP}· ".join(home._words(x) for x in (program_of(ev), place_words(ev)) if x)
    names, others = crew(ctx, ev, me)
    with_ = crew_words(names, others)
    state = planning.answer_for(ctx.plans, str(ev["event_id"]), me)
    said = (answer.state_chip("confirmed") if state == "confirmed"
            else f"<span class='rb-todo-meta'>{html.escape(readiness.ICONS[readiness.UNKNOWN])} Not confirmed yet</span>")
    return (f"<div class='rb-todo'>{icons.icon('date')}<div class='rb-todo-text'>"
            f"<div class='rb-todo-meta'><strong>{home._words(head)}</strong></div>"
            f"<div class='rb-todo-title'>{home._words(str(ev['title']))}</div>"
            + (f"<div>{where}</div>" if where else "")
            + (f"<div class='rb-todo-meta'>{home._words(with_)}</div>" if with_ else "")
            + f"<div style='margin-top:.3rem'>{said}</div></div></div>")


def _next_card(ctx: ui.Context) -> bool:
    """Your next shift (todo.next_event), with Details. True when drawn (nothing with no next shift)."""
    ev = todo.next_event(ctx)
    if ev is None or not ctx.view.staff_id:
        return False
    with st.container(key=NEXT_BOX, border=True):
        st.markdown(next_html(ctx, ev, ctx.view.staff_id), unsafe_allow_html=True)
        st.button("Details", key=NEXT_KEY, type="tertiary", icon=":material/open_in_new:",
                  on_click=ui.open_details, args=([ev["event_id"]], PAGE, str(ev["title"])))
        ui.name_button(NEXT_KEY, f"Details: {ev['title']}")
    return True


def _top(ctx: ui.Context, day: date, found: list[todo.Todo]) -> bool:
    """top hook: Spots that need you, then Your next shift."""
    drew = _spots(ctx, found)
    return _next_card(ctx) or drew


def render(ctx: ui.Context) -> None:
    home._personal(ctx, top=_top, keep=keep, details=False)
    ui.show_details(ctx, PAGE)  # each booking's words and Details open it here
