"""Open shifts offered to people (roundup/offers.py): the pieces three pages share.

- `offer_form`: on Open needs (Who could cover, and Offer to volunteers), a program manager offers the
  shift to everyone qualified and free, or to people they pick. A lesson on the ski sheet goes only to the people
  on its Who could cover lists (checked off for it; offers.who_could_take's ski=). A volunteer spot goes out only
  with the volunteer team's yes (owner answer 1, Dec 22, 2026): the team's "Offer it to N volunteers" is its yes
  (store.Store.sign_off), and a program manager or Leadership asks the team to offer it instead (an ask,
  store.Store.ask_to_offer, which they can withdraw while it waits; roundup/signoffs.py).
- `pick_up`: on Home, the person asked sees "Pick it up" and "No thanks". Pick it up asks "Take this
  shift?" with Confirm and Decide later. Confirm checks it still needs someone (`still_needed_now`) and
  they're still free (`still_free`), then puts them on it (store.Store.take_offer). No thanks takes it off
  their list (store.Store.pass_offer); Decide later only closes the question, and the offer stays.
- `close_filled`: when a need is filled another way, the offers still open for it close ("Filled another
  way"), so nobody asked keeps a "Pick it up" for it. Called where a need gets filled: an offer taken here,
  someone who said they can't make it saying they can after all (views/answer.py), and drafts published on
  Assignments (views/assign.publish_drafts). Filled means with published plans only, as the people asked
  see it: a draft fills nothing until it's published.
- `mine`, `offer_line`, `withdraw_button`: what a manager offered and who took it (Home draws the list), and the
  volunteer spots they asked the volunteer team to offer, with where each ask stands.

Words stay plain: "Pick it up", "No thanks", "Taken", "Filled". No reason is asked for saying no.
"""
from __future__ import annotations

import contextlib
import html

import pandas as pd
import streamlit as st

from .. import away, icons, offers, planning, rules, signoffs, skicover, ui, words as words_mod
from .. import store as rstore
from . import answer

PICK = "_rb_pick_offer"      # the offer whose "Take this shift?" is showing
EVERYONE, CHOSEN = "Everyone free then", "People I pick"
# A program manager's or Leadership's offer of a volunteer spot waits for the volunteer team (rstore.needs_sign_off).
ASKED = "Asked the volunteer team to offer it. It's on their Home now; they decide whether it goes out."
# An ask's line on Home ("Shifts you offered", mine): its state there, and where it stands in signoffs' words.
ASK_STATES = {signoffs.WAITING: "asked", signoffs.SET_ASIDE: "set_aside", signoffs.DECLINED: "declined",
              signoffs.FILLED: "filled"}
ASK_PREFIX = "ask-"  # an ask's key among the offers on Home ("ask-<id>"), never an offer's
# What the offer pop-up just did for a volunteer spot, so it says it as one done line with its Withdraw beside it:
# {"event_id", "kind", "batch" (the offer just made) or "ask" (the ask's id), "n" (volunteers asked)}.
JUST = "_rb_offer_just"
ASKED_LINE = "Asked the volunteer team"


def offered_line(n: int) -> str:
    """The done line after offering a volunteer spot: 'Offered to 12 volunteers free then' (counted, never named)."""
    return f"Offered to {asked_words(n, 'volunteers')} free then"


def _name(ctx: ui.Context, staff_id: str) -> str:
    """First name and initial; "a volunteer" where volunteers aren't named; "someone" for an id Roundup
    doesn't know (never the raw id)."""
    if staff_id in ctx.volunteer_ids and not ctx.volunteer_names_ok:
        return "a volunteer"
    return ui.name_or_someone(ctx, staff_id)


def _title(ctx: ui.Context | None, ev) -> str:
    """A shift's title with its codes said in words ("Archery · Open Group", never "AR - Open Group"; ui.title_words):
    the pop-ups' headings, Withdraw, Shifts you offered, Pick it up and the change log's words."""
    named = ui.title_words(ev, ctx) if ctx is not None else words_mod.title(ev)
    return named or str(ev["title"])


