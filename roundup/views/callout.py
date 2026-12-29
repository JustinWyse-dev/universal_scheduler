"""Someone called out, in a few clicks: who works today first, one button, the best fits, one Undo.

A program manager (or Leadership) picks who called out (picker: the staff working today first, soonest first, each
"Indy T. · Recreation · 10:30 AM" on Utah's clock, then My programs, then everyone; never a volunteer) and the days
they'll miss (From and To open on today; never a day before today). Under them, their day (day_panel.person_panel
for the first day, later days' shifts in lines) and one button, "Mark Indy T. out of 4 shifts": "can't make it" for
each at once (store.decline_shifts: no reason and no note), with "Also add time off for these days" if ticked (all
day; approved at once for someone in My programs, else asked for), both in one store batch (Store.batch, when the
store has it). The done line says it once where the button was, its counts the cover plan's own lists (plan_of):
"Marked Indy T. out of 4 shifts · 3 need someone · 1 still has someone", with Undo (Store.undo_batch: every answer
and the time off that click added).

The cover plan: a row per shift that needs someone, soonest first ("✕ No instructor" in red, or "! Needs staff"),
where offering it stands, its best fit as Home's Fix first draws it (home_rail._fit: fixes.rank_people's one order;
a ski sheet lesson only people checked off for it), Assign (the check under the name, fill.confirm_under) and Other
choices (fill.open_fill), and everyone else free then; one quiet line for the shifts that still have someone.
"Assign all N best fits" (two or more) opens a review in place: one line each, judged together (planning.Trial),
what would break a rule saved as a draft; Publish all or Save all as drafts write one batch, with Undo.

Reached from Open needs, Details' "Mark Pat E. out" and Home by the roles that assign; app.py keeps it closed to
the rest. Volunteers are never listed: the volunteer team covers their spots.

Also here, for everyone else: "I can take this" (a staff member free for an open shift) and "I can help" (a
volunteer, on a volunteer spot), hand_up. Each is a row in store table help_offers with nothing written in it
(no note, no reason), which tells the program managers (or the volunteer team) on Home's To do (todo.py).
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import config as C
from .. import fixes, icons, planning, readiness, rules, skicover, ui
from .. import help as page_help
from .. import needs as needs_mod
from .. import people as people_mod
from .. import store as rstore
from ..store import NotAllowed
from . import answer, assign

PAGE = "callout"
WHO, FROM, TO, OFF = "callout_who", "callout_from", "callout_to", "callout_off"
SAID = "callout-said"   # where "Mark them out" says what it did (assign.note)
MARKED = "callout-marked"  # what Mark them out just did, its plan worked out on the run its click starts (_frozen_plan)
STAFFING = ("instructor", "staff")

CHECKED_OFF = "checked off for it"  # who a ski sheet lesson's list holds ("2 people checked off for it are free then")


# ---------------------------------------------------------------------------
# Words and lists (no Streamlit)
# ---------------------------------------------------------------------------
def people_list(ctx: ui.Context) -> dict[str, str]:
    """{staff id: "Pat Ember"} for everyone on staff (never a volunteer: the volunteer team covers their spots),
    the viewer's own programs first, then by name. A name two people share says whose program it is too ("Pat
    Ember · Recreation"); otherwise the name alone, so it fits the box at any text size."""
    staff = ctx.snap.staff
    if staff is None or staff.empty:
        return {}
    staff = staff[staff["role"] != "volunteer"]
    mine = set(ctx.view.programs or [])
    rows = sorted(staff.to_dict("records"), key=lambda p: (p["department"] not in mine, str(p["name"])))
    twice = {n for n, k in pd.Series([str(p["name"]) for p in rows]).value_counts().items() if k > 1}
    return {p["staff_id"]: " · ".join(x for x in (str(p["name"]), str(p["department"] or "") if str(p["name"]) in
                                                  twice else "") if x and x != C.UNASSIGNED) for p in rows}


