"""Assignments: plan who and what goes where, in Roundup only.

The planning loop from shift-scheduling tools: see what needs someone, pick from who's free (people
already at work first), see what the choice would break before adding it, keep it as a draft only
planners see, then publish. Every change lands in the change log with the role that made it.

Roundup never writes to Outlook, Salesforce, GoMeddo or HandsOn Connect: "Publish" shows a plan to
everyone in Roundup; getting it into another system is an import file a person reviews (Phase 5).
Who may change what is `store.RIGHTS`; the "View as" role stands in for a login in this draft.
"""
from __future__ import annotations

import html
from dataclasses import replace as dc_replace
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import config as C
from .. import data
from .. import help as page_help
from .. import needs as needs_mod
from .. import avail, icons, offers, planning, rules, todo, ui
from ..store import (ASSIGN_KINDS, DRAFT, DUTY_KINDS, HORSE_REASONS, PUBLISHED, QUIET_TABLES, SELF_APPROVED,
                     NotAllowed)
from .. import store as rstore
from . import offer as offer_view

PAGE = "assign"
KIND_WORDS = {"staff": "A person", "horse": "A horse", "room": "A room", "vehicle": "A vehicle",
              "equipment": "Equipment"}
NOUNS = {"staff": "Person", "horse": "Horse", "room": "Room", "vehicle": "Vehicle", "equipment": "Equipment",
         planning.MOVE: "New time", planning.VOLUNTEERS_NEEDED: "Volunteers needed",
         **{planning.off_kind(k): "Taken off" for k in planning.KIND_COLUMN}}
NOBODY = ""  # "Instead of": nobody, so the choice is an addition
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
# What each of the store's tables holds, in words (Your changes says what each line changed): every table but the
# audit log itself (tests/test_your_changes.py holds it to store.TABLES).
TABLE_WORDS = {"assignments": "assignment", "duties": "duty", "availability_patterns": "weekly hours",
               "availability_exceptions": "time off or extra day", "horses": "horse", "horse_unavailable": "horse out",
               "volunteer_needs": "volunteer need", "change_requests": "change request",
               "export_batches": "import file", "availability_requests": "availability request",
               "availability_responses": "availability sent", "overrides": "approved exception",
               "staff_levels": "instructor level", "reviews": "conflict review", "rule_settings": "rule setting",
               "confirmations": "shift answer", "shift_offers": "shift offer", "help_offers": "hand up",
               "offer_asks": "ask to the volunteer team", "privacy_settings": "privacy setting",
               "check_ins": "check-in"}


# ---------------------------------------------------------------------------
# Small shared pieces (Open needs and My schedule use some of these too)
# ---------------------------------------------------------------------------
def when(ev) -> str:
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    return f"{start:%a %b} {start.day}, {rules.fmt_range(start, end)}"


DONE = "_rb_assign_done"  # the page's own line: a message, or (ok, message)
NOTES = "_rb_assign_notes"  # {where: (ok, message)}: the line for one card or row
# {where: (event ids, staff ids, draft[, cover])}: where the change a line says shows, as links under it
# (ui.where_it_shows, worked out when the line is drawn, from the schedule with the change in it).
LINKS = "_rb_assign_links"


def full_stop(title) -> str:
    """A booking's title at the end of a sentence: one period, never two (a title such as "Ski lesson · G.S."
    ends in its own)."""
    title = str(title)
    return title if title.endswith((".", "!", "?")) else f"{title}."


def note(message: str, where: str = "", ok: bool = True, shows: tuple | None = None) -> None:
    """Say what a button's callback did, for show_done(where) to draw in place on the run the click starts:
    no st.rerun, so a click is one run. `where` names the card or row it belongs to ("" is the page's own
    line); `ok=False` is a refusal, said in the same place. `shows`: (event ids, staff ids, draft) of the change,
    for the links under the line to where it shows (ui.where_it_shows); a new line at the same place drops the
    last one's."""
    links = st.session_state.setdefault(LINKS, {})
    links.pop(where, None)
    if shows is not None and ok:
        links[where] = shows
    if where:
        st.session_state.setdefault(NOTES, {})[where] = (ok, message)
    else:
        st.session_state[DONE] = (ok, message)


def shows_links(ctx: ui.Context, where: str, keep: bool = False) -> None:
    """The links under a line that says what was done (note's `shows`): where it shows now. Drawn once with the
    line, or kept with it (`keep`, as show_said keeps a save's line)."""
    found = st.session_state.get(LINKS, {})
    shows = found.get(where) if keep else found.pop(where, None)
    if shows and ctx is not None:
        ui.draw_links(ui.where_it_shows(ctx, *shows), f"shows-{where}")


def done(message: str) -> None:
    """Say what happened (it survives the rerun) and redraw with the change in the schedule."""
    st.session_state["_rb_assign_done"] = message
    st.rerun()


def publish_drafts(ctx: ui.Context, table: str, ids: list[int], summary: str) -> int:
    """Publish these drafts (the store checks the right again), then close the offers they fill
    (views/offer.close_filled): someone asked to pick up a shift a published assignment or duty now covers
    sees "Filled" instead of "Pick it up", and the manager's Home says "Filled another way". A draft fills
    nothing, so only publishing closes an offer. A published change to a duty becomes the duty's own
    (fold_into_duties). Returns how many people's offers closed."""
    ctx.store.publish(ctx.view.role, table, ids, summary)
    closed = close_offers(ctx.store, ctx.view.role, ctx.snap.mode, table, ids)
    if table == "assignments":
        fold_into_duties(ctx.store, ctx.view.role, ids)
    return closed


def fold_into_duties(store, role: str, ids: list[int]) -> None:
    """A published change of who is on a Roundup duty (a staff assignment on `duty-<id>`: a draft saved on a
    duty already published, or a swap from Conflicts) becomes the duty's own: the duty gets the person, and the
    assignment it now carries is removed. So one place says who is on a duty (the Duties tab reads it), and a
    later change to the duty can't leave two people on it. Only a change that takes the place of the person on
    the duty (or fills a duty nobody is on): one that adds someone beside them stays as it is, laid over the
    duty by planning.merge."""
    for i in ids:
        a = store.get("assignments", int(i))
        eid = str((a or {}).get("event_id") or "")
        if not a or a["kind"] != "staff" or a["status"] != PUBLISHED or not eid.startswith("duty-"):
            continue
        try:
            duty = store.get("duties", int(eid.removeprefix("duty-")))
        except ValueError:
            continue
        if duty is None:
            continue
        on_it = "" if planning.blank(duty.get("staff_id")) else str(duty["staff_id"])
        if on_it and on_it != ("" if planning.blank(a.get("replaces")) else str(a["replaces"])):
            continue
        what = f"{duty['title']}, {str(duty['day'])[:10]}"
        store.update("duties", int(duty["id"]), role, f"Published: a change of who is on {what}", action="published",
                     staff_id=a["value"])
        store.remove("assignments", int(i), role, f"Now part of the duty itself: {what}")


def _duty_changes(store, duty_ids: list[int]) -> list[int]:
    """Ids of the changes of who is on these duties still waiting as drafts (_duty_change)."""
    return [int(r["id"]) for i in duty_ids for r in store.rows("assignments", event_id=f"duty-{int(i)}").to_dict("records")
            if r["kind"] == "staff" and r["status"] == DRAFT]


def _duty_change(ctx: ui.Context, row: dict, value: str, summary: str, publish_now: bool) -> tuple[str, int]:
    """Put `value` on a Roundup duty; returns (table, id) of what was saved. A duty not published yet is a draft
    itself: it gets the person (published too with "Assign and publish"). A published duty never goes back to
    draft, which would take it off staff's and volunteers' pages and the TV board until someone published it
    again: published now, it changes at once; saved as a draft, the change waits beside it as a draft on the
    duty (planning.merge lays it over the duty, for people who plan only) until it's published, and then
    becomes the duty's own (fold_into_duties). A newer change takes the place of one still waiting."""
    role, duty_id = ctx.view.role, int(row["id"])
    if publish_now and not ctx.can("publish"):
        raise NotAllowed(f"{role} can't publish")
    for old in _duty_changes(ctx.store, [duty_id]):
        ctx.store.remove("assignments", old, role, f"Replaced by a newer draft: {summary}")
    if row["status"] != PUBLISHED:
        ctx.store.update("duties", duty_id, role, f"Draft: {summary}", staff_id=value, status=DRAFT)
        if publish_now:
            publish_drafts(ctx, "duties", [duty_id], f"Published: {summary}")
        return "duties", duty_id
    if publish_now:
        ctx.store.update("duties", duty_id, role, f"Published: {summary}", action="published", staff_id=value)
        close_offers(ctx.store, role, ctx.snap.mode, "duties", [duty_id])
        return "duties", duty_id
    return "assignments", ctx.store.add("assignments", role, f"Draft: {summary}", created_by_role=role, status=DRAFT,
                                        event_id=f"duty-{duty_id}", kind="staff", value=value,
                                        replaces=str(row.get("staff_id") or ""))


def close_offers(store, role: str, mode: str, table: str, ids: list[int]) -> int:
    """Close the offers still open for the shifts these published rows fill: an assignment's event, or the
    duty itself (its event is `duty-<id>`)."""
    if table == "duties":
        event_ids = [f"duty-{int(i)}" for i in ids]
    else:
        rows = [store.get(table, int(i)) for i in ids]
        event_ids = [str(r["event_id"]) for r in rows if r is not None and r.get("event_id")]
    return offer_view.close_filled(store, role, mode, event_ids) if event_ids else 0


def done_html(message: str, ok: bool = True) -> str:
    """One quiet line saying what a change did (a refusal on an orange edge), as answer.show_done draws it.
    No role=status: it is drawn again on every run, and a screen reader would repeat it. Its times, dates and
    names never split across lines (ui.keep_together)."""
    return (f"<div class='{'rb-ok' if ok else 'rb-attn'} rb-done'>{icons.icon('ok' if ok else 'block')}"
            f"{html.escape(ui.keep_together(message))}</div>")


def show_done(where: str = "", ctx: ui.Context | None = None) -> None:
    """What the last change did, in place: no toast. With no argument the page's own line (what done() or
    note(message) left); with `where`, the line note(message, where) left for that card or row. Shown once. With
    `ctx`, the links to where the change shows go under it (note's `shows`)."""
    if where:
        found = st.session_state.get(NOTES, {}).pop(where, None)
    else:
        found = st.session_state.pop(DONE, None)
    if not found:
        st.session_state.get(LINKS, {}).pop(where, None)
        return
    ok, msg = found if isinstance(found, tuple) else (True, found)
    st.markdown(done_html(msg, ok), unsafe_allow_html=True)
    shows_links(ctx, where)


def show_rest(prefix: str, start: int, ctx: ui.Context | None = None) -> None:
    """At the end of a list whose rows say what a click did in the row's place (note(message, f"{prefix}-{n}")):
    the lines for rows from `start` on, so one is never left unsaid when the list got shorter meanwhile."""
    left = st.session_state.get(NOTES, {})
    spots = [w for w in left if w.startswith(f"{prefix}-") and w[len(prefix) + 1:].isdigit()
             and int(w[len(prefix) + 1:]) >= start]
    for where in sorted(spots, key=lambda w: int(w[len(prefix) + 1:])):
        show_done(where, ctx)


def mode_note(ctx: ui.Context) -> str:
    if ctx.snap.mode == "sample" and C.DEMO_STORE == "private":
        return ("Sample data: your changes last until you reload the page, and nobody else sees them. "
                "Nothing here changes Outlook, Salesforce, GoMeddo or HandsOn Connect.")
    if ctx.snap.mode == "sample":
        return ("Sample data, shared: everyone using it sees your changes. Changes last until the sample data "
                "starts over (each night and whenever Roundup is updated). Nothing here changes Outlook, "
                "Salesforce, GoMeddo or HandsOn Connect.")
    return ("Saved on this computer only (data/raw/roundup.db). Nothing here changes Outlook, Salesforce, "
            "GoMeddo or HandsOn Connect.")


def problems_html(found: pd.DataFrame, none_text: str) -> str:
    """What a choice would break, in words, each with its severity spelled out (not just a color)."""
    if found.empty:
        return f"<div class='rb-ok'>✔︎ {html.escape(none_text)}</div>"
    items = []
    for v in found.to_dict("records"):
        conflict = v["severity"] == "conflict"
        items.append(f"<div class='rb-attn{'' if conflict else ' rb-attn-check'}'><span class='rb-kind'>"
                     f"{'⚠︎ Conflict' if conflict else 'ⓘ To check'}: {html.escape(v['rule'])}.</span> "
                     f"{html.escape(ui.keep_together(v['message']))}<span class='rb-fix'>"
                     f"{html.escape(ui.keep_together(v['recommendation']))}</span></div>")
    return "".join(items)


BUSY_THEN = "busy then, or over a staff rule"  # "Show everyone": someone who could do it, but not then


def _pick_label(ctx: ui.Context, p: dict, best: bool) -> str:
    """One person in the Person picker, in Who could cover's row words and order (views/needs.person_html): name
    and level, "Best fit" on the first, where they are then, role and department, and their week (hours this week,
    or a ski lesson's week of lessons, with "resort change" when taking it means one). Where they are comes before
    the rest, so a box too narrow for the whole label still shows it."""
    from .. import fixes
    role = "Intern · assists" if p.get("assists") is True else str(p.get("role") or "").capitalize()
    who = ", ".join(x for x in (role, str(p.get("department") or "")) if x)
    if p.get("list") in fixes.SKI_LIST_ABOUT:
        week = " · ".join(x for x in (str(p.get("words") or ""),
                                      "resort change" if p.get("list") == "resort_change" else "") if x)
    elif p.get("week_of") is not None:  # the booking's week named when it isn't this one, as the rows say it
        week = fixes.hours_words(p)
    else:
        week = f"{float(p.get('hours_this_week') or 0):g} h this week"
    return " · ".join(x for x in (str(p["name"]), ctx.levels.get(str(p["staff_id"]), ""),
                                  fixes.BEST_FIT if best else "", str(p.get("status") or ""), who, week) if x)