# Where the Offer and Ask pop-ups keep their buttons (offer_form's `footer`): a footer that stays on screen at the
# pop-up's bottom, as Fill this booking's (rb_fill_footer).
FOOTER = "rb_offer_footer_"
FOOTER_CSS = """
[data-testid="stDialog"] div:has([class*="st-key-rb_offer_footer_"]) { overflow: visible !important; }
[data-testid="stDialog"] div:has(> [role="dialog"]):has([class*="st-key-rb_offer_footer_"]) { overflow: clip !important; }
[data-testid="stDialog"] section[role="dialog"]:has([class*="st-key-rb_offer_footer_"]):focus { outline: none; }
[data-testid="stDialog"] [data-testid="stLayoutWrapper"]:has(> [class*="st-key-rb_offer_footer_"]) { position: sticky;
  bottom: -2rem; z-index: 10; }
[data-testid="stDialog"] [class*="st-key-rb_offer_footer_"] { background: var(--rb-card, #fff);
  border-top: 1px solid var(--rb-border); padding: .45rem 0 2.3rem 0; margin: .3rem 0 -2rem 0; }
[data-testid="stDialog"] [class*="st-key-rb_offer_footer_"]:not(:has(button, a)) { border-top: 0; padding: 0; margin: 0; }
"""


def _foot(footer: bool, key: str):
    """The footer the pop-up's buttons go in (FOOTER), or nothing around them (`footer` False: the offer drawn inside
    another pop-up, Fill this booking or Who could cover, which keeps its own buttons at its bottom)."""
    if not footer:
        return contextlib.nullcontext()
    st.html(f"<style>{FOOTER_CSS}</style>")
    return st.container(key=f"{FOOTER}{ui.wkey(key)}")


def _when(ev) -> str:
    """'Sat Dec 19, 9:00 AM–12:00 PM'."""
    start = pd.Timestamp(ev["start"])
    span = "all day" if ev.get("all_day") else rules.fmt_range(ev["start"], ev["end"])
    return f"{start:%a %b} {start.day}, {span}"


def _stop(title) -> str:
    """A shift's title at the end of a sentence: one period, never two ("Ski lesson · G.S." ends in its own)."""
    title = str(title)
    return title if title.endswith((".", "!", "?")) else f"{title}."


def _say(ok: bool, msg: str, spot: tuple | None = None) -> None:
    answer.say(ok, msg, spot)


# ---------------------------------------------------------------------------
# A manager offers a shift (Open needs)
# ---------------------------------------------------------------------------
def asked_words(n: int, kind: str) -> str:
    """'6 volunteers' for a volunteer spot, '2 people' for anything else: the same noun wherever an offer is
    counted (the done line, Shifts you offered)."""
    return ui.plural(n, "volunteer") if kind == "volunteers" else ui.plural(n, "person", "people")


def _offer(store: rstore.Store, role: str, ev_id: str, kind: str, spots: int, everyone: list[str], key: str,
           words: str, title: str = "") -> None:
    """Offer it (a callback). The audit log keeps the shift with its time (`words`); the line said here names only
    the shift (`title`), since the line above the form gives its time."""
    pick = st.session_state.get(f"{key}-who") == CHOSEN and kind != "volunteers"
    ids = list(st.session_state.get(f"{key}-people") or []) if pick else everyone
    if not ids:
        _say(False, "Pick at least one person to offer it to.")
        return
    said = f"Offered {words} to {asked_words(len(ids), kind)}"
    try:
        if kind == "volunteers" and rstore.can(role, "sign_off"):  # the volunteer team's offer is its yes
            batch = store.sign_off(role, ev_id, ids, kind=kind, spots=spots, summary=said)
        else:
            batch = store.offer_shift(role, ev_id, kind, ids, spots=spots, summary=said)
    except rstore.NotAllowed as e:
        _say(False, str(e))
        return
    if not batch:
        _say(False, "Everyone picked has already been asked and hasn't answered yet.")
        return
    st.session_state.pop(f"{key}-people", None)
    if kind == "volunteers":  # the pop-up says it as one line with Withdraw beside it (offer_form)
        st.session_state[JUST] = {"event_id": str(ev_id), "kind": kind, "batch": str(batch), "n": len(ids)}
    _say(True, f"Offered {title or words} to {asked_words(len(ids), kind)}. It's at the top "
               "of their Home now; the first to confirm gets it.")


def _withdraw(store: rstore.Store, role: str, batch: str, words: str, spot: tuple | None = None) -> None:
    try:
        n = store.withdraw_offer(role, batch, summary=f"Withdrew the offer: {words}")
    except rstore.NotAllowed as e:
        _say(False, str(e), spot)
        return
    _say(True, f"Withdrew the offer for {words} ({ui.plural(n, 'person', 'people')} still asked).", spot)


def _ask_team(store: rstore.Store, role: str, ev_id: str, kind: str, spots: int, words: str) -> None:
    """A program manager or Leadership asks the volunteer team to offer a volunteer spot: it waits for their yes."""
    try:
        ask = store.ask_to_offer(role, ev_id, kind, spots=spots, summary=f"Asked the volunteer team to offer {words}")
    except rstore.NotAllowed as e:
        _say(False, str(e))
        return
    st.session_state[JUST] = {"event_id": str(ev_id), "kind": kind, "ask": int(ask)}  # offer_form's done line
    _say(True, ASKED)


