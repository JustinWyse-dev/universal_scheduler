"""Open shifts offered to people (roundup/offers.py): the pieces three pages share.

- `offer_form`: on Open needs (Who could cover, and Offer to volunteers), a program manager offers the
  shift to everyone qualified and free, or to people they pick.
- `pick_up`: on Home, the person asked sees one "Pick it up" button; it asks "Take this shift?" with
  Confirm and Not now. Confirm checks they're still free (`still_free`) and puts them on it
  (store.Store.take_offer); Not now clears it from their list.
- `mine`, `offer_line`, `withdraw_button`: what a manager offered and who took it (Home draws the list).

Words stay plain: "Pick it up", "Taken", "Not now". No reason is asked for saying no.
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from .. import icons, offers, people, rules, ui
from .. import store as rstore
from . import answer

PICK = "_rb_pick_offer"      # the offer whose "Take this shift?" is showing
EVERYONE, CHOSEN = "Everyone free then", "People I pick"


def _name(ctx: ui.Context, staff_id: str) -> str:
    if staff_id in ctx.volunteer_ids and not ctx.volunteer_names_ok:
        return "a volunteer"
    return people.short_name(ctx.staff_name(staff_id))


def _when(ev) -> str:
    """'Sat Dec 19, 9:00 AM–12:00 PM'."""
    start = pd.Timestamp(ev["start"])
    span = "all day" if ev.get("all_day") else rules.fmt_range(ev["start"], ev["end"])
    return f"{start:%a %b} {start.day}, {span}"


def _say(ok: bool, msg: str) -> None:
    st.session_state[answer.DONE] = (ok, msg)


# ---------------------------------------------------------------------------
# A manager offers a shift (Open needs)
# ---------------------------------------------------------------------------
def _offer(store: rstore.Store, role: str, ev_id: str, kind: str, spots: int, everyone: list[str], key: str,
           words: str) -> None:
    pick = st.session_state.get(f"{key}-who") == CHOSEN and kind != "volunteers"
    ids = list(st.session_state.get(f"{key}-people") or []) if pick else everyone
    if not ids:
        _say(False, "Pick at least one person to offer it to.")
        return
    try:
        batch = store.offer_shift(role, ev_id, kind, ids, spots=spots,
                                  summary=f"Offered {words} to {ui.plural(len(ids), 'person', 'people')}")
    except rstore.NotAllowed as e:
        _say(False, str(e))
        return
    if not batch:
        _say(False, "Everyone picked has already been asked and hasn't answered yet.")
        return
    st.session_state.pop(f"{key}-people", None)
    _say(True, f"Offered {words} to {ui.plural(len(ids), 'person', 'people')}. It's at the top of their Home now; "
               "the first to confirm gets it.")


def _withdraw(store: rstore.Store, role: str, batch: str, words: str) -> None:
    try:
        n = store.withdraw_offer(role, batch, summary=f"Withdrew the offer: {words}")
    except rstore.NotAllowed as e:
        _say(False, str(e))
        return
    _say(True, f"Withdrew the offer for {words} ({ui.plural(n, 'person', 'people')} still asked).")


def offer_form(ctx: ui.Context, ev, kind: str, count: int, key: str) -> None:
    """Offer this open shift to everyone qualified and free then (the "Who could cover" checks), or to
    people the manager picks. Shows who has already been asked."""
    if ctx.store is None or not rstore.can_offer(ctx.view.role, kind):
        return
    if offers.is_draft(ev):
        st.caption("This is still a draft, and people only see what's published. Publish it on Assignments "
                   "first, then offer it.")
        return
    answer.show_done()
    words = f"{ev['title']}, {_when(ev)}"
    volunteers = kind == "volunteers"
    pool = offers.who_could_take(ctx.snap.events, ctx.snap.staff, ev, kind, ctx.plans)
    already = set(offers.asked(ctx.plans, ev["event_id"], kind))
    fresh = [s for s in pool["staff_id"] if s not in already]
    names = dict(zip(pool["staff_id"], pool["name"]))
    for b in offers.batches(ctx.plans):
        if b["event_id"] == str(ev["event_id"]) and b["kind"] == kind and b["state"] in ("open", "part"):
            st.markdown(f"<div class='rb-note'>{icons.icon('promote')}<span>"
                        f"{html.escape(offers.status_words(b, lambda s: _name(ctx, s)))}</span></div>",
                        unsafe_allow_html=True)
            if b["open"]:
                k = ui.wkey("offer-wd", b["batch"])
                st.button("Withdraw the offer", key=k, type="tertiary", icon=":material/undo:",
                          on_click=_withdraw, args=(ctx.store, ctx.view.role, b["batch"], words))
                ui.name_button(k, f"Withdraw the offer: {words}")
    who = "volunteers" if volunteers else "people"
    if not fresh:
        st.caption(f"No one else to offer it to: everyone free then has been asked, or no {who} are free "
                   "without breaking a staff rule." if not volunteers else
                   "No other volunteers are free then (or all of them have been asked).")
        return
    spots = max(1, int(count or 1))
    st.caption(f"Offer it and it shows at the top of each person's Home, with one button to pick it up. The first "
               f"{'one' if spots == 1 else spots} to confirm {'gets' if spots == 1 else 'get'} it; they're put on "
               "it as if you'd assigned them, and the others see it as taken.")
    # Volunteers are never picked by name: a volunteer spot goes to every volunteer free then, as a count.
    choices = [EVERYONE] if volunteers else [EVERYONE, CHOSEN]
    pick = st.segmented_control("Offer it to", choices, default=EVERYONE, key=f"{key}-who") or EVERYONE
    if pick == CHOSEN and not volunteers:
        st.multiselect(f"Who to ask ({ui.plural(len(fresh), 'free person', 'free people')})" if not volunteers
                       else f"Which volunteers ({len(fresh)} free)", fresh, format_func=lambda s: names.get(s, s),
                       key=f"{key}-people", placeholder="Pick people")
        label = "Offer it to the people picked"
    else:
        label = f"Offer it to {ui.plural(len(fresh), 'volunteer' if volunteers else 'person', 'volunteers' if volunteers else 'people')}"
    k = f"{key}-go"
    st.button(label, key=k, type="primary", icon=":material/campaign:",
              on_click=_offer, args=(ctx.store, ctx.view.role, str(ev["event_id"]), kind, spots, fresh, key, words))
    ui.name_button(k, f"{label}: {words}")


# ---------------------------------------------------------------------------
# The person asked picks it up (Home)
# ---------------------------------------------------------------------------
def _ask(offer_id: int) -> None:
    st.session_state[PICK] = int(offer_id)


def still_free(store: rstore.Store, role: str, mode: str):
    """The re-check take_offer runs just before it writes: the schedule as it is now (other people may have
    changed it since the page was drawn), asked whether the person still has nothing else then."""
    def busy(staff_id: str, event_id: str) -> str:
        snap, _, _, plans = ui.load_planned(mode, role, store)
        hit = snap.events[snap.events["event_id"].astype(str) == str(event_id)]
        return "" if hit.empty else offers.clash(snap.events, plans, staff_id, hit.iloc[0])
    return busy


TAKE_WORDS = {
    rstore.TAKE_TAKEN: "Sorry, someone else just took {w}.",
    rstore.TAKE_FILLED: "Sorry, {w} was filled another way, so it doesn't need anyone now.",
    rstore.TAKE_WITHDRAWN: "Sorry, you're no longer asked to take {w}: the offer was taken back.",
    rstore.TAKE_ANSWERED: "You've already answered this offer: {w}.",
    rstore.TAKE_CANCELLED: "Sorry, {w} isn't on the schedule any more.",
}


def _take(store: rstore.Store, role: str, own: str, offer_id: int, words: str, who: str, mode: str) -> None:
    st.session_state.pop(PICK, None)
    try:
        got = store.take_offer(role, own, offer_id, what=words, who=who, busy=still_free(store, role, mode))
    except rstore.NotFree as e:
        _say(False, f"You can't take {words}: {e}. Nothing was changed, and the offer stays open.")
        return
    except rstore.NotAllowed as e:
        _say(False, str(e))
        return
    ok = got == rstore.TAKE_OK
    _say(ok, f"It's yours: {words}. It's on your schedule, confirmed." if ok else
         TAKE_WORDS.get(got, "Sorry, {w} can't be picked up now.").format(w=words))


def _pass(store: rstore.Store, role: str, own: str, offer_id: int, words: str, who: str, mode: str = "") -> None:
    st.session_state.pop(PICK, None)
    try:
        store.pass_offer(role, own, offer_id, what=words, who=who)
    except rstore.NotAllowed as e:
        _say(False, str(e))
        return
    _say(True, f"Got it: not now. {words} is off your list.")


def pick_up(ctx: ui.Context, t, key: str) -> None:
    """One "Pick it up" button. Pressed, it asks "Take this shift?" with Confirm and Not now."""
    if ctx.store is None or not t.event_ids or t.event_ids[0] not in ctx.by_id:
        return
    ev = ctx.by_id[t.event_ids[0]]
    words = f"{ev['title']}, {_when(ev)}"
    who = _name(ctx, t.staff_id)
    args = (ctx.store, ctx.view.role, ctx.view.staff_id, t.offer_id, words, who, ctx.snap.mode)
    if st.session_state.get(PICK) == t.offer_id:
        st.markdown("<strong>Take this shift?</strong>", unsafe_allow_html=True, width="content")
        k = f"{key}-take"
        st.button("Confirm", key=k, type="primary", icon=":material/check:", on_click=_take, args=args)
        ui.name_button(k, f"Confirm: take {words}")
        k = f"{key}-pass"
        st.button("Not now", key=k, icon=":material/close:", on_click=_pass, args=args)
        ui.name_button(k, f"Not now: {words}")
        return
    k = f"{key}-pick"
    st.button("Pick it up", key=k, type="primary", icon=":material/add_circle:", on_click=_ask, args=(t.offer_id,))
    ui.name_button(k, f"Pick it up: {words}")


# ---------------------------------------------------------------------------
# What a manager offered, and who took it (drawn on Home: views/home.py)
# ---------------------------------------------------------------------------
def mine(ctx: ui.Context) -> list[tuple[dict, dict]]:
    """(offer, event) for the shifts this role offered that haven't happened yet, in the manager's programs,
    newest first; withdrawn ones left out."""
    role = ctx.view.role
    if ctx.store is None or not any(rstore.can_offer(role, k) for k in rstore.OFFER_KINDS):
        return []
    now = pd.Timestamp(answer.now(ctx))
    scoped = set(ctx.events["event_id"]) if ctx.view.programs else None
    found = []
    for b in offers.batches(ctx.plans):
        ev = ctx.by_id.get(b["event_id"])
        if (ev is None or b["offered_by_role"] != role or b["state"] == "withdrawn" or pd.Timestamp(ev["end"]) <= now
                or (scoped is not None and b["event_id"] not in scoped)):
            continue
        found.append((b, ev))
    return found


def withdraw_button(ctx: ui.Context, b: dict, ev, key: str) -> None:
    """"Withdraw": take back an offer for the people still asked."""
    st.button("Withdraw", key=key, type="tertiary", icon=":material/undo:",
              on_click=_withdraw, args=(ctx.store, ctx.view.role, b["batch"], f"{ev['title']}, {_when(ev)}"))
    ui.name_button(key, f"Withdraw the offer: {ev['title']}")


def offer_line(ctx: ui.Context, b: dict, ev) -> str:
    """The row's HTML: the shift, when, what it needs and where the offer stands."""
    state = offers.status_words(b, lambda s: _name(ctx, s))
    icon = {"taken": "ok", "open": "waiting", "part": "waiting"}.get(b["state"], "warning")
    return (f"<div class='rb-todo'>{icons.icon(icon)}<div class='rb-todo-text'>"
            f"<div class='rb-todo-title'>{html.escape(ev['title'])}</div>"
            f"<div class='rb-todo-meta'>{html.escape(_when(ev))} · "
            f"{html.escape(offers.NEED_WORDS.get(b['kind'], ''))} · "
            f"<span class='rb-todo-when'>{html.escape(state)}</span></div></div></div>")
