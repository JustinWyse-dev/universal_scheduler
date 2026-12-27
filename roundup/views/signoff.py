"""The volunteer team's sign-off: the urgent volunteer spots waiting for its yes before they go out to volunteers
(owner answer 1, Dec 22, 2026: the volunteer manager's Home shows what should be pushed out to everyone, each spot
waiting for their final sign-off).

`panel(ctx, key)` draws "Urgent spots to offer (N)" (N bookings; the line under it counts their spots, "17 spots on 11
bookings", signoffs.count_words) for a role with the "sign_off" right (only the volunteer team
has it; anyone else gets nothing): on the volunteer team's Home (views/team_home.py), first under the toolbar, and
on Open needs' Volunteers tab. It lists signoffs.to_sign_off: every ask a program manager or Leadership made that
still waits, and Roundup's own suggestions (spots short within needs.soon_days() days that nobody has offered yet),
soonest first under day headings. Each row is a ui.decision_row:

- Approve: the spot goes to every volunteer free then (store.Store.sign_off), at the top of their Home.
- Decline, on an ask only: the team's no (store.Store.decline_ask); the asker reads it on Home.
- Not now: set aside until tomorrow (store.Store.set_aside).

No reason is asked for or kept. Volunteers are counted, never named, and the asker is a role, never a person. What
a click did shows in its row's place (answer.say, answer.take_done), and nothing under it moves. Nothing sends.
On Home it shows the soonest HOME_SHOWN rows and links to the Volunteers tab for the rest.

Each row's Details opens the booking: the page that draws the panel ends with ui.show_details(ctx, PAGE) (Home and
Open needs do).
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import help as page_help
from .. import needs as needs_mod
from .. import offers, rules, signoffs, ui
from .. import store as rstore
from . import answer

HOME_SHOWN = 5  # rows on Home; the Volunteers tab on Open needs lists them all
WINDOW_DAYS = 14  # the spots looked at, as Open needs' Volunteers tab looks at them (asks reach no further)
ASKERS = {"Program manager": "Asked by a program manager", "Leadership": "Asked by Leadership"}
SEEN = "_rb_signoff_seen"  # each row's place (its time) from the last run, so an answered row keeps it


def _list(key: str) -> str:
    """The name its answers go by (answer.say's spot): one per page the panel is on."""
    return f"signoff-{key}"


def rows(ctx: ui.Context, today: date | None = None, now=None) -> list[dict]:
    """signoffs.to_sign_off for this session: the spots Open needs' Volunteers tab works out for the next 14 days
    (each booking once, ctx.fold_ski), with Roundup's plans and today on Utah's clock (todo.now_for)."""
    from ..todo import now_for
    today = today or ui.today(ctx)
    now = now if now is not None else now_for(ctx.snap.mode, today)
    last = today + timedelta(days=WINDOW_DAYS)
    spots = needs_mod.volunteer_spots(ctx.fold_ski(ui.in_range(ctx.snap.events, today, last)),
                                      getattr(ctx.snap, "ski_volunteers", None), today, last, now=now)
    return signoffs.to_sign_off(spots, ctx.plans, ctx.by_id, today, now, needs_mod.soon_days())


def free_ids(ctx: ui.Context, ev) -> list[str]:
    """The volunteers it would go to: free then (offers.who_could_take: nothing else on, no time off, never one who
    said they can't make it), less anyone already asked. Ids, for the store only: never shown."""
    evs = ctx.snap.events
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    near = evs[(evs["start"] < end) & (evs["end"] > start)] if not evs.empty else evs  # only what overlaps counts
    pool = offers.who_could_take(near, ctx.snap.staff, ev, signoffs.KIND, ctx.plans)
    asked = set(offers.asked(ctx.plans, ev["event_id"], signoffs.KIND))
    return [s for s in pool["staff_id"] if s not in asked]


def _day_words(d: date, today: date) -> str:
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    return f"{d:%a %b} {d.day}"


def _time(ev) -> str:
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    return "All day" if ev.get("all_day") or end - start >= pd.Timedelta(hours=14) else rules.fmt_range(start, end)


def _words(ev, day: date) -> str:
    """The booking at the end of a sentence's first part: 'HR - Sample Lesson, Sat Dec 19, 10:00 AM–11:00 AM'."""
    return f"{ev['title']}, {day:%a %b} {day.day}, {_time(ev)}"


def free_words(n: int) -> str:
    return "No volunteers are free then." if not n else \
        f"{ui.plural(n, 'volunteer')} {'is' if n == 1 else 'are'} free then"


def asker_words(row: dict, soon: int) -> str:
    """Who asked, as a role ('Asked by a program manager'), or why Roundup lists it ('Short within 3 days')."""
    role = str(row.get("asked_by_role") or "")
    if not role:
        return f"Short within {ui.plural(soon, 'day')}"
    return ASKERS.get(role, f"Asked by {role}")


def row_html(ctx: ui.Context, row: dict, ev, n_free: int, soon: int) -> str:
    """One spot's words: '! Urgent', the title, then its time, program, spots, how many volunteers are free then and
    who asked. HTML; it wraps between words (ui.keep_together keeps a time whole)."""
    parts = [_time(ev), str(ev.get("department") or ""), ui.plural(int(row["spots"]), "spot"), free_words(n_free)]
    # One line run through ui.keep_together, so a time stays whole and no line starts with "·".
    who = html.escape(ui.keep_together(asker_words(row, soon)))
    meta = ui.soft_breaks(html.escape(ui.keep_together(" · ".join([p for p in parts if p] + [asker_words(row, soon)]))))
    if meta.endswith(who):  # who asked stands out
        meta = f"{meta[:-len(who)]}<span class='rb-todo-when'>{who}</span>"
    return (f"<div class='rb-todo'><div class='rb-todo-text'><div class='rb-todo-title'>"
            f"<span class='rb-st rb-st-needs'><span aria-hidden='true'>!</span>Urgent</span> "
            f"{ui.soft_breaks(html.escape(str(ev['title'])))}</div>"
            f"<div class='rb-todo-meta'>{meta}</div></div></div>")


# ---------------------------------------------------------------------------
# The buttons (callbacks: one run per click, and what it did shows in the row's place)
# ---------------------------------------------------------------------------
def _full(words: str) -> str:
    from .assign import full_stop
    return full_stop(words)


def _approve(store: rstore.Store, role: str, eid: str, ids: list[str], spots: int, words: str,
             spot: tuple) -> None:
    n = len(ids)
    try:
        batch = store.sign_off(role, eid, ids, kind=signoffs.KIND, spots=spots,
                               summary=f"Offered {words} to {ui.plural(n, 'volunteer')}")
    except rstore.NotAllowed as e:
        answer.say(False, str(e), spot)
        return
    if not batch:
        answer.say(False, f"Everyone free then has already been asked: {_full(words)}", spot)
        return
    answer.say(True, f"Offered to {ui.plural(n, 'volunteer')}: {_full(words)} It's at the top of their Home now; "
                     "the first to confirm gets it.", spot)


def _later(store: rstore.Store, role: str, eid: str, today: date, words: str, spot: tuple) -> None:
    try:
        store.set_aside(role, eid, today, kind=signoffs.KIND, summary=f"Set aside until tomorrow: {words}")
    except rstore.NotAllowed as e:
        answer.say(False, str(e), spot)
        return
    answer.say(True, f"Set aside until tomorrow: {_full(words)}", spot)


def _decline(store: rstore.Store, role: str, ask_id: int, asker: str, words: str, spot: tuple) -> None:
    try:
        done = store.decline_ask(role, int(ask_id), summary=f"Declined the ask to offer {words}")
    except rstore.NotAllowed as e:
        answer.say(False, str(e), spot)
        return
    if not done:
        answer.say(False, f"This ask was already answered or taken back: {_full(words)}", spot)
        return
    who = "Leadership sees" if asker == "Leadership" else "The program manager sees"
    answer.say(True, f"Declined: {_full(words)} {who} it on Home.", spot)


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------
def panel(ctx: ui.Context, key: str, page: str = "") -> None:
    """"Urgent spots to offer (N)", for the volunteer team only (the "sign_off" right); anyone else gets nothing.
    `key`: the page it is on ("home", "needs"), which is also the page Details opens on unless `page` says."""
    if ctx.store is None or not ctx.can("sign_off"):
        return
    page = page or key
    today = ui.today(ctx)
    soon = needs_mod.soon_days()
    found = [(r, ctx.by_id[r["event_id"]]) for r in rows(ctx, today) if r["event_id"] in ctx.by_id]
    name = _list(key)
    done = answer.take_done(name)
    kept_key = f"_rb_answers_{name}"
    kept = dict(st.session_state.get(kept_key) or {}) if done is not None else {}
    if done is not None and done.row is not None:
        kept[str(done.row)] = done
    st.session_state[kept_key] = kept
    seen = dict(st.session_state.get(SEEN, {}).get(key) or {})  # row key -> (day, time) from the last run
    here = {ui.wkey("signoff", r["event_id"]): (r, ev) for r, ev in found}
    places = {k: (r["date"], pd.Timestamp(r["start"])) for k, (r, _) in here.items()}
    for k in kept:  # an answered row keeps its place for what was done there
        if k not in places and k in seen:
            places[k] = seen[k]
    st.session_state.setdefault(SEEN, {})[key] = places
    with st.container(key=f"rb_hold_signoff_{key}"):
        listed = [r for r, _ in found]
        (ui.section if key == "home" else ui.subsection)(signoffs.heading(listed))
        # One line under it counts the spots on those bookings (N counts bookings), then how the list works.
        spots_line = signoffs.count_words(listed)
        st.caption((f"{spots_line}. " if spots_line else "")
                   + f"Volunteers see a spot only once you approve it. Spots short within {ui.plural(soon, 'day')}, "
                   "and spots a program manager or Leadership asked you to offer.")
        if not places:
            page_help.empty("No urgent spots to offer.",
                            f"Spots short within {ui.plural(soon, 'day')}, and spots a program manager asks you to "
                            "offer, show here.")
            return
        order = sorted(places, key=lambda x: (places[x][1], x))
        more = len(order) - HOME_SHOWN if key == "home" else 0
        heading = None
        for k in order[:HOME_SHOWN] if more > 0 else order:
            d = places[k][0]
            if d != heading:
                heading = d
                st.markdown(f"**{_day_words(d, today)}**")
            with st.container(key=f"rb_signoff_{key}_{k}"):
                if k in kept and k not in here:
                    st.markdown(answer.done_html(kept[k].ok, kept[k].words), unsafe_allow_html=True)
                    continue
                r, ev = here[k]
                _row(ctx, r, ev, k, key, page, today, soon, kept.get(k))
        if more > 0 and ui.PAGES.get("needs") is not None:
            st.page_link(ui.PAGES["needs"], label=f"{more} more on Open needs", icon=":material/volunteer_activism:",
                         query_params={"tab": "volunteers"})


def _row(ctx: ui.Context, r: dict, ev, k: str, key: str, page: str, today: date, soon: int, d) -> None:
    """One spot: its words, then Approve, Decline (an ask only) and Not now, then Details. A refusal just given
    (`d`) shows under the words."""
    ids = free_ids(ctx, ev)
    words = _words(ev, r["date"])
    note = answer.done_html(d.ok, d.words) if d is not None else ""
    acts = ui.decision_row(row_html(ctx, r, ev, len(ids), soon) + note, f"signoff_{key}_{k}")
    role, eid, spot = ctx.view.role, str(r["event_id"]), (_list(key), k)
    title = str(ev["title"])
    with acts:
        ui.action_button("approve", "Approve", f"{k}-{key}-ok", f"Approve: offer {words} to volunteers",
                         disabled=not ids, on_click=_approve,
                         args=(ctx.store, role, eid, ids, int(r["spots"]), words, spot),
                         help="Offers it to every volunteer free then, at the top of their Home." if ids
                         else "No volunteers are free then.")
        if r.get("ask_id") is not None:
            ui.action_button("decline", "Decline", f"{k}-{key}-no", f"Decline: {words}", on_click=_decline,
                             args=(ctx.store, role, int(r["ask_id"]), str(r["asked_by_role"]), words, spot),
                             help="It won't go out to volunteers. Nobody asks why.")
        ui.action_button("later", "Not now", f"{k}-{key}-later", f"Not now: {words}", on_click=_later,
                         args=(ctx.store, role, eid, today, words, spot),
                         help="Sets it aside until tomorrow.")
        st.button("Details", key=f"{k}-{key}-see", type="tertiary", icon=":material/open_in_new:",
                  on_click=ui.open_details, args=([eid], page, title))
        ui.name_button(f"{k}-{key}-see", f"Details: {title}")
