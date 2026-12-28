"""A volunteer's Home (views/home.py routes them here): their next shift first (today's while one isn't over), with
Confirm on it, then the spots the volunteer team asks them to pick up, then To do and their shifts for the next two
weeks.

- Spots that need you (_spots): the open offers made to this volunteer (todo._offers' rows, keys "offer-…"), which
  only the volunteer team makes (w12 sign-off: a program manager's or Leadership's offer of volunteer spots waits
  for the team). Each is To do's own row (Pick it up, No thanks) with "! Urgent · The volunteer team asks for help
  with this one." under it; "Taken: …" and "Filled: …" follow, muted. An answer shows in its row's place, as To
  do's do, and To do doesn't list them again. Nothing here lists or counts a spot the team hasn't offered. A quiet
  line says "The volunteer team offers spots here when they need you." (alone with no offers, under them otherwise).
- Your next shift (_card): when it is, what it is and where, "Who's leading it: …" (staff, first name and initial),
  "You're one of 3 volunteers" (counted, never named), whether it's confirmed; Confirm and Can't make it on the card
  while it waits for an answer, Add to my calendar (that one shift as a calendar file: no notes, nobody's name) and
  Details. It comes first, before the spots, except on the run an answer is given under the spots: that list stays
  where it was clicked (_answered_here).
- Then To do (without the spots or a Confirm the page already has), Your shifts (the next two weeks, dated, with
  Confirm all for two or more; never another volunteer's name from a booking's notes, own_eyes), and whom to ask
  on the day.

No check-in, nothing sends, and "Can't make it" asks no reason.
"""
from __future__ import annotations

import copy
import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import icons, people, planning, readiness, rules, todo, ui
from . import answer, home, my_schedule
from .my_day import _and, place_words

PAGE = home.PAGE
SPOTS = "spots"           # the list a spot's answer belongs to (answer.take_done)
SPOTS_BOX = "home_spots_list"
NEXT_BOX = "rb_hold_next"
CARD_FIRST = "_rb_vol_card_first"  # whether the last run drew the card before the spots (an answer run keeps it)
NEXT_KEY = "home-next-see"
URGENT = f"{readiness.ICONS[readiness.NEEDS]} Urgent"
ASKS = "The volunteer team asks for help with this one."
# Under Spots that need you, or in its place with none waiting: other short spots are the volunteer team's to offer
# (w12 sign-off), never listed or counted here.
TEAM_OFFERS = "The volunteer team offers spots here when they need you."
NO_SPOTS_BOX = "home_spots_none"  # where TEAM_OFFERS stands alone, with no spots offered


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
        with st.container(key=NO_SPOTS_BOX):  # the team's line alone: no list of spots, so not SPOTS_BOX
            team_line()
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
        team_line()
    return True


def team_line() -> None:
    """One quiet line: spots are the volunteer team's to offer, and show here when they ask (TEAM_OFFERS)."""
    st.markdown(f"<p class='rb-muted rb-team-offers'>{icons.icon('volunteer')}{html.escape(TEAM_OFFERS)}</p>",
                unsafe_allow_html=True)


class _NamesOff(ui.Context):
    """A volunteer's own eyes (own_eyes): their bookings name no other volunteer, even with volunteer names on."""

    @property
    def volunteer_names_ok(self) -> bool:
        return False


def own_eyes(ctx: ui.Context) -> ui.Context:
    """The session as a volunteer sees their own shifts: the same, but other volunteers are counted, never named
    (owner question 7, Wave 22: not even a first name from a booking's notes, with volunteer names on)."""
    seen = copy.copy(ctx)
    seen.__class__ = _NamesOff
    return seen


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


def lead_words(names: list[str]) -> str:
    """"Who's leading it: Pat E. and Sky L." ('' with nobody listed)."""
    return f"Who's leading it: {_and(names)}" if names else ""


def one_of_words(others: int) -> str:
    """"You're one of 3 volunteers" (themselves and the others, counted, never named); "You're the only volunteer"."""
    return f"You're one of {others + 1} volunteers" if others else "You're the only volunteer"