def _withdraw_ask(store: rstore.Store, role: str, ask_id: int, words: str, spot: tuple | None = None) -> None:
    try:
        done = store.withdraw_ask(role, int(ask_id), summary=f"Withdrew the ask: {words}")
    except rstore.NotAllowed as e:
        _say(False, str(e), spot)
        return
    if not done:
        _say(False, "The volunteer team has already answered this ask, so there's nothing to withdraw.", spot)
        return
    _say(True, f"Withdrew the ask: {words}.", spot)


def _ask_form(ctx: ui.Context, ev, kind: str, count: int, key: str, words: str, fresh: list[str],
              out: bool, just: dict | None = None, footer: bool = False) -> None:
    """For a role whose volunteer offer waits for the volunteer team (rstore.needs_sign_off): where its ask stands,
    with Withdraw the ask while it waits, or one button that asks the team. Nothing to ask while the spot is out to
    volunteers already (`out`: its offer is said above). `footer`: the buttons in the pop-up's footer (_foot)."""
    role, eid = ctx.view.role, str(ev["event_id"])
    found = signoffs.rows(ctx.plans)
    found = found[(found["event_id"].astype(str) == eid) & (found["kind"] == kind)] if not found.empty else found
    today = ui.today(ctx)
    # An ask still waiting, or a suggestion the volunteer team set aside today (one set aside before today asked
    # nobody and waits for no one: asking makes it this role's ask).
    waiting = [r for r in found.to_dict("records") if r["state"] in signoffs.OPEN
               and (signoffs.asker(r) or signoffs.state(r, today) == signoffs.SET_ASIDE)]
    if waiting and just is not None and just.get("ask") == int(waiting[-1]["id"]):
        # Just asked: one done line, "✓ Asked the volunteer team", with Withdraw beside it.
        r = waiting[-1]
        able = rstore.may_withdraw_ask(role, signoffs.asker(r))
        with _foot(footer, key), st.container(horizontal=True, gap="small", vertical_alignment="center",
                                              key=f"rb_offer_done_{key}"):
            st.markdown(answer.done_html(True, ASKED_LINE), unsafe_allow_html=True, width="content")
            if able:
                ui.action_button("undo", "Withdraw", f"{key}-ask-wd", f"Withdraw the ask: {words}",
                                 on_click=_withdraw_ask, args=(ctx.store, role, int(r["id"]), words))
        return
    if waiting:
        r = waiting[-1]
        st.markdown(f"<div class='rb-note'>{icons.icon('waiting')}<span>"
                    f"{html.escape(signoffs.words({**r, 'state': signoffs.state(r, today)}))}</span></div>",
                    unsafe_allow_html=True)
        if rstore.may_withdraw_ask(role, signoffs.asker(r)):
            with _foot(footer, key):
                ui.action_button("undo", "Withdraw the ask", f"{key}-ask-wd", f"Withdraw the ask: {words}",
                                 on_click=_withdraw_ask, args=(ctx.store, role, int(r["id"]), words))
        return
    if out:
        return
    last = found.iloc[-1].to_dict() if not found.empty else None
    if last is not None and last["state"] == signoffs.DECLINED and signoffs.asker(last) == role:
        st.markdown(f"<div class='rb-note'>{icons.icon('block')}<span>{html.escape(signoffs.words(last))}"
                    "</span></div>", unsafe_allow_html=True)
    n = len(fresh)
    free = "No volunteers are" if not n else f"{ui.plural(n, 'volunteer')} {'is' if n == 1 else 'are'}"
    st.caption(f"{free} free then. The volunteer team decides which spots go out to volunteers.")
    k = f"{key}-ask"
    with _foot(footer, key):
        st.button(rstore.ASK_TEAM, key=k, type="primary", icon=":material/campaign:", on_click=_ask_team,
                  args=(ctx.store, role, eid, kind, max(1, int(count or 1)), words))
    ui.name_button(k, f"{rstore.ASK_TEAM}: {words}")


