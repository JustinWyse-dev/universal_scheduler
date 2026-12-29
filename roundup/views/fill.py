"""Fill this booking (the Assign pop-up): what a booking needs, the best people (or rooms, vehicles, horses) for it
first, and their day before you commit.

Every door to fill a booking opens it: Details' buttons, worded by what the booking needs ("Find an instructor",
"Find someone to take Wren G.'s place", "Find another room", "Find a horse"; none when nothing is missing, but a
lodge stay's "Assign a room": ui._booking_actions), an Assign beside a name in Details' Free then table, Conflicts'
Fix it, Home's To do and Fix first "Find someone" for one booking, Open needs' Assign and Assignments' ?event= address. They
open it through assign._open_assign, or open_fill, which also says where it came from (`back`: "todo" when To do
opened it, the only time the done line offers "Back to To do"); ui.show_details is the one router, so Details and
this pop-up never open on the same run (Streamlit refuses two at once).

Inside, from the top, one line: the booking in words (readiness.named_title), its day and time, then the need with
its mark and why ("Archery · Morning Group · Wed Dec 30, 2:15–3:30 PM · ✕ No instructor: Indy T. can't make it.",
fixes.need_of). Then the best TOP picks, in fixes.rank_people's one order for people (the ski sheet's lists for one
of its lessons, Same resort, Resort change, Call list, each card naming its list; nobody whose pick would break a
ski must-rule) or roundup/places' order for a room or a vehicle (rank_rooms, rank_vehicles: the rooms the program uses
most, never a lodge room or a meetings-only room for a program; the same kind of vehicle first, then seats, never a
trailer for people) and the Assign form's own for a horse. Each card: the name ("Best fit" on
the first), role and level ("Instructor · Level 3", "Intern · assists"), state ("Already at work"), an hours bar
("24 of 40 h this week", navy; "Over hours" past the limit, never orange) and what it settles and breaks, worked out
on planning.Trial for the picks only. Pick shows "✓ Picked" on that card and the person's day with this booking
dotted in beside it (views/day_panel.py), their week and what putting them on it breaks. "More people (N)" and
"Left out (N), and why" are folded under the picks (no previews: rank_people's and left_out's rows), then "How we
pick" (fixes.ORDER_WORDS) and the offer, quiet, before anything is filled. The footer (Assign and publish, Save as a
draft, Cancel; only "Save as a draft anyway" when the pick breaks a conflict) stays on screen at the pop-up's
bottom. "Someone else" is the whole Assign form (assign.assign_form). Volunteers are a count and an offer, never a
person picked.

After a save the pop-up says so in one line until it closes ("✓ Filled · Emery P. takes Wren G.'s place", with the
Calendar on that day, the person's week and Undo; a draft "✎ Draft saved · Emery P. on it · Review it on
Assignments"; a ski sheet lesson ends "Write it on the ski sheet too."), then "Also needs" when something is still
missing, and no offer. Open needs' Who could cover and Someone called out put the same check under a name
(confirm_under) instead of a second pop-up.

Lodge & operations (store right "places" without "assignments", places_only; owner question 7's default) gets the
pop-up "Another room or vehicle" on a booking whose room or vehicle has to change, and only that (fillable,
needs_here): each pick one "Move it to Van 03" button, published at once (Store.move_place); then "✓ Moved to Van 03 ·
See it · Undo" and a quiet "Change it where it was booked too (its Outlook calendar)." (in Salesforce for a Salesforce
booking): Roundup never writes to the system it was booked in.

Writes only Roundup's own store, through assign.save_assignment (Lodge's moves through Store.move_place) (rights "assignments" and "publish"; Leadership's
yes is published as any program manager's Assign and publish is). Never a reason for time off or for not making a
shift: only that it is so.
"""
from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from .. import assistant, catalog, fixes, icons, people, places, planning, readiness, rules, skicover, ui
from .. import config as C
from .. import needs as needs_mod
from .. import store as rstore
from . import assign, day_panel

PAGE = "fill"
TOP = 3                     # the picks offered before "Someone else"
CACHE = "_rb_fill_rows"     # the picks worked out, kept until anything they read changes
CACHE_MAX = 24
OK, WARN, INFO = "✔︎", "⚠︎", "ⓘ"
SKIP_STATUS = ("cancelled", "estimate")  # an estimate is a guess at a group: nobody goes on it yet
BACK_TODO = "todo"          # open_fill's `back` when To do opened it: only then "Back to To do"
PICKED = "✓ Picked"
WAIT_WORDS = "Finding who could take it…"  # a wait over half a second names what it works out (st.spinner)
OVER = "Over hours"
SKI_TAIL = "Write it on the ski sheet too."
MUST_RULES = ("ski_aud_08", "ski_aud_09")  # a ski lesson's must-rules (views/ski_cover.pick_problems)
JUDGED_MAX = TOP + 6        # a ski lesson: at most this many people judged to find TOP that break no must-rule
# Where each person is then, in a card's words (fixes.rank_people's `state`, when it gives one, says the same).
STATE_WORDS = {needs_mod.AT_WORK: "Already at work", needs_mod.BETWEEN: "Working that day, free then",
               needs_mod.OFF_SHIFT: "Not working that day"}
ORDER_WORDS = fixes.ORDER_WORDS  # "How we pick: ..." (the one order, fixes.rank_people)
SKI_GROUPS = {"same_resort": "Same resort", "resort_change": "Resort change", "call_list": "Call list"}


# ---------------------------------------------------------------------------
# What a booking needs, in words
# ---------------------------------------------------------------------------
def _d(ev) -> dict:
    return ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)


def form_key(event_id) -> str:
    """The keys of the pop-up's own widgets start with this (assign._open_assign clears them)."""
    return f"fill-{ui.wkey(event_id)}"


def places_only(ctx: ui.Context) -> bool:
    """A role that moves rooms and vehicles but assigns nobody (store right "places" without "assignments": Lodge &
    operations, owner question 7's default): its pop-up offers only another room or vehicle, moved at once."""
    return not ctx.can("assignments") and ctx.can("places")


def fillable(ctx: ui.Context, ev) -> bool:
    """Does Details offer to fill this booking: a role that assigns, on a booking Roundup may put someone on that
    isn't over yet (Utah's clock, todo.now_for: one that ended at noon needs nobody at 6 PM). Never time off, a
    closure, a day's banner, a meeting, an estimate or one cancelled; a duty planned in Roundup is changed on
    Assignments → Duties. Lodge & operations (places_only) only on a booking whose room or vehicle needs to change
    (needs_here holds a room or vehicle need)."""
    from ..todo import now_for
    if not (ctx.can("assignments") or ctx.can("places")) or ctx.store is None or ev is None:
        return False
    e = _d(ev)
    if e.get("event_type") in fixes.NEVER_FILLED or e.get("status") in SKIP_STATUS:
        return False
    if e.get("source") == planning.SOURCE:
        return False
    if pd.Timestamp(e["end"]) <= pd.Timestamp(now_for(ctx.snap.mode, ui.today(ctx))):
        return False
    return not places_only(ctx) or bool(needs_here(ctx, ev))


def needs_here(ctx: ui.Context, ev) -> list[dict]:
    """What a pick fills on this booking (fixes.need_of with the hits on screen), in the order to fill it; never
    volunteers (a count and an offer only). For Lodge & operations (places_only) only a room or a vehicle."""
    found = fixes.need_of(_d(ev), ctx.violations, staff=ctx.snap.staff, resources=ctx.snap.resources)
    kinds = rstore.PLACE_KINDS if places_only(ctx) else tuple(fixes.FORM_KIND)
    return [n for n in found if n["kind"] in fixes.FORM_KIND and n["kind"] in kinds]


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


def _named(ctx: ui.Context, kind: str, value: str) -> dict:
    """A pick's name as the pop-up says it everywhere ("Wren G.", as the check under it, Open needs' "Best fit:" and
    the done line say it), and a person's full name for the card's hover text (`full`)."""
    if kind != "staff":
        return {"name": _name(ctx, kind, value, short=False)}
    full = _name(ctx, "staff", value, short=False)
    return {"name": people.short_name(full), "full": full}


def _name_html(c: dict) -> str:
    """A pick's name in bold, with the full name as its hover text where it differs ("Wren G." / "Wren Gale")."""
    name = html.escape(ui.keep_together(c["name"]))
    full = str(c.get("full") or "")
    hover = f" title='{html.escape(full, quote=True)}'" if full and full != c["name"] else ""
    return f"<strong{hover}>{name}</strong>"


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