def _staff_options(ctx: ui.Context, ev, show_all: bool, instead: str = "") -> tuple[list[str], dict[str, str]]:
    """The Person picker: who could do the booking, in the one order every list of them uses (fixes.rank_people:
    qualified, free for the whole booking, already at work, within their usual hours, the fewest hours this week,
    My programs), the first marked "Best fit"; on a ski sheet lesson only people checked off for it (its Who could
    cover lists). `instead`: whom the pick takes the place of (a booking with no program draws on their department
    too). Never anyone on it, nor who said they can't make it, as in Who could cover: put back on, they'd come
    straight off again (planning._apply_declines) until they confirm it themselves. "Show everyone" adds the rest
    of the staff by name, each with why they aren't listed (fixes.left_out's words, or not in the booking's pool)."""
    from .. import fixes, skicover
    evd = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
    ski = skicover.inputs(ctx.snap)
    ranked = fixes.rank_people(evd, ctx.snap.events, ctx.snap.staff, ctx.plans, instead_of=instead or "",
                               mine=ctx.view.programs, ski=ski)
    labels = {str(p["staff_id"]): _pick_label(ctx, p, p.get("best") is True) for p in ranked}
    ids = list(labels)
    if show_all:
        out = set(evd.get("staff") or []) | offers.decliners(evd, ctx.plans)
        staff = ctx.snap.staff
        rest = staff[(staff["role"] != "volunteer") & ~staff["staff_id"].isin(ids)
                     & ~staff["staff_id"].isin(list(out))].sort_values("name")
        why = {str(p["staff_id"]): w for p, w in fixes.left_out(evd, ctx.snap.events, staff, ctx.plans, set(ids),
                                                               instead_of=instead or None, ski=ski)}
        then = (staff[staff["staff_id"] == instead].to_dict("records") or [None])[0] if instead else None
        pool = fixes.pool_words(evd, then)
        could = set(why) | fixes.qualified_ids(evd, staff, instead_of=instead or "", ski=ski)
        for r in rest.to_dict("records"):
            sid = str(r["staff_id"])
            reason = why.get(sid) or (BUSY_THEN if sid in could or not pool else f"not {pool}")
            labels[sid] = f"{ctx.with_level(sid)} · {reason}"
            ids.append(sid)
    return ids, labels


def _busy(ctx: ui.Context, ev, column: str) -> set[str]:
    """Names already on `column` (vehicles, rooms, equipment) at the event's time."""
    act = rules.active(ctx.snap.events)
    hit = act[(act["start"] < ev["end"]) & (act["end"] > ev["start"]) & (act["event_id"] != ev["event_id"])]
    return {x for xs in hit[column] for x in xs}


TRAILER = C.VEHICLE_KINDS.get("TR", "Trailer")  # a vehicle that carries no one: never a trip's only vehicle


def _kind_word(name) -> str:
    """'Van' of 'Van 03': a vehicle's kind, the first word of its name on the resource list ("" for one word)."""
    parts = str(name or "").split()
    return parts[0] if len(parts) > 1 else ""


def _horse_lessons(ctx: ui.Context, day: date, names: set[str]) -> dict[str, int]:
    """Each horse's lessons on `day`, as the horse_work_limit rule counts them (rules._horse_rows: the timed
    bookings on that day that name it, Roundup's published plans in)."""
    act = rules.active(ui.on_day(ctx.snap.events, day))
    act = act[~act["all_day"].astype(bool) & (act["start"].dt.date == day)] if not act.empty else act
    counts: dict[str, int] = {}
    for eq in act["equipment"] if not act.empty else []:
        for h in dict.fromkeys(eq):
            if h in names:
                counts[h] = counts.get(h, 0) + 1
    return counts


def _resource_options(ctx: ui.Context, ev, kind: str, instead: str = "") -> tuple[list[str], dict[str, str]]:
    """The picker for a horse, a room or a vehicle, free ones first. A horse says that day's lessons against its
    daily limit ("Bramble · 2 lessons that day, at most 4"), the ones under it first, then the fewest lessons. A
    vehicle of the kind it replaces (`instead`), or of the kind already on the trip, comes first, with its seats
    where the resource list has them; a trailer only in place of a trailer or beside a vehicle that carries the
    people: never a trip's only vehicle."""
    day = pd.Timestamp(ev["start"]).date()
    res = ctx.snap.resources
    if kind == "horse":
        roster = planning.roster(ctx.plans, res)
        busy = _busy(ctx, ev, "equipment")
        lessons = _horse_lessons(ctx, day, set(roster["name"]))
        labels, keys = {}, {}
        for r in roster.to_dict("records"):
            h = r["name"]
            if h in ev["equipment"]:
                continue
            out = planning.horse_out(ctx.plans, h, day)
            n, most = lessons.get(h, 0), r.get("daily_limit")
            most = int(most) if most is not None and pd.notna(most) and int(most) > 0 else None
            load = ui.plural(n, "lesson") + " that day" + (f", at most {most}" if most else "")
            labels[h] = " · ".join(x for x in (h, f"out: {out.lower()}" if out else load,
                                              "booked then" if h in busy and not out else "") if x)
            keys[h] = (bool(out), h in busy, bool(most) and n + 1 > most, n, h)
        return sorted(labels, key=keys.get), labels
    column, types = {"room": ("rooms", ("room", "lodge room", "area")), "vehicle": ("vehicles", ("vehicle",))}[kind]
    busy = _busy(ctx, ev, column)
    pool = res[res["resource_type"].isin(types) & ~res["resource_id"].isin(ev[column])]
    if kind == "vehicle":
        movers = [w for w in (_kind_word(ctx.resource_name(v)) for v in ev[column]) if w and w != TRAILER]
        want = _kind_word(ctx.resource_name(instead)) if instead else (movers[0] if movers else "")
        trailers = want == TRAILER or (not instead and bool(movers))
        labels, keys = {}, {}
        for r in pool.to_dict("records"):
            rid, word = r["resource_id"], _kind_word(r["name"])
            if word == TRAILER and not trailers:
                continue
            seats = r.get("seats")
            seats = f"{int(seats)} seats" if seats is not None and pd.notna(seats) and int(seats) > 0 else ""
            labels[rid] = " · ".join(x for x in (str(r["name"]), seats, "booked then" if rid in busy else "free") if x)
            keys[rid] = (rid in busy, bool(want) and word != want, str(r["name"]))
        return sorted(labels, key=keys.get), labels
    labels = {r["resource_id"]: f"{r['name']} · {'booked then' if r['resource_id'] in busy else 'free'}"
              for r in pool.to_dict("records")}
    order = sorted(labels, key=lambda n: (n in busy, labels[n]))
    return order, labels


def on_event(ctx: ui.Context, ev, kind: str) -> list[tuple[str, str]]:
    """(value, label) for who or what of this kind is on the event now: what a choice can take the place of.
    Volunteers are never named."""
    if kind == "staff":
        return [(s, ctx.staff_name(s)) for s in ev["staff"] if s not in ctx.volunteer_ids]
    horses = set(planning.roster(ctx.plans, ctx.snap.resources)["name"])
    if kind == "horse":
        return [(h, h) for h in ev["equipment"] if h in horses]
    if kind == "equipment":
        return [(e, e) for e in ev["equipment"] if e not in horses]
    column = planning.KIND_COLUMN.get(kind)
    return [(r, ctx.resource_name(r)) for r in ev[column]] if column else []


def on_it_now(ctx: ui.Context, ev) -> list[str]:
    """The line above the Assign form: who and what is on the booking now, as Home, My schedule and the TV
    board have it. Someone who said they can't make it is off it ("Pat E. can't make it", never under
    Staff); volunteers' answers aren't this form's business, and their names never show here."""
    named = ui.who(ev, ctx, short=False)
    answers = planning.answers_on(ctx.plans, ev["event_id"]) if ctx.plans is not None else []
    gone = [r for r in answers if r["state"] == "declined" and str(r["staff_id"]) not in ctx.volunteer_ids]
    have = [f"Staff: {', '.join(named['teach'])}" if named["teach"] else "No staff yet",
            *[ui.answer_line(ctx, r) for r in gone],
            f"Vehicles: {', '.join(ev['vehicles'])}" if ev["vehicles"] else "",
            f"Horses and equipment: {', '.join(ev['equipment'])}" if ev["equipment"] else ""]
    return [x for x in have if x]


def _with_ski_rules(ctx: ui.Context, ev, asg: dict, found: pd.DataFrame) -> pd.DataFrame:
    """planning.preview's hits, and on a ski sheet lesson the must-rules the person picked would break there
    (AUD-08 not checked off, AUD-09 can't teach it then: views/ski_cover.pick_problems), which no check in
    rules.run_all_checks runs. A broken one is a conflict like any other: the pick then saves as a draft only
    (save_buttons)."""
    if asg.get("kind") != "staff":
        return found
    from . import ski_cover  # it imports this module
    more = ski_cover.pick_problems(ctx, ev, str(asg["value"]), str(asg.get("replaces") or ""), beside=found)
    return found if more.empty else more if found.empty else pd.concat([found, more], ignore_index=True)


def assign_form(ctx: ui.Context, event_id: str, kind: str = "staff", key: str = "asg", replaces: str = "",
                heading: bool = True, on_save=None) -> None:
    """Pick a person, horse, room, vehicle or equipment for one event, see what it would break, add a draft.
    "Instead of" makes it a swap: the choice takes that person's or resource's place (`replaces`); from
    Conflicts it comes preset with the one in the conflict. What a save did is said here, at the top of the form
    (in the pop-up it's in), and the form starts over. `heading=False`: the booking's title and time are already
    the heading above it (a card on the Someone called out page). `on_save`: save_buttons' own, for the Assign
    pop-up (views/fill.py), which says what a save did in its own line."""
    ev = ctx.event(event_id)
    if ev is None:
        st.info("This event isn't in the current snapshot any more.")
        return
    if heading:
        ui.subsection(ui.keep_together(f"{ev['title']} · {when(ev)}"))  # never "3:00 / PM" on a phone
    show_said(ctx, key)
    st.caption(" · ".join(on_it_now(ctx, ev)))
    if not ctx.can("assignments"):
        st.info(f"Viewing as {ctx.view.role}: you can see plans but not change them. Program managers and "
                "Leadership assign here.")
        return
    duty = ev["source"] == planning.SOURCE  # a Roundup duty: the person goes on the duty itself
    kinds = ["staff"] if duty else list(ASSIGN_KINDS)
    if len(kinds) > 1:
        kind = st.segmented_control("Assign", kinds, default=kind if kind in kinds else "staff", key=f"{key}-kind",
                                    format_func=KIND_WORDS.get, required=True) or "staff"
    else:
        kind = kinds[0]
    instead = NOBODY
    current = [] if duty else on_event(ctx, ev, kind)
    if current:
        opts = [NOBODY, *[v for v, _ in current]]
        names = {NOBODY: "Nobody: add to the booking", **dict(current)}
        instead = st.selectbox("Instead of", opts, index=opts.index(replaces) if replaces in opts else 0,
                               format_func=names.get, key=f"{key}-instead-{kind}",
                               help="Pick who or what your choice replaces on this booking (a swap). "
                                    "Nobody adds it alongside.") or NOBODY
    value = None
    if kind == "staff":
        show_all = st.toggle("Show everyone, not only who's free", key=f"{key}-all",
                             help="Free = no other booking then, and within the hours and days-off rules.")
        ids, labels = _staff_options(ctx, ev, show_all, instead)
        if not ids:
            st.markdown("<div class='rb-attn'>No one on staff is free then without breaking a staff rule. Switch on "
                        "“Show everyone” to see the rest.</div>", unsafe_allow_html=True)
        else:
            value = st.selectbox("Person", ids, format_func=labels.get, key=f"{key}-who", index=None,
                                 placeholder="Pick someone",  # short: a phone's box cut the longer one with "…"
                                 help="Free people come first, and among them, those already at work then.")
        st.caption("Volunteers aren't listed by name: the volunteer team finds volunteers in HandsOn Connect.")
    elif kind == "equipment":
        value = st.text_input("Equipment", key=f"{key}-eq", max_chars=60,
                              placeholder="For example: Bi-ski 3, Adaptive bike 2").strip() or None
    else:
        ids, labels = _resource_options(ctx, ev, kind, instead)
        if not ids:
            st.info(f"No {kind}s known yet. They appear here once a booking or the roster names them.")
        else:
            value = st.selectbox(KIND_WORDS[kind].replace("A ", "").title(), ids, format_func=labels.get,
                                 key=f"{key}-{kind}", index=None, placeholder="Pick one (free first)")
    if not value:
        return
    asg = {"event_id": str(ev["event_id"]), "kind": kind, "value": value, "replaces": instead}
    if duty:
        row = ctx.store.get("duties", int(str(ev["event_id"]).split("-", 1)[1]))
        # replace() copies only the fields (Plans keeps a private cache in __dict__ that its __init__ refuses).
        others = dc_replace(ctx.plans, duties=ctx.plans.duties[ctx.plans.duties["id"] != row["id"]])
        base = ctx.snap.events[ctx.snap.events["event_id"] != ev["event_id"]]
        found = planning.preview(base, ctx.snap.staff, ctx.snap.resources, others, duty={**row, "staff_id": value})
    else:
        found = _with_ski_rules(ctx, ev, asg, planning.preview(ctx.snap.events, ctx.snap.staff, ctx.snap.resources,
                                                               ctx.plans, assignment=asg))
    st.markdown(problems_html(found, "No conflicts with the rules Roundup checks."), unsafe_allow_html=True)
    conflicts = int((found["severity"] == "conflict").sum()) if not found.empty else 0
    what = ctx.staff_name(value) if kind == "staff" else ctx.resource_name(value)
    if instead:
        what += f" instead of {dict(current).get(instead, instead)}"
    summary = f"{what} on {ev['title']} ({when(ev)})"
    save_buttons(ctx, asg, summary, what, str(ev["title"]), key, conflicts, on_save=on_save)


def save_buttons(ctx: ui.Context, asg: dict, summary: str, what: str, title: str, key: str, conflicts: int,
                 on_save=None) -> None:
    """Assign and publish, then Save as a draft: the Assign form's and a best fit's (Details) buttons, the same
    everywhere. Covering a booking is often urgent (someone called out this morning): one click puts it
    everywhere, so Home, the Calendar and the TV board show it at once. A draft is for planning ahead; it reaches
    no one until it's published on Assignments → Drafts. With a conflict, only a draft (fix it or publish later).
    Side by side, the yes first (ui.action_button); each a callback (save_assignment, or `on_save`, called with the
    same arguments), so a click is one run."""
    args = (ctx, asg, summary, what, title, key)
    save = on_save or save_assignment
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"{key}-acts"):
        if ctx.can("publish") and not conflicts:
            ui.action_button("publish", "Assign and publish", f"{key}-publish", f"Assign and publish: {summary}",
                             help="Puts it on everyone's Home and the Calendar now, and on the TV board within "
                                  f"{C.TV_REFRESH_SECONDS} seconds.", on_click=save, args=(*args, True))
            st.button("Save as a draft", key=f"{key}-add", icon=":material/edit_note:", on_click=save,
                      args=(*args, False),
                      help="Only people who plan see a draft until it's published on Assignments → Drafts.")
        else:
            st.button("Save as a draft anyway" if conflicts else "Save as a draft", key=f"{key}-add",
                      type="secondary" if conflicts else "primary", icon=":material/edit_note:", on_click=save,
                      args=(*args, False),
                      help="Drafts show only to people who plan; publish them on Assignments → Drafts.")


