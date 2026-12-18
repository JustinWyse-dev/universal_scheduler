"""Conflicts: where conflicts are decided, bottom line up front.

Top to bottom: the bottom line (how many conflicts need a decision, which to fix first), the dates and
filters with the counts, then one card per rule hit that leads with what to do, by when and who decides.
Each card shows the bookings involved ("Fix it" opens the Assign pop-up with the person or resource in
the conflict already picked to be replaced), ready-made fixes worked out from Roundup's own data ("Ways
to fix it": one click adds the fix as a draft, roundup/fixes.py), and the review buttons: I'm on it, Not
a problem, Approve as an exception, Reopen. A review that saw the hit otherwise (other bookings, times or
numbers) no longer stands: the card says "Changed since it was reviewed" and it counts again. A hit left only
because a published move hasn't reached a copy of the booking in another system, and gone once that copy has
the new time too, is in hand, and its card says what's left to change there (fixes.mark_waiting). A move
that helps but doesn't settle it leaves it to review. The Rules tab changes the rules themselves and lists the
standing exceptions. Who may press what is narrow, and decided in roundup/rulesettings.py: the role that
runs what a rule is about (the catalog's exception approver; a program manager on its own programs).

Every change goes through the store (rights checked, kept in the change log). Nothing here writes to
Outlook or Salesforce: fixes are Roundup drafts until someone publishes them on Assignments.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import catalog, fixes, icons, needs, planning, reconcile, rules, rulesettings, todo, ui
from .. import config as C
from ..store import NOTE_MAX, NotAllowed
from . import assign

PAGE = "conflicts"
# Typographic marks, drawn as text (never emoji): a conflict, a check, settled, someone has it in hand.
WARN, INFO, OK, HALF = "⚠︎", "ⓘ", "✔︎", "◐"
SHOW = ("To review", "In hand", "Checks", "Allowed", "Not a problem")
SHOW_HELP = ("To review: conflicts nobody has picked up yet. In hand: someone said they're on it (still counted). "
             "Checks: softer, worth a look. Allowed: exceptions a role approved, or ones the rules catalog "
             "allows. Not a problem: someone looked and said so (counted nowhere).")
NOTES = "Everyone who uses Roundup sees notes. Never write health or personal reasons."
CARDS = 40          # cards drawn at first; "Show more" adds as many again
FIX_CACHE = "_rb_fix_options"
FIX_FIRST = 5


# ---------------------------------------------------------------------------
# What a hit is about, in words
# ---------------------------------------------------------------------------
def _when(v: dict) -> str:
    """"Wed Dec 9", or "Week of Mon Dec 7" for the rules that judge a whole week."""
    day = f"{v['date']:%a %b} {v['date'].day}"
    return f"Week of {day}" if v.get("rule_id") in rules.WEEKLY_RULES else day


def _events_of(v: dict, ctx: ui.Context) -> list[dict]:
    """The hit's bookings, soonest first."""
    found = [ctx.by_id[i] for i in v["event_ids"] if i in ctx.by_id]
    return sorted(found, key=lambda e: e["start"])


def _approver(rule_id: str) -> str:
    r = catalog.rule(rule_id)
    return r.exception_approver if r else ""


def _departments(v: dict, ctx: ui.Context) -> list[str]:
    """The programs a hit is about: its bookings' departments, and for a rule about people the person's
    own program too (its manager answers for them)."""
    depts = [e.get("department") for e in _events_of(v, ctx)]
    if v["rule_id"] in rules.STAFF_RULES:
        staff = ctx.snap.staff
        depts += list(staff.loc[staff["name"] == v["subject"], "department"])
    return [d for d in dict.fromkeys(depts) if d and d != C.UNASSIGNED]


def _programs(v: dict, ctx: ui.Context) -> str:
    depts = _departments(v, ctx)
    return ui.programs_phrase(depts) if depts else ""


def _next_unstarted(v: dict, ctx: ui.Context, today: date, now: datetime) -> tuple[datetime, bool]:
    """A weekly hit's last chance once its week has started: the person's next booking that week that hasn't
    started yet (rules.decide_by goes by dates, so its "next booking" can be one that began earlier today), or
    the week's Sunday. (When it was planned, a time of day.)"""
    sunday = rules.week_start(pd.Timestamp(v["date"]).date()) + timedelta(days=6)
    name, staff = str(v.get("subject") or ""), ctx.snap.staff
    ids = set(staff.loc[staff["name"] == name, "staff_id"]) if staff is not None and not staff.empty else set()
    # Only the person's own bookings, and only those still ahead (the person's first, then the clock: quick).
    later = {k: e for k, e in ctx.by_id.items()
             if ids & set(e.get("staff") or ()) and pd.Timestamp(e["start"]) > now}
    nxt = rules._next_work(name, later, staff, today, sunday)
    return (nxt, True) if nxt is not None else (datetime.combine(sunday, datetime.min.time()), False)


def _due(v: dict, ctx: ui.Context, today: date, now: datetime | None = None) -> tuple[datetime, str, bool]:
    """(when it has to be settled, that in words, whether that's already passed). A time of day has passed
    once `now` is past it (a lesson at 9:00 AM is overdue at 10:00 the same day); a day, once it's over. A
    weekly rule's hit (hours, days off) is due at the person's next booking that hasn't started yet."""
    d = rules.decide_by(v, ctx.by_id, today, ctx.snap.staff)
    timed = rules.has_time(v, ctx.by_id, today, ctx.snap.staff)
    if timed and now is not None and d < now and v["rule_id"] in rules.WEEKLY_RULES:
        d, timed = _next_unstarted(v, ctx, today, now)
    text = f"{d:%a %b} {d.day}" + (f", {rules.fmt_time(d)}" if timed else "")
    return d, text, (d < now) if timed and now is not None else d.date() < today


def _bucket(v: dict) -> str:
    if v["severity"] == "approved":
        return "Allowed"
    if v["severity"] == "cleared":
        return "Not a problem"
    if v.get("review_state") in ("in_hand", fixes.WAITING):
        return "In hand"
    return "Checks" if v["severity"] == "check" else "To review"


def _span_words(span) -> str:
    """'Thu Dec 17, 1:00 PM–2:15 PM'."""
    start, end = span
    return f"{start:%a %b} {start.day}, {rules.fmt_range(start, end)}"


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _waiting_head(w: dict) -> str:
    """The one thing left when a published move hasn't reached a copy of the booking in another system."""
    return f"Move “{w['title']}” to {_span_words(w['to'])} in {ui.source_name(w['source'])} too"


_VERBS = {"Move", "Find", "Check", "Pick", "Give", "Cut", "Use", "Ask", "Add", "Book", "Keep", "Split", "Swap",
          "Change", "Confirm", "Shift"}


def _mid_sentence(text: str) -> str:
    """An imperative headline after a colon: its verb in lower case ("move one of …")."""
    first = text.split(" ", 1)[0]
    return text[0].lower() + text[1:] if first in _VERBS else text


