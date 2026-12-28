"""Change this booking: change a booking's time, people, room, vehicle, horse or volunteers needed, in place, the way
Outlook's event form does, with everyone's day beside it.

Two doors, the same rules and the same save:

- In Details, for a role that assigns (program managers and Leadership), each field's row is itself the click
  target (the whole row, with a quiet pencil): When, Where, Teaching (or On it, Attending), Volunteering, Vehicles
  and Horses (or Equipment). A click opens that row's control right there, with what the change fixes and what it
  would break, then Publish, Save as a draft and Cancel (detail_rows). Participating is never a control: riders and
  participants come from Salesforce, as initials only, and the row says so when hovered.
- "Change this booking" (Details' actions, the Calendar's drag, Assignments → Duties' Change) opens one pop-up with
  every field at once on the left and the scheduling assistant on the right (dialog): the people on the booking,
  anyone being added, and its room, vehicle or horse, each with their day on one time grid, the proposed time a band
  across all of them and an "Everyone" row that says whether all are free then, each person's lane saying what else
  they'd be on then. A click on the grid's top row moves the time there. "Suggested times" lists only times still
  to come that clear what it was opened to fix (`why`, said on its top line), keep everyone inside their usual hours
  and the booking in its program's time blocks, each with its reason (look_for_times); with none that day it says
  which day to try. Moving From moves To with it. The footer (the done line, Publish, Save as a draft, Cancel)
  stays on screen at the pop-up's bottom. On a phone: the fields, the suggestions, then who is on what then.

What can change, and how (fields_for): a time is a move (planning.MOVE, the old time kept in `replaces`); a person,
room, vehicle, horse or equipment is added, swapped (`replaces`) or taken off ("<kind>_off", planning.OFF); the
volunteers a booking asks for is a count ("volunteers_needed"). A Roundup duty changes its own row (title, kind, day,
times, place) through store.update('duties'), and its person as the Assign form changes it (assign._duty_change).
What another system owns shows as text: a Salesforce offering's or a lodge stay's time, its title, program,
organization, sign-ups and notes; an offering's staff, horse or capacity says to ask Salesforce for a change
(exports/change_requests.request_kind), which a program manager sends. Never on time off, a closure, a banner, an
estimate, or a booking cancelled or over (can_change).

Everything saves only in Roundup's own store, as one change (Store.change_booking: one transaction, every row in the
audit log, the rights "assignments" and "publish"): Publish puts it in place now (Leadership's yes is final,
store.AT_ONCE); one that would break a conflict saves only as a draft, as the Assign form's buttons do. The line
that says what was saved links to where it shows (ui.where_it_shows), says to change it in Outlook (or the sheet)
too, and has Undo. Nothing is saved on a Calendar drop: the pop-up opens with the new time filled in. Volunteers are
never listed by name, and no reason for time off or for not making a shift is asked or shown.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import assistant, catalog, fixes, icons, people, planning, readiness, rules, skicover, ui
from .. import config as C
from .. import store as rstore
from ..exports import change_requests
from . import assign, day_panel

EDIT = "_rb_edit"          # the Change this booking pop-up that is open: {"event_id", "page", "field", "start", "end"}
ROW = "_rb_edit_row"       # {Details key: the field whose row is open in place}
UNDO = "_rb_edit_undo"     # {where: (assignment ids, title, words)}: what a save's Undo takes back
CACHE = "_rb_edit_judged"  # what a change fixes and breaks, kept until the change or the store changes
NO_CHANGE_TYPES = ("time off", "banner", "closure")
NO_CHANGE_STATUS = ("cancelled", "estimate")
FIELDS = ("when", "where", "staff", "volunteers", "vehicles", "equipment")
COLUMN = {"where": "rooms", "staff": "staff", "vehicles": "vehicles", "equipment": "equipment"}
FIELD_WORDS = {"when": "When", "where": "Where", "staff": "Who is on it", "volunteers": "Volunteers needed",
               "vehicles": "Vehicles", "equipment": "Equipment"}
TEXT, REQUEST, EDITS = "text", "request", "edit"  # how a field can change (fields_for)
PART_HOVER = ("Riders and participants come from Salesforce, as initials only, so this can't be changed in Roundup. "
              "Change it in Salesforce.")
TIME_STEP = timedelta(minutes=15)
SUGGESTED = 3
JUDGE_WAIT = "Checking what this change settles and breaks…"  # a wait over half a second names itself (st.spinner)
CSS = """
[class*="st-key-rb_edrow_"] button { width:100%; justify-content:space-between; text-align:left; min-height:2.5rem;
  padding:.3rem .45rem; margin:0; border-radius:6px; border:1px solid transparent; }
[class*="st-key-rb_edrow_"] button:hover, [class*="st-key-rb_edrow_"] button:focus-visible {
  background:var(--rb-surface); border-color:var(--rb-border); }
[class*="st-key-rb_edrow_"] button > div, [class*="st-key-rb_edrow_"] button > div > span { display:flex;
  width:100%; min-width:0; justify-content:space-between; align-items:flex-start; gap:.5rem; }
[class*="st-key-rb_edrow_"] button [data-testid="stMarkdownContainer"] { flex:1 1 auto; min-width:0; }
[class*="st-key-rb_edrows_"] { gap:.15rem; }
/* Every fact one row style (cp3a #37): a row of words is spaced and lined up as a row with a pencil (its padding,
   its border's room, its height, its label's drop), so Participating or Program never sit cramped under When. */
[class*="st-key-rb_edrows_"] .rb-kv { margin:0; padding:0 calc(.45rem + 1px); row-gap:.15rem; }
[class*="st-key-rb_edrows_"] .rb-kv dt, [class*="st-key-rb_edrows_"] .rb-kv dd { padding:calc(.3rem + 1px) 0;
  min-height:2.5rem; box-sizing:border-box; line-height:1.5; }
[class*="st-key-rb_edrows_"] .rb-kv dt { padding-top:calc(.45rem + 1px); }
/* A line under the row before, with no label (Salesforce's time under When): right under that row's words. */
[class*="st-key-rb_edrows_"] .rb-kv.rb-ed-under { margin-top:-.35rem; }
[class*="st-key-rb_edrows_"] .rb-kv.rb-ed-under dt, [class*="st-key-rb_edrows_"] .rb-kv.rb-ed-under dd {
  min-height:0; padding-top:0; }
[class*="st-key-rb_edrow_"] button [data-testid="stMarkdownContainer"] p { display:grid; margin:0; text-align:left;
  grid-template-columns:8rem minmax(0, 1fr); gap:0 1rem; white-space:normal; color:var(--rb-ink); line-height:1.5; }
[class*="st-key-rb_edrow_"] button [data-testid="stMarkdownContainer"] p strong { color:var(--rb-muted);
  font-weight:700; font-size:.78rem; text-transform:uppercase; letter-spacing:.05em; padding-top:.15rem; }
[class*="st-key-rb_edrow_"] button [data-testid="stIconMaterial"] { color:var(--rb-muted); }
[class*="st-key-rb_edrows_"] { container:rb-edrows / inline-size; }
@container rb-edrows (max-width: 22rem) {
  [class*="st-key-rb_edrow_"] button [data-testid="stMarkdownContainer"] p { grid-template-columns:minmax(0, 1fr); }
  [class*="st-key-rb_edrows_"] .rb-kv dt, [class*="st-key-rb_edrows_"] .rb-kv dd { min-height:0; }
  [class*="st-key-rb_edrows_"] .rb-kv dt { padding-bottom:0; }
  [class*="st-key-rb_edrows_"] .rb-kv dd { padding-top:0; } }
[class*="st-key-rb_edopen_"] { border-left:4px solid var(--rb-heading); padding:.35rem 0 .45rem .7rem;
  margin:.15rem 0 .4rem 0; }
.rb-ed-head { color:var(--rb-muted); font-weight:700; font-size:.78rem; text-transform:uppercase; letter-spacing:.05em;
  margin:0 0 .2rem 0; }
.rb-ed-text { margin:.1rem 0 .5rem 0; color:var(--rb-ink); }
.rb-ed-text .rb-ed-why { display:block; color:var(--rb-muted); font-size:.85rem; }
.rb-ed-line { margin:.15rem 0; color:var(--rb-ink); }
.rb-ed-ro dt { cursor:help; }
[class*="st-key-rb_hold_ed_"] .rb-dp-bar, [class*="st-key-rb_hold_ed_"] .rb-who { cursor:default; }
[class*="st-key-rb_hold_ed_"] .rb-dp-box { --rb-dp-lab:minmax(min-content, clamp(5.5rem, 30cqi, 13rem)); }
.rb-dp-grid .rb-ed-slot { grid-row:2; background:transparent; border:0; padding:0; margin:0; min-height:1.6rem;
  cursor:pointer; position:relative; z-index:2; }
.rb-dp-grid .rb-ed-slot:hover, .rb-dp-grid .rb-ed-slot:focus-visible { background:var(--rb-surface);
  outline:1px dashed var(--rb-heading); }
.rb-ed-top { margin:0 0 .5rem 0; color:var(--rb-ink); font-weight:600; line-height:1.4; }
.rb-ed-reason { margin:-.35rem 0 .8rem 0; color:var(--rb-muted); font-size:.85rem; line-height:1.4; }
[class*="st-key-rb_edsugg_"] { gap:.45rem; }
.rb-ed-busy { list-style:none; margin:.1rem 0 .5rem 0; padding:0; }
.rb-ed-busy li { display:flex; flex-wrap:wrap; align-items:center; gap:.2rem .5rem; margin:0 0 .35rem 0; }
.rb-ed-who { font-weight:600; color:var(--rb-ink); }
[data-testid="stDialog"] div:has(.st-key-rb_edit_footer) { overflow: visible !important; }
[data-testid="stDialog"] div:has(> [role="dialog"]):has(.st-key-rb_edit_footer) { overflow: clip !important; }
[data-testid="stDialog"] section[role="dialog"]:has(.st-key-rb_edit_footer):focus { outline: none; }
[data-testid="stDialog"] [data-testid="stLayoutWrapper"]:has(> .st-key-rb_edit_footer) { position: sticky;
  bottom: -2rem; z-index: 10; }