UNDO = "_rb_assign_undo"  # {where: (assignment id, who, title)}: what a just-published best fit's Undo takes back
SAID = "-said"  # the end of a save's spot (save_assignment): its line stays until the next save there


def show_said(ctx: ui.Context, key: str) -> None:
    """What save_buttons just did (note at `key`-said), in place, with the links to where it shows (the Calendar on
    its day, the person's week, Open needs while a need is left) and Undo beside an assignment it published. The line
    stays, Undo too, until the next save in the same place or until the pop-up it's in closes (forget_said)."""
    where = f"{key}{SAID}"
    found = st.session_state.get(NOTES, {}).get(where)
    if not found:
        return
    ok, msg = found if isinstance(found, tuple) else (True, found)
    st.markdown(done_html(msg, ok), unsafe_allow_html=True)
    shows_links(ctx, where, keep=True)
    undo = st.session_state.get(UNDO, {}).get(where)
    if undo and len(undo) > 3 and ctx.can("assignments") and still_saved(ctx.store, undo[0], undo[3]):
        row_id, what, title, expect = undo  # nothing to take back once it's gone, or changed since
        ui.action_button("undo", "Undo", f"{key}-undo", f"Undo: {what} on {title}", on_click=undo_assignment,
                         args=(ctx, row_id, what, title, where, expect))


def forget_said() -> None:
    """A pop-up closed: the lines its saves left (show_said) and their Undo go with it."""
    for name in (NOTES, UNDO, LINKS):
        kept = st.session_state.get(name, {})
        for where in [w for w in kept if str(w).endswith(SAID)]:
            kept.pop(where, None)


NOTHING_TO_UNDO = "Nothing left to undo: it was changed or taken back since."


def still_saved(store, row_id, expect) -> bool:
    """Is the assignment an Undo remembers (its id and store.saved_row) still in the store as it saved it? Never
    without what it saved: an id alone may name a newer row."""
    if store is None or not expect or row_id is None:
        return False
    return rstore.same_row(store.get("assignments", int(row_id)), expect)


def forget_undone(ids) -> None:
    """Rows just taken back: every other line that said it saved one of them goes, with its Undo and links (a save's
    line here, Change this booking's, the Assign pop-up's), so no Undo stays on screen for a row that's gone."""
    from . import edit
    ids = {int(i) for i in ids}
    for name in (UNDO, edit.UNDO):
        kept = st.session_state.get(name, {})
        for where, val in list(kept.items()):
            saved = (val[0] if isinstance(val[0], (list, tuple)) else [val[0]]) if val else []
            if ids & {int(i) for i in saved}:
                kept.pop(where, None)
                for other in (NOTES, LINKS):
                    st.session_state.get(other, {}).pop(where, None)
    filled = st.session_state.get(FILLED) or {}
    for eid in [e for e, d in filled.items() if d.get("row_id") is not None and int(d["row_id"]) in ids]:
        filled.pop(eid, None)


def undo_assignment(ctx: ui.Context, row_id: int, what: str, title: str, where: str,
                    expect: dict | None = None) -> None:
    """Undo (a callback): take back an assignment just published from a best fit, said in the same place. Only the
    row it saved (`expect`): one changed or taken back since is left alone, and it says there's nothing to undo."""
    st.session_state.get(UNDO, {}).pop(where, None)
    try:
        gone = bool(expect) and ctx.store.remove("assignments", int(row_id), ctx.view.role,
                                                 f"Undone: {what} on {title}", expect=expect)
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    if not gone:
        note(NOTHING_TO_UNDO, where, ok=False)
        return
    forget_undone([row_id])
    who, _, back = what.partition(" instead of ")  # a swap: the one it replaced is back on it
    note(f"Undone: {who} is off {title} again" + (f", and {back} is back on it." if back else "."), where)


def duty_row(store, event_id) -> dict | None:
    """The duties row behind a Roundup duty's event id ("duty-<id>"), or None for any other booking."""
    eid = str(event_id)
    return store.get("duties", int(eid[5:])) if eid.startswith("duty-") and eid[5:].isdigit() else None


def save_assignment(ctx: ui.Context, asg: dict, summary: str, what: str, title: str, key: str,
                    publish_now: bool) -> dict:
    """Save a choice from the Assign form or a best fit in Details (a callback, so a click is one run): published
    at once (the store checks the right again), or as a draft. A Roundup duty gets the person itself
    (_duty_change). Said at the top of the form (`key`-said), and the form starts over with nothing picked, so
    a second click can't add it twice. Returns what it did, for a caller that says it in its own words (the
    Assign pop-up, views/fill.py): {"ok", "row_id" (the assignment, None for a duty), "closed" (offers it closed),
    "duty", "after" (the words said after "It's on Home…")}."""
    where = f"{key}{SAID}"
    duty, closed, new_id = False, 0, None
    st.session_state.get(UNDO, {}).pop(where, None)  # the last save's Undo here goes with its line
    try:
        row = duty_row(ctx.store, asg["event_id"])
        duty = row is not None
        if duty:
            _duty_change(ctx, row, asg["value"], summary, publish_now=publish_now)
        else:
            new_id = ctx.store.add("assignments", ctx.view.role, f"Draft: {summary}",
                                   created_by_role=ctx.view.role, status="draft", **asg)
            if publish_now:
                closed = publish_drafts(ctx, "assignments", [new_id], f"Published: {summary}")
                if not closed:  # Undo couldn't open again the offers this closed: no Undo then
                    st.session_state.setdefault(UNDO, {})[where] = (
                        new_id, what, title, rstore.saved_row(ctx.store.get("assignments", new_id)))
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return {"ok": False}
    for k in (f"{key}-who", f"{key}-eq", f"{key}-{asg['kind']}", f"{key}-instead-{asg['kind']}"):
        st.session_state.pop(k, None)  # nothing picked: nothing to add twice
    after = ""
    # Where it shows, as links under the line: the Calendar on its day, the person's week, Open needs if a need is
    # left (a draft: the Calendar and Review the draft).
    shows = ([str(asg["event_id"])], [str(asg["value"])] if asg.get("kind") == "staff" else [], not publish_now)
    if publish_now:
        after = (" To change it, use Assignments → Duties." if duty else
                 " The person asked to pick it up sees it's filled." if closed == 1 else
                 f" The {closed} people asked to pick it up see it's filled." if closed else "")
        note(f"Assigned: {what} on {full_stop(title)} It's on Home and the Calendar now, and on the TV board within "
             f"{C.TV_REFRESH_SECONDS} seconds.{after}", where, shows=shows)
    else:
        note(f"Draft added: {what} on {full_stop(title)} Publish it on Assignments → Drafts.", where, shows=shows)
    return {"ok": True, "row_id": new_id, "closed": closed, "duty": duty, "after": after.strip()}


ASSIGN = "_rb_assign"  # the Assign pop-up that is open (views/fill.py), routed by ui.show_details
FILLED = "_rb_fill_done"  # what a save in it did, said there until it closes (views/fill.py)


def _open_assign(event_id: str, kind: str = "staff", replaces: str = "", why: str = "", *, page: str = "",
                 pick: str = "", hit: str = "") -> None:
    """Open the Assign pop-up (views/fill.py) for one event on the kind given ("staff", "room", "vehicle",
    "horse"), with "Instead of" preset (`replaces`, Conflicts' Fix it, a need from time off) and why in words
    (`why`). `page`: the page it opens over (by default the page Details was open on, else the next page to ask
    ui.show_details); `pick`: someone already picked (an Assign beside a name in Details); `hit`: the conflict it
    came from. Details closes: one pop-up at a time."""
    page = page or (st.session_state.get("_rb_dialog") or {}).get("page", "")
    ui._close_details()
    st.session_state[ASSIGN] = {"event_id": str(event_id), "kind": kind or "staff", "replaces": replaces or "",
                                "why": why or "", "page": page, "pick": pick or "", "hit": hit or ""}
    st.session_state.pop(FILLED, None)
    prefixes = (f"dlg-{event_id}-", f"fill-{ui.wkey(event_id)}-")
    for k in [k for k in st.session_state if isinstance(k, str) and k.startswith(prefixes)]:
        del st.session_state[k]  # earlier choices in this pop-up would override the preset


def _close_assign() -> None:
    st.session_state.pop(ASSIGN, None)
    st.session_state.pop(FILLED, None)
    forget_said()  # what its saves said goes with the pop-up


def from_address() -> None:
    """Open the Assign pop-up for the event the address names (?event=: an older link, To do's "Find someone"
    for several bookings keeps ?ids=). Used once: it comes out of the address, so a reload or a later visit
    doesn't open the pop-up again, and the same link followed again does. ui.show_details draws it."""
    asked = st.query_params.get("event")
    if asked:
        del st.query_params["event"]
        _open_assign(asked, "staff", page=PAGE)


# ---------------------------------------------------------------------------
# Tab: Needs someone
# ---------------------------------------------------------------------------
def _behind_pop_up(ctx: ui.Context):
    """The booking the Assign pop-up is open for, or opens for on this run (the address's ?event=, from an
    event's Details), or None."""
    a = st.session_state.get("_rb_assign")
    eid = (a.get("event_id") if a else None) or st.query_params.get("event")  # ?event= is used once (above)
    return ctx.by_id.get(eid) if eid else None


FROM_TODO = "ids"  # ?ids=<event ids, comma between>: the bookings a To do row counted (todo._no_instructor)
NEED_KINDS = ["instructor", "staff", "horse"]  # what Needs someone lists (volunteer spots are Open needs')


def from_todo() -> list[str]:
    """The bookings To do sent here (?ids=), in its order; [] without them."""
    return [i for i in dict.fromkeys(str(st.query_params.get(FROM_TODO) or "").split(",")) if i]


def _show_all_needs() -> None:
    """"Show all" beside the bookings from To do: the tab lists what its own filters pick again, and stays open
    (?tab=needs: Your changes comes first for a role that plans)."""
    if FROM_TODO in st.query_params:
        del st.query_params[FROM_TODO]
        st.query_params["tab"] = "needs"


def _needs_tab(ctx: ui.Context, day: date) -> None:
    behind = _behind_pop_up(ctx)
    if behind is not None:  # the page behind the pop-up names its booking, never "nothing needs a person"
        st.markdown(f"<div class='rb-note'>{icons.icon('needs')}<span>"
                    f"{html.escape(needs_mod.focus_line(needs_mod.booking_focus(behind)))}</span></div>",
                    unsafe_allow_html=True)
    c1, c2 = st.columns([1, 1.4], vertical_alignment="bottom")
    span = c1.segmented_control("Show", ["Next 7 days", "Next 14 days"], default="Next 14 days", key="asg_span",
                                required=True) or "Next 14 days"
    shown = ui.program_choice(ctx, "asg_dept", container=c2)
    last = day + timedelta(days=6 if span == "Next 7 days" else 13)
    events = ctx.fold_ski(ui.in_range(ctx.snap.events, day, last))
    if shown is not None:
        events = events[events["department"].isin(shown)]
    # A hidden Salesforce twin's needs on the row that shows it (ctx.needs_of), as Open needs and To do count them.
    found = needs_mod.open_needs(events, day, last, needs_for=ctx.needs_of)
    found = found[found["kind"].isin(NEED_KINDS)]
    picked = from_todo()
    if picked:  # To do's "Find an instructor for 12 lessons": those 12, whatever the filters, until Show all
        mine = ctx.fold_ski(ctx.snap.events[ctx.snap.events["event_id"].isin(picked)])
        sent = needs_mod.open_needs(mine, needs_for=ctx.needs_of)
        sent = sent[sent["kind"].isin(NEED_KINDS)] if not sent.empty else sent
        n = int(sent["event_id"].nunique()) if not sent.empty else 0
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key="asg_from_todo"):
            words = f"The {n} from To do" if n else "Nothing from To do needs anyone now"
            st.markdown(f"<div class='rb-note'>{icons.icon('needs')}<span>{html.escape(words)}</span></div>",
                        unsafe_allow_html=True)
            # As the Calendar's and the ski Audit's "Show all" beside what a list is narrowed to.
            st.button(f"Show all {int(found['event_id'].nunique()) if not found.empty else 0}", key="asg_show_all",
                      type="tertiary", icon=":material/close:", on_click=_show_all_needs,
                      help="Every booking the filters above pick that still needs someone.")
        found = sent
        if found.empty:
            return
    if found.empty:
        st.markdown(f"<div class='rb-ok'>✔︎ Nothing {'else ' if behind is not None else ''}needs a person or a "
                    f"horse {day:%b} {day.day} – {last:%b} {last.day}.</div>", unsafe_allow_html=True)
        return
    st.caption(f"{ui.plural(int(found['event_id'].nunique()), 'booking')} still need someone. Volunteer needs "
               "are on Open needs: the volunteer team fills them in HandsOn Connect.")
    for d, rows in found.groupby("date", sort=True):
        ui.subsection(f"{d:%A, %B} {d.day}")
        for i, need in enumerate(rows.to_dict("records")):
            k = needs_mod.KINDS[need["kind"]]
            c1, c2, c3 = st.columns([6, 1.2, 1.2], vertical_alignment="center", gap="small")
            c1.markdown(f"<div class='rb-attn rb-attn-needs'><span class='rb-kind'>{icons.icon(k['icon'])} "
                        f"{html.escape(k['head'])}:</span> {html.escape(need['title'])} · "
                        f"{html.escape(rules.fmt_range(need['start'], need['end']))}"
                        f"<span class='rb-fix'>{html.escape(need['detail'])}</span></div>", unsafe_allow_html=True)
            key = ui.wkey("asg-n", need["event_id"], need["kind"], i)
            if ctx.can("assignments"):
                c2.button("Assign", key=key, icon=":material/person_add:", type="tertiary",
                          on_click=_open_assign, args=(need["event_id"], "horse" if need["kind"] == "horse" else "staff"))
                ui.name_button(key, f"Assign: {need['title']}")
            key = ui.wkey("asg-d", need["event_id"], need["kind"], i)
            c3.button("Details", key=key, icon=":material/open_in_new:", type="tertiary",
                      on_click=ui.open_details, args=([need["event_id"]], PAGE, need["title"]))
            ui.name_button(key, f"Details: {need['title']}")


# ---------------------------------------------------------------------------
# Tab: Duties
# ---------------------------------------------------------------------------
# The kind of duty the Add a duty form opens on, by the program it opens on (any other: "Other duty").
DUTY_KIND_FOR = {"Equestrian": "barn", "Recreation": "opening", "Adventure": "opening"}