def _items(all_v: pd.DataFrame, ctx: ui.Context, first: date, last: date, today: date,
           now: datetime | None = None) -> list[dict]:
    """Hits in the dates, each with its bucket, headline and decide-by, soonest decide-by first, conflicts
    before checks, then the most urgent rule."""
    if all_v.empty:
        return []
    v = all_v
    # A weekly rule's hit is dated on its Monday: keep it while any day of that week is in the range,
    # so this week's hours and days off still show when the range starts mid-week.
    weekly = v["rule_id"].isin(rules.WEEKLY_RULES)
    reach = v["date"].where(~weekly, v["date"].apply(lambda d: d + timedelta(days=6)))
    v = v[(reach >= first) & (v["date"] <= last)]
    waits = v["review_state"].eq(fixes.WAITING).any() if "review_state" in v.columns else False
    copies = fixes.stale_copies(ctx.snap.events, fixes.published_moves(ctx.snap.events, ctx.plans)) if waits else {}
    out = []
    for r in v.to_dict("records"):
        r["bucket"] = _bucket(r)
        r["head"] = rules.headline(r, ctx.by_id)
        # A move published in Roundup that a copy in another system hasn't caught up with: say what's left.
        r["waiting"] = fixes.waiting_on(r, ctx.snap.events, ctx.plans, copies=copies) \
            if r.get("review_state") == fixes.WAITING else None
        if r["waiting"]:
            r["head"] = _waiting_head(r["waiting"])
        r["due"], r["due_text"], r["overdue"] = _due(r, ctx, today, now)
        r["anchor"] = f"rb-c-{ui.wkey(r['key'])}"
        out.append(r)
    urgency = {rid: i for i, rid in enumerate(rules.RULE_URGENCY)}
    rank = {"conflict": 0, "check": 1, "cleared": 2, "approved": 3}
    return sorted(out, key=lambda r: (r["due"], rank.get(r["severity"], 4), urgency.get(r["rule_id"], 99), r["key"]))


def _due_words(r: dict, lead: str = "Decide by") -> str:
    return f"Decide now (due {r['due_text']})" if r["overdue"] else f"{lead} {r['due_text']}"


# ---------------------------------------------------------------------------
# The bottom line
# ---------------------------------------------------------------------------
def _span(first: date, last: date) -> str:
    """'from Dec 16 to Jan 12' (the menu's count covers every date; this says which ones are meant)."""
    return f"from {first:%b} {first.day} to {last:%b} {last.day}"


def _bluf(items: list[dict], counts: dict[str, int], drawn: set[str], ctx: ui.Context, first: date,
          last: date) -> None:
    """Drawn in the box at the top of the page (key rb_bluf): one bold sentence, then "Fix first"."""
    to_review = [r for r in items if r["bucket"] == "To review"]
    held = counts["In hand"]
    if not to_review:
        line = f"Nothing needs a decision {_span(first, last)}."
        if held:
            line = (f"Nothing new needs a decision {_span(first, last)}. {ui.plural(held, 'conflict')} "
                    f"{'is' if held == 1 else 'are'} in hand.")
        st.markdown(f"<p class='rb-bluf-line rb-bluf-ok'>{OK} {html.escape(line)}</p>", unsafe_allow_html=True)
        return
    n, top = len(to_review), to_review[0]
    start = f"{top['due_text']} (already due)" if top["overdue"] else top["due_text"]
    line = (f"{ui.plural(n, 'conflict')} need{'s' if n == 1 else ''} a decision {_span(first, last)}."
            + (f" {held} more {'is' if held == 1 else 'are'} in hand." if held else "")
            + f" Start with {start}: {_mid_sentence(top['head'])}.")
    st.markdown(f"<p class='rb-bluf-line'>{WARN} {html.escape(line)}</p>", unsafe_allow_html=True)
    ui.section("Fix first")
    rows = []
    for r in to_review[:FIX_FIRST]:
        when = f"{r['due_text']} (already due)" if r["overdue"] else r["due_text"]
        what = f"{html.escape(when)}: {html.escape(r['head'])}"
        lead = f"<a href='#{r['anchor']}'>{what}</a>" if r["key"] in drawn else f"<strong>{what}</strong>"
        about = " · ".join(x for x in (_programs(r, ctx), f"Decided by: {_approver(r['rule_id'])}"
                                       if _approver(r["rule_id"]) else "") if x)
        rows.append(f"<li>{lead}<span class='rb-muted'>{' · ' + html.escape(about) if about else ''}</span></li>")
    more = f"<p class='rb-muted rb-bluf-more'>And {n - FIX_FIRST} more below.</p>" if n > FIX_FIRST else ""
    st.markdown(f"<ol class='rb-bluf-list'>{''.join(rows)}</ol>{more}", unsafe_allow_html=True)


def _counts_caption(first: date, last: date, picked: list[str]) -> str:
    """What the tiles count, in words: the dates, and every rule or only the ones picked."""
    rules_words = (f"only {picked[0]}" if len(picked) == 1 else f"only the {len(picked)} rules picked") \
        if picked else "every rule"
    return f"The counts above: {_span(first, last)}, {rules_words}."


def _counts_html(counts: dict[str, int]) -> str:
    tiles = []
    for name in SHOW:
        n = counts[name]
        cls = ("rb-kpi rb-kpi-alert" if n else "rb-kpi rb-kpi-ok") if name == "To review" else "rb-kpi"
        mark = (f"{WARN} " if n else f"{OK} ") if name == "To review" else ""
        tiles.append(f"<div class='{cls}'><span class='rb-kpi-n'>{n}</span>"
                     f"<span class='rb-kpi-label'>{mark}{html.escape(name)}</span></div>")
    return f"<div class='rb-kpis'>{''.join(tiles)}</div>"


# ---------------------------------------------------------------------------
# One card
# ---------------------------------------------------------------------------
def _fix_kind(rule_id: str) -> str:
    """Which part of the Assign pop-up "Fix it" opens on."""
    if rule_id in rules.STAFF_RULES:
        return "staff"
    if rule_id == "vehicle_double_booked":
        return "vehicle"
    if rule_id == "room_double_booked":
        return "room"
    return "horse" if rule_id.startswith("horse_") else ""


def _replaces(v: dict, ev: dict, kind: str, ctx: ui.Context) -> str:
    """The person or resource in the conflict, as the event lists it (the pop-up's "Instead of")."""
    if kind == "staff":
        sid = fixes.person_id(v["subject"], ev, ctx.snap.staff)
        return sid if sid and sid in (ev.get("staff") or []) else ""
    if kind == "horse":
        return v["subject"] if v["subject"] in (ev.get("equipment") or []) else ""
    column = planning.KIND_COLUMN.get(kind)
    if not column:
        return ""
    lookup = rules.resource_lookup(ctx.snap.resources)
    rid = lookup.get(v["subject"], v["subject"])
    return next((t for t in ev.get(column) or [] if lookup.get(t, t) == rid), "")


