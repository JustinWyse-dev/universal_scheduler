"""The Assign pop-up: what a booking needs, the best people (or rooms, vehicles, horses) for it first, and their
day before you commit.

Every door to fill a booking opens it: Details' buttons, worded by what the booking needs ("Find an instructor",
"Find someone to take Wren G.'s place", "Find another room", "Find a horse", "Assign someone or something" when
nothing is missing: ui._booking_actions), an Assign beside a name in Details' Free then table, Conflicts' Fix it,
Home's To do "Find someone" for one booking, Assignments' Needs someone and its ?event= address. They open it
through assign._open_assign; ui.show_details is the one router, so Details and this pop-up never open on the same
run (Streamlit refuses two at once).

Inside, from the top: the need and why ("Needs an instructor: Wren G. is on time off then. Pick who takes Wren G.'s
place.", fixes.need_of), "Instead of" already set; the best TOP picks, in fixes.rank_people's one order for people
(the ski sheet's lists for one of its lessons) or the Assign form's own order for a room, a vehicle or a horse, each
with why, what it settles ("Settles: No instructor, Scheduled on time off") and what it breaks, worked out on
planning.Trial; Pick shows the picked person's day with this booking dotted in (views/day_panel.py, and everyone
working that day beside it) and the Assign form's buttons (assign.save_buttons: Assign and publish, Save as a draft;
a draft only when it breaks a conflict). "Someone else" is the whole Assign form (assign.assign_form). Volunteers
are a count and an offer, never a person picked.

After a save the pop-up says so in its own line until it closes ("Assigned: Emery P. takes Wren G.'s place on
PB - Q.G., Wed Dec 16, 2:15 PM."), with the Calendar on that day, the person's week and To do beside it, and Undo;
its heading says "Filled" once nothing of that need is left. Open needs' Who could cover and Someone called out
put the same check under a name (confirm_under) instead of a second pop-up.

Writes only Roundup's own store, through assign.save_assignment (rights "assignments" and "publish"; Leadership's
yes is published as any program manager's Assign and publish is). Never a reason for time off or for not making a
shift: only that it is so.
"""
from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from .. import catalog, fixes, icons, people, planning, readiness, rules, skicover, ui
from .. import store as rstore
from . import assign, day_panel

PAGE = "fill"
TOP = 3                     # the picks offered before "Someone else"
CACHE = "_rb_fill_rows"     # the picks worked out, kept until anything they read changes
CACHE_MAX = 24
OK, WARN, INFO = "✔︎", "⚠︎", "ⓘ"
SKIP_STATUS = ("cancelled", "estimate")  # an estimate is a guess at a group: nobody goes on it yet


# ---------------------------------------------------------------------------
# What a booking needs, in words
# ---------------------------------------------------------------------------
def _d(ev) -> dict:
    return ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)


def form_key(event_id) -> str:
    """The keys of the pop-up's own widgets start with this (assign._open_assign clears them)."""
    return f"fill-{ui.wkey(event_id)}"


def fillable(ctx: ui.Context, ev) -> bool:
    """Does Details offer to fill this booking: a role that assigns, on a booking Roundup may put someone on that
    isn't over before today. Never time off, a closure, a day's banner, a meeting, an estimate or one cancelled; a
    duty planned in Roundup is changed on Assignments → Duties."""
    if not ctx.can("assignments") or ctx.store is None or ev is None:
        return False
    e = _d(ev)
    if e.get("event_type") in fixes.NEVER_FILLED or e.get("status") in SKIP_STATUS:
        return False
    if e.get("source") == planning.SOURCE:
        return False
    return pd.Timestamp(e["end"]) >= pd.Timestamp(ui.today(ctx))


def needs_here(ctx: ui.Context, ev) -> list[dict]:
    """What a pick fills on this booking (fixes.need_of with the hits on screen), in the order to fill it; never
    volunteers (a count and an offer only)."""
    found = fixes.need_of(_d(ev), ctx.violations, staff=ctx.snap.staff, resources=ctx.snap.resources)
    return [n for n in found if n["kind"] in fixes.FORM_KIND]


def volunteers_needed(ev) -> int:
    from .. import needs as needs_mod
    return sum(int(n) for k, n, _ in needs_mod.needs_of(_d(ev)) if k == "volunteers")


def _name(ctx: ui.Context, kind: str, value: str, short: bool = True) -> str:
    """Whom or what a pick names: a person's name ("Wren G." short), a room or vehicle's name, a horse's own."""
    if not value:
        return ""
    if kind == "staff":
        full = ui.name_or_someone(ctx, value, short=False)
        return people.short_name(full) if short else full
    if kind in ("room", "vehicle"):
        return str(ctx.resource_name(value))
    return str(value)


