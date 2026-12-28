"""A staff member's Home (views/home.py routes them here), their working day: on a computer the day on the left
(Today, who else is working, Coming up) and the rest on the right (Now and next, Changed for you, This week, Could
you take one?, To do); on a phone one column in that order: Now and next, Changed for you, Today, This week, Could
you take one?, To do, then who's working and Coming up (render).

- Today (_today, on roundup/myday.py's day_rows): their shift ("On shift 8:30 AM–3:30 PM · …"), each booking (a card
  that opens Details, with Confirm and Can't make it under one still waiting for an answer: keys "my-<id>-…"; what
  an answer did shows under it), the free gaps between bookings inside their shift or usual hours ("Free 11:30
  AM–12:30 PM") and, on today, a navy "Now, 10:43 AM" line. With nothing booked: "You're off today. Next: …".
- This week (_this_week): a button a day, my_wk_0 (Monday) to my_wk_6, with its hours ("Tue 7.75 h", "Mon Off", "⚠︎"
  for a conflict they see), the week's total, and "Confirm all N shifts this week" for two or more waiting.
- Changed for you (_changed): what Roundup changed lately on their bookings in the next 7 days, a cancelled one too.
- Could you take one? (_could_take): the shifts offered to them (Pick it up, No thanks), then up to 3 open needs in
  their department in the next 7 days that they're free for all of, each with "I can take this" (callout.hand_up).
- To do (_to_do): at most 2 rows of what the page doesn't already show.
- Now and next (now_and_next, pure; _now_card): on today only, while a booking of theirs today isn't over: "Now,
  until 11:45 AM: <title>, <place>", "Free until 12:45 PM" between bookings, "Next, 12:45 PM: <title>, <place>",
  or "Nothing more today." after the one under way. Under each, who is on it with them ("With Pat E. and Sam R.";
  volunteers counted, never named), or only how many when the program's shift_partners setting is off
  (roundup/privacy.py). Each booking's words open Details; Confirm and Can't make it under Next while it waits.
- Under the day's rows (_after_day): "Working in Recreation today: Pat E., Sam R." (staff of their own department
  working that day, never a volunteer, never anyone on time off; counted when the program's coworkers setting is
  off), then the manager on duty. The Equestrian session sheet's manager on duty is a line of its own, labeled, and
  only an Equestrian staff member sees it. Never a colleague's hours, time off, availability or level.

Checking yourself in isn't built yet, and nothing sends (owner answers 2 and 5); "Can't make it" asks no reason (To
do's own buttons, views/answer.py). A Ski & Snowboard staff member's Home has My day and Front desk
(views/front_desk.py, the switch right under the toolbar): the whole day's ski board, where the front desk checks
people in.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import assistant, icons, myday, offers, people, planning, privacy, readiness, rules, skicover, todo, ui
from ..sources import equestrian
from . import answer, front_desk, home, my_schedule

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


def _booking(ctx: ui.Context, which: str, head: str, ev: dict, me: str, confirm: bool = False,
             off: bool = False) -> None:
    """One booking on the card: its head ("Now, until 11:45 AM:") as words, then its title and place, a tertiary
    button that opens Details; under them, who is on it with the person. With `confirm` (it still waits for an
    answer, on the Next line), Can't make it right under it (answer.buttons(confirm=False), keys "my-next-…": the
    day is confirmed once, with Confirm the day); what it did is a line in the card (NOW_LIST). With `off` (it falls
    in their own time off) no button, only TIME_OFF_LINE."""
    key = f"{NOW_KEY}{which}"
    words = booking_words({**ev, "title": named(ev)})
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
    if off:
        _meta(TIME_OFF_LINE)
    elif confirm:
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_now_{which}_answer"):
            answer.buttons(ctx, ev, me, f"my-{which}", spot=(NOW_LIST, which), confirm=False)


NOW_LIST = "now"  # the list an answer given on the card belongs to (answer.take_done)
DAY_KEY = "my-day-confirm"  # Confirm the day's button (on the card, or under Today's heading)
# A booking during the person's own time off, asked for or approved: no Confirm, no Can't make it, only this (My
# schedule's words; never a reason).
TIME_OFF_LINE = "On your time off: your program manager will find cover."


def _confirm_day(ctx: ui.Context, d: "Day", where: str) -> bool:
    """Confirm the day for the day's bookings still waiting (d.waiting), in one write (answer.confirm_day), with its
    done line in the list `where` (NOW_LIST on the card, TODAY_LIST under Today's heading). True when drawn."""
    ids = [i for i in d.waiting if i in ctx.by_id]
    if not ids:
        return False
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_my_dayconfirm_{where}"):
        return answer.confirm_day(ctx, ids, d.sid, DAY_KEY, day=d.day, spot=(where, "day"))


def card_shows(ctx: ui.Context, day: date) -> bool:
    """Whether the Now and next card is drawn for `day`: today only, while a booking of theirs today isn't over."""
    if day != ui.today(ctx) or not ctx.view.staff_id:
        return False
    found_now = now_and_next(ctx.events, ctx.view.staff_id, answer.now(ctx))
    return found_now["now"] is not None or found_now["next"] is not None


def _now_card(ctx: ui.Context, day: date, waiting: set[str] = frozenset(), d: "Day | None" = None) -> bool:
    """On today only, while one of the person's bookings today isn't over, one card with what they're on now and
    next; Can't make it under Next while it waits for an answer (its id in `waiting`), then Confirm the day for every
    booking today still waiting (d.waiting; owner question 2). True when it drew the card."""
    done = answer.take_done(NOW_LIST)
    if not card_shows(ctx, day):
        return False
    me = ctx.view.staff_id
    found_now = now_and_next(ctx.events, me, answer.now(ctx))
    off = d.off_ids if d is not None else set()
    with st.container(key=NOW_BOX, border=True):
        st.html(f"<style>{NOW_CSS}</style>")
        if found_now["now"] is not None:
            ev = found_now["now"]
            _booking(ctx, "now", f"Now, until {_time(ev['end'])}:", ev, me)
        if found_now["free_until"] is not None:
            _meta(f"Free until {_time(found_now['free_until'])}")
        if found_now["next"] is not None:
            ev = found_now["next"]
            _booking(ctx, "next", f"Next, {_time(ev['start'])}:", ev, me, confirm=str(ev["event_id"]) in waiting,
                     off=str(ev["event_id"]) in off)
        else:
            _meta("Nothing more today.")
        if d is not None:
            _confirm_day(ctx, d, NOW_LIST)
        if done is not None:
            st.markdown(answer.done_html(done.ok, done.words), unsafe_allow_html=True)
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


# ---------------------------------------------------------------------------
# The page's own parts (owner's Home benchmark, Wave 13): the day in rows with its free gaps, the week's hours,
# what changed for them, shifts they could take, and what's still to do
# ---------------------------------------------------------------------------
TAKE = "take"            # the list an answer given under Could you take one? belongs to (answer.take_done)
TAKE_BOX = "rb_my_take"
TAKE_SHOWN = 3           # open needs listed under Could you take one?
TAKE_DAYS = 7            # ... from today to this many days on
TAKE_TRIES = 12          # bookings looked at for them at most (each asks who could take it)
TODO_ROWS = 2            # To do's rows here before "Show all": the rest of the page shows the others
WEEK_LIST = "week"       # the list This week's Confirm all belongs to
WEEK_KEY = "my_wk_"      # This week's day buttons: my_wk_0 (Monday) to my_wk_6 (Sunday)
WEEK_ALL = "my-week-all"
CHANGED_BOX = "rb_my_changed"
COLS_BOX = "rb_my_cols"   # the two columns on a computer
SIDE_BOX = "rb_my_side"   # the right one
TODAY_BOX = "rb_hold_my_today"
DAY_CSS = (
    # The now line: navy (the heading color, never orange), a rule across the column after the words.
    ".rb-myday-now { display:flex; align-items:center; gap:.5rem; color:var(--rb-heading); font-weight:700;"
    " font-size:.9rem; margin:.15rem 0; }"
    ".rb-myday-now::after { content:''; flex:1 1 auto; border-top:2px solid var(--rb-heading); }"
    ".rb-myday-free { display:flex; align-items:center; gap:.4rem; color:var(--rb-muted); font-size:.9rem;"
    " padding:.2rem .6rem; border-left:3px dotted var(--rb-border); margin:.1rem 0; }"
    ".rb-myday-week { margin:.25rem 0 0 0; }"
    # Two columns only where they fit: a narrower page (a tablet, large text beside the menu) puts the right one
    # above the left. In the right column (narrower than a To do row likes), a row's buttons go under its words.
    f".st-key-{COLS_BOX} {{ container: rb-my-cols / inline-size; }}"
    ".st-key-rb_my_side { container: rb-my-side / inline-size; }"
    "@container rb-my-cols (max-width: 760px) {"
    f' .st-key-{COLS_BOX} [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]) {{ flex-wrap:wrap; }}'
    f' .st-key-{COLS_BOX} [data-testid="stColumn"] {{ flex:1 1 100% !important; width:100% !important;'
    " min-width:100% !important; }"
    # Stacked, Now and next (the right column's top) comes first, as on a phone.
    f' .st-key-{COLS_BOX} [data-testid="stColumn"]:has(.st-key-{SIDE_BOX}) {{ order:-1; }} }}'
    "@container rb-my-side (max-width: 560px) {"
    ' .st-key-rb_my_side [class*="st-key-rb_todo_u"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"])'
    " { flex-wrap:wrap; }"
    ' .st-key-rb_my_side [class*="st-key-rb_todo_u"] [data-testid="stColumn"] { flex:1 1 100% !important;'
    " width:100% !important; min-width:100% !important; }"
    ' .st-key-rb_my_side [class*="st-key-rb_todo_act_"] { justify-content:flex-start !important; } }'
    # A row's words as a button read from the left and wrap between words, as the text around them.
    f'[class*="st-key-rb_my_take_"] [class*="st-key-{NOW_KEY}"] button, .st-key-{CHANGED_BOX} button'
    " { justify-content:flex-start !important; text-align:left; height:auto; max-width:100%; }"
    f'[class*="st-key-rb_my_take_"] [class*="st-key-{NOW_KEY}"] button p, .st-key-{CHANGED_BOX} button p'
    " { white-space:normal; text-align:left; margin:0; }"
)


def named(ev) -> str:
    """A booking's title in words: the program's name for its code where Roundup knows it (readiness.named_title:
    "Archery · Morning Group"), else the title as it is; the ski sheet's supervisor halves said, as My schedule says
    them ("Supervisor, morning and afternoon", my_schedule.supervisor_words)."""
    return my_schedule.supervisor_words(readiness.named_title(ev))


def _week_css(shown: int) -> str:
    """The day shown in navy (the heading color) and bold, never orange."""
    return (f".st-key-{WEEK_KEY}{shown} button p {{ color:var(--rb-heading); font-weight:700; }}"
            f".st-key-{WEEK_KEY}{shown} button {{ text-decoration:underline; text-underline-offset:.25em; }}")


class Day:
    """What the page shows for the person on `day`, worked out once: their rows that day (those they gave up too),
    what's coming in the next 7 days, what still shows Confirm, and To do."""

    def __init__(self, ctx: ui.Context, day: date):
        self.day, self.today, self.sid = day, ui.today(ctx), ctx.view.staff_id
        self.now = answer.now(ctx)
        sid = self.sid
        mine = rules.active(ui.on_day(ctx.events, day))
        self.mine = mine[planning.on_mask(mine, sid)]
        soon = rules.active(ui.in_range(ctx.events, day + timedelta(days=1), day + timedelta(days=7)))
        self.soon = soon[planning.on_mask(soon, sid)].sort_values("start")
        gone = home.given_up(ctx, sid, day, day + timedelta(days=7))
        self.gone_day = gone[gone["start"].dt.date <= day] if not gone.empty else gone
        self.gone_soon = gone[gone["start"].dt.date > day] if not gone.empty else gone
        self.gone = gone
        self.listed = home._with_given_up(self.mine, self.gone_day)
        self.later = home._with_given_up(self.soon, self.gone_soon)
        self.waiting = set(my_schedule.unanswered(ctx, self.mine, sid, day, day, self.now))
        self.found = todo.items(ctx, dismissed=ui.dismissed())
        # Their own time off kept in Roundup, asked for or approved (as My schedule reads it): a booking in it asks
        # nothing (no Confirm, no Can't make it) and says TIME_OFF_LINE, on Today, the card and Coming up.
        spans = my_schedule.time_off_spans(ctx, sid, day, day + timedelta(days=7)) if sid else {}
        both = pd.concat([self.listed, self.later], ignore_index=True) if not (self.listed.empty and
                                                                              self.later.empty) else self.listed
        self.off_ids = {str(e["event_id"]) for e in both.to_dict("records")
                        if e.get("event_type") in planning.CONFIRM_TYPES and e.get("status") != "cancelled"
                        and pd.Timestamp(e["end"]) > pd.Timestamp(self.now) and my_schedule.away_from(e, spans, sid)}
        self.card = card_shows(ctx, day)

    @property
    def booked(self) -> bool:
        return not (self.mine.empty and self.soon.empty and self.gone.empty)


def day_rows(ctx: ui.Context, d: Day) -> list[dict]:
    """myday.day_rows for the person's day: their shifts the frame, everything else a booking (one they gave up is a
    booking, muted), their usual hours the window when they have no shift, a now row on today."""
    rows = d.listed
    gone = set(d.gone_day["event_id"]) if not d.gone_day.empty else set()
    if rows.empty:
        return []
    shift = (rows["event_type"].isin(myday.SHIFT_TYPES) & ~rows["all_day"].astype(bool)
             & ~rows["event_id"].isin(gone))
    usual = planning.hours_on(ctx.plans, d.sid, d.day) or []
    now = d.now if d.day == d.today else None
    return myday.day_rows(rows[~shift], rows[shift], usual, d.day, now=now, gone=gone)


def _shift_row(ctx: ui.Context, r: dict, day: date, k: str, done) -> None:
    """A shift: "On shift 8:30 AM–3:30 PM · <title>" as a card that opens Details, the same look as the day's
    other bookings; what Confirm or Can't make it did under it."""
    e = r["event"]
    words = f"On shift {rules.fmt_range(pd.Timestamp(e['start']), pd.Timestamp(e['end']))}"
    status = "" if e["status"] in ("confirmed", "cancelled") else ui.status_text(e["status"])
    label = home.row_label(f"**{ui._md(words)}**", status, ui._md(named(e)))
    flag = ui.status_flag(ctx.status(e), e["event_id"] in ctx.conflict_ids)
    cal = e.get("cal") or "other"
    st.button(label, key=f"evb-{cal}-{ui.card_flag(e['status'])}-{flag}-{k}", on_click=ui.open_details,
              args=([e["event_id"]], PAGE, e["title"]), width="stretch")
    if done is not None and done.row == f"my-{e['event_id']}":
        st.markdown(answer.done_html(done.ok, done.words), unsafe_allow_html=True)


TODAY_LIST = "myday"  # the list Confirm the day's answer belongs to when it sits under Today's heading


def _today(ctx: ui.Context, d: Day, done) -> None:
    """Today (or the weekday): the rows in order, each booking a card that opens Details with Confirm and Can't make
    it under one still waiting for an answer; free gaps; the now line. On today with nothing to work on (nothing
    booked, or only time off): "You're off today. Next: …"; any time off stays listed under it."""
    said = answer.take_done(TODAY_LIST)
    with st.container(key=TODAY_BOX):
        ui.section("Today" if d.day == d.today else f"{d.day:%A}")
        # The one place to confirm the day when there's no Now and next card (another day, or nothing left today).
        if not d.card:
            _confirm_day(ctx, d, TODAY_LIST)
        if said is not None:
            st.markdown(answer.done_html(said.ok, said.words), unsafe_allow_html=True)
        rows = day_rows(ctx, d)
        working = [r for r in rows if r["kind"] in ("shift", "booking") and r["event"].get("event_type") != "time off"]
        if not working:
            rows = [r for r in rows if r["kind"] in ("shift", "booking")]  # time off only: no now line, no gaps
            nxt = todo.next_event(ctx) if d.day == d.today else None
            words = ("You're off today. " + myday.next_words(nxt, d.today, named(nxt)) if nxt is not None
                     else "You're off today." if d.day == d.today
                     else "" if rows else "Nothing on your schedule this day.")
            if words:
                st.markdown(f"<div class='rb-empty-state'>{icons.icon('date')}<span>{home._words(words)}</span></div>",
                            unsafe_allow_html=True)
        gone = set(d.gone_day["event_id"]) if not d.gone_day.empty else set()
        for n, r in enumerate(rows):
            if r["kind"] == "now":
                st.markdown(f"<div class='rb-myday-now'>{home._words(r['words'])}</div>", unsafe_allow_html=True)
                continue
            if r["kind"] == "free":
                st.markdown(f"<div class='rb-myday-free'>{icons.icon('time')}{home._words(r['words'])}</div>",
                            unsafe_allow_html=True)
                continue
            e = r["event"]
            eid = str(e["event_id"])
            k = ui.wkey("myday", d.day, eid)
            with st.container(key=f"rb_myday_{k}"):
                if r["kind"] == "shift":
                    _shift_row(ctx, r, d.day, k, done)
                else:
                    home._my_items(ctx, pd.DataFrame([e]), d.day, gone=gone, done=done)
                if eid in d.off_ids:
                    _meta(TIME_OFF_LINE)
                elif eid in d.waiting:
                    # Can't make it only: the day is confirmed once (on the card, or under the heading).
                    with st.container(horizontal=True, gap="small", vertical_alignment="center",
                                      key=f"rb_myday_answer_{k}"):
                        answer.buttons(ctx, e, d.sid, f"my-{eid}", spot=(home.MINE, f"my-{eid}"), confirm=False)


def _week_waiting(ctx: ui.Context, d: Day, monday: date) -> list[str]:
    """This week's bookings of theirs that still show Confirm (my_schedule.unanswered), soonest first."""
    week = rules.active(ui.in_range(ctx.events, monday, monday + timedelta(days=6)))
    week = week[planning.on_mask(week, d.sid) & (week["start"].dt.date >= monday)].sort_values(["start", "title"])
    return my_schedule.unanswered(ctx, week, d.sid, monday, monday + timedelta(days=6), d.now)


def _this_week(ctx: ui.Context, d: Day) -> list[str]:
    """This week: a button a day, Monday to Sunday ("Mon Off", "Tue 7¾ h", "Wed 7¾ h ⚠︎"), the day shown in navy,
    then the week's hours in words ("This week · 35¾ hours"), and Confirm all for two or more still waiting on the
    week's other days (the day shown has Confirm the day). The ids Confirm all covers."""
    rows = myday.week_days(ctx.snap.events, d.sid, d.day, ctx.conflict_ids)
    done = answer.take_done(WEEK_LIST)
    ui.section("This week")
    shown = next((i for i, r in enumerate(rows) if r["day"] == d.day), -1)
    st.html(f"<style>{_week_css(shown)}</style>")
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="rb_my_week"):
        for i, r in enumerate(rows):
            short, spoken = myday.week_label(r)
            key = f"{WEEK_KEY}{i}"
            st.button(ui._md(short.replace(" ", ui.NBSP)), key=key, type="tertiary", width="content",
                      on_click=ui.set_day, args=(r["day"],))
            ui.name_button(key, spoken + (" (the day shown)" if r["day"] == d.day else ""))
    total = myday.week_total(rows)
    st.markdown(f"<p class='rb-myday-week rb-muted'>{home._words('This week · ' + myday.hours_spoken(total))}</p>",
                unsafe_allow_html=True)
    ids = [i for i in _week_waiting(ctx, d, rows[0]["day"]) if i in ctx.by_id and i not in d.waiting
           and pd.Timestamp(ctx.by_id[i]["start"]).date() != d.day]
    with st.container(key="rb_my_week_all"):
        if len(ids) >= 2 and ctx.store is not None:
            items = [(i, answer.words(ctx.by_id[i])) for i in ids]
            label = f"{answer.confirm_all_label(len(items))} this week"
            ui.action_button("confirm", label, WEEK_ALL, f"{label}: every shift of yours this week not confirmed yet",
                             on_click=answer._save,
                             args=(ctx.store, ctx.view.role, ctx.view.staff_id, d.sid, items, "confirmed",
                                   answer._who(ctx, d.sid), d.sid in ctx.volunteer_ids, "", ctx.snap.mode,
                                   (WEEK_LIST, "all")))
        else:
            ids = []
        if done is not None:
            st.markdown(answer.done_html(done.ok, done.words), unsafe_allow_html=True)
    return ids