def _fix_it(event_id: str, kind: str, replaces: str) -> None:
    ui._close_details()  # one pop-up at a time
    assign._open_assign(event_id, kind, replaces)


def _evidence(v: dict, ctx: ui.Context, h: str) -> None:
    kind = _fix_kind(v["rule_id"]) if v["severity"] in ("conflict", "check") else ""
    for ev in _events_of(v, ctx):
        eid = ev["event_id"]
        c1, c2 = st.columns([4, 2.4], vertical_alignment="center", gap="small")
        c1.markdown(ui.event_line(ev, ctx) + f"<div class='rb-muted' style='font-size:.82rem'>"
                    f"{html.escape(ui.source_label(ev))}</div>", unsafe_allow_html=True)
        with c2.container(horizontal=True, gap="small"):
            if kind and ctx.can("assignments") and ev.get("event_type") != "time off":
                k = ui.wkey("fixit", h, eid)
                st.button("Fix it", key=k, icon=":material/build:", on_click=_fix_it,
                          args=(eid, kind, _replaces(v, ev, kind, ctx)),
                          help="Opens Assign with the one in this conflict picked to be replaced: pick who or "
                               "what takes over and add it as a draft.")
                ui.name_button(k, f"Fix it: {ev['title']}")
            k = ui.wkey("det", h, eid)
            st.button("Details", key=k, on_click=ui.open_details, args=([eid], PAGE), icon=":material/open_in_new:",
                      type="tertiary", help=f"Everything about “{ev['title']}”, and who needs to know")
            ui.name_button(k, f"Details: {ev['title']}")
            if ev.get("web_link"):
                where = "Outlook" if ev["source"] == "outlook" else "Salesforce"
                k = ui.wkey("src", h, eid)
                st.link_button(f"Open in {where}", ev["web_link"], key=k, type="tertiary",
                               help=f"Open “{ev['title']}” in {where}")
                ui.name_button(k, f"Open {ev['title']} in {where}")


def _cached(ctx: ui.Context, ident: tuple, work):
    """Fixes take a second or two to judge: keep them until anything they read changes."""
    stamp = (*ident, ctx.store.version() if ctx.store is not None else 0, str(ctx.snap.refreshed_at),
             ctx.view.role, catalog.overrides_key())
    cache = st.session_state.setdefault(FIX_CACHE, {})
    if stamp not in cache:
        with st.spinner("Working out fixes from who and what is free…"):
            cache[stamp] = work()
        while len(cache) > 40:
            cache.pop(next(iter(cache)))
    return cache[stamp]


def _apply(ctx: ui.Context, f: fixes.Fix, why: str) -> None:
    """Add a fix's rows as drafts, the same way the Assign pop-up does."""
    role = ctx.view.role
    try:
        for row in f.rows:
            ev = ctx.by_id.get(row["event_id"])
            title = ev["title"] if ev is not None else row["event_id"]
            ctx.store.add("assignments", role, f"Draft from Conflicts ({why}): {f.label} on {title}",
                          created_by_role=role, status="draft", **row)
    except NotAllowed as e:
        st.error(str(e))
        return
    assign.done(f.done)


def _ways(found: list[fixes.Fix], words: str, ctx: ui.Context, key: str, why: str) -> None:
    """The ready-made fixes, best first: a button each, what it changes and what it would break."""
    if not found:
        st.markdown(f"<div class='rb-attn rb-attn-check'><span class='rb-kind'>{INFO} No ready-made fix.</span> "
                    f"{html.escape(words)}</div>", unsafe_allow_html=True)
        return
    can = ctx.can("assignments") and ctx.store is not None
    st.caption("Worked out from what Roundup holds: who's free and qualified, hours, days off, vehicles, rooms, "
               "horses and time blocks. Each one adds a draft in Roundup only; publish it from Assignments.")
    if not can:
        st.caption(f"Viewing as {ctx.view.role}: a program manager adds these as drafts.")
    for i, f in enumerate(found):
        best = i == 0 and f.solves and not f.breaks
        k = f"fix-{key}-{i}"
        clicked = st.button(f.label, key=k, type="primary" if best else "secondary", icon=":material/add_task:",
                            disabled=not can, help="Adds this as a draft. Nothing changes in Outlook or Salesforce.")
        ui.name_button(k, f"{f.label}: {why}")
        if f.breaks:
            sort = "a conflict" if f.breaks_conflict else "a check"
            breaks = f"{WARN if f.breaks_conflict else INFO} What it would break: {', '.join(f.breaks)} ({sort})."
        else:
            breaks = f"{OK} What it would break: nothing."
        partial = "" if f.solves else f" {INFO} It helps, but doesn't settle this on its own."
        st.markdown(f"<div class='rb-way{' rb-way-best' if best else ''}'>{html.escape(f.changes)}"
                    f"<span class='rb-way-breaks'>{html.escape(breaks + partial)}</span></div>",
                    unsafe_allow_html=True)
        if clicked:
            _apply(ctx, f, why)


def _sees_fixes(ctx: ui.Context) -> bool:
    """Ready-made fixes weigh colleagues' hours and usual days: only for a role that plans (and Leadership)."""
    return ctx.can("assignments") or ctx.view.role == rulesettings.LEADERSHIP


def _ways_to_fix(v: dict, ctx: ui.Context, h: str) -> None:
    if not _sees_fixes(ctx):
        return
    box = st.expander("Ways to fix it", icon=":material/auto_fix_high:", key=f"ways-{h}", on_change="rerun")
    with box:
        if not box.open:
            return  # worked out only when someone opens it
        found, words = _cached(ctx, ("hit", v["key"]), lambda: fixes.options(
            v, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, today=ui.today(ctx)))
        _ways(found, words, ctx, h, v["rule"])


def _review_line(v: dict) -> str:
    state = v.get("review_state") or ""
    if not state:
        return ""
    if state == fixes.WAITING:
        w = v.get("waiting")
        if not w:
            return (f"<div class='rb-note'>{icons.icon('waiting')}<span><strong>Waiting:</strong> a move published "
                    "in Roundup hasn't reached every copy of this booking yet.</span></div>")
        where = ui.source_name(w["source"])
        return (f"<div class='rb-note'>{icons.icon('waiting')}<span><strong>Waiting for {html.escape(where)}:"
                f"</strong> Roundup moved “{html.escape(w['title'])}” to {html.escape(_span_words(w['to']))} "
                f"(published). {html.escape(_cap(where))} still has it at the old time, so this stays listed, in "
                f"hand, until {html.escape(where)} has the new time too.</span></div>")
    at = _stamp(v.get("reviewed_at"))
    if state == rulesettings.CHANGED:
        # review_note is the review's state ("In hand", "Not a problem"), here in the middle of a sentence.
        was = " ".join(x for x in (f"marked {(v.get('review_note') or 'reviewed').lower()}",
                                   f"by {v['reviewed_by']}" if v.get("reviewed_by") else "") if x)
        return (f"<div class='rb-note'><span><strong>{WARN} Changed since it was reviewed:</strong> "
                f"{html.escape(was + (f', {at}' if at else ''))}. Its bookings, times or numbers are different "
                "now, so it counts again until someone looks at it.</span></div>")
    note = v.get("review_note") or ""
    head = f"{HALF} In hand" if state == "in_hand" else f"{OK} Not a problem"
    tail = " · ".join(x for x in (v.get("reviewed_by") or "", at, note) if x)
    return f"<div class='rb-note'><span><strong>{head}:</strong> {html.escape(tail)}</span></div>"