def need_label(ctx: ui.Context, need: dict) -> tuple[str, str]:
    """(mark, words) for the need on the top line, as the booking's status says it: ("✕", "No instructor"),
    ("!", "Needs 2 more staff"), ("⚠︎", "Needs another room") for a room, vehicle or horse a conflict takes out, and
    ("ⓘ", "Check") when only a check asks for a pick (fixes.need_of's "check"): nothing is missing then."""
    kind, repl, n = need["kind"], need.get("replaces") or "", int(need.get("count") or 1)
    if need.get("check"):
        return "ⓘ", "Check"
    if kind == "instructor":
        return readiness.ICONS[readiness.NO_INSTRUCTOR], ("No instructor" if n == 1 else f"Needs {n} instructors")
    if kind == "staff":
        if repl:
            return readiness.ICONS[readiness.NEEDS], f"Needs someone in {_name(ctx, 'staff', repl)}'s place"
        return readiness.ICONS[readiness.NEEDS], ("Needs staff" if n == 1 else f"Needs {n} more staff")
    if repl:
        return WARN, f"Needs another {kind}"
    return readiness.ICONS[readiness.NEEDS], (f"Needs a {kind}" if n == 1 else f"Needs {n} {kind}s")


def when_words(ev) -> str:
    """The booking's day and time for the top line: 'Sat Dec 19, 10:30 AM–12:00 PM' (assign.when); an all-day
    booking 'Sat Dec 19 · All day', one over several days 'Sat Dec 19 to Mon Dec 21' (all day), or with its times
    'Sat Dec 19, 3:00 PM to Mon Dec 21, 11:00 AM'. Never '12:00 AM–12:00 AM'."""
    evd = _d(ev)
    start, end = pd.Timestamp(evd["start"]), pd.Timestamp(evd["end"])
    midnight = start == start.normalize() and end == end.normalize() and end > start
    if bool(evd.get("all_day")) or midnight:
        last = (end - pd.Timedelta(days=1)) if end == end.normalize() and end > start else end
        if last.date() <= start.date():
            return f"{start:%a %b} {start.day} · All day"
        return f"{start:%a %b} {start.day} to {last:%a %b} {last.day}"
    if end.date() > start.date() and not (end == end.normalize() and end - start <= pd.Timedelta(days=1)):
        return (f"{start:%a %b} {start.day}, {rules.fmt_time(start)} to {end:%a %b} {end.day}, "
                f"{rules.fmt_time(end)}")
    return assign.when(evd)


def top_words(ctx: ui.Context, ev, need: dict | None) -> list[str]:
    """The top line's parts, in order: the booking in words (readiness.named_title), its day and time, then the
    need with its mark and why ("✕ No instructor: Indy T. can't make it."); without a need, the first two only.
    Never a reason: only that someone can't make it or is on time off."""
    evd = _d(ev)
    parts = [readiness.named_title(evd) or str(evd.get("title") or ""), when_words(evd)]
    if need is not None:
        mark, words = need_label(ctx, need)
        why = str(need.get("why") or "").strip()
        parts.append(f"{mark} {words}: {why}" if why else f"{mark} {words}.")
    return parts


def top_html(ctx: ui.Context, ev, need: dict | None) -> str:
    """One line that wraps only between words: each part kept whole where it must be (a time, a date, a name), the
    "·" between them kept with the word before it, so no line starts with one."""
    parts = [html.escape(ui.keep_together(p)) for p in top_words(ctx, ev, need)]
    head = f"<strong>{parts[0]}</strong>" if parts else ""
    rest = "".join(f"{ui.NBSP}· {p}" for p in parts[1:])
    return f"<p class='rb-fill-top'>{head}{rest}</p>"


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
    # As if saved: the trial row is a draft only to be merged, so a lesson whose only instructor it would be doesn't
    # read "No instructor" for it (readiness' draft-only status is for drafts already saved).
    return readiness.status_of(merged.iloc[0], ctx.volunteer_ids, drafts=False) if not merged.empty else None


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


def _today(ctx: ui.Context) -> date:
    """Utah's today (the sample's own while it shows another day): what "this week" counts from."""
    from .. import todo
    return todo.now_for(ctx.snap.mode, ui.today(ctx)).date()


def role_words(ctx: ui.Context, p: dict, lesson: bool) -> str:
    """'Instructor · Level 3', 'Instructor', 'Group facilitator', 'Intern · assists' (an intern on a lesson):
    fixes.rank_people's own words when it gives them."""
    if p.get("role_words"):
        return str(p["role_words"])
    role = str(p.get("role") or "").strip()
    if lesson and role.casefold() == "intern":
        return "Intern · assists"
    level = str(p.get("level") or ctx.levels.get(str(p.get("staff_id") or ""), "") or "")
    return " · ".join(x for x in (role[:1].upper() + role[1:], level) if x)


def state_words(p: dict) -> str:
    """Where they are then: 'Already at work', 'Working that day, free then', 'Not working that day'."""
    if p.get("state"):
        return str(p["state"])
    status = str(p.get("status") or "")
    return STATE_WORDS.get(status, status)


def hours_words(ctx: ui.Context, c: dict) -> str:
    """'24 of 40 h this week' ('24¾ h this week' with no limit), 'in the week of Mon Dec 28' when the booking isn't
    this week (as Fix first's and the Team day's bars, team_day.week_when, say it); "" without hours."""
    if c.get("hours") is None:
        return ""
    from .. import myday
    h = myday._quarters(float(c["hours"] or 0.0))  # to the quarter, never a decimal, as the Team day's bars say it
    monday = c.get("week_of")
    when = "this week"
    if monday is not None and rules.week_start(_today(ctx)) != monday:
        when = f"in the week of {monday:%a %b} {monday.day}"
    limit = c.get("limit")
    return f"{h} of {myday._quarters(float(limit))} h {when}" if limit else f"{h} h {when}"


def _person(ctx: ui.Context, ev: dict, need: dict, p: dict, limits: dict) -> dict:
    """One person as a pick: their id and name, why (fixes.why_line), and the card's words (role and level, state,
    hours this week against their limit, the week it counts, a ski lesson's list)."""
    sid = str(p["staff_id"])
    lesson = need["kind"] == "instructor"
    hours = p.get("hours", p.get("hours_this_week"))
    limit = p.get("limit") or limits.get(sid)
    week = p.get("week_of") or rules.week_start(pd.Timestamp(ev["start"]).date())
    if isinstance(week, str):
        week = date.fromisoformat(week[:10])
    elif isinstance(week, pd.Timestamp):
        week = week.date()
    c = {"value": sid, **_named(ctx, "staff", sid), "why": str(p.get("why") or ""),
         "role_words": role_words(ctx, p, lesson), "state": state_words(p),
         "hours": float(hours) if hours is not None and pd.notna(hours) else None,
         "limit": float(limit) if limit else None, "week_of": week,
         "group": SKI_GROUPS.get(str(p.get("list") or ""), ""), "lessons_words": str(p.get("words") or "")}
    c["hours_text"] = hours_words(ctx, c)
    return c


def _everyone(ctx: ui.Context, ev: dict, need: dict) -> list[dict]:
    """Everyone who could fill a need, in order: people (fixes.rank_people, with the card's words) or a room,
    vehicle or horse that is free then (the Assign form's order: a horse with its lessons that day)."""
    kind = fixes.FORM_KIND[need["kind"]]
    if kind == "staff":
        ranked = fixes.rank_people(ev, ctx.snap.events, ctx.snap.staff, ctx.plans, need=need["kind"],
                                   instead_of=need.get("replaces") or "", mine=ctx.view.programs,
                                   ski=skicover.inputs(ctx.snap))
        limits = fixes._limits(ctx.snap.staff)
        return [_person(ctx, ev, need, p, limits) for p in ranked]
    ids, labels = assign._resource_options(ctx, ev, kind, need.get("replaces") or "")
    if kind in rstore.PLACE_KINDS:
        return [{"value": c["value"], "name": c["name"], "why": c["why"]}
                for c in _place_order(ctx, ev, need, ids, labels)[0]]
    everyone = []
    for rid in ids:
        label = labels[rid]
        if "booked then" in label:
            continue  # busy then: "Someone or something else" lists them (a horse out of work is never listed)
        rest = label.split(" · ", 1)[1] if " · " in label else ""
        everyone.append({"value": rid, "name": _name(ctx, kind, rid, short=False),
                         "why": "Free then" if rest in ("", "free") else rest.replace(" · free", "").capitalize()})
    return everyone


def _free_ids(ids: list[str], labels: dict[str, str]) -> list[str]:
    """The rooms or vehicles the Assign form's picker says are free then (never "booked then")."""
    return [rid for rid in ids if "booked then" not in labels[rid]]


def _place_order(ctx: ui.Context, ev: dict, need: dict, ids: list[str] | None = None,
                 labels: dict[str, str] | None = None) -> tuple[list[dict], list[dict]]:
    """(the rooms or vehicles that fit, in places' one order with why; the ones left out, with why): places.rank_rooms
    and left_out_rooms (never a lodge room for a program, nor a room only meetings use; the rooms the program uses
    most first), or rank_vehicles and left_out_vehicles (the same kind with the seats; never a trailer in place of a
    vehicle that carries people). Free means free in the Assign form's own check (assign._resource_options)."""
    kind, repl = fixes.FORM_KIND[need["kind"]], need.get("replaces") or ""
    if ids is None or labels is None:
        ids, labels = assign._resource_options(ctx, ev, kind, repl)
    free = _free_ids(ids, labels)
    res = ctx.snap.resources
    if kind == "room":
        today = ui.today(ctx)
        return (places.rank_rooms(ev, res, ctx.snap.events, free_ids=free, instead=repl, today=today),
                places.left_out_rooms(ev, res, ctx.snap.events, free_ids=free, instead=repl, today=today))
    return (places.rank_vehicles(ev, res, free_ids=free, instead=repl),
            places.left_out_vehicles(ev, res, free_ids=free, instead=repl))