def shifts(ctx: ui.Context, staff_id: str, days: list[date], now: datetime) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(on, off): the bookings this person is on in these days and hasn't finished yet, and the ones they're
    already off then (they said they can't make it, or were marked out here), each soonest first."""
    on = assign.booked_in(ctx, staff_id, days)
    on = on[on["end"] > pd.Timestamp(now)] if not on.empty else on
    evs = ctx.snap.events
    if evs.empty or not days:
        return on, evs.iloc[0:0]
    act = rules.active(ui.in_range(evs, days[0], days[-1]))
    tag = f"{planning.DECLINED_TAG}:{staff_id}"
    off = act[act["tags"].apply(lambda t: tag in t).astype(bool) & (act["end"] > pd.Timestamp(now))]
    return on, off.sort_values("start")


def mark_label(ctx: ui.Context, staff_id: str, n: int) -> str:
    """The one button's words: 'Mark Indy T. out of 4 shifts'."""
    return f"Mark {ui.name_or_someone(ctx, staff_id)} out of {ui.plural(n, 'shift')}"


def staffing_need(ev) -> str:
    """The person a booking still needs ("instructor" or "staff"), or "" when it has them."""
    return next((k for k, _, _ in needs_mod.needs_of(ev) if k in STAFFING), "")


def marked_words(who: str, need: int, covered: int = 0, off_days: int = 0, spare: int = 0,
                 outside: bool = False) -> str:
    """What Mark them out says it did, in one line, counted as the cover plan under it lists the shifts (plan_of):
    `need` now need someone (a row each), `covered` still have someone on them, `spare` need nobody else (nobody is
    left on them, and none was needed: a meeting). "Marked Pat E. out of 4 shifts · 2 need someone · 2 still have
    someone". With time off, how many days of it, added or asked for."""
    parts = [f"Marked {who} out of {ui.plural(need + covered + spare, 'shift')}"]
    if need:
        parts.append(f"{need} {'needs' if need == 1 else 'need'} someone")
    if covered:
        parts.append(f"{covered} still {'has' if covered == 1 else 'have'} someone")
    if spare:
        parts.append(f"{spare} {'needs' if spare == 1 else 'need'} nobody else")
    said = " · ".join(parts)
    return said + (f" · {assign.time_off_done(not outside, off_days, outside)}" if off_days else "")


def marked_counts(ctx: ui.Context, event_ids) -> tuple[int, int, int]:
    """(need, covered, spare) for marked_words: how many of these shifts each list of the cover plan holds
    (plan_of), so the done line and the plan never disagree."""
    found = plan_of(ctx, event_ids)
    return len(found["need"]), len(found["covered"]), len(found["spare"])


def days_words(days: list[date]) -> str:
    """'Wed Dec 30', 'Wed Dec 30 and Thu Dec 31', 'Mon Dec 28, Tue Dec 29 and Wed Dec 30': each day kept whole."""
    said = [ui.keep_together(f"{d:%a %b} {d.day}") for d in days]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def off_already(ctx: ui.Context, staff_id: str, days: list[date]) -> list[date]:
    """The days picked the person already has time off on (approved in Roundup: what add_time_off skips)."""
    if ctx.plans is None:
        return []
    return [d for d in days if planning.time_off(ctx.plans, staff_id, d)]


def off_label(days: list[date], already: list[date], asked: bool = False) -> str:
    """The time off box's words: the days it would add, leaving out those already off ("" when none is left).
    `asked`: someone outside My programs, whose time off is asked for, not added (assign.for_someone_else)."""
    rest = [d for d in days if d not in already]
    verb = "ask for" if asked else "add"
    if not already:
        return f"Also {verb} time off for these days"
    if not rest:
        return ""
    if len(rest) == 1:
        return f"Also {verb} time off for {ui.keep_together(f'{rest[0]:%a %b} {rest[0].day}')}"
    return f"Also {verb} time off for the other {len(rest)} days"


def covered_words(names: list[str]) -> str:
    """'Covered: Sam R. is on it.' / 'Covered: Sam R. and Sky L. are on it.'"""
    if not names:
        return "Nobody else is needed on it."
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"Covered: {who} {'is' if len(names) == 1 else 'are'} on it."


def when(ev) -> str:
    """'Wed Dec 23, 1:00 PM–2:15 PM', or 'Wed Dec 23, all day' for a booking that takes the day (an all-day duty
    such as manager on duty), never '12:00 AM–12:00 AM'."""
    s, e = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    if bool(ev.get("all_day")) or e - s >= pd.Timedelta(hours=14):
        return f"{s:%a %b} {s.day}, all day"
    return assign.when(ev)


def _span(days: list[date]) -> str:
    first, last = days[0], days[-1]
    one = f"{first:%a %b} {first.day}"
    return one if first == last else f"{one} to {last:%a %b} {last.day}"


def _left_html(left: list[tuple[dict, str]]) -> str:
    return "".join(f"<div class='rb-fix'><strong>{html.escape(str(p['name']))}</strong>: "
                   f"{html.escape(ui.keep_together(why))}</div>" for p, why in left)


# ---------------------------------------------------------------------------
# Who called out: working today first
# ---------------------------------------------------------------------------
WORKING_CAPTION = "Working today first."
NOT_WORK = ("time off", "banner", rules.CLOSURE)  # never "working": time off, a day's banner, a closure


def _first_words(ev: dict) -> str:
    """When their first booking today starts, as the picker says it: '10:30 AM', or 'on call' / 'all day' for one
    that takes the day."""
    s, e = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    if str(ev.get("event_type") or "") == "on call":
        return "on call"
    if bool(ev.get("all_day")) or e - s >= pd.Timedelta(hours=14):
        return "all day"
    return rules.fmt_time(s)


def working_today(ctx: ui.Context, today: date, now: datetime) -> dict[str, dict]:
    """{staff id: their first booking today that isn't over yet} for everyone on staff working today on Utah's
    clock (never a volunteer, never time off, a banner or a closure), soonest first; a booking that takes the day
    (on call, manager on duty) after the timed ones."""
    evs = ctx.snap.events
    staff = ctx.snap.staff
    if evs is None or evs.empty or staff is None or staff.empty:
        return {}
    listed = set(staff.loc[staff["role"] != "volunteer", "staff_id"].astype(str))
    act = rules.active(ui.on_day(evs, today))
    act = act[~act["event_type"].isin(NOT_WORK) & (act["end"] > pd.Timestamp(now))]
    first: dict[str, dict] = {}
    for ev in act.sort_values("start").to_dict("records"):
        for sid in ev.get("staff") or []:
            sid = str(sid)
            if sid in listed and sid not in first:
                first[sid] = ev
    for sid, ev in list(first.items()):
        if _first_words(ev) in ("on call", "all day"):  # a timed booking that day comes first, when there is one
            timed = act[act["staff"].apply(lambda s, i=sid: i in [str(x) for x in (s or [])])]
            timed = [r for r in timed.to_dict("records") if _first_words(r) not in ("on call", "all day")]
            if timed:
                first[sid] = timed[0]

    def order(sid: str):
        ev = first[sid]
        day_long = _first_words(ev) in ("on call", "all day")
        return day_long, pd.Timestamp(ev["start"]), ctx.staff_name(sid)
    return {sid: first[sid] for sid in sorted(first, key=order)}


def picker(ctx: ui.Context, today: date, now: datetime, brief: bool = False) -> tuple[list[str], dict[str, str], int]:
    """(staff ids, their labels, how many are working today) for Who called out: working today first, soonest
    first, each 'Indy T. · Recreation · 10:30 AM' (first name and initial, their program in words, their first
    booking today on Utah's clock); then My programs' staff, then everyone else, each 'Indy T. · Recreation'.
    Never a volunteer (people_list's people). Two people whose labels would read the same get their full names.
    `brief` (a phone with larger text, where the box shows one short line): the program is left out, 'Indy T. · 10:30
    AM', and said under the box once someone is picked (program_line)."""
    people = people_list(ctx)
    working = {s: ev for s, ev in working_today(ctx, today, now).items() if s in people}
    staff = ctx.snap.staff.set_index(ctx.snap.staff["staff_id"].astype(str)) if people else None
    mine = set(ctx.view.programs or [])
    rest = [s for s in people if s not in working]
    rest.sort(key=lambda s: str(staff.loc[s, "department"] or "") not in mine)  # stable: by name within each run
    ids = [*working, *rest]

    def label(sid: str, short: bool) -> str:
        name = ctx.staff_name(sid)
        dept = str(staff.loc[sid, "department"] or "")
        bits = [people_mod.short_name(name) if short else name,
                dept if dept and dept != C.UNASSIGNED and not brief else ""]
        if sid in working:
            bits.append(_first_words(working[sid]))
        return " · ".join(b for b in bits if b)
    labels = {sid: label(sid, True) for sid in ids}
    seen = pd.Series(list(labels.values())).value_counts()
    for sid in ids:
        if seen.get(labels[sid], 0) > 1:
            labels[sid] = label(sid, False)
    return ids, labels, len(working)


PICKS = "_rb_callout_picks"  # the picker's (day, ids, labels, how many working), kept while someone is picked


def picks(ctx: ui.Context, today: date, now: datetime) -> tuple[list[str], dict[str, str], int]:
    """picker, kept for the visit while someone is picked: marking them out takes them off "working today", and a
    choice whose words or place changed under the browser's box would empty it on the next click. Worked out again
    once nobody is picked, or on a new day."""
    brief = ui.is_phone() and ui.text_scale() > 1
    kept = st.session_state.get(PICKS)
    if kept and kept[0] == (today, brief) and st.session_state.get(WHO) in kept[1]:
        return kept[1], kept[2], kept[3]
    ids, labels, working = picker(ctx, today, now, brief)
    st.session_state[PICKS] = ((today, brief), ids, labels, working)
    return ids, labels, working


def program_line(ctx: ui.Context, staff_id: str) -> str:
    """Their program in words, said under the box when its words leave it out (picker's brief)."""
    staff = ctx.snap.staff
    found = staff.loc[staff["staff_id"].astype(str) == str(staff_id), "department"] if staff is not None else []
    dept = str(found.iloc[0] or "") if len(found) else ""
    return dept if dept and dept != C.UNASSIGNED else ""


# ---------------------------------------------------------------------------
# One click, one Undo (Store.batch and Store.undo_batch, when the store has them)
# ---------------------------------------------------------------------------
def _last_audit_id(store) -> int:
    try:
        with store.reading():
            row = store.conn.execute("SELECT MAX(id) FROM audit_log").fetchone()
        return int(row[0] or 0)
    except Exception:  # noqa: BLE001 - a store Roundup can't read this way: no Undo, the writes still happen
        return 0


def _batch_since(store, after: int) -> str | None:
    """The batch id the audit lines written after `after` carry (Store.batch gives every line of one click one)."""
    try:
        with store.reading():
            row = store.conn.execute("SELECT batch FROM audit_log WHERE id > ? AND batch IS NOT NULL AND batch != '' "
                                     "ORDER BY id LIMIT 1", (int(after),)).fetchone()
        return str(row[0]) if row and row[0] else None
    except Exception:  # noqa: BLE001 - no batch column (an older store): no Undo
        return None


def in_one_batch(store, write):
    """Run write() inside one store batch (Store.batch), so one Undo (Store.undo_batch) takes back every write of the
    click. Returns (what write() returned, the batch id, or None when the store keeps no batches)."""
    make = getattr(store, "batch", None)
    if make is None or getattr(store, "undo_batch", None) is None:
        return write(), None
    before = _last_audit_id(store)
    with make() as given:
        out = write()
    return out, (given if isinstance(given, str) and given else _batch_since(store, before))


def _by_key(store) -> str:
    """The signed-in person's one-way tag the store's face writes (Store.as_person: BY_KEY), "" with sign-in off."""
    return str(getattr(store, "BY_KEY", "") or "")


def can_undo(ctx: ui.Context, batch) -> bool:
    return bool(batch) and ctx.store is not None and getattr(ctx.store, "undo_batch", None) is not None \
        and ctx.can("assignments")


# ---------------------------------------------------------------------------
# What Mark them out did, and the cover plan it leaves (pure but for the context)
# ---------------------------------------------------------------------------
def plan_of(ctx: ui.Context, event_ids) -> dict[str, list[str]]:
    """These shifts, each as its row on the page says it: {"need": the ones that need someone now
    (staffing_need), "covered": someone is still on it, "spare": nobody else is needed (a meeting)}, soonest
    first. marked_counts counts the same lists, so the done line and the plan under it never disagree."""
    found = [ctx.by_id[str(e)] for e in dict.fromkeys(str(e) for e in event_ids) if str(e) in ctx.by_id]
    found.sort(key=lambda ev: pd.Timestamp(ev["start"]))
    out: dict[str, list[str]] = {"need": [], "covered": [], "spare": []}
    for ev in found:
        if staffing_need(ev):
            out["need"].append(str(ev["event_id"]))
        elif ui.who(ev, ctx, short=True)["teach"]:
            out["covered"].append(str(ev["event_id"]))
        else:
            out["spare"].append(str(ev["event_id"]))
    return out


def _short_when(ev) -> str:
    """'Thu Dec 24, 10:30 AM', or 'Thu Dec 24, all day'."""
    s = pd.Timestamp(ev["start"])
    words = _first_words(ev)
    return f"{s:%a %b} {s.day}, {'all day' if words in ('on call', 'all day') else words}"


def row_title(ev) -> str:
    """A plan row's booking: the program in words and the time, 'Archery · Sample Charter Academy, Mon Dec 28, 10:30
    AM' (readiness.named_title)."""
    return f"{readiness.named_title(ev)}, {_short_when(ev)}"


def need_mark(kind: str) -> tuple[str, str, str]:
    """(look, mark, words) of a plan row's need: '✕ No instructor' (red, the only red) or '! Needs staff'."""
    if kind == "instructor":
        return "no_instructor", "✕", "No instructor"
    return "needs", "!", needs_mod.KINDS.get(kind, needs_mod.KINDS["staff"])["head"]


def mark_html(kind: str) -> str:
    look, mark, words = need_mark(kind)
    return (f"<span class='rb-st rb-st-{look}'><span aria-hidden='true'>{mark}</span>{ui.NBSP}"
            f"{html.escape(words)}</span>")


def outcome_words(ctx: ui.Context, event_id: str) -> str:
    """Where offering the shift stands, once it was offered (store table shift_offers, newest offer): 'Offered · no
    answer yet' (with '· 1 said no' once someone passed), 'Said no' (everyone asked passed), 'Filled' (taken, or
    filled another way); "" when it was never offered."""
    from .. import offers
    if ctx.plans is None:
        return ""
    found = [b for b in offers.batches(ctx.plans) if b["event_id"] == str(event_id) and b["kind"] in STAFFING]
    if not found:
        return ""
    b = found[0]  # newest first
    passed = len(b["passed"])
    if b["state"] == "open":
        return "Offered · no answer yet" + (f" · {passed} said no" if passed else "")
    if b["state"] in ("taken", "filled", "part"):
        return "Filled"
    if b["state"] == "nobody" and passed:
        return "Said no"
    return ""


def quiet_words(ctx: ui.Context, covered: list[str], spare: list[str]) -> list[str]:
    """The shifts left that need nobody new, one quiet line each kind: '1 still has someone: Cycling, Thu Dec 24,
    2:15 PM (Sky L. is on it)', '1 needs nobody else: Planning meeting, Fri Dec 25, 8:00 AM'."""
    out = []

    def booking(eid: str, with_who: bool) -> str:
        ev = ctx.by_id[eid]
        words = row_title(ev)
        names = ui.who(ev, ctx, short=True)["teach"] if with_who else []
        if names:
            who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
            words += f" ({who} {'is' if len(names) == 1 else 'are'} on it)"
        return words
    covered = [e for e in covered if e in ctx.by_id]
    spare = [e for e in spare if e in ctx.by_id]
    if covered:
        out.append(f"{len(covered)} still {'has' if len(covered) == 1 else 'have'} someone: "
                   + "; ".join(booking(e, True) for e in covered))
    if spare:
        out.append(f"{len(spare)} {'needs' if len(spare) == 1 else 'need'} nobody else: "
                   + "; ".join(booking(e, False) for e in spare))
    return out


# ---------------------------------------------------------------------------
# What a click does (callbacks: a click is one run)
# ---------------------------------------------------------------------------
def _cap(who: str) -> str:
    return who[:1].upper() + who[1:]


def _mark_out(ctx: ui.Context, staff_id: str, event_ids: list[str], days: list[date]) -> None:
    """Mark them out: "can't make it" for each shift in one go (store.decline_shifts), then time off for each
    day if asked, both in one store batch, so one Undo takes both back. Never a reason. What it did is counted on
    the run the click starts (_frozen_plan), from the schedule with the answers in it, as the plan under it reads
    it."""
    who = _cap(ui.name_or_someone(ctx, staff_id))
    said = {eid: f"{who} can't make it: {answer.words(ctx.by_id[eid])}" for eid in event_ids if eid in ctx.by_id}
    want_off = bool(st.session_state.get(OFF))

    def write():
        done = ctx.store.decline_shifts(ctx.view.role, ctx.view.staff_id, staff_id, event_ids, summaries=said,
                                        volunteer=False)
        return done, (add_time_off(ctx, staff_id, days) if want_off and done else 0)
    try:
        (done, off), batch = in_one_batch(ctx.store, write)
    except NotAllowed as e:
        assign.note(str(e), SAID, ok=False)
        return
    st.session_state[OFF] = False
    if not done:
        assign.note(f"{who} was already marked out of these shifts.", SAID)
        return
    answers = ctx.store.rows("confirmations")
    marked = [str(e) for e in answers.loc[answers["id"].isin(done), "event_id"]]
    st.session_state[MARKED] = {"sid": str(staff_id), "who": who, "ids": marked, "off": off, "batch": batch,
                                "outside": bool(off) and assign.for_someone_else(ctx, staff_id)}
    st.session_state.pop(REVIEW, None)
    st.session_state.pop(ALL_DONE, None)


def _frozen_plan(ctx: ui.Context, staff_id: str) -> dict | None:
    """What Mark them out just did for this person, its plan worked out once, on the run its click starts (the
    schedule with the answers in it), and kept: the rows stay where they are while each is filled."""
    found = st.session_state.get(MARKED)
    if not found or found.get("sid") != str(staff_id):
        return None
    if "need" not in found and not found.get("undone"):
        found.update(plan_of(ctx, found["ids"]))
    return found


def done_words(found: dict) -> str:
    """The mark-out's done line: 'Marked Indy T. out of 4 shifts · 3 need someone · 1 still has someone', the
    counts its plan's lists hold (plan_of), then what time off it added."""
    return marked_words(found["who"], len(found.get("need", [])), len(found.get("covered", [])), found.get("off", 0),
                        len(found.get("spare", [])), found.get("outside", False))


def _undo_mark(ctx: ui.Context) -> None:
    """Undo the mark-out (a callback): Store.undo_batch takes back every "can't make it" and the time off the same
    click added. Said where the done line was."""
    found = st.session_state.get(MARKED) or {}
    try:
        # events_by_id: a shift that has started since is refused (store.STARTED), as every Undo refuses one
        ctx.store.undo_batch(ctx.view.role, found.get("batch"), by_key=_by_key(ctx.store), events_by_id=ctx.by_id)
    except NotAllowed as e:
        assign.note(str(e), SAID, ok=False)
        return
    n = len(found.get("ids") or [])
    st.session_state[MARKED] = {"sid": found.get("sid"), "undone": True,
                                "words": f"Undone: {found.get('who', 'They')} is back on {ui.plural(n, 'shift')}."}
    st.session_state.pop(REVIEW, None)
    st.session_state.pop(ALL_DONE, None)


def add_time_off(ctx: ui.Context, staff_id: str, days: list[date]) -> int:
    """Time off for each of these days the person has none yet, approved or asked for (all day; approved at once, as
    a manager's is, for someone in My programs; for anyone else asked for, waiting for Leadership or their own program
    manager: assign.for_someone_else). It shows as "Time off": no reason is asked for or kept. Returns how many days
    were added."""
    n = 0
    outside = assign.for_someone_else(ctx, staff_id)
    for d in days:
        if ((ctx.plans is not None and planning.time_off(ctx.plans, staff_id, d))
                or assign.already_off(ctx, staff_id, d)):
            continue
        ctx.store.propose_availability(ctx.view.role, ctx.view.staff_id, staff_id,
                                       f"{'Asked for' if outside else 'Added'} {ctx.staff_name(staff_id)}: time off, "
                                       f"{d:%a %b} {d.day}, all day",
                                       "availability_exceptions", team=assign.team_of(ctx), day=d.isoformat(),
                                       kind="off", start_time=None, end_time=None,
                                       **({"status": "proposed"} if outside else {}))
        n += 1
    return n


# ---------------------------------------------------------------------------
# Assign all best fits: one review, one batch, one Undo
# ---------------------------------------------------------------------------
REVIEW = "_rb_callout_review"   # the review of Assign all is open: {"sid", "ids"}
ALL_DONE = "_rb_callout_all"     # what Publish all / Save all as drafts did: {"sid", "words", "batch", ...}
ALL_KEY = "callout-all"


def best_fit(ctx: ui.Context, ev: dict):
    """The best fit for a shift that needs an instructor or staff, as Home's Fix first finds it (home_rail._fit:
    fixes.best_add, rank_people's one order; on a ski sheet lesson only people checked off for it): (fix, new hits,
    person, replaces, why), or None when nobody qualified is free then."""
    from . import home_rail
    return home_rail._fit(ctx, ev)


def _overlaps(a: dict, b: dict) -> bool:
    return pd.Timestamp(a["start"]) < pd.Timestamp(b["end"]) and pd.Timestamp(b["start"]) < pd.Timestamp(a["end"])


def review_rows(ctx: ui.Context, event_ids: list[str]) -> list[dict]:
    """Assign all's review: one pick per shift that still needs someone and has a best fit, judged together (the
    rules over those weeks with every pick before it in, planning.Trial), so two picks that clash say so. Each
    shift's own best fit, unless an earlier row of the review already has that person at the same time: then the
    next in the one order (fixes.rank_people) who isn't. Each row: {"event_id", "ev", "asg", "who", "why" (why this
    person is the one used, in the ranking's words, fixes.why_line), "new" (the hits it adds), "conflict",
    "breaks"}."""
    evs = [ctx.by_id[e] for e in event_ids if e in ctx.by_id]
    chosen: list[dict] = []
    for ev in evs:
        if not staffing_need(ev):
            continue
        found = best_fit(ctx, ev)
        if found is None:
            continue
        _, _, person, instead, _ = found
        sid = str(person["staff_id"])
        why = fit_why(person)
        if any(c["asg"]["value"] == sid and _overlaps(c["ev"], ev) for c in chosen):
            ranked = fixes.rank_people(ev, ctx.snap.events, ctx.snap.staff, ctx.plans, instead_of=instead,
                                       mine=ctx.view.programs, ski=skicover.inputs(ctx.snap))
            nxt = next((p for p in ranked if not any(
                c["asg"]["value"] == str(p["staff_id"]) and _overlaps(c["ev"], ev) for c in chosen)), None)
            if nxt is None:
                continue
            first = ui.name_or_someone(ctx, sid)
            sid = str(nxt["staff_id"])
            why = " · ".join(x for x in (fit_why(nxt), f"next in the order: {first} is on another of these "
                                                        "shifts then") if x)
        chosen.append({"event_id": str(ev["event_id"]), "ev": ev, "who": ui.name_or_someone(ctx, sid), "why": why,
                       "asg": {"event_id": str(ev["event_id"]), "kind": "staff", "value": sid,
                               "replaces": instead or ""}})
    if not chosen:
        return []
    days = [pd.Timestamp(c["ev"]["start"]).date() for c in chosen]
    trial = planning.Trial(ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, min(days), max(days))
    seen: set = set()
    rows = []
    for i, c in enumerate(chosen):
        _, found = trial.after([x["asg"] for x in chosen[:i + 1]])
        found = found[~found["severity"].isin(rules.QUIET)] if not found.empty else found
        new = found[~found["key"].isin(set(trial.before["key"]) | seen)] if not found.empty else found
        seen |= set(new["key"]) if not new.empty else set()
        new = assign._with_ski_rules(ctx, c["ev"], c["asg"], new.reset_index(drop=True))
        conflict = bool(not new.empty and (new["severity"] == "conflict").any())
        rows.append({**c, "new": new, "conflict": conflict,
                     "breaks": tuple(dict.fromkeys(new["rule"])) if not new.empty else ()})
    return rows


def _review_kept(ctx: ui.Context, event_ids: list[str]) -> list[dict]:
    """review_rows, worked out once for each picture of the plans (the click that opens the review, and the one that
    saves it, read the same rows)."""
    stamp = (ctx.plans_key or str(ctx.version), str(getattr(ctx.snap, "refreshed_at", "")), tuple(event_ids))
    kept = st.session_state.get("_rb_callout_review_rows")
    if not kept or kept[0] != stamp:
        kept = (stamp, review_rows(ctx, event_ids))
        st.session_state["_rb_callout_review_rows"] = kept
    return kept[1]


def _program(ev) -> str:
    """The program in words, short: 'Archery' for 'Archery · Sample Charter Academy'."""
    return readiness.named_title(ev).split(" · ")[0]


def fit_why(person: dict) -> str:
    """Why someone is the best fit, in a few words from the ranking (fixes.rank_people's own 'why', else
    fixes.why_line): 'Instructor · Level 3 · at work and free · 12 of 40 hours this week'."""
    return str(person.get("why") or "") or fixes.why_line(person)


def review_line(r: dict) -> str:
    """'Wren G. on Archery, Mon Dec 28, 10:30 AM · Instructor · Level 3 · at work and free · 12 of 40 hours this week
    · breaks nothing': who, where, why they are the one used (r["why"], fixes.why_line; the next in the order says
    why the best fit wasn't), then '⚠︎ Breaks: Double-booked' (a conflict: saved as a draft) / 'ⓘ To check: Weekly
    hours'."""
    head = f"{r['who']} on {_program(r['ev'])}, {_short_when(r['ev'])}"
    if r.get("why"):
        head = f"{head} · {r['why']}"
    if r["new"] is None or r["new"].empty:
        return f"{head} · breaks nothing"
    conflicts = [str(v["rule"]) for v in r["new"].to_dict("records") if v["severity"] == "conflict"]
    checks = [str(v["rule"]) for v in r["new"].to_dict("records") if v["severity"] != "conflict"]
    bits = [head]
    if conflicts:
        bits.append(f"⚠︎ Breaks: {', '.join(dict.fromkeys(conflicts))}")
    if checks:
        bits.append(f"ⓘ To check: {', '.join(dict.fromkeys(checks))}")
    return " · ".join(bits)


def breaks_words(bad: int) -> str:
    """'1 would break a rule: it will be saved as a draft.' / '2 would break a rule: they will be saved as drafts.'"""
    return (f"{bad} would break a rule: it will be saved as a draft." if bad == 1 else
            f"{bad} would break a rule: they will be saved as drafts.")


def all_done_words(published: list[dict], drafts: list[dict]) -> str:
    """'✓ Assigned 3: Wren G. on Archery (Mon), Kai M. on Cycling (Mon), Sky L. on Pickleball (Tue) · 1 saved as a
    draft: Ash M. on Climbing (Tue)'; all drafts: '✎ Saved 2 as drafts: …'."""
    def each(rows: list[dict]) -> str:
        return ", ".join(f"{r['who']} on {_program(r['ev'])} ({pd.Timestamp(r['ev']['start']):%a})" for r in rows)
    if published:
        line = f"✓ Assigned {len(published)}: {each(published)}"
        return line + (f" · {len(drafts)} saved as {'a draft' if len(drafts) == 1 else 'drafts'}: {each(drafts)}"
                       if drafts else "")
    return f"✎ Saved {len(drafts)} as drafts: {each(drafts)}" if len(drafts) > 1 \
        else f"✎ Saved as a draft: {each(drafts)}"


def _open_review(staff_id: str, event_ids: list[str]) -> None:
    st.session_state[REVIEW] = {"sid": str(staff_id), "ids": list(event_ids)}
    st.session_state.pop(ALL_DONE, None)


def _close_review() -> None:
    st.session_state.pop(REVIEW, None)


def _save_all(ctx: ui.Context, staff_id: str, event_ids: list[str], publish: bool) -> None:
    """Publish all (the clear ones published, any that would break a conflict saved as a draft) or Save all as drafts,
    in one store batch: each through the store calls Assign uses (assign.save_assignment). Said in the review's place,
    with Undo (Store.undo_batch)."""
    rows = _review_kept(ctx, event_ids)
    published, drafts = [], []

    def write():
        for r in rows:
            ev = r["ev"]
            what = ctx.staff_name(r["asg"]["value"])
            title = ui.title_words(ev, ctx) or str(ev["title"])  # in words, as Your changes reads it back
            summary = f"{what} on {title} ({assign.when(ev)})"
            now = publish and not r["conflict"] and ctx.can("publish")
            key = f"{ALL_KEY}-{ui.wkey(r['event_id'])}"
            got = assign.save_assignment(ctx, r["asg"], summary, what, title, key, now)
            for name in (assign.NOTES, assign.UNDO, assign.LINKS):  # said once, in Assign all's own line
                st.session_state.get(name, {}).pop(f"{key}{assign.SAID}", None)
            if got.get("ok"):
                (published if now else drafts).append(r)
    try:
        _, batch = in_one_batch(ctx.store, write)
    except NotAllowed as e:
        assign.note(str(e), ALL_KEY, ok=False)
        return
    st.session_state.pop(REVIEW, None)
    if not (published or drafts):
        assign.note("Nothing was saved: Roundup refused each of them.", ALL_KEY, ok=False)
        return
    st.session_state[ALL_DONE] = {"sid": str(staff_id), "words": all_done_words(published, drafts), "batch": batch,
                                  "who": [r["who"] for r in published + drafts]}


def _undo_all(ctx: ui.Context) -> None:
    found = st.session_state.get(ALL_DONE) or {}
    try:
        # events_by_id: a shift that has started since is refused (store.STARTED), as every Undo refuses one
        ctx.store.undo_batch(ctx.view.role, found.get("batch"), by_key=_by_key(ctx.store), events_by_id=ctx.by_id)
    except NotAllowed as e:
        assign.note(str(e), ALL_KEY, ok=False)
        return
    who = list(dict.fromkeys(found.get("who") or []))
    names = who[0] if len(who) == 1 else ", ".join(who[:-1]) + " and " + who[-1] if who else "They"
    st.session_state[ALL_DONE] = {"sid": found.get("sid"), "undone": True,
                                  "words": f"Undone: {names} {'is' if len(who) == 1 else 'are'} off those shifts "
                                           "again."}


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _from_address(people: dict[str, str], today: date) -> None:
    """?person=<staff id>&day=<date> (Open needs', Details' and Home's links) picks the person and the first day,
    once; never a day before today."""
    sid, day = st.query_params.get("person"), st.query_params.get("day")
    if sid:
        del st.query_params["person"]
        if sid in people:
            st.session_state[WHO] = sid
    if day:
        del st.query_params["day"]  # once: From is the planner's from then on
        try:
            st.session_state[FROM] = max(date.fromisoformat(day), today)
        except ValueError:
            pass
    st.session_state.setdefault(FROM, today)


def _pickers(ctx: ui.Context, ids: list[str], labels: dict[str, str], working: int) -> tuple[str | None, list[date]]:
    phone = ui.is_phone()
    wide = "stretch" if phone else round(170 * ui.text_scale())
    if st.session_state.get(WHO) not in (None, *ids):
        st.session_state[WHO] = None  # someone no longer on the list
    def who_box():  # starts empty (it asks whom); the links here fill it in (_from_address)
        return st.selectbox("Who called out", ids, format_func=labels.get, key=WHO, index=None,
                            placeholder="Who called out?", width="stretch" if phone else round(360 * ui.text_scale()))
    sid = who_box() if phone else None  # a phone: the whole width, so the name and program show whole
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="callout_pick"):
        if not phone:
            sid = who_box()
        first = st.date_input("From", key=FROM, format="MM/DD/YYYY", width=wide)
        last = st.session_state.get(TO)
        if last is None or last < first or (last - first).days >= assign.TIME_OFF_DAYS:
            st.session_state[TO] = first  # To opens on From, and goes back to it when From moves past it
        last = st.date_input("To", key=TO, min_value=first,
                             max_value=first + timedelta(days=assign.TIME_OFF_DAYS - 1),
                             format="MM/DD/YYYY", width=wide,
                             help=f"The last day they'll miss. Up to {assign.TIME_OFF_DAYS} days at a time.")
    program = program_line(ctx, sid) if sid and ui.is_phone() and ui.text_scale() > 1 else ""
    words = [f"{ui.keep_together(program)}." if program else "", WORKING_CAPTION if working else ""]
    if any(words):
        st.caption(" ".join(w for w in words if w))
    return sid, assign._days(first, last or first)