def _stamp(text) -> str:
    try:
        t = datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return ""
    return f"{t:%b} {t.day}, {rules.fmt_time(t)}"


def _approval_id(ctx: ui.Context, key: str) -> int | None:
    ok = ctx.plans.overrides if ctx.plans is not None else pd.DataFrame()
    if ok.empty:
        return None
    hit = ok[(ok["violation_key"] == key) & (ok["status"] == "active")]
    return int(hit.iloc[0]["id"]) if not hit.empty else None


def _scope(v: dict, ctx: ui.Context) -> dict:
    """What the rights checks need about a hit: its programs and the viewer's own (rulesettings.py)."""
    return {"departments": _departments(v, ctx), "mine": ctx.view.programs}


def _approve(ctx: ui.Context, v: dict) -> None:
    try:
        rulesettings.approve(ctx.store, ctx.view.role, v, **_scope(v, ctx))
    except NotAllowed as e:
        st.error(str(e))
        return
    assign.done(f"Approved as an exception: {v['rule']}. It stays listed under Allowed.")


def _withdraw(ctx: ui.Context, rid: int, v: dict) -> None:
    try:
        rulesettings.withdraw(ctx.store, ctx.view.role, rid, v, **_scope(v, ctx))
    except NotAllowed as e:
        st.error(str(e))
        return
    assign.done(f"Withdrawn: {v['rule']} counts as a conflict again.")


def _review(ctx: ui.Context, v: dict, state: str, reason: str, note: str) -> None:
    try:
        rulesettings.review(ctx.store, ctx.view.role, v, state, reason, note, **_scope(v, ctx))
    except NotAllowed as e:
        st.error(str(e))
        return
    if state == "in_hand":
        assign.done(f"In hand: {v['head']}. It still counts until it's fixed.")
    else:
        assign.done("Marked not a problem. It's under Show → Not a problem; Reopen brings it back.")


def _note(key: str, noted: bool, placeholder: str = "") -> str:
    """The optional note on a review, with its caution; none on a hit about people's time."""
    if not noted:
        st.caption("Hits about someone's time take no note, so a reason for time off is never written down.")
        return ""
    note = st.text_input("Note (optional)", key=key, max_chars=NOTE_MAX, placeholder=placeholder or None)
    st.caption(NOTES)
    return note


def _shared(ctx: ui.Context) -> str:
    """Sample data keeps one store for every visitor: say so wherever a decision is saved."""
    if ctx.snap.mode == "sample" and C.DEMO_STORE == "shared":
        return (" Everyone using the sample data sees it. Changes last until the sample data starts over (each "
                "night and whenever Roundup is updated).")
    return ""


def _reopen(ctx: ui.Context, v: dict, was: str) -> None:
    try:
        rulesettings.reopen(ctx.store, ctx.view.role, v, was, **_scope(v, ctx))
    except NotAllowed as e:
        st.error(str(e))
        return
    assign.done("Reopened: it's back under To review.")


def _actions(v: dict, ctx: ui.Context, h: str) -> None:
    """I'm on it, Not a problem, Approve as an exception, Reopen: each only for a role that may
    (rulesettings.py: the role that answers for the rule, on its own programs; see may_clear for the rest)."""
    if ctx.store is None:
        return
    role, rid, sev = ctx.view.role, v["rule_id"], v["severity"]
    scope = _scope(v, ctx)
    open_ = sev in ("conflict", "check")
    # A review that still stands ("changed": it saw the hit otherwise; "waiting": a published move is in hand).
    raw = v.get("review_state") or ""
    state = raw if raw in rulesettings.REVIEW_STATES else ""
    reasons = rulesettings.clear_reasons(role, rid, sev, **scope) if open_ else ()
    noted = rulesettings.takes_note(rid)
    with st.container(horizontal=True, gap="small", key=f"ccact-{h}"):
        if open_ and state != "in_hand" and raw != fixes.WAITING and rulesettings.may_take_on(role, rid, sev, **scope):
            with st.popover("I'm on it", icon=":material/pan_tool:"):
                note = _note(f"ioi-note-{h}", noted, "For example: asking the pool for cover")
                if st.button("Save", key=f"ioi-save-{h}", type="primary"):
                    _review(ctx, v, "in_hand", "", note)
        if reasons:
            with st.popover("Not a problem", icon=":material/thumb_up:"):
                why = st.radio("Why it's not a problem", reasons, index=None, key=f"nap-why-{h}")
                note = _note(f"nap-note-{h}", noted)
                st.caption("It stays listed under Show → Not a problem and counts nowhere." + _shared(ctx))
                if st.button("Save", key=f"nap-save-{h}", type="primary"):
                    if not why:
                        st.error("Pick why it's not a problem.")
                    else:
                        _review(ctx, v, "not_a_problem", why, note)
        if sev == "approved":
            rid_ = _approval_id(ctx, v["key"])
            if rid_ is not None and rulesettings.may_approve(role, rid, **scope):
                k = ui.wkey("unapprove", v["key"])
                if st.button("Withdraw the approval", key=k, icon=":material/undo:", type="tertiary"):
                    _withdraw(ctx, rid_, v)
                ui.name_button(k, f"Withdraw the approval: {v['rule']}, {_when(v)}")
        elif sev == "conflict" and rulesettings.may_approve(role, rid, **scope):
            k = ui.wkey("approve", v["key"])
            if st.button("Approve as an exception", key=k, icon=":material/verified:",
                         help="It stays listed, under Allowed, and stops counting as a conflict. The change log "
                              "keeps who approved it. Nothing changes in Outlook or Salesforce." + _shared(ctx)):
                _approve(ctx, v)
            ui.name_button(k, f"Approve as an exception: {v['rule']}, {_when(v)}")
        # A hit marked not a problem no longer says whether it was a conflict or a check: its rule does.
        was = sev if sev != "cleared" else catalog.state(rid)["severity"]
        if state and rulesettings.may_reopen(role, rid, was, v.get("reviewed_by") or "", **scope, state=state):
            k = f"reopen-{h}"
            if st.button("Reopen", key=k, icon=":material/undo:", type="tertiary",
                         help="Back under To review: the review is kept in the change log."):
                _reopen(ctx, v, was)
            ui.name_button(k, f"Reopen: {v['rule']}, {_when(v)}")


