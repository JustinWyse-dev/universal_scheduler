"""Confirm a shift, or say you can't make it: the buttons Home's To do and My schedule share.

A staff member or volunteer answers for their own shifts, lessons and duties; a program manager can answer
for anyone (someone who phoned in). "Can't make it" asks for no reason: there's room for a short note to
the manager ("No need to say why. Don't write health or personal reasons."; only planners ever see it), and
the person is taken off the event until someone else is found
(planning.merge). Answers live in Roundup's store (store.Store.confirm_shift); nothing else is changed.
"""
from __future__ import annotations

import html
from typing import NamedTuple

import pandas as pd
import streamlit as st

from .. import icons, planning, rules, todo, ui
from .. import store as rstore

DONE = "_rb_answer_done"  # what the last answer did: (ok, words, spot), shown once where it was given
STATE_WORDS = {"confirmed": "Confirmed", "declined": "Can't make it", "": "Not confirmed yet"}
STATE_CHIP = {"confirmed": ("ok", "approved"), "declined": ("unavailable", "declined"), "": ("waiting", "proposed")}


def can_answer(ctx: ui.Context, staff_id: str) -> bool:
    """May the current "View as" role answer for this person? Their own, or a program manager's anyone."""
    own = ctx.view.staff_id == staff_id and ctx.can("confirm")
    return bool(staff_id) and (own or ctx.can("confirmations"))


def answerable(ev, now) -> bool:
    """A shift, lesson, program or duty that hasn't started (not a draft, a meeting or time off)."""
    return (ev["event_type"] in planning.CONFIRM_TYPES and pd.Timestamp(ev["start"]) > pd.Timestamp(now)
            and ev["status"] not in ("cancelled", "estimate", "draft") and not planning.is_draft(ev))


def words(ev) -> str:
    """'Indoor Climbing · Winter Session 1, Thu Dec 17 at 3:45 PM': the booking named in words (ui.title_words, never
    "IC - Winter Session 1"), as its done line and the change saved with it say it."""
    start = pd.Timestamp(ev["start"])
    at = "all day" if ev.get("all_day") else f"at {rules.fmt_time(start)}"
    return f"{ui.title_words(ev) or ev['title']}, {start:%a %b} {start.day} {at}"


def state_chip(state: str) -> str:
    """The answer as a pill: an icon, the words and the outline (never color alone). HTML."""
    icon, cls = STATE_CHIP.get(state, STATE_CHIP[""])
    return (f"<span class='rb-chip-status rb-chip-{cls}'>{icons.icon(icon)}"
            f"{html.escape(STATE_WORDS.get(state, STATE_WORDS['']))}</span>")


def _who(ctx: ui.Context, staff_id: str) -> str:
    """First name and initial; "a volunteer" where volunteers aren't named; "someone" for an id Roundup
    doesn't know (never the raw id)."""
    if staff_id in ctx.volunteer_ids and not ctx.volunteer_names_ok:
        return "a volunteer"
    return ui.name_or_someone(ctx, staff_id)


class Done(NamedTuple):
    """What the last answer did, for the list it was given on: `row` is the row answered (on Home's lists the
    row's own key), and `item` what that row was when it's known (a todo.Todo on Home's To do: its time, place
    and Details stay in view where the row was)."""
    ok: bool
    words: str
    row: int | str | None = None
    item: object = None


def say(ok: bool, words: str, spot: tuple | None = None) -> None:
    """Keep what an answer did for the next run. `spot` is the list and row it was given on (("todo", key): a
    row of Home's To do; ("todo", key, item) with the row's own to-do), so the words take that row's place;
    without one they show where show_done() is called (My schedule, Open needs)."""
    st.session_state[DONE] = (ok, words, spot)


def take_done(where: str) -> Done | None:
    """The last answer given on the list `where` ("todo" or "offered" on Home), taken so it shows once. To do
    also takes one given nowhere in particular (row None: shown above its rows, as show_done would). None when
    the last answer belongs to another list."""
    found = st.session_state.get(DONE)
    if not found:
        return None
    ok, words, *rest = found
    spot = rest[0] if rest else None
    if (spot[0] if spot else "todo") != where:
        return None
    st.session_state.pop(DONE, None)
    if spot is None:
        return Done(ok, words)
    return Done(ok, words, spot[1], spot[2] if len(spot) > 2 else None)