def button_words(ctx: ui.Context, need: dict) -> str:
    """Details' button for one need: "Find an instructor", "Find someone to take Wren G.'s place", "Find another
    room", "Find a horse"."""
    kind, repl, n = need["kind"], need.get("replaces") or "", int(need.get("count") or 1)
    if kind in ("instructor", "staff") and repl:
        return f"Find someone to take {_name(ctx, 'staff', repl)}'s place"
    if kind == "instructor":
        return "Find an instructor" if n == 1 else f"Find {n} instructors"
    if kind == "staff":
        return "Find someone" if n == 1 else f"Find {n} more people"
    noun = {"room": "room", "vehicle": "vehicle", "horse": "horse"}[kind]
    if repl:
        return f"Find another {noun}"
    return f"Find a {noun}" if n == 1 else f"Find {n} {noun}s"


BUTTON_ICONS = {"instructor": ":material/person_search:", "staff": ":material/person_search:",
                "room": ":material/meeting_room:", "vehicle": ":material/airport_shuttle:", "horse": ":material/pets:"}


def head_words(ctx: ui.Context, need: dict) -> tuple[str, str]:
    """(the need, why and what to pick) for the pop-up's heading: ("Needs an instructor", "Wren G. is on time off
    then. Pick who takes Wren G.'s place.")."""
    kind, repl, n = need["kind"], need.get("replaces") or "", int(need.get("count") or 1)
    who = _name(ctx, fixes.FORM_KIND[kind], repl)
    if kind == "instructor":
        head = "Needs an instructor" if n == 1 else f"Needs {n} instructors"
    elif kind == "staff":
        head = f"Needs someone in {who}'s place" if repl else ("Needs staff" if n == 1 else f"Needs {n} more staff")
    else:
        head = f"Needs {'another' if repl else 'a'} {kind}"
    if kind in ("instructor", "staff"):
        ask = f"Pick who takes {who}'s place." if repl else (
            "Pick who teaches it." if kind == "instructor" else "Pick who takes it.")
    elif repl:
        ask = f"Pick the {kind} it moves to." if kind != "horse" else f"Pick the horse that takes {who}'s place."
    else:
        ask = f"Pick a {kind}."
    return head, " ".join(x for x in (str(need.get("why") or ""), ask) if x)


def _when_short(ev) -> str:
    start = pd.Timestamp(ev["start"])
    return f"{start:%a %b} {start.day}, {rules.fmt_time(start)}"


# ---------------------------------------------------------------------------
# The picks, with what each settles and breaks
# ---------------------------------------------------------------------------
def _status_after(ctx: ui.Context, ev: dict, row: dict) -> readiness.Status | None:
    """The booking's status with `row` in (its own row merged again, time off approved in Roundup in)."""
    one = ctx.snap.events[ctx.snap.events["event_id"] == row["event_id"]]
    if one.empty:
        return None
    if row["kind"] == "staff":
        # Merged already: "uncovered" says nobody is left once someone said they can't make it. Merged in full,
        # the declines come after the assignments (planning.merge), so someone put on it leaves it unsaid.
        one = one.assign(tags=one["tags"].map(lambda ts: [t for t in (ts or []) if t != planning.UNCOVERED_TAG]))
    extra = planning.Plans(assignments=pd.DataFrame([{"id": -1, "status": planning.DRAFT_TAG, **row}]))
    if ctx.plans is not None:
        extra.availability_exceptions = ctx.plans.availability_exceptions
    merged = planning.merge(one, extra, ctx.snap.staff)
    return readiness.status_of(merged.iloc[0], ctx.volunteer_ids) if not merged.empty else None


FROM_HIT = "One of this conflict's ready-made fixes"
NOT_LISTED = "Not on the list of who is free for all of it"


def _from_hit(ctx: ui.Context, ev: dict, need: dict, hit: str) -> list[str]:
    """Whom or what the conflict's ready-made fixes (Conflicts' Ways to fix it, fixes.options, the same kept
    answer) put on this booking in the need's place, in their order: listed first when Fix it opened the pop-up."""
    if not hit or ctx.violations is None or ctx.violations.empty or "key" not in ctx.violations:
        return []
    rows = ctx.violations[ctx.violations["key"] == hit]
    if rows.empty:
        return []
    from .. import todo
    from . import conflicts
    v = rows.iloc[0].to_dict()
    found, _ = conflicts._cached(ctx, ("hit", hit), lambda: fixes.options(
        v, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, today=ui.today(ctx),
        ski=skicover.inputs(ctx.snap), now=todo.now_for(ctx.snap.mode, ui.today(ctx))))
    kind, repl, eid = fixes.FORM_KIND[need["kind"]], need.get("replaces") or "", str(ev["event_id"])
    return list(dict.fromkeys(str(f.rows[0]["value"]) for f in found if len(f.rows) == 1
                              and str(f.rows[0]["event_id"]) == eid and f.rows[0]["kind"] == kind
                              and (f.rows[0].get("replaces") or "") == repl))