def _card(v: dict, ctx: ui.Context) -> None:
    h = v["anchor"].removeprefix("rb-c-")
    sev = v["severity"]
    tag = {"conflict": f"{WARN} Conflict", "check": f"{INFO} Check",
           "approved": f"{OK} Allowed" + (f" ({v['approved_by']})" if v.get("approved_by") else ""),
           "cleared": f"{OK} Not a problem"}.get(sev, sev)
    if v["request_only"] and sev == "conflict":
        tag = f"{WARN} Needs a request"
    waiting = v.get("waiting")
    if waiting:  # fixed in Roundup and published: not unsolved, only waiting for another system to catch up
        tag = f"{HALF} Waiting for {ui.source_name(waiting['source'])}"
    cls = "rb-check" if waiting else {"conflict": "rb-alert", "approved": "rb-ok",
                                      "cleared": "rb-ok"}.get(sev, "rb-check")
    approver = _approver(v["rule_id"])
    # A settled card (Allowed, Not a problem) has no "Decide by" and no order to act: it says what it was.
    settled = sev in ("approved", "cleared")
    meta = [] if settled else [f"<span>{icons.icon('time')}<b>{html.escape(_due_words(v))}</b></span>"]
    progs = _programs(v, ctx)
    if progs:
        meta.append(f"<span>{html.escape(progs)}</span>")
    if approver:
        meta.append(f"<span>{icons.icon('person')}Decided by: {html.escape(approver)}</span>")
    draft = bool(ctx.draft_ids & set(v["event_ids"]))
    with st.container(border=True, key=f"cc-{h}"):
        ui.anchor_marker(v["anchor"])  # where "Fix first" jumps to
        subject = str(v.get("subject") or "").strip()
        ui.subsection((f"{subject}: {v['rule']}" if subject else v["rule"]) if settled else v["head"],
                      style="rb-cc-title")
        st.markdown((f"<div class='rb-cc-meta'>{' '.join(meta)}</div>" if meta else "")
                    + f"<div class='{cls}'><strong>{tag} · {html.escape(v['rule'])}</strong>"
                    f"<span class='rb-muted'> · {html.escape(_when(v))}</span>"
                    + (f" {ui.status_badge('draft')}<span class='rb-muted'> a Roundup draft is involved</span>"
                       if draft else "")
                    + f"<br>{html.escape(v['message'])}</div>" + _review_line(v), unsafe_allow_html=True)
        rec = str(v.get("recommendation") or "").strip()
        if rec and not settled and not waiting and rec.rstrip(".") != v["head"]:
            st.markdown(f"**Suggested fix:** {ui._md(rec)}")
        if draft and ui.PAGES.get("assign") is not None:
            st.page_link(ui.PAGES["assign"], label="Review the draft on Assignments", icon=":material/edit_note:")
        if v["event_ids"]:
            _evidence(v, ctx, h)
        if sev in ("conflict", "check") and not waiting:
            _ways_to_fix(v, ctx, h)
        _actions(v, ctx, h)
        r = catalog.rule(v["rule_id"])
        if r is not None:
            st.markdown(f"<div class='rb-muted' style='font-size:.82rem'>Rule from: {html.escape(r.source)}"
                        + (" <span class='rb-badge'>Numbers to confirm</span>" if r.status != "confirmed" else "")
                        + "</div>", unsafe_allow_html=True)


def _cards(shown: list[dict], total: int, ctx: ui.Context, show: list[str]) -> None:
    ui.section(f"{', '.join(show)}: {ui.plural(total, 'item')}")
    if not total:
        if "To review" in show:
            st.markdown(f"<div class='rb-ok'>{OK} Nothing to review in these dates and this view.</div>",
                        unsafe_allow_html=True)
        else:
            st.info("Nothing here in these dates. Pick another Show choice above.")
        return
    by_rule = pd.Series([r["rule"] for r in shown]).value_counts() if shown else pd.Series(dtype=int)
    st.caption(" · ".join(f"{r}: {n}" for r, n in by_rule.items()))
    for v in shown:
        _card(v, ctx)
    if total > len(shown):
        st.caption(f"Showing {len(shown)} of {total}, soonest first. Narrow the dates or rules, or show more.")
        if st.button("Show more", key="conf_more", icon=":material/expand_more:"):
            st.session_state["conf_limit"] = st.session_state.get("conf_limit", CARDS) + CARDS
            st.rerun()


# ---------------------------------------------------------------------------
# Rules tab: turn a rule off, count it as a check, change its numbers
# ---------------------------------------------------------------------------
def _forget(rule_id: str) -> None:
    """The rule's inputs start again from the rule as it now runs."""
    prefix = f"rs-{rule_id}-"
    for k in [k for k in st.session_state if isinstance(k, str) and k.startswith(prefix)]:
        del st.session_state[k]


def _setting_input(rule_id: str, key: str, current, default, editable: bool):
    f = rulesettings.field(rule_id, key)
    k = f"rs-{rule_id}-{key}"
    told = f"NAC's default: {rulesettings.value_text(rule_id, key, default)}." + (f" {f.help}" if f.help else "")
    off = not editable
    if f.kind == "int":
        return int(st.number_input(f"{f.label} ({f.unit})" if f.unit else f.label, min_value=f.lo, max_value=f.hi,
                                   value=int(current), step=1, key=k, disabled=off, help=told))
    if f.kind == "range":
        c1, c2 = st.columns(2)
        lo = c1.number_input(f"{f.label}: at least ({f.unit})", min_value=f.lo, max_value=f.hi,
                             value=int(current[0]), step=1, key=f"{k}-lo", disabled=off, help=told)
        hi = c2.number_input(f"{f.label}: at most ({f.unit})", min_value=f.lo, max_value=f.hi,
                             value=int(current[1]), step=1, key=f"{k}-hi", disabled=off, help=told)
        return [int(lo), int(hi)]
    if f.kind == "per_season":
        st.markdown(f"<div class='rb-muted' style='font-size:.9rem'>{html.escape(f.label)} ({html.escape(f.unit)}) "
                    f"by season</div>", unsafe_allow_html=True)
        cols = st.columns(4)
        out = {}
        for i, season in enumerate(rulesettings.choices("seasons")):
            base = dict(default).get(season, f.lo)
            out[season] = int(cols[i % 4].number_input(season, min_value=f.lo, max_value=f.hi,
                                                       value=int(dict(current).get(season, base)), step=1,
                                                       key=f"{k}-{season}", disabled=off, help=told))
        return out
    if f.kind == "time":
        t = st.time_input(f.label, value=rulesettings.time_value(current), step=900, key=k, disabled=off, help=told)
        return f"{t:%H:%M}"
    if f.kind in ("programs", "seasons", "departments", "event_types"):
        options = rulesettings.choices(f.kind)
        return st.multiselect(f.label, options, default=[x for x in current if x in options], key=k, disabled=off,
                              format_func=lambda x, kind=f.kind: rulesettings.choice_label(kind, x), help=told)
    st.markdown(f"{html.escape(f.label)}: **{html.escape(rulesettings.value_text(rule_id, key, current))}**",
                unsafe_allow_html=True)
    return None