def _shift_rows(on: pd.DataFrame, off: pd.DataFrame) -> str:
    """Their shifts, soonest first: each a line (day, hours, title, program), the ones they're off marked so in
    an icon and words. HTML."""
    rows = [(r, False) for r in on.to_dict("records")] + [(r, True) for r in off.to_dict("records")]
    rows.sort(key=lambda x: pd.Timestamp(x[0]["start"]))
    items = []
    for r, gone in rows:
        dept = str(r.get("department") or "")
        tail = f"{ui.NBSP}· {html.escape(dept)}" if dept and dept != C.UNASSIGNED else ""
        chip = f" {answer.state_chip('declined')}" if gone else ""
        items.append(f"<div class='rb-fix'>{assign._booking_line(r)}{tail}{chip}</div>")
    return f"<div class='rb-cover'>{''.join(items)}</div>"


def _their_day(ctx: ui.Context, staff_id: str, days: list[date], on: pd.DataFrame) -> None:
    """Their day: the first day as a day grid (day_panel.person_panel), drawn before and after they're marked out,
    then each later day's shifts they're still on in lines."""
    from . import day_panel
    day_panel.person_panel(ctx, staff_id, days[0], key=f"callout-{staff_id}")
    later = on[on["start"].dt.date > days[0]] if not on.empty else on
    for d, grp in (later.groupby(later["start"].dt.date) if not later.empty else []):
        st.markdown(f"<div class='rb-muted'>{html.escape(ui.keep_together(f'{d:%a %b} {d.day}'))}</div>"
                    + _shift_rows(grp, grp.iloc[0:0]), unsafe_allow_html=True)