def _candidates(ctx: ui.Context, ev: dict, need: dict, pick: str = "", hit: str = "") -> list[dict]:
    """The best TOP for a need, in order: people (fixes.rank_people) or a room, vehicle or horse (the Assign form's
    order, free ones only: a horse with its lessons that day). `hit`: the conflict Fix it came from, whose ready-made
    fixes for this booking come first (_from_hit). `pick`: someone picked already (an Assign beside a name), first
    when not among them."""
    kind = fixes.FORM_KIND[need["kind"]]
    if kind == "staff":
        ranked = fixes.rank_people(ev, ctx.snap.events, ctx.snap.staff, ctx.plans, need=need["kind"],
                                   instead_of=need.get("replaces") or "", mine=ctx.view.programs,
                                   ski=skicover.inputs(ctx.snap))
        everyone = [{"value": str(p["staff_id"]), "name": _name(ctx, "staff", str(p["staff_id"]), short=False),
                     "why": str(p.get("why") or "")} for p in ranked]
    else:
        ids, labels = assign._resource_options(ctx, ev, kind, need.get("replaces") or "")
        everyone = []
        for rid in ids:
            label = labels[rid]
            if "booked then" in label or " · out: " in label:
                continue  # busy or out then: "Someone or something else" lists them
            rest = label.split(" · ", 1)[1] if " · " in label else ""
            everyone.append({"value": rid, "name": _name(ctx, kind, rid, short=False),
                             "why": "Free then" if rest in ("", "free") else rest.replace(" · free", "").capitalize()})
    by = {c["value"]: c for c in everyone}
    out = []
    for value in dict.fromkeys([*_from_hit(ctx, ev, need, hit), *by]):
        out.append(by.get(value) or {"value": value, "name": _name(ctx, kind, value, short=False), "why": FROM_HIT})
        if len(out) == TOP:
            break
    if pick and pick not in {c["value"] for c in out}:
        out.insert(0, by.get(pick) or {"value": pick, "name": _name(ctx, kind, pick, short=False), "why": NOT_LISTED})
    return out


def _judge(ctx: ui.Context, ev: dict, need: dict, found: list[dict]) -> list[dict]:
    """Each pick with what it settles (the booking's status and the hits on it that go) and what it breaks (the
    new hits, a ski lesson's must-rules too), on one planning.Trial over the booking's week."""
    if not found:
        return []
    kind = fixes.FORM_KIND[need["kind"]]
    eid = str(ev["event_id"])
    trial = planning.Trial(ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans,
                           pd.Timestamp(ev["start"]).date())
    before = trial.before
    if not before.empty:
        before = before[before["severity"].isin(("conflict", "check"))
                        & before["event_ids"].map(lambda ids: eid in [str(i) for i in (ids or ())])]
    was = ctx.status(ev)
    out = []
    for c in found:
        row = {"event_id": eid, "kind": kind, "value": c["value"], "replaces": need.get("replaces") or ""}
        new, after = trial.after([row])
        new = new[~new["severity"].isin(rules.QUIET)].reset_index(drop=True) if not new.empty else new
        if kind == "staff":
            new = assign._with_ski_rules(ctx, ev, row, new)
        gone = set(after["key"]) if not after.empty else set()
        settles = [] if before.empty else list(dict.fromkeys(before.loc[~before["key"].isin(gone), "rule"]))
        now = _status_after(ctx, ev, row)
        if was is not None and was.problem and now is not None and (now.key != was.key or now.count < was.count):
            settles.insert(0, was.label)
        conflict = bool(not new.empty and (new["severity"] == "conflict").any())
        out.append({**c, "row": row, "settles": settles, "new": new, "conflict": conflict,
                    "breaks": tuple(dict.fromkeys(new["rule"])) if not new.empty else ()})
    return out