def _save_rule(ctx: ui.Context, r, enabled: bool, severity: str, values: dict, note: str) -> None:
    try:
        new = rulesettings.save(ctx.store, ctx.view.role, r.id, enabled=enabled, severity=severity,
                                settings={k: v for k, v in values.items() if v is not None}, note=note,
                                mine=ctx.view.programs)
    except NotAllowed as e:
        st.error(str(e))
        return
    _forget(r.id)
    # Its name with the numbers just saved ("Fewer than 3 days off"), not the catalog's.
    with catalog.using(rulesettings.overrides(planning.Plans.from_store(ctx.store))):
        name = rules.rule_name(r.id)
    assign.done(f"Saved: “{name}”. Every page uses it now." if new is not None else
                f"“{name}” is as NAC set it.")


def _reset_rule(ctx: ui.Context, r) -> None:
    try:
        rulesettings.reset(ctx.store, ctx.view.role, r.id, mine=ctx.view.programs)
    except NotAllowed as e:
        st.error(str(e))
        return
    _forget(r.id)
    assign.done(f"“{r.name}” is back to NAC's default.")


def _rule(ctx: ui.Context, r, entry: dict | None) -> None:
    state = catalog.state(r.id)
    words = "Off" if not state["enabled"] else rulesettings.SEVERITY_WORDS.get(state["severity"], state["severity"])
    # The rule's name with its numbers as changed here ("Fewer than 3 days off"), not the catalog's.
    label = f"{rules.rule_name(r.id)} · {words}" + (" · changed from NAC's default" if entry else "")
    box = st.expander(label, key=f"rs-x-{r.id}", on_change="rerun")
    with box:
        if not box.open:
            return
        editable = rulesettings.may_change(ctx.view.role, r, ctx.view.programs) and ctx.store is not None
        st.markdown(ui._md(r.description))
        if entry and entry.get("settings"):
            st.caption("This describes the rule as NAC set it. The change below says what is in effect now.")
        programs = "All programs" if "*" in r.programs else ", ".join(
            rulesettings.choice_label("programs", p) for p in r.programs)
        badge = " <span class='rb-badge'>Numbers to confirm</span>" if r.status != "confirmed" else ""
        st.markdown(f"<div class='rb-muted' style='font-size:.9rem'>Programs: {html.escape(programs)} · From: "
                    f"{html.escape(r.source)}{badge}<br>Who may change it: {html.escape(rulesettings.who_may_change(r))}"
                    f" · Exceptions approved by: {html.escape(r.exception_approver or 'Leadership')}</div>",
                    unsafe_allow_html=True)
        if entry:
            note = f": {entry['note']}" if entry.get("note") else ""
            st.markdown(f"<div class='rb-note'><span><strong>Changed {html.escape(rulesettings.when_text(entry['at']))} "
                        f"by {html.escape(entry['role'])}</strong>{html.escape(note)}<br>"
                        f"{html.escape(rulesettings.change_text(r.id, entry))}</span></div>", unsafe_allow_html=True)
        if r.id in rulesettings.FIXED:
            st.caption(rulesettings.FIXED[r.id])
            for key, value in r.settings.items():
                _setting_input(r.id, key, value, value, False)
            return
        if not editable:
            who = rulesettings.who_may_change(r)
            st.caption(f"Only {who[:1].lower() + who[1:] if who != 'Leadership' else who} can change this rule.")
        enabled = st.toggle("On: Roundup checks this rule", value=state["enabled"], key=f"rs-{r.id}-on",
                            disabled=not editable, help="Off: its hits disappear everywhere until it's on again.")
        sevs = list(rulesettings.SEVERITY_WORDS)
        severity = st.radio("Counts as", sevs, index=sevs.index(state["severity"]) if state["severity"] in sevs else 0,
                            format_func=rulesettings.SEVERITY_WORDS.get, horizontal=True, key=f"rs-{r.id}-sev",
                            disabled=not editable,
                            help="A conflict counts everywhere (Home, the Needs attention strip, this page). A check "
                                 f"is worth a look. NAC's default: {rulesettings.SEVERITY_WORDS.get(r.severity)}.")
        values = {key: _setting_input(r.id, key, state["settings"].get(key, default), default, editable)
                  for key, default in r.settings.items()}
        if not editable:
            return
        note = st.text_input("Why (optional)", key=f"rs-{r.id}-note", max_chars=NOTE_MAX,
                             placeholder="For example: agreed at the Dec scheduling meeting")
        st.caption(NOTES + " Every change is kept in the change log.")
        with st.container(horizontal=True, gap="small"):
            if st.button("Save", key=f"rs-{r.id}-save", type="primary", icon=":material/save:"):
                _save_rule(ctx, r, enabled, severity, values, note)
            if entry and st.button("Back to NAC's default", key=f"rs-{r.id}-reset", icon=":material/restart_alt:"):
                _reset_rule(ctx, r)


def _any_of(kinds) -> str:
    """"session, day group or camp"; "any booking" when the exception names no kind."""
    kinds = list(kinds)
    if len(kinds) < 2:
        return kinds[0] if kinds else "any booking"
    return ", ".join(kinds[:-1]) + " or " + kinds[-1]


def _standing_exceptions() -> None:
    """The double-bookings the rules catalog allows on purpose (read only: they change in the catalog)."""
    found = catalog.allowed()
    ui.section("Standing exceptions")
    st.caption("Double-bookings NAC allows on purpose. Roundup never flags these. They are changed in the rules "
               "catalog, not here.")
    if not found:
        st.markdown("None.")
        return
    rows = []
    for a in found:
        r = catalog.rule(a.rule)
        first, second = _any_of(a.first_types), _any_of(a.second_types)
        badge = " <span class='rb-badge'>To confirm</span>" if a.status != "confirmed" else ""
        rows.append(f"<li><strong>{html.escape(a.description)}</strong>{badge}<br><span class='rb-muted'>"
                    f"Rule: {html.escape(r.name if r else a.rule)} · A {html.escape(first)} with a "
                    f"{html.escape(second)} at the same time · Approved by: {html.escape(a.approver)}"
                    f" · From: {html.escape(a.source)}</span></li>")
    st.markdown(f"<ul class='rb-standing'>{''.join(rows)}</ul>", unsafe_allow_html=True)