def _mark_box(ctx: ui.Context, sid: str, days: list[date], already: list[date], on: pd.DataFrame) -> None:
    """Where the button is, one keyed box that keeps its place: Mark them out (with the time off box), and after the
    click its done line once, with Undo; after Undo, that it's undone (and the button again)."""
    found = _frozen_plan(ctx, sid)
    with st.container(key="rb_hold_callout_mark"):
        assign.show_done(SAID, ctx)  # a refusal, or "already marked out"
        if found is not None:
            if found.get("undone"):
                st.markdown(assign.done_html(found["words"]), unsafe_allow_html=True)
            else:
                with st.container(horizontal=True, gap="small", vertical_alignment="center", key="callout_done"):
                    st.markdown(f"<div class='rb-ok rb-done'>{icons.icon('ok')}"
                                f"{html.escape(ui.keep_together(done_words(found)))}</div>", unsafe_allow_html=True,
                                width="content")
                    if can_undo(ctx, found.get("batch")):
                        ui.action_button("undo", "Undo", "callout_undo", f"Undo: mark {found['who']} out",
                                         on_click=_undo_mark, args=(ctx,))
        if on.empty:
            if found is None:
                who = _cap(ui.name_or_someone(ctx, sid))
                st.markdown(f"<div class='rb-muted'>{html.escape(f'{who} is marked out of every shift then.')}</div>",
                            unsafe_allow_html=True)
            return
        ids = [str(e) for e in on["event_id"]]
        asked = assign.for_someone_else(ctx, sid)
        add_off = off_label(days, already, asked)
        if add_off:
            st.checkbox(add_off, key=OFF,
                        help=("All day, waiting for Leadership or their own program manager to approve it: they're "
                              "not in My programs." if asked else "All day, approved at once.")
                        + " It shows as “Time off”: no reason is asked for or kept.")
        st.button(mark_label(ctx, sid, len(ids)), key="callout_mark", type="primary",
                  icon=":material/event_busy:", on_click=_mark_out, args=(ctx, sid, ids, days),
                  width="stretch" if ui.is_phone() else "content",
                  help="Says they can't make each one, as they would on Home. Nobody is asked why.")