def picks(ctx: ui.Context, ev, need: dict, pick: str = "", hit: str = "") -> list[dict]:
    """The picks for a need, judged (_judge), kept until anything they read changes: the store, the data, the role,
    My programs or a rule's settings. The first that breaks nothing is the best fit (`best`)."""
    evd = _d(ev)
    stamp = (str(evd["event_id"]), need["kind"], need.get("replaces") or "", pick, hit,
             ctx.store.version() if ctx.store is not None else 0, str(ctx.snap.refreshed_at), ctx.view.role,
             tuple(ctx.view.programs or ()), catalog.overrides_key())
    cache = st.session_state.setdefault(CACHE, {})
    if stamp not in cache:
        with st.spinner("Working out who fits best…"):
            judged = _judge(ctx, evd, need, _candidates(ctx, evd, need, pick, hit))
        best = next((c for c in judged if not c["breaks"]), judged[0] if judged else None)
        cache[stamp] = [{**c, "best": c is best} for c in judged]
        while len(cache) > CACHE_MAX:
            cache.pop(next(iter(cache)))
    return cache[stamp]


# ---------------------------------------------------------------------------
# Saving, and what it did
# ---------------------------------------------------------------------------
def _save(ctx: ui.Context, asg: dict, summary: str, what: str, title: str, key: str, publish_now: bool) -> None:
    """save_buttons' callback in the pop-up (assign.save_assignment), said in the pop-up's own line instead of
    the form's: kept until the pop-up closes, with links and Undo."""
    got = assign.save_assignment(ctx, asg, summary, what, title, key, publish_now)
    if not got.get("ok"):
        return  # the refusal is said where the buttons were (assign.show_done at `key`-said)
    where = f"{key}-said"
    st.session_state.get(assign.NOTES, {}).pop(where, None)
    undo = st.session_state.get(assign.UNDO, {}).pop(where, None)
    st.session_state.setdefault(assign.FILLED, {})[str(asg["event_id"])] = {
        "kind": asg["kind"], "value": str(asg["value"]), "replaces": str(asg.get("replaces") or ""),
        "published": bool(publish_now), "row_id": undo[0] if undo else None, "after": got.get("after", ""),
        "duty": bool(got.get("duty")), "saved": undo[3] if undo and len(undo) > 3 else None}


def filled(event_id) -> dict | None:
    """What a save in the pop-up (or under a name in Who could cover) did for this booking, while it's open."""
    return (st.session_state.get(assign.FILLED) or {}).get(str(event_id))


def done_words(ctx: ui.Context, ev, done: dict) -> str:
    """'Assigned: Emery P. takes Wren G.'s place on PB - Q.G., Wed Dec 16, 2:15 PM.'"""
    who = _name(ctx, done["kind"], done["value"])
    place = f" takes {_name(ctx, done['kind'], done['replaces'])}'s place" if done.get("replaces") else ""
    head = "Assigned" if done["published"] else "Draft added"
    tail = (f" {done['after']}" if done.get("after") else "") if done["published"] else \
        " Publish it on Assignments → Drafts."
    return f"{head}: {who}{place} on {ev['title']}, {_when_short(ev)}.{tail}"


def _undo(ctx: ui.Context, event_id: str, row_id: int, who: str, title: str, back: str = "",
          saved: dict | None = None) -> None:
    """Undo (a callback): take back what the pop-up just published, said in its place (`back`: whom a swap had
    taken the place of, on it again). Only the row as it saved it (`saved`, store.saved_row): one changed or taken
    back since is left alone, and it says there's nothing to undo."""
    key = form_key(event_id)
    try:
        gone = bool(saved) and ctx.store.remove("assignments", int(row_id), ctx.view.role,
                                                f"Undone: {who} on {title}", expect=saved)
    except rstore.NotAllowed as e:
        assign.note(str(e), f"{key}-undone", ok=False)
        return
    (st.session_state.get(assign.FILLED) or {}).pop(str(event_id), None)
    if not gone:
        assign.note(assign.NOTHING_TO_UNDO, f"{key}-undone", ok=False)
        return
    assign.forget_undone([row_id])
    assign.note(f"Undone: {who} is off {title} again" + (f", and {back} is back on it." if back else "."),
                f"{key}-undone")


VIEW_KEYS = ("view_role", "view_person", "view_volunteer", ui.MY_PROGRAMS_KEY)  # as Home's tiles carry them


def _go(page: str, query: dict, calendar_day: str = "", here: str = "") -> None:
    """A link that closes the pop-up (a callback): to the page it is open over, it shows what the link would; to
    the Calendar from another page, it opens there on that day in Day view (a page link can't set the view). The
    switch happens in the click's own callback: one run."""
    assign._close_assign()
    if calendar_day:
        ui.set_day(date.fromisoformat(calendar_day))
        st.session_state["cal_view"] = "Day"
    if page != here and ui.PAGES.get(page) is not None:
        for key in VIEW_KEYS:  # a switch carries no widget values: set again, "View as" and My programs carry over
            if key in st.session_state:
                st.session_state[key] = st.session_state[key]
        st.switch_page(ui.PAGES[page], query_params=query or None)
        return
    for k, v in query.items():
        st.query_params[k] = v


