"""Conflicts: a working list of what breaks NAC's scheduling rules, bottom line up front.

Top to bottom: the title with Help, the dates (This week, today to Sunday; Next week, Monday to Sunday; Next 14 days,
today and the 13 after, DAYS; ?range=week|next|14 picks one) and Print for the meeting; the bottom line ("26 yours
to decide in the next 14 days · 29 wait on others (Lodge & operations 19, Leadership 8, ...)", the menu's number,
ui.decisions_due over the same days); then the tabs. On Conflicts, one row of kinds that filter (clash.KINDS: People
on two bookings, Too many in one time block, ..., Checks, Fine as booked, Waiting on others, each with its count;
nothing picked: "Yours to decide (N)", the hits that are yours to decide, rulesettings.yours) and two panes: the list
on the left, two lines a row, and the open conflict on the right (hit_pane: what to do, by when, who decides, the
clash drawn on a time strip, views/clash_view.py, the ways to fix it worked out for that one only, then I'm on it
and Fine as booked with one of three reasons). On a phone a tap opens the conflict right under its row. Home's
Conflicts pop-up draws the same pane (hit_pane).

Ways to fix it: ready-made fixes from Roundup's own data (roundup/fixes.py; a program manager's Assign and publish
or Save as a draft, as the Assign form has them; Leadership's one click is published at once, store.AT_ONCE; a fix
that breaks a conflict itself only as a draft; a move of a booking people signed up for last, a draft only, said in
words), then Fill it another way (the Assign pop-up, views/fill.py, on the one in the conflict) and Move it (Change
this booking on When, views/edit.py). Fine as booked records what it did before (owner question 3, decided Dec 23,
2026): for the role that approves the rule's exceptions, "Planned this way" and "They share it" approve it
(rulesettings.fine_as_booked: still listed, under Fine as booked); "The data is wrong", or any reason from a role
that may only clear, is a review "not a problem" with that reason. A review that saw the hit otherwise (other
bookings, times or numbers) no longer stands: "Changed since it was reviewed", and it counts again. A hit left only
because a published move hasn't reached a copy of the booking in another system is in hand (fixes.mark_waiting).
Who may press what is narrow, and decided in roundup/rulesettings.py. Two tabs, Conflicts and Rules. The Rules tab
changes the rules themselves: each reads as a sentence with a box where its number goes ("Flag hourly staff booked
more than [41] hours in a week."; catalog.sentence), says who changes it, what a new number would flag this week
before it's saved (rulesettings.preview), and has Reset to NAC's number. Does it match? left for each program's page
on Program schedules, and holds and requests for Program schedules' Groups & holds board (views/groups_board.py):
a quiet line under the tabs says each, to the roles that used it here (_match_moved, HOLDS_LINK). Print for the
meeting (?print=1) lists My programs' conflicts one to a line, for the browser's own print.

Every change goes through the store (rights checked, kept in the change log). Nothing here writes to Outlook or
Salesforce: a fix is a Roundup draft until someone publishes it.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import catalog, clash, fixes, icons, planning, rules, rulesettings, skicover, todo, ui
from .. import config as C
from .. import store as rstore
from ..store import NOTE_MAX, NotAllowed, publishes_at_once
from . import assign, clash_view

PAGE = "conflicts"
# Typographic marks, drawn as text (never emoji): a conflict, a check, settled. Someone has it in hand: a person icon
# beside the words (IN_HAND, HTML; ":material/person:" in a plain label), never the half circle, which is a hold's mark.
WARN, INFO, OK = "⚠︎", "ⓘ", "✔︎"
IN_HAND_WORDS = "In hand"
IN_HAND = f"{icons.icon('person')}{IN_HAND_WORDS}"
NOTES = "Everyone who uses Roundup sees notes. Never write health or personal reasons."
# The notes' hints: "I'm on it" on a hit and "Why (optional)" on a rule; shorter on a phone (ui.hint).
ON_IT_HINTS = ("For example: asking the pool for cover", "Asking the pool for cover", "Asking for cover")
WHY_HINTS = ("For example: agreed at the Dec scheduling meeting", "Agreed at the Dec meeting", "Team decision")
# Holds and requests moved to Groups & holds (Program schedules, the Groups & Military calendar, its Holds tab): the
# roles that follow holds get one quiet line linking there.
HOLDS_LINK = "Holds and requests are on Program schedules, Groups & Military, Holds."
HOLDS_ROLES = ("Group reservations", "Lodge & operations", "Leadership")
DAYS = 14           # Next 14 days: what the page opens on, the menu's count (ui.CONFLICT_DAYS) and Home's
ROWS = 25           # rows drawn at first; "Show 25 more" adds as many again
CARDS = ROWS        # the old name
RANGES = (("week", "This week"), ("next", "Next week"), ("14", f"Next {DAYS} days"))
RANGE_KEY, CUSTOM, KINDS_KEY, OPEN, LIMIT = "conf_range", "conf_dates", "conf_kinds", "conf_open", "conf_limit"
FIX_CACHE = "_rb_fix_options"
JUST = "_rb_conf_just"  # {hit key: what a click just did to it}: said under its row, or in its place once it left
VIEW = "_rb_conf_view"  # the dates and kind the list was drawn with (a line about a click keeps to them)
JUST_MAX = 20
MISSING_WHY = "Pick why it's fine as booked."
SIGNED_UP = "{n} signed up: ask Salesforce's admin to move it"
PRINT_CSS = """<style>
@media print {
  [data-testid="stSidebar"], [data-testid="stHeader"], header, [data-testid="stToolbar"], .rb-topbar, .rb-strip,
  [data-testid="stButton"], [data-testid="stPopover"], .st-key-rb_conf_print_back, .st-key-rb_skip,
  [data-testid="stPageLink"], [data-testid="stDecoration"] { display:none !important; }
  [data-testid="stMain"] .block-container { padding:0 !important; max-width:none !important; }
  .rb-print-table { font-size:10pt; }
}
</style>"""
PAGE_CSS = """<style>
[class*="st-key-rb_cr_"] { position:relative; border-left:4px solid transparent; border-radius:6px;
  padding:.25rem .5rem .3rem .55rem; margin:0; gap:0 !important; }
[class*="st-key-rb_cr_"]:has(.rb-cr-on) { border-left-color:var(--rb-heading); background:var(--rb-today); }
[class*="st-key-rb_cr_"]:hover { background:var(--rb-today); }
[class*="st-key-rb_cr_"] [data-testid="stElementContainer"], [class*="st-key-rb_cr_"] .stButton,
[class*="st-key-rb_cr_"] [data-testid="stButton"] { position:static; }
[class*="st-key-rb_cr_"] [data-testid="stBaseButton-tertiary"] { padding:0 !important; }
[class*="st-key-rb_cr_"] button { position:static; justify-content:flex-start; text-align:left; min-height:0;
  padding:0; width:100%; color:var(--rb-ink); font-weight:600; }
[class*="st-key-rb_cr_"] button > div, [class*="st-key-rb_cr_"] button [data-testid="stMarkdownContainer"] {
  justify-content:flex-start; text-align:left; width:100%; }
[class*="st-key-rb_cr_"] button p { text-align:left; font-weight:600; color:var(--rb-ink); }
[class*="st-key-rb_cr_"] button::after { content:""; position:absolute; inset:0; z-index:1; }
[class*="st-key-rb_cr_"]:has(button:focus-visible) { outline:2px solid var(--rb-heading); outline-offset:1px; }
[class*="st-key-rb_cr_"] button:focus-visible { outline:none; box-shadow:none; }
[class*="st-key-rb_cr_"] > [data-testid="stElementContainer"]:last-child [data-testid="stMarkdownContainer"] {
  margin-bottom:0 !important; }
[class*="st-key-rb_cr_"] .rb-cr-2 { color:var(--rb-muted); font-size:.85rem; line-height:1.35; margin:.05rem 0 0 0; }
.rb-cr-2 .rb-cr-late { color:var(--rb-heading); font-weight:700; }
.rb-cr-fine { color:var(--rb-muted); }
h3.rb-cp-title { line-height:1.3 !important; margin:.1rem 0 .35rem 0 !important; padding:0 !important; }
.rb-pane-label { font-weight:700; color:var(--rb-heading); margin:.5rem 0 .1rem 0; }
.rb-cp-meta { display:flex; flex-wrap:wrap; gap:.15rem .7rem; color:var(--rb-ink); margin:.05rem 0 .3rem 0; }
.rb-cp-meta .rb-cr-late { color:var(--rb-heading); font-weight:700; }
.rb-cp-why { color:var(--rb-muted); font-size:.85rem; margin:.1rem 0 .3rem 0; }
.st-key-conf_kinds_box [data-testid="stButtonGroup"] > div { row-gap:.3rem; }
/* A kind's words wrap between words inside its chip where the row is narrower than they are (a phone with larger,
   readable text), never cut with "..."; the chip grows to hold them, as Home's chips do on a phone. */
.st-key-conf_kinds_box [data-testid="stButtonGroup"] button { max-width:100%; height:auto !important; }
.st-key-conf_kinds_box [data-testid="stButtonGroup"] button p { white-space:normal; overflow:visible;
  text-overflow:clip; }
/* The dates and Print take their room from the start: Streamlit draws a segmented control a moment after the rest,
   and the title's row then wrapped again under the reader's eye (Wave 22). Sizes in rem follow the text size. */
.st-key-conf_range:not(:has([data-testid="stButtonGroup"])) { min-width:min(20rem, 100%); min-height:2.5rem; }
.st-key-conf_print { min-width:min(11.75rem, 100%); }
/* The Rules tab: a rule a sentence, a box where its number goes, its words wrapping between words around the boxes. */
[class*="st-key-rb_rule_"] { border-bottom:1px solid var(--rb-border); padding:.35rem 0 .6rem 0; }
[class*="st-key-rb_rule_"] [data-testid="stMarkdownContainer"] { margin-bottom:0 !important; }
[class*="st-key-rb_rule_"] [data-testid="stMarkdownContainer"] p { margin-bottom:0 !important; }
[class*="st-key-rb_rs_do_"] { row-gap:.2rem !important; }
[class*="st-key-rb_rs_do_"] > [data-testid="stElementContainer"]:first-child { flex:1 1 14rem; min-width:0; }
p.rb-rs-sentence { margin:0 !important; line-height:1.5; }
[class*="st-key-rb_rs_s_"] { row-gap:.3rem !important; }
[class*="st-key-rb_rs_s_"] [data-testid="stElementContainer"] { min-width:0; max-width:100%; }
.rb-rs-t { line-height:1.5; }
[class*="st-key-rb_rs_s_"] [data-testid="stElementContainer"]:has(.rb-rs-punct) { margin-left:-.4rem; }
.rb-rs-label { color:var(--rb-muted); font-size:.8rem; white-space:nowrap; }
.rb-rs-meta { color:var(--rb-muted); font-size:.85rem; line-height:1.4; }
.rb-rs-preview { color:var(--rb-heading); font-weight:600; font-size:.9rem; line-height:1.4; }
/* The title keeps room for its word and Help: where the dates and Print for the meeting don't fit beside it (a
   tablet, large text), they take a line of their own instead of squeezing "Conflicts" until it breaks. */
[data-testid="stLayoutWrapper"]:has(> .st-key-rb_title_conflicts) { min-width:min(100%, 15rem) !important; }
/* The open conflict's pane: where Ways to fix it has no room for its buttons beside their words (a tablet, large
   text), they go under the words, never in a column so narrow that a label breaks inside a word. */