def _ordered(ctx: ui.Context, ev: dict, need: dict, everyone: list[dict], hit: str = "") -> list[dict]:
    """`everyone`, with the conflict's own ready-made fixes for this booking first (_from_hit), each once."""
    kind = fixes.FORM_KIND[need["kind"]]
    by = {c["value"]: c for c in everyone}
    return [by.get(v) or {"value": v, **_named(ctx, kind, v), "why": FROM_HIT}
            for v in dict.fromkeys([*_from_hit(ctx, ev, need, hit), *by])]


def _picked_one(ctx: ui.Context, ev: dict, need: dict, pick: str, everyone: list[dict]) -> dict:
    """Someone picked already (an Assign beside a name): their row from the list, else their name and role from
    the staff list, said not to be on it."""
    kind = fixes.FORM_KIND[need["kind"]]
    found = next((c for c in everyone if c["value"] == pick), None)
    if found is not None:
        return found
    row = {"value": pick, **_named(ctx, kind, pick), "why": NOT_LISTED}
    if kind == "staff":
        staff = ctx.snap.staff
        hit = staff[staff["staff_id"].astype(str) == pick] if staff is not None and not staff.empty else staff
        p = hit.iloc[0].to_dict() if hit is not None and not hit.empty else {"staff_id": pick}
        row.update({"role_words": role_words(ctx, p, need["kind"] == "instructor"), "state": NOT_LISTED})
    return row


def _candidates(ctx: ui.Context, ev: dict, need: dict, pick: str = "", hit: str = "") -> list[dict]:
    """The best TOP for a need, in order: people (fixes.rank_people) or a room, vehicle or horse (the Assign form's
    order, free ones only: a horse with its lessons that day). `hit`: the conflict Fix it came from, whose ready-made
    fixes for this booking come first (_from_hit). `pick`: someone picked already (an Assign beside a name), first
    when not among them."""
    everyone = _everyone(ctx, ev, need)
    out = _ordered(ctx, ev, need, everyone, hit)[:TOP]
    if pick and pick not in {c["value"] for c in out}:
        out.insert(0, _picked_one(ctx, ev, need, pick, everyone))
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


def _sheet_lesson(ctx: ui.Context, evd: dict) -> bool:
    """One of the ski sheet's lessons (views/ski_cover.is_sheet_lesson, told apart by its own source first)."""
    if not skicover.is_sheet_lesson(evd):
        return False
    ski = skicover.inputs(ctx.snap)
    return ski is not None and skicover.is_sheet_lesson(evd, ski)


def _must_broken(c: dict) -> list[dict]:
    """The ski must-rules (AUD-08, AUD-09) a judged pick would break, as its new hits' rows."""
    new = c.get("new")
    if new is None or new.empty or "rule_id" not in new.columns:
        return []
    return new[new["rule_id"].isin(MUST_RULES)].to_dict("records")


# A person left out, in a card's short words, from fixes.left_out's why (its own `state` when it gives one).
def left_state(p: dict, why: str) -> str:
    """'Busy then', 'On time off', 'Not checked off for this lesson', 'Would go over 40 hours', 'Needs a day off',
    'Said they can't make it'; never a reason for time off."""
    if p.get("state") and str(p.get("state")) not in STATE_WORDS.values():
        return str(p["state"])
    w = str(why or "")
    if w == fixes.SAID_NO:
        return "Said they can't make it"
    if w in (fixes.ON_TIME_OFF, skicover.ON_TIME_OFF):
        return "On time off"
    if w == skicover.NOT_CHECKED_OFF:
        return "Not checked off for this lesson"
    if w.startswith("already on") or w.startswith("booked elsewhere"):
        return "Busy then"
    if w.startswith("would go over"):
        return "Would go over " + w[len("would go over "):].replace(" this week", "")
    if w.startswith("would have fewer than"):
        return "Needs a day off"
    return w[:1].upper() + w[1:]


def _gather(ctx: ui.Context, evd: dict, need: dict, pick: str, hit: str) -> dict:
    """{"picks": the best TOP judged (_judge) with the first that breaks no conflict marked `best`; "more": the rest of
    rank_people's order, unjudged; "left": everyone else who could do it, each with a short state and why}. A ski
    sheet lesson never offers someone whose pick would break a must-rule: they go under left with the rule in words
    (a person picked already stays the pick, as the manager asked)."""
    kind = fixes.FORM_KIND[need["kind"]]
    everyone = _everyone(ctx, evd, need)
    ordered = _ordered(ctx, evd, need, everyone, hit)
    ski = kind == "staff" and _sheet_lesson(ctx, evd)
    chosen, dropped, seen = [], [], 0
    if not ski:
        chosen = _judge(ctx, evd, need, ordered[:TOP])
        seen = len(chosen)
    else:
        while len(chosen) < TOP and seen < min(len(ordered), JUDGED_MAX):
            batch = ordered[seen:seen + TOP - len(chosen)]
            seen += len(batch)
            for c in _judge(ctx, evd, need, batch):
                broken = _must_broken(c)
                if broken:
                    words = "; ".join(dict.fromkeys(str(r.get("message") or r.get("rule") or "") for r in broken))
                    rule = ", ".join(dict.fromkeys(str(r.get("rule") or "") for r in broken))
                    dropped.append({**c, "state": f"Breaks {rule}" if rule else "Breaks a ski rule", "why": words})
                else:
                    chosen.append(c)
    # The best fit, as fixes.best_add (Details, Fix first) and Open needs name it: the first in the one order that
    # breaks no conflict (a check is said on its card, never a reason to pass them over), before a pick from further
    # down the order is put in front.
    best = next((c for c in chosen if not c["conflict"]), chosen[0] if chosen else None)
    if pick and pick not in {c["value"] for c in chosen}:
        chosen = [*_judge(ctx, evd, need, [_picked_one(ctx, evd, need, pick, everyone)]), *chosen]
        dropped = [c for c in dropped if c["value"] != pick]
        best = best or chosen[0]
    shown = {c["value"] for c in chosen} | {c["value"] for c in dropped}
    more = [c for c in ordered[seen:] if c["value"] not in shown] if kind in ("staff", *rstore.PLACE_KINDS) else []
    left = [{"value": c["value"], "name": c["name"], "full": c.get("full", ""), "role_words": c.get("role_words", ""),
             "state": c["state"], "why": c["why"]} for c in dropped]
    if kind in rstore.PLACE_KINDS:  # a lodge room, a room only meetings use, a trailer, one booked then: and why
        left += [{"value": c["value"], "name": c["name"], "role_words": "", "state": c["why"], "why": c["why"]}
                 for c in _place_order(ctx, evd, need)[1] if c["value"] not in shown]
    if kind == "staff":
        free = {c["value"] for c in everyone}
        for p, why in fixes.left_out(evd, ctx.snap.events, ctx.snap.staff, ctx.plans, free,
                                     instead_of=need.get("replaces") or None, ski=skicover.inputs(ctx.snap)):
            sid = str(p["staff_id"])
            if sid in shown:
                continue
            left.append({"value": sid, **_named(ctx, "staff", sid),
                         "role_words": role_words(ctx, p, need["kind"] == "instructor"), "state": left_state(p, why),
                         "why": str(why)})
    return {"picks": [{**c, "best": c is best} for c in chosen], "more": more, "left": left}


def _stamp(ctx: ui.Context, evd: dict, need: dict, pick: str, hit: str) -> tuple:
    return (str(evd["event_id"]), need["kind"], need.get("replaces") or "", pick, hit,
            ctx.store.version() if ctx.store is not None else 0, str(ctx.snap.refreshed_at), ctx.view.role,
            tuple(ctx.view.programs or ()), catalog.overrides_key())


def _kept(ctx: ui.Context, ev, need: dict, pick: str = "", hit: str = "") -> dict:
    """_gather's answer, kept until anything it reads changes: the store, the data, the role, My programs or a
    rule's settings. Worked out without a spinner: a click is one quiet run."""
    evd = _d(ev)
    stamp = _stamp(ctx, evd, need, pick, hit)
    cache = st.session_state.setdefault(CACHE, {})
    if stamp not in cache:
        cache[stamp] = _gather(ctx, evd, need, pick, hit)
        while len(cache) > CACHE_MAX:
            cache.pop(next(iter(cache)))
    return cache[stamp]


def picks(ctx: ui.Context, ev, need: dict, pick: str = "", hit: str = "") -> list[dict]:
    """The picks for a need, judged (_judge), kept until anything they read changes: the store, the data, the role,
    My programs or a rule's settings. The first that breaks no conflict is the best fit (`best`)."""
    return _kept(ctx, ev, need, pick, hit)["picks"]