def _repeat_days(first: date, how: str, until: date) -> list[date]:
    if how == "Once" or until <= first:
        return [first]
    out, d = [], first
    while d <= until and len(out) < 60:
        if how == "Every weekday" and d.weekday() < 5 or how == "Every day" or \
                how == "Every week" and d.weekday() == first.weekday():
            out.append(d)
        d += timedelta(days=1)
    return out


def _duty_form(ctx: ui.Context, day: date) -> None:
    kinds = list(DUTY_KINDS)
    depts = sorted(d for d in C.DEPARTMENTS if d != C.UNASSIGNED)
    mine = ctx.view.department if ctx.view.department in depts else ("Equestrian" if "Equestrian" in depts else depts[0])
    c1, c2 = st.columns(2)
    # The kind opens on what the program's duties usually are: barn chores for Equestrian, opening for Recreation.
    kind = c1.selectbox("Kind of duty", kinds, index=kinds.index(DUTY_KIND_FOR.get(mine, "other")),
                        format_func=DUTY_KINDS.get, key="duty_kind")
    title = c2.text_input("Name on the schedule", key="duty_title", max_chars=60,
                          placeholder=DUTY_KINDS[kind]).strip() or DUTY_KINDS[kind]
    c1, c2, c3 = st.columns([1.3, 1, 1])
    dept = c1.selectbox("Program", depts, index=depts.index(mine), key="duty_dept")
    first = c2.date_input("Day", value=day, key="duty_day", format="MM/DD/YYYY")
    c4, c5 = c3.columns(2)
    t1 = c4.time_input("From", value=time(8, 0), key="duty_from", step=900)
    t2 = c5.time_input("To", value=time(9, 0), key="duty_to", step=900)
    if t2 <= t1:
        st.warning("The end time is before the start time.")
        return
    c1, c2 = st.columns([1.3, 2])
    how = c1.segmented_control("Repeat", ["Once", "Every weekday", "Every day", "Every week"], default="Once",
                               key="duty_repeat", required=True) or "Once"
    until = first
    if how != "Once":
        until = c2.date_input("Until", value=first + timedelta(days=13), min_value=first,
                              max_value=first + timedelta(days=90), key="duty_until", format="MM/DD/YYYY")
    days = _repeat_days(first, how, until)
    start, end = pd.Timestamp(datetime.combine(first, t1)), pd.Timestamp(datetime.combine(first, t2))
    free = needs_mod.who_is_free(ctx.snap.events, ctx.snap.staff, start, end, "", ctx.plans)
    labels = {"": "Nobody yet (shows on Open needs)"}
    labels |= {r["staff_id"]: " · ".join(x for x in (r["name"], r["status"], r["usual"]) if x)
               for r in free.to_dict("records")}
    rest = ctx.snap.staff[(ctx.snap.staff["role"] != "volunteer") & ~ctx.snap.staff["staff_id"].isin(labels)]
    labels |= {r["staff_id"]: f"{r['name']} · busy then, or over a staff rule"
               for r in rest.sort_values("name").to_dict("records")}
    c1, c2 = st.columns([2, 1.3])
    who = c1.selectbox("Who", list(labels), format_func=labels.get, key="duty_who",
                       help=f"Free on {first:%a %b} {first.day} at that time come first.")
    where = c2.text_input("Where (optional)", key="duty_where", max_chars=60)
    row = {"title": title, "kind": kind, "department": dept, "day": first.isoformat(),
           "start_time": t1.strftime("%H:%M"), "end_time": t2.strftime("%H:%M"), "staff_id": who, "location": where}
    if who:
        found = planning.preview(ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, duty=row)
        st.markdown(problems_html(found, f"No conflicts for {ctx.staff_name(who)} on {first:%a %b} {first.day}."),
                    unsafe_allow_html=True)
    n = len(days)
    if st.button(f"Add {ui.plural(n, 'duty', 'duties')} as drafts" if n > 1 else "Add as a draft",
                 key="duty_add", type="primary", icon=":material/add:"):
        for d in days:
            ctx.store.add("duties", ctx.view.role, f"Draft duty: {title}, {d:%a %b} {d.day}"
                          + (f", {ctx.staff_name(who)}" if who else ", nobody yet"),
                          **{**row, "day": d.isoformat()}, status="draft", created_by_role=ctx.view.role)
        done(f"Added {ui.plural(n, 'draft duty', 'draft duties')}. Publish them from the Drafts tab.")


def _duty_table(ctx: ui.Context, duties: pd.DataFrame) -> pd.DataFrame:
    """Who is on each duty as published; a change saved as a draft on a published duty (_duty_change) is named
    in Status until it's published, so the table never hides that one is waiting."""
    a = ctx.plans.assignments
    waiting = {} if a.empty else {
        str(r["event_id"]): r["value"] for r in a.to_dict("records")
        if r["kind"] == "staff" and r["status"] == DRAFT and str(r["event_id"]).startswith("duty-")}
    rows = []
    for d in duties.to_dict("records"):
        day = date.fromisoformat(str(d["day"])[:10])
        start = datetime.combine(day, planning._t(d["start_time"]))
        end = datetime.combine(day, planning._t(d["end_time"]))
        change = waiting.get(f"duty-{int(d['id'])}")
        status = "✎ Draft" if d["status"] == DRAFT else "✔︎ Published"
        if change is not None and d["status"] != DRAFT:
            status += f" · ✎ draft change to {ctx.staff_name(change)}"
        rows.append({"Day": f"{day:%a %b} {day.day}", "Time": rules.fmt_range(start, end), "Duty": d["title"],
                     "Who": ctx.staff_name(d["staff_id"]) if d["staff_id"] else "⚠︎ Needs someone",
                     "Program": d["department"], "Where": d["location"] or "", "Status": status})
    return pd.DataFrame(rows, columns=["Day", "Time", "Duty", "Who", "Program", "Where", "Status"])


def _duties_tab(ctx: ui.Context, day: date) -> None:
    duties = ctx.plans.duties
    last = day + timedelta(days=13)
    hidden = 0
    if not duties.empty:
        d = duties["day"].astype(str).str[:10]
        duties = duties[(d >= day.isoformat()) & (d <= last.isoformat())].sort_values(["day", "start_time"])
        if ctx.view.programs:  # My programs' duties only (every program's when none are picked)
            mine = duties["department"].isin(ctx.view.programs)
            hidden, duties = int((~mine).sum()), duties[mine]
    if ctx.can("duties"):
        with st.expander("Add a duty", icon=":material/add_task:", expanded=duties.empty):
            _duty_form(ctx, day)
    where = f" in {ui.programs_phrase(ctx.view.programs)}" if ctx.view.programs else ""
    verb = "isn't" if hidden == 1 else "aren't"
    left_out = (f" {ui.plural(hidden, 'duty', 'duties')} in other programs {verb} shown (My programs, in the side "
                "menu)." if hidden else "")
    if duties.empty:
        show_done(DUTIES)  # the last one removed: said here
        st.info(f"No duties planned{where} {day:%b} {day.day} – {last:%b} {last.day}.{left_out}")
        return
    st.caption(f"{ui.plural(len(duties), 'duty', 'duties')}{where} {day:%b} {day.day} – {last:%b} {last.day}: barn "
               f"chores, opening and closing, schooling, trainings and the rest of the work that isn't a booking."
               f"{left_out}")
    table = _duty_table(ctx, duties)
    if not ctx.can("duties"):
        ui.event_table(table, [f"duty-{int(i)}" for i in duties["id"]], "duty_tbl", PAGE, headings=table["Duty"])
        return
    state = st.dataframe(table, hide_index=True, on_select="rerun", selection_mode="multi-row",
                         key=f"duty_pick-{ui.nonce('duty_pick')}")
    picked = [int(duties.iloc[i]["id"]) for i in (state.selection.rows if state and state.selection else [])]
    st.caption("Tick duties to publish, open or remove them.")
    show_done(DUTIES)  # what Publish or Remove did, where its buttons were (the ticks and the buttons are gone)
    if picked:
        duty_actions(ctx, picked)


DUTIES = "duties"  # where the Duties tab's Publish and Remove say what they did: under the list (note, show_done)


def duty_actions(ctx: ui.Context, picked: list[int]) -> None:
    """The buttons for the ticked duties, side by side, the yes first (ui.action_button); each a callback, so a
    click is one run. Publish only when a ticked duty has a draft to publish (none: no greyed-out "Publish 0")."""
    drafts = [i for i in picked if ctx.store.get("duties", i)["status"] == "draft"]
    changes = _duty_changes(ctx.store, picked)  # drafts saved on published duties (_duty_change)
    n = len(drafts) + len(changes)
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="duty_acts"):
        if n:
            ui.action_button("publish", f"Publish {ui.plural(n, 'draft')}", "duty_pub",
                             disabled=not ctx.can("publish"), on_click=_publish_duties, args=(ctx, drafts, changes))
        st.button("Open", key="duty_open", icon=":material/open_in_new:", on_click=ui.open_details,
                  args=([f"duty-{i}" for i in picked], PAGE, "Duties"))
        if len(picked) == 1 and ctx.can("assignments"):  # its title, kind, day, times, place and person
            from . import edit
            st.button("Change", key="duty_change", icon=":material/edit_calendar:", on_click=edit.open_edit,
                      args=(f"duty-{picked[0]}",), kwargs={"page": PAGE})
        st.button(f"Remove {len(picked)}", key="duty_rm", icon=":material/delete:", on_click=_remove_duties,
                  args=(ctx, picked))


def _publish_duties(ctx: ui.Context, drafts: list[int], changes: list[int]) -> None:
    """Publish the ticked duties' drafts (a callback): said under the list, where the buttons were."""
    n = len(drafts) + len(changes)
    pairs = [("duties", int(i)) for i in drafts] + [("assignments", int(i)) for i in changes]
    said = each_said(ctx, pairs)  # one line each in Your changes, naming its duty
    try:
        for table, i in pairs:
            publish_drafts(ctx, table, [i], said[(table, i)])
    except NotAllowed as e:
        note(str(e), DUTIES, ok=False)
        return
    ui.bump("duty_pick")
    note(f"Published {ui.plural(n, 'draft')}: everyone in Roundup sees {'it' if n == 1 else 'them'} now.", DUTIES)


def _remove_duties(ctx: ui.Context, picked: list[int]) -> None:
    """Remove the ticked duties (a callback): said under the list, where the buttons were."""
    try:
        for i in picked:
            row = ctx.store.get("duties", i)
            if row is None:
                continue
            for c in _duty_changes(ctx.store, [i]):  # a change waiting on it goes with it
                ctx.store.remove("assignments", c, ctx.view.role, f"Removed with its duty: {row['title']}, {row['day']}")
            ctx.store.remove("duties", i, ctx.view.role, f"Removed duty: {row['title']}, {row['day']}")
    except NotAllowed as e:
        note(str(e), DUTIES, ok=False)
        return
    ui.bump("duty_pick")
    note(f"Removed {ui.plural(len(picked), 'duty', 'duties')}.", DUTIES)


# ---------------------------------------------------------------------------
# Tab: Availability
# ---------------------------------------------------------------------------
def _t12(text) -> str:
    t = planning._t(text)
    return rules.fmt_time(t) if t else ""


def asker(ctx: ui.Context, staff_id: str) -> str:
    """Whose it is, as a shared page may say it: staff in full; a volunteer is "A volunteer" to anyone but
    themselves (volunteers are never named on shared pages), and to an admin viewing as them by number (names
    off: View.hide_name)."""
    sid = str(staff_id)
    if sid in ctx.volunteer_ids and (sid != ctx.view.staff_id or ctx.view.hide_name):
        return "A volunteer"
    return ctx.staff_name(sid)


def proposal_text(ctx: ui.Context, row: dict, table: str) -> str:
    who = asker(ctx, row["staff_id"])
    if table == "availability_patterns":
        start = date.fromisoformat(str(row["effective_from"])[:10])
        return (f"{who}: {WEEKDAYS[int(row['weekday'])]}s, {_t12(row['start_time'])}–{_t12(row['end_time'])}, "
                f"from {start:%a %b} {start.day}")
    d = date.fromisoformat(str(row["day"])[:10])
    span = f"{_t12(row['start_time'])}–{_t12(row['end_time'])}" if row.get("start_time") else "all day"
    what = "Time off" if row["kind"] == "off" else "An extra working day"
    return f"{who}: {what}, {d:%a %b} {d.day}, {span}"


def on_lines(ctx: ui.Context, row: dict, table: str) -> list[str]:
    """Under a time-off request waiting for a yes: the bookings it would leave, "On: Intern Support Shift, Mon Jan 4,
    12:30 PM–4:30 PM" (booked_in: what the person is on that day, in the request's hours when it has them), soonest
    first, the first LISTED and "and N more". Only what they're booked on: never a reason."""
    found = _booked_off(ctx, row, table)
    lines = [f"On: {r['title']}, {when(r)}" for r in found.head(LISTED).to_dict("records")]
    return lines + ([f"and {len(found) - LISTED} more"] if len(found) > LISTED else [])


def on_ids(ctx: ui.Context, row: dict, table: str) -> tuple[str, ...]:
    """The bookings a time-off request would leave (on_lines' bookings, every one), soonest first: once it is
    approved, the line that says so links to them (Find cover)."""
    return tuple(str(e) for e in _booked_off(ctx, row, table)["event_id"])


def _booked_off(ctx: ui.Context, row: dict, table: str) -> pd.DataFrame:
    """What the person is booked on during a time-off request (booked_in); nothing for any other request."""
    if table != "availability_exceptions" or str(row.get("kind")) != "off":
        return pd.DataFrame(columns=["event_id"])
    day = date.fromisoformat(str(row["day"])[:10])
    t1, t2 = planning._t(row.get("start_time")), planning._t(row.get("end_time"))
    return booked_in(ctx, str(row["staff_id"]), [day], *((t1, t2) if t1 and t2 else (None, None)))


def _pending(ctx: ui.Context, staff_ids: set[str] | None = None) -> list[tuple[str, dict]]:
    """Hours and time off asked for one at a time and waiting for approval (a sent week is approved as one,
    on Team availability): weekly hours first, then days, oldest first."""
    return avail.one_at_a_time(avail.pending(ctx.plans, staff_ids))


OUTSIDE = "Not in My programs"


def outside_note(ctx: ui.Context) -> None:
    """Why some rows waiting for approval have no Approve or Decline."""
    st.markdown(f"<div class='rb-note'>{icons.icon('info')}<span>Approve and Decline show only for people in My "
                f"programs ({html.escape(ui.programs_phrase(ctx.view.programs))}): the others are for their own "
                "program manager.</span></div>", unsafe_allow_html=True)