def _rules_tab(ctx: ui.Context) -> None:
    changed = rulesettings.overrides(ctx.plans)
    st.caption("NAC's rules as Roundup checks them. Each rule is changed by the role that approves its "
               "exceptions: a program manager for its own programs, Leadership for hours and days off, Lodge & "
               "operations for vehicles and rooms, the volunteer team for volunteers. A change applies on every "
               "page at once, and the change log keeps who made it.")
    if ctx.snap.mode == "sample" and C.DEMO_STORE == "shared":
        st.markdown(f"<div class='rb-note'>{icons.icon('info')}<span>Changes here apply to everyone using the "
                    "sample data. Changes last until the sample data starts over (each night and whenever Roundup "
                    "is updated).</span></div>", unsafe_allow_html=True)
    if changed:
        rows = []
        for rid, entry in changed.items():
            r = catalog.rule(rid)
            if r is None:
                continue
            note = f": {entry['note']}" if entry.get("note") else ""
            rows.append(f"<li><strong>{html.escape(rules.rule_name(rid))}</strong>: "
                        f"{html.escape(rulesettings.change_text(rid, entry))}"
                        f" <span class='rb-muted'>· changed {html.escape(rulesettings.when_text(entry['at']))} by "
                        f"{html.escape(entry['role'])}{html.escape(note)}</span></li>")
        st.markdown(f"<div class='rb-summary'><strong>{ui.plural(len(rows), 'rule')} changed from NAC's defaults"
                    f"</strong><ul>{''.join(rows)}</ul></div>", unsafe_allow_html=True)
    else:
        st.markdown(f"<div class='rb-ok'>{OK} Every rule is as NAC set it.</div>", unsafe_allow_html=True)
    if not (ctx.can("rules") and ctx.store is not None):
        st.info(f"Viewing as {ctx.view.role}: you can read the rules but not change them.")
    for group, ids in rulesettings.GROUPS.items():
        ui.section(group)
        for rid in ids:
            r = catalog.rule(rid)
            if r is not None:
                _rule(ctx, r, changed.get(rid))
    _standing_exceptions()


# ---------------------------------------------------------------------------
# The other tabs
# ---------------------------------------------------------------------------
def _pending(ctx: ui.Context, first, last, estimates: bool = False) -> pd.DataFrame:
    """Holds, requests and drafts (and, if asked, Salesforce group estimates) in the range."""
    ev = ui.in_range(ctx.events, first, last)
    wanted = [s for s in C.PENDING_STATUSES if estimates or s != "estimate"]
    return ev[ev["status"].isin(wanted)].sort_values("start")


def agenda_markdown(ctx: ui.Context, items: list[dict], pending: pd.DataFrame, attention: pd.DataFrame,
                    first, last, include_checks: bool) -> str:
    lines = [f"# Scheduling meeting agenda: {first:%b} {first.day} – {last:%b} {last.day}, {last:%Y}", "",
             f"Generated {datetime.now():%b %d, %Y %I:%M %p} from {C.APP_NAME} "
             f"(data as of {ui.fmt_stamp(ctx.snap.refreshed_at)}; view: {ctx.view.label}).", ""]
    conflicts = [r for r in items if r["severity"] == "conflict"]
    lines += [f"## 1. Conflicts to resolve ({len(conflicts)})", ""]
    for r in conflicts:
        who = _approver(r["rule_id"])
        held = f" *In hand: {r['reviewed_by']}.*" if r.get("review_state") == "in_hand" else ""
        if r.get("waiting"):
            held = f" *Moved in Roundup; waiting for {ui.source_name(r['waiting']['source'])} to catch up.*"
        lines.append(f"- **{_due_words(r)} · {r['head']}** ({r['rule']}" + (f"; decided by {who}" if who else "")
                     + f"): {r['message']}{held}")
    if not conflicts:
        lines.append("- None.")
    lines += ["", f"## 2. Holds, requests and drafts awaiting a decision ({len(pending)})", ""]
    for e in pending.to_dict("records"):
        lines.append(f"- {ui.when_text(pd.Series(e))} · **{C.STATUSES[e['status']]['label']}** · {e['title']} "
                     f"({e['department']})")
    if pending.empty:
        lines.append("- None.")
    lines += ["", f"## 3. Needs attention ({len(attention)})", ""]
    for a in attention.to_dict("records"):
        lines.append(f"- {a['date']:%a %b} {a['date'].day} · {a['title']}: {a['reason']}")
    if attention.empty:
        lines.append("- None.")
    if include_checks:
        checks = [r for r in items if r["severity"] == "check"]
        lines += ["", f"## 4. Checks (worth a look, {len(checks)})", ""]
        lines += [f"- {_when(r)} · {r['rule']}: {r['message']}" for r in checks]
    lines += ["", "---", f"{C.ORG_NAME} · {C.FOOTER_LINE}"]
    return "\n".join(lines)


def _reconcile(ctx: ui.Context, found: pd.DataFrame) -> None:
    """Recreation's classes in Salesforce against the Adventure Schedule, both ways."""
    st.caption("Recreation sells classes in Salesforce and staffs them on the Adventure Schedule. Each class "
               "should be in both, at the same time. Ski lessons are matched on the Ski & Snowboard schedule, "
               "by half day. Day groups and individual lessons are booked other ways and aren't expected in "
               "Salesforce.")
    if found.empty:
        st.markdown(f"<div class='rb-ok'>{OK} Every Recreation class in Salesforce is on the Adventure Schedule, and "
                    "every session on the calendar is in Salesforce, in this range.</div>", unsafe_allow_html=True)
        return
    s = reconcile.summary(found)
    pills = [f'<span class="rb-stat rb-stat-alert"><b>{s["sf_only_booked"]}</b> with sign-ups and no staff planned</span>'
             if s["sf_only_booked"] else "",
             f'<span class="rb-stat"><b>{s["sf_only"]}</b> in Salesforce only</span>',
             f'<span class="rb-stat"><b>{s["cal_only"]}</b> on the calendar only</span>']
    st.markdown(f'<div class="rb-stats">{"".join(pills)}</div>', unsafe_allow_html=True)
    for i, r in enumerate(found.to_dict("records")):
        urgent = r["kind"] == reconcile.SF_ONLY and r["booked"]
        icon, cls = (WARN, "rb-attn") if urgent else (INFO, "rb-attn rb-attn-check")
        when = f"{r['start']:%a %b} {r['start'].day}, {rules.fmt_time(r['start'])}"
        c1, c2 = st.columns([6, 1.3], vertical_alignment="center", gap="small")
        c1.markdown(f"<div class='{cls}'><span class='rb-kind'>{icon} {html.escape(r['kind'])}:</span> "
                    f"{html.escape(r['title'])} · {html.escape(when)}. {html.escape(r['message'])}"
                    f"<span class='rb-fix'>Suggested fix: {html.escape(r['fix'])}</span></div>", unsafe_allow_html=True)
        key = ui.wkey("sfcal", r["event_id"], i)
        c2.button("Details", key=key, type="tertiary", icon=":material/open_in_new:",
                  on_click=ui.open_details, args=([r["event_id"]], PAGE, r["title"]))
        ui.name_button(key, f"Details: {r['title']}")


def _needs_person(ev: dict | None, ctx: ui.Context) -> bool:
    """A booking that still needs an instructor or staff, and isn't Salesforce's copy of a ski lesson (the
    ski sheet names its instructor)."""
    if ev is None or ev["event_id"] in ctx.ski_duplicates:
        return False
    return any(kind in ("instructor", "staff") for kind, _, _ in needs.needs_of(ev))


