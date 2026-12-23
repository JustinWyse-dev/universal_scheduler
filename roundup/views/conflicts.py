"""Conflicts: where conflicts are decided, bottom line up front.

Top to bottom: the bottom line (how many conflicts are yours to decide, which to fix first, and what waits on
another team: rulesettings.yours, the menu's count too), the dates and filters with the counts, then one card
per rule hit that leads with what to do, by when and who decides. A staff member's own hit about their hours is
said to them ("outside the hours you gave"); a rule NAC hasn't confirmed yet names no source on its cards.
Each card shows the bookings involved ("Fix it" opens the Assign pop-up, views/fill.py, with the person or
resource in the conflict already picked to be replaced and this hit's ready-made fixes first), ready-made fixes
worked out from Roundup's own data ("Ways to fix it": a program manager's Assign and publish or Save as a draft,
as the Assign form has them; Leadership's one click publishes it at once, store.AT_ONCE; a fix that breaks a
conflict itself only as a draft; roundup/fixes.py), and the review buttons: I'm on it, Not
a problem, Approve as an exception, Reopen. A review that saw the hit otherwise (other bookings, times or
numbers) no longer stands: the card says "Changed since it was reviewed" and it counts again. A hit left only
because a published move hasn't reached a copy of the booking in another system, and gone once that copy has
the new time too, is in hand, and its card says what's left to change there (fixes.mark_waiting). A move
that helps but doesn't settle it leaves it to review. The Rules tab changes the rules themselves and lists the
standing exceptions. Who may press what is narrow, and decided in roundup/rulesettings.py: the role that
runs what a rule is about (the catalog's exception approver; a program manager on its own programs).

Every change goes through the store (rights checked, kept in the change log). Nothing here writes to
Outlook or Salesforce: a fix is a Roundup draft until someone publishes it (Assign and publish here, or on
Assignments; Leadership's are published at once: its yes is the last word).
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import catalog, fixes, icons, needs, planning, reconcile, rules, rulesettings, skicover, todo, ui
from .. import config as C
from ..store import NOTE_MAX, NotAllowed, publishes_at_once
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
JUST = "_rb_conf_just"  # {hit key: what a click just did to it}: said on its card, or in its place once it left
VIEW = "_rb_conf_view"  # the dates and filters the cards were drawn with (a line about a click keeps to them)
JUST_MAX = 20


def _t(text) -> str:
    """Words for a card, escaped, that never split a time, a date or a name across lines ("12:45 PM",
    "Jan 11, 2027", "Harper C.", "Ski & Snowboard") nor start a line with "·" (ui.keep_together)."""
    return html.escape(ui.keep_together(str(text)))


# ---------------------------------------------------------------------------
# What a hit is about, in words
# ---------------------------------------------------------------------------
def _when(v: dict) -> str:
    """"Wed Dec 9", or "Week of Mon Dec 7" for the rules that judge a whole week."""
    day = f"{v['date']:%a %b} {v['date'].day}"
    return f"Week of {day}" if v.get("rule_id") in rules.WEEKLY_RULES else day


def _events_of(v: dict, ctx: ui.Context) -> list[dict]:
    """The hit's bookings, soonest first, each once: a Salesforce offering whose Outlook or sheet twin says who
    teaches it is that row (ui.Context.kept_ids), as on every other page."""
    kept = getattr(ctx, "kept_ids", None)
    ids = kept(v["event_ids"]) if kept is not None else v["event_ids"]
    found = [ctx.by_id[i] for i in ids if i in ctx.by_id]
    return sorted(found, key=lambda e: e["start"])


def _approver(rule_id: str) -> str:
    """Who decides the rule's hits ("Decided by"): the catalog's exception approver, and Leadership too for a
    program manager's rules (rulesettings.answers_for; the owner, Dec 21, 2026)."""
    who = rulesettings.decider(rule_id)
    return f"{who} or {rulesettings.LEADERSHIP}" if who == rulesettings.PROGRAM_MANAGER else who


def _departments(v: dict, ctx: ui.Context) -> list[str]:
    """The programs a hit is about (rulesettings.hit_departments)."""
    return rulesettings.hit_departments(v, ctx.by_id, ctx.snap.staff)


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


# A person's own hit about their hours, said to them (a staff member or volunteer looking at their own): the
# rule's words (rules.py) are for planners and speak about the person.
OWN_RULES = ("outside_availability",)
PERSONAL = ("Staff member", "Volunteer")


def _own(v: dict, ctx: ui.Context) -> bool:
    name = ctx.view.staff_name
    return (ctx.view.role in PERSONAL and bool(name) and v.get("rule_id") in OWN_RULES
            and str(v.get("subject") or "") == name)


def _to_you(v: dict, ctx: ui.Context) -> tuple[str, str]:
    """(heading, words) for a person's own hit, in the second person: "Check you can do “AR - Morning Group”",
    "This lesson is outside the hours you gave. Update your weekly hours on My availability or tell your
    program manager." """
    evs = _events_of(v, ctx)
    ev = evs[0] if evs else None
    title = f"“{rules._short_title(ev)}”" if ev is not None else "this booking"
    noun = "lesson" if ev is not None and ev.get("event_type") in C.PROGRAM_EVENT_TYPES else "booking"
    return (f"Check you can do {title}", f"This {noun} is outside the hours you gave. Update your weekly hours on "
                                         "My availability or tell your program manager.")


def _items(all_v: pd.DataFrame, ctx: ui.Context, first: date, last: date, today: date,
           now: datetime | None = None) -> list[dict]:
    """Hits in the dates, each with its bucket, headline, decide-by and whether it's yours to decide
    (rulesettings.yours), soonest decide-by first, conflicts before checks, then the most urgent rule."""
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
        # Said to the person it's about, never put in "message": a review's fingerprint reads that.
        r["to_you"] = ""
        if _own(r, ctx):
            r["head"], r["to_you"] = _to_you(r, ctx)
        r["due"], r["due_text"], r["overdue"] = _due(r, ctx, today, now)
        r["anchor"] = f"rb-c-{ui.wkey(r['key'])}"
        r["yours"] = rulesettings.yours(ctx.view.role, r, _departments(r, ctx), ctx.view.programs)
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


def _is_are(n: int) -> str:
    return "is" if n == 1 else "are"