.st-key-rb_conf_pane { container:rb-cpane / inline-size; }
@container rb-cpane (max-width: 26rem) {
  .st-key-rb_conf_pane [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-rb_decide_"]) {
    flex-wrap:wrap !important; row-gap:.35rem !important; }
  .st-key-rb_conf_pane [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-rb_decide_"]) >
    [data-testid="stColumn"] { flex:1 1 100% !important; width:100% !important; min-width:100% !important; } }
</style>"""


def _t(text) -> str:
    """Words for the page, escaped, that never split a time, a date or a name across lines ("12:45 PM",
    "Jan 11, 2027", "Harper C.", "Ski & Snowboard") nor start a line with "·" (ui.keep_together)."""
    return html.escape(ui.keep_together(str(text)))


def _label(text: str) -> str:
    """Words for a button's label: Markdown's marks kept as they are (a label is Markdown, never HTML)."""
    out = str(text)
    for ch in "\\*_[]#$`~":
        out = out.replace(ch, "\\" + ch)
    return out


# ---------------------------------------------------------------------------
# What a hit is about, in words
# ---------------------------------------------------------------------------
def _when(v: dict) -> str:
    """"Wed Dec 9", or "Week of Mon Dec 7" for the rules that judge a whole week."""
    day = f"{v['date']:%a %b} {v['date'].day}"
    return f"Week of {day}" if v.get("rule_id") in rules.WEEKLY_RULES else day


def _named(ev, ctx: ui.Context, cut: int = 60) -> str:
    """A booking's title as Home names it (ui.title_words: "Archery · Morning Group", "Winter Club", never "AR -
    Morning Group"), cut at `cut` characters with "…" only past that."""
    title = (ui.title_words(ev, ctx) or str(ev.get("title") or "")) if ev is not None else ""
    title = title or "the booking"
    return title if len(title) <= cut else title[:cut - 3].rstrip() + "…"


def _named_title(raw: str) -> str:
    """A title Roundup has only as words (a published move's), said as Home says it (words.title: its program's code
    in words, a code Roundup doesn't know dropped)."""
    from .. import words
    return words.title({"title": raw}) or str(raw or "")


def _events_of(v: dict, ctx: ui.Context) -> list[dict]:
    """The hit's bookings, soonest first, each once: a Salesforce offering whose Outlook or sheet twin says who
    teaches it is that row (ui.Context.kept_ids), as on every other page."""
    kept = getattr(ctx, "kept_ids", None)
    ids = kept(v["event_ids"]) if kept is not None else v["event_ids"]
    found = [ctx.by_id[i] for i in ids if i in ctx.by_id]
    return sorted(found, key=lambda e: e["start"])


def _approver(rule_id: str) -> str:
    """Who decides the rule's hits: the catalog's exception approver, and Leadership too for a program manager's
    rules (rulesettings.answers_for; the owner, Dec 21, 2026)."""
    who = rulesettings.decider(rule_id)
    return f"{who} or {rulesettings.LEADERSHIP}" if who == rulesettings.PROGRAM_MANAGER else who


def _departments(v: dict, ctx: ui.Context) -> list[str]:
    """The programs a hit is about (rulesettings.hit_departments)."""
    return rulesettings.hit_departments(v, ctx.by_id, ctx.snap.staff)


def _programs(v: dict, ctx: ui.Context) -> str:
    depts = _departments(v, ctx)
    return ui.programs_phrase(depts) if depts else ""


def _names(ctx: ui.Context) -> dict:
    """Staff id -> name of the people a clash may name: volunteers are left out, so they're never named
    (clash.staff_names)."""
    return clash.staff_names(ctx.snap.staff)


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
    return f"Move “{_named_title(w['title'])}” to {_span_words(w['to'])} in {ui.source_name(w['source'])} too"


# A person's own hit about their hours, said to them (a staff member or volunteer looking at their own): the
# rule's words (rules.py) are for planners and speak about the person.
OWN_RULES = ("outside_availability",)
PERSONAL = ("Staff member", "Volunteer")


def _own(v: dict, ctx: ui.Context) -> bool:
    name = ctx.view.staff_name
    return (ctx.view.role in PERSONAL and bool(name) and v.get("rule_id") in OWN_RULES
            and str(v.get("subject") or "") == name)


def _to_you(v: dict, ctx: ui.Context) -> tuple[str, str]:
    """(heading, words) for a person's own hit, in the second person: "Check you can do “Archery · Morning Group”",
    "This lesson is outside the hours you gave. Update your weekly hours on My availability or tell your
    program manager." """
    evs = _events_of(v, ctx)
    ev = evs[0] if evs else None
    title = f"“{_named(ev, ctx)}”" if ev is not None else "this booking"
    noun = "lesson" if ev is not None and ev.get("event_type") in C.PROGRAM_EVENT_TYPES else "booking"
    return (f"Check you can do {title}", f"This {noun} is outside the hours you gave. Update your weekly hours on "
                                         "My availability or tell your program manager.")


def _open_now(r: dict) -> bool:
    """A conflict still waiting for a decision: not a check, not settled, nobody on it."""
    return r["severity"] == "conflict" and str(r.get("review_state") or "") not in ("in_hand", fixes.WAITING)


def _item(r: dict, ctx: ui.Context, today: date, now: datetime | None, copies=None, names: dict | None = None) -> dict:
    """One hit with what the page shows about it: its headline (clash.headline: every booking named as Home names it,
    a person by first name and initial), decide-by, whether it's yours to decide and its kind (clash.kind_of)."""
    r = dict(r)
    r["bucket"] = _bucket(r)
    names = _names(ctx) if names is None else names
    r["head"] = clash.headline(r, ctx.by_id, names=names, resources=ctx.snap.resources)
    r["subject_words"] = clash.subject_words(str(r.get("rule_id") or ""), str(r.get("subject") or "").strip(), names,
                                             ctx.snap.resources)
    # A move published in Roundup that a copy in another system hasn't caught up with: say what's left.
    r["waiting"] = fixes.waiting_on(r, ctx.snap.events, ctx.plans, copies=copies or {}) \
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
    r["kind"] = clash.kind_of(r, r["yours"])
    return r


def _items(all_v: pd.DataFrame, ctx: ui.Context, first: date, last: date, today: date,
           now: datetime | None = None) -> list[dict]:
    """Hits in the dates, each with its headline, decide-by, whether it's yours to decide (rulesettings.yours) and
    its kind, soonest decide-by first, conflicts before checks, then the most urgent rule."""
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
    names = _names(ctx)
    out = [_item(r, ctx, today, now, copies, names) for r in v.to_dict("records")]
    urgency = {rid: i for i, rid in enumerate(rules.RULE_URGENCY)}
    rank = {"conflict": 0, "check": 1, "cleared": 2, "approved": 3}
    return sorted(out, key=lambda r: (r["due"], rank.get(r["severity"], 4), urgency.get(r["rule_id"], 99), r["key"]))


def _due_words(r: dict) -> str:
    return f"Overdue: decide by {r['due_text']}" if r["overdue"] else f"Decide by {r['due_text']}"


# ---------------------------------------------------------------------------
# The dates and the bottom line
# ---------------------------------------------------------------------------
def _today(ctx: ui.Context) -> date:
    """The first day the page counts, as the menu's count does (ui.decisions_due): today, inside the dates loaded."""
    lo, hi = ui.covered_dates(ctx)
    return min(max(lo, ctx.default_day), hi)


def range_dates(ctx: ui.Context, which: str) -> tuple[date, date]:
    """(first, last) for a choice: "week" today to Sunday, "next" Monday to Sunday, "14" today and the 13 days after
    (DAYS); the dates To do's Review opened on for "custom"; always inside the dates loaded."""
    lo, hi = ui.covered_dates(ctx)
    today = _today(ctx)
    if which == "custom" and isinstance(st.session_state.get(CUSTOM), (list, tuple)):
        first, last = st.session_state[CUSTOM][0], st.session_state[CUSTOM][-1]
    elif which == "week":
        first, last = today, today + timedelta(days=6 - today.weekday())
    elif which == "next":
        first = today + timedelta(days=7 - today.weekday())
        last = first + timedelta(days=6)
    else:
        first, last = today, today + timedelta(days=DAYS - 1)
    first, last = max(first, lo), min(last, hi)
    return (first, last) if first <= last else (min(first, hi), min(first, hi))


def checking_words(words: str) -> str:
    """What the page says while it works out the hits, when that takes over half a second: "Checking the rules for
    the next 14 days…", "Checking the rules for this week…"."""
    said = words[3:] if words.startswith("in the next") else words
    return f"Checking the rules {'for ' if not said.startswith('from') else ''}{said}…"


FIXES_WAIT = "Working out ways to fix it…"


def range_words(which: str, first: date, last: date) -> str:
    """'this week', 'next week', 'in the next 14 days', or 'from Dec 16 to Dec 22'."""
    return {"week": "this week", "next": "next week", "14": f"in the next {DAYS} days"}.get(
        which, f"from {first:%b} {first.day} to {last:%b} {last.day}")


def _which() -> str:
    which = st.session_state.get(RANGE_KEY) or "14"
    if which == "custom" and not isinstance(st.session_state.get(CUSTOM), (list, tuple)):
        which = "14"
    return which if which in ("week", "next", "14", "custom") else "14"


def _range_label(which: str) -> str:
    if which == "custom":
        got = st.session_state.get(CUSTOM)
        if isinstance(got, (list, tuple)) and got:
            a, b = got[0], got[-1]
            return f"{a:%b} {a.day}–{b:%b} {b.day}" if a.month != b.month else f"{a:%b} {a.day}–{b.day}"
    return dict(RANGES).get(which, which)


def _range_changed() -> None:
    """Another range picked (a callback): To do's dates go, and the list starts again from its top."""
    if st.session_state.get(RANGE_KEY) != "custom":
        st.session_state.pop(CUSTOM, None)
    for k in (LIMIT, OPEN):
        st.session_state.pop(k, None)


def _decider_words(who: str, n: int, viewer: str) -> str:
    """The role `n` hits wait on, in words: "Leadership", "Lodge & operations", "the volunteer team", "a program
    manager" ("another program manager" to a program manager, whose own programs' hits are theirs)."""
    if who == rulesettings.PROGRAM_MANAGER:
        if viewer == rulesettings.PROGRAM_MANAGER:
            return "another program manager" if n == 1 else "other program managers"
        return "a program manager" if n == 1 else "program managers"
    return rulesettings.ROLE_WORDS.get(who, who) or "another team"


def _tally(others: list[dict]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for r in others:
        who = rulesettings.decider(r["rule_id"])
        counts[who] = counts.get(who, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def _waiting_on(others: list[dict], viewer: str) -> str:
    """'Leadership (3) and Lodge & operations (2)': whom the hits that aren't yours wait on, the most first."""
    parts = [f"{_decider_words(who, n, viewer)} ({n})" for who, n in _tally(others)]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _waiting_counts(others: list[dict], viewer: str) -> str:
    """'Lodge & operations 19, Leadership 8, other program managers 2', the most first."""
    return ", ".join(f"{_decider_words(who, n, viewer)} {n}" for who, n in _tally(others))


def _mine(items: list[dict]) -> list[dict]:
    """The conflicts that are yours to decide and still need it: the bottom line's first number, the menu's."""
    return [r for r in items if r["yours"] and _open_now(r)]


def _others(items: list[dict]) -> list[dict]:
    """The conflicts another team decides (in hand or not): "wait on others", the kind Waiting on others."""
    return [r for r in items if r["kind"] == "waiting"]


def bottom_line(items: list[dict], words: str, viewer: str) -> list[str]:
    """The bottom line's parts: '26 yours to decide in the next 14 days', '29 wait on others (Lodge & operations 19,
    ...)', '2 in hand'."""
    mine, others = _mine(items), _others(items)
    held = [r for r in items if r["yours"] and r["severity"] == "conflict" and not _open_now(r)]
    if not mine and not others and not held:
        return [f"Nothing needs a decision {words}."]
    parts = [f"{len(mine)} yours to decide {words}" if mine else f"Nothing is yours to decide {words}"]
    if others:
        parts.append(f"{len(others)} {'waits' if len(others) == 1 else 'wait'} on others "
                     f"({_waiting_counts(others, viewer)})")
    if held:
        parts.append(f"{len(held)} in hand")
    return parts


def _bottom(items: list[dict], words: str, ctx: ui.Context) -> None:
    parts = bottom_line(items, words, ctx.view.role)
    mark = WARN if _mine(items) else (INFO if len(parts) > 1 or parts[0].startswith("Nothing is") else OK)
    sep = "<br>" if ui.is_phone() and len(parts) > 1 else f"<span class='rb-muted'>{ui.NBSP}· </span>"
    body = _t(parts[0]) + (sep + f"{ui.NBSP}· ".join(_t(p) for p in parts[1:]) if len(parts) > 1 else "")
    cls = "rb-bluf-line" + ("" if _mine(items) else " rb-bluf-ok")
    st.markdown(f"<p class='{cls}'>{mark} {body}</p>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# The kinds row and the list
# ---------------------------------------------------------------------------
def kind_counts(items: list[dict]) -> dict[str, int]:
    """Each kind's count (a kind with none is left out): what picking it lists."""
    counts = {k: 0 for k, _ in clash.KINDS}
    for r in items:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    return {k: n for k, n in counts.items() if n}


def listed(items: list[dict], kind: str | None) -> list[dict]:
    """The list for a kind; nothing picked: the conflicts yours to decide (as many as the bottom line says)."""
    if not kind:
        return _mine(items)
    return [r for r in items if r["kind"] == kind]


def _kind_changed() -> None:
    for k in (LIMIT, OPEN):
        st.session_state.pop(k, None)


def _kinds_row(items: list[dict]) -> str | None:
    """The kinds that filter, one pick at a time, each with its count; returns the kind picked (None: nothing)."""
    counts = kind_counts(items)
    if st.session_state.get(KINDS_KEY) not in counts:
        st.session_state[KINDS_KEY] = None
    if not counts:
        return None
    def label(k: str) -> str:  # the count kept with its last word: a narrow row never leaves "5" alone on a line
        return f"{clash.KIND_WORDS[k]}{ui.NBSP}{counts.get(k, 0)}"

    with st.container(key="conf_kinds_box"):
        st.html(kinds_room([label(k) for k in counts], ui.is_phone(), ui.text_scale()))
        st.pills("Kinds of conflict", list(counts), selection_mode="single", key=KINDS_KEY,
                 format_func=label, label_visibility="collapsed", on_change=_kind_changed)
    return st.session_state.get(KINDS_KEY)


# The kinds row's chips, measured in a browser (0.875rem text): about 0.38rem a character and 2rem around it,
# 2rem tall, .5rem apart in a row and .3rem between rows; the row about 330 px wide on a phone, 947 px at 1366 px
# beside the menu.
CHIP_CHAR, CHIP_PAD, CHIP_H, CHIP_GAP, CHIP_ROW_GAP = 0.38, 2.0, 2.0, 0.5, 0.3
KINDS_WIDTH_PX = {True: 330, False: 947}


def kinds_room(labels: list[str], phone: bool, scale: float = 1.0) -> str:
    """The kinds row's height while Streamlit hasn't drawn its chips yet (it draws them a moment after the rest), so
    the list under them doesn't jump down when they come (Wave 22). Only until the chips are there: then the row is as
    tall as they are."""
    width = KINDS_WIDTH_PX[bool(phone)] / (16 * (scale or 1.0))
    rows, used = 1, 0.0
    for text in labels:
        w = CHIP_CHAR * len(text) + CHIP_PAD
        if used and used + CHIP_GAP + w > width:
            rows, used = rows + 1, w
        else:
            used += (CHIP_GAP if used else 0) + w
    tall = rows * CHIP_H + (rows - 1) * CHIP_ROW_GAP
    return (f"<style>.st-key-conf_kinds_box:not(:has([data-testid='stButtonGroup'])) {{ min-height:{tall:.2f}rem; }}"
            "</style>")


def _second_line(r: dict, ctx: ui.Context) -> str:
    """A row's second line: its programs, then by when or where it stands ("Overdue: decide by Tue 4:00 PM" in bold
    navy; "In hand" with a person icon; "Lodge & operations decides"; "Fine as booked · Planned this way")."""
    parts = []
    progs = _programs(r, ctx)
    if progs:
        parts.append(ui.soft_breaks(_t(progs)))
    sev = r["severity"]
    if sev in rules.QUIET:
        parts.append(f"<span class='rb-cr-fine'>{OK} {_t(_fine_words(r, ctx))}</span>")
    elif r.get("review_state") in ("in_hand", fixes.WAITING):
        parts.append(IN_HAND + (f" ({_t(r['reviewed_by'])})" if r.get("reviewed_by") else ""))
    elif sev == "check":
        parts.append(f"{INFO} Check · {_t(_due_words(r).replace('Decide', 'decide', 1))}")
    elif r["overdue"]:
        parts.append(f"<span class='rb-cr-late'>{_t(_due_words(r))}</span>")
    else:
        parts.append(_t(_due_words(r).replace("Decide", "decide", 1)))
    if not r["yours"] and sev not in rules.QUIET:
        who = _approver(r["rule_id"])
        if who:
            parts.append(f"{_t(who)} decides")
    return f"{ui.NBSP}· ".join(parts)


def _first_line(r: dict, ctx: ui.Context) -> str:
    """A row's first line: when, then what ("Wed 12:45 PM · Rowan D. on two lessons")."""
    when = clash.when_words(r, ctx.by_id)
    what = r["head"] if r.get("to_you") else clash.what_words(r, ctx.by_id, _names(ctx), ctx.snap.resources)
    return f"{when} · {what}" if when else what


def _open_row(key: str) -> None:
    st.session_state[OPEN] = key


def _more() -> None:
    """Show 25 more (a callback): as many rows again, in the one run the click starts."""
    st.session_state[LIMIT] = st.session_state.get(LIMIT, ROWS) + ROWS


def _row(r: dict, ctx: ui.Context, is_open: bool) -> None:
    h = ui.wkey(r["key"])
    first = _first_line(r, ctx)
    with st.container(key=f"rb_cr_{h}", gap=None):
        k = f"cr-{h}"
        st.button(_label(ui.keep_together(first)), key=k, type="tertiary", on_click=_open_row, args=(r["key"],),
                  width="stretch")
        ui.name_button(k, f"Open: {first}")
        st.markdown(f"<p class='rb-cr-2'>{_second_line(r, ctx)}</p>"
                    + ("<span class='rb-cr-on' aria-hidden='true'></span>" if is_open else ""),
                    unsafe_allow_html=True)


def _open_key(shown: list[dict], just: dict) -> str | None:
    """The conflict open on the right: the one picked while it's listed; once a fix or an answer took it out, the
    one now in its place (the next); else the first."""
    if not shown:
        return None
    keys = [r["key"] for r in shown]
    picked = st.session_state.get(OPEN)
    if picked in keys:
        return picked
    j = just.get(picked) if picked else None
    if j is not None:
        return keys[min(j["pos"], len(keys) - 1)]
    return keys[0]


def _list(ctx: ui.Context, shown: list[dict], total: int, title: str, rows: list, open_key: str | None,
          phone: bool, empty: str) -> None:
    ui.section(title)
    if not total and not rows:
        st.markdown(f"<div class='rb-ok'>{OK} {_t(empty)}</div>", unsafe_allow_html=True)
        return
    with st.container(key="rb_conf_list"):
        for pos, (what, r, j) in enumerate(rows):
            if what == "row":
                _row(r, ctx, r["key"] == open_key)
                if phone and r["key"] == open_key:
                    with st.container(border=True, key=f"rb_conf_open_{ui.wkey(r['key'])}"):
                        hit_pane(ctx, r, page=PAGE, key="cp", phone=True)
            else:
                _stand_in(j, r, ctx)
        if total > len(shown):
            st.button(f"Show {min(ROWS, total - len(shown))} more", key="conf_more", icon=":material/expand_more:",
                      on_click=_more, help=f"Showing {len(shown)} of {total}, soonest first.")


def _rows(in_list: list[dict], shown: list[dict], present: dict[str, dict],
          just: dict[str, dict]) -> list[tuple[str, dict | None, dict | None]]:
    """The list in order, as ("row" | "left" | "gone", hit, what a click just did): a row for each hit shown; a
    stand-in where a click just took a hit out of this list (still a hit, now under another kind); one for a hit a
    ready-made fix settled (no longer a hit at all), back where its row was."""
    on = {r["key"] for r in shown}
    rows: list[tuple[str, dict | None, dict | None]] = [("row", r, just.get(r["key"])) for r in shown]
    left = [(k, j) for k, j in just.items() if k not in on]
    by_key = {r["key"]: r for r in in_list}
    for k, j in sorted(left, key=lambda kj: kj[1]["pos"]):
        if k in by_key:
            continue  # still in this list, past the rows shown
        what = "left" if k in present else "gone"
        rows.insert(min(j["pos"], len(rows)), (what, present.get(k), j))
    return rows


# ---------------------------------------------------------------------------
# The open conflict
# ---------------------------------------------------------------------------
def _fix_kind(rule_id: str) -> str:
    """Which part of the Assign pop-up "Fill it another way" opens on (fixes.fix_kind)."""
    return fixes.fix_kind(rule_id)


def _replaces(v: dict, ev: dict, kind: str, ctx: ui.Context) -> str:
    """The person or resource in the conflict, as the event lists it (the pop-up's "Instead of"; fixes.replaces_of)."""
    return fixes.replaces_of(v, ev, kind, ctx.snap.staff, ctx.snap.resources)


def _fix_it(event_id: str, kind: str, replaces: str, why: str = "", hit: str = "", page: str = PAGE) -> None:
    """Fill it another way (a callback): the Assign pop-up (views/fill.py), on the one in the conflict to be
    replaced, why in words, this hit's ready-made fixes for the booking first among its picks."""
    assign._open_assign(event_id, kind, replaces, why, page=page, hit=hit)


def _move_it(event_id: str, page: str = PAGE, why: str = "", rule: str = "") -> None:
    """Move it (a callback): Change this booking, on When (views/edit.py), its top line saying what it was opened to
    fix (`why`, the conflict's headline; edit.top_line marks it Conflict or Check by `rule`'s hit on the booking)."""
    from . import edit
    edit.open_edit(event_id, field="when", page=page, why=why, rule=rule)


def _cached(ctx: ui.Context, ident: tuple, work):
    """Fixes take a second or two to judge: keep them until anything they read changes, the clock's quarter hour
    too (a move offered to a block that has since started is no longer offered)."""
    stamp = (*ident, ctx.store.version() if ctx.store is not None else 0, str(ctx.snap.refreshed_at),
             ctx.view.role, catalog.overrides_key(),
             pd.Timestamp(todo.now_for(ctx.snap.mode, ui.today(ctx))).floor("15min"))
    cache = st.session_state.setdefault(FIX_CACHE, {})
    if stamp not in cache:
        cache[stamp] = work()
        while len(cache) > 40:
            cache.pop(next(iter(cache)))
    return cache[stamp]


def _title(v: dict) -> str:
    """The open conflict's heading: what to do, or for a settled one what it was."""
    if v["severity"] in ("approved", "cleared"):
        subject = str(v.get("subject") or "").strip()
        subject = str(v.get("subject_words") or subject)  # "Bus 05", "Pat E." (_item)
        return f"{subject}: {v['rule']}" if subject else v["rule"]
    return v["head"]


def _remember(v: dict, h: str, pos: int, kind: str, msg: str, shows: tuple | None = None,
              undo: list | None = None) -> None:
    """Keep what a click just did to a hit, for its row or its stand-in, while the dates and kind stay. `shows`:
    (event ids, staff ids, draft) of a ready-made fix, for the links under its line; `undo`: [(row id, saved row)]
    that fix added, for its own Undo."""
    just = st.session_state.setdefault(JUST, {})
    just.pop(v["key"], None)  # the newest last
    pos = _pos_of(v["key"], pos)
    just[v["key"]] = {"h": h, "pos": pos, "kind": kind, "msg": msg, "title": _title(v),
                      "view": st.session_state.get(VIEW), "shows": shows, "undo": undo or [], "hit": v}
    while len(just) > JUST_MAX:
        just.pop(next(iter(just)))


def _pos_of(key: str, pos: int) -> int:
    """Where a hit stands in the list on screen (VIEW keeps the keys drawn), for its stand-in; `pos` if it isn't."""
    drawn = st.session_state.get("_rb_conf_drawn") or []
    return drawn.index(key) if key in drawn else pos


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
    closes the offers they fill; never one that breaks a conflict itself. What it did stays with the hit's row (or
    in its place once it's settled), with Undo (none when the publish closed offers people were asked to pick up,
    which Undo couldn't open again)."""
    role, now = ctx.view.role, bool(publish) and ctx.can("publish") and not f.breaks_conflict
    closed = 0
    try:
        ids = [ctx.store.add("assignments", role, f"Draft from Conflicts ({why}): {f.label} on {title}",
                             created_by_role=role, status="draft", **row) for row, title in zip(f.rows, titles)]
        if now:
            closed = assign.publish_drafts(ctx, "assignments", ids, f"Published from Conflicts ({why}): {f.label}") or 0
    except NotAllowed as e:
        assign.note(str(e), where or f"cc-{h}", ok=False)
        return
    done = f.done.replace(fixes.SAVED, fixes.PUBLISHED) if now else f.done
    if now and f.solves:
        done = f"Settled: {done[:1].lower() + done[1:]}"
    shows = ([str(r["event_id"]) for r in f.rows], [str(r["value"]) for r in f.rows if r.get("kind") == "staff"],
             not now)
    undo = [] if closed else [(i, rstore.saved_row(ctx.store.get("assignments", i))) for i in ids]
    if hit is not None:
        _remember(hit, h, pos, "fix", done, shows, undo)
    else:
        assign.note(done, where, shows=shows)


def _undo_fix(ctx: ui.Context, key: str) -> None:
    """Undo (a callback): take back the rows a ready-made fix just added, only as they were saved
    (store.saved_row); one changed or taken back since is left alone, and it says there's nothing to undo."""
    j = st.session_state.get(JUST, {}).get(key)
    if not j or not j.get("undo"):
        return
    gone = []
    try:
        for rid, expect in j["undo"]:
            if ctx.store.remove("assignments", int(rid), ctx.view.role, f"Undone from Conflicts: {j['title']}",
                                expect=expect):
                gone.append(int(rid))
    except NotAllowed as e:
        assign.note(str(e), f"cc-{j['h']}", ok=False)
        return
    j["undo"], j["shows"] = [], None
    if gone:
        assign.forget_undone(gone)
        j["kind"], j["msg"] = "undone", "Undone: it's back as it was."
    else:
        j["kind"], j["msg"] = "undone", assign.NOTHING_TO_UNDO


def _signed_up(ev: dict | None, ctx: ui.Context) -> int:
    """How many people signed up for a booking (its own sign-ups, or its Salesforce twin's: ctx.with_sign_ups)."""
    if ev is None:
        return 0
    evs = ctx.snap.events
    frame = ctx.with_sign_ups(evs[evs["event_id"] == ev["event_id"]]) if hasattr(ctx, "with_sign_ups") else None
    row = frame.iloc[0] if frame is not None and not frame.empty else ev
    n = row.get("booked") if hasattr(row, "get") else None
    try:
        return int(n) if n is not None and not pd.isna(n) and int(n) > 0 else 0
    except (TypeError, ValueError):
        return 0


def _moves_signed_up(f: fixes.Fix, ctx: ui.Context) -> int:
    """People signed up for a booking this fix moves (0: it moves none, or nobody signed up)."""
    return max((_signed_up(ctx.by_id.get(r["event_id"]), ctx) for r in f.rows if r.get("kind") == planning.MOVE),
               default=0)


def order_ways(found: list[fixes.Fix], ctx: ui.Context) -> list[tuple[fixes.Fix, int]]:
    """The fixes best first, each with the people signed up for a booking it moves; a move of a booking people
    signed up for goes last (it's never one click: Salesforce's admin moves it)."""
    marked = [(f, _moves_signed_up(f, ctx)) for f in found]
    return [x for x in marked if not x[1]] + [x for x in marked if x[1]]


def _ways(found: list[fixes.Fix], words: str, ctx: ui.Context, key: str, why: str, hit: dict | None = None,
          pos: int = 0, where: str = "", hold_first: bool = False) -> tuple | None:
    """The ready-made fixes, best first: a button each, what it changes and what it would break. `hit`: the
    conflict's own hit (what a fix did is said under its row); otherwise it's said at `where`. `hold_first` (a
    pop-up): the first fix's words only, its buttons handed back for the pop-up's footer (way_buttons), so they stay
    on screen."""
    if not found:
        st.markdown(f"<div class='rb-attn rb-attn-check'><span class='rb-kind'>{INFO} No ready-made fix.</span> "
                    f"{html.escape(words)}</div>", unsafe_allow_html=True)
        return None
    can = ctx.can("assignments") and ctx.store is not None
    if not can:
        st.caption(f"Viewing as {ctx.view.role}: a program manager or Leadership puts these in place.")
    held = None
    for i, (f, signed) in enumerate(order_ways(found, ctx)):
        best = i == 0 and f.solves and not f.breaks and not signed
        titles = tuple(_named(ctx.by_id[r["event_id"]], ctx, cut=200) if r["event_id"] in ctx.by_id
                       else r["event_id"] for r in f.rows)
        args = (ctx, f, titles, why, hit, key, pos, where)
        if hold_first and i == 0:
            st.markdown(_way_html(f, best, signed), unsafe_allow_html=True)
            held = (ctx, f, signed, key, i, args, can, why)
            continue
        # The same buttons as the Assign form (assign.save_buttons): a program manager's Assign and publish and
        # Save as a draft; Leadership's one click is published at once (store.AT_ONCE); a draft only when the fix
        # breaks a conflict itself, or moves a booking people signed up for.
        with ui.decision_row(_way_html(f, best, signed), f"way-{key}-{i}"):
            way_buttons(ctx, f, signed, key, i, args, can, why)
    return held


def way_buttons(ctx: ui.Context, f: fixes.Fix, signed: int, key: str, i: int, args: tuple, can: bool, why: str) -> None:
    """One ready-made fix's buttons, as the Assign form has them (_ways draws them beside its words; a pop-up's footer
    draws the first one's)."""
    k = f"fix-{key}-{i}"
    if signed:
        st.button("Save as a draft", key=k, icon=":material/edit_note:", disabled=not can, on_click=_apply,
                  args=(*args, False), help="Make the change request on Prepare files: Salesforce's admin "
                                            "moves a booking people signed up for.")
        ui.name_button(k, f"Save as a draft: {f.label}, {why}")
    elif f.breaks_conflict or not ctx.can("publish"):
        label = "Save as a draft anyway" if f.breaks_conflict else "Save as a draft"
        st.button(label, key=k, type="secondary", icon=":material/edit_note:", disabled=not can, on_click=_apply,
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


def _way_html(f: fixes.Fix, best: bool, signed: int = 0) -> str:
    """One ready-made fix in words: what it is ("Move to Van 14", the first that settles it and breaks nothing
    marked Best fit), what it changes, then what it would break; a move of a booking people signed up for says so."""
    if f.breaks:
        sort = "a conflict" if f.breaks_conflict else "a check"
        breaks = f"{WARN if f.breaks_conflict else INFO} What it would break: {', '.join(f.breaks)} ({sort})."
    else:
        breaks = f"{OK} What it would break: nothing."
    partial = "" if f.solves else f" {INFO} It helps, but doesn't settle this on its own."
    mark = f"<span class='rb-muted'>{ui.NBSP}· Best{ui.NBSP}fit</span>" if best else ""
    who = (f"<div><strong>{INFO} {html.escape(SIGNED_UP.format(n=ui.plural(signed, 'person', 'people')))}"
           "</strong></div>") if signed else ""
    return (f"<div class='rb-way{' rb-way-best' if best else ''}'><strong>{html.escape(ui.keep_together(f.label))}"
            f"</strong>{mark}<div>{html.escape(ui.keep_together(f.changes))}</div>{who}"
            f"<span class='rb-way-breaks'>{html.escape(ui.keep_together(breaks + partial))}</span></div>")


def _sees_fixes(ctx: ui.Context) -> bool:
    """Ready-made fixes weigh colleagues' hours and usual days: only for a role that plans (and Leadership)."""
    return ctx.can("assignments") or ctx.view.role == rulesettings.LEADERSHIP


def _ways_to_fix(v: dict, ctx: ui.Context, h: str, pos: int = 0, page: str = PAGE,
                 hold_first: bool = False) -> tuple | None:
    """Ways to fix it, for this one conflict only (worked out when it's open, kept in FIX_CACHE): the ready-made
    fixes, then Fill it another way and Move it. `hold_first` (a pop-up): the first fix's buttons are handed back
    for the footer (_ways)."""
    if not _sees_fixes(ctx):
        return None
    st.markdown("<p class='rb-pane-label'>Ways to fix it</p>", unsafe_allow_html=True)
    # A ski sheet lesson's swaps and adds come from its Who could cover lists (skicover: checked off for it).
    with st.spinner(FIXES_WAIT):  # drawn only past half a second: a fix kept from before never shows it
        found, words = _cached(ctx, ("hit", v["key"]), lambda: fixes.options(
            v, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, today=ui.today(ctx),
            ski=skicover.inputs(ctx.snap), now=todo.now_for(ctx.snap.mode, ui.today(ctx))))
    held = _ways(found, words, ctx, h, v["rule"], hit=v, pos=pos, hold_first=hold_first)
    _other_ways(v, ctx, h, page)
    return held


def _other_ways(v: dict, ctx: ui.Context, h: str, page: str) -> None:
    """Fill it another way (the Assign pop-up, on the one in the conflict) and Move it (Change this booking, on
    When), for each booking they can change; never on time off or a closure."""
    if not (ctx.can("assignments") and ctx.store is not None):
        return
    from . import edit
    kind = _fix_kind(v["rule_id"])
    evs = [e for e in _events_of(v, ctx) if e.get("event_type") not in ("time off", rules.CLOSURE)]
    several = len(evs) > 1
    with st.container(horizontal=True, gap="small", key=f"ccother-{h}"):
        for ev in evs:
            # The booking in words, as the clash above draws it ("Indoor Climbing · Sample Scout Troop", cp3a #30).
            eid, short, named = ev["event_id"], _named(ev, ctx), _named(ev, ctx, cut=200)
            tail = f": {short}" if several else ""
            if kind:
                k = ui.wkey("fixit", h, eid)
                repl = _replaces(v, ev, kind, ctx)
                st.button(_label("Fill it another way" + tail), key=k, icon=":material/person_search:",
                          on_click=_fix_it,
                          args=(eid, kind, repl, fixes.why_of(v, kind, repl, ctx.snap.staff) if repl else "",
                                str(v["key"]), page),
                          help="Opens Fill this booking with the one in this conflict picked to be replaced and the "
                               "best picks first.")
                ui.name_button(k, f"Fill it another way: {named}")
            if edit.can_change(ctx, ev) and edit.fields_for(ev).get("when") == edit.EDITS:
                k = ui.wkey("moveit", h, eid)
                st.button(_label("Move it" + tail), key=k, icon=":material/schedule:", on_click=_move_it,
                          args=(eid, page, move_why(v, ev, ctx), str(v["rule_id"])),
                          help="Opens Change this booking on its time: see what a new time fixes and breaks before you "
                               "save it.")
                ui.name_button(k, f"Move it: {named}")


def move_why(v: dict, ev: dict, ctx: ui.Context) -> str:
    """Change this booking's top line when Move it opens it on `ev`: the conflict's headline, its bookings named
    (clash.headline), when it is about this booking, else the problem itself (cp3a #30), never "Move “another
    booking” …" over this one: "Too many programs in the 10:30 AM block", or the hit's first sentence."""
    import re
    head = clash.headline(v, ctx.by_id, names=_names(ctx), resources=ctx.snap.resources)
    quoted = re.findall(r"“([^”]+)”", head)
    shown = {str(ev.get("title") or ""), ui.title_words(ev, ctx), _named(ev, ctx)}
    if not quoted or shown & set(quoted):
        return head
    rid, subject = str(v.get("rule_id") or ""), str(v.get("subject") or "").strip()
    if rid == "block_capacity" and subject:
        return f"Too many programs in the {subject.split('–')[0].strip()} block"
    return rules._first_sentence(v.get("message")) or rules.rule_name(rid)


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
                f"</strong> Roundup moved “{html.escape(_named_title(w['title']))}” to "
                f"{html.escape(_span_words(w['to']))} "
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
    head = IN_HAND if state == "in_hand" else f"{OK} Fine as booked"
    tail = " · ".join(x for x in (v.get("reviewed_by") or "", at, note) if x)
    return f"<div class='rb-note'><span><strong>{head}:</strong> {html.escape(tail)}</span></div>"


def _stamp(text) -> str:
    try:
        t = datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return ""
    return f"{t:%b} {t.day}, {rules.fmt_time(t)}"


def _approval(ctx: ui.Context, key: str) -> dict | None:
    ok = ctx.plans.overrides if ctx.plans is not None else pd.DataFrame()
    if ok is None or ok.empty:
        return None
    hit = ok[(ok["violation_key"] == key) & (ok["status"] == "active")]
    return hit.iloc[-1].to_dict() if not hit.empty else None


def _approval_id(ctx: ui.Context, key: str) -> int | None:
    found = _approval(ctx, key)
    return int(found["id"]) if found is not None else None


def _fine_words(v: dict, ctx: ui.Context) -> str:
    """'Fine as booked · Planned this way (Program manager)': why a settled hit is fine, and who said so."""
    if v["severity"] == "approved":
        found = _approval(ctx, v["key"])
        reason = str((found or {}).get("reason") or "").strip() if found is not None else ""
        reason = "" if reason.lower() == "nan" else reason
        who = v.get("approved_by") or ""
        return " · ".join(x for x in ("Fine as booked", reason or "Allowed", f"({who})" if who else "") if x) \
            .replace(" · (", " (")
    note = str(v.get("review_note") or "").strip()
    who = v.get("reviewed_by") or ""
    return " · ".join(x for x in ("Fine as booked", note) if x) + (f" ({who})" if who else "")


def _scope(v: dict, ctx: ui.Context) -> dict:
    """What the rights checks need about a hit: its programs and the viewer's own (rulesettings.py)."""
    return {"departments": _departments(v, ctx), "mine": ctx.view.programs}


def _withdraw(store, role: str, rid: int, v: dict, scope: dict, h: str, pos: int) -> None:
    try:
        rulesettings.withdraw(store, role, rid, v, **scope)
    except NotAllowed as e:
        _refused(h, e)
        return
    _remember(v, h, pos, "withdrawn", f"Withdrawn: {v['rule']} counts as a conflict again.")


def _review(store, role: str, v: dict, scope: dict, state: str, h: str, pos: int, noted: bool, base: str) -> None:
    """I'm on it: reads the pop-over's note as it is at the click."""
    note = str(st.session_state.get(f"ioi-note-{base}") or "") if noted else ""
    try:
        rulesettings.review(store, role, v, state, "", note, **scope)
    except NotAllowed as e:
        _refused(h, e)
        return
    _remember(v, h, pos, state, "In hand. It still counts until it's fixed.")


def _fine(store, role: str, v: dict, scope: dict, h: str, pos: int, noted: bool, base: str) -> None:
    """Fine as booked (a callback): reads the pop-over's reason and note at the click. Without a reason it saves
    nothing, and the pop-over says so (it stays open)."""
    ss = st.session_state
    reason = ss.get(f"fab-why-{base}") or ""
    if not reason:
        ss[f"fab-miss-{base}"] = True
        return
    note = str(ss.get(f"fab-note-{base}") or "") if noted else ""
    try:
        how, _ = rulesettings.fine_as_booked(store, role, v, reason, note=note, **scope)
    except NotAllowed as e:
        _refused(h, e)
        return
    back = "Withdraw takes it back." if how == "approved" else "Reopen brings it back."
    _remember(v, h, pos, how, f"Fine as booked: {reason}. It's listed under Fine as booked; {back}")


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
    _remember(v, h, pos, "reopened", "Reopened: it's back to decide.")


def _withdraw_button(v: dict, ctx: ui.Context, h: str, pos: int, scope: dict, base: str = "") -> None:
    """Withdraw an approval (Fine as booked: Planned this way or They share it): only the role that may approve it."""
    rid_ = _approval_id(ctx, v["key"])
    if rid_ is None or not rulesettings.may_approve(ctx.view.role, v["rule_id"], **scope):
        return
    ui.action_button("undo", "Withdraw", ui.wkey("unapprove", base or h, v["key"]),
                     f"Withdraw: {v['rule']}, {_when(v)}", on_click=_withdraw,
                     args=(ctx.store, ctx.view.role, rid_, v, scope, h, pos),
                     help="It counts as a conflict again. The change log keeps who approved and withdrew it.")


def _reopen_button(v: dict, ctx: ui.Context, h: str, pos: int, scope: dict, base: str = "") -> None:
    """Reopen a review that still stands, for a role that may (rulesettings.may_reopen)."""
    rid, sev = v["rule_id"], v["severity"]
    raw = v.get("review_state") or ""
    state = raw if raw in rulesettings.REVIEW_STATES else ""
    # A hit marked fine as booked no longer says whether it was a conflict or a check: its rule does.
    was = sev if sev != "cleared" else catalog.state(rid)["severity"]
    if not state or not rulesettings.may_reopen(ctx.view.role, rid, was, v.get("reviewed_by") or "", **scope,
                                                state=state):
        return
    ui.action_button("undo", "Reopen", f"reopen-{base or h}", f"Reopen: {v['rule']}, {_when(v)}", on_click=_reopen,
                     args=(ctx.store, ctx.view.role, v, was, scope, h, pos),
                     help="Back to decide: the review is kept in the change log.")


def fine_reasons(role: str, v: dict, scope: dict) -> tuple[str, ...]:
    """The reasons this role may give for Fine as booked (none: it may not say so): Planned this way and They share
    it where it approves the rule's exceptions, or may clear the hit; The data is wrong where it may clear it."""
    rid, sev = v["rule_id"], v["severity"]
    if sev not in ("conflict", "check"):
        return ()
    approves = sev == "conflict" and rulesettings.may_approve(role, rid, **scope)
    clears = set(rulesettings.clear_reasons(role, rid, sev, **scope))
    return tuple(x for x in rstore.FINE_REASONS if x in clears or (approves and x in rulesettings.APPROVE_REASONS))


def _actions(v: dict, ctx: ui.Context, h: str, pos: int = 0, base: str = "") -> None:
    """I'm on it and Fine as booked (each only for a role that may: rulesettings.py), and on a settled one Reopen or
    Withdraw."""
    if ctx.store is None:
        return
    base = base or h
    role, rid, sev = ctx.view.role, v["rule_id"], v["severity"]
    scope = _scope(v, ctx)
    open_ = sev in ("conflict", "check")
    raw = v.get("review_state") or ""
    state = raw if raw in rulesettings.REVIEW_STATES else ""
    reasons = fine_reasons(role, v, scope) if open_ and raw != fixes.WAITING else ()
    noted = rulesettings.takes_note(rid)
    with st.container(horizontal=True, gap="small", key=f"ccact-{base}"):
        if open_ and state != "in_hand" and raw != fixes.WAITING and rulesettings.may_take_on(role, rid, sev, **scope):
            with st.popover("I'm on it", icon=":material/pan_tool:"):
                _note(f"ioi-note-{base}", noted, ui.hint(*ON_IT_HINTS))
                st.button("Save", key=f"ioi-save-{base}", type="primary", on_click=_review,
                          args=(ctx.store, role, v, scope, "in_hand", h, pos, noted, base))
        if reasons:
            with st.popover("Fine as booked", icon=":material/thumb_up:"):
                st.radio("Why it's fine as booked", reasons, index=None, key=f"fab-why-{base}")
                if st.session_state.pop(f"fab-miss-{base}", False):
                    st.markdown(assign.done_html(MISSING_WHY, ok=False), unsafe_allow_html=True)
                _note(f"fab-note-{base}", noted)
                st.caption("It stays listed under Fine as booked and counts nowhere." + _shared(ctx))
                st.button("Save", key=f"fab-save-{base}", type="primary", on_click=_fine,
                          args=(ctx.store, role, v, scope, h, pos, noted, base))
        if sev == "approved":
            _withdraw_button(v, ctx, h, pos, scope, base)
        _reopen_button(v, ctx, h, pos, scope, base)


# What a click leaves a hit as, for its line to still be true: in hand, fine as booked; withdrawn or reopened,
# open again. A ready-made fix's line holds as long as there's a line to show.
_AFTER = {"in_hand": lambda r: r.get("review_state") in ("in_hand", fixes.WAITING),
          "not_a_problem": lambda r: r["severity"] == "cleared", "cleared": lambda r: r["severity"] == "cleared",
          "approved": lambda r: r["severity"] == "approved",
          "withdrawn": lambda r: r["severity"] != "approved", "reopened": lambda r: r["severity"] in ("conflict", "check")}


def _holds(j: dict, r: dict | None) -> bool:
    if r is None:
        return j["kind"] in ("fix", "undone")
    test = _AFTER.get(j["kind"])
    return test is None or test(r)


def _said(j: dict | None, ctx: ui.Context | None = None) -> None:
    """What a click just did, under the row or in the pane it was made in, with the links to where a ready-made fix
    shows and its Undo."""
    if j is not None:
        st.markdown(assign.done_html(j["msg"]), unsafe_allow_html=True)
        _shows(j, ctx)


def _shows(j: dict, ctx: ui.Context | None) -> None:
    """Under what a ready-made fix did: where it shows now (ui.where_it_shows: "See it on the Calendar (Thu Dec
    31)", the person's week, Open needs while a need is left, or for a draft "Review the draft"), then its Undo."""
    if ctx is None:
        return
    if j.get("shows"):
        ui.draw_links(ui.where_it_shows(ctx, *j["shows"]), f"cc-{j['h']}")
    if j.get("undo") and ctx.store is not None:
        hit_key = (j.get("hit") or {}).get("key")
        if hit_key:
            ui.action_button("undo", "Undo", f"ccundo-{j['h']}", f"Undo: {j['title']}", on_click=_undo_fix,
                             args=(ctx, hit_key))


def _stand_in(j: dict, r: dict | None, ctx: ui.Context) -> None:
    """In place of a row a click just took out of this list (decided, or settled by a fix): one line saying what
    happened, with Undo, Reopen or Withdraw where the role may, so it's undone where it was done."""
    with st.container(border=True, key=f"ccjust-{j['h']}"):
        st.markdown(f"<div class='rb-ok rb-done'>{icons.icon('ok')}<span><strong>{_t(j['title'])}"
                    f"</strong> · {_t(j['msg'])}</span></div>", unsafe_allow_html=True)
        _shows(j, ctx)
        if r is not None and ctx.store is not None and j["kind"] in ("in_hand", "not_a_problem", "cleared",
                                                                     "approved"):
            with st.container(horizontal=True, gap="small", key=f"ccjustact-{j['h']}"):
                scope = _scope(r, ctx)
                if r["severity"] == "approved":
                    _withdraw_button(r, ctx, j["h"], j["pos"], scope, f"j{j['h']}")
                _reopen_button(r, ctx, j["h"], j["pos"], scope, f"j{j['h']}")


def _meta(r: dict, ctx: ui.Context) -> str:
    """'Decide by Wed 12:15 PM · You decide' (or '... · Lodge & operations decides'), the kind of hit and its rule."""
    sev = r["severity"]
    parts = []
    if sev in rules.QUIET:
        parts.append(f"<span>{OK} {_t(_fine_words(r, ctx))}</span>")
    else:
        due = _due_words(r)
        parts.append(f"<span class='rb-cr-late'>{icons.icon('time')}{_t(due)}</span>" if r["overdue"]
                     else f"<span>{icons.icon('time')}{_t(due)}</span>")
        who = "You decide" if r["yours"] else (f"{_approver(r['rule_id'])} decides" if _approver(r["rule_id"]) else "")
        if who:
            parts.append(f"<span>{icons.icon('person')}{_t(who)}</span>")
    tag = {"conflict": f"{WARN} Conflict", "check": f"{INFO} Check"}.get(sev, "")
    if r.get("request_only") and sev == "conflict":
        tag = f"{WARN} Needs a request"
    if r.get("waiting"):
        tag = f"Waiting for {ui.source_name(r['waiting']['source'])}"
    rule = f"{tag}{ui.NBSP}· {r['rule']}" if tag else r["rule"]
    parts.append(f"<span class='rb-muted'>{_t(rule)}{ui.NBSP}· {_t(_when(r))}</span>")
    progs = _programs(r, ctx)
    if progs:
        parts.append(f"<span class='rb-muted'>{ui.soft_breaks(_t(progs))}</span>")
    return f"<div class='rb-cp-meta' data-hit='{ui.wkey(r['key'])}'>{''.join(parts)}</div>"


def _as_item(hit, ctx: ui.Context) -> dict:
    """A hit as the page lists it (its headline, decide-by and kind), from a rules row (Home's pop-up passes one)."""
    r = dict(hit) if not isinstance(hit, dict) else hit
    if "kind" in r and "head" in r and "due_text" in r:
        return r
    today = ui.today(ctx)
    return _item(r, ctx, today, todo.now_for(ctx.snap.mode, today))


# The open conflict inside a pop-up (Home's Conflicts): its own box (rb_cpane_<key>), so it gets the page pane's narrow
# look (where Ways to fix it has no room for its buttons beside their words they go under them) and its footer sticks
# only while its own conflict is on screen; then its decision buttons (the first way to fix it, I'm on it, Fine as
# booked) in a footer that stays at the bottom of the screen (rb_cfoot_<key>, built as Fill this booking's
# rb_fill_footer is). The Conflicts page itself looks as it did: its pane is rb_conf_pane (PAGE_CSS).
PANE_CSS = """<style>
[class*="st-key-rb_cpane_"] { container:rb-cpane / inline-size; }
@container rb-cpane (max-width: 26rem) {
  [class*="st-key-rb_cpane_"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-rb_decide_"]) {
    flex-wrap:wrap !important; row-gap:.35rem !important; }
  [class*="st-key-rb_cpane_"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [class*="st-key-rb_decide_"]) >
    [data-testid="stColumn"] { flex:1 1 100% !important; width:100% !important; min-width:100% !important; } }
/* A pop-up's decision buttons stay on screen (each pane's rb_cfoot_ box, as fill.py's rb_fill_footer): sticky at
   the bottom of the pop-up's scrolling box, its card color drawn on past its bottom edge (the box's own padding) so
   nothing that scrolls shows under the buttons. */
[data-testid="stDialog"] div:has([class*="st-key-rb_cfoot_"]) { overflow:visible !important; }
[data-testid="stDialog"] div:has(> [role="dialog"]):has([class*="st-key-rb_cfoot_"]) { overflow:clip !important; }
[data-testid="stDialog"] section[role="dialog"]:has([class*="st-key-rb_cfoot_"]):focus { outline:none; }
[data-testid="stDialog"] [data-testid="stLayoutWrapper"]:has(> [class*="st-key-rb_cfoot_"]) { position:sticky; bottom:0;
  z-index:10; }
[data-testid="stDialog"] [class*="st-key-rb_cfoot_"] { background:var(--rb-card, #fff);
  border-top:1px solid var(--rb-border); padding:.45rem 0 .55rem 0; margin:.3rem 0 0 0; row-gap:.35rem;
  box-shadow:0 3rem 0 0 var(--rb-card, #fff); }
/* On a phone with larger text the buttons would cover half the screen: there they close the pane (rb_cbottom_). */
[data-testid="stDialog"] [class*="st-key-rb_cbottom_"] { border-top:1px solid var(--rb-border); padding:.45rem 0 0 0;
  margin:.3rem 0 0 0; row-gap:.35rem; }
.rb-cfoot-best { color:var(--rb-muted); font-size:.85rem; line-height:1.35; margin:0; }
[data-testid="stMarkdownContainer"]:has(> .rb-cfoot-best) { margin-bottom:0 !important; }
</style>"""


def pane_css() -> None:
    """PANE_CSS, in the pane's own box. A style alone takes no room on the page (Streamlit draws it out of the
    layout), and a pop-up is a fragment whose every run must draw it again, so each pane a pop-up holds draws it."""
    st.html(PANE_CSS)


def sticky_footer() -> bool:
    """Whether a pop-up's decision buttons stay on screen: not on a phone with larger text, where they would take
    half of it (there they end the pane, as on the page)."""
    return not (ui.is_phone() and ui.text_scale() > 1)


def _footer(held: tuple | None, r: dict, ctx: ui.Context, h: str, pos: int, base: str) -> None:
    """A pop-up's decision buttons, kept on screen (rb_cfoot_<base>; rb_cbottom_<base> where `sticky_footer` says
    no): the first way to fix it (its words say which above, "Best fit: ..." here too), then I'm on it and Fine as
    booked; what a click did is said here, where it was done."""
    with st.container(key=f"{'rb_cfoot_' if sticky_footer() else 'rb_cbottom_'}{base}"):
        if held is not None:
            f = held[1]
            lead = "Best fit: " if f.solves and not f.breaks and not held[2] else "First way: "
            st.markdown(f"<p class='rb-cfoot-best'>{_t(lead + f.label)}</p>", unsafe_allow_html=True)
            with st.container(horizontal=True, gap="small", key=f"rb_cway_{base}"):
                way_buttons(*held)
        _actions(r, ctx, h, pos, base)
        j = st.session_state.get(JUST, {}).get(r["key"])
        if j is not None and j.get("view") == st.session_state.get(VIEW):
            _said(j, ctx)
        assign.show_done(f"cc-{h}")  # a refusal, said where it was asked


def hit_pane(ctx: ui.Context, hit, *, page: str, key: str, phone: bool = False) -> None:
    """The open conflict: what to do (an h3), by when and who decides, the clash drawn (a phone gets it as a short
    list), Ways to fix it for this one only, then I'm on it and Fine as booked for the roles that may give them.
    Conflicts draws it on the right (under the row on a phone) and Home's Conflicts pop-up draws it too (`page`:
    "home"); inside a pop-up it opens no pop-up of its own: a click on Fill it another way, Move it or a booking
    opens that pop-up in this one's place. In a pop-up it draws its own narrow look (PANE_CSS) in its own box, and
    its decision buttons in a footer that stays on screen (_footer). Every widget is keyed from `key`."""
    if page != PAGE and ui.pop_up_open():
        st.rerun()  # a click here opened Fill this booking, Change this booking or Details: one pop-up at a time
    r = _as_item(hit, ctx)
    h = ui.wkey(r["key"])
    base = f"{key}{h}"
    in_pop = page != PAGE
    if not in_pop:
        _pane(ctx, r, h, base, page, phone, in_pop)
        return
    with st.container(key=f"rb_cpane_{base}"):
        pane_css()
        _pane(ctx, r, h, base, page, phone, in_pop)


def _pane(ctx: ui.Context, r: dict, h: str, base: str, page: str, phone: bool, in_pop: bool) -> None:
    pos = (st.session_state.get(JUST, {}).get(r["key"]) or {}).get("pos", 0)
    ui.subsection(ui.keep_together(_title(r)), style="rb-cp-title")
    st.markdown(_meta(r, ctx) + _review_line(r), unsafe_allow_html=True)
    if ctx.draft_ids & set(r["event_ids"]) and ui.PAGES.get("assign") is not None:
        st.markdown(f"<p class='rb-cp-why'>{ui.status_badge('draft')} A Roundup draft is involved.</p>",
                    unsafe_allow_html=True)
        st.page_link(ui.PAGES["assign"], label="Review the draft on Assignments", icon=":material/edit_note:",
                     query_params={"tab": "drafts"})
    c = clash.clash_of(r, ctx.by_id, _names(ctx), ctx.snap.resources)
    clash_view.draw(c, phone=phone)
    words = r.get("to_you") or r["message"]
    if words:
        from . import details  # the rule's words name its bookings as Details does ("Van 12 · School field trip")
        st.markdown(f"<p class='rb-cp-why'>{_t(details.named_words(ctx, words, r))}</p>", unsafe_allow_html=True)
    held = None
    if r["severity"] in ("conflict", "check") and not r.get("waiting"):
        held = _ways_to_fix(r, ctx, base, pos, page, hold_first=in_pop)
    # Where the rule comes from, only once NAC has confirmed it: a rule still to confirm says so on the Rules tab.
    rule = catalog.rule(r["rule_id"])
    source = (f"<div class='rb-muted' style='font-size:.82rem'>Rule from: {html.escape(rule.source)}</div>"
              if rule is not None and rule.status == "confirmed" else "")
    if in_pop:
        if source:
            st.markdown(source, unsafe_allow_html=True)
        _footer(held, r, ctx, h, pos, base)
        return
    _actions(r, ctx, h, pos, base)
    j = st.session_state.get(JUST, {}).get(r["key"])
    if j is not None and j.get("view") == st.session_state.get(VIEW):
        _said(j, ctx)
    assign.show_done(f"cc-{h}")  # a refusal, said where it was asked
    if source:
        st.markdown(source, unsafe_allow_html=True)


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


BOX_REM = {"int": 5.0, "time": 7.5}  # a box in a sentence: room for its number and its steppers, before text scale
BOX_KINDS = ("int", "range", "per_season", "time")  # what a sentence holds as a box; a list is changed in Details


def _box_px(kind: str = "int") -> int:
    """A box's width in a sentence, in pixels, grown with the text size so its number and steppers always fit."""
    return int(round(BOX_REM.get(kind, 5.0) * 16 * max(1.0, float(ui.text_scale() or 1.0))))


def _spoken(rule_id: str, key: str) -> str:
    """A box's spoken label: the sentence with "…" where each number goes, and which number when it holds two or
    more ("Lessons a horse may work in a day: Flag a horse working more than … lessons in a day or … ..."). The same
    on every run, whatever is typed, so the box keeps its place."""
    parts = catalog.sentence(rule_id)
    text = "".join("…" if p.kind == "setting" else p.value for p in parts).strip()
    boxes = [p.value for p in parts if p.kind == "setting" and rulesettings.field(rule_id, p.value).kind in BOX_KINDS]
    return f"{rulesettings.field(rule_id, key).label}: {text}" if len(boxes) > 1 else text


def _words_html(text: str) -> None:
    """One piece of a sentence between its boxes (wraps between words, never inside one)."""
    st.markdown(f"<span class='rb-rs-t'>{_t(text)}</span>", unsafe_allow_html=True, width="content")


def _box(rule_id: str, key: str, current, spoken: str):
    """The box that takes a number's place in its sentence (its label hidden, the sentence read out for it)."""
    f = rulesettings.field(rule_id, key)
    k = f"rs-{rule_id}-{key}"
    if f.kind == "int":
        return int(st.number_input(spoken, min_value=f.lo, max_value=f.hi, value=int(current), step=1, key=k,
                                   label_visibility="collapsed", width=_box_px()))
    if f.kind == "range":
        lo = st.number_input(f"{spoken} (at least)", min_value=f.lo, max_value=f.hi, value=int(current[0]), step=1,
                             key=f"{k}-lo", label_visibility="collapsed", width=_box_px())
        _words_html("to")
        hi = st.number_input(f"{spoken} (at most)", min_value=f.lo, max_value=f.hi, value=int(current[1]), step=1,
                             key=f"{k}-hi", label_visibility="collapsed", width=_box_px())
        return [int(lo), int(hi)]
    if f.kind == "per_season":
        out = {}
        for season in rulesettings.choices("seasons"):
            with st.container(horizontal=True, gap="xsmall", vertical_alignment="center", width="content",
                              key=f"rb_rs_season_{rule_id}_{season}"):
                _words_html(season)
                base = dict(catalog.default_setting(rule_id, key) or {}).get(season, f.lo)
                out[season] = int(st.number_input(f"{spoken} ({season})", min_value=f.lo, max_value=f.hi,
                                                  value=int(dict(current).get(season, base)), step=1,
                                                  key=f"{k}-{season}", label_visibility="collapsed",
                                                  width=_box_px()))
        return out
    t = st.time_input(spoken, value=rulesettings.time_value(current), step=900, key=k, label_visibility="collapsed",
                      width=_box_px("time"), format="12h")
    return f"{t:%H:%M}"


def _sentence_html(rule_id: str, values: dict, label: str) -> str:
    """The sentence as text, each number in bold ("Flag hourly staff booked more than <b>41</b> hours in a week."),
    then a ski rule's label, small."""
    out, before = [], None
    for part in catalog.sentence(rule_id):
        if part.kind == "setting":
            value = values.get(part.value, catalog.setting(rule_id, part.value))
            out.append(f"<strong>{_t(rulesettings.setting_words(rule_id, part.value, value))}</strong>")
            before = (part.value, value)
        else:
            out.append(html.escape(rulesettings.unit_after(rule_id, *before, part.value) if before else part.value))
            before = None
    tail = f" <span class='rb-rs-label'>·{ui.NBSP}{_t(label)}</span>" if label else ""
    return f"<p class='rb-rs-sentence'>{''.join(out)}{tail}</p>"


def _sentence(r, state: dict, editable: bool) -> dict:
    """The rule's sentence: for a role that may change it, a box where each number goes; else the numbers as text.
    Returns the boxes' values (key -> value)."""
    current = state["settings"]
    parts = catalog.sentence(r.id)
    boxes = [p.value for p in parts if p.kind == "setting" and rulesettings.field(r.id, p.value).kind in BOX_KINDS]
    if not (editable and boxes):
        st.markdown(_sentence_html(r.id, current, r.label), unsafe_allow_html=True)
        return {}
    out, before, words = {}, None, []

    def flush() -> None:  # the words since the last box, as one piece (its settings in words in bold)
        text = "".join(words).strip()
        words.clear()
        if text:
            punct = not any(c.isalnum() for c in text)  # "." right after a box: no gap before it
            st.markdown(f"<span class='rb-rs-t{' rb-rs-punct' if punct else ''}'>{text}</span>",
                        unsafe_allow_html=True, width="content")
    with st.container(horizontal=True, gap="xsmall", vertical_alignment="center", key=f"rb_rs_s_{r.id}"):
        for part in parts:
            if part.kind == "text":
                words.append(html.escape(rulesettings.unit_after(r.id, *before, part.value) if before else part.value))
                before = None
                continue
            key, value = part.value, current.get(part.value, catalog.default_setting(r.id, part.value))
            if key in boxes:
                flush()
                out[key] = _box(r.id, key, value, _spoken(r.id, key))
                before = (key, out[key])
            else:
                words.append(f"<strong>{_t(rulesettings.setting_words(r.id, key, value))}</strong>")
                before = None
        if r.label:
            words.append(f" <span class='rb-rs-label'>·{ui.NBSP}{_t(r.label)}</span>")
        flush()
    return out


def _rule(ctx: ui.Context, r, entry: dict | None) -> None:
    """One rule: its sentence (a box where each number goes, for a role that may change it), what a new number would
    flag this week, who changes it and where it stands with Save and Reset to NAC's number beside it, then Details (on
    or off, conflict or check, the programs a list covers, why). Save and Reset are callbacks: one run a click."""
    state = catalog.state(r.id)
    editable = rulesettings.may_change(ctx.view.role, r, ctx.view.programs) and ctx.store is not None
    with st.container(key=f"rb_rule_{r.id}", gap="xsmall"):
        boxed = _sentence(r, state, editable)
        ss = st.session_state
        values = {key: boxed[key] if key in boxed else _setting_now(r.id, key, state["settings"].get(key, default))
                  for key, default in r.settings.items()}
        enabled = bool(ss.get(f"rs-{r.id}-on", state["enabled"])) if editable else state["enabled"]
        severity = (ss.get(f"rs-{r.id}-sev") or state["severity"]) if editable else state["severity"]
        moved = editable and (enabled != state["enabled"] or any(
            v is not None and not rulesettings.same(r.id, k, rulesettings.clean(r.id, k, v), state["settings"].get(k))
            for k, v in values.items()))
        dirty = moved or (editable and severity != state["severity"])
        if moved:
            found = rulesettings.preview(r.id, values, enabled, events=ctx.snap.events, staff=ctx.snap.staff,
                                         resources=ctx.snap.resources, plans=ctx.plans, today=ui.today(ctx),
                                         ski_rows=getattr(ctx.snap, "ski_rows", None),
                                         coverage=getattr(ctx.snap, "ski_coverage", None))
            words = found.words() if found is not None else NO_PREVIEW
            st.markdown(f"<div class='rb-rs-preview'>{INFO}{ui.NBSP}{_t(words)}</div>", unsafe_allow_html=True)
        # Who changes it and where it stands, then Save (always there for a role that may change the rule, so a
        # number typed and Save clicked at once land in one run: _setting_now reads the box at the click; it stands
        # out once something differs) and Reset to NAC's number once a saved change differs.
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_rs_do_{r.id}"):
            st.markdown(f"<div class='rb-rs-meta'>{_meta_words(r, state, entry)}</div>", unsafe_allow_html=True)
            if editable and r.id not in rulesettings.FIXED:
                st.button("Save", key=f"rs-{r.id}-save", type="primary" if dirty else "tertiary",
                          icon=":material/save:", on_click=_save_rule,
                          args=(ctx.store, ctx.view.role, r, ctx.view.programs, enabled, severity, values))
                if entry:
                    numbers = bool(entry.get("settings"))
                    st.button(RESET if numbers else RESET_ALL, key=f"rs-{r.id}-reset", icon=":material/restart_alt:",
                              on_click=_reset_rule, args=(ctx.store, ctx.view.role, r, ctx.view.programs),
                              help="; ".join(f"NAC's number: {rulesettings.value_text(r.id, k, r.settings.get(k))}"
                                             for k in (entry.get("settings") or {})) or None)
        box = st.expander(f"Details · {rules.rule_name(r.id)}", key=f"rs-x-{r.id}", on_change="rerun")
        with box:
            if box.open:
                _rule_body(ctx, r, entry, state, editable)
    # What Save or Reset just did: under the rule, whose sentence may have new numbers now.
    assign.show_done(f"rule-{r.id}")


RESET = "Reset to NAC's number"
RESET_ALL = "Back to NAC's default"
NO_PREVIEW = "Roundup can't count this one ahead. Save it to see what it flags on the Audit."
INTRO = ("Each rule flags a booking that may need a look. Change a number to fit how your program works; Reset puts "
         "NAC's number back.")


def _meta_words(r, state: dict, entry: dict | None) -> str:
    """'Leadership changes this · Conflict · To confirm · Changed Dec 26 by Leadership' (escaped)."""
    who = rulesettings.change_words(r) or rulesettings.FIXED.get(r.id, "")
    now = "Off" if not state["enabled"] else rulesettings.SEVERITY_WORDS.get(state["severity"], state["severity"])
    bits = [who, now, "Confirmed" if r.status == "confirmed" else "To confirm"]
    if entry:
        bits.append(f"Changed {rulesettings.when_text(entry['at'])} by {entry['role']}".replace("  ", " "))
    return f"{ui.NBSP}· ".join(_t(b) for b in bits if b)


def _rule_body(ctx: ui.Context, r, entry: dict | None, state: dict, editable: bool) -> None:
    """A rule's Details: what it is as NAC wrote it, where it comes from, who may change it, then (drawn greyed out
    for a role that may not) on or off, conflict or check, the settings its sentence holds as words (a list of
    programs, say), and why. Save, beside Reset, is on the line above Details."""
    if r.sentence:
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
        return
    if not editable:
        who = rulesettings.who_may_change(r)
        st.caption(f"Only {who[:1].lower() + who[1:] if who != 'Leadership' else who} can change this rule.")
    st.toggle("On: Roundup checks this rule", value=state["enabled"], key=f"rs-{r.id}-on", disabled=not editable,
              help="Off: its hits disappear everywhere until it's on again.")
    sevs = list(rulesettings.SEVERITY_WORDS)
    st.radio("Counts as", sevs, index=sevs.index(state["severity"]) if state["severity"] in sevs else 0,
             format_func=rulesettings.SEVERITY_WORDS.get, horizontal=True, key=f"rs-{r.id}-sev", disabled=not editable,
             help="A conflict counts everywhere (Home, the Needs attention strip, this page). A check "
                  f"is worth a look. NAC's default: {rulesettings.SEVERITY_WORDS.get(r.severity)}.")
    # What the sentence holds as words (a list of programs, the arena): changed here. A number is its box.
    boxed = {p.value for p in catalog.sentence(r.id)
             if p.kind == "setting" and rulesettings.field(r.id, p.value).kind in BOX_KINDS}
    for key, default in r.settings.items():
        f = rulesettings.field(r.id, key)
        if key in boxed or (f.kind == "fixed" and any(p.value == key for p in catalog.sentence(r.id))):
            continue
        _setting_input(r.id, key, state["settings"].get(key, default), default, editable)
    if not editable:
        return
    st.text_input("Why (optional)", key=f"rs-{r.id}-note", max_chars=NOTE_MAX, placeholder=ui.hint(*WHY_HINTS))
    st.caption(NOTES + " Every change is kept in the change log.")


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
    st.caption(INTRO)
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
def _holds_link(ctx: ui.Context) -> None:
    """For the roles that follow holds: where holds and requests are now (Groups & holds' Holds tab)."""
    if ctx.view.role not in HOLDS_ROLES or ui.PAGES.get("programs") is None:
        return
    st.page_link(ui.PAGES["programs"], label=HOLDS_LINK, icon=":material/arrow_forward:",
                 query_params={"cal": "groups", "tab": "holds"})




# ---------------------------------------------------------------------------
# Print for the meeting
# ---------------------------------------------------------------------------
def _print_on() -> None:
    st.query_params["print"] = "1"


def _print_off() -> None:
    if "print" in st.query_params:
        del st.query_params["print"]


def print_rows(items: list[dict], ctx: ui.Context) -> pd.DataFrame:
    """My programs' conflicts (every program's with none picked), one to a line: when, what to do, by when, who
    decides; yours first."""
    mine = set(ctx.view.programs or ())
    found = [r for r in items if r["severity"] == "conflict"
             and (not mine or set(_departments(r, ctx)) & mine or (not _departments(r, ctx) and r["yours"]))]
    found = sorted(found, key=lambda r: (not r["yours"], r["due"]))
    return pd.DataFrame({
        "When": [clash.when_words(r, ctx.by_id) for r in found],
        "What to do": [ui.keep_together(r["head"]) for r in found],
        "Decide by": [r["due_text"] + (" (overdue)" if r["overdue"] else "") for r in found],
        "Who decides": ["You" if r["yours"] else (_approver(r["rule_id"]) or "Another team") for r in found],
    }, columns=["When", "What to do", "Decide by", "Who decides"])


def _print_page(ctx: ui.Context, items: list[dict], words: str) -> None:
    """?print=1: the bottom line, then My programs' conflicts one to a line, for the browser's own print (the
    sidebar, the header and every button left off the paper)."""
    st.html(PRINT_CSS)
    st.button("Back to Conflicts", key="rb_conf_print_back", icon=":material/arrow_back:", on_click=_print_off)
    progs = list(ctx.view.programs or ())
    scope = f"My programs: {ui.programs_phrase(progs, limit=6)}" if progs else "Every program"
    st.markdown(f"<p class='rb-muted'>{_t(scope)} · {_t(words)}. Print it with your browser's Print (Ctrl+P on a "
                "computer).</p>", unsafe_allow_html=True)
    _bottom(items, words, ctx)
    table = print_rows(items, ctx)
    if table.empty:
        st.markdown(f"<div class='rb-ok'>{OK} No conflicts {_t(words)}.</div>", unsafe_allow_html=True)
        return
    st.markdown(ui.table_html(table, "Conflicts for the meeting", cls="rb-print-table"), unsafe_allow_html=True)




# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _from_address(ctx: ui.Context) -> None:
    """?mine=1&from=<date>&to=<date> (To do's "Decide 12 conflicts this week", todo._conflicts): the page opens on
    those dates (inside the ones loaded), on the conflicts yours to decide, once; its bottom line then counts them,
    as To do did. The address is cleared, so a later change of dates stays."""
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
        st.session_state[CUSTOM] = (max(first, lo), min(last, hi))
        st.session_state[RANGE_KEY] = "custom"
    st.session_state[KINDS_KEY] = None
    for k in (LIMIT, OPEN):
        st.session_state.pop(k, None)


def _range_address() -> None:
    """?range=week|next|14 picks the dates, once (the address is cleared, so a later pick stays)."""
    got = st.query_params.get("range")
    if got is None:
        return
    del st.query_params["range"]
    which = str(got) if str(got) in ("week", "next", "14") else ""
    if which:
        st.session_state[RANGE_KEY] = which
        st.session_state.pop(CUSTOM, None)
        for k in (LIMIT, OPEN):
            st.session_state.pop(k, None)


def _toolbar(printing: bool) -> None:
    """The title with Help, then the dates and Print for the meeting, in one row that wraps only where it must."""
    from .. import help as page_help  # help.py imports ui, so not at the top
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="rb_conf_bar"):
        with page_help.title_row("rb_title_conflicts"):
            st.markdown("<h1>Conflicts</h1>", unsafe_allow_html=True, anchors=False)
            page_help.button(PAGE)
        if printing:
            return
        options = [k for k, _ in RANGES] + (["custom"] if st.session_state.get(RANGE_KEY) == "custom" else [])
        st.segmented_control("Dates", options, key=RANGE_KEY, format_func=_range_label, required=True,
                             label_visibility="collapsed", on_change=_range_changed, width="content")
        st.button("Print for the meeting", key="conf_print", icon=":material/print:", on_click=_print_on,
                  help="A page for the scheduling meeting: My programs' conflicts, one to a line, ready for your "
                       "browser's Print.")


def render(ctx: ui.Context) -> None:
    st.html(PAGE_CSS)
    printing = st.query_params.get("print") == "1"
    if ctx.view.role in ui.PERSONAL_ROLES and not ctx.view.staff_id:
        _toolbar(True)
        # Signed in, but Roundup can't match them to a schedule: no colleague's hits (ui.View.scope), and why.
        from .my_schedule import UNMATCHED
        st.info(UNMATCHED, icon=":material/link_off:")
        return
    _from_address(ctx)
    _range_address()
    st.session_state.setdefault(RANGE_KEY, "14")
    if st.session_state.get(RANGE_KEY) == "custom" and not isinstance(st.session_state.get(CUSTOM), (list, tuple)):
        st.session_state[RANGE_KEY] = "14"
    _toolbar(printing)
    which = _which()
    first, last = range_dates(ctx, which)
    words = range_words(which, first, last)
    today = ui.today(ctx)
    now = todo.now_for(ctx.snap.mode, today)
    # A wait that names itself: Streamlit draws the spinner only after half a second, so a quick answer never shows it.
    with st.spinner(checking_words(words)):
        items = _items(ctx.scoped_violations, ctx, first, last, today, now)
    if printing:
        _print_page(ctx, items, words)
        return
    assign.show_done()
    if VIEW not in st.session_state:  # the page opened afresh: what was decided here before is old news
        st.session_state.pop(JUST, None)
    with st.container(key="rb_bluf"):
        _bottom(items, words, ctx)

    # Two tabs (Waves 18 and 20): Does it match? is on each program's page, holds on Groups & holds.
    n_rules = len(rulesettings.overrides(ctx.plans))
    tabs = st.tabs(["Conflicts", f"Rules ({n_rules} changed)" if n_rules else "Rules"])
    with tabs[0]:
        _holds_link(ctx)
        _conflicts_tab(ctx, items, first, last, words)
    with tabs[1]:
        _rules_tab(ctx)
    _match_moved(ctx)
    ui.board_clicks(PAGE)  # once: a booking on the strip, or a person's day in the Assign pop-up, opens Details
    ui.show_details(ctx, PAGE)  # the one pop-up: Details, Fill this booking or Change this booking


MATCH_MOVED = "Does it match? is on each program's page now."
MATCH_ROLES = ("Program manager", "Leadership")


def _match_moved(ctx: ui.Context) -> None:
    """Under the tabs, for the roles that compared Salesforce with the calendar here: where that went (each
    program's page on Program schedules has its own Does it match?)."""
    if ctx.view.role not in MATCH_ROLES or ui.PAGES.get("programs") is None:
        return
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="rb_conf_match_moved"):
        st.markdown(f"<span class='rb-muted'>{_t(MATCH_MOVED)}</span>", unsafe_allow_html=True, width="content")
        st.page_link(ui.PAGES["programs"], label="Program schedules", icon=":material/view_timeline:")


def _conflicts_tab(ctx: ui.Context, items: list[dict], first: date, last: date, words: str) -> None:
    """The kinds row, then the list beside the open conflict (on a phone, the conflict under its row)."""
    phone = ui.is_phone()
    kind = _kinds_row(items)
    in_list = listed(items, kind)
    shown = in_list[:st.session_state.get(LIMIT, ROWS)]
    view = (first, last, kind or "")
    by_key = {r["key"]: r for r in items}
    just = {k: j for k, j in st.session_state.get(JUST, {}).items()
            if j.get("view") == view and _holds(j, by_key.get(k))}
    st.session_state[JUST], st.session_state[VIEW] = just, view
    st.session_state["_rb_conf_drawn"] = [r["key"] for r in shown]
    rows = _rows(in_list, shown, by_key, just)
    open_key = _open_key(shown, just)
    title = (f"{clash.KIND_WORDS[kind]}{ui.NBSP}({len(in_list)})" if kind
             else f"Yours to decide{ui.NBSP}({len(in_list)})")
    others = len(items) - len(in_list)
    empty = (f"Nothing is yours to decide {words}." + (" Pick a kind above to see the rest." if others else "")
             if not kind else f"Nothing here {words}.")
    if phone:
        _list(ctx, shown, len(in_list), title, rows, open_key, True, empty)
        return
    left, right = st.columns([2, 3], gap="medium")
    with left:
        _list(ctx, shown, len(in_list), title, rows, open_key, False, empty)
    with right:
        if open_key is not None:
            with st.container(border=True, key="rb_conf_pane"):
                hit_pane(ctx, by_key[open_key], page=PAGE, key="cp")