def _link(page: str, here: str, label: str, icon: str, query: dict, key: str, calendar_day: str = "") -> None:
    """A page link, or a button that closes the pop-up and shows the same: to the page it is over, or to the
    Calendar on that day in Day view (`calendar_day`)."""
    if ui.PAGES.get(page) is None:
        return
    if page != here and not calendar_day:
        st.page_link(ui.PAGES[page], label=label, icon=icon, query_params=query or None)
    else:
        st.button(label, key=key, icon=icon, type="tertiary", on_click=_go, args=(page, query, calendar_day, here))


def done_block(ctx: ui.Context, ev, done: dict, here: str, key: str, links: bool = True) -> None:
    """What a save did, in the pop-up's own line, then the Calendar on that day, the person's week, To do (from a
    page other than Home) and Undo for what was published here (a duty is changed on Assignments → Duties).
    `links` False: Undo only (inside another page's own pop-up, which a link to another page would leave open)."""
    st.markdown(assign.done_html(done_words(ctx, ev, done), True), unsafe_allow_html=True)
    day = pd.Timestamp(ev["start"]).date()
    iso = day.isoformat()
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_fill_after_{key}"):
        if links:
            _link("calendar", here, f"See it on the Calendar ({day:%a %b} {day.day})", ":material/calendar_month:",
                  {"day": iso}, f"{key}-cal", calendar_day=iso)
            if done["kind"] == "staff":
                _link("my", here, f"{_name(ctx, 'staff', done['value'])}'s week", ":material/date_range:",
                      {"person": done["value"], "day": iso, "span": "week"}, f"{key}-week")
            if here != "home":
                _link("home", here, "Back to To do", ":material/arrow_back:", {}, f"{key}-home")
        if (done.get("row_id") and ctx.can("assignments")
                and assign.still_saved(ctx.store, done["row_id"], done.get("saved"))):  # gone or changed: no Undo
            who = _name(ctx, done["kind"], done["value"])
            back = _name(ctx, done["kind"], done.get("replaces") or "")
            ui.action_button("undo", "Undo", f"{key}-undo", f"Undo: {who} on {ev['title']}", on_click=_undo,
                             args=(ctx, str(ev["event_id"]), done["row_id"], who, str(ev["title"]), back,
                                   done.get("saved")))


# ---------------------------------------------------------------------------
# The pop-up
# ---------------------------------------------------------------------------
def _pick(key: str, value: str) -> None:
    st.session_state[f"{key}-pick"] = value


def _switch(event_id: str, kind: str, replaces: str, why: str) -> None:
    """"Also needs": the pop-up turns to that need (a callback)."""
    a = st.session_state.get(assign.ASSIGN)
    if a and a.get("event_id") == str(event_id):
        a.update({"kind": kind, "replaces": replaces, "why": why, "pick": ""})
        st.session_state.pop(f"{form_key(event_id)}-pick", None)


def _the_need(ctx: ui.Context, ev, asked: dict) -> tuple[dict | None, list[dict]]:
    """(the need the pop-up is on, every need a pick fills): the one asked for (its kind and "Instead of"), else the
    first of its kind, else a need the address or a hit asked for that need_of doesn't list (an hours conflict's
    swap), else the first; None with nothing missing and nothing asked."""
    found = needs_here(ctx, ev)
    kind, repl = asked.get("kind") or "", asked.get("replaces") or ""
    for n in found:
        if fixes.FORM_KIND[n["kind"]] == kind and n["replaces"] == repl:
            return n, found
    on_it = [str(x) for x in (_d(ev).get(planning.KIND_COLUMN.get(kind, "")) or [])]
    if repl and kind in ("staff", "room", "vehicle", "horse") and repl in on_it:
        # Conflicts' Fix it on a hit need_of leaves out (hours, days off), while the one it names is still on it:
        need = {"kind": kind, "count": 1, "replaces": repl, "why": asked.get("why") or "",
                "settles": [asked["hit"]] if asked.get("hit") else []}
        return need, found
    same = [n for n in found if fixes.FORM_KIND[n["kind"]] == kind]
    if same:
        return same[0], found
    if asked.get("why") or not found:
        return None, found
    return found[0], found


