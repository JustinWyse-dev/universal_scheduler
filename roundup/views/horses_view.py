"""Program schedules > Equestrian > Horses: one row per horse on the roster (planning.roster: only horses on it are
named as horses), its week's lessons as a short bar against its limit ("9 of 12 lessons this week · at most 4 a day",
planning.horse_limits) and its state with dates: "Working", "Resting until Thu Dec 24", "Farrier Tue Dec 22", "Vet Mon
Dec 28", "Out of work from Jan 4", "Retired" (planning.horse_out and the store's horse_unavailable blocks; a state's
words, never a medical detail). Marking a horse out happens here (it was Assignments' Horses tab): "Mark Bramble
out" with From, To and one of store.HORSE_REASONS, and "Back to work" on each block from the day shown on, the same
store calls Assignments made (ctx.store.add / remove on horse_unavailable, right "horses"). Adding a horse or
changing its limits is here too. Rows saved with the older reasons read in the new words (reason_words). On a phone
each horse is a card.

render(ctx, day): `day` is the day shown (the week is the one it falls in). The horses-by-day board of their lessons
stays under it (programs._eq_horses). Tests: tests/test_horses_view.py.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import planning, rules, ui
from ..store import HORSE_REASONS, NotAllowed

WORKING = "Working"
RETIRED = "Retired"
# Older words a saved row may hold, said as today's (store.HORSE_REASONS).
OLD_REASONS = {"Rest day": "Resting", "Vet or farrier": "Vet", "Retiring": "Out of work"}
AHEAD_DAYS = 14  # a block that starts within this many days is said beside "Working"
NOTE = "horses-tab"  # where the Add a horse form's line is said (assign.note)

CSS = """<style>
[class*="st-key-rb_horse_"] { border-bottom:1px solid var(--rb-border); padding:.35rem 0; }
/* Streamlit pulls a markdown block up by a paragraph's margin (-1rem): these paragraphs have none, so the words
   stay inside their row, never on its rule. */