def changes(ctx: ui.Context, d: Day) -> list[dict]:
    """What changed lately on the person's bookings from today to 7 days on (a cancelled one too), soonest first."""
    first = d.today
    evs = ui.in_range(ctx.events, first, first + timedelta(days=7))
    evs = evs[planning.on_mask(evs, d.sid)] if not evs.empty else evs
    return myday.changes_for(evs, lambda e: ui.change_lines(ctx, e), first, first + timedelta(days=7), now=d.now,
                             title_of=named)


def _changed(ctx: ui.Context, d: Day) -> bool:
    """Changed for you, only when there is something: one line each, opening Details. True when drawn."""
    found = changes(ctx, d)
    if not found:
        return False
    with st.container(key=CHANGED_BOX):
        ui.section("Changed for you")
        for c in found:
            key = f"my-changed-{ui.wkey(c['event_id'], c['words'])}"
            st.button(ui._md(ui.keep_together(c["words"])), key=key, type="tertiary", width="content",
                      icon=":material/open_in_new:", on_click=ui.open_details,
                      args=([c["event_id"]], PAGE, c["title"]))
            ui.name_button(key, f"Details: {c['words']}")
    return True


def take_ones(ctx: ui.Context, d: Day, skip=frozenset()) -> list[tuple[dict, str]]:
    """Up to TAKE_SHOWN open needs (an instructor or someone on it) in the person's department, from now to
    TAKE_DAYS days on, that they're free for all of (offers.who_could_take: never one they said they can't make, one
    they're on, a draft, or one in `skip`, the shifts offered to them already): [(event, kind)], soonest first."""
    dept = department_of(ctx, d.sid)
    if not dept or not d.sid:
        return []
    now = pd.Timestamp(d.now)
    evs = rules.active(ctx.fold_ski(ui.in_range(ctx.snap.events, d.today, d.today + timedelta(days=TAKE_DAYS))))
    if evs.empty:
        return []
    evs = evs[(evs["department"] == dept) & (evs["start"] > now)].sort_values(["start", "title"])
    found: list[tuple[dict, str]] = []
    tries = 0
    ski = None
    for ev in evs.to_dict("records"):
        if str(ev["event_id"]) in skip or offers.is_draft(ev) or planning.is_draft(ev) or planning.on_it(ev, d.sid):
            continue
        kind = next((k for k, _, _ in ctx.needs_of(ev) if k in home.STAFFING), "")
        if not kind or d.sid in offers.decliners(ev, ctx.plans):
            continue
        tries += 1
        if tries > TAKE_TRIES:
            break
        if ski is None:
            ski = skicover.inputs(ctx.snap) or False
        free = offers.who_could_take(ctx.snap.events, ctx.snap.staff, ev, kind, ctx.plans, ski=ski or None)
        if not free.empty and d.sid in set(free["staff_id"].astype(str)):
            found.append((ev, kind))
            if len(found) >= TAKE_SHOWN:
                break
    return found