def offer_form(ctx: ui.Context, ev, kind: str, count: int, key: str, footer: bool = False) -> None:
    """Offer this open shift to everyone qualified and free then (the "Who could cover" checks), or to
    people the manager picks. Shows who has already been asked. A volunteer spot from a role that needs the
    volunteer team's yes is asked for instead (_ask_form). `footer`: the Offer or Ask pop-up's own form, its button
    kept in a footer that stays on screen at the pop-up's bottom (_foot)."""
    if ctx.store is None or not rstore.can_offer(ctx.view.role, kind):
        return
    if offers.is_draft(ev):
        st.caption("This is still a draft, and people only see what's published. Publish it on Assignments "
                   "first, then offer it.")
        return
    just = _just_here(ev, kind)  # a volunteer offer or ask just made here: said below, with its Withdraw
    if just is None:
        answer.show_done()
    role = ctx.view.role
    title = _title(ctx, ev)
    words = f"{title}, {_when(ev)}"
    volunteers = kind == "volunteers"
    ask = rstore.needs_sign_off(role, kind)
    pool = offers.who_could_take(ctx.snap.events, ctx.snap.staff, ev, kind, ctx.plans, ski=skicover.inputs(ctx.snap))
    already = set(offers.asked(ctx.plans, ev["event_id"], kind))
    fresh = [s for s in pool["staff_id"] if s not in already]
    names = dict(zip(pool["staff_id"], pool["name"]))
    out = False
    for b in offers.batches(ctx.plans):
        if b["event_id"] == str(ev["event_id"]) and b["kind"] == kind and b["state"] in ("open", "part"):
            out = True
            if just is not None and just.get("batch") == b["batch"]:
                with _foot(footer, key):
                    _offered_done(ctx, b, key, words, int(just.get("n") or len(b["asked"])))
                continue
            team = ask and b["state"] == "open" and b["offered_by_role"] != role  # the volunteer team's yes
            said = (signoffs.words({"state": signoffs.OFFERED}, len(b["asked"])) if team
                    else offers.status_words(b, lambda s: _name(ctx, s)))
            st.markdown(f"<div class='rb-note'>{icons.icon('promote')}<span>{html.escape(said)}</span></div>",
                        unsafe_allow_html=True)
            if b["open"] and rstore.may_withdraw_offer(role, kind, b["offered_by_role"]):
                ui.action_button("undo", "Withdraw the offer", ui.wkey("offer-wd", b["batch"]),
                                 f"Withdraw the offer: {words}", on_click=_withdraw,
                                 args=(ctx.store, role, b["batch"], words))
    if ask:
        _ask_form(ctx, ev, kind, count, key, words, fresh, out, just, footer=footer)
        return
    who = "volunteers" if volunteers else "people"
    if not fresh and not volunteers:
        from . import ski_cover
        cant = ski_cover.cant_words(ctx, ev)  # a ski lesson whose check-offs Roundup can't check
        if cant:
            st.caption(f"{cant} {ski_cover.OFFER_WORDS}")
            return
    if not fresh:
        st.caption(f"No one else to offer it to: everyone free then has been asked, or no {who} are free "
                   "without breaking a staff rule." if not volunteers else
                   "No other volunteers are free then (or all of them have been asked).")
        return
    spots = max(1, int(count or 1))
    st.caption(f"Offer it and it shows at the top of each {'volunteer' if volunteers else 'person'}'s Home, with "
               "one button to pick it up. The first "
               f"{'one' if spots == 1 else spots} to confirm {'gets' if spots == 1 else 'get'} it; they're put on "
               "it as if you'd assigned them, and the others see it as taken.")
    # Volunteers are never picked by name: a volunteer spot goes to every volunteer free then, as a count.
    choices = [EVERYONE] if volunteers else [EVERYONE, CHOSEN]
    pick = st.segmented_control("Offer it to", choices, default=EVERYONE, key=f"{key}-who", required=True) or EVERYONE
    if pick == CHOSEN and not volunteers:
        st.multiselect(f"Who to ask ({ui.plural(len(fresh), 'free person', 'free people')})" if not volunteers
                       else f"Which volunteers ({len(fresh)} free)", fresh, format_func=lambda s: names.get(s, s),
                       key=f"{key}-people", placeholder="Pick people")
        label = "Offer it to the people picked"
    else:
        label = f"Offer it to {ui.plural(len(fresh), 'volunteer' if volunteers else 'person', 'volunteers' if volunteers else 'people')}"
    k = f"{key}-go"
    with _foot(footer, key):
        st.button(label, key=k, type="primary", icon=":material/campaign:",
                  on_click=_offer, args=(ctx.store, ctx.view.role, str(ev["event_id"]), kind, spots, fresh, key,
                                         words, title))
    ui.name_button(k, f"{label}: {words}")