[class*="st-key-rb_horse_"] [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"] { margin-bottom:0; }
p.rb-horse-name { margin:0; font-weight:700; color:var(--rb-ink); }
p.rb-horse-line { margin:.1rem 0 0 0; color:var(--rb-ink); line-height:1.5; }
p.rb-horse-state { margin:.1rem 0 .2rem 0; color:var(--rb-ink); line-height:1.5; }
.rb-horse-bar { display:inline-block; vertical-align:middle; width:6rem; height:.55rem; border-radius:3px;
  border:1px solid var(--rb-border); background:var(--rb-surface); margin-right:.45rem; overflow:hidden; }
.rb-horse-bar > span { display:block; height:100%; background:var(--rb-heading); }
.rb-horse-bar.rb-horse-over { border-color:var(--st-needs-border); }
.rb-horse-out { font-weight:700; }
@media (max-width: 640px) {
  [class*="st-key-rb_horse_"] { border:1px solid var(--rb-border); border-radius:8px; padding:.5rem .7rem;
    margin-bottom:.5rem; }
}
</style>"""


def reason_words(reason: str) -> str:
    """A block's reason as Roundup says it now: 'Rest day' -> 'Resting', 'Vet or farrier' -> 'Vet', 'Retiring' -> 'Out
    of work'; today's words unchanged."""
    reason = str(reason or "").strip()
    return OLD_REASONS.get(reason, reason) or "Out"


def _d(value) -> date:
    return pd.Timestamp(str(value)[:10]).date()


def _day(d: date) -> str:
    return f"{d:%a %b} {d.day}"


def blocks_for(plans, horse: str, day: date) -> list[dict]:
    """The horse's out-of-work blocks that end on `day` or later, soonest first (id, first, last, reason in words)."""
    blocks = plans.horse_unavailable
    if blocks is None or blocks.empty:
        return []
    found = []
    for b in blocks[blocks["horse"] == horse].to_dict("records"):
        first, last = _d(b["first_day"]), _d(b["last_day"])
        if last >= day:
            found.append({"id": int(b["id"]) if pd.notna(b.get("id")) else None, "first": first, "last": last,
                          "reason": reason_words(b["reason"])})
    return sorted(found, key=lambda b: (b["first"], b["last"]))


def block_words(b: dict, day: date) -> str:
    """One block in words: 'Farrier Tue Dec 22' (one day), 'Resting until Thu Dec 24' (it has started), 'Out of work
    from Jan 4' (it starts later), 'Other Mon Dec 28'."""
    if b["first"] == b["last"]:
        return f"{b['reason']} {_day(b['first'])}"
    if b["first"] <= day:
        return f"{b['reason']} until {_day(b['last'])}"
    return f"{b['reason']} from {b['first']:%b} {b['first'].day}"


def state_words(plans, horse: str, status: str, day: date) -> str:
    """The horse's state on `day`: 'Retired', the block it is in ('Vet Mon Dec 28', 'Resting until Thu Dec 24'), or
    'Working', with the next block within AHEAD_DAYS beside it ('Working · Out of work from Jan 4')."""
    if status == "retired":
        return RETIRED
    blocks = blocks_for(plans, horse, day)
    now = next((b for b in blocks if b["first"] <= day <= b["last"]), None)
    if now is not None:
        return block_words(now, day)
    soon = next((b for b in blocks if b["first"] <= day + timedelta(days=AHEAD_DAYS)), None)
    return WORKING + (f" · {block_words(soon, day)}" if soon else "")


def week_lessons(events: pd.DataFrame, day: date) -> dict[str, int]:
    """Lessons each horse is in during the week of `day` (Monday to Sunday), nothing cancelled."""
    first = rules.week_start(day)
    act = rules.active(ui.in_range(events, first, first + timedelta(days=6)))
    counts: dict[str, int] = {}
    for hs in act["equipment"] if not act.empty else []:
        for h in hs:
            counts[h] = counts.get(h, 0) + 1
    return counts


def load_words(n: int, daily, weekly) -> str:
    """'9 of 12 lessons this week · at most 4 a day', '14 of 12 lessons this week, over its limit · at most 4 a day'."""
    week = f"{n} of {int(weekly)} lessons this week" if weekly else f"{ui.plural(n, 'lesson')} this week"
    if weekly and n > int(weekly):
        week += ", over its limit"
    return week + (f" · at most {int(daily)} a day" if daily else "")


def bar_html(n: int, weekly) -> str:
    """The week's lessons against the weekly limit: a short navy bar (an orange outline once over it), hidden from
    screen readers (the words say it)."""
    if not weekly:
        return ""
    width = min(100, round(100 * n / max(1, int(weekly))))
    over = " rb-horse-over" if n > int(weekly) else ""
    return f"<span class='rb-horse-bar{over}' aria-hidden='true'><span style='width:{width}%'></span></span>"


# ---------------------------------------------------------------------------
# Writes: the same store calls Assignments' Horses tab made
# ---------------------------------------------------------------------------
def _key(horse: str, part: str) -> str:
    return ui.wkey("horse", part, horse)


def _mark_out(ctx: ui.Context, horse: str, drawn: tuple) -> None:
    """Mark a horse out (a callback): the choices as they are at the click; said in the horse's row."""
    from .assign import note
    ss = st.session_state
    first, last, why = (ss.get(_key(horse, k), v) for k, v in zip(("from", "to", "why"), drawn))
    if last < first:
        first, last = last, first
    where = _key(horse, "said")
    try:
        ctx.store.add("horse_unavailable", ctx.view.role, f"{horse} out {first} – {last} ({why})",
                      horse=horse, first_day=first, last_day=last, reason=why, created_by_role=ctx.view.role)
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    span = _day(first) + (f" – {_day(last)}" if last != first else "")
    note(f"{horse} marked out ({why.lower()}, {span}). Any lesson booked on {horse} then shows as a conflict.", where)


def _back(ctx: ui.Context, block_id: int, horse: str, span: str) -> None:
    """Back to work (a callback): removes the block; said in the horse's row."""
    from .assign import note
    where = _key(horse, "said")
    try:
        ctx.store.remove("horse_unavailable", block_id, ctx.view.role, f"{horse} back to work ({span})")
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    note(f"{horse} is back to work.", where)


def _save_horse(ctx: ui.Context, pick: str, drawn: tuple) -> None:
    """Add a horse or change its limits (a callback), as Assignments did: said under the button."""
    from .assign import note
    ss = st.session_state
    pick = ss.get("horses_edit_pick", pick)
    name, daily, weekly, retired = drawn
    name = str(ss.get("horses_edit_name") or name or "").strip() if pick == "A new horse" else pick
    if not name:
        note("Give the horse a name first.", NOTE, ok=False)
        return
    daily, weekly = ss.get(f"horses_edit_d-{pick}", daily), ss.get(f"horses_edit_w-{pick}", weekly)
    retired = ss.get(f"horses_edit_r-{pick}", retired)
    rec = ctx.plans.horses[ctx.plans.horses["name"] == pick] if not ctx.plans.horses.empty else pd.DataFrame()
    status = "retired" if retired else "active"
    try:
        if rec.empty:
            ctx.store.add("horses", ctx.view.role, f"Horse {name}: {daily} a day, {weekly} a week, {status}",
                          name=name, status=status, daily_limit=int(daily), weekly_limit=int(weekly))
        else:
            ctx.store.update("horses", int(rec.iloc[0]["id"]), ctx.view.role,
                             f"Horse {name}: {daily} a day, {weekly} a week, {status}",
                             status=status, daily_limit=int(daily), weekly_limit=int(weekly))
    except NotAllowed as e:
        note(str(e), NOTE, ok=False)
        return
    note(f"Saved {name}.", NOTE)


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
def _mark_out_form(ctx: ui.Context, horse: str, day: date) -> None:
    """"Mark out" in the horse's row: From, To and why, in a pop-over."""
    with st.popover("Mark out", icon=":material/block:", key=_key(horse, "pop")):
        first = st.date_input("From", value=day, key=_key(horse, "from"), format="MM/DD/YYYY")
        last = st.date_input("To", value=max(first, day), min_value=first, key=_key(horse, "to"), format="MM/DD/YYYY")
        why = st.selectbox("Why", HORSE_REASONS, key=_key(horse, "why"))
        k = _key(horse, "go")
        st.button(f"Mark {horse} out", key=k, type="primary", icon=":material/block:", on_click=_mark_out,
                  args=(ctx, horse, (first, last, why)))
    ui.name_button(_key(horse, "pop"), f"Mark {horse} out")


def _row(ctx: ui.Context, r: dict, day: date, n: int, may: bool) -> None:
    from .assign import show_done
    horse = r["name"]
    daily, weekly = r["daily_limit"], r["weekly_limit"]
    daily = int(daily) if daily is not None and pd.notna(daily) else None
    weekly = int(weekly) if weekly is not None and pd.notna(weekly) else None
    state = state_words(ctx.plans, horse, r["status"], day)
    out = state != WORKING and not state.startswith(WORKING + " ·")
    blocks = blocks_for(ctx.plans, horse, day) if r["status"] != "retired" else []
    with st.container(key=f"rb_horse_{ui.wkey(horse)}"):
        left, right = st.columns([4, 1.3], vertical_alignment="center", gap="small")
        with left:
            st.markdown(f"<p class='rb-horse-name'>{html.escape(horse)}</p>"
                        f"<p class='rb-horse-line'>{bar_html(n, weekly)}"
                        f"{html.escape(ui.keep_together(load_words(n, daily, weekly)))}</p>"
                        f"<p class='rb-horse-state'><span class='{'rb-horse-out' if out else ''}'>"
                        f"{html.escape(ui.keep_together(state))}</span></p>", unsafe_allow_html=True)
            for b in blocks:
                said = block_words(b, day)
                span = _day(b["first"]) + (f" – {_day(b['last'])}" if b["last"] != b["first"] else "")
                if may and b["id"] is not None:  # each block from today on can be taken back
                    k = _key(horse, f"back-{b['id']}")
                    st.button(f"Back to work · {said}", key=k, type="tertiary", icon=":material/undo:",
                              on_click=_back, args=(ctx, b["id"], horse, span))
                    ui.name_button(k, f"Back to work: {horse}, {span}")
                elif said not in state:  # read only: the blocks the state line doesn't already say
                    st.markdown(f"<p class='rb-horse-line'>{html.escape(ui.keep_together(said))}</p>",
                                unsafe_allow_html=True)
            show_done(_key(horse, "said"))
        with right:
            if may and r["status"] != "retired":
                _mark_out_form(ctx, horse, day)


def _edit_form(ctx: ui.Context, roster: pd.DataFrame) -> None:
    """Add a horse, or change one's limits or retire it (moved here from Assignments)."""
    from .assign import show_done
    names = list(roster["name"]) if not roster.empty else []
    with st.expander("Add a horse, or change limits", icon=":material/edit:"):
        c1, c2, c3, c4 = st.columns([1.5, 1, 1, 1])
        pick = c1.selectbox("Horse", ["A new horse", *names], key="horses_edit_pick")
        name = pick
        if pick == "A new horse":
            name = c1.text_input("Name", key="horses_edit_name", max_chars=40).strip()
        d_rule, w_rule = planning.default_horse_limits()  # the rule's (Conflicts > Rules can change them)
        daily0, weekly0 = planning.horse_limits(ctx.plans, pick) if pick != "A new horse" else (d_rule, w_rule)
        daily = c2.number_input("Lessons a day", 1, 8, int(daily0 or d_rule), key=f"horses_edit_d-{pick}")
        weekly = c3.number_input("Lessons a week", 1, 40, int(weekly0 or w_rule), key=f"horses_edit_w-{pick}")
        rec = ctx.plans.horses[ctx.plans.horses["name"] == pick] if not ctx.plans.horses.empty else pd.DataFrame()
        retired = c4.toggle("Retired", value=bool(not rec.empty and rec.iloc[0]["status"] == "retired"),
                            key=f"horses_edit_r-{pick}", disabled=pick == "A new horse")
        st.button("Save", key="horses_edit_go", type="primary", disabled=not name, on_click=_save_horse,
                  args=(ctx, pick, (name, daily, weekly, retired)))
        show_done(NOTE)


def render(ctx: ui.Context, day: date) -> None:
    """The Horses tab's own part: a row per horse on the roster, with its week, its state and Mark out (and Back to
    work) for a role with the "horses" right, then Add a horse."""
    st.html(CSS)
    roster = planning.roster(ctx.plans, ctx.snap.resources)
    monday = rules.week_start(day)
    ui.section(f"Horses, week of {_day(monday)}")
    if roster.empty:
        st.info("No horses yet: they come from the Equestrian session sheet, or are added in Roundup.")
    else:
        counts = week_lessons(ctx.snap.events, day)
        may = ctx.store is not None and ctx.can("horses")
        for r in roster.to_dict("records"):
            _row(ctx, r, day, counts.get(r["name"], 0), may)
        st.caption(f"States on {_day(day)}. Limits are lessons a day and a week (still to be confirmed with the "
                   "Equestrian team): over a limit shows as one to check on Conflicts, and a horse booked while out "
                   "as a conflict. A horse that is out is never offered for a lesson.")
    if ctx.store is not None and ctx.can("horses"):
        _edit_form(ctx, roster)