def _decide(ctx: ui.Context, table: str, row_id: int, yes: bool, text: str, where: str,
            on: tuple[str, ...] = ()) -> None:
    """Approve or Decline (a callback): what it did is said where the row was. Time off approved while the person is
    on bookings then (`on`, on_ids): links under the line to where it shows and "Find cover" for each booking it
    leaves short (ui.where_it_shows with cover)."""
    word = "Approved" if yes else "Declined"
    row = ctx.store.get(table, row_id) if yes and on else None
    try:
        ctx.store.decide(table, row_id, ctx.view.role, yes, f"{word}: {text}",
                         team=avail.team(ctx.snap.staff, ctx.view.programs))  # the store checks My programs too
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    who = [] if row is None else [str(row.get("staff_id") or "")]
    note(f"{word}: {text}", where, shows=(list(on), who, False, True) if row is not None else None)


def pending_list(ctx: ui.Context, staff_ids: set[str] | None = None, key: str = "pend", explain: bool = True) -> None:
    """Approve or Decline each one, for a role that approves and only for people in its programs (anyone
    when none are picked). `explain`: say why a row has no buttons (Team availability says it once above).
    What a click did is said in the row's place (the row leaves the list)."""
    items = _pending(ctx, staff_ids)
    if not items:
        show_rest(key, 0, ctx)
        st.caption("Nothing waiting for approval.")
        return
    mine = avail.team(ctx.snap.staff, ctx.view.programs)
    if explain and ctx.can("approve") and any(not avail.may_approve(row["staff_id"], mine) for _, row in items):
        outside_note(ctx)
    for n, (table, row) in enumerate(items):
        show_done(f"{key}-{n}", ctx)  # what Approve did, with Find cover for each booking it leaves short
        text = proposal_text(ctx, row, table)
        on = "".join(f"<span class='rb-fix'>{html.escape(ui.keep_together(line))}</span>"
                     for line in on_lines(ctx, row, table))
        booked = on_ids(ctx, row, table)
        acts = ui.decision_row(f"<div class='rb-attn rb-attn-check'>{ui.status_badge('request')} "
                               f"{html.escape(text)}{on}</div>", ui.wkey(key, "row", table, row["id"], n))
        with acts:
            if not ctx.can("approve"):
                st.caption("Waiting for a program manager")
                continue
            if not avail.may_approve(row["staff_id"], mine):
                st.caption(OUTSIDE)
                continue
            ui.action_button("approve", "Approve", ui.wkey(key, "ok", table, row["id"], n), f"Approve: {text}",
                             on_click=_decide, args=(ctx, table, int(row["id"]), True, text, f"{key}-{n}", booked))
            ui.action_button("decline", "Decline", ui.wkey(key, "no", table, row["id"], n), f"Decline: {text}",
                             on_click=_decide, args=(ctx, table, int(row["id"]), False, text, f"{key}-{n}"))
    show_rest(key, len(items), ctx)


def _people(ctx: ui.Context, depts: list[str] | None) -> pd.DataFrame:
    """Staff (not volunteers) in these programs; None: everyone. My programs' people first, then by name."""
    staff = ctx.snap.staff[ctx.snap.staff["role"] != "volunteer"]
    if depts is not None:
        staff = staff[staff["department"].isin(depts)]
    later = ~staff["department"].isin(ctx.view.programs) if ctx.view.programs else False
    return staff.assign(_later=later).sort_values(["_later", "name"], kind="stable").drop(columns="_later")


def team_of(ctx: ui.Context) -> set[str] | None:
    """Whom this role decides availability for (avail.team on My programs; None: anyone), as the store checks it."""
    return avail.team(ctx.snap.staff, ctx.view.programs)


def decides(ctx: ui.Context, staff_id) -> bool:
    """May this role approve this person's hours and time off, so what it enters for them counts at once
    (store.decides_for: a program manager for the people in My programs, Leadership for anyone)?"""
    return rstore.decides_for(ctx.view.role, str(staff_id), team_of(ctx))


def weekly_grid(ctx: ui.Context, people: pd.DataFrame, on: date) -> pd.DataFrame:
    rows = []
    for p in people.to_dict("records"):
        pat = planning.pattern_text(ctx.plans, p["staff_id"], on)
        row = {"Name": p["name"], "Role": p["role"]}
        for i, wd in enumerate(WEEKDAYS):
            row[wd[:3]] = pat.get(i, "Off" if pat else "")
        row["On file"] = "Yes" if pat else "Not yet"
        rows.append(row)
    return pd.DataFrame(rows, columns=["Name", "Role", *[w[:3] for w in WEEKDAYS], "On file"])


def time_off_table(ctx: ui.Context, first: date, last: date, staff_ids: set[str] | None = None) -> pd.DataFrame:
    exc = ctx.plans.availability_exceptions
    rows = []
    if not exc.empty:
        d = exc["day"].astype(str).str[:10]
        exc = exc[(d >= first.isoformat()) & (d <= last.isoformat()) & (exc["status"] == "approved")]
        if staff_ids is not None:
            exc = exc[exc["staff_id"].isin(staff_ids)]
        for r in exc.sort_values("day").to_dict("records"):
            day = date.fromisoformat(str(r["day"])[:10])
            rows.append({"Name": ctx.staff_name(r["staff_id"]), "Day": f"{day:%a %b} {day.day}",
                         "What": "Time off" if r["kind"] == "off" else "Extra working day",
                         "Time": f"{_t12(r['start_time'])}–{_t12(r['end_time'])}" if r.get("start_time") else "All day"})
    return pd.DataFrame(rows, columns=["Name", "Day", "What", "Time"])


def hours_form(ctx: ui.Context, staff_id: str | None, key: str, on: date) -> None:
    """Weekly hours for someone: a manager's change applies at once; a staff member's own is a proposal. A program
    manager's picker lists only My programs' people (the store refuses anyone else's, store.decides_for)."""
    if staff_id is None:
        people = _people(ctx, None)
        people = people[[decides(ctx, s) for s in people["staff_id"]]] if ctx.can("availability") else people
        staff_id = st.selectbox("Person", list(people["staff_id"]),
                                format_func=dict(zip(people["staff_id"], people["name"])).get, key=f"{key}-who")
    days = st.pills("Days", WEEKDAYS, selection_mode="multi", default=WEEKDAYS[:5], key=f"{key}-days")
    c1, c2, c3 = st.columns(3)
    t1 = c1.time_input("From", value=time(8, 0), key=f"{key}-from", step=900)
    t2 = c2.time_input("To", value=time(16, 30), key=f"{key}-to", step=900)
    start = c3.date_input("Starting", value=on, key=f"{key}-start", format="MM/DD/YYYY")
    if t2 <= t1:
        st.warning("The end time is before the start time.")
        return
    manager = ctx.can("availability")
    label = "Save weekly hours" if manager else "Send for approval"
    st.button(label, key=f"{key}-save", type="primary", disabled=not days, icon=":material/schedule:",
              on_click=_save_hours, args=(ctx, staff_id, key, (days, t1, t2, start)))
    show_done(key)


def _save_hours(ctx: ui.Context, staff_id: str | None, key: str, drawn: tuple) -> None:
    """Save weekly hours (a callback): the form as it is at the click; said under the button."""
    ss = st.session_state
    days, t1, t2, start = (ss.get(f"{key}-{k}", v) for k, v in zip(("days", "from", "to", "start"), drawn))
    staff_id = staff_id if staff_id is not None else ss.get(f"{key}-who")
    if not days or t2 <= t1:
        note("Pick the days first." if not days else "The end time is before the start time.", key, ok=False)
        return
    manager = ctx.can("availability")
    if manager and not decides(ctx, staff_id):  # before anything is written (the store refuses it too)
        note(rstore.NOT_IN_PROGRAMS, key, ok=False)
        return
    who = ctx.staff_name(staff_id)
    team = team_of(ctx)
    try:
        for wd in days:
            text = f"{who}: {wd}s, {rules.fmt_time(t1)}–{rules.fmt_time(t2)}, from {start:%a %b} {start.day}"
            new_id = ctx.store.propose_availability(
                ctx.view.role, ctx.view.staff_id, staff_id, ("Set " if manager else "Proposed ") + text,
                "availability_patterns", weekday=WEEKDAYS.index(wd), start_time=t1.strftime("%H:%M"),
                end_time=t2.strftime("%H:%M"), effective_from=start.isoformat(),
                status="proposed")
            if manager:
                ctx.store.decide("availability_patterns", new_id, ctx.view.role, True, f"Approved: {text}",
                                 team=team)
    except NotAllowed as e:
        note(str(e), key, ok=False)
        return
    note("Weekly hours saved." if manager else "Sent: a program manager will approve or decline it.", key)


def time_off_at_once(ctx: ui.Context, staff_id=None) -> bool:
    """Is time off entered here saved at once? A program manager's is, for the people in My programs (`staff_id`;
    store.decides_for), and Leadership's for anyone, and a volunteer's own (nobody's yes needed, as with the weeks
    they send: store.SELF_APPROVED). A staff member's own waits for a program manager, and so does what a program
    manager enters for someone outside My programs (it waits for Leadership or their own program manager)."""
    if ctx.can("availability"):
        return staff_id is None or decides(ctx, staff_id)
    return ctx.view.role in SELF_APPROVED


def for_someone_else(ctx: ui.Context, staff_id) -> bool:
    """Time off a program manager enters for someone outside My programs: asked for, never approved at once."""
    return ctx.can("availability") and not time_off_at_once(ctx, staff_id)


def already_off(ctx: ui.Context, staff_id, d: date, t1: time | None = None, t2: time | None = None) -> bool:
    """Is this day's time off already asked for or approved in Roundup (all day, or the same hours)? Read from the
    store as it is now, so a second click on Ask for time off adds nothing."""
    if ctx.store is None:
        return False
    rows = ctx.store.rows("availability_exceptions", staff_id=str(staff_id), kind="off")
    if rows.empty:
        return False
    rows = rows[rows["status"].isin(["approved", "proposed"]) & (rows["day"].astype(str).str[:10] == d.isoformat())]
    want = (t1.strftime("%H:%M"), t2.strftime("%H:%M")) if t1 and t2 else None
    for r in rows.to_dict("records"):
        start = planning._t(r.get("start_time"))
        if start is None or (want is not None and (str(r.get("start_time"))[:5], str(r.get("end_time"))[:5]) == want):
            return True
    return False


def day_list(days: list[date]) -> str:
    """'Thu Dec 24', 'Thu Dec 24 and Fri Dec 25', 'Wed Dec 23, Thu Dec 24 and Fri Dec 25': each day kept whole."""
    said = [ui.keep_together(f"{d:%a %b} {d.day}") for d in days]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


TIME_OFF_DAYS = 31  # the most days one time-off request covers (each day is its own row, approved on its own)
LISTED = 5  # bookings named under "You're on N bookings…" before "and N more"


def _days(first: date, last: date) -> list[date]:
    """first to last, both included; never more than TIME_OFF_DAYS, nor before first."""
    last = min(max(last, first), first + timedelta(days=TIME_OFF_DAYS - 1))
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def booked_in(ctx: ui.Context, staff_id: str, days: list[date], t1: time | None = None,
              t2: time | None = None) -> pd.DataFrame:
    """The person's bookings on these days (in those hours each day, when given), soonest first: whatever they're
    on (planning.on_mask, a spot picked up in Roundup too), cancelled ones, time off and day banners left out."""
    ev = ctx.snap.events
    if ev.empty or not staff_id or not days:
        return ev.iloc[0:0]
    act = rules.active(ui.in_range(ev, days[0], days[-1]))
    act = act[~act["event_type"].isin(["time off", "banner"])]
    act = act[planning.on_mask(act, staff_id)]
    if t1 is not None and t2 is not None and not act.empty:
        wins = [(pd.Timestamp(datetime.combine(d, t1)), pd.Timestamp(datetime.combine(d, t2))) for d in days]
        act = act[[any(s < b and e > a for a, b in wins) for s, e in zip(act["start"], act["end"])]]
    return act.sort_values("start")


def cover_html(ctx: ui.Context, staff_id: str, found: pd.DataFrame, days: list[date], partial: bool) -> str:
    """"You're on 2 bookings in these days; a program manager will need to find cover." and the bookings, before
    time off is added or asked for. HTML; "" when they're on nothing then."""
    if found.empty:
        return ""
    n = len(found)
    then = "then" if partial else "that day" if len(days) == 1 else "in these days"
    finder = "the volunteer team" if str(staff_id) in ctx.volunteer_ids else "a program manager"
    head = (f"You're on {ui.plural(n, 'booking')} {then}; {finder} will need to find cover."
            if str(staff_id) == ctx.view.staff_id else
            f"{asker(ctx, staff_id)} is on {ui.plural(n, 'booking')} {then}; {finder} will need to find cover.")
    items = "".join(f"<div class='rb-fix'>{_booking_line(r)}</div>" for r in found.head(LISTED).to_dict("records"))
    more = f"<div class='rb-fix'>and {n - LISTED} more</div>" if n > LISTED else ""
    return f"<div class='rb-cover'><strong>{html.escape(head)}</strong>{items}{more}</div>"


def _booking_line(ev: dict) -> str:
    """'Wed Dec 23, 8:30 AM–3:30 PM · Ski lesson', HTML. The date and each time stay whole; the line may break
    after the range's dash and between the title's words (each "·" stays with the word before it), so it fits My
    schedule's narrow side column at any text size without breaking a word, and never starts with "·"."""
    s, e = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    day = html.escape(ui.keep_together(f"{s:%a %b} {s.day}"))
    if bool(ev.get("all_day")) or e - s >= pd.Timedelta(hours=14):
        when = "all day"
    else:
        when = "–<wbr>".join(html.escape(ui.keep_together(rules.fmt_time(t))) for t in (s, e))
    title = html.escape(str(ev["title"]).replace(" · ", f"{ui.NBSP}· "))
    return f"{day}, {when}{ui.NBSP}· {title}"