TAKE_CACHE = "_rb_my_take"


def _take_ones_kept(ctx: ui.Context, d: Day, skip) -> list[tuple[dict, str]]:
    """take_ones, kept for this browser until the plans or the snapshot change, the shifts offered to them change,
    or the next quarter hour (asking who could take each booking takes a moment, and Home reruns on every click)."""
    if not ctx.plans_key:
        return take_ones(ctx, d, skip)
    now = pd.Timestamp(d.now)
    key = (ctx.plans_key, str(getattr(ctx.snap, "refreshed_at", "")), str(d.sid), d.today.isoformat(),
           now.floor("15min").isoformat(), tuple(sorted(skip)))
    kept = st.session_state.get(TAKE_CACHE)
    if kept and kept[0] == key:
        return [(e, k) for e, k in kept[1] if pd.Timestamp(e["start"]) > now]  # one that started since: gone
    found = take_ones(ctx, d, skip)
    st.session_state[TAKE_CACHE] = (key, found)
    return found


def take_words(ev: dict, kind: str) -> tuple[str, str]:
    """('Thu Dec 24 · 2:15 PM · Indoor Climbing · Afternoon Group', 'Needs an instructor. You're free then.')."""
    start = pd.Timestamp(ev["start"])
    head = f"{start:%a %b} {start.day} · {rules.fmt_time(start)} · {named(ev)}"
    need = offers.NEED_WORDS.get(kind, "needs someone")
    return head, f"{need[:1].upper()}{need[1:]}. You're free then."


