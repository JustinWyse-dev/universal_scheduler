"""A staff member's Home (views/home.py routes them here): what they're on now and next first, then To do, their
day, who else in their program is working, and what's coming up.

- Now and next (now_and_next, pure; _now_card): on today only, while a booking of theirs today isn't over: "Now,
  until 11:45 AM: <title>, <place>", "Free until 12:45 PM" between bookings, "Next, 12:45 PM: <title>, <place>",
  or "Nothing more today." after the one under way. Under each, who is on it with them ("With Pat E. and Sam R.";
  volunteers counted, never named), or only how many when the program's shift_partners setting is off
  (roundup/privacy.py). Each booking's words open Details.
- Under the day's rows (_after_day): "Working in Recreation today: Pat E., Sam R." (staff of their own department
  working that day, never a volunteer, never anyone on time off; counted when the program's coworkers setting is
  off), then the manager on duty. The Equestrian session sheet's manager on duty is a line of its own, labeled, and
  only an Equestrian staff member sees it. Never a colleague's hours, time off, availability or level.

Nobody checks themselves in, and nothing sends (owner answers 2 and 5); "Can't make it" asks no reason (To do's own
buttons, views/answer.py). A Ski & Snowboard staff member's Home has My day and Front desk (views/front_desk.py): the
whole day's ski board, where the front desk checks people in.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import assistant, people, planning, privacy, rules, ui
from ..sources import equestrian
from . import answer, front_desk, home

PAGE = home.PAGE
SKIP_TYPES = ("time off", "banner", "closure")  # never "now" or "next": not something a person is on
NOW_BOX = "rb_hold_now"
NOW_KEY = "home-now-"  # a booking's button on the card: NOW_KEY + "now" or "next"
UNASSIGNED = ("", "unassigned", "nan", "none")
# A booking's words on the card are a link-like button: they read from the left and wrap between words like the
# text around them (a centered button label read oddly once it wrapped on a phone).
NOW_CSS = (f'.st-key-{NOW_BOX} [class*="st-key-{NOW_KEY}"] button {{ justify-content:flex-start !important; '
           "text-align:left; height:auto; max-width:100%; } "
           f'.st-key-{NOW_BOX} [class*="st-key-{NOW_KEY}"] button p {{ white-space:normal; text-align:left; margin:0; }}')


# ---------------------------------------------------------------------------
# Now and next (pure)
# ---------------------------------------------------------------------------
def now_and_next(events: pd.DataFrame, staff_id: str, now: datetime) -> dict:
    """The person's bookings on `now`'s day (planning.on_mask: a spot picked up in Roundup counts; rules.active: no
    cancelled one; no time off, banner, closure or all-day entry): {'now': the booking under way or None, 'next':
    the next one to start that day or None, 'free_until': the next one's start when they're between bookings
    (one earlier that day is over and none is under way), else None}. Pure."""
    out = {"now": None, "next": None, "free_until": None}
    if events is None or events.empty or not staff_id:
        return out
    t = pd.Timestamp(now)
    day0 = pd.Timestamp(t.date())
    day1 = day0 + pd.Timedelta(days=1)
    mine = rules.active(events)
    mine = mine[(mine["start"] < day1) & (mine["end"] > day0)]
    if mine.empty:
        return out
    mine = mine[planning.on_mask(mine, staff_id) & ~mine["event_type"].isin(SKIP_TYPES)
                & ~mine["all_day"].astype(bool)]
    if mine.empty:
        return out
    mine = mine.sort_values(["start", "end", "title"])
    under = mine[(mine["start"] <= t) & (mine["end"] > t)]
    later = mine[(mine["start"] > t) & (mine["start"] < day1)]
    over = mine[mine["end"] <= t]
    out["now"] = under.iloc[0].to_dict() if not under.empty else None
    out["next"] = later.iloc[0].to_dict() if not later.empty else None
    if out["now"] is None and out["next"] is not None and not over.empty:
        out["free_until"] = pd.Timestamp(out["next"]["start"])
    return out


def _time(ts) -> str:
    return rules.fmt_time(pd.Timestamp(ts))


def place_words(ev: dict) -> str:
    """Where a booking is: its location and rooms, each once ("" when it says nothing)."""
    rooms = ev.get("rooms")
    parts = [str(ev.get("location") or "").strip()]
    parts += [str(r).strip() for r in (rooms if isinstance(rooms, (list, tuple)) else [])]
    return ", ".join(dict.fromkeys(p for p in parts if p and p.lower() != "nan"))


def booking_words(ev: dict) -> str:
    """'<title>, <place>' (the title alone with no place)."""
    place = place_words(ev)
    return f"{ev['title']}, {place}" if place else str(ev["title"])


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def with_words(names: list[str], volunteers: int, shows: bool) -> str:
    """Who is on a booking with the person: "With Pat E. and Sam R.", volunteers counted ("With Pat E. and 2
    volunteers"), never named; only how many ("With 2 others") when the program's shift_partners setting is off.
    "" with nobody else."""
    n = len(names) + volunteers
    if not n:
        return ""
    if not shows:
        return f"With {ui.plural(n, 'other', 'others')}"
    parts = list(names) + ([ui.plural(volunteers, "volunteer")] if volunteers else [])
    return "With " + _and(parts)


def _partners(ctx: ui.Context, ev: dict, me: str) -> tuple[list[str], int]:
    """(the other staff on it, first name and initial, by name; how many volunteers are on it). Never a volunteer's
    name: volunteers are counted (listed on it, or a spot picked up in Roundup)."""
    vols = set(ctx.volunteer_ids)
    staff = [str(s) for s in (ev.get("staff") or [])]
    others = [s for s in dict.fromkeys(staff) if s != me and s not in vols and s in ctx._names]
    names = [people.short_name(ctx.staff_name(s)) for s in sorted(others, key=lambda s: ctx.staff_name(s))]
    found = {s for s in staff if s in vols} | set(planning.volunteers_added(ev))
    return names, len(found - {me})


# ---------------------------------------------------------------------------
# The card
# ---------------------------------------------------------------------------
def _meta(text: str) -> None:
    st.markdown(f"<div class='rb-todo-meta'>{home._words(text)}</div>", unsafe_allow_html=True)


def _booking(ctx: ui.Context, which: str, head: str, ev: dict, me: str) -> None:
    """One booking on the card: its head ("Now, until 11:45 AM:") as words, then its title and place, a tertiary
    button that opens Details; under them, who is on it with the person."""
    key = f"{NOW_KEY}{which}"
    words = booking_words(ev)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"rb_now_{which}"):
        st.markdown(f"<strong>{html.escape(ui.keep_together(head))}</strong>",
                    unsafe_allow_html=True, width="content")
        st.button(ui._md(ui.keep_together(words)), key=key, type="tertiary", width="content",
                  icon=":material/open_in_new:", on_click=ui.open_details,
                  args=([ev["event_id"]], PAGE, str(ev["title"])))
        ui.name_button(key, f"Details: {words}")
    names, vols = _partners(ctx, ev, me)
    line = with_words(names, vols, privacy.shows(ctx.plans, str(ev.get("department") or ""), "shift_partners"))
    if line:
        _meta(line)


def _now_card(ctx: ui.Context, day: date, found) -> bool:
    """top hook: on today only, while one of the person's bookings today isn't over, one card before To do with
    what they're on now and next. True when it drew the card."""
    if day != ui.today(ctx) or not ctx.view.staff_id:
        return False
    me = ctx.view.staff_id
    found_now = now_and_next(ctx.events, me, answer.now(ctx))
    if found_now["now"] is None and found_now["next"] is None:
        return False
    with st.container(key=NOW_BOX, border=True):
        st.html(f"<style>{NOW_CSS}</style>")
        if found_now["now"] is not None:
            ev = found_now["now"]
            _booking(ctx, "now", f"Now, until {_time(ev['end'])}:", ev, me)
        if found_now["free_until"] is not None:
            _meta(f"Free until {_time(found_now['free_until'])}")
        if found_now["next"] is not None:
            ev = found_now["next"]
            _booking(ctx, "next", f"Next, {_time(ev['start'])}:", ev, me)
        else:
            _meta("Nothing more today.")
    return True


# ---------------------------------------------------------------------------
# Who else is working, and the manager on duty
# ---------------------------------------------------------------------------
def department_of(ctx: ui.Context, staff_id: str) -> str:
    """The person's own department from their staff row ("" when blank or Unassigned)."""
    staff = ctx.snap.staff
    row = staff[staff["staff_id"] == staff_id] if not staff.empty else staff
    dept = str(row.iloc[0].get("department") or "").strip() if not row.empty else ""
    return "" if dept.lower() in UNASSIGNED else dept


def _off(ctx: ui.Context, day: date) -> set[str]:
    """Who is on time off this day (never shown, never why): a time-off entry that day, or time off approved in
    Roundup."""
    shown = rules.explode_staff(rules.active(ui.on_day(ctx.snap.events, day)))
    off = set(shown.loc[shown["event_type"] == "time off", "staff_id"].astype(str)) if not shown.empty else set()
    return off | {str(s) for s in planning.off_on(ctx.plans, day)}


def coworkers(ctx: ui.Context, day: date, dept: str, me: str) -> list[str]:
    """The other staff of `dept` working this day (assistant.working: never a volunteer), minus anyone on time off,
    first name and initial, by name."""
    staff = ctx.snap.staff.set_index("staff_id") if not ctx.snap.staff.empty else ctx.snap.staff
    vols, off = set(ctx.volunteer_ids), _off(ctx, day)
    ids = [s for s in assistant.working(ctx.snap.events, ctx.snap.staff, day)
           if s != me and s not in vols and s not in off and s in staff.index
           and str(staff.loc[s].get("department") or "").strip() == dept]
    ids = sorted(ids, key=lambda s: str(staff.loc[s].get("name") or s))
    return [people.short_name(str(staff.loc[s].get("name") or "")) for s in ids if str(staff.loc[s].get("name") or "")]


def managers_on_duty(events: pd.DataFrame, day: date) -> tuple[list[str], list[str]]:
    """(the center's managers on duty this day, the Equestrian session sheet's): from MOD entries, by name, each
    once. Pure."""
    found = rules.active(ui.on_day(events, day)) if events is not None and not events.empty else events
    if found is None or found.empty:
        return [], []
    mod = found[found["event_type"] == "MOD"]
    sheet = mod["source"].astype(str) == equestrian.SOURCE if "source" in mod.columns else False

    def names(rows):
        return list(dict.fromkeys(n for n in (str(t).replace("MOD:", "").strip() for t in rows["title"]) if n))
    return names(mod[~sheet]), names(mod[sheet])


def when_words(day: date, today: date) -> str:
    """'today', 'on Thursday' (within the week), or 'on Thu Dec 31'."""
    if day == today:
        return "today"
    return f"on {day:%A}" if abs((day - today).days) < 7 else f"on {day:%a %b} {day.day}"


def day_lines(ctx: ui.Context, day: date) -> list[str]:
    """The lines under the person's day: who else works in their department ("Working in Recreation today: Pat E.,
    Sam R." or, with the coworkers setting off, "3 others working in Recreation today"), then "Manager on duty:",
    and for an Equestrian staff member "Equestrian manager on duty:"."""
    me = ctx.view.staff_id
    dept = department_of(ctx, me)
    out = []
    when = when_words(day, ui.today(ctx))
    if dept:
        names = coworkers(ctx, day, dept, me)
        if names and privacy.shows(ctx.plans, dept, "coworkers"):
            out.append(f"Working in {dept} {when}: " + ", ".join(names))
        elif names:
            out.append(f"{ui.plural(len(names), 'other', 'others')} working in {dept} {when}")
    center, sheet = managers_on_duty(ctx.snap.events, day)
    if center:
        out.append("Manager on duty: " + ", ".join(center))
    if sheet and dept == equestrian.DEPARTMENT:
        out.append("Equestrian manager on duty: " + ", ".join(sheet))
    return out


def _after_day(ctx: ui.Context, day: date) -> None:
    """after_day hook: day_lines in one block (one element whatever it holds, so nothing under it moves)."""
    lines = day_lines(ctx, day)
    if not lines:
        st.empty()
        return
    st.markdown("<div class='rb-my-working'>" + "".join(f"<div style='margin:.2rem 0'>{home._words(x)}</div>"
                                                     for x in lines) + "</div>", unsafe_allow_html=True)


def render(ctx: ui.Context) -> None:
    """A staff member's Home: Now and next on a day they work, then To do (everything on it), their day, who else
    is working, Coming up. A Ski & Snowboard staff member gets "My day | Front desk" above it, and on Front desk the
    whole day's ski board (views/front_desk.py)."""
    desk = front_desk.offered(ctx)
    if desk and front_desk.chosen(ctx) == front_desk.FRONT_DESK:
        front_desk.render(ctx)
        return
    home._personal(ctx, top=front_desk.with_switch(_now_card) if desk else _now_card, after_day=_after_day,
                   details=False)
    ui.show_details(ctx, PAGE)  # each booking's words and Details open it here