CSS = """
.st-key-callout_done [data-testid="stMarkdownContainer"] .rb-done { margin: 0; }
.rb-plan-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: .25rem .5rem; line-height: 1.45;
  margin: 0 0 .3rem 0; }
.rb-plan-head .rb-st { flex: none; }
.rb-plan-what { font-weight: 600; min-width: 0; }
.rb-plan-state { color: var(--rb-muted); }
.rb-plan-quiet { color: var(--rb-muted); line-height: 1.45; margin: .3rem 0; }
.rb-review-line { line-height: 1.45; padding: .15rem 0; }
"""


def _fit_card(ctx: ui.Context, ev: dict, found, form: str) -> str:
    """The best fit as Home's Fix first draws it (home_rail: 'Best fit: Wren G. · Instructor · Level 3 · Already at
    work', the hours bar, why), then what putting them on it would break. Returns their staff id."""
    from . import home_rail, team_day
    _, new, person, _, _ = found
    hours, limit = home_rail.hours_of(ctx, person)
    reason = home_rail.why_words(ctx, person, limit, ev)
    st.markdown(f"<div class='rb-ff-card'><span class='rb-ff-fit rb-ff-best'>"
                f"{home_rail._words(home_rail.fit_words(ctx, person, ev))}</span>"
                f"<span class='rb-ff-hours'>{team_day.hours_html(hours, limit, fixes._week_words(person))}</span>"
                + (f"<span class='rb-ff-fit'>{home_rail._words(reason[:1].upper() + reason[1:])}</span>" if reason
                   else "") + "</div>", unsafe_allow_html=True)
    if new is not None and not new.empty:
        st.markdown(assign.problems_html(new, "", ctx), unsafe_allow_html=True)
    return str(person["staff_id"])