def _row_html(c: dict, picked: bool) -> str:
    """One pick in words: name (and Best fit), why, then Settles and Breaks, each with a mark and words."""
    best = f"<span class='rb-muted'>{ui.NBSP}· Best{ui.NBSP}fit</span>" if c.get("best") else ""
    settles = (f"<div class='rb-fill-line'>{OK} Settles: {html.escape(', '.join(c['settles']))}</div>"
               if c["settles"] else "")
    if c["breaks"]:
        sort = "a conflict" if c["conflict"] else "a check"
        breaks = (f"<div class='rb-fill-line'>{WARN if c['conflict'] else INFO} Breaks: "
                  f"{html.escape(', '.join(c['breaks']))} ({sort})</div>")
    else:
        breaks = f"<div class='rb-fill-line'>{OK} Breaks: nothing</div>"
    why = f"<div class='rb-muted'>{html.escape(ui.keep_together(c['why']))}</div>" if c.get("why") else ""
    cls = "rb-fill-row rb-fill-picked" if picked else "rb-fill-row"
    return (f"<div class='{cls}'><strong>{html.escape(ui.keep_together(c['name']))}</strong>{best}{why}"
            f"{settles}{breaks}</div>")


CSS = """
.rb-fill-row { padding: .1rem 0; line-height: 1.35; }
.rb-fill-row strong { font-weight: 600; }
.rb-fill-line { font-size: .92rem; }
.rb-fill-picked strong { text-decoration: underline; text-underline-offset: .2em; }
.rb-fill-head { margin: 0 0 .4rem 0; line-height: 1.4; }
"""


def _rows(ctx: ui.Context, ev, need: dict, found: list[dict], key: str, picked: str) -> None:
    """The picks, a row each (ui.decision_row), each with Pick."""
    title = str(ev["title"])
    for i, c in enumerate(found):
        acts = ui.decision_row(_row_html(c, c["value"] == picked), f"{key}-row{i}")
        with acts:
            ui.action_button("pick_up", "Pick", f"{key}-pick{i}", f"Pick {c['name']} for {title}",
                             disabled=c["value"] == picked, on_click=_pick, args=(key, c["value"]))


def _picked_panel(ctx: ui.Context, ev, need: dict, c: dict, key: str) -> None:
    """The pick's day with this booking dotted in, and everyone working that day (a person); what it breaks in
    full; then Assign and publish and Save as a draft (a draft only when it breaks a conflict)."""
    evd = _d(ev)
    kind = fixes.FORM_KIND[need["kind"]]
    day = pd.Timestamp(evd["start"]).date()
    if kind == "staff":
        theirs, team = st.tabs(["Their day", "Everyone that day"], key=f"{key}-tabs", on_change="rerun")
        with theirs:
            if theirs.open:
                day_panel.person_panel(ctx, c["value"], day, proposed=evd, key=key)
        with team:
            if team.open:
                day_panel.team_panel(ctx, day, highlight=c["value"], proposed=evd, key=key)
    first = people.short_name(c["name"]) if kind == "staff" else c["name"]
    st.markdown(assign.problems_html(c["new"], f"Putting {first} on it breaks no rule Roundup checks."),
                unsafe_allow_html=True)
    repl = need.get("replaces") or ""
    what = c["name"] + (f" instead of {_name(ctx, kind, repl, short=False)}" if repl else "")
    summary = f"{what} on {evd['title']} ({assign.when(evd)})"
    assign.show_done(f"{key}-said")  # a refusal, where the buttons are
    assign.save_buttons(ctx, c["row"], summary, what, str(evd["title"]), key, int(c["conflict"]), on_save=_save)


def _offers(ctx: ui.Context, ev, here: str, key: str) -> None:
    """Offering instead of picking: an instructor or staff gap to the people free then (Open needs' Who could cover
    and its offer, ?offer=), which To do's "Find someone" opened before this pop-up; volunteer spots a count and
    their offer, never a volunteer picked or named here. A program manager's or Leadership's volunteer offer is an
    ask for the volunteer team's yes (store.needs_sign_off): the link says so (store.ASK_TEAM), and Open needs'
    pop-up asks the team (views/offer.offer_form)."""
    from .. import offers
    eid = str(ev["event_id"])
    kinds = [k for k, _ in offers.offerable(ev) if rstore.can_offer(ctx.view.role, k)] if not offers.is_draft(ev) \
        else []
    # Open needs opens the offer for the first of them (?offer=): a person's gap before volunteer spots.
    if kinds and kinds[0] in ("instructor", "staff"):
        _link("needs", here, "Offer it to people instead", ":material/campaign:", {"offer": eid}, f"{key}-offer")
    n = volunteers_needed(ev)
    if not n:
        return
    st.markdown(f"<div class='rb-note'>{icons.icon('volunteer')}<span>{html.escape(ui.plural(n, 'volunteer spot'))} "
                "open. The volunteer team fills them in HandsOn Connect, or offers the urgent ones to volunteers free "
                "then, who pick them up on Home.</span></div>", unsafe_allow_html=True)
    if kinds == ["volunteers"]:
        _link("needs", here, rstore.ASK_TEAM if rstore.needs_sign_off(ctx.view.role, "volunteers")
              else "Offer this shift to volunteers", ":material/campaign:", {"offer": eid}, f"{key}-offer-vol")