def _could_take(ctx: ui.Context, d: Day, offered: list[todo.Todo]) -> bool:
    """Could you take one?, only when there is something: the shifts offered to them (To do's own rows, Pick it up
    and No thanks; what an answer did in its row's place), then open needs they're free for, each opening Details
    with "I can take this". True when drawn."""
    done = answer.take_done(TAKE)
    kept = home._answers(TAKE, done)
    skip = {str(t.event_ids[0]) for t in offered if t.event_ids}
    needs = _take_ones_kept(ctx, d, skip)
    if not offered and not kept and not needs:
        st.session_state.pop(f"_rb_places_{TAKE}", None)
        return False
    with st.container(key=TAKE_BOX):
        ui.section("Could you take one?")
        keyed = {ui.wkey(TAKE, t.key): t for t in offered}
        for p in home._places(TAKE, list(keyed), kept):
            if p in keyed:
                k_ = kept.get(p)
                home._todo_row(ctx, keyed[p], p, answer.done_html(k_.ok, k_.words) if k_ else "", where=TAKE)
            elif p.startswith(home.DONE_AT):
                home._todo_done(ctx, kept[p.removeprefix(home.DONE_AT)], p.removeprefix(home.DONE_AT))
            else:
                st.empty()
        for ev, kind in needs:
            k = ui.wkey("take", ev["event_id"], kind)
            head, line = take_words(ev, kind)
            with st.container(key=f"rb_my_take_{k}", border=True):
                key = f"{NOW_KEY}take-{k}"
                st.button(ui._md(ui.keep_together(head)), key=key, type="tertiary", width="content",
                          icon=":material/open_in_new:", on_click=ui.open_details,
                          args=([ev["event_id"]], PAGE, str(ev["title"])))
                ui.name_button(key, f"Details: {head}")
                _meta(line)
                from . import callout  # it draws with Home's parts too
                callout.hand_up(ctx, ev, kind, f"my-take-{k}")
    return True