def crew_words(names: list[str], others: int) -> str:
    """The card's two lines about who else is on it, as one: "Who's leading it: Pat E. · You're one of 3
    volunteers"."""
    return " \u00b7 ".join(x for x in (lead_words(names), one_of_words(others)) if x)


def next_html(ctx: ui.Context, ev: dict, me: str, lead: str = "Your next shift") -> str:
    """The card's words. HTML. `lead` names it ("Your next shift", or "Your shift now" while it's under way)."""
    head = f"{lead}{ui.NBSP}· {when_words(ev['start'], ui.today(ctx), bool(ev.get('all_day')))}"
    where = f"{ui.NBSP}· ".join(home._words(x) for x in (program_of(ev), place_words(ev)) if x)
    names, others = crew(ctx, ev, me)
    lead_line, ones = lead_words(names), one_of_words(others)
    state = planning.answer_for(ctx.plans, str(ev["event_id"]), me)
    said = (answer.state_chip("confirmed") if state == "confirmed"
            else f"<span class='rb-todo-meta'>{html.escape(readiness.ICONS[readiness.UNKNOWN])} Not confirmed yet</span>")
    return (f"<div class='rb-todo'>{icons.icon('date')}<div class='rb-todo-text'>"
            f"<div class='rb-todo-meta'><strong>{home._words(head)}</strong></div>"
            f"<div class='rb-todo-title'>{home._words(named(ev))}</div>"
            + (f"<div>{where}</div>" if where else "")
            + (f"<div class='rb-todo-meta'>{home._words(lead_line)}</div>" if lead_line else "")
            + f"<div class='rb-todo-meta'>{home._words(ones)}</div>"
            + f"<div style='margin-top:.3rem'>{said}</div></div></div>")


def named(ev) -> str:
    """The booking's title in words (readiness.named_title: "Archery · Morning Group")."""
    return str(readiness.named_title(ev))


CARD_LIST = "vol"          # the list an answer given on the card belongs to (answer.take_done)
ALL_LIST = "volall"        # ... and Your shifts' Confirm all
ICS_KEY = "vol-ics"
ICS_FILE = "roundup-shift.ics"
SHIFTS_DAYS = 14           # Your shifts lists this many days from the day shown
SHIFTS_BOX = "rb_vol_shifts"
ASK_TEAM = "Questions on the day? Ask the volunteer team."
SKIP_TYPES = ("time off", "banner", "closure")


def shift_ics(ev: dict) -> bytes:
    """That one shift as a calendar file (ics.to_ics): its time, title, place, program and type, never its notes,
    a link or anyone on it (no other volunteer's name)."""
    from .. import ics
    from .. import config as C
    row = dict(ev)
    row.update(notes="", web_link="", staff=[], tags=[])
    for k in ("vehicles", "equipment", "rooms"):
        row[k] = list(row.get(k)) if isinstance(row.get(k), (list, tuple)) else []
    row["location"] = "" if pd.isna(row.get("location")) else str(row.get("location") or "")
    row["department"] = "" if pd.isna(row.get("department")) else str(row.get("department") or "")
    return ics.to_ics(pd.DataFrame([row]), cal_name=C.APP_NAME).encode("utf-8")


def shown_here(t: todo.Todo, card, waiting) -> bool:
    """Is a To do row already on the volunteer's Home? The next shift card's own Confirm, or any Confirm (one booking
    or a day's) that Your shifts' "Confirm all" covers when two or more wait (`waiting`: their ids). So To do never
    points at a far shift that Confirm all already answers (cp3a #3: "First: confirm Team Flyers, Sat, Jan 9" with
    four sooner shifts waiting), and its "You have N things to do" counts only what is left."""
    covered = {str(i) for i in waiting} if len(waiting) >= 2 else set()
    eids = [str(i) for i in (t.event_ids or [])]
    if t.action == "confirm" and eids:
        return (card is not None and eids[0] == str(card["event_id"])) or eids[0] in covered
    return t.action == "confirm_all" and bool(eids) and set(eids) <= covered