def _just_here(ev, kind: str) -> dict | None:
    """What the pop-up just did for this booking's volunteer spot (JUST), taken so it shows once, with the done line
    answer.say kept (said here in its place). None for anything else."""
    just = st.session_state.get(JUST)
    if not just or just.get("event_id") != str(ev["event_id"]) or just.get("kind") != kind:
        return None
    st.session_state.pop(JUST, None)
    st.session_state.pop(answer.DONE, None)
    return just


def _offered_done(ctx: ui.Context, b: dict, key: str, words: str, n: int) -> None:
    """The done line after offering a volunteer spot: '✓ Offered to 12 volunteers free then', with Withdraw beside
    it where this role may take it back (store.may_withdraw_offer)."""
    able = b["open"] and rstore.may_withdraw_offer(ctx.view.role, b["kind"], b["offered_by_role"])
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_offer_done_{key}"):
        st.markdown(answer.done_html(True, offered_line(n)), unsafe_allow_html=True, width="content")
        if able:
            ui.action_button("undo", "Withdraw", ui.wkey("offer-wd", b["batch"]), f"Withdraw the offer: {words}",
                             on_click=_withdraw, args=(ctx.store, ctx.view.role, b["batch"], words))


# ---------------------------------------------------------------------------
# The person asked picks it up (Home)
# ---------------------------------------------------------------------------
def _ask(offer_id: int) -> None:
    st.session_state[PICK] = int(offer_id)


def schedule_now(store: rstore.Store, mode: str, staff_id: str = "", event_id: str = ""):
    """What take_offer's re-checks (`still_free`, `still_needed_now`) read. They run inside the store's lock,
    where every other writer waits, so the work is done here, before it: the schedule loaded (from the cache,
    ui.load), Roundup's published plans and their fingerprint read as one picture (Store.reading), and, given the
    person picking it up and the shift, the rows that answer for it merged.

    Returns `now(event_id, person="")`: (the rows, the plans). Inside the lock it only asks the fingerprint:
    unchanged, what was merged here stands; changed (a write landed in between), it reads the plans again and
    merges only those rows. The rows: the shift, the bookings of `staff_id` and of `person` and any a published
    plan puts them on, and the time-off entries (away.mark reads them), each as the whole schedule's merge has
    it. Published plans only: the people asked see nothing else (only a staff member or a volunteer picks a shift
    up, and neither sees drafts)."""
    snap = ui.load(mode)[0]
    base, staff = snap.events, snap.staff
    ids = base["event_id"].astype(str) if not base.empty else None
    time_off = base["event_type"] == away.TIME_OFF if not base.empty else None

    def rows(eid: str, people: tuple[str, ...], plans: planning.Plans) -> pd.DataFrame:
        if base.empty:
            return planning.merge(base, plans, staff)
        keep = (ids == eid) | time_off
        a = plans.assignments
        for sid in people:
            put_on = set(a.loc[a["value"].astype(str) == sid, "event_id"].astype(str)) if not a.empty else ()
            keep = keep | planning.on_mask(base, sid) | ids.isin(put_on)
        return planning.merge(base[keep], plans, staff)

    with store.reading():
        seen = [store.fingerprint(), planning.Plans.from_store(store).published_only(), {}]

    def now(event_id: str, person: str = "") -> tuple[pd.DataFrame, planning.Plans]:
        fp = store.fingerprint()
        if fp != seen[0]:  # written since: the plans as they are now, and nothing merged before stands
            seen[:] = [fp, planning.Plans.from_store(store).published_only(), {}]
        key = (str(event_id), tuple(dict.fromkeys(str(p) for p in (staff_id, person) if p)))
        if key not in seen[2]:
            seen[2][key] = rows(*key, seen[1])
        return seen[2][key], seen[1]

    if event_id:
        now(event_id)
    return now


def still_free(store: rstore.Store, mode: str, now=None):
    """The re-check take_offer runs just before it writes: the schedule as it is now (other people may have
    changed it since the page was drawn), asked whether the person still has nothing else then. `now`: what
    `schedule_now` gave, shared with `still_needed_now`."""
    now = now or schedule_now(store, mode)

    def busy(staff_id: str, event_id: str) -> str:
        events, plans = now(event_id, staff_id)
        hit = events[events["event_id"].astype(str) == str(event_id)]
        return "" if hit.empty else offers.clash(events, plans, staff_id, hit.iloc[0])
    return busy


def _fresh(store: rstore.Store, mode: str, event_ids) -> dict[str, dict]:
    """These shifts as they are now, as the people asked see them: the snapshot with the store's published
    plans, as just written, laid over it. A draft fills nothing here (the people asked never see drafts, and
    a draft may never be published), so only a published assignment closes an offer. A cancelled or vanished
    shift is left out."""
    snap = ui.load(mode)[0]
    merged = planning.merge(snap.events, planning.Plans.from_store(store).published_only(), snap.staff)
    ids = {str(e) for e in event_ids}
    hit = merged[merged["event_id"].astype(str).isin(ids) & (merged["status"] != "cancelled")]
    return {str(e["event_id"]): e for e in hit.to_dict("records")}