def rest(ctx: ui.Context, ev, need: dict, pick: str = "", hit: str = "") -> tuple[list[dict], list[dict]]:
    """(More people, Left out) for a need: the rest of the one order, and everyone else who could do it with a short
    state and why. Never judged: no previews for them."""
    found = _kept(ctx, ev, need, pick, hit)
    return found["more"], found["left"]


# ---------------------------------------------------------------------------
# Saving, and what it did
# ---------------------------------------------------------------------------
DONE_SCROLL = "_rb_fill_done_scroll"  # the booking whose done line a save just drew: brought into view once


def _save(ctx: ui.Context, asg: dict, summary: str, what: str, title: str, key: str, publish_now: bool) -> None:
    """save_buttons' callback in the pop-up (assign.save_assignment), said in the pop-up's own line instead of
    the form's: kept until the pop-up closes, with links and Undo (a draft's too: taking it back tells nobody)."""
    got = assign.save_assignment(ctx, asg, summary, what, title, key, publish_now)
    if not got.get("ok"):
        return  # the refusal is said where the buttons were (assign.show_done at `key`-said)
    where = f"{key}-said"
    st.session_state.get(assign.NOTES, {}).pop(where, None)
    st.session_state.get(assign.LINKS, {}).pop(where, None)
    undo = st.session_state.get(assign.UNDO, {}).pop(where, None)
    row_id, saved = (undo[0], undo[3] if len(undo) > 3 else None) if undo else (None, None)
    if not publish_now and got.get("row_id") is not None and ctx.store is not None:  # a draft: Undo takes it back
        row_id = got["row_id"]
        saved = rstore.saved_row(ctx.store.get("assignments", int(row_id)))
    st.session_state.setdefault(assign.FILLED, {})[str(asg["event_id"])] = {
        "kind": asg["kind"], "value": str(asg["value"]), "replaces": str(asg.get("replaces") or ""),
        "published": bool(publish_now), "row_id": row_id, "after": got.get("after", ""),
        "duty": bool(got.get("duty")), "saved": saved}
    st.session_state[DONE_SCROLL] = str(asg["event_id"])


def filled(event_id) -> dict | None:
    """What a save in the pop-up (or under a name in Who could cover) did for this booking, while it's open (never a
    move of Lodge & operations', which says itself: _moved)."""
    done = (st.session_state.get(assign.FILLED) or {}).get(str(event_id))
    return None if done and done.get("moved") else done


def _initials(ev) -> str:
    """A ski sheet lesson's participant initials from its title ("Ski lesson · L.H." -> "L.H."), else ""."""
    title = str(_d(ev).get("title") or "")
    tail = title.rsplit(" · ", 1)[1].strip() if " · " in title else ""
    return tail if tail and tail.replace(".", "").isalpha() and tail.replace(".", "").isupper() and "." in tail \
        else ""


def done_words(ctx: ui.Context, ev, done: dict, whole: bool = True, ski: bool | None = None) -> str:
    """The done line's words: '✓ Filled · Emery P. takes Wren G.'s place' ('✓ Assigned · …' while more of the
    same need is left, `whole` False), '✓ Filled · Emery P. teaches it', a draft '✎ Draft saved · Emery P. on it'.
    A ski sheet lesson: '✓ Done: Kai M. teaches L.H.'s lesson, Thu Dec 24, 9:30 AM. Write it on the ski sheet
    too.' What publishing also did (offers it closed, a duty) follows as its own sentence."""
    evd = _d(ev)
    who = _name(ctx, done["kind"], done["value"])
    gone = _name(ctx, done["kind"], done.get("replaces") or "")
    ski = _sheet_lesson(ctx, evd) if ski is None else ski
    if not done["published"]:
        return f"✎ Draft saved · {who} on it" + (f" in {gone}'s place" if gone else "")
    after = str(done.get("after") or "").strip()
    if ski and done["kind"] == "staff":
        initials = _initials(evd)
        lesson = f"{initials}'s lesson" if initials else str(evd.get("title") or "the lesson").rstrip(".")
        line = f"✓ Done: {who} teaches {lesson}, {_when_short(evd)}." + (f" {after}" if after else "")
        return f"{line} {SKI_TAIL}"
    if gone:
        what = f"{who} takes {gone}'s place"
    elif done["kind"] == "staff":
        what = f"{who} {'teaches it' if people.teach_word(evd.get('event_type')) == people.WORDS['teach'] else 'is on it'}"
    else:
        what = f"{who} is on it"
    line = f"✓ {'Filled' if whole else 'Assigned'} · {what}"
    return f"{line}. {after}" if after else line


def _undo(ctx: ui.Context, event_id: str, row_id: int, who: str, title: str, back: str = "",
          saved: dict | None = None, draft: bool = False) -> None:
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
    if draft:
        assign.note(f"Undone: the draft putting {who} on {assign.full_stop(title)}", f"{key}-undone")
        return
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


def done_block(ctx: ui.Context, ev, done: dict, here: str, key: str, links: bool = True, *, back: str = "",
               whole: bool = True) -> None:
    """What a save did, in one line that wraps between its parts: the words (done_words), then the Calendar on
    that day and the person's week (a draft: Review it on Assignments), "Back to To do" only when To do opened the
    pop-up (`back` "todo"), and Undo while the row is as it was saved (a duty is changed on Assignments → Duties).
    `links` False: Undo only (inside another page's own pop-up, which a link to another page would leave open).
    The same words wherever it is drawn: this pop-up, under a name (filled_block), Home's Fix first."""
    day = pd.Timestamp(ev["start"]).date()
    iso = day.isoformat()
    words = done_words(ctx, ev, done, whole=whole)
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_fill_after_{key}"):
        st.markdown(f"<div class='rb-ok rb-done rb-fill-done'>{html.escape(ui.keep_together(words))}</div>",
                    unsafe_allow_html=True, width="content")
        if links:
            if done["published"]:
                _link("calendar", here, f"See it on the Calendar ({day:%a %b} {day.day})",
                      ":material/calendar_month:", {"day": iso}, f"{key}-cal", calendar_day=iso)
                if done["kind"] == "staff":
                    _link("my", here, f"{_name(ctx, 'staff', done['value'])}'s week", ":material/date_range:",
                          {"person": done["value"], "day": iso, "span": "week"}, f"{key}-week")
            else:
                _link("assign", here, "Review it on Assignments", ":material/edit_note:", {"tab": "drafts"},
                      f"{key}-drafts")
            if back == BACK_TODO:
                _link("home", here, "Back to To do", ":material/arrow_back:", {}, f"{key}-home")
        if (done.get("row_id") and ctx.can("assignments")
                and assign.still_saved(ctx.store, done["row_id"], done.get("saved"))):  # gone or changed: no Undo
            who = _name(ctx, done["kind"], done["value"])
            gone = _name(ctx, done["kind"], done.get("replaces") or "")
            ui.action_button("undo", "Undo", f"{key}-undo", f"Undo: {who} on {ev['title']}", on_click=_undo,
                             args=(ctx, str(ev["event_id"]), done["row_id"], who, str(ev["title"]), gone,
                                   done.get("saved"), not done["published"]))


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


def _hours_html(c: dict) -> str:
    """'24 of 40 h this week' beside a navy bar of how much of their limit that is; past the limit a clock and
    "Over hours" (navy, never orange). The bar is a picture of the words beside it, so screen readers skip it."""
    text = str(c.get("hours_text") or "")
    if not text:
        return ""
    limit, hours = c.get("limit"), float(c.get("hours") or 0.0)
    bar, over = "", ""
    if limit:
        share = max(0.0, min(1.0, hours / float(limit)))
        bar = (f"<span class='rb-fill-bar' aria-hidden='true'><span style='width:{share * 100:.0f}%'></span>"
               "</span>")
        if hours > float(limit):
            over = f"<span class='rb-fill-over'>{icons.icon('time')}{ui.NBSP}{OVER}</span>"
    return f"<div class='rb-fill-hours'>{bar}<span>{html.escape(ui.keep_together(text))}</span>{over}</div>"


def _settles_html(c: dict) -> str:
    """'✔︎ Settles: No instructor · ✔︎ Breaks: nothing', or the rule it breaks and whether that is a conflict."""
    bits = []
    if c.get("settles"):
        bits.append(f"{OK} Settles: {html.escape(', '.join(c['settles']))}")
    if c.get("breaks"):
        sort = "a conflict" if c["conflict"] else "a check"
        bits.append(f"{WARN if c['conflict'] else INFO} Breaks: {html.escape(', '.join(c['breaks']))} ({sort})")
    else:
        bits.append(f"{OK} Breaks: nothing")
    return f"<div class='rb-fill-line'>{f'{ui.NBSP}· '.join(bits)}</div>"