def done_html(ok: bool, words: str) -> str:
    """The words with an icon, in the colors that say it worked or it didn't. HTML. A line wraps only where it
    reads well (ui.soft_breaks: after a slash between names; ui.keep_together: never inside a time, a date or a
    name)."""
    return (f"<div class='{'rb-ok' if ok else 'rb-attn'}'>{icons.icon('ok' if ok else 'block')}"
            f"{ui.soft_breaks(html.escape(ui.keep_together(words)))}</div>")


def _save(store: rstore.Store, role: str, own: str, staff_id: str, items: list[tuple[str, str]], state: str,
          who: str, volunteer: bool, note_key: str = "", mode: str = "", spot: tuple | None = None,
          said: str = "") -> None:
    """Write the answer for each (event_id, words) and say what happened (shown after the rerun, in the place
    of the row it was given on: `spot`). Someone back on a shift they'd said they can't make fills it again:
    offers still open for it close (offer.close_filled). `said`: the done line's words in place of the usual ones
    (Confirm the day's "✓ Confirmed Thu Dec 24: your shift and 3 lessons")."""
    note = str(st.session_state.get(note_key) or "") if note_key else ""
    mine = staff_id == own
    named = "A volunteer" if volunteer else who[:1].upper() + who[1:]
    try:
        for eid, text in items:
            verb = "confirmed" if state == "confirmed" else "can't make it"
            store.confirm_shift(role, own, staff_id, eid, state, note=note,
                                summary=f"{named} {verb}: {text}", volunteer=volunteer)
    except rstore.NotAllowed as e:
        say(False, str(e), spot)
        return
    if state == "confirmed" and mode:
        from . import offer  # views/offer.py uses this module too
        offer.close_filled(store, role, mode, [eid for eid, _ in items])
    n = len(items)
    what = items[0][1] if n == 1 else ui.plural(n, "shift")
    if state == "confirmed":
        msg = f"Confirmed: {what}." if mine else f"Marked {who} as confirmed: {what}."
    elif mine:
        msg = (f"Got it: you can't make {what}. The "
               + ("volunteer team" if volunteer else "program manager") + " will find someone else.")
    else:
        msg = f"Marked {who} as can't make it: {what}. It now needs someone."
    if note_key:
        st.session_state.pop(note_key, None)
    say(True, said or msg, spot)


def show_done() -> None:
    """What the last Confirm, Can't make it or offer did, as one line here, where this is called (My schedule,
    Open needs). No toast: the words stay where the answer was given until the next click."""
    found = st.session_state.pop(DONE, None)
    if found:
        st.markdown(done_html(found[0], found[1]), unsafe_allow_html=True)


def buttons(ctx: ui.Context, ev, staff_id: str, key: str, state: str = "", name: str = "",
            spot: tuple | None = None, confirm: bool = True) -> None:
    """Confirm and Can't make it for one event, side by side (they wrap on a phone). `state` is the answer
    on file: a confirmed shift offers only Can't make it, a declined one "I can make it after all". `spot`
    is the list and row these are on, where the answer's words then show (take_done). With `confirm` False only
    Can't make it is drawn (a staff member's Home confirms the whole day in one place: confirm_day)."""
    store, role, own = ctx.store, ctx.view.role, ctx.view.staff_id
    if store is None:
        return
    text = words(ev)
    who = _who(ctx, staff_id)
    volunteer = staff_id in ctx.volunteer_ids
    name = name or text
    item = [(str(ev["event_id"]), text)]
    mode = ctx.snap.mode
    if state == "declined":
        ui.action_button("undo", "I can make it after all", f"{key}-back", f"I can make it after all: {name}",
                         on_click=_save, args=(store, role, own, staff_id, item, "confirmed", who, volunteer, "", mode,
                                               spot))
        return
    if state != "confirmed" and confirm:
        ui.action_button("confirm", "Confirm", f"{key}-yes", f"Confirm: {name}", on_click=_save,
                         args=(store, role, own, staff_id, item, "confirmed", who, volunteer, "", mode, spot))
    k = f"{key}-pop"
    with st.popover("Can't make it", icon=":material/event_busy:", key=k):
        mine = staff_id == own
        tell = ("Tell the volunteer team" if volunteer else "Tell the program manager") if mine else \
            "Mark as can't make it"
        st.markdown(f"**{ui._md(text)}**")
        st.radio("Anything to add? (optional)", rstore.ANSWER_NOTES, index=None, key=f"{key}-note")
        st.caption("No need to say why: Roundup never asks for or keeps a reason."
                   + ("" if mine else f" This takes {who} off it, and it will need someone."))
        st.button(tell, key=f"{key}-no", type="primary", icon=":material/event_busy:",
                  on_click=_save, args=(store, role, own, staff_id, item, "declined", who, volunteer, f"{key}-note",
                                        "", spot))
    ui.name_button(k, f"Can't make it: {name}")