def still_needed_now(store: rstore.Store, mode: str, now=None):
    """The other re-check take_offer runs before it writes: how many more of that kind the shift needs now,
    with published plans only (None: cancelled or gone). Filled another way since it was offered (published),
    the offer closes for everyone asked and the person is told so; a draft leaves it open. `now`: what
    `schedule_now` gave, shared with `still_free`."""
    now = now or schedule_now(store, mode)

    def needed(event_id: str, kind: str) -> int | None:
        events, _ = now(event_id)
        hit = events[(events["event_id"].astype(str) == str(event_id)) & (events["status"] != "cancelled")]
        return None if hit.empty else offers.still_needed(hit.to_dict("records")[0], kind)
    return needed


def close_filled(store: rstore.Store | None, role: str, mode: str, event_ids=None) -> int:
    """Close the offers still open for needs filled another way since (someone put on it with a published
    assignment, or back on it), so nobody asked keeps a "Pick it up" for them: each says "Filled another
    way". A draft closes nothing. `event_ids` limits it to those shifts. Returns how many people's offers
    closed. An ask still waiting for the volunteer team (or set aside) for a need filled since is marked filled
    too (store.close_filled_offers), so it leaves the team's list and the asker reads "Filled another way"."""
    if store is None:
        return 0
    df = store.rows("shift_offers", status=rstore.OFFER_OPEN)
    pairs = [] if df.empty else [(str(e), str(k)) for e, k in df[["event_id", "kind"]].itertuples(index=False)]
    asks = store.rows("offer_asks")
    if not asks.empty:
        waiting = asks[asks["state"].isin(signoffs.OPEN)]
        pairs += [(str(e), str(k)) for e, k in waiting[["event_id", "kind"]].itertuples(index=False)]
    if event_ids is not None:
        wanted = {str(e) for e in event_ids}
        pairs = [p for p in pairs if p[0] in wanted]
    pairs = list(dict.fromkeys(pairs))
    if not pairs:
        return 0
    now = _fresh(store, mode, {e for e, _ in pairs})
    closed = 0
    for eid, kind in pairs:
        ev = now.get(str(eid))
        if ev is not None and not offers.still_needed(ev, kind):
            closed += store.close_filled_offers(role, str(eid), kind,
                                                f"Closed the offer of {_title(None, ev)}: it was filled another way")
    return closed


TAKE_WORDS = {
    rstore.TAKE_TAKEN: "Sorry, someone else just took {w}.",
    rstore.TAKE_FILLED: "Sorry, {w} was filled another way, so it doesn't need anyone now.",
    rstore.TAKE_WITHDRAWN: "Sorry, you're no longer asked to take {w}: the offer was taken back.",
    rstore.TAKE_ANSWERED: "You've already answered this offer: {w}.",
    rstore.TAKE_CANCELLED: "Sorry, {w} isn't on the schedule any more.",
}


def _take(store: rstore.Store, role: str, own: str, offer_id: int, words: str, who: str, mode: str,
          event_id: str = "", spot: tuple | None = None, title: str = "") -> None:
    """Confirm (a callback): put them on it after the re-check. The audit log keeps the shift with its time
    (`words`); "It's yours" names only the shift (`title`): the row it answers in gives the time already."""
    st.session_state.pop(PICK, None)
    now = schedule_now(store, mode, own, event_id)  # before take_offer takes the store's lock
    try:
        got = store.take_offer(role, own, offer_id, what=words, who=who, busy=still_free(store, mode, now),
                               needed=still_needed_now(store, mode, now))
    except rstore.NotFree as e:
        _say(False, f"You can't take {words}: {e}. Nothing was changed, and the offer stays open.", spot)
        return
    except rstore.NotAllowed as e:
        _say(False, str(e), spot)
        return
    ok = got == rstore.TAKE_OK
    if ok and event_id:
        close_filled(store, role, mode, [event_id])  # any other offer for what this person now fills
    _say(ok, f"It's yours: {_stop(title or words)} It's on your schedule, confirmed." if ok else
         TAKE_WORDS.get(got, "Sorry, {w} can't be picked up now.").format(w=words), spot)