def _plan_row(ctx: ui.Context, ev: dict, staff_id: str) -> None:
    """One shift of the cover plan: its need ('✕ No instructor' or '! Needs staff'), the booking in words, where
    offering it stands; then its best fit (Home's card) with Assign (the check under the name, views/fill.
    confirm_under) and Other choices (Fill this booking, fill.open_fill), and everyone else free then, each with
    Assign. Once filled, what was done, with Undo (fill.filled_block), or who is on it now."""
    from . import fill
    from . import needs as needs_view
    from . import ski_cover
    eid = str(ev["event_id"])
    form = f"callout-asg-{ui.wkey(eid)}"
    kind = staffing_need(ev)
    with st.container(border=True, key=f"callout_card_{ui.wkey(eid)}"):
        state = outcome_words(ctx, eid)
        mark = mark_html(kind) if kind else (f"<span class='rb-st rb-st-ready'><span aria-hidden='true'>✓</span>"
                                             f"{ui.NBSP}Filled</span>")
        st.markdown(f"<div class='rb-plan-head'>{mark}<span class='rb-plan-what'>"
                    f"{html.escape(ui.keep_together(row_title(ev)))}</span>"
                    + (f"<span class='rb-plan-state'>{html.escape(state)}</span>" if state and kind else "")
                    + "</div>", unsafe_allow_html=True)
        if not kind:
            if not fill.filled_block(ctx, ev, PAGE, heading=False):  # filled elsewhere: who is on it now
                names = ui.who(ev, ctx, short=True)["teach"]
                draft = planning.DRAFT_TAG in [str(t) for t in (ev.get("tags") or [])]
                words = covered_words(names) + (" It's a draft: publish it on Assignments → Drafts." if draft else "")
                st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}{html.escape(ui.keep_together(words))}</div>",
                            unsafe_allow_html=True)
            assign.show_said(ctx, form)
            return
        fill.filled_block(ctx, ev, PAGE, heading=False)  # one of two filled: what was done, the other still open
        free, left = fixes.cover(ev, ctx.snap.events, ctx.snap.staff, ctx.plans, mine=ctx.view.programs,
                                 instead_of=staff_id, ski=skicover.inputs(ctx.snap))
        found = best_fit(ctx, ev) if free else None
        phone = ui.is_phone()

        def on_assign(sid: str) -> None:
            fill.open_under(form, sid)

        def under(sid: str) -> None:  # the check under the name whose Assign is open: they are off it, so an add
            if fill.under_for(form) == sid:
                fill.confirm_under(ctx, ev, sid, form)
        best = ""
        if found is not None:
            best = _fit_card(ctx, ev, found, form)
        elif not free:
            cant = ski_cover.cant_words(ctx, ev)  # a ski lesson whose check-offs Roundup can't check: not "no one"
            st.markdown(f"<div class='rb-note'>{ski_cover.UNKNOWN_CHIP}<span>{html.escape(cant + ski_cover.CANT_TAIL)}"
                        "</span></div>" if cant else
                        "<div class='rb-attn rb-attn-check'>No one who could do it is free then without breaking a "
                        "staff rule. Other choices lists everyone, each with why, or move the booking.</div>",
                        unsafe_allow_html=True)
        with st.container(horizontal=not phone, gap="small", vertical_alignment="center",
                          key=f"rb_callout_acts_{ui.wkey(eid)}"):
            if best:
                k = ui.wkey(form, "assign", best)
                st.button("Assign", key=k, icon=":material/person_add:", type="primary", on_click=on_assign,
                          args=(best,), width="stretch" if phone else "content")
                ui.name_button(k, f"Assign {ctx.staff_name(best)} to {ev['title']}")
            k = f"{form}-other"
            st.button("Other choices", key=k, type="tertiary" if best else "secondary",
                      icon=":material/more_horiz:", on_click=fill.open_fill,
                      args=(eid, "staff", "", ""), kwargs={"page": PAGE, "back": ""},
                      width="stretch" if phone else "content")
            ui.name_button(k, f"Other choices for {ev['title']}")
        if best:
            under(best)
        rest = [p for p in free if str(p["staff_id"]) != best]
        if rest or left:
            who_can = CHECKED_OFF if ski_cover.is_sheet_lesson(ctx, ev) else "who could do it"
            with st.expander(f"Everyone else free then ({len(rest)})" if rest else
                             f"Not free then: {ui.plural(len(left), 'person', 'people')}"):
                # In the one order (fixes.rank_people): free for all of it, usual hours and fewest hours first.
                st.caption(f"{ui.plural(len(free), 'person', 'people')} {who_can} "
                           f"{'is' if len(free) == 1 else 'are'} free for all of it, in the order Roundup picks: "
                           "qualified first, already at work, usually working then, the fewest hours this week.")
                for p in rest:
                    needs_view._person_row(p, form, ctx.levels, on_assign, str(ev["title"]), under=under)
                if left:
                    st.markdown(f"<div class='rb-muted'>Not free then: {ui.plural(len(left), 'person', 'people')}"
                                f"</div><div class='rb-cover'>{_left_html(left)}</div>", unsafe_allow_html=True)