def _row_html(c: dict, picked: bool) -> str:
    """One pick as a card: the name ("Best fit" on the first; a ski lesson's list, small), role and level and where
    they are then, their hours this week with a bar, then what picking them settles and breaks. A room, vehicle or
    horse: its name, why (its lessons that day) and the same Settles and Breaks."""
    best = f"<span class='rb-fill-best'>{ui.NBSP}· {fixes.BEST_FIT.replace(' ', ui.NBSP)}</span>" \
        if c.get("best") else ""
    group = f"<span class='rb-muted rb-fill-group'>{ui.NBSP}· {html.escape(c['group'])}</span>" \
        if c.get("group") else ""
    meta = " · ".join(x for x in (c.get("role_words") or "", c.get("state") or "") if x)
    if meta:
        meta_html = f"<div class='rb-fill-meta'>{html.escape(ui.keep_together(meta))}</div>"
    else:
        meta_html = f"<div class='rb-muted'>{html.escape(ui.keep_together(c['why']))}</div>" if c.get("why") else ""
    week = ""
    if c.get("group") and c.get("lessons_words"):  # a ski lesson's people: their week of lessons
        week = f"<div class='rb-muted'>{html.escape(ui.keep_counts(c['lessons_words']))}</div>"
    cls = "rb-fill-row rb-fill-picked" if picked else "rb-fill-row"
    return (f"<div class='{cls}'><div class='rb-fill-name'>{_name_html(c)}"
            f"{best}{group}</div>{meta_html}{_hours_html(c)}{week}{_settles_html(c)}</div>")


CSS = """
.rb-fill-top { margin: 0 0 .55rem 0; line-height: 1.45; text-wrap: pretty; }
.rb-fill-row { padding: .15rem 0 .15rem .55rem; line-height: 1.35; border-left: 3px solid transparent; }
.rb-fill-row strong { font-weight: 600; }
.rb-fill-picked { border-left-color: var(--rb-heading); }
.rb-fill-best { color: var(--rb-heading); font-weight: 600; }
.rb-fill-group { font-size: .88rem; }
.rb-fill-meta { font-size: .92rem; }
.rb-fill-line { font-size: .92rem; }
.rb-fill-hours { display: flex; flex-wrap: wrap; align-items: center; gap: .2rem .45rem; font-size: .92rem; }
.rb-fill-bar { display: inline-block; flex: 0 0 auto; width: 4.5rem; height: .45rem; border-radius: .25rem;
  background: var(--rb-surface); border: 1px solid var(--rb-border); overflow: hidden; }
.rb-fill-bar > span { display: block; height: 100%; background: var(--rb-heading); }
.rb-fill-over { color: var(--rb-heading); font-weight: 600; display: inline-flex; align-items: center; }
.rb-fill-tag { color: var(--rb-heading); font-weight: 700; white-space: nowrap; }
.rb-fill-head { margin: 0 0 .4rem 0; line-height: 1.4; }
.rb-fill-done { margin: 0; }
.rb-fill-more { line-height: 1.35; padding: .1rem 0; }
[data-testid="stDialog"] div:has(.st-key-rb_fill_footer) { overflow: visible !important; }
[data-testid="stDialog"] div:has(> [role="dialog"]):has(.st-key-rb_fill_footer) { overflow: clip !important; }
[data-testid="stDialog"] section[role="dialog"]:has(.st-key-rb_fill_footer):focus { outline: none; }
[data-testid="stDialog"] [data-testid="stLayoutWrapper"]:has(> .st-key-rb_fill_footer) { position: sticky;
  bottom: -2rem; z-index: 10; }
[data-testid="stDialog"] .st-key-rb_fill_footer { background: var(--rb-card, #fff);
  border-top: 1px solid var(--rb-border); padding: .45rem 0 2.3rem 0; margin: .3rem 0 -2rem 0; }
/* A phone (or extra-large text): one row of short labels, no icons, each button sharing the row (compact), whole
   words never cut: a label keeps its own width and the buttons share what's left. */
[class*="st-key-rb_fill_footc_"] { flex-wrap: nowrap !important; gap: 6px !important; }
[class*="st-key-rb_fill_footc_"] > [data-testid="stElementContainer"] { flex: 1 1 auto !important; width: auto !important;
  min-width: max-content !important; }
[class*="st-key-rb_fill_footc_"] button { width: 100%; padding-left: 8px !important; padding-right: 8px !important; }
[class*="st-key-rb_fill_footc_"] [data-testid="stMarkdownContainer"] { min-width: max-content; }
[class*="st-key-rb_fill_footc_"] button p { white-space: nowrap; font-size: .9em; }
[class*="st-key-rb_fill_footc_"] button span:has(> [data-testid="stIconMaterial"]),
[class*="st-key-rb_fill_footc_"] button [data-testid="stIconMaterial"] { display: none !important; }
/* Wider than a phone (extra-large text on a computer): the buttons keep their own width, the yes first. */
@media (min-width: 641px) {
  [class*="st-key-rb_fill_footc_"] > [data-testid="stElementContainer"] { flex: 0 0 auto !important; }
  [class*="st-key-rb_fill_footc_"] button { padding-left: 1rem !important; padding-right: 1rem !important; }
}
/* On a phone the pop-up gives its words more of the screen (its sides were 1.5rem each), so the footer's one row
   fits at extra-large text too. */
@media (max-width: 640px) {
  [data-testid="stDialog"] section[role="dialog"]:has(.st-key-rb_fill_footer) > div { padding-left: .85rem;
    padding-right: .85rem; }
}
"""

# The footer's short labels on a phone or with extra-large text (compact): one row, about 120 px at 375 px.
SHORT_PUBLISH, SHORT_DRAFT, SHORT_DRAFT_ANYWAY, SHORT_CANCEL = "Publish", "Save draft", "Save draft anyway", "Cancel"


def compact() -> bool:
    """A phone, or extra-large text: the pop-up's footer is one row with short labels (Publish, Save draft, Cancel),
    so it keeps the booking on screen (it stacked three rows, about 235 px of a phone's 812)."""
    return ui.is_phone() or ui.text_scale() >= 1.5


def _rows(ctx: ui.Context, ev, need: dict, found: list[dict], key: str, picked: str) -> None:
    """The picks, a card each (ui.decision_row): Pick, or "✓ Picked" in navy on the one picked (never a greyed
    button: it isn't unavailable, it is chosen)."""
    title = str(ev["title"])
    for i, c in enumerate(found):
        acts = ui.decision_row(_row_html(c, c["value"] == picked), f"{key}-row{i}")
        with acts:
            if c["value"] == picked:
                st.markdown(f"<span class='rb-fill-tag'>{PICKED}</span>", unsafe_allow_html=True, width="content")
            else:
                ui.action_button("pick_up", "Pick", f"{key}-pick{i}", f"Pick {c['name']} for {title}",
                                 on_click=_pick, args=(key, c["value"]))


def _more_line(c: dict) -> str:
    bits = " · ".join(x for x in (c.get("role_words") or "", c.get("state") or "", c.get("hours_text") or "",
                                  c.get("group") or "") if x) or str(c.get("why") or "")
    return (f"<div class='rb-fill-more'>{_name_html(c)}"
            + (f"{ui.NBSP}· {html.escape(ui.keep_together(bits))}" if bits else "") + "</div>")


def _more(ctx: ui.Context, ev, more: list[dict], key: str, picked: str, kind: str = "staff") -> None:
    """More people (N): the rest of the one order, a line each (name, role and level, state, hours) with Pick. A room
    or vehicle: More rooms (N), each with why ("Archery used it 2 times in December", "12 seats · same kind")."""
    if not more:
        return
    title = str(ev["title"])
    noun = {"room": "rooms", "vehicle": "vehicles"}.get(kind, "people")
    with st.expander(f"More {noun} ({len(more)})", icon=":material/group:" if noun == "people" else
                     BUTTON_ICONS.get(kind, ":material/list:")):
        for i, c in enumerate(more):
            acts = ui.decision_row(_more_line(c), f"{key}-more{i}")
            with acts:
                if c["value"] == picked:
                    st.markdown(f"<span class='rb-fill-tag'>{PICKED}</span>", unsafe_allow_html=True,
                                width="content")
                else:
                    ui.action_button("pick_up", "Pick", f"{key}-mpick{i}", f"Pick {c['name']} for {title}",
                                     on_click=_pick, args=(key, c["value"]))


def _left(left: list[dict]) -> None:
    """Left out (N), and why: everyone else who could do it, a line each with its short state; no Pick."""
    if not left:
        return
    with st.expander(f"Left out ({len(left)}), and why", icon=":material/person_off:"):
        lines = []
        for c in left:
            bits = " · ".join(x for x in (c.get("role_words") or "", c.get("state") or "") if x)
            why = str(c.get("why") or "")
            long = f"<div class='rb-muted'>{html.escape(ui.keep_together(why))}</div>" \
                if why and why.casefold() != str(c.get("state") or "").casefold() else ""
            lines.append(f"<div class='rb-fill-more'>{_name_html(c)}"
                         + (f"{ui.NBSP}· {html.escape(ui.keep_together(bits))}" if bits else "") + f"{long}</div>")
        st.markdown("".join(lines), unsafe_allow_html=True)