def time_off_form(ctx: ui.Context, staff_id: str | None, key: str, on: date) -> None:
    """Time off for one day or several (From and To, at most TIME_OFF_DAYS): never asks why (it shows as "Time
    off"). Before the button, the bookings the person is on then. The change log is shared, so it never names a
    volunteer."""
    if staff_id is None:
        people = _people(ctx, None)
        staff_id = st.selectbox("Person", list(people["staff_id"]),
                                format_func=dict(zip(people["staff_id"], people["name"])).get, key=f"{key}-who")
    # Side by side where there's room, one under the other in a narrow column (My schedule's side panel): each
    # box as wide as a whole date, so none is cut.
    wide = round(170 * ui.text_scale())
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key=f"{key}-days"):
        first = st.date_input("From", value=on, key=f"{key}-day", format="MM/DD/YYYY", width=wide)
        # To opens on From, and goes back to it when From moves past it (Streamlit resets a value outside its range).
        last = st.date_input("To", value=first, min_value=first, max_value=first + timedelta(days=TIME_OFF_DAYS - 1),
                             key=f"{key}-until", format="MM/DD/YYYY", width=wide,
                             help=f"The last day off. Up to {TIME_OFF_DAYS} days at a time.")
    whole = st.toggle("All day", value=True, key=f"{key}-all")
    t1 = t2 = None
    if not whole:
        with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key=f"{key}-hours"):
            t1 = st.time_input("Start time", value=time(8, 0), key=f"{key}-from", step=900, width=wide)
            t2 = st.time_input("End time", value=time(12, 0), key=f"{key}-to", step=900, width=wide)
        if t2 <= t1:
            st.warning("The end time is before the start time.")
            return
    days = _days(first, last or first)
    if staff_id:
        found = cover_html(ctx, staff_id, booked_in(ctx, staff_id, days, t1, t2), days, not whole)
        if found:
            st.markdown(found, unsafe_allow_html=True)
    st.caption("No reason is asked for or kept: it shows as “Time off”.")
    at_once = time_off_at_once(ctx, staff_id)
    st.button("Add time off" if at_once else "Ask for time off", key=f"{key}-save", type="primary",
              icon=":material/event_busy:", on_click=_save_time_off,
              args=(ctx, staff_id, key, (first, whole, t1, t2, last)))
    show_done(key)


def time_off_done(at_once: bool, n: int, outside: bool = False) -> str:
    """What saving time off says: added at once, or asked for (each day is approved or declined on its own).
    `outside`: a program manager's for someone outside My programs, which waits for someone else's yes."""
    if at_once:
        return "Time off added." if n == 1 else f"Time off added for {n} days."
    if outside:
        return ("Time off asked for: not in My programs, so Leadership or their own program manager approves it."
                if n == 1 else f"Time off asked for {n} days: not in My programs, so Leadership or their own program "
                               "manager approves each day.")
    if n == 1:
        return "Asked: your program manager will approve or decline it."
    return f"Asked for {n} days: your program manager will approve or decline each day."


def _save_time_off(ctx: ui.Context, staff_id: str | None, key: str, drawn: tuple) -> None:
    """Add or ask for time off (a callback): the form as it is at the click, one row per day; said under the
    button. Never a reason, and the shared change log never names a volunteer."""
    ss = st.session_state
    first, whole = ss.get(f"{key}-day", drawn[0]), ss.get(f"{key}-all", drawn[1])
    last = ss.get(f"{key}-until", drawn[4] if len(drawn) > 4 else first) or first
    t1 = t2 = None
    if not whole:
        t1, t2 = ss.get(f"{key}-from", drawn[2] or time(8, 0)), ss.get(f"{key}-to", drawn[3] or time(12, 0))
        if t2 <= t1:
            note("The end time is before the start time.", key, ok=False)
            return
    staff_id = staff_id if staff_id is not None else ss.get(f"{key}-who")
    at_once = time_off_at_once(ctx, staff_id)
    outside = for_someone_else(ctx, staff_id)  # outside My programs: asked for, waiting for someone else's yes
    span = f"{rules.fmt_time(t1)}–{rules.fmt_time(t2)}" if t1 else "all day"
    asked = _days(first, last)
    have = [d for d in asked if already_off(ctx, staff_id, d, t1, t2)]  # asked for or approved already: not again
    days = [d for d in asked if d not in have]
    try:
        for d in days:
            day = f"{d:%a %b} {d.day}, {span}"
            text = (f"a volunteer's time off, {day}" if str(staff_id) in ctx.volunteer_ids
                    else f"{ctx.staff_name(staff_id)}: time off, {day}")
            ctx.store.propose_availability(
                ctx.view.role, ctx.view.staff_id, staff_id, ("Added " if at_once else "Asked for ") + text,
                "availability_exceptions", team=team_of(ctx), day=d.isoformat(), kind="off",
                start_time=t1.strftime("%H:%M") if t1 else None, end_time=t2.strftime("%H:%M") if t2 else None,
                **({"status": "proposed"} if outside else {}))
    except NotAllowed as e:
        note(str(e), key, ok=False)
        return
    again = (f"{day_list(have)} already {'has' if len(have) == 1 else 'have'} time off asked for or approved."
             if have else "")
    if not days:
        note(f"Nothing new to {'add' if at_once else 'ask for'}: {again}", key, ok=False)
        return
    note(" ".join(x for x in (time_off_done(at_once, len(days), outside), again) if x), key)


def availability_tab(ctx: ui.Context, day: date, people: pd.DataFrame | None = None) -> None:
    """Weekly hours on file, time off coming up and instructor levels (Team availability, "Weekly hours").
    `people`: the team to show; None asks which."""
    ui.section("Weekly hours")
    if people is None:
        people = _people(ctx, ui.program_choice(ctx, "avail_dept", label="Team", every="Everyone",
                                                width=round(360 * ui.text_scale())))
    grid = weekly_grid(ctx, people, day)
    st.dataframe(grid, hide_index=True, key="avail_grid")
    missing = int((grid["On file"] == "Not yet").sum()) if not grid.empty else 0
    st.caption(f"Hours in effect on {day:%a %b} {day.day}. "
               + (f"{ui.plural(missing, 'person', 'people')} {'has' if missing == 1 else 'have'} no weekly hours on "
                  "file yet: Roundup doesn't judge their availability. " if missing else "")
               + "Someone booked outside their hours shows as “to check”; on time off, as a conflict.")
    if ctx.can("availability"):
        with st.expander("Set someone's weekly hours", icon=":material/schedule:"):
            hours_form(ctx, None, "avail-h", day)
    ui.section("Time off, next 30 days")
    off = time_off_table(ctx, day, day + timedelta(days=30), set(people["staff_id"]))
    if off.empty:
        st.caption("No time off on file for this team in the next 30 days.")
    else:
        st.dataframe(off, hide_index=True, key="avail_off")
    if ctx.can("availability"):
        with st.expander("Add time off for someone", icon=":material/event_busy:"):
            time_off_form(ctx, None, "avail-o", day)
    _levels_section(ctx, people)


def _set_level(ctx: ui.Context, staff_id: str, level: str) -> None:
    """One level per person: change the row on file, or add one (a callback: the choice as it is at the
    click; said under the button)."""
    staff_id = st.session_state.get("lvl-who", staff_id)
    level = st.session_state.get(f"lvl-level-{staff_id}", level)
    who = ctx.staff_name(staff_id)
    have = ctx.plans.staff_levels
    mine = have[have["staff_id"] == staff_id] if not have.empty else have
    dept = str(ctx.snap.staff.loc[ctx.snap.staff["staff_id"] == staff_id, "department"].iloc[0])
    try:
        if not mine.empty:
            ctx.store.update("staff_levels", int(mine["id"].iloc[-1]), ctx.view.role,
                             f"{who}: level set to {level}", level=level, set_by_role=ctx.view.role)
        else:
            ctx.store.add("staff_levels", ctx.view.role, f"{who}: level set to {level}", staff_id=staff_id,
                          department=dept, level=level, set_by_role=ctx.view.role)
    except NotAllowed as e:
        note(str(e), "lvl", ok=False)
        return
    note(f"{who} is now {level}.", "lvl")


def _levels_section(ctx: ui.Context, people: pd.DataFrame) -> None:
    """Instructor levels: shown next to names wherever staff are chosen (TO CONFIRM: each team's own words)."""
    teach = people[people["role"].isin(["instructor", "program specialist", "group facilitator"])]
    ui.section("Instructor levels")
    if teach.empty:
        st.caption("No instructors on this team.")
        return
    rows = [{"Name": r["name"], "Role": r["role"], "Department": r["department"],
             "Level": ctx.levels.get(r["staff_id"], "") or "Not set"} for r in teach.to_dict("records")]
    st.dataframe(pd.DataFrame(rows), hide_index=True, key="avail_levels")
    st.caption("Levels show next to names when choosing who to assign and on Staff & hours. The names of the "
               "levels are still to be confirmed with each team.")
    if not ctx.can("levels"):
        st.caption(f"Viewing as {ctx.view.role}: program managers set levels.")
        return
    with st.expander("Set someone's level", icon=":material/military_tech:"):
        c1, c2 = st.columns([2, 1.3])
        sid = c1.selectbox("Person", list(teach["staff_id"]), key="lvl-who",
                           format_func=dict(zip(teach["staff_id"], teach["name"])).get)
        now = ctx.levels.get(sid, "")
        level = c2.selectbox("Level", C.INSTRUCTOR_LEVELS, key=f"lvl-level-{sid}",
                             index=C.INSTRUCTOR_LEVELS.index(now) if now in C.INSTRUCTOR_LEVELS else 0)
        st.button("Save level", key="lvl-save", type="primary", icon=":material/save:", disabled=level == now,
                  on_click=_set_level, args=(ctx, sid, level))
        show_done("lvl")


# ---------------------------------------------------------------------------
# Tab: Horses
# ---------------------------------------------------------------------------
def _horses_tab(ctx: ui.Context, day: date) -> None:
    roster = planning.roster(ctx.plans, ctx.snap.resources)
    if roster.empty:
        st.info("No horses yet: they come from the Equestrian session sheet, or add one below.")
    else:
        week = rules.week_start(day)
        act = rules.active(ctx.snap.events)
        wk = act[(act["start"].dt.date >= week) & (act["start"].dt.date <= week + timedelta(days=6))]
        rows = []
        for r in roster.to_dict("records"):
            lessons = int(wk["equipment"].apply(lambda e: r["name"] in e).sum())
            today = int(wk[wk["start"].dt.date == day]["equipment"].apply(lambda e: r["name"] in e).sum())
            out = planning.horse_out(ctx.plans, r["name"], day)
            nxt = ""
            for d in range(1, 15):
                why = planning.horse_out(ctx.plans, r["name"], day + timedelta(days=d))
                if why and why != "Retired":
                    nd = day + timedelta(days=d)
                    nxt = f"{nd:%a %b} {nd.day} ({why.lower()})"
                    break
            rows.append({"Horse": r["name"],
                         f"{day:%a %b} {day.day}": ("✖ Retired" if r["status"] == "retired" else
                                                    f"⚠︎ Out ({out.lower()})" if out else f"✔︎ {ui.plural(today, 'lesson')}"),
                         "This week": f"{lessons} of {r['weekly_limit']}" if r["weekly_limit"] else str(lessons),
                         "Daily limit": r["daily_limit"], "Next time out": nxt})
        st.dataframe(pd.DataFrame(rows), hide_index=True, key="horse_tbl")
        st.caption("Limits are lessons a day and a week (still to be confirmed with the Equestrian team). Over a "
                   "limit shows as “to check” on Conflicts; a horse booked while out, as a conflict.")
    blocks = ctx.plans.horse_unavailable
    if not blocks.empty:
        blocks = blocks[blocks["last_day"].astype(str).str[:10] >= day.isoformat()].sort_values("first_day")
    ui.section("Out of work")
    if blocks.empty:
        show_rest("horses-out", 0)  # the last one just put back to work
        st.caption("No horse is marked out from today on.")
    for n, b in enumerate(blocks.to_dict("records")):
        show_done(f"horses-out-{n}")  # one just put back to work: said where its row was
        first, last = date.fromisoformat(b["first_day"][:10]), date.fromisoformat(b["last_day"][:10])
        span = f"{first:%a %b} {first.day}" + (f" – {last:%a %b} {last.day}" if last != first else "")
        c1, c2 = st.columns([6, 1.4], vertical_alignment="center")
        c1.markdown(f"**{ui._md(b['horse'])}** · {span} · {ui._md(b['reason'])}")
        if ctx.can("horses"):
            k = ui.wkey("horse-rm", b["id"], n)
            c2.button("Back to work", key=k, type="tertiary", icon=":material/undo:", on_click=_horse_back,
                      args=(ctx, int(b["id"]), b["horse"], span, f"horses-out-{n}"))
            ui.name_button(k, f"Back to work: {b['horse']}, {span}")
    if not blocks.empty:
        show_rest("horses-out", len(blocks))
    if not ctx.can("horses"):
        return
    names = list(roster["name"]) if not roster.empty else []
    with st.expander("Mark a horse out", icon=":material/block:"):
        if not names:
            st.caption("Add a horse first.")
        else:
            c1, c2, c3, c4 = st.columns([1.3, 1, 1, 1.3])
            horse = c1.selectbox("Horse", names, key="hout_h")
            first = c2.date_input("From", value=day, key="hout_1", format="MM/DD/YYYY")
            last = c3.date_input("To", value=day, min_value=first, key="hout_2", format="MM/DD/YYYY")
            why = c4.selectbox("Why", HORSE_REASONS, key="hout_r")
            st.button("Mark out", key="hout_go", type="primary", icon=":material/block:", on_click=_horse_out,
                      args=(ctx, (horse, first, last, why)))
            show_done("hout")
    with st.expander("Add a horse, or change limits", icon=":material/edit:"):
        c1, c2, c3, c4 = st.columns([1.5, 1, 1, 1])
        pick = c1.selectbox("Horse", ["A new horse", *names], key="hedit_pick")
        name = pick
        if pick == "A new horse":
            name = c1.text_input("Name", key="hedit_name", max_chars=40).strip()
        d_rule, w_rule = planning.default_horse_limits()  # the rule's (Conflicts > Rules can change them)
        daily0, weekly0 = planning.horse_limits(ctx.plans, pick) if pick != "A new horse" else (d_rule, w_rule)
        daily = c2.number_input("Lessons a day", 1, 8, int(daily0 or d_rule), key=f"hedit_d-{pick}")
        weekly = c3.number_input("Lessons a week", 1, 40, int(weekly0 or w_rule), key=f"hedit_w-{pick}")
        rec = ctx.plans.horses[ctx.plans.horses["name"] == pick] if not ctx.plans.horses.empty else pd.DataFrame()
        retired = c4.toggle("Retired", value=bool(not rec.empty and rec.iloc[0]["status"] == "retired"),
                            key=f"hedit_r-{pick}", disabled=pick == "A new horse")
        st.button("Save", key="hedit_go", type="primary", disabled=not name, on_click=_horse_save,
                  args=(ctx, pick, (name, daily, weekly, retired)))
        show_done("hedit")


def _horse_back(ctx: ui.Context, block_id: int, horse: str, span: str, where: str) -> None:
    """Back to work (a callback): said where its row was."""
    try:
        ctx.store.remove("horse_unavailable", block_id, ctx.view.role, f"{horse} back to work ({span})")
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    note(f"{horse} is back to work.", where)


def _horse_out(ctx: ui.Context, drawn: tuple) -> None:
    """Mark a horse out (a callback): the choices as they are at the click; said under the button."""
    ss = st.session_state
    horse, first, last, why = (ss.get(k, v) for k, v in zip(("hout_h", "hout_1", "hout_2", "hout_r"), drawn))
    try:
        ctx.store.add("horse_unavailable", ctx.view.role, f"{horse} out {first} – {last} ({why})",
                      horse=horse, first_day=first, last_day=last, reason=why, created_by_role=ctx.view.role)
    except NotAllowed as e:
        note(str(e), "hout", ok=False)
        return
    note(f"{horse} marked out. Any lesson booked on {horse} then shows as a conflict.", "hout")