def draw(ctx: ui.Context, asked: dict) -> None:
    """The pop-up's contents (dialog draws them in st.dialog; tests call this too)."""
    eid = str(asked["event_id"])
    ev = ctx.event(eid)
    if ev is None:
        st.info("This booking isn't on the schedule any more.")
        return
    key = form_key(eid)
    here = str(asked.get("page") or "")
    st.html(f"<style>{CSS}</style>")
    ui.subsection(ui.keep_together(f"{ev['title']} · {assign.when(ev)}"))
    if not ctx.can("assignments"):
        st.info(f"Viewing as {ctx.view.role}: you can see plans but not change them. Program managers and "
                "Leadership assign here.")
        return
    need, found = _the_need(ctx, ev, asked)
    done = filled(eid)
    if done is not None and need is not None and fixes.FORM_KIND[need["kind"]] != done["kind"]:
        need = None  # what it was opened for is filled: "Filled", and the rest under "Also needs"
    if done is not None and need is None:
        st.markdown(f"<p class='rb-fill-head'><strong>{OK} Filled</strong></p>", unsafe_allow_html=True)
    if done is not None:
        done_block(ctx, ev, done, here, key)
    assign.show_done(f"{key}-undone")
    others = [n for n in found if n is not need]
    kind = fixes.FORM_KIND[need["kind"]] if need is not None else (asked.get("kind") or "staff")
    repl = need.get("replaces", "") if need is not None else (asked.get("replaces") or "")
    if need is not None:
        head, why = head_words(ctx, need)
        st.markdown(f"<p class='rb-fill-head'><strong>{html.escape(head)}:</strong> "
                    f"{html.escape(ui.keep_together(why))}</p>", unsafe_allow_html=True)
        found_picks = picks(ctx, ev, need, str(asked.get("pick") or ""), str(asked.get("hit") or ""))
        chosen = st.session_state.get(f"{key}-pick") or str(asked.get("pick") or "") or next(
            (c["value"] for c in found_picks if c.get("best")), "")
        chosen_row = next((c for c in found_picks if c["value"] == chosen), None)
        if not found_picks:
            st.markdown(f"<div class='rb-attn'>{html.escape(_nobody_words(kind))}</div>", unsafe_allow_html=True)
        elif ui.is_phone():
            _rows(ctx, ev, need, found_picks, key, chosen)
            if chosen_row is not None:
                _picked_panel(ctx, ev, need, chosen_row, key)
        else:
            left, right = st.columns([3, 2], gap="medium")
            with left:
                _rows(ctx, ev, need, found_picks, key, chosen)
            with right:
                if chosen_row is not None:
                    _picked_panel(ctx, ev, need, chosen_row, key)
    if others:
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_fill_also_{key}"):
            st.markdown("<span class='rb-muted'>Also needs:</span>", unsafe_allow_html=True)
            for i, n in enumerate(others):
                st.button(button_words(ctx, n), key=f"{key}-also{i}", type="tertiary", icon=BUTTON_ICONS[n["kind"]],
                          on_click=_switch, args=(eid, fixes.FORM_KIND[n["kind"]], n["replaces"], n["why"]))
    _offers(ctx, ev, here, key)
    # Anyone or anything else: the whole Assign form, its keys as they always were (dlg-<event id>).
    if need is None and done is None:
        assign.assign_form(ctx, eid, kind, key=f"dlg-{eid}", replaces=repl, heading=False, on_save=_save)
    else:
        with st.expander("Someone or something else", icon=":material/person_add:"):
            assign.assign_form(ctx, eid, kind, key=f"dlg-{eid}", replaces=repl, heading=False, on_save=_save)


def _nobody_words(kind: str) -> str:
    if kind == "staff":
        return ("No one who can do it is free for all of it without breaking a staff rule. “Someone or something "
                "else” lists everyone, each with why.")
    return f"No other {kind} is free then. “Someone or something else” lists the rest."


@st.dialog("Assign", width="large", on_dismiss=assign._close_assign)
def dialog(ctx: ui.Context, asked: dict) -> None:
    ctx = ui.fresh(ctx)  # after a save here, the pop-up shows the schedule with it in
    if not st.session_state.get(assign.ASSIGN):
        st.rerun()  # a link here closed it (_go): show the page
    draw(ctx, asked)