def _attention(ctx: ui.Context, attention: pd.DataFrame) -> None:
    ui.section("Needs attention")  # the h2 its "Ways to fix it" h3s sit under
    if attention.empty:
        st.info("Nothing is flagged as not staffed, overbooked or missing from the ski sheet in this range.")
        return
    st.caption("Open one to see the booking and, when it needs a person, who is free to add.")
    for i, a in enumerate(attention.to_dict("records")):
        ev = ctx.by_id.get(a["event_id"])
        key = ui.wkey("attn", a["event_id"], a["reason"], i)
        box = st.expander(f"{INFO} {a['date']:%a %b} {a['date'].day} · {a['title']}: {a['reason']}",
                          key=f"attn-{key}", on_change="rerun")
        with box:
            if not box.open or ev is None:
                continue
            if not _sees_fixes(ctx):
                st.caption("A program manager can add someone from here.")
            elif _needs_person(ev, ctx):
                ui.subsection("Ways to fix it")
                found = _cached(ctx, ("add", a["event_id"]), lambda ev=ev: fixes.judge_adds(
                    ev, fixes.add_options(ev, ctx.snap.events, ctx.snap.staff, ctx.plans), ctx.snap.events,
                    ctx.snap.staff, ctx.snap.resources, ctx.plans))
                _ways(found, fixes.NONE_WORDS["person"], ctx, key, a["title"])
            ui.event_detail(ctx.event(a["event_id"]), ctx, key=f"attn{i}")


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _keep_choices_valid(rule_names: list[str]) -> None:
    """Forget a remembered choice that isn't offered any more (older Show words, rules no longer hit)."""
    show = st.session_state.get("conf_show")
    if show is not None and any(s not in SHOW for s in show):
        del st.session_state["conf_show"]
    picked = st.session_state.get("conf_rules")
    if picked and any(p not in rule_names for p in picked):
        st.session_state["conf_rules"] = [p for p in picked if p in rule_names]


def render(ctx: ui.Context) -> None:
    st.title("Conflicts", anchor=False)
    ui.help_button(PAGE)
    assign.show_done()
    bluf = st.container(key="rb_bluf")  # the bottom line, filled in once the dates and filters are read
    all_v = ctx.scoped_violations
    rule_names = sorted(set(all_v["rule"])) if not all_v.empty else []
    _keep_choices_valid(rule_names)
    c = st.columns([2, 2.8, 2])
    with c[0]:
        first, last = ui.date_range_input("Dates", ctx, default_days=ui.CONFLICT_DAYS, key="conf_dates")
    show = c[1].segmented_control("Show", list(SHOW), selection_mode="multi", default=["To review"],
                                  key="conf_show", help=SHOW_HELP) or ["To review"]
    picked = c[2].multiselect("Rules", rule_names, key="conf_rules")
    st.caption("Fixes made here are drafts in Roundup until someone publishes them on Assignments. Nothing here "
               "changes Outlook or Salesforce.")

    today = ui.today(ctx)
    items = _items(all_v, ctx, first, last, today, todo.now_for(ctx.snap.mode, today))
    # The bottom line counts every rule (as the menu's badge does); the tiles follow the Rules picked too.
    counts = {name: sum(1 for r in items if r["bucket"] == name) for name in SHOW}
    in_rules = [r for r in items if not picked or r["rule"] in picked]
    wanted = [r for r in in_rules if r["bucket"] in show]
    shown = wanted[:st.session_state.get("conf_limit", CARDS)]
    with bluf:
        _bluf(items, counts, {r["key"] for r in shown}, ctx, first, last)
    st.markdown(_counts_html({name: sum(1 for r in in_rules if r["bucket"] == name) for name in SHOW}),
                unsafe_allow_html=True)
    st.caption(_counts_caption(first, last, picked))

    with_estimates = st.session_state.get("conf_estimates", False)
    pending = _pending(ctx, first, last, with_estimates)
    attention = ctx.attention[(ctx.attention["date"] >= first) & (ctx.attention["date"] <= last)]
    attention = attention[attention["event_id"].isin(ctx.events["event_id"])]
    found = reconcile.build(ctx.snap.events, (first, last))
    if not found.empty and ctx.view.role != "Leadership":
        found = found[found["event_id"].isin(ctx.events["event_id"])]
    n_rules = len(rulesettings.overrides(ctx.plans))
    tabs = st.tabs(["Conflicts & checks", f"Rules ({n_rules} changed)" if n_rules else "Rules",
                    f"Pending holds & requests ({len(pending)})" if len(pending) else "Pending holds & requests",
                    f"Needs attention ({len(attention)})" if len(attention) else "Needs attention",
                    f"Salesforce vs calendar ({len(found)})" if len(found) else "Salesforce vs calendar",
                    "Meeting agenda"])
    with tabs[0]:
        _cards(shown, len(wanted), ctx, show)
    with tabs[1]:
        _rules_tab(ctx)
    with tabs[2]:
        st.toggle("Include Salesforce group estimates", key="conf_estimates",
                  help="Future group opportunities from Salesforce (estimated from group size × days), not bookings.")
        if pending.empty:
            st.info("No holds, requests or drafts in this range.")
        else:
            st.caption("Booking priority: 1 sessions · 2 camps, community, overnight and adventure groups · "
                       "3 day groups · 4 individual lessons.")
            table = pd.DataFrame({
                "Status": pending["status"].map(ui.status_text),
                "When": pending.apply(ui.when_text, axis=1),
                "Title": pending["title"], "Department": pending["department"],
                "Priority": pending.apply(lambda e: rules.booking_priority(e) or "", axis=1).astype(str),
                "Source": pending.apply(ui.source_label, axis=1), "Link": pending["web_link"],
            })
            ui.event_table(table, pending["event_id"], "pending", PAGE, headings=pending["title"],
                           column_config={"Link": st.column_config.LinkColumn("Link", display_text="Open")})
            ui.downloads(pending, ctx, "pending", key="pending")
    with tabs[3]:
        _attention(ctx, attention)
    with tabs[4]:
        _reconcile(ctx, found)
    with tabs[5]:
        include_checks = st.checkbox("Include checks in the agenda", key="agenda_checks")
        agenda_items = [r for r in items if not picked or r["rule"] in picked]
        md = agenda_markdown(ctx, agenda_items, pending, attention, first, last, include_checks)
        st.download_button("Download agenda (.md)", md.encode("utf-8"),
                           file_name=f"scheduling-agenda-{first:%Y%m%d}.md", mime="text/markdown",
                           key="agenda_dl", on_click="ignore")
        with st.container(border=True):
            # On the page the agenda sits under the page's own title, so its headings move down a level.
            shown_md = "\n".join(("#" + line) if line.startswith("#") else line for line in md.splitlines())
            st.markdown(shown_md.replace("$", "\\$"))
    assign.assign_dialog_if_asked(ctx)
    ui.show_details(ctx, PAGE)
