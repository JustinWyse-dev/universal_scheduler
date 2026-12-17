"""Confirm a shift, or say you can't make it: the buttons Home's To do and My schedule share.

A staff member or volunteer answers for their own shifts, lessons and duties; a program manager can answer
for anyone (someone who phoned in). "Can't make it" asks for no reason: there's room for a short note to
the manager ("No need to say why. Don't write health or personal reasons."; only planners ever see it), and
the person is taken off the event until someone else is found
(planning.merge). Answers live in Roundup's store (store.Store.confirm_shift); nothing else is changed.
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from .. import icons, people, planning, rules, todo, ui
from .. import store as rstore

DONE = "_rb_answer_done"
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
    """'IC - Winter Session 1, Thu Dec 17 at 3:45 PM'."""
    start = pd.Timestamp(ev["start"])
    at = "all day" if ev.get("all_day") else f"at {rules.fmt_time(start)}"
    return f"{ev['title']}, {start:%a %b} {start.day} {at}"


def state_chip(state: str) -> str:
    """The answer as a pill: an icon, the words and the outline (never color alone). HTML."""
    icon, cls = STATE_CHIP.get(state, STATE_CHIP[""])
    return (f"<span class='rb-chip-status rb-chip-{cls}'>{icons.icon(icon)}"
            f"{html.escape(STATE_WORDS.get(state, STATE_WORDS['']))}</span>")


def _who(ctx: ui.Context, staff_id: str) -> str:
    if staff_id in ctx.volunteer_ids and not ctx.volunteer_names_ok:
        return "a volunteer"
    return people.short_name(ctx.staff_name(staff_id))


def _save(store: rstore.Store, role: str, own: str, staff_id: str, items: list[tuple[str, str]], state: str,
          who: str, volunteer: bool, note_key: str = "") -> None:
    """Write the answer for each (event_id, words) and say what happened (shown after the rerun)."""
    note = str(st.session_state.get(note_key) or "") if note_key else ""
    mine = staff_id == own
    named = "A volunteer" if volunteer else who
    try:
        for eid, text in items:
            verb = "confirmed" if state == "confirmed" else "can't make it"
            store.confirm_shift(role, own, staff_id, eid, state, note=note,
                                summary=f"{named} {verb}: {text}", volunteer=volunteer)
    except rstore.NotAllowed as e:
        st.session_state[DONE] = (False, str(e))
        return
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
    st.session_state[DONE] = (True, msg)


def show_done() -> None:
    """What the last Confirm or Can't make it did: a toast, and the same words at the top of the list."""
    found = st.session_state.pop(DONE, None)
    if not found:
        return
    ok, msg = found
    st.toast(msg, icon=":material/check_circle:" if ok else ":material/block:")
    st.markdown(f"<div class='{'rb-ok' if ok else 'rb-attn'}'>{icons.icon('ok' if ok else 'block')}"
                f"{html.escape(msg)}</div>", unsafe_allow_html=True)


def buttons(ctx: ui.Context, ev, staff_id: str, key: str, state: str = "", name: str = "") -> None:
    """Confirm and Can't make it for one event, side by side (they wrap on a phone). `state` is the answer
    on file: a confirmed shift offers only Can't make it, a declined one "I can make it after all"."""
    store, role, own = ctx.store, ctx.view.role, ctx.view.staff_id
    if store is None:
        return
    text = words(ev)
    who = _who(ctx, staff_id)
    volunteer = staff_id in ctx.volunteer_ids
    name = name or text
    item = [(str(ev["event_id"]), text)]
    if state == "declined":
        k = f"{key}-back"
        st.button("I can make it after all", key=k, icon=":material/undo:",
                  on_click=_save, args=(store, role, own, staff_id, item, "confirmed", who, volunteer))
        ui.name_button(k, f"I can make it after all: {name}")
        return
    if state != "confirmed":
        k = f"{key}-yes"
        st.button("Confirm", key=k, icon=":material/check:", type="primary",
                  on_click=_save, args=(store, role, own, staff_id, item, "confirmed", who, volunteer))
        ui.name_button(k, f"Confirm: {name}")
    k = f"{key}-pop"
    with st.popover("Can't make it", icon=":material/event_busy:", key=k):
        mine = staff_id == own
        tell = ("Tell the volunteer team" if volunteer else "Tell the program manager") if mine else \
            "Mark as can't make it"
        st.markdown(f"**{ui._md(text)}**")
        st.text_input("Note (optional)", key=f"{key}-note", max_chars=rstore.ANSWER_NOTE_MAX,
                       placeholder="For example: I could take the afternoon one")
        st.caption("No need to say why. Don't write health or personal reasons."
                   + ("" if mine else f" This takes {who} off it, and it will need someone."))
        st.button(tell, key=f"{key}-no", type="primary", icon=":material/event_busy:",
                  on_click=_save, args=(store, role, own, staff_id, item, "declined", who, volunteer, f"{key}-note"))
    ui.name_button(k, f"Can't make it: {name}")


def confirm_all(ctx: ui.Context, ids, staff_id: str, key: str) -> None:
    """Confirm all of a few shifts at once."""
    if ctx.store is None:
        return
    items = [(str(i), words(ctx.by_id[i])) for i in ids if i in ctx.by_id]
    if not items:
        return
    st.button(f"Confirm all {len(items)}", key=key, icon=":material/done_all:", type="primary",
              on_click=_save, args=(ctx.store, ctx.view.role, ctx.view.staff_id, staff_id, items, "confirmed",
                                    _who(ctx, staff_id), staff_id in ctx.volunteer_ids))


def now(ctx: ui.Context):
    return todo.now_for(ctx.snap.mode, ui.today(ctx))