def _decider_words(who: str, n: int, viewer: str) -> str:
    """The role `n` hits wait on, in words: "Leadership", "Lodge & operations", "the volunteer team", "a program
    manager" ("another program manager" to a program manager, whose own programs' hits are theirs)."""
    if who == rulesettings.PROGRAM_MANAGER:
        if viewer == rulesettings.PROGRAM_MANAGER:
            return "another program manager" if n == 1 else "other program managers"
        return "a program manager" if n == 1 else "program managers"
    return rulesettings.ROLE_WORDS.get(who, who) or "another team"


def _waiting_on(others: list[dict], viewer: str) -> str:
    """'Leadership (3) and Lodge & operations (2)': whom the hits that aren't yours wait on, the most first."""
    counts: dict[str, int] = {}
    for r in others:
        who = rulesettings.decider(r["rule_id"])
        counts[who] = counts.get(who, 0) + 1
    parts = [f"{_decider_words(who, n, viewer)} ({n})"
             for who, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


# Under what comes just before "Waiting on others": the room a heading has above it (Streamlit pulls each text
# block up by the gap under it, so without it the fold sat against the words).
BEFORE_FOLD = "margin-bottom:.55rem"


def _bluf_list(found: list[dict], drawn: set[str], ctx: ui.Context, before_fold: bool = False) -> str:
    """The first few hits as a numbered list, each linking to its card (when drawn), with its programs and who
    decides it; "And N more below." for the rest."""
    rows = []
    for r in found[:FIX_FIRST]:
        when = f"{r['due_text']} (already due)" if r["overdue"] else r["due_text"]
        what = f"{_t(when)}: {_t(r['head'])}"
        lead = f"<a href='#{r['anchor']}'>{what}</a>" if r["key"] in drawn else f"<strong>{what}</strong>"
        about = " · ".join(x for x in (_programs(r, ctx), f"Decided by: {_approver(r['rule_id'])}"
                                       if _approver(r["rule_id"]) else "") if x)
        # A program list may wrap after each slash ("Camps/Community/Education"), never inside a word.
        rows.append(f"<li>{lead}<span class='rb-muted'>{ui.NBSP + '· ' + ui.soft_breaks(_t(about)) if about else ''}"
                    "</span></li>")
    n = len(found)
    more = f"<p class='rb-muted rb-bluf-more'>And {n - FIX_FIRST} more below.</p>" if n > FIX_FIRST else ""
    body = f"<ol class='rb-bluf-list'>{''.join(rows)}</ol>{more}"
    return f"<div style='{BEFORE_FOLD}'>{body}</div>" if before_fold else body


def _bluf(items: list[dict], counts: dict[str, int], drawn: set[str], ctx: ui.Context, first: date,
          last: date) -> None:
    """Drawn in the box at the top of the page (key rb_bluf): one bold sentence, then "Fix first" (the hits
    that are yours to decide, rulesettings.yours) and "Waiting on others" (folded: the rest, each with the role
    that decides it). The first number is the menu's badge (ui.decisions_due)."""
    to_review = [r for r in items if r["bucket"] == "To review"]
    held = counts["In hand"]
    span = _span(first, last)
    if not to_review:
        line = f"Nothing needs a decision {span}."
        if held:
            line = (f"Nothing new needs a decision {span}. {ui.plural(held, 'conflict')} {_is_are(held)} in hand.")
        st.markdown(f"<p class='rb-bluf-line rb-bluf-ok'>{OK} {_t(line)}</p>", unsafe_allow_html=True)
        return
    mine = [r for r in to_review if r["yours"]]
    others = [r for r in to_review if not r["yours"]]
    in_hand = f" {held} more {_is_are(held)} in hand." if held else ""
    waiting = _waiting_on(others, ctx.view.role) if others else ""
    if mine:
        n, top = len(mine), mine[0]
        start = f"{top['due_text']} (already due)" if top["overdue"] else top["due_text"]
        line = (f"{ui.plural(n, 'conflict')} {_is_are(n)} yours to decide {span}"
                + (f"; {len(others)} more {_is_are(len(others))} waiting on {waiting}." if others else ".")
                + in_hand + f" Start with {start}: {_mid_sentence(top['head'])}.")
        st.markdown(f"<p class='rb-bluf-line'>{WARN} {_t(line)}</p>", unsafe_allow_html=True)
        ui.section("Fix first")
        st.markdown(_bluf_list(mine, drawn, ctx, before_fold=bool(others)), unsafe_allow_html=True)
    else:
        line = (f"Nothing is yours to decide {span}. {ui.plural(len(others), 'conflict')} {_is_are(len(others))} "
                f"waiting on {waiting}." + in_hand)
        st.markdown(f"<p class='rb-bluf-line' style='{BEFORE_FOLD}'>{INFO} {_t(line)}</p>", unsafe_allow_html=True)
    if others:
        # The count stays with its words when the label wraps.
        with st.expander(f"Waiting on others{ui.NBSP}({len(others)})", key="rb_bluf_waiting",
                         icon=icons.md("waiting")):
            st.markdown(_bluf_list(others, drawn, ctx), unsafe_allow_html=True)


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
    """Which part of the Assign pop-up "Fix it" opens on (fixes.fix_kind)."""
    return fixes.fix_kind(rule_id)


def _replaces(v: dict, ev: dict, kind: str, ctx: ui.Context) -> str:
    """The person or resource in the conflict, as the event lists it (the pop-up's "Instead of"; fixes.replaces_of)."""
    return fixes.replaces_of(v, ev, kind, ctx.snap.staff, ctx.snap.resources)


def _fix_it(event_id: str, kind: str, replaces: str, why: str = "", hit: str = "") -> None:
    """Fix it (a callback): the Assign pop-up over Conflicts (views/fill.py), on the one in the conflict to be
    replaced, why in words, this hit's ready-made fixes for the booking first among its picks."""
    assign._open_assign(event_id, kind, replaces, why, page=PAGE, hit=hit)


def _evidence(v: dict, ctx: ui.Context, h: str) -> None:
    kind = _fix_kind(v["rule_id"]) if v["severity"] in ("conflict", "check") else ""
    for ev in _events_of(v, ctx):
        eid = ev["event_id"]
        c1, c2 = st.columns([4, 2.4], vertical_alignment="center", gap="small")
        c1.markdown(ui.event_line(ev, ctx) + f"<div class='rb-muted' style='font-size:.82rem'>"
                    f"{_t(ui.source_label(ev))}</div>", unsafe_allow_html=True)
        with c2.container(horizontal=True, gap="small"):
            # Never on time off, nor on a closure: the booking in the closed room moves, the closure never does.
            if kind and ctx.can("assignments") and ev.get("event_type") not in ("time off", rules.CLOSURE):
                k = ui.wkey("fixit", h, eid)
                repl = _replaces(v, ev, kind, ctx)
                st.button("Fix it", key=k, icon=":material/build:", on_click=_fix_it,
                          args=(eid, kind, repl, fixes.why_of(v, kind, repl, ctx.snap.staff) if repl else "",
                                str(v["key"])),
                          help="Opens Assign with the one in this conflict picked to be replaced and the best "
                               "picks first: pick who or what takes over, then assign and publish it or save it "
                               "as a draft.")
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
    """Fixes take a second or two to judge: keep them until anything they read changes, the clock's quarter hour
    too (a move offered to a block that has since started is no longer offered)."""
    stamp = (*ident, ctx.store.version() if ctx.store is not None else 0, str(ctx.snap.refreshed_at),
             ctx.view.role, catalog.overrides_key(),
             pd.Timestamp(todo.now_for(ctx.snap.mode, ui.today(ctx))).floor("15min"))
    cache = st.session_state.setdefault(FIX_CACHE, {})
    if stamp not in cache:
        with st.spinner("Working out fixes from who and what is free…"):
            cache[stamp] = work()
        while len(cache) > 40:
            cache.pop(next(iter(cache)))
    return cache[stamp]


# ---------------------------------------------------------------------------
# What a click does. Each button's callback runs before the page is drawn, so a click is one run and the
# page comes back already showing the change; it never draws. What it did is said on the card (or, once the
# card has left this view, in its place: _stand_in), and a refusal on the card it came from.
# ---------------------------------------------------------------------------
def _title(v: dict) -> str:
    """A card's heading: what to do, or for a settled one what it was."""
    if v["severity"] in ("approved", "cleared"):
        subject = str(v.get("subject") or "").strip()
        return f"{subject}: {v['rule']}" if subject else v["rule"]
    return v["head"]


def _remember(v: dict, h: str, pos: int, kind: str, msg: str, shows: tuple | None = None) -> None:
    """Keep what a click just did to a hit, for its card or its stand-in, while the dates and filters stay. `shows`:
    (event ids, staff ids, draft) of a ready-made fix, for the links under its line (_shows)."""
    just = st.session_state.setdefault(JUST, {})
    just.pop(v["key"], None)  # the newest last
    just[v["key"]] = {"h": h, "pos": pos, "kind": kind, "msg": msg, "title": _title(v),
                      "view": st.session_state.get(VIEW), "shows": shows}
    while len(just) > JUST_MAX:
        just.pop(next(iter(just)))


def _refused(h: str, e: NotAllowed) -> None:
    assign.note(str(e), f"cc-{h}", ok=False)


def _at_once(ctx: ui.Context, f: fixes.Fix) -> bool:
    """Is this fix published as it's picked? For a role whose yes is the last word (store.AT_ONCE: Leadership),
    unless the fix breaks a conflict itself: that waits as a draft, as the Assign form keeps one."""
    return publishes_at_once(ctx.view.role) and not f.breaks_conflict


def _apply(ctx: ui.Context, f: fixes.Fix, titles: tuple[str, ...], why: str, hit: dict | None, h: str,
           pos: int, where: str, publish: bool = False) -> None:
    """Add a fix's rows the same way the Assign pop-up does (a callback): as drafts, or published at once
    (`publish`: Assign and publish, or Leadership's one click, _at_once) through assign.publish_drafts, which
    closes the offers they fill; never one that breaks a conflict itself. On a card, what it did stays with the
    card, or in its place if the change settles the hit; elsewhere it's said at `where`."""
    role, now = ctx.view.role, bool(publish) and ctx.can("publish") and not f.breaks_conflict
    try:
        ids = [ctx.store.add("assignments", role, f"Draft from Conflicts ({why}): {f.label} on {title}",
                             created_by_role=role, status="draft", **row) for row, title in zip(f.rows, titles)]
        if now:
            assign.publish_drafts(ctx, "assignments", ids, f"Published from Conflicts ({why}): {f.label}")
    except NotAllowed as e:
        assign.note(str(e), where or f"cc-{h}", ok=False)
        return
    done = f.done.replace(fixes.SAVED, fixes.PUBLISHED) if now else f.done
    # Where it shows, as links under the line (ui.where_it_shows): the Calendar on its day, the person's week, Open
    # needs while a need is left; a draft: the Calendar and Review the draft (Assignments → Drafts).
    shows = ([str(r["event_id"]) for r in f.rows], [str(r["value"]) for r in f.rows if r.get("kind") == "staff"],
             not now)
    if hit is not None:
        _remember(hit, h, pos, "fix", done, shows)
    else:
        assign.note(done, where, shows=shows)


def _ways(found: list[fixes.Fix], words: str, ctx: ui.Context, key: str, why: str, hit: dict | None = None,
          pos: int = 0, where: str = "") -> None:
    """The ready-made fixes, best first: a button each, what it changes and what it would break. `hit`: the
    card's own hit (what a fix did is said on the card); otherwise it's said at `where`."""
    if not found:
        st.markdown(f"<div class='rb-attn rb-attn-check'><span class='rb-kind'>{INFO} No ready-made fix.</span> "
                    f"{html.escape(words)}</div>", unsafe_allow_html=True)
        return
    can = ctx.can("assignments") and ctx.store is not None
    st.caption("Worked out from what Roundup holds: who's free and qualified, hours, days off, vehicles, rooms, "
               "horses and time blocks. " + (
                   "Each one is published as you pick it, in Roundup only (one that would break a conflict itself "
                   "is saved as a draft)." if publishes_at_once(ctx.view.role) else
                   "Assign and publish puts one in place now, in Roundup only; Save as a draft keeps it for "
                   "Assignments → Drafts (one that would break a conflict itself is only a draft)."))
    if not can:
        st.caption(f"Viewing as {ctx.view.role}: a program manager or Leadership puts these in place.")
    for i, f in enumerate(found):
        best = i == 0 and f.solves and not f.breaks
        k = f"fix-{key}-{i}"
        titles = tuple(ctx.by_id[r["event_id"]]["title"] if r["event_id"] in ctx.by_id else r["event_id"]
                       for r in f.rows)
        args = (ctx, f, titles, why, hit, key, pos, where)
        # The same buttons as the Assign form (assign.save_buttons): a program manager's Assign and publish and
        # Save as a draft; Leadership's one click is published at once (store.AT_ONCE); a draft only when the fix
        # breaks a conflict itself.
        with ui.decision_row(_way_html(f, best), f"way-{key}-{i}"):
            if f.breaks_conflict or not ctx.can("publish"):
                label = "Add as a draft anyway" if f.breaks_conflict else "Add as a draft"
                st.button(label, key=k, type="secondary", icon=":material/add:", disabled=not can, on_click=_apply,
                          args=(*args, False), help="Drafts show only to people who plan; publish them on "
                                                    "Assignments → Drafts. Nothing changes in Outlook or Salesforce.")
                ui.name_button(k, f"{label}: {f.label}, {why}")
            elif _at_once(ctx, f):
                ui.action_button("publish", "Assign and publish", k, f"Assign and publish: {f.label}, {why}",
                                 disabled=not can, on_click=_apply, args=(*args, True), help=AT_ONCE_HELP)
            else:
                ui.action_button("publish", "Assign and publish", f"pub-{key}-{i}",
                                 f"Assign and publish: {f.label}, {why}", disabled=not can, on_click=_apply,
                                 args=(*args, True), help=AT_ONCE_HELP)
                st.button("Save as a draft", key=k, icon=":material/edit_note:", disabled=not can, on_click=_apply,
                          args=(*args, False), help="Only people who plan see a draft until it's published on "
                                                    "Assignments → Drafts. Nothing changes in Outlook or Salesforce.")
                ui.name_button(k, f"Save as a draft: {f.label}, {why}")


AT_ONCE_HELP = "Puts this in place now: on everyone's Home and the Calendar. Nothing changes in Outlook or Salesforce."


def _way_html(f: fixes.Fix, best: bool) -> str:
    """One ready-made fix in words: what it is ("Move to Van 14", the first that settles it and breaks nothing
    marked Best fit), what it changes, then what it would break."""
    if f.breaks:
        sort = "a conflict" if f.breaks_conflict else "a check"
        breaks = f"{WARN if f.breaks_conflict else INFO} What it would break: {', '.join(f.breaks)} ({sort})."
    else:
        breaks = f"{OK} What it would break: nothing."
    partial = "" if f.solves else f" {INFO} It helps, but doesn't settle this on its own."
    mark = f"<span class='rb-muted'>{ui.NBSP}· Best{ui.NBSP}fit</span>" if best else ""
    return (f"<div class='rb-way{' rb-way-best' if best else ''}'><strong>{html.escape(ui.keep_together(f.label))}"
            f"</strong>{mark}<div>{html.escape(f.changes)}</div>"
            f"<span class='rb-way-breaks'>{html.escape(breaks + partial)}</span></div>")


def _sees_fixes(ctx: ui.Context) -> bool:
    """Ready-made fixes weigh colleagues' hours and usual days: only for a role that plans (and Leadership)."""
    return ctx.can("assignments") or ctx.view.role == rulesettings.LEADERSHIP


def _ways_to_fix(v: dict, ctx: ui.Context, h: str, pos: int = 0) -> None:
    if not _sees_fixes(ctx):
        return
    box = st.expander("Ways to fix it", icon=":material/auto_fix_high:", key=f"ways-{h}", on_change="rerun")
    with box:
        if not box.open:
            return  # worked out only when someone opens it
        # A ski sheet lesson's swaps and adds come from its Who could cover lists (skicover: checked off for it).
        found, words = _cached(ctx, ("hit", v["key"]), lambda: fixes.options(
            v, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, today=ui.today(ctx),
            ski=skicover.inputs(ctx.snap), now=todo.now_for(ctx.snap.mode, ui.today(ctx))))
        _ways(found, words, ctx, h, v["rule"], hit=v, pos=pos)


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


def _approve(store, role: str, v: dict, scope: dict, h: str, pos: int) -> None:
    try:
        rulesettings.approve(store, role, v, **scope)
    except NotAllowed as e:
        _refused(h, e)
        return
    _remember(v, h, pos, "approved", f"Approved as an exception: {v['rule']}. It stays listed under Allowed.")


def _withdraw(store, role: str, rid: int, v: dict, scope: dict, h: str, pos: int) -> None:
    try:
        rulesettings.withdraw(store, role, rid, v, **scope)
    except NotAllowed as e:
        _refused(h, e)
        return
    _remember(v, h, pos, "withdrawn", f"Withdrawn: {v['rule']} counts as a conflict again.")


MISSING_WHY = "Pick why it's not a problem."


def _review(store, role: str, v: dict, scope: dict, state: str, h: str, pos: int, noted: bool) -> None:
    """I'm on it, or Not a problem: reads the pop-over's choice and note as they are at the click. Not a problem
    without a reason saves nothing, and the pop-over says so (it stays open)."""
    ss = st.session_state
    reason = ""
    if state == "not_a_problem":
        reason = ss.get(f"nap-why-{h}") or ""
        if not reason:
            ss[f"nap-miss-{h}"] = True
            return
    note = str(ss.get(f"{'ioi' if state == 'in_hand' else 'nap'}-note-{h}") or "") if noted else ""
    try:
        rulesettings.review(store, role, v, state, reason, note, **scope)
    except NotAllowed as e:
        _refused(h, e)
        return
    # The card's heading (or the stand-in's, in bold before it) already says which hit: not repeated here.
    _remember(v, h, pos, state, "In hand. It still counts until it's fixed." if state == "in_hand"
              else "Marked not a problem. It's under Show → Not a problem; Reopen brings it back.")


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


def _reopen(store, role: str, v: dict, was: str, scope: dict, h: str, pos: int) -> None:
    try:
        rulesettings.reopen(store, role, v, was, **scope)
    except NotAllowed as e:
        _refused(h, e)
        return
    _remember(v, h, pos, "reopened", "Reopened: it's back under To review.")


def _withdraw_button(v: dict, ctx: ui.Context, h: str, pos: int, scope: dict) -> None:
    """Withdraw an approved exception: only the role that may approve it."""
    rid_ = _approval_id(ctx, v["key"])
    if rid_ is None or not rulesettings.may_approve(ctx.view.role, v["rule_id"], **scope):
        return
    ui.action_button("undo", "Withdraw the approval", ui.wkey("unapprove", v["key"]),
                     f"Withdraw the approval: {v['rule']}, {_when(v)}", on_click=_withdraw,
                     args=(ctx.store, ctx.view.role, rid_, v, scope, h, pos))


def _reopen_button(v: dict, ctx: ui.Context, h: str, pos: int, scope: dict) -> None:
    """Reopen a review that still stands, for a role that may (rulesettings.may_reopen)."""
    rid, sev = v["rule_id"], v["severity"]
    raw = v.get("review_state") or ""
    state = raw if raw in rulesettings.REVIEW_STATES else ""
    # A hit marked not a problem no longer says whether it was a conflict or a check: its rule does.
    was = sev if sev != "cleared" else catalog.state(rid)["severity"]
    if not state or not rulesettings.may_reopen(ctx.view.role, rid, was, v.get("reviewed_by") or "", **scope,
                                                state=state):
        return
    ui.action_button("undo", "Reopen", f"reopen-{h}", f"Reopen: {v['rule']}, {_when(v)}", on_click=_reopen,
                     args=(ctx.store, ctx.view.role, v, was, scope, h, pos),
                     help="Back under To review: the review is kept in the change log.")


def _actions(v: dict, ctx: ui.Context, h: str, pos: int = 0) -> None:
    """Approve as an exception, I'm on it, Not a problem, Reopen: each only for a role that may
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
        # The yes first, as on every page (ui.action_button): Approve as an exception, then the reviews.
        if sev == "conflict" and rulesettings.may_approve(role, rid, **scope):
            ui.action_button("approve", "Approve as an exception", ui.wkey("approve", v["key"]),
                             f"Approve as an exception: {v['rule']}, {_when(v)}", on_click=_approve,
                             args=(ctx.store, role, v, scope, h, pos),
                             help="It stays listed, under Allowed, and stops counting as a conflict. The change log "
                                  "keeps who approved it. Nothing changes in Outlook or Salesforce." + _shared(ctx))
        if open_ and state != "in_hand" and raw != fixes.WAITING and rulesettings.may_take_on(role, rid, sev, **scope):
            with st.popover("I'm on it", icon=":material/pan_tool:"):
                _note(f"ioi-note-{h}", noted, "For example: asking the pool for cover")
                st.button("Save", key=f"ioi-save-{h}", type="primary", on_click=_review,
                          args=(ctx.store, role, v, scope, "in_hand", h, pos, noted))
        if reasons:
            with st.popover("Not a problem", icon=":material/thumb_up:"):
                st.radio("Why it's not a problem", reasons, index=None, key=f"nap-why-{h}")
                if st.session_state.pop(f"nap-miss-{h}", False):
                    st.markdown(assign.done_html(MISSING_WHY, ok=False), unsafe_allow_html=True)
                _note(f"nap-note-{h}", noted)
                st.caption("It stays listed under Show → Not a problem and counts nowhere." + _shared(ctx))
                st.button("Save", key=f"nap-save-{h}", type="primary", on_click=_review,
                          args=(ctx.store, role, v, scope, "not_a_problem", h, pos, noted))
        if sev == "approved":
            _withdraw_button(v, ctx, h, pos, scope)
        _reopen_button(v, ctx, h, pos, scope)


# What a click leaves a hit as, for its line to still be true: In hand, Not a problem, Allowed; withdrawn,
# anything but Allowed; reopened, open again. A ready-made fix's line holds as long as there's a line to show.
_AFTER = {"in_hand": ("In hand",), "not_a_problem": ("Not a problem",), "approved": ("Allowed",),
          "withdrawn": ("To review", "Checks", "In hand"), "reopened": ("To review", "Checks")}


def _holds(j: dict, r: dict | None) -> bool:
    if r is None:
        return j["kind"] == "fix"
    return j["kind"] not in _AFTER or r["bucket"] in _AFTER[j["kind"]]


def _said(j: dict | None, ctx: ui.Context | None = None, draft: bool = False) -> None:
    """What a click just did, on the card it was made on (between its buttons and "Rule from"), with the links to
    where a ready-made fix shows (_shows). `draft`: the card links to its draft already."""
    if j is not None:
        st.markdown(assign.done_html(j["msg"]), unsafe_allow_html=True)
        _shows(j, ctx, skip=("assign",) if draft else ())


def _shows(j: dict, ctx: ui.Context | None, skip=()) -> None:
    """Under what a ready-made fix did: where it shows now (ui.where_it_shows, from the schedule with it in): "See it
    on the Calendar (Thu Dec 31)", the person's week, Open needs while a need is left, or for a draft "Review the
    draft". Links to the pages in `skip` are left out."""
    if ctx is not None and j.get("shows"):
        links = [x for x in ui.where_it_shows(ctx, *j["shows"]) if x[1] not in skip]
        ui.draw_links(links, f"cc-{j['h']}")


def _stand_in(j: dict, r: dict | None, ctx: ui.Context) -> None:
    """In place of a card a click just took out of this view (decided, or settled by a fix): one line saying
    what happened, with Reopen or Withdraw the approval where the role may, so it's undone where it was done.
    No anchor: "Fix first" links only to cards."""
    with st.container(border=True, key=f"ccjust-{j['h']}"):
        st.markdown(f"<div class='rb-ok rb-done'>{icons.icon('ok')}<span><strong>{_t(j['title'])}"
                    f"</strong> · {_t(j['msg'])}</span></div>", unsafe_allow_html=True)
        _shows(j, ctx)  # a ready-made fix: where it shows now
        if r is not None and ctx.store is not None and j["kind"] in ("in_hand", "not_a_problem", "approved"):
            with st.container(horizontal=True, gap="small", key=f"ccjustact-{j['h']}"):
                scope = _scope(r, ctx)
                if r["severity"] == "approved":
                    _withdraw_button(r, ctx, j["h"], j["pos"], scope)
                _reopen_button(r, ctx, j["h"], j["pos"], scope)


def _card(v: dict, ctx: ui.Context, pos: int = 0, j: dict | None = None) -> None:
    """One hit. `pos`: its place in the list (a stand-in takes it if a click moves the hit out of this view);
    `j`: what a click just did to it, said under its buttons."""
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
    meta = [] if settled else [f"<span>{icons.icon('time')}<b>{_t(_due_words(v))}</b></span>"]
    progs = _programs(v, ctx)
    if progs:
        meta.append(f"<span>{ui.soft_breaks(_t(progs))}</span>")
    if approver:
        meta.append(f"<span>{icons.icon('person')}Decided by: {_t(approver)}</span>")
    draft = bool(ctx.draft_ids & set(v["event_ids"]))
    with st.container(border=True, key=f"cc-{h}"):
        ui.anchor_marker(v["anchor"])  # where "Fix first" jumps to
        ui.subsection(ui.keep_together(_title(v)), style="rb-cc-title")
        st.markdown((f"<div class='rb-cc-meta'>{' '.join(meta)}</div>" if meta else "")
                    + f"<div class='{cls}'><strong>{tag}{ui.NBSP}· {_t(v['rule'])}</strong>"
                    f"<span class='rb-muted'>{ui.NBSP}· {_t(_when(v))}</span>"
                    + (f" {ui.status_badge('draft')}<span class='rb-muted'> a Roundup draft is involved</span>"
                       if draft else "")
                    + f"<br>{_t(v.get('to_you') or v['message'])}</div>" + _review_line(v), unsafe_allow_html=True)
        # Said to the person it's about, the words already say what to do: no planner's fix about them.
        rec = "" if v.get("to_you") else str(v.get("recommendation") or "").strip()
        if rec and not settled and not waiting and rec.rstrip(".") != v["head"]:
            st.markdown(f"**Suggested fix:** {ui._md(ui.keep_together(rec))}")
        if draft and ui.PAGES.get("assign") is not None:
            st.page_link(ui.PAGES["assign"], label="Review the draft on Assignments", icon=":material/edit_note:",
                         query_params={"tab": "drafts"})  # opens on its Drafts tab
        if v["event_ids"]:
            _evidence(v, ctx, h)
        if sev in ("conflict", "check") and not waiting:
            _ways_to_fix(v, ctx, h, pos)
        _actions(v, ctx, h, pos)
        _said(j, ctx, draft)
        assign.show_done(f"cc-{h}")  # a refusal, said where it was asked
        # Where the rule comes from, only once NAC has confirmed it: a rule still to confirm says so on the Rules
        # tab, not on every card.
        r = catalog.rule(v["rule_id"])
        if r is not None and r.status == "confirmed":
            st.markdown(f"<div class='rb-muted' style='font-size:.82rem'>Rule from: {html.escape(r.source)}</div>",
                        unsafe_allow_html=True)


def _more() -> None:
    """Show more (a callback): as many cards again, in the one run the click starts."""
    st.session_state["conf_limit"] = st.session_state.get("conf_limit", CARDS) + CARDS


def _rows(in_rules: list[dict], wanted: list[dict], shown: list[dict], present: set[str],
          just: dict[str, dict]) -> list[tuple[str, dict | None, dict | None]]:
    """The list in order, as ("card" | "left" | "gone", hit, what a click just did): a card for each hit shown;
    a stand-in where a click just took a hit out of this view (still a hit, now under another Show choice); one
    for a hit a ready-made fix settled (no longer a hit at all), back where its card was. Nothing past the
    cards "Show more" holds back."""
    on = {r["key"] for r in shown}
    held_back = {r["key"] for r in wanted} - on
    rows: list[tuple[str, dict | None, dict | None]] = []
    for r in in_rules:
        j = just.get(r["key"])
        if r["key"] in on:
            rows.append(("card", r, j))
        elif r["key"] in held_back:
            break
        elif j is not None:
            rows.append(("left", r, j))
    for j in sorted((j for k, j in just.items() if k not in present), key=lambda j: j["pos"]):
        rows.insert(min(j["pos"], len(rows)), ("gone", None, j))
    return rows


def _cards(rows: list[tuple[str, dict | None, dict | None]], shown: list[dict], total: int, ctx: ui.Context,
           show: list[str]) -> None:
    ui.section(f"{', '.join(show)}: {ui.plural(total, 'item')}")
    if not total:
        if "To review" in show:
            st.markdown(f"<div class='rb-ok'>{OK} Nothing to review in these dates and this view.</div>",
                        unsafe_allow_html=True)
        else:
            st.info("Nothing here in these dates. Pick another Show choice above.")
    if shown:
        by_rule = pd.Series([r["rule"] for r in shown]).value_counts()
        st.caption(" · ".join(f"{r}: {n}" for r, n in by_rule.items()))
    for pos, (what, v, j) in enumerate(rows):
        if what == "card":
            _card(v, ctx, pos, j)
        else:
            _stand_in(j, v, ctx)
    if total > len(shown):
        st.caption(f"Showing {len(shown)} of {total}, soonest first. Narrow the dates or rules, or show more.")
        st.button("Show more", key="conf_more", icon=":material/expand_more:", on_click=_more)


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


def _setting_now(rule_id: str, key: str, drawn):
    """A setting as its inputs hold it at a click (read the way _setting_input drew them), for the Save
    callback: a number typed and Save clicked at once arrive in the same run. `drawn` if an input is gone."""
    f = rulesettings.field(rule_id, key)
    k, ss = f"rs-{rule_id}-{key}", st.session_state
    try:
        if f.kind == "int":
            return int(ss[k])
        if f.kind == "range":
            return [int(ss[f"{k}-lo"]), int(ss[f"{k}-hi"])]
        if f.kind == "per_season":
            return {season: int(ss[f"{k}-{season}"]) for season in rulesettings.choices("seasons")}
        if f.kind == "time":
            return f"{ss[k]:%H:%M}"
        if f.kind in ("programs", "seasons", "departments", "event_types"):
            return list(ss[k])
    except (KeyError, TypeError, ValueError):
        return drawn
    return None


def _save_rule(store, role: str, r, mine, enabled: bool, severity: str, drawn: dict) -> None:
    """Save (a callback): the rule's inputs as they are at the click. What it did is said under the rule."""
    ss = st.session_state
    values = {key: _setting_now(r.id, key, value) for key, value in drawn.items()}
    try:
        new = rulesettings.save(store, role, r.id, enabled=bool(ss.get(f"rs-{r.id}-on", enabled)),
                                severity=ss.get(f"rs-{r.id}-sev") or severity,
                                settings={k: v for k, v in values.items() if v is not None},
                                note=str(ss.get(f"rs-{r.id}-note") or ""), mine=mine)
    except NotAllowed as e:
        assign.note(str(e), f"rule-{r.id}", ok=False)
        return
    _forget(r.id)
    # Its name with the numbers just saved ("Fewer than 3 days off"), not the catalog's.
    with catalog.using(rulesettings.overrides(planning.Plans.from_store(store))):
        name = rules.rule_name(r.id)
    assign.note(f"Saved: “{name}”. Every page uses it now." if new is not None else
                f"“{name}” is as NAC set it.", f"rule-{r.id}")


def _reset_rule(store, role: str, r, mine) -> None:
    try:
        rulesettings.reset(store, role, r.id, mine=mine)
    except NotAllowed as e:
        assign.note(str(e), f"rule-{r.id}", ok=False)
        return
    _forget(r.id)
    assign.note(f"“{r.name}” is back to NAC's default.", f"rule-{r.id}")


def _rule(ctx: ui.Context, r, entry: dict | None) -> None:
    state = catalog.state(r.id)
    words = "Off" if not state["enabled"] else rulesettings.SEVERITY_WORDS.get(state["severity"], state["severity"])
    # The rule's name with its numbers as changed here ("Fewer than 3 days off"), not the catalog's, after its label
    # when it has one ("SKI-PREF-01 · ...", as About the data's rules table writes it).
    name = rules.rule_name(r.id)
    label = (f"{r.label} · {name}" if r.label else name) + f" · {words}" + (
        " · changed from NAC's default" if entry else "")
    box = st.expander(label, key=f"rs-x-{r.id}", on_change="rerun")
    with box:
        if box.open:
            _rule_body(ctx, r, entry, state)
    # What Save or Back to NAC's default just did: under the rule's heading, which may have new numbers now.
    assign.show_done(f"rule-{r.id}")


def _rule_body(ctx: ui.Context, r, entry: dict | None, state: dict) -> None:
    """An open rule: what it is, who may change it, and its inputs with Save (callbacks: one run a click)."""
    editable = rulesettings.may_change(ctx.view.role, r, ctx.view.programs) and ctx.store is not None
    st.markdown(ui._md(r.description))
    if entry and entry.get("settings"):
        st.caption("This describes the rule as NAC set it. The change below says what is in effect now.")
    programs = "All programs" if "*" in r.programs else ", ".join(
        rulesettings.choice_label("programs", p) for p in r.programs)
    badge = " <span class='rb-badge'>Numbers to confirm</span>" if r.status != "confirmed" else ""
    # A source the catalog hasn't named yet ("which document: TO CONFIRM") is said in words.
    source = "Source not confirmed yet" if "TO CONFIRM" in r.source.upper() else f"From: {r.source}"
    st.markdown(f"<div class='rb-muted' style='font-size:.9rem'>Programs: {_t(programs)}{ui.NBSP}· "
                f"{_t(source)}{badge}<br>Who may change it: {_t(rulesettings.who_may_change(r))}"
                f"{ui.NBSP}· Exceptions approved by: {_t(r.exception_approver or 'Leadership')}</div>",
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
    st.text_input("Why (optional)", key=f"rs-{r.id}-note", max_chars=NOTE_MAX,
                  placeholder="For example: agreed at the Dec scheduling meeting")
    st.caption(NOTES + " Every change is kept in the change log.")
    with st.container(horizontal=True, gap="small"):
        st.button("Save", key=f"rs-{r.id}-save", type="primary", icon=":material/save:", on_click=_save_rule,
                  args=(ctx.store, ctx.view.role, r, ctx.view.programs, enabled, severity, values))
        if entry:
            st.button("Back to NAC's default", key=f"rs-{r.id}-reset", icon=":material/restart_alt:",
                      on_click=_reset_rule, args=(ctx.store, ctx.view.role, r, ctx.view.programs))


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
        rows.append(f"<li><strong>{_t(a.description)}</strong>{badge}<br><span class='rb-muted'>"
                    f"Rule: {_t(r.name if r else a.rule)}{ui.NBSP}· A {_t(first)} with a "
                    f"{_t(second)} at the same time{ui.NBSP}· Approved by: {_t(a.approver)}"
                    f"{ui.NBSP}· From: {_t(a.source)}</span></li>")
    st.markdown(f"<ul class='rb-standing'>{''.join(rows)}</ul>", unsafe_allow_html=True)


def _rules_tab(ctx: ui.Context) -> None:
    changed = rulesettings.overrides(ctx.plans)
    st.caption("NAC's rules as Roundup checks them. Each rule is changed by the role named to approve its "
               "exceptions: a program manager for its own programs, Leadership for hours and days off, Lodge & "
               "operations for vehicles and rooms, the volunteer team for volunteers. Leadership approves a "
               "program manager's exceptions too, in every program, and changes only its own rules. A change "
               "applies on every page at once, and the change log keeps who made it.")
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
    """Holds, requests and drafts (and, if asked, Salesforce group estimates) in the range, each booking once."""
    ev = ctx.fold_ski(ui.in_range(ctx.events, first, last))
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
        c1.markdown(f"<div class='{cls}'><span class='rb-kind'>{icon} {_t(r['kind'])}:</span> "
                    f"{_t(r['title'])}{ui.NBSP}· {_t(when)}. {_t(r['message'])}"
                    f"<span class='rb-fix'>Suggested fix: {_t(r['fix'])}</span></div>", unsafe_allow_html=True)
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
    assign.show_done("attn", ctx)  # what a ready-made fix below just added (its booking may have left the list)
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
                st.caption("A program manager or Leadership can add someone from here.")
            elif _needs_person(ev, ctx):
                ui.subsection("Ways to fix it")
                found = _cached(ctx, ("add", a["event_id"]), lambda ev=ev: fixes.judge_adds(
                    ev, fixes.add_options(ev, ctx.snap.events, ctx.snap.staff, ctx.plans,
                                          ski=skicover.inputs(ctx.snap)), ctx.snap.events,
                    ctx.snap.staff, ctx.snap.resources, ctx.plans))
                _ways(found, fixes.NONE_WORDS["person"], ctx, key, a["title"], where="attn")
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


def _chosen(ctx: ui.Context) -> tuple[date, date, list[str], list[str]]:
    """The dates, rules and Show choices the filters will give this run, read from their state before they're
    drawn (as ui.date_range_input, the Rules list and the Show choices give them), so the bottom line above them
    can be drawn first."""
    first, last = ui.date_range_value(ctx, ui.CONFLICT_DAYS, "conf_dates")
    picked = list(st.session_state.get("conf_rules") or [])
    show = list(st.session_state.get("conf_show", ["To review"]) or ["To review"])
    return first, last, picked, show


def _from_address(ctx: ui.Context) -> None:
    """?mine=1&from=<date>&to=<date> (To do's "Decide 12 conflicts this week", todo._conflicts): the page opens on
    those dates (inside the ones loaded), to review, every rule, once; its bottom line then counts the conflicts
    yours to decide in them, as To do did. The address is cleared, so a later change of dates stays."""
    if st.query_params.get("mine") != "1":
        return
    try:
        first = date.fromisoformat(str(st.query_params.get("from") or ""))
        last = date.fromisoformat(str(st.query_params.get("to") or ""))
    except ValueError:
        first = last = None
    for k in ("mine", "from", "to"):
        if k in st.query_params:
            del st.query_params[k]
    lo, hi = ui.covered_dates(ctx)
    if first is not None and last is not None and max(first, lo) <= min(last, hi):
        st.session_state["conf_dates"] = (max(first, lo), min(last, hi))
    st.session_state["conf_show"] = ["To review"]
    st.session_state["conf_rules"] = []
    st.session_state.pop("conf_limit", None)


def _bluf_for(items: list[dict], chosen: tuple, ctx: ui.Context) -> None:
    """The bottom line for these choices: every rule counted (as the menu's badge), Fix first from the cards the
    filters show."""
    first, last, picked, show = chosen
    counts = {name: sum(1 for r in items if r["bucket"] == name) for name in SHOW}
    wanted = [r for r in items if (not picked or r["rule"] in picked) and r["bucket"] in show]
    shown = wanted[:st.session_state.get("conf_limit", CARDS)]
    _bluf(items, counts, {r["key"] for r in shown}, ctx, first, last)


def render(ctx: ui.Context) -> None:
    from .. import help as page_help  # help.py imports ui, so not at the top
    # Help beside the title, as on every other page; the title stays the page's name (the menu's word).
    with page_help.title_row("rb_title_conflicts"):
        st.markdown("<h1>Conflicts</h1>", unsafe_allow_html=True, anchors=False)
        page_help.button(PAGE)
    if ctx.view.role in ui.PERSONAL_ROLES and not ctx.view.staff_id:
        # Signed in, but Roundup can't match them to a schedule: no colleague's hits (ui.View.scope), and why.
        from .my_schedule import UNMATCHED
        st.info(UNMATCHED, icon=":material/link_off:")
        return
    assign.show_done()
    if "conf_dates" not in st.session_state:  # the page opened afresh: what was decided here before is old news
        st.session_state.pop(JUST, None)
    _from_address(ctx)
    bluf = st.container(key="rb_bluf")  # the bottom line, above the filters it follows
    all_v = ctx.scoped_violations
    rule_names = sorted(set(all_v["rule"])) if not all_v.empty else []
    _keep_choices_valid(rule_names)
    today = ui.today(ctx)
    now = todo.now_for(ctx.snap.mode, today)
    # The filters' choices are read before they're drawn, so the bottom line is drawn first: filled in after them,
    # it pushed them (and everything under them) down once they were on screen.
    chosen = _chosen(ctx)
    items = _items(all_v, ctx, chosen[0], chosen[1], today, now)
    with bluf:
        _bluf_for(items, chosen, ctx)
    c = st.columns([2, 3])
    with c[0]:
        first, last = ui.date_range_input("Dates", ctx, default_days=ui.CONFLICT_DAYS, key="conf_dates")
    picked = c[1].multiselect("Rules", rule_names, key="conf_rules")
    # A row of its own: beside the dates and the rules its five choices wrapped, "Not a problem" alone on a second
    # row, at 1366 wide and less.
    show = st.segmented_control("Show", list(SHOW), selection_mode="multi", default=["To review"],
                                key="conf_show", help=SHOW_HELP) or ["To review"]
    st.caption("Fixes you pick here are published at once, in Roundup only (one that would break a conflict itself "
               "is saved as a draft). Nothing here changes Outlook or Salesforce." if publishes_at_once(ctx.view.role)
               else "Fixes you pick here are published when you choose Assign and publish, or kept as drafts for "
                    "Assignments, in Roundup only. Nothing here changes Outlook or Salesforce.")

    if (first, last) != chosen[:2]:  # never expected: the dates drawn aren't the ones their state said
        items = _items(all_v, ctx, first, last, today, now)
    # The bottom line counts every rule (as the menu's badge does); the tiles follow the Rules picked too.
    in_rules = [r for r in items if not picked or r["rule"] in picked]
    wanted = [r for r in in_rules if r["bucket"] in show]
    shown = wanted[:st.session_state.get("conf_limit", CARDS)]
    # What clicks just did, kept while these dates and filters stay and while it's still true of its hit.
    view = (first, last, tuple(show), tuple(picked))
    by_key = {r["key"]: r for r in items}
    just = {k: j for k, j in st.session_state.get(JUST, {}).items()
            if j.get("view") == view and _holds(j, by_key.get(k))}
    st.session_state[JUST], st.session_state[VIEW] = just, view
    rows = _rows(in_rules, wanted, shown, set(by_key), just)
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
        _cards(rows, shown, len(wanted), ctx, show)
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
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)  # the one pop-up: Details, or Assign from Fix it (views/fill.py)