def todays_shift(ctx: ui.Context, day: date) -> dict | None:
    """On today, the person's first shift today that isn't over (one under way too), or None."""
    if day != ui.today(ctx) or not ctx.view.staff_id:
        return None
    now = pd.Timestamp(answer.now(ctx))
    mine = rules.active(ui.on_day(ctx.events, day))
    mine = mine[planning.on_mask(mine, ctx.view.staff_id) & ~mine["event_type"].isin(SKIP_TYPES)
                & (mine["end"] > now)].sort_values(["start", "title"])
    return None if mine.empty else mine.iloc[0].to_dict()


def _card(ctx: ui.Context, ev: dict, lead: str = "Your next shift") -> bool:
    """The shift's card: when, the program, the title, where, who leads it, other volunteers counted, whether it's
    confirmed; then Confirm and Can't make it while it waits for an answer, Add to my calendar and Details. What an
    answer did is a line in the card."""
    me = ctx.view.staff_id
    done = answer.take_done(CARD_LIST)
    d = pd.Timestamp(ev["start"]).date()
    waiting = my_schedule.unanswered(ctx, pd.DataFrame([ev]), me, d, d, answer.now(ctx))
    with st.container(key=NEXT_BOX, border=True):
        st.markdown(next_html(ctx, ev, me, lead), unsafe_allow_html=True)
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key="rb_next_actions"):
            if waiting:
                answer.buttons(ctx, ev, me, "vol-next", spot=(CARD_LIST, "next"))
            st.download_button("Add to my calendar", shift_ics(ev), file_name=ICS_FILE, mime="text/calendar",
                               key=ICS_KEY, on_click="ignore", icon=":material/event:",
                               help="A calendar file of this shift for Outlook, Google Calendar or a phone.")
            ui.name_button(ICS_KEY, f"Add to my calendar: {ev['title']}")
            st.button("Details", key=NEXT_KEY, type="tertiary", icon=":material/open_in_new:",
                      on_click=ui.open_details, args=([ev["event_id"]], PAGE, str(ev["title"])))
            ui.name_button(NEXT_KEY, f"Details: {ev['title']}")
        if done is not None:
            st.markdown(answer.done_html(done.ok, done.words), unsafe_allow_html=True)
    return True


def _lead(ctx: ui.Context, ev: dict) -> str:
    """What the card is called: "Your shift now" once it has started, else "Your next shift"."""
    return "Your shift now" if pd.Timestamp(ev["start"]) <= pd.Timestamp(answer.now(ctx)) else "Your next shift"


def _answered_here() -> bool:
    """An answer was just given under Spots that need you (Pick it up, then Confirm): it shows in its row's place on
    this run, so the list stays where the person clicked. The card keeps the place it had on the run before
    (CARD_FIRST): one that wasn't there (no shift coming until this answer gave one) follows the spots on this run and
    comes first from the next click on, never under their finger."""
    found = st.session_state.get(answer.DONE)
    spot = found[2] if found and len(found) > 2 else None
    return bool(spot) and spot[0] == SPOTS


def _next_card(ctx: ui.Context) -> bool:
    """Your next shift (todo.next_event), with Details. True when drawn (nothing with no next shift)."""
    ev = todo.next_event(ctx)
    if ev is None or not ctx.view.staff_id:
        return False
    return _card(ctx, ev)


def waiting_ids(ctx: ui.Context, day: date, mine: pd.DataFrame) -> list[str]:
    """Your shifts' bookings that still show Confirm (my_schedule.unanswered), soonest first."""
    return [i for i in my_schedule.unanswered(ctx, mine, ctx.view.staff_id, day, day + timedelta(days=SHIFTS_DAYS - 1),
                                              answer.now(ctx)) if i in ctx.by_id]