def confirm_all_label(n: int) -> str:
    """'Confirm' for one booking, 'Confirm both' for two, 'Confirm all 4 bookings' for more: lessons are bookings,
    not shifts (cp3a #48)."""
    return "Confirm" if n == 1 else ("Confirm both" if n == 2 else f"Confirm all {n} bookings")


def confirm_all(ctx: ui.Context, ids, staff_id: str, key: str, spot: tuple | None = None) -> None:
    """Confirm all of a few shifts at once."""
    if ctx.store is None:
        return
    items = [(str(i), words(ctx.by_id[i])) for i in ids if i in ctx.by_id]
    if not items:
        return
    ui.action_button("confirm", confirm_all_label(len(items)), key, on_click=_save,
                     args=(ctx.store, ctx.view.role, ctx.view.staff_id, staff_id, items, "confirmed",
                           _who(ctx, staff_id), staff_id in ctx.volunteer_ids, "", ctx.snap.mode, spot))


CONFIRM_DAY = "Confirm the day"


def confirm_day_words(day, what: str) -> str:
    """The done line after Confirm the day: 'Confirmed Thu Dec 24: your shift and 3 lessons' (done_html puts the
    check in front of it)."""
    return f"Confirmed {day:%a %b} {day.day}" + (f": {what}" if what else "")


def confirm_day(ctx: ui.Context, ids, staff_id: str, key: str, *, day, spot: tuple | None = None,
                what: str = "") -> bool:
    """One "Confirm the day" button (owner question 2, the default chosen Dec 23, 2026; "Confirm" when the day has
    one booking waiting) that saves every id in one write, as Confirm all does (_save), and says what it did:
    "✓ Confirmed Thu Dec 24: your shift and 3 lessons" (`what`, else the day's asks in words, myday.day_words).
    True when it drew the button. A booking added after the day was confirmed has no answer, so it shows Confirm
    again (my_schedule.unanswered lists it)."""
    if ctx.store is None:
        return False
    items = [(str(i), words(ctx.by_id[i])) for i in dict.fromkeys(str(x) for x in ids) if i in ctx.by_id]
    if not items:
        return False
    if not what:
        from .. import myday
        evs = pd.DataFrame([ctx.by_id[i] for i, _ in items])
        what = myday.day_words(myday.day_groups(evs, staff_id, day), evs)
    label = CONFIRM_DAY if len(items) > 1 else "Confirm"
    ui.action_button("confirm", label, key, f"{label}: {day:%A, %B} {day.day}" + (f", {what}" if what else ""),
                     on_click=_save,
                     args=(ctx.store, ctx.view.role, ctx.view.staff_id, staff_id, items, "confirmed",
                           _who(ctx, staff_id), staff_id in ctx.volunteer_ids, "", ctx.snap.mode, spot,
                           confirm_day_words(day, what)))
    return True


def now(ctx: ui.Context):
    return todo.now_for(ctx.snap.mode, ui.today(ctx))