def _assign_all(ctx: ui.Context, staff_id: str, need: list[str]) -> None:
    """'Assign all 3 best fits' above the plan (two or more shifts with a best fit), its review in place (a keyed
    box, never a second pop-up): one line each, which would break a rule and so be saved as a draft, then Publish
    all, Save all as drafts and Cancel. After a save, its done line once, with Undo."""
    with st.container(key="rb_hold_callout_all"):
        assign.show_done(ALL_KEY)
        done = st.session_state.get(ALL_DONE)
        if done and done.get("sid") == str(staff_id):
            if done.get("undone"):
                st.markdown(assign.done_html(done["words"]), unsafe_allow_html=True)
            else:
                with st.container(horizontal=True, gap="small", vertical_alignment="center", key="callout_all_done"):
                    st.markdown(f"<div class='rb-ok rb-done'>{html.escape(ui.keep_together(done['words']))}</div>",
                                unsafe_allow_html=True, width="content")
                    if can_undo(ctx, done.get("batch")):
                        ui.action_button("undo", "Undo", "callout_all_undo", "Undo: every best fit just assigned",
                                         on_click=_undo_all, args=(ctx,))
        from . import fill
        open_ids = [e for e in need if e in ctx.by_id and staffing_need(ctx.by_id[e]) and fill.filled(e) is None]
        fits = [e for e in open_ids if best_fit(ctx, ctx.by_id[e]) is not None]
        review = st.session_state.get(REVIEW)
        if review and review.get("sid") == str(staff_id):
            rows = _review_kept(ctx, review["ids"])
            if not rows:
                st.session_state.pop(REVIEW, None)
                return
            with st.container(border=True, key="callout_review"):
                ui.subsection(f"Assign {ui.plural(len(rows), 'best fit')}")
                lines = "".join(f"<div class='rb-review-line'>{html.escape(ui.keep_together(review_line(r)))}</div>"
                                for r in rows)
                st.markdown(lines, unsafe_allow_html=True)
                bad = sum(1 for r in rows if r["conflict"])
                if bad:
                    st.markdown(f"<div class='rb-attn'>{html.escape(breaks_words(bad))}</div>",
                                unsafe_allow_html=True)
                with st.container(horizontal=True, gap="small", vertical_alignment="center", key="callout_review_acts"):
                    if ctx.can("publish") and bad < len(rows):
                        ui.action_button("publish", "Publish all", "callout_publish_all",
                                         f"Publish all {ui.plural(len(rows), 'best fit')}", on_click=_save_all,
                                         args=(ctx, staff_id, review["ids"], True))
                    st.button("Save all as drafts", key="callout_draft_all", icon=":material/edit_note:",
                              on_click=_save_all, args=(ctx, staff_id, review["ids"], False),
                              help="Only people who plan see a draft until it's published on Assignments → Drafts.")
                    st.button("Cancel", key="callout_review_cancel", type="tertiary", icon=":material/close:",
                              on_click=_close_review, help="Closes this and saves nothing.")
            return
        if len(fits) >= 2:
            st.button(f"Assign all {len(fits)} best fits", key="callout_assign_all", icon=":material/done_all:",
                      on_click=_open_review, args=(staff_id, fits), width="stretch" if ui.is_phone() else "content",
                      help="Shows each best fit and what it would break first; nothing is saved until you say so.")