# ---------------------------------------------------------------------------
# Under a name: Who could cover (Open needs), Someone called out
# ---------------------------------------------------------------------------
_SCROLL_JS = """
export default function ({ parentElement, data }) {
  const doc = parentElement.ownerDocument || document;
  const win = doc.defaultView || window;
  const calm = win.matchMedia && win.matchMedia('(prefers-reduced-motion: reduce)').matches
    || doc.documentElement.classList.contains('rb-calm');
  win.requestAnimationFrame(function () {
    const el = doc.querySelector('.st-key-' + (data && data.key));
    if (el && el.scrollIntoView) el.scrollIntoView({block: 'nearest', behavior: calm ? 'auto' : 'smooth'});
  });
}
"""
try:
    _scroll_component = st.components.v2.component("rb_fill_scroll", js=_SCROLL_JS)
except Exception:  # noqa: BLE001 - an older Streamlit, or no runtime (some tests)
    _scroll_component = None

UNDER = "_rb_fill_under"  # {list key: staff id}: whose Assign beside their name is open
SCROLLED = "_rb_fill_scrolled"


def open_under(list_key: str, staff_id: str) -> None:
    """Assign beside a name (a callback): the check opens under it, or closes when it was open."""
    under = st.session_state.setdefault(UNDER, {})
    under[list_key] = "" if under.get(list_key) == staff_id else staff_id
    st.session_state[SCROLLED] = f"{list_key}|{under[list_key]}"


def under_for(list_key: str) -> str:
    return (st.session_state.get(UNDER) or {}).get(list_key, "")


def _scroll_once(list_key: str, staff_id: str, box: str) -> None:
    if st.session_state.get(SCROLLED) != f"{list_key}|{staff_id}" or _scroll_component is None:
        return
    st.session_state.pop(SCROLLED, None)
    try:
        _scroll_component(key=f"rb_fill_scroll_{box}", data={"key": box})
    except Exception:  # noqa: BLE001 - no browser (tests)
        return


def confirm_under(ctx: ui.Context, ev, staff_id: str, list_key: str, replaces: str = "") -> None:
    """Under the name whose Assign was pressed: their day with this booking dotted in, what putting them on it
    breaks, then Assign and publish and Save as a draft (a draft only with a conflict). Brought into view once."""
    evd = _d(ev)
    box = f"rb_hold_fill_{ui.wkey(list_key, staff_id)}"
    key = f"{form_key(evd['event_id'])}-u-{ui.wkey(list_key, staff_id)}"
    with st.container(key=box, border=True):
        day = pd.Timestamp(evd["start"]).date()
        day_panel.person_panel(ctx, staff_id, day, proposed=evd, key=key)
        asg = {"event_id": str(evd["event_id"]), "kind": "staff", "value": str(staff_id), "replaces": replaces or ""}
        found = assign._with_ski_rules(ctx, evd, asg, planning.preview(
            ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, assignment=asg))
        name = _name(ctx, "staff", staff_id, short=False)
        st.markdown(assign.problems_html(found, f"Putting {people.short_name(name)} on it breaks no rule Roundup "
                                                "checks."), unsafe_allow_html=True)
        conflicts = int((found["severity"] == "conflict").sum()) if not found.empty else 0
        what = name + (f" instead of {_name(ctx, 'staff', replaces, short=False)}" if replaces else "")
        summary = f"{what} on {evd['title']} ({assign.when(evd)})"
        assign.show_done(f"{key}-said")
        assign.save_buttons(ctx, asg, summary, what, str(evd["title"]), key, conflicts, on_save=_save)
    _scroll_once(list_key, staff_id, box)


def filled_block(ctx: ui.Context, ev, here: str, heading: bool = True, links: bool = True) -> bool:
    """What a save under a name did (Who could cover, Someone called out): "Filled" when it was published and
    `heading` (nothing of the need is left), never "N people are free then"; the done line, its links and Undo
    (done_block). True when drawn."""
    done = filled(_d(ev)["event_id"])
    if done is None:
        assign.show_done(f"{form_key(_d(ev)['event_id'])}-undone")  # Undo's own line, where the done line was
        return False
    st.html(f"<style>{CSS}</style>")
    if heading and done["published"]:
        st.markdown(f"<p class='rb-fill-head'><strong>{OK} Filled</strong></p>", unsafe_allow_html=True)
    done_block(ctx, ev, done, here, form_key(_d(ev)["event_id"]), links=links)
    return True