def todo_rest(found: list, shown: set[str], week_ids) -> list:
    """To do's rows that the page doesn't already show (pure; F1, nothing twice): no "confirm" row whose booking (or,
    for a row for a whole day, any of its bookings) shows Confirm the day or Confirm all on the page (`shown`, the
    day's waiting ids; `week_ids`, This week's), no "confirm_all" row when the page's buttons cover any of its ids,
    and no shift offered (Could you take one? lists them)."""
    on_page = {str(i) for i in shown} | {str(i) for i in week_ids}

    def here(t) -> bool:
        if t.action == "offer":
            return True
        if t.action in ("confirm", "confirm_all") and t.event_ids:
            return bool(on_page & {str(i) for i in t.event_ids})
        return False
    return [t for t in found if not here(t)]


def _to_do(ctx: ui.Context, d: Day, shown: set[str], week_ids: list[str], drew: bool) -> None:
    """To do, at most TODO_ROWS rows of what the page doesn't already show (todo_rest). With nothing left it isn't
    drawn, unless an answer given on it is still to show, or nothing else was drawn."""
    rest = todo_rest(d.found, shown, week_ids)
    if rest or home._todo_answer_waiting() or not drew:
        home._todo_panel(ctx, rest, next_up=False, rows=TODO_ROWS)
    else:
        st.empty()