SEEN = "_rb_callout_plan"  # the plan of a visit that didn't mark them out here: {"sid", "off", "need", ...}


def _seen_plan(ctx: ui.Context, sid: str, off: pd.DataFrame) -> tuple[list[str], list[str], list[str]]:
    """The plan for the shifts they're off now, when this visit didn't mark them out (they said so on Home, or it
    was done earlier): worked out once while the same shifts are off, so a row filled here keeps its place with
    what was done."""
    ids = tuple(sorted(off["event_id"].astype(str))) if not off.empty else ()
    kept = st.session_state.get(SEEN)
    if not kept or kept.get("sid") != str(sid) or kept.get("off") != ids:
        kept = {"sid": str(sid), "off": ids, **plan_of(ctx, list(ids))}
        st.session_state[SEEN] = kept
    return kept["need"], kept["covered"], kept["spare"]


def _plan(ctx: ui.Context, sid: str, off: pd.DataFrame) -> None:
    """The cover plan, under the done line: Assign all, then a row per shift that needs someone, soonest first, then
    one quiet line for the shifts that still have someone (or need nobody). The rows are the ones Mark them out
    counted (kept while they're filled), else the shifts they're off now."""
    found = _frozen_plan(ctx, sid)
    if found is not None and not found.get("undone"):
        need, covered, spare = found["need"], found["covered"], found["spare"]
    else:
        need, covered, spare = _seen_plan(ctx, sid, off)
    need = [e for e in need if e in ctx.by_id]
    done = st.session_state.get(ALL_DONE)
    if not (need or covered or spare):
        return
    ui.section("Cover plan")
    if need or (done and done.get("sid") == str(sid)):
        _assign_all(ctx, sid, need)
    for eid in need:
        _plan_row(ctx, ctx.by_id[eid], sid)
    for line in quiet_words(ctx, covered, spare):
        st.markdown(f"<div class='rb-plan-quiet'>{html.escape(ui.keep_together(line))}</div>", unsafe_allow_html=True)


def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, "Someone called out")
    if not ctx.can("assignments"):  # app.py keeps the page closed to them: this is the backstop
        page_help.empty("This page is for the people who plan schedules.", "Your shifts are on Home.")
        return
    from ..todo import now_for
    from . import home_rail
    today = ui.today(ctx)
    now = now_for(ctx.snap.mode, today)
    ids, labels, working = picks(ctx, today, now)
    _from_address(labels, today)
    sid, days = _pickers(ctx, ids, labels, working)
    if not sid:
        page_help.empty("Pick who called out.", "Roundup lists every shift they're on in those days, marks them out "
                                                "of all of them at once, and finds the best fit to cover each.")
        return
    st.html(f"<style>{CSS}</style>")
    home_rail._css()  # the best fit's card, as Home's Fix first draws it
    already = off_already(ctx, sid, days)
    if already:  # time off there already: the box adds none on those days (add_time_off skips them)
        st.caption(f"Already on time off: {days_words(already)}.")
    on, off = shifts(ctx, sid, days, now)
    name = ctx.staff_name(sid)
    ui.section(f"{name}'s day" if len(days) == 1 else f"{name}'s shifts")
    if on.empty and off.empty and _frozen_plan(ctx, sid) is None:
        page_help.empty(f"{name} isn't on anything from {_span(days)} that's still to come.",
                        "Pick other days, or someone else.")
        return
    # Their day under its own heading, then the button where its done line is said, then the Cover plan last (cp3a
    # #33: a day drawn under "Cover plan" read as part of the plan).
    _their_day(ctx, sid, days, on)
    _mark_box(ctx, sid, days, already, on)
    _plan(ctx, sid, off)
    ui.board_clicks(PAGE)  # once: a booking in a person's day (their day, the check under a name) opens Details
    ui.show_details(ctx, PAGE)


# ---------------------------------------------------------------------------
# "I can take this" and "I can help": a hand up for an open need
# ---------------------------------------------------------------------------
def hands(store, event_id: str | None = None) -> pd.DataFrame:
    """The hands still up (store table help_offers), for one booking or all."""
    if store is None:
        return pd.DataFrame(columns=rstore.columns("help_offers"))
    found = store.rows("help_offers", status=rstore.HELP_OPEN)
    return found[found["event_id"] == str(event_id)] if event_id is not None and not found.empty else found


def _mine(ctx: ui.Context, ev, kind: str) -> dict | None:
    found = hands(ctx.store, str(ev["event_id"]))
    found = found[(found["staff_id"] == str(ctx.view.staff_id)) & (found["kind"] == kind)] if not found.empty else found
    return found.iloc[-1].to_dict() if not found.empty else None


def hand_words(kind: str) -> tuple[str, str]:
    """(the button, what it says once pressed) for a staff member's or a volunteer's hand."""
    if kind == "volunteers":
        return "I can help", "You said you can help. The volunteer team sees it and will let you know."
    return "I can take this", "You said you can take it. Your program manager sees it when they look for cover."


def _raise(ctx: ui.Context, ev: dict, kind: str, where: str) -> None:
    volunteer = kind == "volunteers"
    who = "A volunteer" if volunteer else ui.name_or_someone(ctx, ctx.view.staff_id)
    who = who[:1].upper() + who[1:]
    try:
        ctx.store.offer_help(ctx.view.role, ctx.view.staff_id, str(ev["event_id"]), kind,
                             f"{who} {'can help with' if volunteer else 'can take'} {answer.words(ev)}",
                             volunteer=volunteer)
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)


def _lower(ctx: ui.Context, row_id: int, ev: dict, where: str) -> None:
    try:
        ctx.store.withdraw_help(ctx.view.role, ctx.view.staff_id, int(row_id), f"Took back: {answer.words(ev)}")
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.note("Taken back.", where)


def hand_up(ctx: ui.Context, ev: dict, kind: str, key: str) -> None:
    """"I can take this" (a staff member, for an instructor's or staff spot) or "I can help" (a volunteer, for a
    volunteer spot) on one booking, for the person viewing; once pressed, that it's said, with Withdraw beside it.
    Only their own hand, and nothing to write: no note, no reason. The caller says they could take it (free then,
    not on it, the need still open); this checks only that they may answer for their own shifts."""
    if ctx.store is None or not ctx.view.staff_id or not ctx.can("confirm"):
        return
    where = f"hand-{ui.wkey(key, ev['event_id'], kind)}"
    label, said = hand_words(kind)
    mine = _mine(ctx, ev, kind)
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_{where}"):
        if mine is None:
            st.button(label, key=where, icon=":material/pan_tool:", on_click=_raise, args=(ctx, ev, kind, where))
            ui.name_button(where, f"{label}: {ev['title']}")
        else:
            st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}{html.escape(said)}</div>", unsafe_allow_html=True)
            ui.action_button("undo", "Withdraw", f"{where}-back", f"Withdraw: {ev['title']}", on_click=_lower,
                             args=(ctx, int(mine["id"]), ev, where))
    assign.show_done(where)