def _pass(store: rstore.Store, role: str, own: str, offer_id: int, words: str, who: str, mode: str = "",
          event_id: str = "", spot: tuple | None = None) -> None:
    st.session_state.pop(PICK, None)
    try:
        store.pass_offer(role, own, offer_id, what=words, who=who)
    except rstore.NotAllowed as e:
        _say(False, str(e), spot)
        return
    _say(True, f"Got it: no thanks. {words} is off your list.", spot)


def _later() -> None:
    st.session_state.pop(PICK, None)


def pick_up(ctx: ui.Context, t, key: str, spot: tuple | None = None) -> None:
    """The person asked: "Pick it up" and "No thanks". Pick it up asks "Take this shift?" with Confirm and
    Decide later (which closes the question and keeps the offer); No thanks takes it off their list. What
    they did then shows in this row's place (`spot`, answer.take_done)."""
    if ctx.store is None or not t.event_ids or t.event_ids[0] not in ctx.by_id:
        return
    ev = ctx.by_id[t.event_ids[0]]
    title = _title(ctx, ev)
    words = f"{title}, {_when(ev)}"
    who = _name(ctx, t.staff_id)
    who = who[:1].upper() + who[1:]  # it starts a sentence in the change log
    args = (ctx.store, ctx.view.role, ctx.view.staff_id, t.offer_id, words, who, ctx.snap.mode, str(ev["event_id"]),
            spot)
    if st.session_state.get(PICK) == t.offer_id:
        st.markdown("<strong>Take this shift?</strong>", unsafe_allow_html=True, width="content")
        ui.action_button("confirm", "Confirm", f"{key}-take", f"Confirm: take {words}", on_click=_take, args=args,
                         kwargs={"title": title})
        ui.action_button("later", "Decide later", f"{key}-later", f"Decide later: {words}", on_click=_later,
                         help="Closes this without answering. The offer stays on your list.")
        return
    ui.action_button("pick_up", "Pick it up", f"{key}-pick", f"Pick it up: {words}", on_click=_ask,
                     args=(t.offer_id,))
    ui.action_button("decline", "No thanks", f"{key}-pass", f"No thanks: {words}", on_click=_pass, args=args,
                     help="Takes it off your list. Nobody asks why.")


# ---------------------------------------------------------------------------
# What a manager offered, and who took it (drawn on Home: views/home.py)
# ---------------------------------------------------------------------------
def mine(ctx: ui.Context) -> list[tuple[dict, dict]]:
    """(offer, event) for the shifts this role offered that haven't happened yet, in the manager's programs,
    newest first; withdrawn ones left out. One still open for a need filled another way since says so
    ("filled"), with nothing left to withdraw. Filled means as the people asked see the shift (published
    plans only, as take_offer re-checks it): the manager's own draft for it leaves the offer open, and
    Withdraw with it."""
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
    asked = _asks(ctx, now, scoped)
    if asked:  # newest first, the asks among the offers (a sort that keeps the offers' own order among them)
        found = sorted(found + asked, key=lambda x: str(x[0].get("created_at") or ""), reverse=True)
    # The manager sees drafts; the people asked don't. A shift with no draft on it reads the same for both,
    # so the published copy is worked out only for the shifts a draft changes.
    waits = ("open", "part", "asked", "set_aside")
    drafted = {b["event_id"] for b, ev in found if b["state"] in waits and planning.is_draft(ev)}
    published = _fresh(ctx.store, ctx.snap.mode, drafted) if drafted else {}
    out = []
    for b, ev in found:
        seen = published.get(b["event_id"]) if b["event_id"] in drafted else ev
        if b["state"] in waits and seen is not None and not offers.still_needed(seen, b["kind"]):
            b = {**b, "state": "filled", "open": []}
        out.append((b, ev))
    return out