def _breaks_html(c: dict, first: str) -> str:
    """'✔︎ Putting Arden B. on it breaks no rule.', or each rule it breaks: '⚠︎ Breaks: Double-booked (a conflict).'
    then what happens and what to do."""
    new = c.get("new")
    if new is None or new.empty:
        return f"<div class='rb-ok'>{OK} {html.escape(ui.keep_together(f'Putting {first} on it breaks no rule.'))}</div>"
    items = []
    for v in new.to_dict("records"):
        conflict = v["severity"] == "conflict"
        items.append(f"<div class='rb-attn{'' if conflict else ' rb-attn-check'}'><span class='rb-kind'>"
                     f"{WARN if conflict else INFO} Breaks: {html.escape(str(v['rule']))} "
                     f"({'a conflict' if conflict else 'a check'}).</span> "
                     f"{html.escape(ui.keep_together(str(v.get('message') or '')))}<span class='rb-fix'>"
                     f"{html.escape(ui.keep_together(str(v.get('recommendation') or '')))}</span></div>")
    return "".join(items)


def _picked_panel(ctx: ui.Context, ev, need: dict, c: dict, key: str) -> None:
    """Beside the picks (under them on a phone): the pick's day with this booking dotted in (a person; everyone
    working that day one tab over) and their week in one line, then what putting them on it breaks. On a phone only
    the week line: a day grid is too wide there."""
    evd = _d(ev)
    kind = fixes.FORM_KIND[need["kind"]]
    day = pd.Timestamp(evd["start"]).date()
    if kind == "staff":
        if ui.is_phone():
            line = assistant.week_line(ctx.snap.events, ctx.snap.staff, ctx.plans, c["value"], day, proposed=evd,
                                       today=_today(ctx))
            st.markdown(f"<div class='rb-note'>{icons.icon('time')}<span>{html.escape(ui.keep_together(line))}"
                        "</span></div>", unsafe_allow_html=True)
        else:
            theirs, team = st.tabs(["Their day", "Everyone that day"], key=f"{key}-tabs", on_change="rerun")
            with theirs:
                if theirs.open:
                    day_panel.person_panel(ctx, c["value"], day, proposed=evd, key=key)
            with team:
                if team.open:
                    day_panel.team_panel(ctx, day, highlight=c["value"], proposed=evd, key=key)
    first = people.short_name(c["name"]) if kind == "staff" else c["name"]
    st.markdown(_breaks_html(c, first), unsafe_allow_html=True)


def _cancel() -> None:
    """Cancel (a callback): the pop-up closes and nothing is saved."""
    assign._close_assign()


def _footer(ctx: ui.Context, ev, need: dict, c: dict, key: str) -> None:
    """The buttons, kept on screen at the pop-up's bottom (rb_fill_footer, sticky): Assign and publish, Save as a
    draft (assign.save_buttons), then Cancel. A pick that breaks a conflict saves only as a draft: "Save as a draft
    anyway", with the rule beside it in words."""
    evd = _d(ev)
    kind = fixes.FORM_KIND[need["kind"]]
    repl = need.get("replaces") or ""
    what = (c.get("full") or c["name"]) + (f" instead of {_name(ctx, kind, repl, short=False)}" if repl else "")
    title = ui.title_words(evd, ctx) or str(evd["title"])  # in words, as Your changes reads it back
    summary = f"{what} on {title} ({when_words(evd)})"
    args = (ctx, c["row"], summary, what, title, key)
    if compact():
        _compact_footer(ctx, c, key, args, summary)
        return
    with st.container(key="rb_fill_footer"):
        assign.show_done(f"{key}-said")  # a refusal, where the buttons are
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_fill_foot_{key}"):
            if c["conflict"]:
                st.button("Save as a draft anyway", key=f"{key}-add", type="secondary", icon=":material/edit_note:",
                          on_click=_save, args=(*args, False),
                          help="It breaks a conflict, so it waits as a draft: only people who plan see it until "
                               "it's fixed and published on Assignments → Drafts.")
                rules_broken = ", ".join(r for r, conflict in zip(c["new"]["rule"], c["new"]["severity"])
                                         if conflict == "conflict")
                st.markdown(f"<span class='rb-muted'>{WARN} Breaks {html.escape(ui.keep_together(rules_broken))}: "
                            "a conflict.</span>", unsafe_allow_html=True, width="content")
            else:
                assign.save_buttons(ctx, c["row"], summary, what, title, key, 0, on_save=_save)
            st.button("Cancel", key=f"{key}-cancel", type="tertiary", icon=":material/close:", on_click=_cancel,
                      help="Closes this and saves nothing.")


def _compact_footer(ctx: ui.Context, c: dict, key: str, args: tuple, summary: str) -> None:
    """The footer on a phone or with extra-large text (compact): the rule a conflict breaks said above it, then one
    row of short labels, their icons hidden (the room is for the words), the yes first: Publish, Save draft, Cancel
    (only "Save draft anyway" with a conflict). The same keys, callbacks and spoken names as the full footer (assign.save_buttons), so a
    screen reader still hears "Assign and publish: …"."""
    with st.container(key="rb_fill_footer"):
        assign.show_done(f"{key}-said")  # a refusal, where the buttons are
        if c["conflict"]:
            rules_broken = ", ".join(r for r, conflict in zip(c["new"]["rule"], c["new"]["severity"])
                                     if conflict == "conflict")
            st.markdown(f"<span class='rb-muted'>{WARN} Breaks {html.escape(ui.keep_together(rules_broken))}: "
                        "a conflict.</span>", unsafe_allow_html=True)
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_fill_footc_{key}"):
            if c["conflict"]:
                st.button(SHORT_DRAFT_ANYWAY, key=f"{key}-add", type="secondary",
                          on_click=_save, args=(*args, False),
                          help="It breaks a conflict, so it waits as a draft: only people who plan see it until "
                               "it's fixed and published on Assignments → Drafts.")
                ui.name_button(f"{key}-add", f"Save as a draft anyway: {summary}")
            elif ctx.can("publish"):
                ui.action_button("publish", SHORT_PUBLISH, f"{key}-publish", f"Assign and publish: {summary}",
                                 help="Puts it on everyone's Home and the Calendar now, and on the TV board within "
                                      f"{C.TV_REFRESH_SECONDS} seconds.", on_click=_save, args=(*args, True))
                st.button(SHORT_DRAFT, key=f"{key}-add", on_click=_save,
                          args=(*args, False),
                          help="Only people who plan see a draft until it's published on Assignments → Drafts.")
                ui.name_button(f"{key}-add", f"Save as a draft: {summary}")
            else:
                st.button(SHORT_DRAFT, key=f"{key}-add", type="primary", on_click=_save,
                          args=(*args, False),
                          help="Drafts show only to people who plan; publish them on Assignments → Drafts.")
                ui.name_button(f"{key}-add", f"Save as a draft: {summary}")
            st.button(SHORT_CANCEL, key=f"{key}-cancel", type="tertiary", on_click=_cancel,
                      help="Closes this and saves nothing.")


def _offer_count(ctx: ui.Context, ev, kind: str) -> int:
    """How many people an open shift could be offered to now (offers.who_could_take, kept with the picks)."""
    from .. import offers
    evd = _d(ev)
    stamp = ("offer", kind, *_stamp(ctx, evd, {"kind": kind}, "", ""))
    cache = st.session_state.setdefault(CACHE, {})
    if stamp not in cache:
        pool = offers.who_could_take(ctx.snap.events, ctx.snap.staff, evd, kind, ctx.plans,
                                     ski=skicover.inputs(ctx.snap))
        asked = set(offers.asked(ctx.plans, evd["event_id"], kind))
        cache[stamp] = len([s for s in pool["staff_id"] if s not in asked]) if not pool.empty else 0
    return cache[stamp]


def _offers(ctx: ui.Context, ev, here: str, key: str) -> None:
    """Offering instead of picking, quiet, under the picks and never after a fill: an instructor or staff gap to
    the people free then ("Nobody right? Offer it to the 12 people free then", the offer form in place,
    views/offer.offer_form); volunteer spots a count and their offer, never a volunteer picked or named here. A
    program manager's or Leadership's volunteer offer is an ask for the volunteer team's yes (store.needs_sign_off):
    one button asks them (offer._ask_form); the volunteer team offers it to the volunteers free then."""
    from .. import offers
    from . import offer
    eid = str(ev["event_id"])
    kinds = [k for k, _ in offers.offerable(ev) if rstore.can_offer(ctx.view.role, k)] if not offers.is_draft(ev) \
        else []
    if kinds and kinds[0] in ("instructor", "staff"):
        n = _offer_count(ctx, ev, kinds[0])
        if n:
            count = next((int(c) for k, c in offers.offerable(ev) if k == kinds[0]), 1)
            with st.expander(f"Nobody right? Offer it to {ui.plural(n, 'person', 'people')} free then",
                             icon=":material/campaign:"):
                offer.offer_form(ctx, ev, kinds[0], count, key=f"{key}-offer")
    n = volunteers_needed(ev)
    if not n:
        return
    st.markdown(f"<div class='rb-note'>{icons.icon('volunteer')}<span>{html.escape(ui.plural(n, 'volunteer spot'))} "
                "open. The volunteer team fills them in HandsOn Connect, or offers the urgent ones to volunteers free "
                "then, who pick them up on Home.</span></div>", unsafe_allow_html=True)
    if "volunteers" not in kinds:
        return
    if rstore.needs_sign_off(ctx.view.role, "volunteers"):
        offer.offer_form(ctx, ev, "volunteers", n, key=f"{key}-offer-vol")  # one button: ask the volunteer team
    else:
        with st.expander("Offer it to the volunteers free then", icon=":material/campaign:"):
            offer.offer_form(ctx, ev, "volunteers", n, key=f"{key}-offer-vol")