def _horse_save(ctx: ui.Context, pick: str, drawn: tuple) -> None:
    """Add a horse or change its limits (a callback): the form as it is at the click; said under the button."""
    ss = st.session_state
    pick = ss.get("hedit_pick", pick)
    name, daily, weekly, retired = drawn
    if pick == "A new horse":
        name = str(ss.get("hedit_name") or name or "").strip()
    else:
        name = pick
    if not name:
        note("Give the horse a name first.", "hedit", ok=False)
        return
    daily, weekly = ss.get(f"hedit_d-{pick}", daily), ss.get(f"hedit_w-{pick}", weekly)
    retired = ss.get(f"hedit_r-{pick}", retired)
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
        note(str(e), "hedit", ok=False)
        return
    note(f"Saved {name}.", "hedit")


# ---------------------------------------------------------------------------
# Tab: Drafts
# ---------------------------------------------------------------------------
def draft_text(ctx: ui.Context, r: dict, ev) -> str:
    """'Sam Example on AR - Morning', 'Sam Example instead of Pat Example on …', '… moves to Thu Dec 17, …'."""
    def name(value) -> str:
        return ctx.staff_name(value) if "staff" in (r["kind"], planning.taken_off(r["kind"])) \
            else ctx.resource_name(value)
    old = "" if planning.blank(r.get("replaces")) else str(r["replaces"])
    if r["kind"] == planning.VOLUNTEERS_NEEDED:  # Change this booking (views/edit.py)
        n = str(r["value"])
        return f"{ev['title']} asks for {n} volunteer{'' if n == '1' else 's'}" + (f" (was {old})" if old else "")
    if planning.taken_off(r["kind"]):
        return f"{name(r['value'])} taken off {ev['title']}"
    if r["kind"] == planning.MOVE:
        span, was = planning.span_of(r["value"]), planning.span_of(old) if old else None
        new = when({"start": span[0], "end": span[1]}) if span else str(r["value"])
        return f"{ev['title']} moves to {new}" + (f" (from {when({'start': was[0], 'end': was[1]})})" if was else "")
    return f"{name(r['value'])}{f' instead of {name(old)}' if old else ''} on {ev['title']}"


def _span_words(span) -> str:
    return when({"start": span[0], "end": span[1]}) if span else "an unknown time"


def stale_move_text(m: dict) -> str:
    """One move Roundup left out, in plain words (planning.stale_moves)."""
    where = ui.source_name(m["source"])
    return (f"Roundup didn't move “{m['title']}”: its time changed in {where} after the move was planned. The "
            f"move was from {_span_words(m['was'])} to {_span_words(m['to'])}; {where} now has "
            f"{_span_words(m['now'])}, and that time stands. Plan a new move if it's still needed.")


def _drop_move(ctx: ui.Context, m: dict, where: str) -> None:
    """Clear this move (a callback): said where its box was."""
    try:
        ctx.store.update("assignments", m["id"], ctx.view.role,
                         f"Dropped a move of “{m['title']}”: its time changed in {ui.source_name(m['source'])}",
                         action="dropped", status="dropped")
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    note(f"Dropped the move of “{m['title']}”.", where)


def stale_moves_box(ctx: ui.Context) -> None:
    """Moves that no longer fit the booking (its time changed in the source) are left out of the schedule
    (planning.merge). Say so, and let a planner clear them away."""
    found = ctx.stale_moves if ctx.can("publish") else [m for m in ctx.stale_moves if m["status"] == "published"]
    for n, m in enumerate(found):
        show_done(f"moves-{n}")  # one just cleared: said where its box was
        with st.container(border=True, key=f"stale-move-{m['id']}"):
            st.markdown(f"<div class='rb-attn rb-attn-check'><span class='rb-kind'>{icons.icon('info')} Not moved:"
                        f"</span> {html.escape(stale_move_text(m))}</div>", unsafe_allow_html=True)
            if ctx.can("assignments") and ctx.store is not None:
                k = ui.wkey("dropmove", m["id"])
                st.button("Clear this move", key=k, icon=":material/delete_sweep:", type="tertiary",
                          on_click=_drop_move, args=(ctx, m, f"moves-{n}"),
                          help="Takes the move off Roundup's list. The booking keeps the time it has now.")
                ui.name_button(k, f"Clear the move of {m['title']}")
    show_rest("moves", len(found))


def draft_items(ctx: ui.Context) -> list[dict]:
    """Every draft with the conflicts it would bring, soonest first. A move left out because the booking
    changed in its source isn't one (stale_moves_box lists it)."""
    items = []
    a = ctx.plans.assignments
    if not a.empty:
        stale = {m["id"] for m in ctx.stale_moves} if (a["kind"] == planning.MOVE).any() else set()
        for r in a[a["status"] == "draft"].to_dict("records"):
            ev = ctx.event(r["event_id"])
            if ev is None or int(r["id"]) in stale:
                continue
            text = draft_text(ctx, r, ev)
            items.append({"table": "assignments", "id": int(r["id"]), "event_id": r["event_id"], "start": ev["start"],
                          "text": text, "when": when(ev), "what": r["kind"], "value": r["value"],
                          "kind": NOUNS.get(r["kind"], r["kind"])})
    d = ctx.plans.duties
    if not d.empty:
        for r in d[d["status"] == "draft"].to_dict("records"):
            ev = ctx.event(f"duty-{int(r['id'])}")
            if ev is None:
                continue
            who = ctx.staff_name(r["staff_id"]) if r["staff_id"] else "nobody yet"
            items.append({"table": "duties", "id": int(r["id"]), "event_id": ev["event_id"], "start": ev["start"],
                          "text": f"{r['title']} ({who})", "when": when(ev), "kind": "Duty", "what": "duty",
                          "value": ""})
    names = {**dict(zip(ctx.snap.staff["staff_id"], ctx.snap.staff["name"])),
             **dict(zip(ctx.snap.resources["resource_id"], ctx.snap.resources["name"]))}
    for it in items:
        mine = planning.caused_by(ctx.violations, it["event_id"], it["what"], it["value"], names)
        it["problems"] = mine
        it["conflicts"] = int((mine["severity"] == "conflict").sum()) if not mine.empty else 0
    return sorted(items, key=lambda x: (x["start"], x["text"]))


def _drafts_tab(ctx: ui.Context, items: list[dict], counted: set[tuple[str, int]] | None = None) -> None:
    """Every draft. `counted` ((table, id)): the ones Home's To do and this page's note count (avail.waiting:
    My programs, from today on) come first, and only they are published all at once; the rest are under
    "Other drafts", each published from its own card."""
    show_done("drafts", ctx)  # what "Publish the N drafts" just did, with links to where they show
    if not items:
        show_rest("drafts-main", 0, ctx)  # the last draft, just published or discarded
        show_rest("drafts-rest", 0, ctx)
        st.markdown("<div class='rb-ok'>✔︎ No drafts. Everything planned in Roundup is published.</div>",
                    unsafe_allow_html=True)
        return
    clean = [it for it in items if not it["conflicts"] and (counted is None or (it["table"], it["id"]) in counted)]
    st.caption("Drafts show only to people who plan. Publishing shows them to everyone in Roundup (Home, Calendar, "
               "My schedule, the TV board). A draft with a conflict needs a tick before it can be published.")
    if ctx.can("publish") and clean:
        where = f" in {ui.programs_phrase(ctx.view.programs)}" if counted is not None and ctx.view.programs else ""
        ui.action_button("publish", f"Publish the {ui.plural(len(clean), 'draft')}{where} with no conflicts",
                         "pub_clean", on_click=_publish_clean, args=(ctx, [(it["table"], it["id"]) for it in clean]))
    if counted is None:
        _draft_cards(ctx, items)
        return
    _draft_cards(ctx, [it for it in items if (it["table"], it["id"]) in counted])
    rest = [it for it in items if (it["table"], it["id"]) not in counted]
    if rest:
        ui.subsection("Other drafts")
        where = f"in programs other than {ui.programs_phrase(ctx.view.programs)}, or " if ctx.view.programs else ""
        st.caption(f"Drafts {where}on a day already past. Home's To do doesn't count them, and each is "
                   "published from its own card.")
    _draft_cards(ctx, rest, "drafts-rest")


NAMED = 3  # changes a publish names before "and N more"


def published_parts(ctx: ui.Context, pairs: list[tuple[str, int]]) -> tuple[list[str], list[str], list[str]]:
    """(each change in words, the bookings, the people put on them) for drafts about to be published: "Bramble on
    Private lesson · C.K. (Thu Jan 7)", "Barn chores, Thu Dec 17 (Pat Example)", "AR - Morning moves to Thu Dec 17,
    9:00 AM–10:00 AM". Read before publishing (a published duty change becomes the duty's own)."""
    words, events, people_ = [], [], []
    for table, i in pairs:
        frame = ctx.plans.assignments if table == "assignments" else ctx.plans.duties
        hit = frame[frame["id"].astype(int) == int(i)] if not frame.empty else frame
        if hit.empty:
            continue
        r = hit.iloc[0].to_dict()
        eid = str(r["event_id"]) if table == "assignments" else f"duty-{int(i)}"
        ev = ctx.by_id.get(eid)
        if ev is None:
            continue
        day = ui.keep_together(f"{pd.Timestamp(ev['start']):%a %b} {pd.Timestamp(ev['start']).day}")
        if table == "duties":
            who = ctx.staff_name(r["staff_id"]) if not planning.blank(r.get("staff_id")) else "nobody yet"
            words.append(f"{r['title']}, {day} ({who})")
            people_ += [str(r["staff_id"])] if not planning.blank(r.get("staff_id")) else []
        elif r["kind"] == planning.MOVE:
            words.append(draft_text(ctx, r, ev))
        else:
            words.append(f"{draft_text(ctx, r, ev)} ({day})")
            people_ += [str(r["value"])] if r["kind"] == "staff" else []
        events.append(eid)
    return words, events, people_


def published_words(words: list[str], n: int) -> str:
    """"Published: A and B." naming each change, up to NAMED of them ("Published 5 drafts: A, B, C and 2 more.")."""
    if not words:
        return f"Published {ui.plural(n, 'draft')}."
    shown = words[:NAMED]
    rest = max(n, len(words)) - len(shown)
    tail = [*shown, f"{rest} more"] if rest else shown
    said = tail[0] if len(tail) == 1 else ", ".join(tail[:-1]) + " and " + tail[-1]
    head = "Published: " if n <= NAMED else f"Published {ui.plural(n, 'draft')}: "
    return head + full_stop(said)


def each_said(ctx: ui.Context, pairs: list[tuple[str, int]]) -> dict[tuple[str, int], str]:
    """What the audit log saves for each draft published: "Published: Indy Talus on PB - Q.G. (Wed Dec 30)", one line
    a draft, so Your changes lists each with its own Undo (cp2 #28). Read before publishing (published_parts)."""
    out = {}
    for table, i in pairs:
        said = published_parts(ctx, [(table, i)])[0]
        out[(table, int(i))] = f"Published: {said[0]}" if said else f"Published {ui.plural(1, TABLE_WORDS[table])}"
    return out


def _publish_clean(ctx: ui.Context, clean: list[tuple[str, int]]) -> None:
    """Publish the N drafts with no conflicts (a callback): said above the drafts, naming each, with links to where
    they show. Each is published with its own words (each_said), so Your changes names each booking."""
    words, events, people_ = published_parts(ctx, clean)
    said = each_said(ctx, clean)
    try:
        for table, i in clean:
            publish_drafts(ctx, table, [i], said[(table, int(i))])
    except NotAllowed as e:
        note(str(e), "drafts", ok=False)
        return
    note(published_words(words, len(clean)), "drafts", shows=(events, people_, False))


def _publish_one(ctx: ui.Context, table: str, row_id: int, text: str, when_: str, conflicts: int,
                 where: str) -> None:
    """Publish one draft (a callback): said where its card was, with links to where it shows."""
    words, events, people_ = published_parts(ctx, [(table, row_id)])
    try:
        publish_drafts(ctx, table, [row_id], f"Published: {text} ({when_})"
                       + (" despite a conflict" if conflicts else ""))
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    note(published_words(words, 1) if words else f"Published: {full_stop(text)}", where,
         shows=(events, people_, False))


def _discard(ctx: ui.Context, table: str, row_id: int, text: str, when_: str, where: str) -> None:
    """Discard one draft (a callback): said where its card was."""
    try:
        ctx.store.remove(table, row_id, ctx.view.role, f"Discarded draft: {text} ({when_})")
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    note(f"Discarded: {text}.", where)


def _draft_cards(ctx: ui.Context, items: list[dict], spot: str = "drafts-main") -> None:
    """A card per draft. What Publish or Discard did is said in the card's place (the card leaves)."""
    for n, it in enumerate(items):
        show_done(f"{spot}-{n}", ctx)
        with st.container(border=True, key=f"draft-{it['table']}-{it['id']}"):
            st.markdown(f"{ui.status_badge('draft')} **{ui._md(it['kind'])}:** {ui._md(it['text'])} · "
                        f"{ui._md(it['when'])}", unsafe_allow_html=True)
            if it["problems"].empty:
                st.markdown("<div class='rb-ok'>✔︎ No conflicts.</div>", unsafe_allow_html=True)
            else:
                st.markdown(problems_html(it["problems"], ""), unsafe_allow_html=True)
            anyway = True
            if it["conflicts"] and ctx.can("publish"):  # the tick first, then Publish beside the other buttons
                anyway = st.checkbox("Publish anyway: I've checked the conflict", key=f"anyway-{it['table']}-{it['id']}")
            # Side by side, the yes first (ui.action_button): Publish, Discard, then Details.
            with st.container(horizontal=True, gap="small", vertical_alignment="center",
                              key=f"draft-act-{it['table']}-{it['id']}"):
                ui.action_button("publish", "Publish", ui.wkey("pub", it["table"], it["id"]), f"Publish: {it['text']}",
                                 disabled=not (anyway and ctx.can("publish")), on_click=_publish_one,
                                 args=(ctx, it["table"], it["id"], it["text"], it["when"], it["conflicts"],
                                       f"{spot}-{n}"))
                ui.action_button("discard", "Discard", ui.wkey("discard", it["table"], it["id"]),
                                 f"Discard: {it['text']}", disabled=not ctx.can(planning_right(it["table"])),
                                 on_click=_discard, args=(ctx, it["table"], it["id"], it["text"], it["when"],
                                                          f"{spot}-{n}"))
                k = ui.wkey("open", it["table"], it["id"])
                st.button("Details", key=k, icon=":material/open_in_new:", type="tertiary",
                          on_click=ui.open_details, args=([it["event_id"]], PAGE, it["text"]))
                ui.name_button(k, f"Details: {it['text']}")
    show_rest(spot, len(items), ctx)


