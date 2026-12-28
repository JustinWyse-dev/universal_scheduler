"""One Details, the same whichever page opened it (Wave 17, refinement 12).

draw(ctx, ev, key=, page=) is the body of the Details pop-up for one booking, in this order:

1. One status line: the mark and words, and the why, once ("✕ No instructor · Indy T. can't make it", "✓ Ready ·
   ✎ Changed in Roundup", "⚠︎ Conflict: Move one of Rowan Drift's two bookings at 12:45 PM"). Nothing further down
   says the same need again.
2. What to do, for a role that plans (ui.plans_here): the best fit with Assign and publish and Save as a draft, the
   other people free then folded under "Other choices"; for a conflict its hits and its best ready-made fix with
   that fix's buttons (views/conflicts, as Conflicts draws its ways); a ski sheet lesson keeps its own lists
   (views/ski_cover.details). A staff member or volunteer gets Confirm and Can't make it on their own booking
   (views/answer.buttons) and what it still needs in a line, never the planners' parts.
3. The facts, each a row with a pencil for a role that may change it (views/edit.detail_rows): When, Where,
   Teaching, Volunteering ("●●○ 2 of 3", counted; named only where ctx.volunteer_names_ok), Signed up, Program,
   Vehicles and Equipment by name; Notes only with the lines not already shown.
4. History in Roundup: Roundup's own changes to it, newest first, one line per click, with Undo where it still
   works (roundup/changes.py, views/changes_view.py).
5. One row of buttons (ui._booking_actions: Find an instructor, Change this booking, Offer this shift, Mark … out),
   then, for a planner, "Where this comes from" folded. On its own in the pop-up, "Where this comes from" comes
   first and the buttons last, in a footer that stays on screen at the pop-up's bottom (footer).

many(ctx, ids, heading=, key=) lists several bookings, each row leading with its day ("Thu Dec 24 · 10:30 AM ·
Archery · Sample Charter Academy · ✓ Ready"); a row opens that booking's Details in the pop-up's place, with "Back
to the N bookings" at its top. Nothing here is page-specific: `page` only says where a pop-up opened from.
"""
from __future__ import annotations

import dataclasses
import html
import re

import pandas as pd
import streamlit as st

from .. import config as C
from .. import changes as changes_mod
from .. import fixes, people, planning, readiness, rules, skidays, ui, words
from .. import store as rstore_mod
from . import changes_view

DIALOG = "_rb_dialog"      # the Details pop-up's ask (as ui opens it): {"ids", "page", "heading"} (+ "back" here)
PICKED = "_rb_dt_picked"   # a row or Back was just clicked inside the pop-up: the next run draws the new one
SHOW_ALL = "_rb_dt_history_all"  # {event_id: True} once "Show all" is picked under History in Roundup
HISTORY_SHOWN = 5          # History in Roundup's lines before "Show all"
MANY_LIMIT = 80            # rows in a list of bookings before "Showing the first 80"
DOTS_UP_TO = 12            # "●●○" for up to this many volunteer spots; past it only the numbers

# The parts, in order, each marked data-part on its first element (tests/test_details_one.py compares them).
PARTS = ("status", "todo", "facts", "history", "source")
TODO_WORDS = "What to do"
FIT_WAIT = "Working out the best fit…"  # a wait over half a second names what it works out (st.spinner)
HISTORY_WORDS = "History in Roundup"
SOURCE_WORDS = "Where this comes from"

CSS = """
.rb-dt-label { font-weight:700; color:var(--rb-heading); margin:.55rem 0 .1rem 0; font-size:.95rem; }
.rb-dt-kind { display:flex; flex-wrap:wrap; gap:.35rem; align-items:center; margin:.35rem 0 .1rem 0; }
.rb-dt-changed { color:var(--rb-heading); font-weight:600; }
.rb-dt-why { color:var(--rb-ink); }
.rb-fixbox.rb-fixbox-conflict { border-left:6px dashed var(--st-conflict-border); }
.rb-dt-hist { list-style:none; margin:0 0 .3rem 0; padding:0; }
.rb-dt-hist li { margin:0 0 .3rem 0; line-height:1.45; }
[class*="st-key-rb_dt_many_"] button { min-height:2.75rem; height:auto; justify-content:flex-start; text-align:left; }
[class*="st-key-rb_dt_many_"] button > div { justify-content:flex-start !important; }
[class*="st-key-rb_dt_many_"] button p { white-space:normal; text-align:left; margin:0; }
/* One row of buttons: the need buttons and the Mark … out links join the row (their own boxes step aside). */
[class*="st-key-rb_dt_actions_"] > [data-testid="stLayoutWrapper"]:has(> [class*="st-key-rb_fill_btns_"]),
[class*="st-key-rb_dt_actions_"] > [data-testid="stLayoutWrapper"]:has(> [class*="st-key-rb_markout_"]),
[class*="st-key-rb_dt_actions_"] [class*="st-key-rb_fill_btns_"],
[class*="st-key-rb_dt_actions_"] [class*="st-key-rb_markout_"] { display:contents; }
/* Details on its own in the pop-up: its buttons in a footer at the pop-up's bottom, under a line. On a screen wider
   than a phone's it stays on screen (as Fill this booking's rb_fill_footer); on a phone, where its buttons stack one
   to a row, it would cover the booking, so it is the pop-up's last part. A footer with nothing in it takes no room. */
[data-testid="stDialog"] [class*="st-key-rb_dt_footer_"] { background: var(--rb-card, #fff);
  border-top: 1px solid var(--rb-border); padding: .45rem 0 0 0; margin: .3rem 0 0 0; }
[data-testid="stDialog"] [class*="st-key-rb_dt_footer_"]:not(:has(button, a)) { border-top: 0; padding: 0; margin: 0; }
@media (min-width: 641px) {
  [data-testid="stDialog"] div:has([class*="st-key-rb_dt_footer_"]) { overflow: visible !important; }
  [data-testid="stDialog"] div:has(> [role="dialog"]):has([class*="st-key-rb_dt_footer_"]) { overflow: clip !important; }
  [data-testid="stDialog"] section[role="dialog"]:has([class*="st-key-rb_dt_footer_"]):focus { outline: none; }
  [data-testid="stDialog"] [data-testid="stLayoutWrapper"]:has(> [class*="st-key-rb_dt_footer_"]) { position: sticky;
    bottom: -2rem; z-index: 10; }
  [data-testid="stDialog"] [class*="st-key-rb_dt_footer_"]:has(button, a) { padding-bottom: 2.3rem;
    margin-bottom: -2rem; }
}
@media (max-width: 640px) {
  [class*="st-key-rb_dt_actions_"] [data-testid="stElementContainer"] { flex:1 1 100% !important; width:100% !important;
    max-width:100% !important; }
  [class*="st-key-rb_dt_actions_"] button, [class*="st-key-rb_dt_answer_"] button { width:100%; }
  [class*="st-key-rb_dt_answer_"] > *:has(button) { flex:1 1 100% !important; max-width:100% !important; }
}
"""