[data-testid="stDialog"] .st-key-rb_edit_footer { background: var(--rb-card, #fff);
  border-top: 1px solid var(--rb-border); padding: .45rem 0 2.3rem 0; margin: .3rem 0 -2rem 0; }
"""


# ---------------------------------------------------------------------------
# What may change on a booking, and how (pure enough to test without a browser)
# ---------------------------------------------------------------------------
def _d(ev) -> dict:
    return ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)


def _now(ctx: ui.Context) -> pd.Timestamp:
    from ..todo import now_for
    return pd.Timestamp(now_for(ctx.snap.mode, ui.today(ctx)))


def is_duty(ev) -> bool:
    return str(_d(ev).get("source") or "") == planning.SOURCE and str(_d(ev).get("event_id", "")).startswith("duty-")


def changeable(ev, now=None) -> bool:
    """Can this booking be changed at all? Never time off, a closure, a banner, an estimate, a cancelled booking or
    one that is over (`now`)."""
    e = _d(ev)
    if str(e.get("event_type") or "") in NO_CHANGE_TYPES or str(e.get("status") or "") in NO_CHANGE_STATUS:
        return False
    return now is None or pd.Timestamp(e["end"]) > pd.Timestamp(now)


def can_change(ctx: ui.Context, ev) -> bool:
    """A role that assigns (program managers and Leadership), with Roundup's store, on a booking that can change."""
    return (ctx.store is not None and ctx.can("assignments") and ui.plans_here(ctx)
            and changeable(ev, _now(ctx)))


def equipment_kind(ev) -> str:
    """"horse" on the Equestrian session sheet, else "equipment"."""
    return "horse" if str(_d(ev).get("source") or "") == "equestrian_schedule" else "equipment"


def kind_of(ev, field: str) -> str:
    """The assignment kind a field's list holds ("staff", "room", "vehicle", "horse" or "equipment")."""
    return {"where": "room", "staff": "staff", "vehicles": "vehicle"}.get(field) or equipment_kind(ev)


def fields_for(ev) -> dict[str, str]:
    """field -> how it can change on this booking: "edit" (in Roundup), "request" (ask Salesforce for a change,
    change_requests.request_kind) or "text" (shown, owned by another system). Pure."""
    e = _d(ev)
    src = str(e.get("source") or "")
    salesforce = src in ("portal", "group_estimates")
    out = {}
    out["when"] = TEXT if salesforce or src == "lodge" or bool(e.get("all_day")) else EDITS
    out["where"] = TEXT if salesforce else EDITS
    out["staff"] = (REQUEST if change_requests.request_kind(e, "staff") else TEXT) if salesforce else EDITS
    out["volunteers"] = (TEXT if salesforce or src == "lodge" or is_duty(e)
                         else EDITS)
    out["vehicles"] = TEXT if salesforce else EDITS
    out["equipment"] = (REQUEST if change_requests.request_kind(e, "equipment") else TEXT) if salesforce else EDITS
    if is_duty(e):  # a Roundup duty: its own row
        out.update(when=EDITS, where=EDITS, staff=EDITS, vehicles=TEXT, equipment=TEXT)
    return out


def field_of(ev, label: str) -> str:
    """The field a Details row is ("When" -> "when"; the people row is Teaching, On it or Attending)."""
    e = _d(ev)
    if label == "When":
        return "when"
    if label == "Where":
        return "where"
    if label == people.teach_word(e.get("event_type")):
        return "staff"
    if label == people.WORDS["vol"]:
        return "volunteers"
    if label == "Vehicles":
        return "vehicles"
    if label in ("Horses", "Equipment"):
        return "equipment"
    return ""


def volunteers_needed(ev) -> int:
    """How many volunteers its "Interns/Volunteer:" note line asks for (0 when none)."""
    from ..needs import _volunteers_needed
    notes = _d(ev).get("notes")
    return _volunteers_needed("" if planning.blank(notes) else str(notes))


def _not_volunteers(ctx: ui.Context, ids) -> list[str]:
    return [str(s) for s in ids if str(s) not in ctx.volunteer_ids]


def current(ctx: ui.Context, ev, field: str):
    """What a field holds now: (start, end) for When, the list for a person, room, vehicle, horse or equipment
    (people without volunteers), the count for Volunteers needed."""
    e = _d(ev)
    if field == "when":
        return pd.Timestamp(e["start"]), pd.Timestamp(e["end"])
    if field == "volunteers":
        return volunteers_needed(e)
    items = [str(x) for x in (e.get(COLUMN[field]) or [])]
    return _not_volunteers(ctx, items) if field == "staff" else items


def list_rows(event_id: str, kind: str, old: list[str], new: list[str]) -> list[dict]:
    """The assignments that turn the list `old` into `new`: each one taken off and one put on in its place is a
    swap (`replaces`), one more put on an add, one more taken off a "<kind>_off". Pure."""
    gone = [x for x in old if x not in new]
    came = [x for x in new if x not in old]
    rows = [{"event_id": event_id, "kind": kind, "value": a, "replaces": b} for b, a in zip(gone, came)]
    rows += [{"event_id": event_id, "kind": kind, "value": a, "replaces": ""} for a in came[len(gone):]]
    rows += [{"event_id": event_id, "kind": planning.off_kind(kind), "value": b, "replaces": ""}
             for b in gone[len(came):]]
    return rows


def rows_for(ctx: ui.Context, ev, values: dict) -> list[dict]:
    """The assignments a set of field values (field -> new value) saves, for a booking that isn't a Roundup duty:
    a move, swaps, adds, take-offs and a volunteer count. Unchanged fields add nothing."""
    e = _d(ev)
    eid = str(e["event_id"])
    out: list[dict] = []
    for field in FIELDS:
        if field not in values:
            continue
        new, old = values[field], current(ctx, e, field)
        if field == "when":
            if new is None:
                continue
            start, end = pd.Timestamp(new[0]), pd.Timestamp(new[1])
            if (start, end) != (old[0], old[1]) and end > start:
                out.append({"event_id": eid, "kind": planning.MOVE, "value": planning.span_text(start, end),
                            "replaces": planning.span_text(*old)})
        elif field == "volunteers":
            if new is not None and int(new) != int(old):
                out.append({"event_id": eid, "kind": planning.VOLUNTEERS_NEEDED, "value": str(int(new)),
                            "replaces": str(int(old))})
        else:
            out += list_rows(eid, kind_of(e, field), [str(x) for x in old], [str(x) for x in new])
    return out


def duty_values(ctx: ui.Context, ev, values: dict) -> dict:
    """The duties row's columns a set of field values changes (a Roundup duty), without the person."""
    e = _d(ev)
    out = {}
    if values.get("when") is not None:
        start, end = pd.Timestamp(values["when"][0]), pd.Timestamp(values["when"][1])
        if (start, end) != (pd.Timestamp(e["start"]), pd.Timestamp(e["end"])) and end > start:
            out.update(day=start.date().isoformat(), start_time=f"{start:%H:%M}", end_time=f"{end:%H:%M}")
    if "title" in values and str(values["title"] or "").strip() and str(values["title"]).strip() != str(e["title"]):
        out["title"] = str(values["title"]).strip()
    if "duty_kind" in values and values["duty_kind"]:
        out["kind"] = values["duty_kind"]
    if "place" in values and str(values["place"] or "").strip() != str(e.get("location") or ""):
        out["location"] = str(values["place"] or "").strip()
    return out


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def _when(start, end) -> str:
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    return f"{start:%a %b} {start.day}, {rules.fmt_range(start, end)}"


def _name(ctx: ui.Context, kind: str, value: str) -> str:
    base = planning.taken_off(kind) or kind
    if base == "staff":
        return ui.name_or_someone(ctx, value)
    return ctx.resource_name(value)


def row_words(ctx: ui.Context, row: dict) -> str:
    """One change in words: "Moved to Wed Dec 30, 2:15 PM–3:00 PM", "Emery P. in place of Wren G.", "Van 12
    added", "Pat E. taken off", "3 volunteers needed (was 4)". A volunteer is never named (they're never listed)."""
    kind, value, old = str(row["kind"]), str(row["value"]), str(row.get("replaces") or "")
    if kind == planning.MOVE:
        span = planning.span_of(value)
        return f"Moved to {_when(*span)}" if span else "Moved"
    if kind == planning.VOLUNTEERS_NEEDED:
        n = int(value)
        words = f"{ui.plural(n, 'volunteer')} needed" if n else "No volunteers needed"
        return words + (f" (was {old})" if old else "")
    if planning.taken_off(kind):
        return f"{_name(ctx, kind, value)} taken off"
    new = _name(ctx, kind, value)
    return f"{new} in place of {_name(ctx, kind, old)}" if old else f"{new} added"


def short_words(ctx: ui.Context, row: dict) -> str:
    """row_words, a move said short for the pop-up's footer: "Moved to Thu 12:45 PM"."""
    if str(row["kind"]) == planning.MOVE:
        span = planning.span_of(str(row["value"]))
        return f"Moved to {span[0]:%a}{ui.NBSP}{rules.fmt_time(span[0])}" if span else "Moved"
    return row_words(ctx, row)


def dialog_where(event_id) -> str:
    """Where the pop-up's saves are said (its footer)."""
    return f"{ui.wkey('eddlg', str(event_id))}{assign.SAID}"


def summary_words(ctx: ui.Context, rows: list[dict], title: str) -> str:
    """"PB - Q.G.: Moved to Wed Dec 30, 2:15 PM–3:00 PM; Emery P. in place of Wren G.\""""
    return f"{title}: " + "; ".join(row_words(ctx, r) for r in rows)


def copy_words(ev) -> str:
    """Where a person changes it too: Roundup never writes to another system."""
    src = str(_d(ev).get("source") or "")
    if src == planning.SOURCE:
        return ""
    return f"Change it in {ui.source_name(src)} too."


# ---------------------------------------------------------------------------
# What a change fixes and what it would break (planning.Trial), kept until the change or the store changes
# ---------------------------------------------------------------------------
def judge(ctx: ui.Context, ev, rows: list[dict]) -> dict:
    """{"fixes": the rules of the hits on this booking that go, and its status when that gets better, "new": the
    hits it would add (a DataFrame), "conflict": whether one of them is a conflict}. Over the booking's week, and a
    move's new week too."""
    e = _d(ev)
    eid = str(e["event_id"])
    if not rows:
        return {"fixes": [], "new": rules.violations_frame([]), "conflict": False}
    days = [pd.Timestamp(e["start"]).date()]
    for r in rows:
        span = planning.span_of(r["value"]) if r["kind"] == planning.MOVE else None
        if span:
            days.append(span[0].date())
    trial = planning.Trial(ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, min(days), max(days))
    before = trial.before
    if not before.empty:
        before = before[before["severity"].isin(("conflict", "check"))
                        & before["event_ids"].map(lambda ids: eid in [str(i) for i in (ids or ())])]
    new, after = trial.after(rows)
    new = really_new(new, trial.before)
    gone = set(after["key"]) if not after.empty else set()
    settles = [] if before.empty else list(dict.fromkeys(before.loc[~before["key"].isin(gone), "rule"]))
    return {"fixes": settles, "new": new,
            "conflict": bool(not new.empty and (new["severity"] == "conflict").any())}


_WORSE = {"check": 1, "conflict": 2}


def really_new(new: pd.DataFrame, before: pd.DataFrame) -> pd.DataFrame:
    """The hits a change adds, as it says them: never a quiet one, and never one that is a hit already there made
    smaller (the same rule, subject and day, every booking in it already in that hit, no worse): moving one of four
    programs out of a block whose limit is 2 leaves a hit on the other three, which this change didn't break. Pure."""
    if new is None or new.empty:
        return new if new is not None else rules.violations_frame([])
    new = new[~new["severity"].isin(rules.QUIET)]
    if new.empty or before is None or before.empty:
        return new.reset_index(drop=True)
    was: dict = {}
    for b in before[~before["severity"].isin(rules.QUIET)].to_dict("records"):
        was.setdefault((str(b["rule_id"]), str(b["subject"]), str(b["date"])), []).append(
            ({str(i) for i in (b["event_ids"] if b["event_ids"] is not None else ())},
             _WORSE.get(str(b["severity"]), 0)))

    def smaller(h) -> bool:
        ids = {str(i) for i in (h["event_ids"] if h["event_ids"] is not None else ())}
        return any(ids <= old and _WORSE.get(str(h["severity"]), 0) <= sev
                   for old, sev in was.get((str(h["rule_id"]), str(h["subject"]), str(h["date"])), ()))
    keep = [not smaller(h) for h in new.to_dict("records")]
    return new[keep].reset_index(drop=True)


def judged(ctx: ui.Context, ev, rows: list[dict]) -> dict:
    stamp = (json.dumps(rows, sort_keys=True, default=str), ctx.store.version() if ctx.store is not None else 0,
             str(ctx.snap.refreshed_at), ctx.view.role, catalog.overrides_key())
    cache = st.session_state.setdefault(CACHE, {})
    if stamp not in cache:
        if len(cache) > 12:
            cache.clear()
        cache[stamp] = judge(ctx, ev, rows)
    return cache[stamp]


def judged_html(found: dict, ctx: ui.Context | None = None) -> str:
    """What it fixes, then what it would break, each with a mark and words (never color alone); with `ctx`, the
    bookings a hit names are named in words (assign.problems_html)."""
    out = []
    if found["fixes"]:
        out.append(f"<div class='rb-ed-line'>✔︎ What it fixes: {html.escape(', '.join(found['fixes']))}</div>")
    new = found["new"]
    if new.empty:
        out.append("<div class='rb-ed-line'>✔︎ What it would break: nothing Roundup checks</div>")
    else:
        mark = "⚠︎" if found["conflict"] else "ⓘ"
        out.append(f"<div class='rb-ed-line'>{mark} What it would break: "
                   f"{html.escape(', '.join(dict.fromkeys(new['rule'])))}</div>")
        out.append(assign.problems_html(new, "", ctx))
    return "".join(out)


# ---------------------------------------------------------------------------
# Saving, said in place, with Undo
# ---------------------------------------------------------------------------
def _staff_in(rows: list[dict]) -> list[str]:
    return [str(r["value"]) for r in rows if r["kind"] == "staff"]


def save(ctx: ui.Context, event_id: str, rows: list[dict], title: str, where: str, publish: bool,
         close: str = "") -> None:
    """Save the change (a callback: one run): Store.change_booking, all published or all drafts. Said at `where`
    (assign.note) with where it shows and Undo; `close` names the Details row to close (ROW)."""
    if not rows:
        return
    ev = ctx.by_id.get(str(event_id), {"source": "", "event_id": event_id})
    summary = summary_words(ctx, rows, title)
    try:
        ids = ctx.store.change_booking(ctx.view.role, rows, summary, publish=publish)
    except rstore.NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    closed = assign.close_offers(ctx.store, ctx.view.role, ctx.snap.mode, "assignments", ids) if publish else 0
    words = "; ".join(row_words(ctx, r) for r in rows)
    if where == dialog_where(event_id):
        # The pop-up's footer: one short line, beside where it shows and Undo (show_said(row=True)). The pop-up
        # already says to change it in Outlook or the sheet too.
        short = "; ".join(short_words(ctx, r) for r in rows)
        tail = (" The person asked to pick it up sees it's filled." if closed == 1 else
                f" The {closed} people asked to pick it up see it's filled." if closed else "")
        msg = (assign.full_stop(short) + tail if publish else
               f"Draft saved: {assign.full_stop(short)} Publish it on Assignments → Drafts.")
        assign.note(msg, where, shows=([str(event_id)], _staff_in(rows), not publish))
        saved = [rstore.saved_row(ctx.store.get("assignments", int(i))) for i in ids]
        st.session_state.setdefault(UNDO, {})[where] = (ids, title, words, saved, str(event_id)) if not closed else None
        _forget_widgets(str(event_id))
        return
    if publish:
        tail = (" The person asked to pick it up sees it's filled." if closed == 1 else
                f" The {closed} people asked to pick it up see it's filled." if closed else "")
        msg = (f"Changed: {assign.full_stop(f'{title}: {words}')} It's on Home and the Calendar now, and on the TV "
               f"board within {C.TV_REFRESH_SECONDS} seconds. {copy_words(ev)}{tail}").strip()
    else:
        msg = f"Draft saved: {assign.full_stop(f'{title}: {words}')} Publish it on Assignments → Drafts."
    assign.note(msg, where, shows=([str(event_id)], _staff_in(rows), not publish))
    # Undo keeps each row as it saved it (store.saved_row): it takes back only those rows, never newer ones.
    saved = [rstore.saved_row(ctx.store.get("assignments", int(i))) for i in ids]
    st.session_state.setdefault(UNDO, {})[where] = (ids, title, words, saved, str(event_id)) if not closed else None
    if close:
        st.session_state.get(ROW, {}).pop(close, None)
    _forget_widgets(str(event_id))


def save_duty(ctx: ui.Context, event_id: str, values: dict, person: str | None, title: str, where: str,
              publish: bool, close: str = "") -> None:
    """Save a change to a Roundup duty (a callback): its own row (store.update('duties')), and its person as the
    Assign form changes it (assign._duty_change)."""
    row = assign.duty_row(ctx.store, event_id)
    if row is None:
        assign.note("This duty isn't in Roundup any more.", where, ok=False)
        return
    said = []
    try:
        if values:
            ctx.store.update("duties", int(row["id"]), ctx.view.role, f"Changed: {title}", **values)
            said.append("its details")
        if person is not None and person != str(row.get("staff_id") or ""):
            name = ui.name_or_someone(ctx, person) if person else "nobody"
            assign._duty_change(ctx, row, person, f"{name} on {title}", publish_now=publish)
            said.append(f"{name} on it" + ("" if publish else " (a draft)"))
    except rstore.NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    if said:
        assign.note(f"Changed: {assign.full_stop(f'{title}: ' + ' and '.join(said))} Everyone who sees Roundup's "
                    "duties sees it now.", where, shows=([str(event_id)], [person] if person else [], False))
    st.session_state.get(UNDO, {}).pop(where, None)
    if close:
        st.session_state.get(ROW, {}).pop(close, None)
    _forget_widgets(str(event_id))


def _still_saved(ctx: ui.Context, kept) -> bool:
    """Is every row a save's Undo would take back still in the store as it saved it?"""
    if not kept or len(kept) < 4 or ctx.store is None:
        return False
    ids, saved = kept[0], kept[3]
    return bool(ids) and len(saved) == len(ids) and all(assign.still_saved(ctx.store, i, s)
                                                         for i, s in zip(ids, saved))


def undo(ctx: ui.Context, where: str) -> None:
    """Undo (a callback): take the saved rows back off (store.remove, each in the audit log), said in place. Only
    the rows as it saved them (store.saved_row): one changed or taken back since is left alone, and with none left it
    says there's nothing to undo. The booking's controls start again from the booking as it is now."""
    kept = st.session_state.get(UNDO, {}).pop(where, None)
    if not kept:
        return
    ids, title, words, *rest = kept
    saved = rest[0] if rest else []
    gone = []
    try:
        for i, expect in zip(ids, saved):
            if expect and ctx.store.remove("assignments", int(i), ctx.view.role, f"Undone: {title}: {words}",
                                           expect=expect):
                gone.append(int(i))
    except rstore.NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    if len(rest) > 1:
        _forget_widgets(rest[1])  # From, To and the lists read the booking again, so nothing reads as pending
        asked = st.session_state.get(EDIT)
        if asked and asked.get("event_id") == rest[1]:
            asked.pop("start", None)  # a Calendar drop's time is undone too
            asked.pop("end", None)
    if not gone:
        assign.note(assign.NOTHING_TO_UNDO, where, ok=False)
        return
    assign.forget_undone(gone)
    assign.note(f"Undone: {assign.full_stop(title)} It's back as it was.", where)


def show_said(ctx: ui.Context, where: str, row: bool = False) -> None:
    """What a save at `where` did, in place, with the links to where it shows and Undo while every row it saved is
    still as it saved it. It stays until the next save there or until the pop-up closes (assign.forget_said).
    `row` (the pop-up's footer): the line, its links and Undo on one row that wraps between them ("✓ Moved to Thu
    12:45 PM · See it on the Calendar · Undo")."""
    found = st.session_state.get(assign.NOTES, {}).get(where)
    if not found:
        return
    ok, msg = found if isinstance(found, tuple) else (True, found)
    kept = st.session_state.get(UNDO, {}).get(where)
    can_undo = bool(kept and ctx.can("assignments") and _still_saved(ctx, kept))
    if not row:
        st.markdown(assign.done_html(msg, ok), unsafe_allow_html=True)
        assign.shows_links(ctx, where, keep=True)
    else:
        shows = st.session_state.get(assign.LINKS, {}).get(where)
        links = [x for x in (ui.where_it_shows(ctx, *shows) if shows and ok else [])
                 if ui.PAGES.get(x[1]) is not None]
        with st.container(horizontal=True, gap="small", vertical_alignment="center",
                          key=f"rb_eddone_{ui.wkey(where)}"):
            st.markdown(assign.done_html(msg, ok), unsafe_allow_html=True, width="content")
            for label, page, query, icon in links:
                st.page_link(ui.PAGES[page], label=label, icon=icon, query_params=query)
            if can_undo:
                ids, title, words, *_ = kept
                ui.action_button("undo", "Undo", f"{ui.wkey(where)}-undo", f"Undo: {title}: {words}", on_click=undo,
                                 args=(ctx, where))
        return
    if can_undo:
        ids, title, words, *_ = kept
        ui.action_button("undo", "Undo", f"{ui.wkey(where)}-undo", f"Undo: {title}: {words}", on_click=undo,
                         args=(ctx, where))


def _forget_widgets(event_id: str) -> None:
    prefix = f"ed-{ui.wkey(event_id)}-"
    for k in [k for k in st.session_state if isinstance(k, str) and k.startswith(prefix)]:
        del st.session_state[k]


# ---------------------------------------------------------------------------
# The controls, one field at a time (the same in a Details row and in the pop-up)
# ---------------------------------------------------------------------------
def wkey(event_id, *parts) -> str:
    """A widget key of this booking's controls (_forget_widgets clears them after a save)."""
    return f"ed-{ui.wkey(event_id)}-" + "-".join(str(p) for p in parts)


def _time_options(day_start: time = time(5, 0), day_end: time = time(23, 45)) -> list[time]:
    out, t = [], datetime.combine(date(2000, 1, 1), day_start)
    while t.time() <= day_end:
        out.append(t.time())
        t += TIME_STEP
        if t.date() != date(2000, 1, 1):
            break
    return out


def _fmt_time(t: time) -> str:
    return rules.fmt_time(pd.Timestamp.combine(date(2000, 1, 1), t))


def _snap(t: time) -> time:
    """A time on the 15-minute grid (rounded down)."""
    return time(t.hour, t.minute - t.minute % 15)


def _mins(t: time) -> int:
    return t.hour * 60 + t.minute


def _at_mins(m: int) -> time:
    return time(m // 60, m % 60)


def follow_to(old_from: time, old_to: time, new_from: time, last: time = time(23, 45)) -> time:
    """Where To goes when From moves (cp2 #28): by the same amount, so the booking keeps its length; never later
    than `last` and never at or before From (then a quarter hour after it). Both on the quarter hour. Pure."""
    length = _mins(old_to) - _mins(old_from)
    if length <= 0:
        length = int(TIME_STEP.total_seconds() // 60)
    end = min(_mins(_snap(new_from)) + length, _mins(last))
    if end <= _mins(new_from):
        end = _mins(_snap(new_from)) + int(TIME_STEP.total_seconds() // 60)
    return _at_mins(min(end, _mins(last)))


def to_options(opts: list[time], start: time) -> list[time]:
    """The times To may take: only those after From, so To is never before it (no message needed). Pure."""
    return [t for t in opts if t > start]


def _from_moved(k_from: str, k_to: str, k_was: str) -> None:
    """From changed (a callback): To moves by the same amount (follow_to), from From and To as last drawn."""
    was = st.session_state.get(k_was)
    new = st.session_state.get(k_from)
    if not was or new is None:
        return
    st.session_state[k_to] = follow_to(was[0], was[1], new)


def when_control(ev, key_event: str, start: pd.Timestamp, end: pd.Timestamp, where: str = "") -> tuple:
    """Day, From and To (15-minute steps). Moving From moves To with it (the booking keeps its length), and To
    offers only times after From. Returns (start, end) as chosen."""
    opts = _time_options()
    s, e = _snap(start.time()), _snap(end.time())
    for t in (s, e):
        if t not in opts:
            opts = sorted({*opts, t})
    k_day, k_from, k_to = wkey(key_event, where, "day"), wkey(key_event, where, "from"), wkey(key_event, where, "to")
    k_was = wkey(key_event, where, "was")
    if k_day not in st.session_state:
        st.session_state[k_day] = start.date()
    from_opts = opts[:-1]  # To always has a time after From
    if k_from not in st.session_state or st.session_state[k_from] not in from_opts:
        st.session_state[k_from] = s if s in from_opts else from_opts[-1]
    later = to_options(opts, st.session_state[k_from])
    if k_to not in st.session_state or st.session_state[k_to] not in later:
        st.session_state[k_to] = e if e in later else follow_to(s, e, st.session_state[k_from])
    cols = st.columns([1.3, 1, 1], gap="small")
    day = cols[0].date_input("Day", key=k_day, format="MM/DD/YYYY")
    t0 = cols[1].selectbox("From", from_opts, key=k_from, format_func=_fmt_time, on_change=_from_moved,
                           args=(k_from, k_to, k_was))
    t1 = cols[2].selectbox("To", later, key=k_to, format_func=_fmt_time)
    st.session_state[k_was] = (t0, t1)
    if day is None or t0 is None or t1 is None:
        return None
    new_start = pd.Timestamp.combine(day, t0)
    new_end = pd.Timestamp.combine(day, t1)
    return (new_start, new_end) if new_end > new_start else None


def _people_options(ctx: ui.Context, ev, on: list[str]) -> list[str]:
    """Who the people control lists: who is on it, then the ranked list of who could do it (fixes.rank_people,
    free for all of it), then everyone else on staff. Never a volunteer."""
    e = _d(ev)
    try:
        ranked = [str(p["staff_id"]) for p in fixes.rank_people(e, ctx.snap.events, ctx.snap.staff, ctx.plans,
                                                                 mine=ctx.view.programs,
                                                                 ski=skicover.inputs(ctx.snap))]
    except Exception:  # noqa: BLE001 - a booking the ranker can't read (no program): everyone, by name
        ranked = []
    staff = ctx.snap.staff
    rest = staff.loc[staff["role"] != "volunteer"].sort_values("name")["staff_id"].astype(str).tolist()
    return _not_volunteers(ctx, list(dict.fromkeys([*on, *ranked, *rest])))


def _resource_options(ctx: ui.Context, ev, kind: str, on: list[str]) -> tuple[list[str], dict[str, str]]:
    """What a room, vehicle, horse or equipment control lists, free ones first (the Assign form's order), with what
    is on it now first."""
    e = _d(ev)
    labels: dict[str, str] = {}
    if kind in ("room", "vehicle", "horse"):
        ids, labels = assign._resource_options(ctx, e, kind)
    else:
        res = ctx.snap.resources
        ids = res.loc[res["resource_type"] == "equipment", "resource_id"].astype(str).tolist() if not res.empty else []
    ids = list(dict.fromkeys([*on, *ids]))
    return ids, labels


def list_control(ctx: ui.Context, ev, field: str, key_event: str, where: str = "") -> list[str]:
    """Who or what is on it, as one list to add to, take off or swap (two changes at once read as a swap)."""
    e = _d(ev)
    on = [str(x) for x in current(ctx, e, field)]
    kind = kind_of(e, field)
    k = wkey(key_event, where, field)
    if field == "staff":
        opts = _people_options(ctx, e, on)
        free = set(opts[len(on):len(on) + 12])

        def fmt(sid: str) -> str:
            name = ui.name_or_someone(ctx, sid, short=False)
            return f"{name} · free then" if sid in free and sid not in on else name
        label = people.teach_word(e.get("event_type"))
    else:
        opts, labels = _resource_options(ctx, e, kind, on)

        def fmt(rid: str) -> str:
            return labels.get(rid) or ctx.resource_name(rid)
        label = {"room": "Rooms", "vehicle": "Vehicles", "horse": "Horses"}.get(kind, "Equipment")
    if k not in st.session_state:
        st.session_state[k] = on
    # Never "Select all": it would put every staff member, or every free room, on one booking.
    return [str(x) for x in st.multiselect(label, opts, key=k, format_func=fmt, select_all=False,
                                           placeholder="Nobody yet" if field == "staff" else "None")]


def volunteers_control(ev, key_event: str, where: str = "") -> int:
    k = wkey(key_event, where, "vols")
    if k not in st.session_state:
        st.session_state[k] = volunteers_needed(ev)
    return int(st.number_input("Volunteers needed", min_value=0, max_value=60, step=1, key=k,
                               help="How many volunteers it asks for. The volunteer team fills the spots; "
                                    "volunteers are counted here, never named."))


def duty_person_control(ctx: ui.Context, ev, key_event: str, where: str = "") -> str:
    e = _d(ev)
    on = [str(x) for x in (e.get("staff") or [])]
    opts = ["", *_people_options(ctx, e, on)]
    k = wkey(key_event, where, "person")
    if k not in st.session_state:
        st.session_state[k] = on[0] if on else ""
    return str(st.selectbox("Person", opts, key=k,
                            format_func=lambda s: ui.name_or_someone(ctx, s, short=False) if s else "Nobody yet"))


def text_line(label: str, value: str, why: str = "") -> None:
    """A field another system owns: its value as text (never a greyed-out control), and why."""
    st.markdown(f"<p class='rb-ed-head'>{html.escape(label)}</p><p class='rb-ed-text'>{html.escape(value or '—')}"
                + (f"<span class='rb-ed-why'>{html.escape(why)}</span>" if why else "") + "</p>",
                unsafe_allow_html=True)


def request_line(ctx: ui.Context, ev, field: str) -> None:
    """For a field Salesforce owns that a change request can change: the link to ask (a program manager), or who
    sends it (Leadership)."""
    kind = change_requests.request_kind(_d(ev), field)
    if not kind:
        return
    if ctx.can("change_requests") and ui.PAGES.get("prepare") is not None:
        st.page_link(ui.PAGES["prepare"], label="Ask Salesforce for a change", icon=":material/edit_note:",
                     query_params={"cr": str(_d(ev)["event_id"])})
    else:
        st.markdown(f"<p class='rb-ed-text'>ⓘ {html.escape(change_requests.ASK_WORDS)}</p>", unsafe_allow_html=True)


def save_choices(changed: bool, can_publish: bool, conflict: bool) -> tuple[str, ...]:
    """The buttons a change gets, the yes first: Publish and Save as a draft for a role that publishes (a program
    manager, Leadership), only "Save as a draft anyway" when it would break a conflict (it waits as a draft, as the
    Assign form keeps one), only "Save as a draft" for a role that can't publish, nothing when nothing changed.
    Pure."""
    if not changed:
        return ()
    if conflict:
        return ("draft anyway",)
    return ("publish", "draft") if can_publish else ("draft",)


def save_row(ctx: ui.Context, ev, rows: list[dict], where: str, close: str = "", cancel=None,
             duty: tuple | None = None) -> None:
    """What it fixes and breaks, then Publish (or a draft when it breaks a conflict) and Save as a draft, then
    Cancel: side by side, the yes first."""
    found = judged_part(ctx, ev, rows) if duty is None else {"conflict": False}
    save_buttons(ctx, ev, rows, where, close=close, cancel=cancel, duty=duty, conflict=bool(found["conflict"]))


def judged_part(ctx: ui.Context, ev, rows: list[dict]) -> dict:
    """What the change fixes and would break, drawn (nothing when nothing changed); returns judge's answer."""
    if not rows:
        return {"conflict": False, "fixes": [], "new": rules.violations_frame([])}
    with st.spinner(JUDGE_WAIT):  # drawn only past half a second: a quick answer never flashes it
        found = judged(ctx, _d(ev), rows)
    st.markdown(judged_html(found, ctx), unsafe_allow_html=True)
    return found


def footer(ctx: ui.Context, ev, rows: list[dict], where: str, cancel=None, duty: tuple | None = None,
           conflict: bool = False) -> None:
    """The pop-up's footer, kept on screen at its bottom (rb_edit_footer, sticky, as Fill this booking's): the line
    that says what a save did, with where it shows and Undo on one row, then Publish · Save as a draft · Cancel
    (only "Save as a draft anyway" when it breaks a conflict, save_choices). On a phone or with extra-large text
    (fill.compact) the line sits just above the footer, in its own box, so the footer keeps to its buttons and the
    booking stays on screen (in the footer it took about 400 of a phone's 812 px)."""
    from . import fill
    if fill.compact():
        with st.container(key="rb_edit_said"):
            show_said(ctx, where, row=True)
        with st.container(key="rb_edit_footer"):
            save_buttons(ctx, ev, rows, where, cancel=cancel, duty=duty, conflict=conflict)
        return
    with st.container(key="rb_edit_footer"):
        show_said(ctx, where, row=True)
        save_buttons(ctx, ev, rows, where, cancel=cancel, duty=duty, conflict=conflict)


def save_buttons(ctx: ui.Context, ev, rows: list[dict], where: str, close: str = "", cancel=None,
                 duty: tuple | None = None, conflict: bool = False) -> None:
    """Publish (or a draft when it breaks a conflict) and Save as a draft, then Cancel: side by side, the yes
    first."""
    e = _d(ev)
    title = str(e["title"])
    eid = str(e["event_id"])
    k = ui.wkey(where)
    if duty is not None:
        values, person = duty
        on = str((e.get("staff") or [""])[0]) if e.get("staff") else ""
        changed = bool(values) or (person is not None and person != on)
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_edacts_{k}"):
            if changed and ctx.can("publish"):
                ui.action_button("publish", "Publish", f"{k}-pub", f"Publish: {title}", on_click=save_duty,
                                 args=(ctx, eid, values, person, title, where, True, close))
            if changed:
                st.button("Save as a draft" if person is not None and ctx.can("publish") else "Save", key=f"{k}-draft",
                          icon=":material/edit_note:", on_click=save_duty,
                          args=(ctx, eid, values, person, title, where, False, close))
            if cancel is not None:
                st.button("Cancel", key=f"{k}-cancel", type="tertiary", icon=":material/close:", on_click=cancel)
        return
    choices = save_choices(bool(rows), ctx.can("publish"), bool(conflict))
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_edacts_{k}"):
        if "publish" in choices:
            ui.action_button("publish", "Publish", f"{k}-pub", f"Publish: {title}", on_click=save,
                             args=(ctx, eid, rows, title, where, True, close),
                             help="Puts it on everyone's Home and the Calendar now, and on the TV board within "
                                  f"{C.TV_REFRESH_SECONDS} seconds. Roundup never changes Outlook or Salesforce.")
        if "draft" in choices or "draft anyway" in choices:
            st.button("Save as a draft anyway" if "draft anyway" in choices else "Save as a draft", key=f"{k}-draft",
                      icon=":material/edit_note:", on_click=save, args=(ctx, eid, rows, title, where, False, close),
                      help="Only people who plan see a draft until it's published on Assignments → Drafts.")
        if cancel is not None:
            st.button("Cancel", key=f"{k}-cancel", type="tertiary", icon=":material/close:", on_click=cancel)


# ---------------------------------------------------------------------------
# Details: each field's row is the click target, and opens its control in place
# ---------------------------------------------------------------------------
def _open_row(dkey: str, field: str, event_id: str) -> None:
    st.session_state.setdefault(ROW, {})[dkey] = field
    _forget_widgets(event_id)


def _close_row(dkey: str, event_id: str) -> None:
    st.session_state.get(ROW, {}).pop(dkey, None)
    _forget_widgets(event_id)


def _md(text: str) -> str:
    """Words for a button's label, with Markdown's own characters kept as words."""
    out = str(text)
    for ch in "\\*_[]`#<>$|~":
        out = out.replace(ch, "\\" + ch)
    return out


def _row_button(ctx: ui.Context, label: str, value: str, dkey: str, field: str, event_id: str) -> None:
    k = ui.wkey("edrow", dkey, field)
    with st.container(key=f"rb_edrow_{k}"):
        st.button(f"**{_md(label)}** {_md(ui.keep_times(value) if value else '—')}", key=f"edrow-{k}", type="tertiary",
                  icon=":material/edit:", icon_position="right", width="stretch",
                  on_click=_open_row, args=(dkey, field, event_id))
    ui.name_button(f"edrow-{k}", f"Change {label}: {value or 'nothing yet'}")


def _in_place(ctx: ui.Context, ev, label: str, value: str, field: str, dkey: str) -> None:
    """A field's control in its row's place, with what it fixes and breaks and its buttons."""
    e = _d(ev)
    eid = str(e["event_id"])
    where = f"{ui.wkey('edin', dkey, field)}{assign.SAID}"
    with st.container(key=f"rb_edopen_{ui.wkey(dkey, field)}"):
        st.markdown(f"<p class='rb-ed-head'>{html.escape(label)}</p>", unsafe_allow_html=True)
        if is_duty(e):
            values, person = {}, None
            if field == "when":
                new = when_control(e, eid, pd.Timestamp(e["start"]), pd.Timestamp(e["end"]), "in")
                values = duty_values(ctx, e, {"when": new}) if new else {}
            elif field == "where":
                k = wkey(eid, "in", "place")
                if k not in st.session_state:
                    st.session_state[k] = str(e.get("location") or "")
                values = duty_values(ctx, e, {"place": st.text_input("Place", key=k, max_chars=80)})
            elif field == "staff":
                person = duty_person_control(ctx, e, eid, "in")
            save_row(ctx, e, [], where, close=dkey, cancel=lambda: _close_row(dkey, eid), duty=(values, person))
            return
        if field == "when":
            new = when_control(e, eid, pd.Timestamp(e["start"]), pd.Timestamp(e["end"]), "in")
            rows = rows_for(ctx, e, {"when": new}) if new else []
        elif field == "volunteers":
            rows = rows_for(ctx, e, {"volunteers": volunteers_control(e, eid, "in")})
        else:
            if field == "where" and str(e.get("location") or ""):
                st.markdown(f"<p class='rb-ed-text'>At {html.escape(str(e['location']))}<span class='rb-ed-why'>"
                            f"The place is set in {html.escape(ui.source_name(e.get('source')))}; Roundup changes "
                            "the rooms.</span></p>", unsafe_allow_html=True)
            rows = rows_for(ctx, e, {field: list_control(ctx, e, field, eid, "in")})
        save_row(ctx, e, rows, where, close=dkey, cancel=lambda: _close_row(dkey, eid))


def _plain(rows: list[tuple[str, str]]) -> None:
    if rows:
        st.markdown(ui._kv(rows), unsafe_allow_html=True)


def detail_rows(ctx: ui.Context, ev, rows: list[tuple[str, str]], key: str) -> bool:
    """Details' rows for a role that assigns: each field that can change is a row that opens its control in place;
    the rest are words (Participating says on hover that it comes from Salesforce). False (nothing drawn) when this
    role can't change this booking: Details draws its plain rows."""
    if not can_change(ctx, ev):
        return False
    e = _d(ev)
    eid = str(e["event_id"])
    modes = fields_for(e)
    dkey = f"{key}|{eid}"
    open_field = st.session_state.get(ROW, {}).get(dkey, "")
    st.html(f"<style>{CSS}</style>")
    shown = set()
    with st.container(key=f"rb_edrows_{ui.wkey(dkey)}"):
        plain: list[tuple[str, str]] = []
        for label, value in rows:
            field = field_of(e, label)
            if field and field not in shown and modes.get(field) == EDITS and (value or field in ("where", "staff")):
                shown.add(field)
                _plain(plain)
                plain = []
                if open_field == field:
                    _in_place(ctx, e, label, value, field, dkey)
                else:
                    _row_button(ctx, label, value, dkey, field, eid)
                show_said(ctx, f"{ui.wkey('edin', dkey, field)}{assign.SAID}")
            elif label == people.WORDS["part"] and value:
                _plain(plain)
                plain = []
                st.markdown(f"<dl class='rb-kv rb-ed-ro'><dt title=\"{html.escape(PART_HOVER, quote=True)}\">"
                            f"{html.escape(label)}</dt><dd title=\"{html.escape(PART_HOVER, quote=True)}\">"
                            f"{ui.keep_times(html.escape(str(value)))}</dd></dl>", unsafe_allow_html=True)
            elif not label and value:  # a line under the row before, with no label (Salesforce's time under When)
                _plain(plain)
                plain = []
                st.markdown(f"<dl class='rb-kv rb-ed-under'><dt></dt><dd>{ui.keep_times(html.escape(str(value)))}"
                            "</dd></dl>", unsafe_allow_html=True)
            else:
                plain.append((label, value))
        _plain(plain)
    return True


# ---------------------------------------------------------------------------
# The scheduling assistant: everyone on the booking, and its room, vehicle or horse, on one time grid
# ---------------------------------------------------------------------------
def _resource_blocks(ctx: ui.Context, ev, kind: str, rid: str, day: date) -> list[assistant.Block]:
    col = planning.KIND_COLUMN.get(kind, "rooms")
    evs = ui.on_day(rules.active(ctx.snap.events), day)
    evs = evs[(evs["event_id"] != str(_d(ev)["event_id"])) & evs[col].map(lambda xs: rid in (xs or []))]
    return [assistant._block(r) for r in evs.to_dict("records")]


def _fills_the_day(b: assistant.Block, day: date) -> bool:
    """Whether a room's, vehicle's or horse's booking covers the whole day shown (a closure all day, a lodge stay
    through it), as time off all day does in assistant.hours."""
    first = pd.Timestamp(day)
    return pd.Timestamp(b.start) <= first and pd.Timestamp(b.end) >= first + pd.Timedelta(hours=23, minutes=45)


def assistant_html(ctx: ui.Context, ev, prop: assistant.Proposed, staff_ids: list[str],
                   resources: list[tuple[str, str]], narrow: bool = False) -> tuple[str, int, list[assistant.Row], int]:
    """(the grid as HTML, its quarter-hour columns, the people's rows, how many rows are busy then): an "Everyone"
    row on top that says whether all are free then (its quarter hours are buttons that move the time there), each
    person (assistant.day_rows: their bookings, usual hours, time off, what they can't make) and each room, vehicle
    or horse with its bookings that day; the proposed time a band across them all. `narrow` (a phone) shows only
    two hours either side of the time asked for, so its quarter hours stay wide enough to see and tap."""
    day = prop.start.date()
    rows = assistant.day_rows(ctx.snap.events, ctx.snap.staff, ctx.plans, day, staff_ids, proposed=prop)
    res_rows = [(kind, rid, _resource_blocks(ctx, ev, kind, rid, day)) for kind, rid in resources]
    lo, hi = assistant.hours(rows, prop)
    for _, _, blocks in res_rows:
        for b in blocks:
            if _fills_the_day(b, day):
                continue  # a closure or a stay all day says nothing about which hours to show (drawn clipped)
            lo = min(lo, pd.Timestamp(b.start).hour if pd.Timestamp(b.start).date() == day else lo)
            hi = max(hi, (pd.Timestamp(b.end).hour + (1 if pd.Timestamp(b.end).minute else 0))
                     if pd.Timestamp(b.end).date() == day else hi)
    lo, hi = max(0, lo), min(24, max(hi, lo + 1))
    if narrow:
        end_hour = prop.end.hour + (1 if prop.end.minute else 0) if prop.end.date() == day else 24
        lo, hi = max(lo, prop.start.hour - 2), min(hi, end_hour + 2)
        hi = max(hi, lo + 1)
    n = (hi - lo) * 4
    heading = day_panel._day_words(day)
    ident = assistant._identity(prop, ctx.snap.events)
    busy = assistant.busy_count(rows, prop.start, prop.end, ident) if rows else 0
    busy += sum(1 for _, _, blocks in res_rows
                if any(assistant._overlaps(b.start, b.end, prop.start, prop.end) for b in blocks))
    total_rows = len(rows) + len(res_rows)
    kind_, words = (("ok", "All free then") if not busy else
                    ("busy", f"{busy} of {total_rows} busy then"))
    icon, cls = day_panel.VERDICT[kind_]
    body, r = [], 2
    body.append(f'<div class="rb-dp-lab"{day_panel._at(r, "1")}><span class="rb-dp-t">Everyone</span>'
                f'<span class="rb-dp-when">{html.escape(rules.fmt_range(prop.start, prop.end))}</span>'
                f'<span class="rb-dp-pills"><span class="rb-st {cls}"><span aria-hidden="true">{icon}</span>'
                f'{html.escape(words)}</span></span></div>'
                f'<div class="rb-dp-track"{day_panel._at(r, "2 / -1")}></div>')
    for q in range(n):
        at = pd.Timestamp.combine(day, time(0)) + pd.Timedelta(minutes=15 * (lo * 4 + q))
        label = f"Move it to {rules.fmt_time(at)}"
        body.append(f'<button type="button" class="rb-ed-slot" style="grid-column:{q + 2} / {q + 3}" '
                    f'data-rb-slot="{at:%H:%M}" aria-label="{html.escape(label, quote=True)}" '
                    f'title="{html.escape(label, quote=True)}"></button>')
    at = day_panel.place(prop.start, prop.end, day, lo, n)
    if at:
        body.append(f'<div class="rb-dp-this"{day_panel._at(r, at)} aria-hidden="true"></div>')
    r += 1
    for row in rows:
        lane: list[str] = []
        r = day_panel._team_row(ctx, row, day, lo, n, r, lane, picked=False)
        words = clash_words(ctx, row, prop, ident)
        short = "".join(day_panel._verdicts(row, short=True))
        if words and lane and short and short in lane[0]:
            # The lane says what they'd be on twice, not only "Busy then" (the bar beside it says the rest).
            lane[0] = lane[0].replace(short, _pill("busy", words), 1)
        body.extend(lane)
    for kind, rid, blocks in res_rows:
        name = ctx.resource_name(rid)
        free = not any(assistant._overlaps(b.start, b.end, prop.start, prop.end) for b in blocks)
        icon, cls = day_panel.VERDICT["ok" if free else "busy"]
        body.append(f'<div class="rb-dp-lab"{day_panel._at(r, "1")}><span class="rb-dp-t">{html.escape(name)}</span>'
                    f'<span class="rb-dp-meta"><span class="rb-st {cls}"><span aria-hidden="true">{icon}</span>'
                    f'{"Free then" if free else "Booked then"}</span></span></div>'
                    f'<div class="rb-dp-track"{day_panel._at(r, "2 / -1")}></div>')
        for b in blocks:
            spot = day_panel.place(b.start, b.end, day, lo, n)
            if spot:
                body.append(day_panel._team_bar(ctx, b, False, r, spot, 1, heading, ["rb-dp-prog"]))
        r += 1
    total = r - 1
    if at:
        body.append(f'<div class="rb-dp-band" style="grid-row:2 / {total + 1};grid-column:{at[0]} / {at[1]}" '
                    'aria-hidden="true"></div>')
    grid = day_panel._grid(n, total, f"Everyone on this booking, {heading}",
                           day_panel._ruler(lo, hi, total) + "".join(body))
    return _quiet(grid), n, rows, busy


def _pill(kind: str, words: str) -> str:
    icon, cls = day_panel.VERDICT[kind]
    return f'<span class="rb-st {cls}"><span aria-hidden="true">{icon}</span>{html.escape(words)}</span>'


def _what(row: assistant.Row, b: assistant.Block) -> str:
    """A booking someone is on, as its program in words ("Cycling"), else its title with the code said."""
    rec = row.recs.get(b.event_id) if getattr(row, "recs", None) else None
    if rec is None:
        return b.title
    return readiness.program_name(rec.get("program_code")) or readiness.named_title(rec) or b.title


def clash_words(ctx: ui.Context, row: assistant.Row, prop: assistant.Proposed, ident=None) -> str:
    """'On this booking · also on Cycling then' when the time asked for puts them on two things at once (the
    double-booking rule, assistant.clashing); '' otherwise."""
    found = assistant.clashing(row, prop.start, prop.end, ident if ident is not None else prop)
    if not found:
        return ""
    return f"On this booking · also on {_and(list(dict.fromkeys(_what(row, b) for b in found)))} then"


def busy_html(ctx: ui.Context, ev, prop: assistant.Proposed, staff_ids: list[str],
              resources: list[tuple[str, str]]) -> str:
    """Who is on what then, as a list (a phone's, in place of the grid): each person and each room, vehicle or
    horse on it, with what else they're on at the time asked for, an icon and words each."""
    day = prop.start.date()
    ident = assistant._identity(prop, ctx.snap.events)
    items = []
    for row in assistant.day_rows(ctx.snap.events, ctx.snap.staff, ctx.plans, day, staff_ids, proposed=prop):
        name = ui.name_or_someone(ctx, row.staff_id)
        words = clash_words(ctx, row, prop, ident)
        if words:
            pill = _pill("busy", words)
        elif assistant.off_during(row, prop.start, prop.end):
            pill = _pill("busy", "Time off then")
        elif ctx.plans is not None and planning.available(ctx.plans, row.staff_id, prop.start, prop.end) is False:
            pill = _pill("info", "Outside their usual hours")
        else:
            pill = _pill("ok", "Free then")
        items.append(f"<li><span class='rb-ed-who'>{html.escape(ui.keep_together(name))}</span>{pill}</li>")
    for kind, rid in resources:
        on = [b for b in _resource_blocks(ctx, ev, kind, rid, day)
              if assistant._overlaps(b.start, b.end, prop.start, prop.end)]
        name = ctx.resource_name(rid)
        pill = (_pill("busy", "Also booked then: " + _and(list(dict.fromkeys(
            readiness.named_title(ctx.by_id.get(b.event_id) or {"title": b.title}) for b in on)))) if on
                else _pill("ok", "Free then"))
        items.append(f"<li><span class='rb-ed-who'>{html.escape(ui.keep_together(name))}</span>{pill}</li>")
    if not items:
        return ""
    when = rules.fmt_range(prop.start, prop.end)
    return (f"<p class='rb-ed-head'>Who is on what then, {html.escape(ui.keep_together(when))}</p>"
            f"<ul class='rb-ed-busy'>{''.join(items)}</ul>")


_OPENS = re.compile(r'<button type="button" class="((?!rb-ed-slot)[^"]*)"([^>]*?) data-rb-open="[^"]*"([^>]*)>(.*?)</button>',
                    re.S)


def _quiet(grid: str) -> str:
    """The grid's bookings and names as words, not buttons: inside this pop-up a click on one would open nothing
    (Details waits behind it), so none looks clickable. The top row's quarter hours stay buttons."""
    def one(m: re.Match) -> str:
        attrs = m.group(2) + m.group(3)
        role = ' role="img"' if "aria-label" in attrs else ""
        return f'<span class="{m.group(1)}"{attrs}{role}>{m.group(4)}</span>'
    return _OPENS.sub(one, grid)


# ---------------------------------------------------------------------------
# Suggested times: only times that clear what it was opened to fix, with nobody outside their usual hours and the
# booking inside its program's time blocks, each with its reason (refinement 13, cp2 #34)
# ---------------------------------------------------------------------------
TIMES = "_rb_edit_times"   # suggested times, kept until anything they read changes
LOOK_DAYS = 7              # how many days after the one shown "Try <day>" looks through
MAX_TRIALS = 6             # rule runs one look may take (each runs every rule over the week)
# Hits a move can't clear (a week's hours, a count of people): never what a suggested time is asked to clear.
NOT_BY_MOVING = (*rules.WEEKLY_RULES, "volunteer_unfilled", "staffable_capacity", "two_departments")
ATTENTION = ("conflict", "check")


class Suggestion(tuple):
    """A suggested time: (start, end), so it unpacks as before, with `.reason`, what was checked in words ("Clears
    the 10:30 block · Harper C. and Wren G. free · MPR3 free")."""

    def __new__(cls, start, end, reason: str = ""):
        obj = super().__new__(cls, (pd.Timestamp(start), pd.Timestamp(end)))
        obj.reason = reason
        return obj

    @property
    def start(self) -> pd.Timestamp:
        return self[0]

    @property
    def end(self) -> pd.Timestamp:
        return self[1]

    @property
    def day(self) -> date:
        return self[0].date()


class Look:
    """What one look for times found: `times` (Suggestions, the soonest first on the day shown, then the next days),
    `day` (the day shown), `next_day` (when that day has none: the first day after it that has one, within
    LOOK_DAYS), `clears` (it was asked to clear a problem), `capped` (it stopped at MAX_TRIALS before looking
    through every day)."""

    def __init__(self, times, day, next_day=None, clears=False, capped=False):
        self.times, self.day, self.next_day, self.clears, self.capped = list(times), day, next_day, clears, capped

    @property
    def on_day(self) -> list:
        return [s for s in self.times if s.day == self.day]


def block_windows(ev) -> list[tuple[time, time]] | None:
    """The times the booking's program's time blocks allow (rules.check_time_blocks' own test): each block it may
    use (rules.candidate_blocks: never lunch, an evening block only for an overnight group) and, for the Recreation
    blocks, a run of them with nothing else between. None when no block test applies: no program code, a booking
    that isn't a program, offsite, or a schedule that sets its own times (the school district's, the session
    sheet's)."""
    e = _d(ev)
    codes = rules.codes_of({"program_code": "" if planning.blank(e.get("program_code")) else e.get("program_code")})
    if (not codes or str(e.get("event_type") or "") not in C.PROGRAM_EVENT_TYPES
            or str(e.get("location") or "") in C.OFFSITE_LOCATIONS
            or str(e.get("source") or "") in C.TIME_BLOCK_EXEMPT_SOURCES):
        return None
    prog = C.PROGRAMS[codes[0]]
    allowed = rules.candidate_blocks(codes[0], str(e.get("event_type") or ""))
    if prog["blocks"] != "rec":
        return [(b["start"], b["end"]) for b in allowed]
    full = C.BLOCK_SETS["rec"]
    ok = [b in allowed for b in full]
    out = []
    for i in range(len(full)):
        for j in range(i, len(full)):
            if not all(ok[i:j + 1]):
                break
            out.append((full[i]["start"], full[j]["end"]))
    return out


def _starts(ev, day: date, length: pd.Timedelta) -> list[pd.Timestamp]:
    """The starts worth trying on `day`: in its time blocks (exactly a block's length when one is, so the time lines
    up; else inside one), or with no blocks every quarter hour around the working day."""
    windows = block_windows(ev)
    if windows is None:
        t = pd.Timestamp.combine(day, time(assistant.WORK_HOURS[0], 0)) - pd.Timedelta(hours=1)
        last = pd.Timestamp.combine(day, time(assistant.WORK_HOURS[1], 0)) + pd.Timedelta(hours=2)
        out = []
        while t + length <= last:
            out.append(t)
            t += TIME_STEP
        return out
    spans = [(pd.Timestamp.combine(day, a), pd.Timestamp.combine(day, b)) for a, b in windows]
    exact = [a for a, b in spans if b - a == length]
    return sorted(set(exact or [a for a, b in spans if b - a >= length]))


def _in_hours(ctx: ui.Context, staff: list[str], start: pd.Timestamp, end: pd.Timestamp) -> bool:
    """Is everyone on it inside their usual hours then (planning.available, as the weekly-hours check reads it)?
    Someone with no hours on file isn't judged."""
    return all(planning.available(ctx.plans, sid, start, end) is not False for sid in staff) \
        if ctx.plans is not None else True


def _over_block(ctx: ui.Context, ev, start: pd.Timestamp, end: pd.Timestamp) -> bool:
    """Would the booking at this time put its time block over the limit (rules.check_block_capacity on that day
    alone)? Quick, so a time that would only be turned down isn't tried with every rule."""
    e = _d(ev)
    codes = rules.codes_of({"program_code": "" if planning.blank(e.get("program_code")) else e.get("program_code")})
    if not set(codes) & set(C.BLOCK_CAP_CODES):
        return False
    evs = ui.on_day(ctx.snap.events, start.date())
    eid = str(e["event_id"])
    moved = pd.concat([evs[evs["event_id"] != eid], pd.DataFrame([{**e, "start": start, "end": end}])],
                      ignore_index=True)
    return any(eid in v.event_ids for v in rules.check_block_capacity(moved))


def _on(frame: pd.DataFrame, eid: str) -> pd.DataFrame:
    """The hits on this booking that ask for attention (a conflict or a check)."""
    if frame is None or frame.empty:
        return rules.violations_frame([])
    on = frame[frame["event_ids"].map(lambda ids: eid in [str(i) for i in (ids if ids is not None else ())])]
    return on[on["severity"].isin(ATTENTION)]


def _cleared_words(hit: dict) -> str:
    """What a time clears, in words: "Clears the 10:30 block", "Clears Ellis H.'s double-booking"."""
    rid, subject = str(hit.get("rule_id") or ""), str(hit.get("subject") or "").strip()
    if rid == "block_capacity" and subject:
        return f"Clears the {subject.split('–')[0].strip()} block"
    if rid == "staff_double_booked" and subject:
        return f"Clears {people.short_name(subject)}'s double-booking"
    if rid in ("room_double_booked", "vehicle_double_booked", "horse_double_booked") and subject:
        return f"Clears {subject}'s double-booking"
    if rid == "on_time_off" and subject:
        return f"Clears {people.short_name(subject)}'s time off"
    message = str(hit.get("message") or "")
    if rid == "time_blocks" and "lunch block" in message:
        return "Clears the lunch block"
    if rid == "time_blocks" and "evening block" in message:
        return "Clears the evening block"
    return f"Clears: {rules.rule_name(rid)}"


def _still_words(hit: dict) -> str:
    """The check a suggested time still leaves, in words: "ⓘ Still a check: its length doesn't fit a time block"."""
    rid = str(hit.get("rule_id") or "")
    if rid == "time_blocks" and "line up" in str(hit.get("message") or ""):
        return "ⓘ Still a check: its length doesn't fit a time block"
    return f"ⓘ Still a check: {rules.rule_name(rid)}"


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _reason(ctx: ui.Context, cleared: list[dict], staff: list[str], resources: list[tuple[str, str]]) -> str:
    """A suggestion's reason, from what was checked: what it clears, everyone on it free (inside their usual hours
    where they have them on file), its room, vehicle or horse free."""
    parts = list(dict.fromkeys(_cleared_words(h) for h in cleared)) or ["Breaks nothing Roundup checks"]
    names = [ui.name_or_someone(ctx, s) for s in staff]
    if names:
        parts.append(f"{_and(names)} free" if len(names) <= 3 else f"All {len(names)} on it free")
    things = list(dict.fromkeys(ctx.resource_name(rid) for _, rid in resources))
    if things:
        parts.append(f"{_and(things)} free" if len(things) <= 3 else f"All {len(things)} rooms and things free")
    return " · ".join(parts)


def look_for_times(ctx: ui.Context, ev, prop: assistant.Proposed, staff_ids: list[str],
                   resources: list[tuple[str, str]], limit: int = SUGGESTED, rule: str = "",
                   rows: list[dict] | tuple = ()) -> Look:
    """Times for the booking, keeping its length, on the quarter hour and still to come: the soonest first on the
    day shown (prop's), then the next days (up to LOOK_DAYS). A time is suggested only when
    (a) the rules over its week (planning.Trial, as "What it would break" judges it) leave no hit of what it was
    opened to fix on this booking (`rule`; with none, its conflicts a move can change) and no new conflict or
    check on it (a time that leaves only a check of a rule whose conflict it clears comes after the times that
    clear it outright, its reason saying so: _with_partial);
    (b) everyone on it is inside their usual hours then (or has none on file), free (the double-booking rule),
    and not on time off; its room, vehicle or horse is free;
    (c) it sits in its program's time blocks (block_windows), on a day the program runs and the center is open.
    `rows`: the pop-up's other changes (people, rooms), tried with each time."""
    e = _d(ev)
    eid = str(e["event_id"])
    day0 = prop.start.date()
    length = prop.end - prop.start
    if length <= pd.Timedelta(0):
        return Look([], day0)
    orig_s, orig_e = pd.Timestamp(e["start"]), pd.Timestamp(e["end"])
    orig_day = orig_s.date()
    now = _now(ctx)
    staff = [str(s) for s in staff_ids if s and str(s) not in ctx.volunteer_ids]
    extra = [r for r in (rows or ()) if r.get("kind") != planning.MOVE]
    trials: dict = {}

    def trial(a: date, b: date) -> planning.Trial:
        key = (rules.week_start(a), rules.week_start(b))
        if key not in trials:
            trials[key] = planning.Trial(ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, a, b)
        return trials[key]

    before = _on(trial(orig_day, orig_day).before, eid)
    pairs = set(zip(before["rule_id"].astype(str), before["subject"].astype(str)))
    if rule:
        target = {str(rule)}
    else:
        target = {str(r) for r, sev in zip(before["rule_id"], before["severity"])
                  if sev == "conflict" and str(r) not in NOT_BY_MOVING}
    cleared = [h for h in before.to_dict("records") if str(h["rule_id"]) in target]
    reason = _reason(ctx, cleared, staff, resources)
    codes = rules.codes_of({"program_code": "" if planning.blank(e.get("program_code")) else e.get("program_code")})
    days_ok = C.PROGRAMS[codes[0]]["days"] if codes else C.ALL_DAYS
    ident = assistant._identity(prop, ctx.snap.events)
    was_conflict = {str(r) for r, sev in zip(before["rule_id"], before["severity"]) if sev == "conflict"}
    found: list[Suggestion] = []
    partial: list[Suggestion] = []
    used, capped = 0, False
    for k in range(LOOK_DAYS + 1):
        if capped:
            break
        d = day0 + timedelta(days=k)
        if d.weekday() not in days_ok or rules.closed_days(d, d, ctx.snap.events):
            continue
        p = assistant.Proposed(pd.Timestamp.combine(d, prop.start.time()),
                               pd.Timestamp.combine(d, prop.start.time()) + length, prop.title, eid, prop.event_type)
        people_rows = assistant.day_rows(ctx.snap.events, ctx.snap.staff, ctx.plans, d, staff, proposed=p)
        booked = [b for kind, rid in resources for b in _resource_blocks(ctx, e, kind, rid, d)]
        tried: list[tuple[pd.Timestamp, pd.Timestamp]] = []
        for t in _starts(e, d, length):
            end = t + length
            if t <= now or t == orig_s or any(assistant._overlaps(a, b, t, end) for a, b in tried):
                continue
            if not _in_hours(ctx, staff, t, end):
                continue
            if people_rows and not assistant.all_free(people_rows, t, end, ident):
                continue
            if any(assistant._overlaps(b.start, b.end, t, end) for b in booked) or _over_block(ctx, e, t, end):
                continue
            if used >= MAX_TRIALS:
                capped = True
                break
            used += 1
            tried.append((t, end))  # a time next to one turned down is turned down for the same reason
            move = {"event_id": eid, "kind": planning.MOVE, "value": planning.span_text(t, end),
                    "replaces": planning.span_text(orig_s, orig_e)}
            tr = trial(min(d, orig_day), max(d, orig_day))
            new, after = tr.after([move, *extra])
            broke = really_new(new, tr.before)
            if not broke.empty and (broke["severity"] == "conflict").any():
                continue  # it would break a conflict on another booking: "Save as a draft anyway" only
            on = _on(after, eid)
            left = on[on["rule_id"].astype(str).isin(target)]
            if (left["severity"] != "check").any() or not set(left["rule_id"].astype(str)) <= was_conflict:
                continue
            if not set(zip(on["rule_id"].astype(str), on["subject"].astype(str))) <= pairs:
                continue
            if not left.empty:  # the conflict is cleared; a check of the same rule stays (a length no block has)
                still = " · ".join(dict.fromkeys(_still_words(h) for h in left.to_dict("records")))
                partial.append(Suggestion(t, end, f"{reason} · {still}"))
                continue
            found.append(Suggestion(t, end, reason))
            if len(found) >= limit:
                return Look(found, day0, _next_day(found, day0), bool(target))
    return _with_partial(found, partial, day0, limit, bool(target), capped)


def _with_partial(found: list, partial: list, day0: date, limit: int, clears: bool, capped: bool) -> "Look":
    """Times that clear it outright come first; when there are fewer than `limit`, times that turn its conflict into
    a check (a 30-minute lesson in 75-minute blocks can never line up) fill the rest, soonest first."""
    times = sorted(found + partial[:max(0, limit - len(found))], key=lambda s: s.start)
    return Look(times, day0, _next_day(times, day0), clears, capped=capped)


def _next_day(found: list, day0: date) -> date | None:
    """The day "Try <day>" names: the first one after the day shown with a time, when the day shown has none."""
    if any(s.day == day0 for s in found):
        return None
    later = sorted(s.day for s in found if s.day > day0)
    return later[0] if later else None


def looked(ctx: ui.Context, ev, prop: assistant.Proposed, staff_ids: list[str], resources: list[tuple[str, str]],
           limit: int = SUGGESTED, rule: str = "", rows: list[dict] | tuple = ()) -> Look:
    """look_for_times, kept until anything it reads changes (the store, the snapshot, the role, the rules' settings,
    the clock's quarter hour) or the day, length, people, rooms or other changes do: moving From within the day
    keeps the same list, so nothing jumps under a click."""
    e = _d(ev)
    stamp = (str(e["event_id"]), prop.start.date().isoformat(), int((prop.end - prop.start).total_seconds()),
             tuple(str(s) for s in staff_ids), tuple(resources), str(rule or ""),
             json.dumps([r for r in (rows or ()) if r.get("kind") != planning.MOVE], sort_keys=True, default=str),
             limit, ctx.store.version() if ctx.store is not None else 0, str(ctx.snap.refreshed_at), ctx.view.role,
             catalog.overrides_key(), str(_now(ctx).floor("15min")))
    cache = st.session_state.setdefault(TIMES, {})
    if stamp not in cache:
        if len(cache) > 12:
            cache.clear()
        cache[stamp] = look_for_times(ctx, ev, prop, staff_ids, resources, limit=limit, rule=rule, rows=rows)
    return cache[stamp]


def suggested(ctx: ui.Context, ev, prop: assistant.Proposed, staff_ids: list[str],
              resources: list[tuple[str, str]], limit: int = SUGGESTED, rule: str = "",
              rows: list[dict] | tuple = ()) -> list[Suggestion]:
    """The suggested times (looked: look_for_times kept), each a (start, end) with its `.reason`."""
    return looked(ctx, ev, prop, staff_ids, resources, limit=limit, rule=rule, rows=rows).times


_SLOT_JS = """
export default function ({ parentElement, setTriggerValue }) {
  const doc = parentElement.ownerDocument || document;
  const win = doc.defaultView || window;
  win.__rbSlot = setTriggerValue;
  if (!win.__rbSlotClick) {
    win.__rbSlotClick = function (e) {
      const el = e.target && e.target.closest ? e.target.closest('[data-rb-slot]') : null;
      if (!el || !win.__rbSlot) return;
      e.preventDefault();
      win.__rbSlot('slot', el.getAttribute('data-rb-slot'));
    };
    doc.addEventListener('click', win.__rbSlotClick);
  }
  return function () { if (win.__rbSlot === setTriggerValue) win.__rbSlot = null; };
}
"""
try:
    _slot_component = st.components.v2.component("rb_edit_slots", js=_SLOT_JS)
except Exception:  # noqa: BLE001 - an older Streamlit, or no runtime (some tests): Suggested times still work
    _slot_component = None


def _set_time(event_id: str, start: pd.Timestamp, end: pd.Timestamp) -> None:
    """Put a time in the pop-up's Day, From and To (a callback)."""
    st.session_state[wkey(event_id, "dlg", "day")] = start.date()
    st.session_state[wkey(event_id, "dlg", "from")] = start.time()
    st.session_state[wkey(event_id, "dlg", "to")] = end.time()


def _slot_clicked(event_id: str, key: str, length_min: int) -> None:
    """A click on the grid's top row (a callback): the booking starts at that quarter hour, keeping its length."""
    raw = getattr(st.session_state.get(key), "slot", None)
    if not raw:
        return
    try:
        hh, mm = (int(x) for x in str(raw).split(":", 1))
        day = st.session_state.get(wkey(event_id, "dlg", "day"))
        start = pd.Timestamp.combine(day, time(hh, mm))
    except (TypeError, ValueError):
        return
    _set_time(event_id, start, start + pd.Timedelta(minutes=length_min))


def _look_at(event_id: str, day: date) -> None:
    """"Look at Tue" (a callback): the pop-up's Day moves there, keeping From and To, so its grid and its
    suggested times are that day's."""
    st.session_state[wkey(event_id, "dlg", "day")] = day


def no_time_words(look: Look) -> str:
    """What to say when the day shown has no time: "No time on Thu clears it. Try Tue Dec 29." (the next day with
    one), or where to look when no day within LOOK_DAYS has one."""
    day = f"{look.day:%a}"
    words = f"No time on {day} clears it." if look.clears else f"No other time on {day} works for everyone on it."
    if look.next_day is not None:
        return f"{words} Try {look.next_day:%a %b} {look.next_day.day}."
    if look.capped:
        return f"{words} Pick another day to look further."
    return (f"{words} Nor does any of the {LOOK_DAYS} days after it: change who or what is on it, or move another "
            "booking.")


def _when_label(s: Suggestion, day: date) -> str:
    return rules.fmt_range(s.start, s.end) if s.day == day else f"{s.start:%a %b} {s.day.day}, " \
        f"{rules.fmt_range(s.start, s.end)}"


def suggestions_block(ctx: ui.Context, ev, prop: assistant.Proposed, staff_ids: list[str],
                      resources: list[tuple[str, str]], rule: str = "", rows: list[dict] | tuple = ()) -> Look:
    """Suggested times, each a button (it fills in Day, From and To) with its reason under it; when the day shown
    has none, why and the next day to look at, with a button that looks there."""
    eid = str(_d(ev)["event_id"])
    look = looked(ctx, ev, prop, staff_ids, resources, rule=rule, rows=rows)
    st.markdown("<p class='rb-ed-head'>Suggested times</p>", unsafe_allow_html=True)
    if not look.on_day:
        st.markdown(f"<p class='rb-ed-text'>{html.escape(ui.keep_together(no_time_words(look)))}</p>",
                    unsafe_allow_html=True)
        if look.next_day is not None:
            st.button(f"Look at {look.next_day:%a %b} {look.next_day.day}", key=f"ed-look-{ui.wkey(eid)}",
                      icon=":material/event:", on_click=_look_at, args=(eid, look.next_day))
    with st.container(key=f"rb_edsugg_{ui.wkey(eid)}"):
        for i, s in enumerate(look.times):
            st.button(ui.keep_times(_when_label(s, look.day)), key=f"ed-sugg-{ui.wkey(eid)}-{i}",
                      icon=":material/schedule:", on_click=_set_time, args=(eid, s.start, s.end))
            st.markdown(f"<p class='rb-ed-reason'>{html.escape(ui.keep_together(s.reason))}</p>",
                        unsafe_allow_html=True)
    return look


def assistant_panel(ctx: ui.Context, ev, prop: assistant.Proposed, staff_ids: list[str],
                    resources: list[tuple[str, str]], rule: str = "", rows: list[dict] | tuple = (),
                    times: bool = True) -> None:
    """The scheduling assistant (right column): the grid, the key, Suggested times and their week. On a phone:
    Suggested times first, then who is on what then as a list (no grid)."""
    eid = str(_d(ev)["event_id"])
    if ui.is_phone():
        with st.container(key=f"rb_hold_ed_{ui.wkey(eid)}"):
            st.html(f"<style>{day_panel.CSS}{CSS}</style>")
            if times:
                suggestions_block(ctx, ev, prop, staff_ids, resources, rule=rule, rows=rows)
            busy = busy_html(ctx, ev, prop, staff_ids, resources)
            if busy:
                st.markdown(busy, unsafe_allow_html=True)
        return
    grid, n, rows_, _busy = assistant_html(ctx, ev, prop, staff_ids, resources)
    with st.container(key=f"rb_hold_ed_{ui.wkey(eid)}"):
        st.markdown(f"<p class='rb-ed-head'>Everyone's day, {html.escape(day_panel._day_words(prop.start.date()))}"
                    "</p>", unsafe_allow_html=True)
        st.html(f"<style>{day_panel.CSS}{day_panel._cols_css(n)}{CSS}</style>")
        st.markdown(grid, unsafe_allow_html=True)
        length = int((prop.end - prop.start).total_seconds() // 60)
        key = f"rb_edit_slots_{ui.wkey(eid)}"
        if _slot_component is not None:
            try:
                _slot_component(key=key, on_slot_change=lambda: _slot_clicked(eid, key, length))
            except Exception:  # noqa: BLE001 - no browser (tests)
                pass
        st.markdown(f"<p class='rb-dp-foot'>{icons.icon('info')}<span>Dotted band: the time asked for. "
                    "Light band: usual hours. Striped: time off. A click on the top row moves the time there."
                    "</span></p>", unsafe_allow_html=True)
        if times:  # a time another system owns has nothing to suggest
            suggestions_block(ctx, ev, prop, staff_ids, resources, rule=rule, rows=rows)
        rows = rows_
        page = ui.PAGES.get("my")
        if page is not None and rows:
            with st.container(horizontal=True, gap="small", key=f"rb_edweeks_{ui.wkey(eid)}"):
                for row in rows[:4]:
                    st.page_link(page, label=f"{ui.name_or_someone(ctx, row.staff_id)}'s week",
                                 icon=":material/date_range:",
                                 query_params={"person": row.staff_id, "day": prop.start.date().isoformat(),
                                               "span": "week"})


# ---------------------------------------------------------------------------
# The pop-up: every field at once, with the assistant beside it
# ---------------------------------------------------------------------------
def open_edit(event_id: str, field: str = "", start=None, end=None, page: str = "", why: str = "",
              rule: str = "") -> None:
    """Open Change this booking (a callback) for one booking: on a field (`field`), or with a new time filled in
    (`start`, `end`: a Calendar drop). `why`: what it was opened to fix, in words (a hit's headline from Conflicts'
    "Move it", or from a Calendar drag the conflict on the booking it was likely moved to fix, calendar_view.drag_whys),
    said on its top line; `rule`: that hit's rule id, so Suggested times offer only times that clear it. Details closes: one pop-up at a time; ui.show_details draws it."""
    page = page or (st.session_state.get("_rb_dialog") or {}).get("page", "")
    ui._close_details()
    st.session_state.pop(assign.ASSIGN, None)
    _forget_widgets(str(event_id))
    st.session_state[EDIT] = {"event_id": str(event_id), "page": page, "field": field or "",
                              "start": str(start) if start is not None else "",
                              "end": str(end) if end is not None else "",
                              "why": str(why or ""), "rule": str(rule or "")}


def top_line(ctx: ui.Context, ev, why: str, rule: str = "") -> str:
    """The pop-up's top line, what it was opened to fix: "⚠︎ Conflict: too many programs in the 10:30 AM block"
    (ⓘ Check when the rule's hit on this booking is only a check; a `why` that brings its own mark keeps it). ""
    with no `why`."""
    why = str(why or "").strip()
    if not why:
        return ""
    if why.startswith(("⚠", "ⓘ")):
        return assign.full_stop(why)
    v = ctx.violations
    sev = set()
    if rule and v is not None and not v.empty:
        eid = str(_d(ev)["event_id"])
        on = v[(v["rule_id"] == rule) & v["event_ids"].map(lambda ids: eid in [str(i) for i in (ids or ())])]
        sev = set(on["severity"])
    mark, kind = ("ⓘ", "Check") if sev and "conflict" not in sev and "check" in sev else ("⚠︎", "Conflict")
    return f"{mark} {kind}: {assign.full_stop(why)}"


def close_edit() -> None:
    asked = st.session_state.pop(EDIT, None)
    if asked:
        _forget_widgets(asked.get("event_id", ""))
        ui.bump("cal")  # a card dragged and not saved goes back where it was
    assign.forget_said()


def _drop_time(asked: dict, ev) -> tuple[pd.Timestamp, pd.Timestamp]:
    e = _d(ev)
    try:
        if asked.get("start") and asked.get("end"):
            s, t = pd.Timestamp(asked["start"]), pd.Timestamp(asked["end"])
            s = s.tz_localize(None) if s.tzinfo is not None else s
            t = t.tz_localize(None) if t.tzinfo is not None else t
            if t > s:
                return s, t
    except (TypeError, ValueError):
        pass
    return pd.Timestamp(e["start"]), pd.Timestamp(e["end"])


def draw(ctx: ui.Context, asked: dict) -> None:
    eid = asked["event_id"]
    ev = ctx.by_id.get(eid)
    where = f"{ui.wkey('eddlg', eid)}{assign.SAID}"
    if ev is None:
        st.info("This booking isn't in the current snapshot any more.")
        return
    ui.subsection(ui.title_words(ev, ctx))  # the program in words ("Pickleball · Q.G."), as Details' heading says it
    if not can_change(ctx, ev):
        show_said(ctx, where)
        st.markdown("<p class='rb-ed-text'>This booking can't be changed here: it's over, cancelled, time off or "
                    "a closure.</p>", unsafe_allow_html=True)
        return
    top = top_line(ctx, ev, asked.get("why", ""), asked.get("rule", ""))
    if top:  # what it was opened to fix, first
        st.markdown(f"<p class='rb-ed-top'>{html.escape(ui.keep_together(top))}</p>", unsafe_allow_html=True)
    st.caption("Changes are saved in Roundup only and show everywhere in Roundup at once. "
               + (copy_words(ev).replace(" too.", " yourself: Roundup never changes it.") if copy_words(ev) else ""))
    modes = fields_for(ev)
    phone = ui.is_phone()
    left, right = (st.container(), st.container()) if phone else st.columns([3, 2], gap="medium")
    values: dict = {}
    start0, end0 = _drop_time(asked, ev)
    duty = is_duty(ev)
    person = None
    with left:
        if duty:
            k = wkey(eid, "dlg", "title")
            if k not in st.session_state:
                st.session_state[k] = str(ev["title"])
            values["title"] = st.text_input("Title", key=k, max_chars=80)
            kinds = list(rstore.DUTY_KINDS)
            row = assign.duty_row(ctx.store, eid) or {}
            k = wkey(eid, "dlg", "kind")
            if k not in st.session_state:
                st.session_state[k] = row.get("kind") if row.get("kind") in kinds else kinds[-1]
            values["duty_kind"] = st.selectbox("Kind", kinds, key=k, format_func=rstore.DUTY_KINDS.get)
        else:
            text_line("What", ui.title_words(ev, ctx), f"The title is set in {ui.source_name(ev.get('source'))}.")
        # When
        if modes["when"] == EDITS:
            values["when"] = when_control(ev, eid, start0, end0, "dlg")
        else:
            text_line("When", ui.when_text(ev), f"Set in {ui.source_name(ev.get('source'))}.")
        if duty:
            k = wkey(eid, "dlg", "place")
            if k not in st.session_state:
                st.session_state[k] = str(ev.get("location") or "")
            values["place"] = st.text_input("Place", key=k, max_chars=80)
            person = duty_person_control(ctx, ev, eid, "dlg")
        else:
            for field in ("staff", "where", "vehicles", "equipment"):
                label = {"staff": people.teach_word(ev.get("event_type")), "where": "Rooms", "vehicles": "Vehicles",
                         "equipment": "Horses" if equipment_kind(ev) == "horse" else "Equipment"}[field]
                if modes[field] == EDITS:
                    values[field] = list_control(ctx, ev, field, eid, "dlg")
                else:
                    shown = [ui.name_or_someone(ctx, s) if field == "staff" else ctx.resource_name(s)
                             for s in current(ctx, ev, field)]
                    if shown or modes[field] == REQUEST:
                        text_line(label, ", ".join(shown) or "None listed", f"Set in {ui.source_name(ev['source'])}.")
                        if modes[field] == REQUEST:
                            request_line(ctx, ev, field)
            if modes["volunteers"] == EDITS and ctx.can("volunteer_needs"):
                values["volunteers"] = volunteers_control(ev, eid, "dlg")
            if not str(ev.get("source")) in ("portal", "group_estimates") and pd.notna(ev.get("capacity")):
                text_line("Signed up", f"{int(ev['booked']) if pd.notna(ev.get('booked')) else '?'} of "
                                       f"{int(ev['capacity'])}", f"Set in {ui.source_name(ev['source'])}.")
            if pd.notna(ev.get("capacity")) and str(ev.get("source")) in ("portal", "group_estimates"):
                text_line("Signed up", f"{int(ev['booked']) if pd.notna(ev.get('booked')) else '?'} of "
                                       f"{int(ev['capacity'])}", "Set in Salesforce.")
                request_line(ctx, ev, "capacity")
        rows = [] if duty else rows_for(ctx, ev, values)
        found = judged_part(ctx, ev, rows) if not duty else {"conflict": False}
    with right:
        when = values.get("when") or (start0, end0)
        prop = assistant.Proposed(pd.Timestamp(when[0]), pd.Timestamp(when[1]), str(ev["title"]), eid,
                                  str(ev.get("event_type") or ""))
        staff_ids = values.get("staff") if values.get("staff") is not None else current(ctx, ev, "staff")
        if duty:
            staff_ids = [person] if person else []
        resources = [(kind_of(ev, f), rid) for f in ("where", "vehicles", "equipment")
                     for rid in (values.get(f) if values.get(f) is not None else
                                 ([] if duty else current(ctx, ev, f)))]
        assistant_panel(ctx, ev, prop, [s for s in staff_ids if s], resources, rule=asked.get("rule", ""),
                        rows=rows, times=modes["when"] == EDITS)
    # The footer after both columns, so it stays on screen at the pop-up's bottom however long they are.
    footer(ctx, ev, rows, where, cancel=close_edit,
           duty=(duty_values(ctx, ev, values), person) if duty else None, conflict=bool(found["conflict"]))


@st.dialog("Change this booking", width="large", on_dismiss=close_edit)
def dialog(ctx: ui.Context, asked: dict) -> None:
    ctx = ui.fresh(ctx)  # after a save here, the pop-up shows the schedule with it in
    if not st.session_state.get(EDIT):
        st.rerun()  # it was closed (Cancel): show the page
    draw(ctx, asked)