def open_fill(event_id: str, kind: str = "staff", replaces: str = "", why: str = "", *, page: str = "",
              pick: str = "", hit: str = "", back: str = "") -> None:
    """Open Fill this booking (assign._open_assign) and say where it came from: `back` "todo" when To do opened it
    (its done line then offers "Back to To do"), "" everywhere else (Home's Fix first included). A callback."""
    assign._open_assign(event_id, kind, replaces, why, page=page, pick=pick, hit=hit)
    a = st.session_state.get(assign.ASSIGN)
    if a is not None:
        a["back"] = back or ""


def _scroll_done(event_id: str, box: str) -> None:
    """Bring a done line just drawn into view once (the picks above it fold away, so it could be left off screen)."""
    if st.session_state.get(DONE_SCROLL) != str(event_id) or _scroll_component is None:
        return
    st.session_state.pop(DONE_SCROLL, None)
    try:
        _scroll_component(key=f"rb_fill_scroll_{box}", data={"key": box})
    except Exception:  # noqa: BLE001 - no browser (tests)
        return


def draw(ctx: ui.Context, asked: dict) -> None:
    """The pop-up's contents (dialog draws them in st.dialog; tests call this too): the top line, the done line
    after a save, the picks with the picked one's day beside them, More people and Left out, How we pick, the
    offer, Also needs, Someone or something else, then the footer."""
    eid = str(asked["event_id"])
    ev = ctx.event(eid)
    if ev is None:
        st.info("This booking isn't on the schedule any more.")
        return
    key = form_key(eid)
    here = str(asked.get("page") or "")
    back = str(asked.get("back") or "")
    st.html(f"<style>{CSS}</style>")
    if places_only(ctx):
        _draw_moves(ctx, ev, asked, key, here)
        return
    if not ctx.can("assignments"):
        st.markdown(top_html(ctx, ev, None), unsafe_allow_html=True)
        st.info(f"Viewing as {ctx.view.role}: you can see plans but not change them. Program managers and "
                "Leadership assign here.")
        return
    need, found = _the_need(ctx, ev, asked)
    done = filled(eid)
    if done is not None:
        # A save never turns the pop-up to a check its own pick raised ("ⓘ Check: … isn't working then"): only what
        # the booking still needs stays, under "Also needs".
        found = [n for n in found if not n.get("check")]
        if need is not None and (need.get("check") or fixes.FORM_KIND[need["kind"]] != done["kind"]
                                 or not done["published"]):
            need = None  # what it was opened for is filled (or drafted): the done line, the rest under "Also needs"
    st.markdown(top_html(ctx, ev, need), unsafe_allow_html=True)
    box = f"rb_fill_dlg_done_{ui.wkey(eid)}"
    with st.container(key=box):
        if done is not None:
            done_block(ctx, ev, done, here, key, back=back, whole=need is None)
        assign.show_done(f"{key}-undone")
    if done is not None:
        _scroll_done(eid, box)
    drafted = done["kind"] if done is not None and not done["published"] else ""
    others = [n for n in found if n is not need and fixes.FORM_KIND[n["kind"]] != drafted]
    kind = fixes.FORM_KIND[need["kind"]] if need is not None else (asked.get("kind") or "staff")
    repl = need.get("replaces", "") if need is not None else (asked.get("replaces") or "")
    chosen_row = None
    if need is not None:
        pick, hit = str(asked.get("pick") or ""), str(asked.get("hit") or "")
        with st.spinner(WAIT_WORDS):  # drawn only past half a second: a quick answer never flashes it
            found_picks = picks(ctx, ev, need, pick, hit)
            more, left = rest(ctx, ev, need, pick, hit)
        chosen = st.session_state.get(f"{key}-pick") or pick or next(
            (c["value"] for c in found_picks if c.get("best")), "")
        chosen_row = next((c for c in found_picks if c["value"] == chosen), None)
        if chosen_row is None and chosen:  # picked under More people: judged now, on its own
            extra = next((c for c in more if c["value"] == chosen), None)
            if extra is not None:
                chosen_row = {**_judge(ctx, _d(ev), need, [extra])[0], "best": False}
        if not found_picks:
            st.markdown(f"<div class='rb-attn'>{html.escape(_nobody_words(kind))}</div>", unsafe_allow_html=True)
        elif ui.is_phone():
            _rows(ctx, ev, need, found_picks, key, chosen)
            if chosen_row is not None:
                _picked_panel(ctx, ev, need, chosen_row, key)
        else:
            col_l, col_r = st.columns([3, 2], gap="medium")
            with col_l:
                _rows(ctx, ev, need, found_picks, key, chosen)
            with col_r:
                if chosen_row is not None:
                    _picked_panel(ctx, ev, need, chosen_row, key)
        _more(ctx, ev, more, key, chosen, kind)
        _left(left)
        if kind == "staff":
            with st.expander("How we pick", icon=":material/help:"):
                st.markdown(f"<span class='rb-muted'>{html.escape(ORDER_WORDS)}</span>", unsafe_allow_html=True)
    if others:
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_fill_also_{key}"):
            st.markdown("<span class='rb-muted'>Also needs:</span>", unsafe_allow_html=True)
            for i, n in enumerate(others):
                st.button(button_words(ctx, n), key=f"{key}-also{i}", type="tertiary", icon=BUTTON_ICONS[n["kind"]],
                          on_click=_switch, args=(eid, fixes.FORM_KIND[n["kind"]], n["replaces"], n["why"]))
    if done is None:
        _offers(ctx, ev, here, key)
    # Anyone or anything else: the whole Assign form, its keys as they always were (dlg-<event id>). After a save
    # that filled what it was opened for, only the done line and its links: nothing more to pick.
    if need is None and done is None:
        assign.assign_form(ctx, eid, kind, key=f"dlg-{eid}", replaces=repl, heading=False, on_save=_save)
    elif need is not None:
        with st.expander("Someone or something else", icon=":material/person_add:"):
            assign.assign_form(ctx, eid, kind, key=f"dlg-{eid}", replaces=repl, heading=False, on_save=_save)
    if chosen_row is not None:
        _footer(ctx, ev, need, chosen_row, key)


# ---------------------------------------------------------------------------
# Lodge & operations: another room or vehicle, moved at once (owner question 7's default)
# ---------------------------------------------------------------------------
MOVED = "moved"  # a move's mark in assign.FILLED (what the pop-up did, said there until it closes)


def move_label(name: str) -> str:
    """'Move it to Van 03': the one button on each pick."""
    return f"Move it to {name}"


def where_booked(ev) -> str:
    """Where a booking was made, for the line under a move: 'its Outlook calendar', 'in Salesforce', 'the ski sheet'.
    Roundup changes only its own copy."""
    src = str(_d(ev).get("source") or "")
    return {"outlook": "its Outlook calendar", "ski_schedule": "the ski sheet", "equestrian_schedule":
            "the session sheet", "school": "the school district's schedule"}.get(src, "in Salesforce")


def moved_words(done: dict) -> str:
    """'✓ Moved to Van 03'."""
    return f"✓ Moved to {done['to']}"


def _moved(event_id) -> dict | None:
    """What a move in the pop-up did for this booking, while it is open (kept in assign.FILLED, which opening and
    closing the pop-up clear)."""
    done = (st.session_state.get(assign.FILLED) or {}).get(str(event_id))
    return done if done and done.get(MOVED) else None


def _move(ctx: ui.Context, event_id: str, kind: str, value: str, replaces: str, key: str) -> None:
    """'Move it to Van 03' (a callback): Store.move_place, published at once for Lodge & operations, in the audit
    log; then the pop-up says so with See it and Undo. A refusal is said where the buttons are."""
    ev = ctx.event(event_id)
    if ev is None:
        return
    evd = _d(ev)
    to, frm = _name(ctx, kind, value), _name(ctx, kind, replaces)
    summary = f"{evd['title']}, {_when_short(evd)}" + (f" from {frm}" if frm else "") + f" to {to}"
    try:
        row_id = ctx.store.move_place(ctx.view.role, str(event_id), kind, value, replaces, summary=summary)
    except rstore.NotAllowed as e:
        assign.note(str(e), f"{key}-said", ok=False)
        return
    st.session_state.get(assign.NOTES, {}).pop(f"{key}-undone", None)
    st.session_state.setdefault(assign.FILLED, {})[str(event_id)] = {
        MOVED: True, "kind": kind, "value": str(value), "replaces": str(replaces or ""), "to": to, "from": frm,
        "row_id": row_id, "saved": rstore.saved_row(ctx.store.get("assignments", int(row_id))),
        "title": str(evd["title"])}
    st.session_state[DONE_SCROLL] = str(event_id)