def _shifts(ctx: ui.Context, day: date, mine: pd.DataFrame, gone: pd.DataFrame, done, ids: list[str]) -> None:
    """Your shifts: the next SHIFTS_DAYS days', dated, one they gave up muted; Confirm all for two or more still
    waiting for an answer (`ids`)."""
    with st.container(key=SHIFTS_BOX):
        ui.section("Your shifts")
        listed = home._with_given_up(mine, gone)
        if listed.empty:
            last = day + timedelta(days=SHIFTS_DAYS - 1)
            st.caption(f"Nothing on your schedule through {last:%a %b} {last.day}.")
            return
        sid = ctx.view.staff_id
        said = answer.take_done(ALL_LIST)
        if len(ids) >= 2:
            answer.confirm_all(ctx, ids, sid, "vol-all", spot=(ALL_LIST, "all"))
            ui.name_button("vol-all", f"{answer.confirm_all_label(len(ids))}: your shifts not confirmed yet")
        if said is not None:
            st.markdown(answer.done_html(said.ok, said.words), unsafe_allow_html=True)
        gone_ids = set(gone["event_id"]) if not gone.empty else set()
        # The other volunteers counted, as the next-shift card counts them, never named here (cp3a #23), not even a
        # first name from a booking's notes with volunteer names on (own_eyes).
        home._my_items(own_eyes(ctx), listed, day, dated=True, gone=gone_ids, done=done, names=False)


def render(ctx: ui.Context) -> None:
    """A volunteer's Home: Spots that need you, then Your next shift, then To do (without the spots); on a day with a
    shift of theirs today that isn't over, that shift's card comes first. Then Your shifts (the next two weeks) and
    whom to ask."""
    day = ui.current_day(ctx)
    home._toolbar(ctx, day, title="My day")
    if not ctx.view.staff_id:
        st.info(home.UNMATCHED, icon=":material/link_off:")
        return
    sid = ctx.view.staff_id
    last = day + timedelta(days=SHIFTS_DAYS - 1)
    mine = rules.active(ui.in_range(ctx.events, day, last))
    mine = mine[planning.on_mask(mine, sid) & (mine["event_type"] != "time off")
                & (mine["start"].dt.date >= day)].sort_values(["start", "title"])
    gone = home.given_up(ctx, sid, day, last)
    found = todo.items(ctx, dismissed=ui.dismissed())
    done = answer.take_done(home.MINE)  # "I can make it after all" under one of their rows
    listing = [t for t in found if keep(t)]
    spots = [t for t in found if is_spot(t)]
    if not listing and not spots and mine.empty and gone.empty and todo.next_event(ctx) is None \
            and not home._todo_answer_waiting():
        home._todo_panel(ctx, listing, empty_day=day)  # nothing to do, nothing booked: one empty state
        team_line()
    else:
        # Their next shift first, with Confirm on it (M9, ST1; reconcile question C, its default), then the spots the
        # volunteer team offered them (owner answer 1). On the run an answer is given under the spots, the list stays
        # where it was clicked (_answered_here) and the card follows it.
        today_ev = todays_shift(ctx, day)
        card = today_ev if today_ev is not None else todo.next_event(ctx)
        first = card is not None and (not _answered_here() or bool(st.session_state.get(CARD_FIRST)))
        st.session_state[CARD_FIRST] = first
        if first:
            _card(ctx, card, _lead(ctx, card))
            _spots(ctx, found)
        else:
            _spots(ctx, found)
            if card is not None:
                _card(ctx, card, _lead(ctx, card))
        # To do without the spots (listed first), the card's own Confirm, or a Confirm that Your shifts' Confirm all
        # covers (shown_here).
        ids = waiting_ids(ctx, day, mine)
        rest = [t for t in listing if not shown_here(t, card, ids)]
        if rest or home._todo_answer_waiting():
            home._todo_panel(ctx, rest, next_up=False)
        else:
            st.empty()
        _shifts(ctx, day, mine, gone, done, ids)
        st.markdown(f"<p class='rb-muted' style='margin:.6rem 0 .2rem 0'>{html.escape(ASK_TEAM)}</p>",
                    unsafe_allow_html=True)
    if ui.PAGES.get("my") is not None:
        st.page_link(ui.PAGES["my"], label="My schedule", icon=":material/arrow_forward:")
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)
    ui.show_details(ctx, PAGE)  # each booking's words and Details open it here