def _coming_up(ctx: ui.Context, d: Day, done) -> None:
    """Coming up: the next 7 days, each dated, the ones they gave up muted; "N more on My schedule."."""
    ui.section("Coming up")
    if d.later.empty:
        st.caption("Nothing on your schedule in the next 7 days.")
        return
    gone = set(d.gone_soon["event_id"]) if not d.gone_soon.empty else set()
    home._my_items(ctx, d.later.head(home.SOON_SHOWN), d.day, dated=True, gone=gone, done=done,
                   off=d.off_ids, off_line=TIME_OFF_LINE)
    if len(d.later) > home.SOON_SHOWN:
        st.caption(f"{len(d.later) - home.SOON_SHOWN} more on My schedule.")


def render(ctx: ui.Context) -> None:
    """A staff member's Home, their working day. On a phone, top to bottom: Now and next (Confirm under Next),
    Changed for you, Today (the shift, bookings with Confirm, free gaps, the now line), This week, Could you take
    one?, To do, who else is working and the manager on duty, Coming up. On a computer two columns: the day on the
    left (Today, who's working, Coming up), the rest on the right. A Ski & Snowboard staff member gets "My day |
    Front desk" right under the toolbar, and on Front desk the whole day's ski board (views/front_desk.py)."""
    desk = front_desk.offered(ctx)
    if desk and front_desk.chosen(ctx) == front_desk.FRONT_DESK:
        front_desk.render(ctx)
        return
    day = ui.current_day(ctx)
    home._toolbar(ctx, day, title="My day")
    if not ctx.view.staff_id:
        st.info(home.UNMATCHED, icon=":material/link_off:")
        return
    if desk:
        front_desk.switch(ctx)  # in the same place as on Front desk: right under the toolbar
    st.html(f"<style>{DAY_CSS}</style>")
    d = Day(ctx, day)
    done = answer.take_done(home.MINE)  # what an answer under one of their rows did: shown under that row
    offered = [t for t in d.found if t.action == "offer"]
    if not d.booked and not d.found and not home._todo_answer_waiting():
        # Nothing to do and nothing booked: one empty state with the next step, then any shift they could take.
        home._todo_panel(ctx, [], empty_day=day)
        _could_take(ctx, d, offered)
    else:
        shown = set(d.waiting)  # each has Confirm under it on Today (and under Next on the card)

        def right() -> None:
            drew = _now_card(ctx, day, d.waiting, d)
            drew = _changed(ctx, d) or drew
            week_ids = _this_week(ctx, d)
            drew = _could_take(ctx, d, offered) or drew or d.booked
            _to_do(ctx, d, shown, week_ids, drew)

        def left() -> None:
            _today(ctx, d, done)
            _after_day(ctx, day)
            _coming_up(ctx, d, done)

        if ui.is_phone():
            # The phone's order: Now and next, Changed for you, Today, This week, Could you take one?, To do, then
            # who's working and Coming up.
            drew = _now_card(ctx, day, d.waiting, d)
            drew = _changed(ctx, d) or drew
            _today(ctx, d, done)
            week_ids = _this_week(ctx, d)
            drew = _could_take(ctx, d, offered) or drew or d.booked
            _to_do(ctx, d, shown, week_ids, drew)
            _after_day(ctx, day)
            _coming_up(ctx, d, done)
        else:
            with st.container(key=COLS_BOX):
                day_col, side_col = st.columns([1.3, 1], gap="large")
                with day_col:
                    left()
                with side_col, st.container(key=SIDE_BOX):
                    right()
    if ui.PAGES.get("my") is not None:
        st.page_link(ui.PAGES["my"], label="My schedule", icon=":material/arrow_forward:")
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)
    ui.show_details(ctx, PAGE)  # each booking's words and Details open it here