def _see_it(event_id: str, page: str) -> None:
    """See it (a callback): the pop-up closes and Details opens on the booking, on the page it was over."""
    assign._close_assign()
    ui.open_details([str(event_id)], page or PAGE)


def _undo_move(ctx: ui.Context, event_id: str, key: str) -> None:
    """Undo a move (a callback): only the row as the move saved it (store.saved_row); one changed or taken back since
    is left alone, and it says there's nothing to undo."""
    done = _moved(event_id)
    if not done:
        return
    try:
        gone = ctx.store.remove("assignments", int(done["row_id"]), ctx.view.role,
                                f"Undone: moved {done['title']} to {done['to']}", expect=done["saved"])
    except rstore.NotAllowed as e:
        assign.note(str(e), f"{key}-undone", ok=False)
        return
    (st.session_state.get(assign.FILLED) or {}).pop(str(event_id), None)
    if not gone:
        assign.note(assign.NOTHING_TO_UNDO, f"{key}-undone", ok=False)
        return
    back = f" It's in {done['from']} again." if done.get("from") else ""
    assign.note(f"Undone: {assign.full_stop(done['title'])}{back}" if back else
                f"Undone: the move of {assign.full_stop(done['title'])}", f"{key}-undone")


def _moved_block(ctx: ui.Context, ev, done: dict, here: str, key: str) -> None:
    """What a move did, in one line that wraps between its parts: '✓ Moved to Van 03', See it (Details) and Undo while
    the row is as the move saved it; under it one quiet line: change it where it was booked too."""
    eid = str(_d(ev)["event_id"])
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_fill_moved_{key}"):
        st.markdown(f"<div class='rb-ok rb-done rb-fill-done'>{html.escape(ui.keep_together(moved_words(done)))}"
                    "</div>", unsafe_allow_html=True, width="content")
        st.button("See it", key=f"{key}-seeit", type="tertiary", icon=":material/open_in_new:", on_click=_see_it,
                  args=(eid, here), help=f"Details of {done['title']}")
        if assign.still_saved(ctx.store, done["row_id"], done.get("saved")):
            ui.action_button("undo", "Undo", f"{key}-undo-move", f"Undo: moved {done['title']} to {done['to']}",
                             on_click=_undo_move, args=(ctx, eid, key))
    st.markdown(f"<div class='rb-muted rb-fill-where'>{html.escape(f'Change it where it was booked too ({where_booked(ev)}).')}"
                "</div>", unsafe_allow_html=True)


def _move_rows(ctx: ui.Context, ev, need: dict, found: list[dict], key: str, brief: bool = False) -> None:
    """The picks, a card each (ui.decision_row), each with one button: 'Move it to Van 03' (the yes look). `brief`:
    More rooms' lines, name and why only (never judged, so no Settles and Breaks)."""
    kind = fixes.FORM_KIND[need["kind"]]
    eid = str(_d(ev)["event_id"])
    title = str(ev["title"])
    for i, c in enumerate(found):
        acts = ui.decision_row(_more_line(c) if brief else _row_html(c, False), f"{key}-mv{i}")
        with acts:
            ui.action_button("publish", move_label(c["name"]), f"{key}-move{i}", f"{move_label(c['name'])}: {title}",
                             on_click=_move, args=(ctx, eid, kind, c["value"], need.get("replaces") or "", key))


def _draw_moves(ctx: ui.Context, ev, asked: dict, key: str, here: str) -> None:
    """Fill this booking for Lodge & operations (places_only): only another room or vehicle, in places' order, each
    with 'Move it to …', saved at once (Store.move_place); then '✓ Moved to Van 03 · See it · Undo' and where to change
    it too. Never people, drafts or offers."""
    eid = str(_d(ev)["event_id"])
    done = _moved(eid)
    need, _ = _the_need(ctx, ev, asked)
    if need is not None and need["kind"] not in rstore.PLACE_KINDS:
        need = None
    st.markdown(top_html(ctx, ev, need if done is None else None), unsafe_allow_html=True)
    box = f"rb_fill_dlg_done_{ui.wkey(eid)}"
    with st.container(key=box):
        if done is not None:
            _moved_block(ctx, ev, done, here, key)
        assign.show_done(f"{key}-undone")
    if done is not None:
        _scroll_done(eid, box)
        return
    if need is None:
        st.markdown("<div class='rb-muted'>Its room and vehicle are fine: nothing here to move.</div>",
                    unsafe_allow_html=True)
        return
    kind = fixes.FORM_KIND[need["kind"]]
    found = picks(ctx, ev, need, "", str(asked.get("hit") or ""))
    more, left = rest(ctx, ev, need, "", str(asked.get("hit") or ""))
    assign.show_done(f"{key}-said")  # a refusal, where the buttons are
    if not found:
        st.markdown(f"<div class='rb-attn'>{html.escape(f'No other {kind} is free then.')}</div>",
                    unsafe_allow_html=True)
    else:
        _move_rows(ctx, ev, need, found, key)
    if more:
        with st.expander(f"More {kind}s ({len(more)})", icon=BUTTON_ICONS[kind]):
            _move_rows(ctx, ev, need, more, f"{key}-more", brief=True)
    _left(left)
    st.button("Cancel", key=f"{key}-cancel", type="tertiary", icon=":material/close:", on_click=_cancel,
              help="Closes this and moves nothing.")


def _nobody_words(kind: str) -> str:
    if kind == "staff":
        return ("No one who can do it is free for all of it without breaking a staff rule. “Someone or something "
                "else” lists everyone, each with why.")
    return f"No other {kind} is free then. “Someone or something else” lists the rest."


TITLE = "Fill this booking"  # the pop-up's title: a person, a room, a vehicle or a horse, whichever it needs
MOVE_TITLE = "Another room or vehicle"  # Lodge & operations' (places_only): it moves rooms and vehicles only


def _dialog_body(ctx: ui.Context, asked: dict) -> None:
    ctx = ui.fresh(ctx)  # after a save here, the pop-up shows the schedule with it in
    if not st.session_state.get(assign.ASSIGN):
        st.rerun()  # a link here closed it (_go): show the page
    draw(ctx, asked)


@st.dialog(TITLE, width="large", on_dismiss=assign._close_assign)
def _assign_dialog(ctx: ui.Context, asked: dict) -> None:
    _dialog_body(ctx, asked)


@st.dialog(MOVE_TITLE, width="large", on_dismiss=assign._close_assign)
def _move_dialog(ctx: ui.Context, asked: dict) -> None:
    _dialog_body(ctx, asked)


def dialog(ctx: ui.Context, asked: dict) -> None:
    """The pop-up (ui.show_details opens it): Fill this booking (TITLE) for a role that assigns, "Another room or
    vehicle" (MOVE_TITLE) for Lodge & operations (places_only), which moves rooms and vehicles only."""
    (_move_dialog if places_only(ctx) else _assign_dialog)(ctx, asked)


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
                                                "checks.", ctx), unsafe_allow_html=True)
        conflicts = int((found["severity"] == "conflict").sum()) if not found.empty else 0
        what = name + (f" instead of {_name(ctx, 'staff', replaces, short=False)}" if replaces else "")
        title = ui.title_words(evd, ctx) or str(evd["title"])
        summary = f"{what} on {title} ({assign.when(evd)})"
        assign.show_done(f"{key}-said")
        assign.save_buttons(ctx, asg, summary, what, title, key, conflicts, on_save=_save)
    _scroll_once(list_key, staff_id, box)


def filled_block(ctx: ui.Context, ev, here: str, heading: bool = True, links: bool = True) -> bool:
    """What a save under a name did (Who could cover, Someone called out): one done line with its links and Undo
    (done_block), "✓ Filled" when it was published and `heading` (nothing of the need is left), else "✓ Assigned";
    never "N people are free then" and never "Back to To do" (To do didn't open it). Brought into view once after
    the save, since the list above it folds away. True when drawn."""
    eid = _d(ev)["event_id"]
    done = filled(eid)
    if done is None:
        assign.show_done(f"{form_key(eid)}-undone")  # Undo's own line, where the done line was
        return False
    st.html(f"<style>{CSS}</style>")
    box = f"rb_fill_done_{ui.wkey(eid)}"
    with st.container(key=box):
        done_block(ctx, ev, done, here, form_key(eid), links=links, whole=heading)
    _scroll_done(eid, box)
    return True