def _asks(ctx: ui.Context, now: pd.Timestamp, scoped: set | None) -> list[tuple[dict, dict]]:
    """(entry, event) for the volunteer spots this role asked the volunteer team to offer (roundup/signoffs.py),
    for bookings that haven't ended; withdrawn ones left out. Once the team said yes, the entry is the team's
    offer (offers.batches) with "ask" added: where it stands, and no Withdraw (the team owns what went out).
    Otherwise an entry of its own, keyed "ask-<id>", in the state signoffs gives it today ("asked", "set_aside",
    "declined", "filled"), with Withdraw ("open") while it waits."""
    role = ctx.view.role
    mine_ = signoffs.asks_by(ctx.plans, role)
    if mine_.empty:
        return []
    today = pd.Timestamp(now).date()
    by_batch = {b["batch"]: b for b in offers.batches(ctx.plans)}
    out, seen = [], set()
    for r in sorted(mine_.to_dict("records"), key=lambda r: int(r["id"]), reverse=True):  # newest first
        eid = str(r["event_id"])
        ev = ctx.by_id.get(eid)
        if (r["state"] == signoffs.WITHDRAWN or ev is None or pd.Timestamp(ev["end"]) <= now
                or (scoped is not None and eid not in scoped)):
            continue
        state = signoffs.state(r, today)
        if state == signoffs.OFFERED:
            b = by_batch.get(str(r.get("batch") or ""))
            if b is None or b["batch"] in seen:
                continue
            seen.add(b["batch"])
            keep = b["open"] if rstore.may_withdraw_offer(role, b["kind"], b["offered_by_role"]) else []
            out.append(({**b, "ask": int(r["id"]), "open": keep}, ev))
            continue
        out.append(({"ask": int(r["id"]), "batch": f"{ASK_PREFIX}{int(r['id'])}", "event_id": eid,
                     "kind": str(r["kind"]), "state": ASK_STATES.get(state, "asked"),
                     "open": [int(r["id"])] if state in signoffs.OPEN else [], "offered_by_role": role,
                     "spots": int(r.get("spots") or 1), "asked": [], "taken": [], "passed": [],
                     "created_at": str(r.get("created_at") or "")}, ev))
    return out


def _is_ask(b: dict) -> bool:
    """An ask that hasn't gone out (mine's own entry), never an offer."""
    return str(b.get("batch") or "").startswith(ASK_PREFIX) and b.get("ask") is not None


def withdraw_button(ctx: ui.Context, b: dict, ev, key: str, spot: tuple | None = None) -> None:
    """"Withdraw": take back an offer for the people still asked, or an ask the volunteer team hasn't answered.
    What it did shows in the row's place. Nothing on an offer this role can't take back (the volunteer team's,
    shown to the program manager who asked for it)."""
    title = _title(ctx, ev)
    words = f"{title}, {_when(ev)}"
    if _is_ask(b):
        if not rstore.may_withdraw_ask(ctx.view.role, b.get("offered_by_role") or ""):
            return  # never a button the store would refuse
        ui.action_button("undo", "Withdraw", key, f"Withdraw the ask: {title}", on_click=_withdraw_ask,
                         args=(ctx.store, ctx.view.role, int(b["ask"]), words, spot))
        return
    if not rstore.may_withdraw_offer(ctx.view.role, b["kind"], b.get("offered_by_role") or ""):
        return
    ui.action_button("undo", "Withdraw", key, f"Withdraw the offer: {title}", on_click=_withdraw,
                     args=(ctx.store, ctx.view.role, b["batch"], words, spot))


def _state_words(ctx: ui.Context, b: dict) -> str:
    """Where an offer or an ask stands, in words (offers.status_words; signoffs.words for an ask). An ask the
    volunteer team said yes to reads as their offer: "Offered to 4 volunteers by the volunteer team · waiting"."""
    if _is_ask(b):
        back = {v: k for k, v in ASK_STATES.items()}
        return signoffs.words({"state": back.get(b["state"], signoffs.WAITING)})
    said = offers.status_words(b, lambda s: _name(ctx, s))
    if b.get("ask") is not None and b["state"] == "open":  # out to volunteers, with what's happened since
        return " · ".join([signoffs.words({"state": signoffs.OFFERED}, len(b.get("asked") or [])),
                           *said.split(" · ")[1:]])
    if b.get("ask") is not None and b["state"] == "withdrawn":
        return "Withdrawn by the volunteer team"
    return said


def offer_line(ctx: ui.Context, b: dict, ev, note: str = "") -> str:
    """The row's HTML: the shift, when, what it needs and where the offer (or the ask) stands. `note` (HTML) is a
    line under them: why a Withdraw didn't go through. Lines wrap where they read well (ui.soft_breaks)."""
    state = _state_words(ctx, b)
    icon = {"taken": "ok", "filled": "ok", "open": "waiting", "part": "waiting", "asked": "waiting",
            "set_aside": "waiting", "declined": "block", "withdrawn": "block"}.get(b["state"], "warning")
    return (f"<div class='rb-todo'>{icons.icon(icon)}<div class='rb-todo-text'>"
            f"<div class='rb-todo-title'>{ui.soft_breaks(html.escape(_title(ctx, ev)))}</div>"
            f"<div class='rb-todo-meta'>{ui.soft_breaks(html.escape(_when(ev)))} · "
            f"{html.escape(offers.NEED_WORDS.get(b['kind'], ''))} · "
            f"<span class='rb-todo-when'>{html.escape(state)}</span></div>{note}</div></div>")