def planning_right(table: str) -> str:
    return {"assignments": "assignments", "duties": "duties"}.get(table, table)


# ---------------------------------------------------------------------------
# Tab: Your changes
# ---------------------------------------------------------------------------
CHANGES = "Your changes"
CHANGE_SPANS = ("Today", "This week")
SAME_CLICK = timedelta(seconds=60)  # a draft published this soon after it was added was one click: Assign and publish
CHANGES_SHOWN = 30  # rows before "Show more"
MORE_CHANGES = "_rb_changes_shown"
# Under Your changes: only what holds (the log keeps the role, the words saved with each change; volunteers are
# "A volunteer" there, and no reason for time off is ever kept).
CHANGES_NOTE = ("Volunteers are never named here, and no reason for time off is kept. The words are the ones saved "
                "with each change.")
# The tables whose rows name the booking they are about (event_id): a line about one opens it in Details.
EVENT_TABLES = ("assignments", "confirmations", "shift_offers", "help_offers", "volunteer_needs", "offer_asks")


def your_changes(ctx: ui.Context, span: str = "Today", now: datetime | None = None, *, since=None,
                 everyone: bool = False) -> list[dict]:
    """What was changed in Roundup as this role (ctx.view.role; an admin's change made viewing as it too, its words
    ending "(admin)"), newest first: today's, or this week's from Monday, by Utah's clock. Never a line stamped
    after now (the sample's seed plants some ahead of its clock). Each is an audit-log line (at, action, table_name,
    record_id, summary, by_admin) with "event_id", the booking it is about while Roundup still has it (the row opens
    it in Details; "" otherwise), and "undo", the assignment Undo takes back (ui._undoable), on the newest line about
    it only. The words are the log's own: volunteers are never named there and no reason for time off is kept.
    "Assign and publish" adds a draft and publishes it in one click: that is one change, said once ("Published:
    …"), so the draft's own line is left out when its publish follows within SAME_CLICK. Change this booking saves
    several parts as one (Store.change_booking: a line per part, each with the whole change's words): said once, its
    "undo" the first part and "also" the rest, so one Undo takes back all of it (_undo_change).
    `since` (a time): the lines at or after it, in place of the span's start (Changed since you looked,
    views/changed.py). `everyone`: every role's lines, not only this role's. Writes to store.QUIET_TABLES
    (check-ins at the front desk) are no change a person reviews and are left out."""
    if ctx.store is None:
        return []
    now = now or data.mountain_now()
    first = datetime.combine(now.date() - timedelta(days=now.weekday() if span == CHANGE_SPANS[1] else 0), time(0, 0))
    if since is not None:
        first = pd.Timestamp(since).to_pydatetime()
    log = ctx.store.rows("audit_log") if everyone else ctx.store.rows("audit_log", role=ctx.view.role)
    log = log[~log["table_name"].astype(str).isin(QUIET_TABLES)]  # a tap at the front desk is no change to review
    if log.empty:
        return []
    log = log.assign(at=pd.to_datetime(log["at"], errors="coerce"))
    log = log[(log["at"] >= pd.Timestamp(first)) & (log["at"] <= pd.Timestamp(now))]
    if log.empty:
        return []
    log = log.sort_values(["at", "id"], ascending=False)
    # Each assignment's publishes (a store file from before ids were kept from being given again may hold two rows
    # with one id): a draft's line is left out only when a publish of that row follows it within SAME_CLICK.
    published: dict[int, list] = {}
    for r in log.to_dict("records"):
        if r["action"] == "published" and str(r["table_name"]) == "assignments" and not planning.blank(r.get("record_id")):
            published.setdefault(int(r["record_id"]), []).append(r["at"])
    tables = set(log["table_name"].astype(str))
    about: dict[str, dict[int, str]] = {}
    live: dict[int, dict] = {}
    for t in [t for t in EVENT_TABLES if t in tables]:
        rows = ctx.store.rows(t)
        about[t] = {} if rows.empty else dict(zip(rows["id"].astype(int), rows["event_id"].astype(str)))
        if t == "assignments" and not rows.empty:
            live = {int(r["id"]): r for r in rows.to_dict("records")}
    lines: list[dict] = []
    for r in log.to_dict("records"):
        rid = None if planning.blank(r.get("record_id")) else int(r["record_id"])
        table = str(r["table_name"])
        if (table == "assignments" and r["action"] == "added"
                and any(timedelta(0) <= at - r["at"] <= SAME_CLICK for at in published.get(rid, ()))):
            continue  # its publish, a moment later, says it
        eid = "" if rid is None else f"duty-{rid}" if table == "duties" else about.get(table, {}).get(rid, "")
        # Change this booking saves its parts as one (Store.change_booking): a line per part, all with the change's
        # words. They are one change, said once, with one Undo for all of it.
        same = ((table, str(r["action"]), str(r.get("summary") or ""), str(r.get("by_admin")), eid)
                if table == "assignments" and rid is not None and r["action"] in ("added", "published") else None)
        last = lines[-1] if lines else None
        if (same is not None and last is not None and last["_same"] == same
                and timedelta(0) <= last["at"] - r["at"] <= SAME_CLICK):
            last["_rids"].append(rid)
            continue
        lines.append({**r, "event_id": eid, "_same": same,
                      "_rids": [rid] if table == "assignments" and rid is not None else []})
    out, seen = [], set()
    for line in lines:
        rids = line.pop("_rids")
        line.pop("_same")
        undo, also = None, []
        if rids and not seen & set(rids):  # Undo on the newest line about it only
            rows = [live[i] for i in rids if i in live]
            if rows and all(ui._undoable(ctx, x) for x in rows):
                undo, also = rows[0], rows[1:]
        seen.update(rids)
        eid = line["event_id"]
        out.append({**line, "event_id": eid if eid in ctx.by_id else "", "undo": undo, "also": also})
    return out


def _undo_change(ctx: ui.Context, rows: list[dict], title: str, where: str) -> None:
    """Undo beside a line of Your changes that is one change in several parts (Change this booking: a new time and
    a room, say): every part comes off (store.remove each, through store.RIGHTS, in the audit log), as the pop-up's
    own Undo does (views/edit.undo). Only the rows as they were saved (store.saved_row): one changed or taken back
    since is left alone. A callback."""
    gone = []
    try:
        for row in rows:
            if ctx.store.remove("assignments", int(row["id"]), ctx.view.role,
                                ui.undo_words(ctx, row, title).removesuffix("."), expect=rstore.saved_row(row)):
                gone.append(int(row["id"]))
    except NotAllowed as e:
        note(str(e), where, ok=False)
        return
    if not gone:
        note(NOTHING_TO_UNDO, where, ok=False)
        return
    forget_undone(gone)
    note(f"Undone: {full_stop(title)} It's back as it was.", where)


def change_html(ctx: ui.Context, r: dict, now: datetime) -> str:
    """One line of Your changes: when ("10:45 AM", or "Mon Dec 21, 4:10 PM" on another day), what it said, and what
    it changed ("assignment", TABLE_WORDS). Its words are a button that opens the booking in Details (ui.open_attr;
    ui.board_clicks hands the click on) while Roundup has it. Times and names stay whole (ui.keep_together)."""
    table = str(r.get("table_name") or "")
    kind = TABLE_WORDS.get(table, table.replace("_", " "))
    said = str(r.get("summary") or "").strip() or f"{str(r.get('action') or 'changed').capitalize()}: {kind}"
    words = html.escape(ui.keep_together(said))
    if r.get("event_id"):
        ev = ctx.by_id[r["event_id"]]
        words = (f"<button type='button' class='rb-who rb-yc-what'{ui.open_attr([r['event_id']], str(ev['title']))}>"
                 f"{words}</button>")
    else:
        words = f"<span class='rb-yc-what'>{words}</span>"
    when_ = html.escape(ui.keep_together(planning.when_words(r["at"], now)))
    return (f"<div class='rb-yc'><span class='rb-yc-when'>{when_}</span>{words}"
            f"<span class='rb-yc-kind'>{html.escape(kind)}</span></div>")


def _more_changes(n: int) -> None:
    st.session_state[MORE_CHANGES] = n


def _changes_tab(ctx: ui.Context) -> None:
    """Your changes: what was changed in Roundup as this role today or this week (your_changes), newest first. Each
    line opens its booking in Details; Undo beside an assignment takes it back (ui._undo_plan: store.remove, through
    store.RIGHTS, in the audit log; a swap puts the person back by itself), said under its line. The log keeps the
    role, not a person, so the tab says whose ("Changes made as Program manager")."""
    role = ctx.view.role
    now = data.mountain_now()
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="yc_bar"):
        span = st.segmented_control("Show", CHANGE_SPANS, default=CHANGE_SPANS[0], key="yc_span", required=True,
                                    label_visibility="collapsed") or CHANGE_SPANS[0]
        st.markdown(f"<div class='rb-muted'>Changes made as <strong>{html.escape(role)}</strong>, newest first."
                    "</div>", unsafe_allow_html=True)
    rows = your_changes(ctx, span, now)
    if not rows:
        page_help.empty(f"No changes made as {role} {'today' if span == CHANGE_SPANS[0] else 'this week'}.",
                        "What you assign, publish, approve or answer in Roundup shows here, newest first. Undo takes "
                        "back an assignment.")
        return
    shown = max(CHANGES_SHOWN, int(st.session_state.get(MORE_CHANGES, CHANGES_SHOWN)))
    with st.container(key="yc_list"):
        for r in rows[:shown]:
            aid = int(r["id"])
            line = change_html(ctx, r, now)
            if r["undo"] is None:
                st.markdown(line, unsafe_allow_html=True)
            else:
                title = str(ctx.by_id[r["event_id"]]["title"]) if r["event_id"] else "the booking"
                many = r.get("also")
                with ui.decision_row(line, f"yc-{aid}"):
                    ui.action_button("undo", "Undo", f"yc-undo-{aid}", f"Undo: {r.get('summary') or title}",
                                     on_click=_undo_change if many else ui._undo_plan,
                                     args=(ctx, [r["undo"], *many] if many else r["undo"], title, f"yc-{aid}"))
            show_done(f"yc-{aid}")  # what its Undo did, under it
    if len(rows) > shown:
        st.button(f"Show {min(CHANGES_SHOWN, len(rows) - shown)} more", key="yc_more", type="tertiary",
                  icon=":material/expand_more:", on_click=_more_changes, args=(shown + CHANGES_SHOWN,))
    st.caption(CHANGES_NOTE)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def render(ctx: ui.Context) -> None:
    from_address()  # before the tabs: Needs someone names the booking behind the pop-up
    show_done()
    day = ui.current_day(ctx)
    page_help.title(PAGE, "Assignments")
    can_any = any(ctx.can(r) for r in ("assignments", "duties", "availability", "horses"))
    if can_any:
        st.caption("Plan who and what goes where. New plans start as drafts that only planners see; publish them "
                   "when they're right. " + mode_note(ctx))
    else:
        st.markdown(f"<div class='rb-attn rb-attn-check'>You're viewing as <strong>{html.escape(ctx.view.role)}"
                    "</strong>: you can see published plans here but not change them. Program managers and "
                    "Leadership plan here; "
                    "staff send their own availability on <em>My availability</em>.</div>", unsafe_allow_html=True)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="asg_toolbar"):
        st.button("Today", key="asg_today", on_click=ui.set_day, args=(ui.today(ctx),))
        st.button("", key="asg_prev", on_click=ui.shift_day, args=(-7,), icon=":material/chevron_left:")
        st.button("", key="asg_next", on_click=ui.shift_day, args=(7,), icon=":material/chevron_right:")
        st.markdown(f"**From {day:%A, %B} {day.day}**")
    items = draft_items(ctx) if ctx.can("publish") else []
    # The same counts as Home's To do, Team availability and the page menu (My programs; drafts from today on).
    found = avail.waiting_for(ctx, todo.now_for(ctx.snap.mode, ui.today(ctx)))
    counted = {(t, int(r["id"])) for t, r in found["drafts"]}
    n_drafts = len(counted) if ctx.can("publish") else 0
    if n_drafts:
        where = f" in {ui.programs_phrase(ctx.view.programs)}" if ctx.view.programs else ""
        st.markdown(f"<div class='rb-note'>{icons.icon('waiting')}<span><strong>{ui.plural(n_drafts, 'draft')}</strong>"
                    f" to publish{html.escape(where)}: see <em>Drafts</em>.</span></div>", unsafe_allow_html=True)
    if avail.to_approve(found) and ctx.can("approve") and ui.PAGES.get("team") is not None:
        st.page_link(ui.PAGES["team"], label=avail.label(found, "waiting for approval"),
                     icon=":material/hourglass_top:", query_params={"tab": "approve"})
    stale_moves_box(ctx)
    # Tab names stay the same whatever the counts, so a change doesn't jump back to the first tab. Horses only
    # for Equestrian in My programs (or every program, none picked). Your changes first for a role that plans: what
    # it just did, where to see it, and Undo.
    tabs = ["Needs someone", "Duties"]
    if not ctx.view.programs or C.PROGRAM_DEPARTMENTS["EAL"] in ctx.view.programs:
        tabs.append("Horses")
    if ctx.can("publish"):
        tabs.append("Drafts")
    tabs = [CHANGES, *tabs] if ui.role_plans(ctx.view.role) else [*tabs, CHANGES]
    # Home's To do ("Publish 2 drafts") opens on Drafts (?tab=drafts), its rail's "Your changes today" on Your changes,
    # and "Find an instructor for N lessons" (?ids=, from_todo) on Needs someone, on those N.
    asked = {"drafts": "Drafts", "changes": CHANGES, "needs": "Needs someone"}.get(str(st.query_params.get("tab") or ""))
    if asked is None and from_todo():
        asked = "Needs someone"
    first = asked if asked in tabs else None
    shown = dict(zip(tabs, st.tabs(tabs, key="asg_tabs", default=first)))
    with shown[CHANGES]:
        _changes_tab(ctx)
    with shown["Needs someone"]:
        _needs_tab(ctx, day)
    with shown["Duties"]:
        _duties_tab(ctx, day)
    if "Horses" in shown:
        with shown["Horses"]:
            _horses_tab(ctx, day)
    if "Drafts" in shown:
        with shown["Drafts"]:
            _drafts_tab(ctx, items, counted)
    ui.board_clicks(PAGE)  # once: a line of Your changes opens its booking in Details through it
    ui.show_details(ctx, PAGE)  # the one pop-up: Details or Assign (views/fill.py)