def _css() -> None:
    st.html(f"<style>{CSS}</style>")


def _series(ev) -> pd.Series:
    return ev if isinstance(ev, pd.Series) else pd.Series(dict(ev))


def _part(name: str, words_: str = "") -> str:
    """A part's visible label (What to do, History in Roundup), marked with its name. HTML."""
    return (f"<div class='rb-dt-label' role='heading' aria-level='4' data-part='{name}'>{html.escape(words_)}</div>"
            if words_ else "")


def _sentence(text: str) -> str:
    """Words for after " · ": no full stop at the end ("Indy T. can't make it")."""
    text = str(text or "").strip()
    return text[:-1] if text.endswith(".") and not text.endswith("..") else text


# ---------------------------------------------------------------------------
# 1. The status line
# ---------------------------------------------------------------------------
def conflict_hits(ctx: ui.Context, ev, planner: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The rule hits and "needs attention" items on this booking that this role sees: a planner all of them; a
    staff member or volunteer only the hits they would see on Conflicts (never a colleague's hours, days off or
    time off), and none of the planners' checks."""
    v, a = ui.problems_for(ctx, ev["event_id"])
    if not planner:
        seen = ctx.scoped_violations
        v = v[v["key"].isin(set(seen["key"]))] if not v.empty and not seen.empty else v.iloc[0:0]
        a = a.iloc[0:0]
    return v, a


# What restates a need the status line already says: a check that volunteers are still needed, and a "needs
# attention" item about no instructor or too few staff (rules.needs_attention). Never said twice.
SAME_NEED_RULES = {"need_volunteers": ("volunteer_unfilled",)}
TIME_OFF_RULE = "on_time_off"
TIME_OFF_SAYS = ("need_instructor", "need_staff")  # a status whose why names who on it is on time off
SAME_NEED_WORDS = {"need_instructor": ("no instructor", "not staffed"),
                   "need_staff": ("not staffed", "expected staff")}


def without_same_need(st_: readiness.Status, v: pd.DataFrame, a: pd.DataFrame,
                      volunteers: int = 0, away: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The hits and "needs attention" items left once those that say again what the status line says are dropped
    (`volunteers`: spots still open, which the Volunteering row counts whatever the status; `away`: someone on it
    is on time off then, so a booking short of an instructor or staff says so in its status line ("✕ No instructor ·
    Wren G. is on time off then"), and the time-off conflict isn't said again: the best fit takes their place)."""
    rules_ = set(SAME_NEED_RULES.get(st_.rule_id, ()))
    if volunteers:
        rules_.add("volunteer_unfilled")
    if rules_ and not v.empty:
        v = v[~(v["rule_id"].isin(rules_) & (v["severity"] == "check"))]
    if away and st_.rule_id in TIME_OFF_SAYS and not v.empty:
        v = v[v["rule_id"] != TIME_OFF_RULE]
    said = SAME_NEED_WORDS.get(st_.rule_id, ())
    if said and not a.empty:
        a = a[~a["reason"].str.lower().map(lambda r: any(w in r for w in said))]
    return v, a


def _open_conflicts(v: pd.DataFrame) -> list[dict]:
    if v.empty:
        return []
    return [r for r in v.to_dict("records") if r.get("severity") == "conflict"]


def _need_why(ctx: ui.Context, ev, st_: readiness.Status) -> str:
    """For a role that plans: why the booking needs someone, in the words the Assign pop-up uses (fixes.need_of:
    "Indy T. can't make it.", "Wren G. is on time off then."), else the status's own detail."""
    from . import fill
    kind = st_.rule_id.removeprefix("need_")
    for n in fill.needs_here(ctx, ev.to_dict()):
        if n["kind"] == kind and n.get("why"):
            return n["why"]
    return st_.detail


SEE_OPEN_NEEDS = "Program managers see it on Open needs."
_AGAIN_RE = re.compile(r"^\d+ more (?:volunteers?|interns? or volunteers?|horses?)(?: still)? needed\.?$", re.I)


def _says_again(st_: readiness.Status) -> bool:
    """A status detail that only says the chip again ("Needs 1 volunteer" · "1 more volunteer needed")."""
    return bool(_AGAIN_RE.match(str(st_.detail or "").strip()))


def named_words(ctx: ui.Context, text, hit: dict | None = None, ids=()) -> str:
    """Rule words with each booking they're about named as Details' heading names it ("Pickleball · Sample Community
    Club", never "PB - Sample Community Club"; ui.title_words). Initials and other words are left as they are."""
    out = str(text or "")
    ids = list(ids if ids is not None and len(ids) else (hit or {}).get("event_ids") or [])
    pairs = []
    for i in dict.fromkeys(str(x) for x in ids):
        e = ctx.by_id.get(i)
        if e is not None:
            raw, named = str(e.get("title") or ""), ui.title_words(e, ctx)
            if raw and named and raw != named:
                pairs.append((raw, named))
    for raw, named in sorted(pairs, key=lambda p: -len(p[0])):  # a longer title first: never half of one
        out = out.replace(raw, named)
    return out


def named_frame(ctx: ui.Context, df: pd.DataFrame) -> pd.DataFrame:
    """Hits or "needs attention" items to show, their words naming the bookings (named_words); the rows themselves
    (their keys, what fixes read) are left alone."""
    if df is None or df.empty:
        return df

    def ids_of(r) -> list:
        i = r.get("event_ids")
        if i is not None and not isinstance(i, str) and hasattr(i, "__iter__"):
            return [str(x) for x in i]
        return [str(r["event_id"])] if r.get("event_id") is not None else []
    rows = df.to_dict("records")
    df = df.copy()
    for col in ("message", "recommendation", "reason"):
        if col in df.columns:
            df[col] = [named_words(ctx, r.get(col), ids=ids_of(r)) if isinstance(r.get(col), str) else r.get(col)
                       for r in rows]
    return df


def status_words(ctx: ui.Context, ev, *, planner: bool, conflicts: list[dict] | None = None,
                 ski_conflict: bool = False) -> list[str]:
    """The status line in words, a line each (the first the status, then a conflict): "✕ No instructor · Indy T.
    can't make it", "✓ Ready · ✎ Changed in Roundup", "⚠︎ Conflict: Move one of Rowan Drift's two bookings at
    12:45 PM". A staff member or volunteer never reads a colleague's name or time off here: their why is the
    status's own words, and a need an instructor, staff or a horse fills says where the program managers see it."""
    from .. import clash
    st_ = ctx.status(ev)
    conflicts = list(conflicts or [])
    first: list[str] = []
    ready_but = st_.key == readiness.READY and bool(conflicts or ski_conflict)  # never Ready beside a conflict
    if st_.applies and not ready_but:
        first.append(st_.chip)
        if st_.problem:
            if planner:
                first.append("" if _says_again(st_) else _sentence(_need_why(ctx, ev, st_)))
            elif st_.rule_id in ("need_instructor", "need_staff", "need_horse"):
                first.append(_sentence(SEE_OPEN_NEEDS))
            elif not _says_again(st_):
                first.append(_sentence(st_.detail))
        elif st_.key != readiness.READY:
            first.append(_sentence(st_.detail))
    if ui.changes(ctx, ev):
        first.append(ui.CHANGED_LABEL)
    out = [" · ".join(x for x in first if x)] if first else []
    if conflicts:
        hit = conflicts[0]
        said = (named_words(ctx, clash.headline(hit, ctx.by_id, names=clash.staff_names(ctx.snap.staff),
                                                resources=ctx.snap.resources), hit)
                if planner else str(hit.get("rule") or ""))
        more = f" (and {ui.plural(len(conflicts) - 1, 'more')})" if len(conflicts) > 1 else ""
        out.append(f"\u26a0\ufe0e Conflict: {_sentence(said)}{more}")
    elif ski_conflict:
        out.append("\u26a0\ufe0e Conflict: a ski rule is broken (below)")
    return [x for x in out if x]


def status_html(ctx: ui.Context, ev, lines: list[str]) -> str:
    """The status line as a box with its status's edge (rb-fixbox), its chip a pill and the changed mark navy."""
    if not lines:
        return ""
    st_ = ctx.status(ev)
    rows = []
    for i, line in enumerate(lines):
        if line.startswith("\u26a0\ufe0e Conflict"):
            rest = line.split(":", 1)[1].strip() if ":" in line else ""
            rows.append(f"<div class='rb-fixbox-head'>{ui.status_chip(None, True)}"
                        f"<span class='rb-dt-why'>{html.escape(ui.keep_together(rest))}</span></div>")
            continue
        bits = line.split(" · ")
        head = ""
        if i == 0 and st_.applies and bits and bits[0] == st_.chip:
            head, bits = ui.status_chip(st_), bits[1:]
        said = []
        for b in bits:
            if b == ui.CHANGED_LABEL:
                # The mark keeps to its first word; the words wrap between them in a narrow pop-up.
                said.append(f"<span class='rb-dt-changed'>{html.escape(b.replace(' ', ui.NBSP, 1))}</span>")
            else:
                said.append(f"<span class='rb-muted'>{html.escape(ui.keep_together(b))}</span>")
        rows.append(f"<div class='rb-fixbox-head'>{head}{' '.join(said)}</div>")
    key = st_.key if st_.applies else "unknown"
    if key == readiness.READY and any(x.startswith("\u26a0\ufe0e Conflict") for x in lines):
        key = "conflict"  # the conflict's own look (theme.CONFLICT: dashed), never Ready's green beside it
    return (f"<div class='rb-fixbox rb-fixbox-{key}' role='group' aria-label='Status' data-part='status'>"
            + "".join(rows) + "</div>")


# ---------------------------------------------------------------------------
# 2. What to do (planners) / your booking (staff members and volunteers)
# ---------------------------------------------------------------------------
def _ranked(ctx: ui.Context, ev) -> list[dict]:
    """Everyone free for the whole booking, in the one order (fixes.rank_people), in the place of someone on it on
    time off then (fixes.need_of), never someone who said they can't make it."""
    from . import fill
    evd = ev.to_dict()
    need = next((n for n in fill.needs_here(ctx, evd) if n["kind"] in ("instructor", "staff")), None)
    return fixes.rank_people(evd, ctx.snap.events, ctx.snap.staff, ctx.plans, mine=ctx.view.programs,
                             instead_of=str(need["replaces"]) if need is not None else "")


def _people_todo(ctx: ui.Context, ev, key: str, fit: bool) -> None:
    """A booking that needs an instructor or staff: the best fit first (ui._best_fit: who, why, what it breaks,
    Assign and publish, Save as a draft), the rest folded under "Other choices", each with Assign. A role that
    plans but doesn't assign sees who is free, in a short table."""
    from .. import needs as needs_mod
    with st.spinner(FIT_WAIT):  # drawn only past half a second: a quick answer never flashes it
        ranked = _ranked(ctx, ev)
    if not ranked:
        st.caption("How to fix: nobody qualified is free for that whole block without breaking a staff rule "
                   "(double-booking, weekly hours, days off). Ask a flex or on-call instructor, or move the lesson.")
        return
    to_come = pd.Timestamp(ev["start"]) >= pd.Timestamp(ui.today(ctx))
    best = False
    if fit and ctx.can("assignments") and ctx.store is not None and to_come:
        with st.spinner(FIT_WAIT):
            best = ui._best_fit(ctx, ev, key)
    if best:
        others = ranked[:6]
        with st.expander(f"Other choices ({ui.plural(len(ranked), 'person', 'people')} free then)"):
            st.caption("Free for the whole block, with no conflict (the same checks as Find a time). Assign opens "
                       "their day beside the booking.")
            ui._free_rows(ctx, ev, others, key)
        return
    free = pd.DataFrame(ranked, columns=[*needs_mod.FREE_COLUMNS, "best"])
    who = "these people are free" if len(free) <= 6 else f"the first 6 of the {len(free)} people free"
    st.markdown(f"<strong>How to fix:</strong> {who} for the whole block, with no conflict (the same checks as "
                "Find a time):", unsafe_allow_html=True)
    table = free.head(6)[["name", "status", "usual", "hours_this_week", "before", "after"]].rename(
        columns={"name": "Who", "status": "Where they are", "usual": "Weekly hours",
                 "hours_this_week": "Hours this week", "before": "Just before", "after": "Just after"})
    drawn = ui.table_html(table, f"Free for {ui.title_words(ev, ctx)}", "rb-free")
    first = f"data-label='Who'>{html.escape(ui.keep_together(str(table.iloc[0]['Who'])))}"
    drawn = drawn.replace(first, f"{first}<span class='rb-muted'>{ui.NBSP}· Best{ui.NBSP}fit</span>", 1)
    st.markdown(drawn, unsafe_allow_html=True)


VOLUNTEERS_FIX = ("<strong>How to fix:</strong> the volunteer team fills volunteer spots in HandsOn Connect (Roundup "
                  "counts them once they're back in the source), or offers the urgent ones to volunteers free then, "
                  "who pick them up on Home.")


ASK_TEAM_WORDS = rstore_mod.ASK_TEAM  # "Ask the volunteer team to offer it": a program manager's or Leadership's ask, in
# the words the offer pop-up and Open needs use (store.needs_sign_off)
OFFER_VOLUNTEERS_WORDS = "Offer this shift to volunteers"  # the volunteer team's own offer is its yes


def volunteer_ask(ctx: ui.Context, ev) -> str:
    """The words of the volunteer ask this role may make for a booking still to come that is short of volunteers:
    "Ask the volunteer team to offer it" for a program manager or Leadership (their offer waits for the team's yes), "Offer this
    shift to volunteers" for the volunteer team; "" when there is none (a draft, a booking gone by, a role that can't
    offer it). The ask is Open needs' (?offer=), as Details' button row has it: never Prepare files or HandsOn
    Connect."""
    from .. import offers
    from .. import store as rstore
    if ui.PAGES.get("needs") is None or pd.Timestamp(ev["start"]) < pd.Timestamp(ui.today(ctx)):
        return ""
    if not any(k == "volunteers" for k, _ in offers.offerable(ev)) or not rstore.can_offer(ctx.view.role,
                                                                                           "volunteers"):
        return ""
    return ASK_TEAM_WORDS if rstore.needs_sign_off(ctx.view.role, "volunteers") else OFFER_VOLUNTEERS_WORDS


def _volunteers_todo(ctx: ui.Context, ev, key: str) -> None:
    """How a volunteer spot gets filled (the status line says how many), with the ask right under it, in reach
    above the facts (volunteer_ask: "Ask the volunteer team to offer it")."""
    st.markdown(VOLUNTEERS_FIX, unsafe_allow_html=True)
    ask = volunteer_ask(ctx, ev)
    if ask:
        with st.container(key=f"rb_dt_vol_ask_{ui.wkey(key, ev['event_id'])}"):
            st.page_link(ui.PAGES["needs"], label=ask, icon=":material/campaign:",
                         query_params={"offer": str(ev["event_id"])})


def todo_kind(ctx: ui.Context, ev) -> str:
    """Which part What to do leads with for a role that plans: "ski" (a ski sheet lesson's own lists), "people" (an
    instructor or staff to find), "volunteers", "horse", or "" (only its hits, or nothing)."""
    from . import ski_cover
    st_ = ctx.status(ev)
    ski = ski_cover.is_sheet_lesson(ctx, ev)
    if ski and (st_.rule_id in ("need_instructor", "need_staff")
                or bool(ski_cover.problems(ctx, ev)) or bool(ski_cover.checks(ctx, ev))):
        return "ski"
    if not ski and st_.rule_id in ("need_instructor", "need_staff"):
        return "people"
    return {"need_volunteers": "volunteers", "need_horse": "horse"}.get(st_.rule_id, "")


def volunteer_ask_in_todo(ctx: ui.Context, ev) -> bool:
    """Whether Details drew the volunteer ask in What to do (a role that plans, a booking short of volunteers, an
    ask this role may make): Details' button row (ui._booking_actions) then leaves out its own copy."""
    return bool(ui.plans_here(ctx) and todo_kind(ctx, ev) == "volunteers" and volunteer_ask(ctx, ev))


def _how_to_fix(ctx: ui.Context, hit: dict) -> None:
    """The rule's own suggested fix, its bookings named in words."""
    if hit.get("recommendation"):
        said = named_words(ctx, hit["recommendation"], hit)
        st.markdown(f"<strong>How to fix:</strong> {html.escape(ui.keep_together(said))}", unsafe_allow_html=True)


def named_fix(ctx: ui.Context, fix: fixes.Fix, hit: dict) -> fixes.Fix:
    """A ready-made fix whose words name its bookings as Details' heading does ("Pickleball · Sample Community
    Club uses Board Room instead of MPR3", never "PB - ..."): a copy, so Conflicts' kept fixes are left alone."""
    ids = [*((hit or {}).get("event_ids") or []), *(r.get("event_id") for r in fix.rows)]
    ids = [str(i) for i in ids if i is not None]
    return dataclasses.replace(fix, label=named_words(ctx, fix.label, ids=ids),
                               changes=named_words(ctx, fix.changes, ids=ids), done=named_words(ctx, fix.done, ids=ids))


def fix_spot(key: str, ev) -> str:
    """Where a ready-made fix picked in What to do says what it did: one spot a booking, so the line stays where it
    was done once the fix has settled the conflict and the fix's row is gone (assign.note / show_done)."""
    return f"dt-fix-{ui.wkey(key, ev['event_id'])}"


def _conflict_fix(ctx: ui.Context, hit: dict, key: str, where: str) -> None:
    """A conflict's best ready-made fix, with that fix's buttons (as Conflicts' Ways to fix it draws them; worked
    out once and kept with Conflicts' own, views/conflicts._cached). A role that can't put fixes in place reads the
    rule's suggested fix instead."""
    from .. import skicover, todo
    from . import assign
    from . import conflicts as conflicts_view
    if not conflicts_view._sees_fixes(ctx):
        _how_to_fix(ctx, hit)
        return
    found, said = conflicts_view._cached(ctx, ("hit", hit["key"]), lambda: fixes.options(
        hit, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, today=ui.today(ctx),
        ski=skicover.inputs(ctx.snap), now=todo.now_for(ctx.snap.mode, ui.today(ctx))))
    if not found:
        _how_to_fix(ctx, hit)
        assign.show_done(where)
        return
    best = named_fix(ctx, conflicts_view.order_ways(found, ctx)[0][0], hit)
    assign.show_done(where)  # what the fix just picked did, where it was, above the next conflict's best fix
    # The keys carry the booking too: a list of several bookings (ui.event_expanders) can show two with one hit.
    conflicts_view._ways([best], said, ctx, ui.wkey("dt", key, where, hit["key"]), str(hit.get("rule") or ""),
                         where=where)


def what_to_do(ctx: ui.Context, ev, key: str, *, fit: bool, v: pd.DataFrame, a: pd.DataFrame,
               conflicts: list[dict]) -> None:
    """For a role that plans: the one thing to do and the buttons to do it, right here."""
    from . import ski_cover
    st_ = ctx.status(ev)
    ski = ski_cover.is_sheet_lesson(ctx, ev)
    kind = todo_kind(ctx, ev)
    ski_more, people_need = kind == "ski", kind == "people"
    anything = bool(kind) or not v.empty or not a.empty
    if fit:
        ui._fit_said(ctx, ev, key)  # what its best fit's button just did, even once it needs no one
        if ski and not ski_more:
            ski_cover.said(ctx, ev, key, fit)
    from . import assign
    where = fix_spot(key, ev)
    if not anything:
        assign.show_done(where)  # a fix picked here just settled it: what it did stays where it was done
        return
    st.markdown(_part("todo", TODO_WORDS), unsafe_allow_html=True)
    if ski_more:
        ski_cover.details(ctx, ev, key, fit)  # its must-rule problems and checks, then Who could cover
    elif people_need:
        _people_todo(ctx, ev, key, fit)
    elif kind == "volunteers":
        _volunteers_todo(ctx, ev, key)
    elif kind == "horse":
        st.markdown(f"<strong>How to fix:</strong> {ui.plural(st_.count, 'more horse')} needed. "
                    "The Horses tab on the Equestrian page shows which horses are free.", unsafe_allow_html=True)
    # A conflict: What to do starts with its fix, since the status line above already names it (cp3a #37); the
    # other hits and checks follow, each once.
    if conflicts:
        _conflict_fix(ctx, conflicts[0], key, where)
        if not v.empty and "key" in v.columns:
            v = v[v["key"].astype(str) != str(conflicts[0].get("key"))]
    if not v.empty or not a.empty:
        st.markdown(ui._problems_html(named_frame(ctx, v), named_frame(ctx, a), steps=not conflicts),
                    unsafe_allow_html=True)
    if not conflicts:
        assign.show_done(where)
    label, url = ui.sheet_link(ev)
    if url:
        st.link_button(label, url, icon=":material/open_in_new:", key=ui.wkey("sheet", key, ev["event_id"]))


def _own_state(ctx: ui.Context, ev, sid: str) -> str | None:
    """This person's answer on their own booking ('confirmed', 'declined' or ''), or None when it isn't theirs:
    on it, or off it because they said they can't make it."""
    if not sid:
        return None
    mine = planning.on_it(ev, sid) or sid in planning.declined_by(ev)
    return planning.answer_for(ctx.plans, str(ev["event_id"]), sid) if mine else None


def yours(ctx: ui.Context, ev, key: str, *, v: pd.DataFrame) -> None:
    """For a staff member or volunteer: Confirm and Can't make it on their own booking (answer.buttons, the
    answer said here once it's given), what else it still needs in a line, their own hits, and a volunteer's "I
    can help" on a spot the volunteer team offered."""
    from . import answer
    st_ = ctx.status(ev)
    sid = str(ctx.view.staff_id or "")
    state = _own_state(ctx, ev, sid)
    if state is not None and ctx.store is not None:
        may = answer.can_answer(ctx, sid) and answer.answerable(ev, answer.now(ctx))
        if may or state:
            with st.container(horizontal=True, gap="small", vertical_alignment="center",
                              key=f"rb_dt_answer_{ui.wkey(key, ev['event_id'])}"):
                st.markdown(answer.state_chip(state), unsafe_allow_html=True, width="content")
                if may:
                    answer.buttons(ctx, ev, sid, ui.wkey("dt-ans", key, ev["event_id"]), state=state,
                                   name=answer.words(ev), spot=("details", str(ev["event_id"])))
        done = answer.take_done("details")
        if done is not None:
            st.markdown(answer.done_html(done.ok, done.words), unsafe_allow_html=True)
    if st_.problem:
        lines = ui.need_lines(ev, st_)
        if st_.rule_id in ("need_instructor", "need_staff", "need_horse") and lines:
            lines = lines[1:]  # the status line says it, and where program managers see it
        for line in lines:
            st.markdown(f"<div>{html.escape(line)}</div>", unsafe_allow_html=True)
    if not v.empty:  # only the hits this role sees on Conflicts, without the planners' fixes
        st.markdown(ui._problems_html(named_frame(ctx, v), pd.DataFrame(), steps=False), unsafe_allow_html=True)
    if st_.problem and ctx.view.role == "Volunteer":
        ui._volunteer_hand(ctx, ev, key)


# ---------------------------------------------------------------------------
# 3. The facts
# ---------------------------------------------------------------------------
def volunteer_words(ctx: ui.Context, ev, listed: list[str]) -> str:
    """The Volunteering row: a dot a spot ("●●○", filled for each volunteer on it) and "2 of 3", counted as Open
    needs counts them (readiness.volunteer_counts: a spot picked up in Roundup is filled); the volunteers named
    after it (first name and initial) only where they may be (ctx.volunteer_names_ok). "" with no volunteer spot."""
    st_ = ctx.status(ev)
    have, need = readiness.volunteer_counts({"vol": listed}, st_, ev)
    total = have + need
    if total <= 0:
        return ""
    dots = "\u25cf" * have + "\u25cb" * need if total <= DOTS_UP_TO else ""
    said = f"{have} of {total}"
    names = ""
    if ctx.volunteer_names_ok and have:
        on = [people.short_name(x) for x in listed if not str(x).endswith("needed")]
        on += [ui.person_words(ctx, s) for s in planning.volunteers_added(ev)]
        names = ", ".join(dict.fromkeys(on))
    return " ".join(x for x in (dots, said) if x) + (f" · {names}" if names else "")


# The status line says the first; the second is planning.merge's word for it once a published plan staffs the
# booking, which "✎ Changed in Roundup" and History in Roundup already say (and which reads like a need still open).
_DROP_ALWAYS = ("not staffed", "staffed in roundup")


def notes_left(ctx: ui.Context, ev, *, teaching: bool, horses: bool) -> str:
    """The note lines Details still has to show, as people.shown_notes writes them: none already said above it.
    "Staff:" when the Teaching row names who is on it, the volunteers' count line (Volunteering counts them),
    "Horse:"/"Horses:" when the Horses row names them, "Lesson Time:" unless it says the time was moved, and
    "NOT STAFFED:" (the status line says it) or "Staffed in Roundup:" (History says it). What's left: "Scheduled
    By", "Date Scheduled", the volunteer roles and their shift, and anything else the source wrote."""
    kept = []
    for part in str(ev.get("notes") or "").split(" | "):
        head, sep, _ = part.partition(":")
        h = head.strip().lower() if sep else ""
        if h in _DROP_ALWAYS:
            continue
        if h == "staff" and teaching:
            continue
        if sep and people._HELPERS_HEAD_RE.match(head.strip()):
            continue
        if h in ("horse", "horses") and horses:
            continue
        if h == "lesson time":
            one = ev.copy()
            one["notes"] = part
            said = people.shown_notes(one, ctx.roster, ctx.volunteer_names_ok, plans=ctx.plans)
            if "(was " not in said and "a draft moves" not in said:
                continue
        if part.strip():
            kept.append(part)
    if not kept:
        return ""
    left = ev.copy()
    left["notes"] = " | ".join(kept)
    return people.shown_notes(left, ctx.roster, ctx.volunteer_names_ok, plans=ctx.plans)


SALESFORCE_ROW = ""  # the label of the line under When that gives Salesforce's time: none, it says it itself


def fact_rows(ctx: ui.Context, ev) -> list[tuple[str, str]]:
    """Details' facts as (label, words), in order; a row with no words is left out where it's drawn."""
    named = ui.who(ev, ctx, short=False)
    rows = [("When", ui.when_text(ev)), ("Where", ", ".join([x for x in [ev["location"], *ev["rooms"]] if x]))]
    # A ski sheet lesson Salesforce has at another time: "Salesforce says 12:30 PM." right under When, a line of its
    # own with no label of its own (owner, Dec 23, 2026: the sheet's time everywhere, Salesforce's in Details and the
    # Audit); nothing when they agree.
    sf = skidays.salesforce_line(ev, ctx.snap)
    if sf:
        rows.insert(1, (SALESFORCE_ROW, sf))
    staffing, total = ui._staff_rows(ev, ctx, named["teach"])
    rows += staffing
    teaching = any(v for _, v in staffing)  # the Teaching row says who is on it (away ones counted)
    rows.append((people.WORDS["vol"], volunteer_words(ctx, ev, named["vol"])))
    if ev["event_type"] == "individual lesson" and named["part"]:
        initials = "." in "".join(named["part"])
        rows.append((people.WORDS["part"], ", ".join(named["part"]) + (" (initials only)" if initials else "")))
    if pd.notna(ev["capacity"]):
        left = ev["spots_remaining"]
        spots = "" if pd.isna(left) else (f" · overbooked by {int(-left)}" if left < 0 else
                                          f" · {ui.plural(int(left), 'spot')} left")
        booked = int(ev["booked"]) if pd.notna(ev["booked"]) else "?"
        rows.append(("Signed up", f"{booked} of {int(ev['capacity'])} signed up{spots}"))
    elif pd.notna(ev["booked"]):
        label = {"ski_schedule": "On the roster", "equestrian_schedule": "Riders"}.get(ev["source"], "People")
        rows.append((label, f"{int(ev['booked'])}" + (" (estimate)" if ev["status"] == "estimate" else "")))
    rows += total
    if ev["group_name"] and not words.leads_with_words(ev):  # "PC ALL - Winter Club gear check": no group takes part
        rows.append((people.WORDS["part"], ev["group_name"]))
    program = words.program(ev.get("program_code")) if "program_code" in ev else ""
    program = program or (ev["program"] if ev["program"] and ev["program"] != ev["title"] else "")
    if program and program != ev["title"]:
        rows.append(("Program", program))  # its name, never its code
    vehicles = [words.vehicle(r, ctx.snap.resources) for r in (ev["vehicles"] or [])]
    horses = ev["source"] == "equestrian_schedule"
    kit = [str(r) if horses else ctx.resource_name(str(r)) for r in (ev["equipment"] or [])]
    rows += [("Vehicles", ", ".join(vehicles)), ("Horses" if horses else "Equipment", ", ".join(kit))]
    rows.append(("Notes", notes_left(ctx, ev, teaching=teaching, horses=horses and bool(kit))))
    if ev["parse_confidence"] != "high":
        rows.append(("Please check", "Some details were read from the entry's wording, so check the original if "
                                     "anything looks off."))
    return rows


def facts(ctx: ui.Context, ev, key: str) -> None:
    """The kind of booking and its calendar, then each fact a row (a pencil beside each a role may change)."""
    from . import edit
    cals = ev.get("cals") or [ev.get("cal", "other")]
    chips = "".join(ui.cal_chip(k) for k in cals)
    badge = "" if ev["status"] == "confirmed" else ui.status_badge(ev["status"])
    st.markdown(f"<div class='rb-dt-kind' data-part='facts'>{chips}{badge}<span class='rb-muted'>"
                f"{html.escape(ui.kind_line(ev, cals))}</span></div>", unsafe_allow_html=True)
    rows = fact_rows(ctx, ev)
    if not edit.detail_rows(ctx, ev, rows, key):
        st.markdown(ui._kv(rows), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# 4. History in Roundup
# ---------------------------------------------------------------------------
VOLUNTEER_ROLE = "Volunteer"


def line_words(ctx: ui.Context, h: dict, ev=None) -> str:
    """One History line in words, as changes.history writes it ("Wed 8:14 AM · Program manager · Moved from 10:30
    AM"), with a volunteer's change made by "A volunteer" and no volunteer named in what changed (the log never
    names one; views/changed's guard all the same), and the booking named as Details' heading names it ("Cycling ·
    Sample Community Club", never "CY - ..."). Never a note or a reason: the log keeps none."""
    from .changed import _volunteer_free
    said = str(h.get("words") or "")
    bits = said.split(" · ", 2)
    if len(bits) == 3:
        when, role, what = bits
        role = "A volunteer" if role == VOLUNTEER_ROLE else role
        said = " · ".join([when, role, _volunteer_free(what, ctx)])
    if ev is not None:
        raw, named = str(ev.get("title") or ""), ui.title_words(ev, ctx)
        if raw and named and raw != named:
            said = said.replace(raw, named)
    return _volunteer_free(said, ctx)


def history_items(ctx: ui.Context, ev) -> list[dict] | None:
    """Roundup's own changes to this booking (and the hidden Salesforce twins it shows), newest first, one line per
    click (changes.history), each {"id", "words", "may_undo", "line"}: may_undo is the store's own test for this role
    and person now (changes.may_undo), so Undo is drawn only where it works. None when there is no store to read
    them from, or its log can't be read."""
    if ctx.store is None:
        return None
    from .. import data
    try:
        log = changes_view.read_log(ctx)
    except Exception:  # noqa: BLE001 - a store too old or too new for this read: no history, never a broken pop-up
        return None
    now = data.mountain_now()
    ids = [str(ev["event_id"]), *ctx.twin_pairs.get(ev["event_id"], ())]
    out, seen = [], set()
    for eid in ids:
        for h in changes_mod.history(log, eid, role=ctx.view.role, by_key=changes_view.my_key(ctx), now=now,
                                     events_by_id=ctx.by_id, own_staff_id=str(ctx.view.staff_id or "")) or []:
            k = h.get("id")
            if k in seen:
                continue
            seen.add(k)
            out.append({"id": k, "at": h.get("at"), "words": line_words(ctx, h, ctx.by_id.get(eid, ev)),
                        "may_undo": bool(h.get("may_undo")), "line": h.get("line") or {}})
    if len(ids) > 1:  # newest first across the twins too
        out.sort(key=lambda it: (pd.Timestamp(it["at"]) if it["at"] is not None else pd.Timestamp.min,
                                 int(it["id"] or 0)), reverse=True)
    return out


def undo_on_screen() -> set[int]:
    """The assignments whose Undo already sits beside a done line in this pop-up (a best fit's Assign and publish,
    assign.UNDO; a Details row's change, edit.UNDO; each kept while its line shows): History doesn't draw a second
    Undo for the same change (cp2 #19: one line, one Undo)."""
    from . import assign, edit
    notes = st.session_state.get(assign.NOTES, {}) or {}
    ids: set[int] = set()
    for name in (assign.UNDO, edit.UNDO):
        for where, val in (st.session_state.get(name) or {}).items():
            if not val or where not in notes:
                continue
            first = val[0]
            for i in (first if isinstance(first, (list, tuple)) else [first]):
                try:
                    ids.add(int(i))
                except (TypeError, ValueError):
                    pass
    return ids


def _assignment_ids(line: dict) -> set[int]:
    out = set()
    for r in line.get("rows") or []:
        if str(r.get("table_name")) == "assignments":
            try:
                out.add(int(float(r.get("record_id"))))
            except (TypeError, ValueError):
                pass
    return out


def _undo(ctx: ui.Context, line: dict, where: str) -> None:
    """Undo beside a History line (a callback): the store takes back what that one click did (Store.undo_batch or
    Store.undo, through views/changes_view.do_undo, which says what it did here or why it can't)."""
    changes_view.do_undo(ctx, line, where)


def _show_all(eid: str) -> None:
    st.session_state.setdefault(SHOW_ALL, {})[eid] = True


def history(ctx: ui.Context, ev, key: str) -> None:
    """History in Roundup: what Roundup itself changed on this booking, newest first ("Wed 8:14 AM · Program
    manager · moved from 10:30 AM"), at most HISTORY_SHOWN then "Show all", Undo beside a line only where it
    still works (changes.may_undo, the store's own tests). A volunteer's change reads "A volunteer"; never a note or
    a reason. With no store to read: the Planned in Roundup list, with its Undo (ui.plan_block)."""
    from . import assign
    items = history_items(ctx, ev)
    eid = str(ev["event_id"])
    if items is None:
        planned = ui.plan_lines(ev, ctx)  # plan_block names itself "Planned in Roundup": no second heading
        if not ui.plan_block(ev, ctx, key) and planned:
            lines = "".join(f"<li>{ui.status_badge(s) if s != 'published' else ''}{html.escape(t)}</li>"
                            for s, t in planned)
            st.markdown(f"<div class='rb-plans'><strong>Planned in Roundup</strong><ul>{lines}</ul></div>",
                        unsafe_allow_html=True)
        return
    waiting = [(s, t) for s, t in ui.plan_lines(ev, ctx) if s == "request"]  # not changes yet: still asked for
    where = f"dt-hist-{ui.wkey(key, eid)}"
    said = st.session_state.get(assign.NOTES, {}).get(where)
    if not items and not waiting and not said:
        return
    st.markdown(_part("history", HISTORY_WORDS), unsafe_allow_html=True)
    every = st.session_state.get(SHOW_ALL, {}).get(eid)
    shown = items if every else items[:HISTORY_SHOWN]
    elsewhere = undo_on_screen()
    with st.container(key=f"rb_dt_hist_{ui.wkey(key, eid)}"):
        for i, it in enumerate(shown):
            line = f"<div class='rb-plans rb-plan-line'>{html.escape(ui.keep_together(it['words']))}</div>"
            mine = _assignment_ids(it["line"])
            if mine and mine <= elsewhere:  # its Undo is beside the done line just above: one Undo a change
                st.markdown(line, unsafe_allow_html=True)
            elif it["may_undo"] and it["id"] is not None and ctx.store is not None:
                with ui.decision_row(line, f"dt-hist-{ui.wkey(key, eid, i)}"):
                    ui.action_button("undo", "Undo", ui.wkey("dt-undo", key, eid, it["id"]),
                                     f"Undo: {it['words']}", on_click=_undo, args=(ctx, it["line"], where))
            else:
                st.markdown(line, unsafe_allow_html=True)
        for s, t in waiting:
            st.markdown(f"<div class='rb-plans rb-plan-line'>{ui.status_badge(s)}{html.escape(t)}</div>",
                        unsafe_allow_html=True)
        if len(items) > len(shown):
            st.button(f"Show all {len(items)}", key=ui.wkey("dt-hist-all", key, eid), type="tertiary",
                      on_click=_show_all, args=(eid,))
        assign.show_done(where)


# ---------------------------------------------------------------------------
# 5. The buttons, and where it comes from
# ---------------------------------------------------------------------------
FOOTER = "rb_dt_footer_"  # the key of the footer Details keeps its buttons in when it is shown on its own


def footer(ctx: ui.Context, ev, key: str) -> None:
    """Details on its own in the pop-up: its one row of buttons (actions) in a footer that stays on screen at the
    pop-up's bottom, under everything else, so they are in reach however long the booking's details run."""
    with st.container(key=f"{FOOTER}{ui.wkey(key, ev['event_id'])}"):
        actions(ctx, ev, key)


def actions(ctx: ui.Context, ev, key: str) -> None:
    """One row of buttons, as the role may: Find an instructor (or whatever it needs), Change this booking, Offer
    this shift, Mark … out (ui._booking_actions); Ask Salesforce for a change; the program's own schedule."""
    with st.container(key=f"rb_dt_actions_{ui.wkey(key, ev['event_id'])}", horizontal=True, gap="small",
                      vertical_alignment="center"):
        ui._booking_actions(ev, ctx, key)
        sold = [ctx.by_id[h] for h in ctx.twin_pairs.get(ev["event_id"], ()) if h in ctx.by_id]
        if ctx.can("change_requests") and ui.PAGES.get("prepare") is not None:
            from ..exports.change_requests import target_of
            asked = next((e for e in (ev, *sold) if target_of(e) is not None), None)
            if asked is not None:
                st.page_link(ui.PAGES["prepare"], label="Ask Salesforce for a change to this",
                             icon=":material/edit_note:", query_params={"cr": str(asked["event_id"])})
        board = ui.board_link(ev)
        if board and ui.PAGES.get("programs") is not None:
            st.page_link(ui.PAGES["programs"], label=board[1], icon=":material/view_timeline:",
                         query_params={"cal": board[0], "day": pd.Timestamp(ev["start"]).date().isoformat()})
        if ev["web_link"] and not ui.plans_here(ctx):
            st.link_button(f"Open in {'Outlook' if ev['source'] == 'outlook' else 'Salesforce'}", ev["web_link"],
                           key=ui.wkey("src", key, ev["event_id"]), icon=":material/open_in_new:")


def source(ctx: ui.Context, ev, key: str) -> None:
    """For a role that plans, folded: where the booking comes from and when Roundup last read it, who needs to
    know about a change, and the link to the record."""
    sold = [h for h in ctx.twin_pairs.get(ev["event_id"], ()) if h in ctx.by_id]
    with st.expander(SOURCE_WORDS):
        if ctx.snap.mode == "sample":
            note = " · sample booking, so there's nothing to open in Outlook or Salesforce"
        else:
            note = f" · record {ev['source_id']}" if ev["source_id"] and not ev["web_link"] else ""
        st.markdown(f"<span class='rb-muted' data-part='source'>Source: {html.escape(ui.source_label(ev))} · as of "
                    f"{html.escape(ui.source_as_of(ctx, ev))}{' · sign-ups from Salesforce' if sold else ''}"
                    f"{html.escape(note)}</span>", unsafe_allow_html=True)
        teams = rules.who_needs_to_know(ev, ctx.snap.staff)
        st.markdown(f"<span class='rb-muted'><strong>Who needs to know:</strong> {html.escape(' · '.join(teams))}"
                    "</span>", unsafe_allow_html=True)
        if ev["web_link"]:
            st.link_button(f"Open in {'Outlook' if ev['source'] == 'outlook' else 'Salesforce'}", ev["web_link"],
                           key=ui.wkey("src", key, ev["event_id"]), icon=":material/open_in_new:")


# ---------------------------------------------------------------------------
# The whole of it
# ---------------------------------------------------------------------------
def _volunteers_open(ev) -> int:
    from .. import needs as needs_mod
    return sum(int(n) for kind, n, _ in needs_mod.needs_of(ev) if kind == "volunteers")


def _reran() -> None:
    """A row or Back clicked inside the pop-up changed which booking it shows: the pop-up's own run still has the
    old ones, so the page runs again and draws the new one (one pop-up at a time, as ui._details_dialog does for
    the Assign pop-up)."""
    if st.session_state.pop(PICKED, None):
        st.rerun()


def _go_back(back: dict, page: str) -> None:
    st.session_state[DIALOG] = {"ids": list(back.get("ids") or []), "page": page,
                                "heading": str(back.get("heading") or "")}
    st.session_state[PICKED] = True


def _back(ctx: ui.Context, ev, key: str) -> None:
    """"Back to the 5 bookings" at the top of a booking opened from a list (many)."""
    d = st.session_state.get(DIALOG) or {}
    back = d.get("back")
    if not back or str(ev["event_id"]) not in ctx.kept_ids(d.get("ids") or []):
        return
    n = len(ctx.kept_ids(back.get("ids") or []))
    st.button(f"Back to the {ui.plural(n, 'booking')}", key=ui.wkey("dt-back", key, ev["event_id"]),
              icon=":material/arrow_back:", type="tertiary", on_click=_go_back, args=(back, d.get("page", "")))


def draw(ctx: ui.Context, ev, *, key: str = "", page: str = "", fit: bool = True) -> None:
    """Details for one booking, the same whichever page opened it (the module's docstring says what, in order).
    `page` only says where the pop-up opened from; `fit` False keeps the best fit out (a booking in a list)."""
    _reran()
    _css()
    ev = _series(ev)
    _back(ctx, ev, key)
    planner = ui.plans_here(ctx)
    v, a = conflict_hits(ctx, ev, planner)
    from .. import away as away_mod
    v, a = without_same_need(ctx.status(ev), v, a, volunteers=_volunteers_open(ev), away=bool(away_mod.who(ev)))
    conflicts = _open_conflicts(v)
    ski_conflict = False
    if planner:
        from . import ski_cover
        if ski_cover.is_sheet_lesson(ctx, ev):
            ski_conflict = any(getattr(p, "severity", "") == "conflict" for p in ski_cover.problems(ctx, ev))
    st.markdown(status_html(ctx, ev, status_words(ctx, ev, planner=planner, conflicts=conflicts,
                                                  ski_conflict=ski_conflict)), unsafe_allow_html=True)
    if planner:
        what_to_do(ctx, ev, key, fit=fit, v=v, a=a, conflicts=conflicts)
    else:
        yours(ctx, ev, key, v=v)
    facts(ctx, ev, key)
    history(ctx, ev, key)
    if fit:  # on its own in the pop-up: the buttons last, in a footer that stays on screen (footer)
        if planner:
            source(ctx, ev, key)
        footer(ctx, ev, key)
        return
    actions(ctx, ev, key)
    if planner:
        source(ctx, ev, key)


# ---------------------------------------------------------------------------
# Several bookings
# ---------------------------------------------------------------------------
def row_words(ctx: ui.Context, ev) -> str:
    """One booking in a list, leading with its day: "Thu Dec 24 · 10:30 AM · Archery · Sample Charter Academy ·
    Rowan Drift · ✓ Ready", then "⚠︎ Conflict". Plain words (the caller escapes them for a label)."""
    start = pd.Timestamp(ev["start"])
    day = f"{start:%a %b} {start.day}"
    if ev["all_day"]:
        last = pd.Timestamp(ev["end"]) - pd.Timedelta(days=1)
        time_part = "All day" if last.date() <= start.date() else f"Until {last:%a %b} {last.day}"
    else:
        time_part = rules.fmt_time(start)
    bits = [day, time_part, ui.title_words(ev, ctx)]
    if ev["status"] not in ("confirmed", "", None):
        bits.append(C.STATUSES.get(ev["status"], {"label": str(ev["status"]).title()})["label"])
    crew = [ctx.staff_name(s) for s in (ev["staff"] or []) if s not in ctx.volunteer_ids]
    if crew and ev["event_type"] in C.PROGRAM_EVENT_TYPES:
        bits.append(", ".join(crew[:2]) + (f" +{len(crew) - 2}" if len(crew) > 2 else ""))
    st_ = ctx.status(ev)
    if st_ is not None and st_.applies:
        bits.append(st_.chip.replace(" ", ui.NBSP))  # a mark and its word stay together
    if ev["event_id"] in ctx.conflict_ids:
        bits.append(f"\u26a0\ufe0e{ui.NBSP}Conflict")
    # Whole: no line starts with "·", and a day, a time or a name never splits (ui.keep_together).
    return ui.soft_breaks(ui.keep_together(" · ".join(b for b in bits if b)), mark=ui.ZWSP)  # a/b/c may wrap


DAY_RE = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[\s\u00a0][A-Z][a-z]{2}[\s\u00a0]\d{1,2}[\s\u00a0]· ")


def _open_one(eid: str, page: str, back: dict) -> None:
    """A row picked: that booking's Details in the pop-up's place, with Back to this list (as ui opens Details: one
    pop-up at a time, so the Assign pop-up and Change this booking step aside)."""
    st.session_state.pop(ui.ASSIGN, None)
    st.session_state.pop(ui.EDIT, None)
    st.session_state[DIALOG] = {"ids": [eid], "page": page, "heading": "", "back": back}
    st.session_state[PICKED] = True


def many(ctx: ui.Context, ids, *, heading: str = "", key: str = "", page: str = "") -> None:
    """Several bookings, soonest first, each a row that leads with its day and opens that booking's Details in the
    pop-up's place (with Back to this list at its top). Each booking once: a hidden Salesforce twin is the row that
    shows it."""
    _reran()
    _css()
    page = page or (st.session_state.get(DIALOG) or {}).get("page", "")
    kept = ctx.kept_ids([str(i) for i in ids])
    evs = ctx.snap.events
    evs = ctx.with_sign_ups(evs[evs["event_id"].isin(kept)]).sort_values(["start", "title"])
    if evs.empty:
        st.info("These bookings aren't in the current snapshot any more.")
        return
    st.caption("Pick one to open its details.")
    back = {"ids": list(kept), "heading": heading}
    with st.container(key=f"rb_dt_many_{ui.wkey(key or 'list')}"):
        for ev in evs.head(MANY_LIMIT).to_dict("records"):
            eid = str(ev["event_id"])
            st.button(ui._md(row_words(ctx, ev)), key=ui.wkey("dt-row", key, eid), width="stretch",
                      on_click=_open_one, args=(eid, page, back), help="Open its details")
    if len(evs) > MANY_LIMIT:
        st.caption(f"Showing the first {MANY_LIMIT} of {len(evs)}.")
