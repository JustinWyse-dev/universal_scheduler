"""The rail beside Home's day for the roles that plan (the Dec 22 Home benchmark): "Fix first", "To approve" and, for
Leadership, "Only Leadership decides".

- fix_first: the day's problems (roundup/fixfirst.py), numbered as their bars are, at most five, each with its one
  fix right here: the best fit ("Best fit: Wren G. · Instructor · Level 3 · Already at work", fixes.best_add's one
  order, best-fit's words as they come), an hours bar for their week (team_day.hours_html: "22 of 41 h this week",
  over the limit a navy clock and "Over by 3 h"), why, then Assign and publish (assign.save_buttons, as Details' best
  fit has them: Leadership's yes publishes at once; one that breaks a conflict saves as a draft only). Other options,
  Find someone, Fix it and Find a horse open Fill this booking (fill.open_fill with back='': never "Back to To do").
  A conflict leads with what to do (fixfirst.headline: clash.headline, or rules.headline in program names), then
  "Decide by … · You decide" in navy; Fix it and Ways to fix it (Home's Conflicts pop-up on that hit). A save from
  here settles the item in place: its done line where it was (SETTLED, in an rb_hold_ box) until the next save there,
  and the next open item takes number 1. Then a line for tomorrow, or a clear all-clear, and "All conflicts on
  Conflicts".
- to_approve: the one count the menu shows ("Team availability (N)"), what it counts by kind, then each waiting
  approval this role may decide as Team availability's To approve says it (roundup/approvals.py: what a yes leaves
  uncovered and a suggested answer) with Approve and Decline, "Approve the N that are clear" when two or more are, and
  after a yes that leaves a booking short "Find cover: <title>" (Fill this booking over Home); then Review; each part
  of what else waits is a link to where it's done (Assignments' Drafts, Open needs).
- only_leadership: the hits only Leadership decides (found as To do's "lead-approve" row finds them), one row each
  with its headline and Decide, which opens Home's Conflicts pop-up on it (I'm on it and Fine as booked are there).

Volunteers are counted, never named; nothing asks or keeps a reason for time off or for not making a shift. Every
click is a callback that says what it did in place. Tests: tests/test_home_rail.py, tests/test_home_align.py.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import approvals, avail, catalog, fixes, fixfirst, icons, rules, signoffs, skicover, todo, ui
from .. import store as rstore

SHOWN = 5                     # Fix first's items before "N more"
APPROVE_SHOWN = 3             # waiting approvals To approve lists with what a yes does; Review opens the rest
FIT = "_rb_ff_fit"            # best fits worked out: {(plans key, event id): (fix, new hits, person) or None}
SAID = "_rb_ff_said"          # (Wave 13's name) kept for callers; Fix first now keeps its saves in SETTLED
SETTLED = "_rb_ff_settled"    # {rail key: {"how": "said" or "filled", "eid", "at", "day", "key" or "done"}}: the save
#                               whose done line shows where its item was, until the next save there
OPENED = "_rb_ff_opened"      # {rail key: {"eid", "at", "day"}}: the item whose Fill this booking pop-up is open
ASKED = "_rb_ff_asked"        # {rail key: (ok, words)}: what Ask the volunteer team just did
RAIL_BOX = "rb_hold_home_rail"  # the box the whole rail is drawn in: it keeps its room while a click redraws it
_CSS = """
.rb-ff { display:flex; gap:.45rem; align-items:flex-start; line-height:1.4; margin:.2rem 0 .15rem 0; min-width:0; }
.rb-ff-n { flex:none; display:inline-flex; align-items:center; justify-content:center; min-width:1.35rem; height:1.35rem;
  padding:0 .3rem; border-radius:.7rem; background:var(--rb-heading); color:var(--rb-card); font-weight:700;
  font-size:.8rem; line-height:1; margin-top:.1rem; }
.rb-ff-text { min-width:0; overflow-wrap:break-word; }
.rb-ff > .rb-st { flex:none; margin-top:.05rem; }
.rb-ff > .rb-st-conflict { border-style:dashed; }
.rb-ff-text button.rb-pl { font-weight:700; text-align:left; }
.rb-ff-what { display:block; color:var(--rb-ink); }
.rb-ff-fit { display:block; color:var(--rb-muted); margin-top:.1rem; }
p.rb-ff-more, p.rb-ff-next { margin:.4rem 0 .2rem 0; line-height:1.5; }
.rb-ff-card { display:flex; flex-direction:column; gap:.15rem; margin:.1rem 0 .2rem 0; min-width:0; }
.rb-ff-card .rb-ff-fit { margin-top:0; }
.rb-ff-best { color:var(--rb-ink) !important; font-weight:600; }
.rb-ff-due { display:block; color:var(--rb-heading); font-weight:600; margin-top:.1rem; }
.rb-lead-head { display:block; color:var(--rb-ink); }
p.rb-ff-also { margin:.3rem 0 0 0; line-height:1.5; }
"""


def _words(text: str) -> str:
    from . import home
    return home._words(text)


def _css() -> None:
    from . import team_day
    st.html(f"<style>{_CSS}{team_day.HOURS_CSS}</style>")


def _head(icon: str, text: str) -> None:
    st.markdown(f"<div class='rb-rail-head'>{icons.icon(icon)}{html.escape(text)}</div>", unsafe_allow_html=True)


def _ok(text: str) -> None:
    st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}{_words(text)}</div>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Fix first
# ---------------------------------------------------------------------------
def item_html(it: fixfirst.Item, ctx: ui.Context | None = None) -> str:
    """One item's words: its number in a navy badge, its mark in its look, its booking (a button that opens Details),
    then what's wrong. A conflict leads with what to do about it (fixfirst.headline, a button that opens its
    bookings), then when it has to be decided and by whom. HTML."""
    mark = (f"<span class='rb-st rb-st-{it.look}'><span aria-hidden='true'>{html.escape(it.mark)}</span>"
            f"<span class='rb-sr'>{html.escape(_mark_word(it))}</span></span>")
    if it.kind == fixfirst.CONFLICT:
        lead = (f"<button type='button' class='rb-pl'{ui.open_attr(list(it.event_ids), it.head)}>"
                f"{_words(it.what)}</button>")
        due = _due_html(ctx, it.hit) if ctx is not None and it.hit is not None else ""
        body = f"{lead}<span class='rb-ff-what rb-muted'>{_words(it.head)}</span>{due}"
    else:
        head = (f"<button type='button' class='rb-pl'{ui.open_attr(list(it.event_ids), it.head)}>{_words(it.head)}"
                "</button>")
        body = f"{head}<span class='rb-ff-what'>{_words(it.what)}</span>"
    # The number and the mark side by side, the booking and its words beside them (wrapping under the booking, never
    # under the mark).
    return (f"<div class='rb-ff'><span class='rb-ff-n' aria-label='Number {it.n}'>{it.n}</span>{mark}"
            f"<span class='rb-ff-text'>{body}</span></div>")


def _mark_word(it: fixfirst.Item) -> str:
    """What the mark says to a screen reader, unless the item's own words already say it: "No instructor." read once,
    never "No instructor ... No instructor.", and "Needs people" never before "Needs 1 more staff."."""
    # A check (a lodge turnover over its limit, two holds on one room) is said "Check", never "Needs people".
    word = {"no_instructor": "No instructor", "conflict": "Conflict", "check": "Check"}.get(it.look, "Needs people")
    said = str(it.what or "").casefold()
    if word.casefold() in said or (it.look == "needs" and said.startswith("needs")):
        return ""
    return f" {word}"


def _fit(ctx: ui.Context, ev: dict) -> tuple | None:
    """The best fit for a booking that needs an instructor or staff (fixes.best_add, as Details' best fit: a ski
    sheet lesson from its Who could cover lists), worked out once for each picture of the plans and kept in the
    session: the key is (plans key, refreshed at, the events), and the event id, so a publish (a new plans key) works
    it out again. (fix, new hits, person, replaces, why) or None when nobody qualified is free then."""
    from . import fill
    stamp = (ctx.plans_key or str(ctx.version), str(getattr(ctx.snap, "refreshed_at", "")), id(ctx.snap.events))
    kept = st.session_state.get(FIT)
    if not kept or kept.get("stamp") != stamp:
        kept = {"stamp": stamp}
        st.session_state[FIT] = kept
    eid = str(ev["event_id"])
    if eid in kept:
        return kept[eid]
    need = next((n for n in fill.needs_here(ctx, ev) if n["kind"] in ("instructor", "staff")), None)
    instead = str(need["replaces"]) if need is not None and need["replaces"] else ""
    ski = skicover.inputs(ctx.snap) if ev.get("source") == "ski_schedule" else None
    try:
        found = fixes.best_add(ev, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, ski=ski,
                               mine=ctx.view.programs, instead_of=instead)
    except Exception:  # noqa: BLE001 - a booking Roundup can't judge: Other options still opens the Assign pop-up
        found = None
    kept[eid] = None if found is None else (*found, instead, (need or {}).get("why", ""))
    return kept[eid]


# The status words a best fit's state reads when fixes.rank_people gives none of its own (best-fit's 'state').
STATE_WORDS = {"At work and free": "Already at work", "Working that day, free then (adds hours)":
               "Working that day, free then", "Not working that day (adds hours)": "Not working that day"}
LESSON_TYPES = ("lesson", "program")


def role_words(ctx: ui.Context, person: dict, ev: dict | None = None) -> str:
    """'Instructor · Level 3', 'Instructor', 'Group facilitator', 'Intern · assists' (on a lesson): fixes.rank_people's
    own words (best-fit's 'role_words') as they come, else the staff list's role and the level on file."""
    given = person.get("role_words")
    if given:
        return str(given)
    sid = str(person.get("staff_id") or "")
    role = str(person.get("role") or "")
    if not role and ctx.snap.staff is not None and not ctx.snap.staff.empty:
        found = ctx.snap.staff.loc[ctx.snap.staff["staff_id"].astype(str) == sid, "role"]
        role = str(found.iloc[0]) if not found.empty else ""
    if not role:
        return ""
    if role == "intern" and ev is not None and str(ev.get("event_type") or "") in LESSON_TYPES:
        return "Intern · assists"
    level = str(ctx.levels.get(sid, "") or "") if role == "instructor" else ""
    words = role[:1].upper() + role[1:]
    return f"{words} · {level}" if level else words


def state_words(person: dict) -> str:
    """'Already at work', 'Working that day, free then', 'Not working that day': best-fit's 'state', else the
    status rank_people gives, in those words."""
    given = person.get("state")
    if given:
        return str(given)
    status = str(person.get("status") or "")
    return STATE_WORDS.get(status, status)


def hours_of(ctx: ui.Context, person: dict) -> tuple[float, float | None]:
    """(hours this week, their weekly limit or None): best-fit's 'hours' and 'limit', else rank_people's
    hours_this_week and the staff list's limit (fixes._limits)."""
    hours = person.get("hours", person.get("hours_this_week")) or 0.0
    if "limit" in person:
        limit = person.get("limit")
    else:
        limit = fixes._limits(ctx.snap.staff).get(str(person.get("staff_id") or ""))
    return float(hours or 0.0), (float(limit) if limit else None)


def fit_words(ctx: ui.Context, person: dict, ev: dict | None = None) -> str:
    """The best fit's first line: 'Best fit: Wren G. · Instructor · Level 3 · Already at work' (each part only when
    there is one)."""
    short = ui.name_or_someone(ctx, person["staff_id"])
    return " · ".join(x for x in (f"Best fit: {short}", role_words(ctx, person, ev), state_words(person)) if x)


def why_words(ctx: ui.Context, person: dict, limit: float | None, ev: dict | None = None) -> str:
    """fixes.why_line, less what the card already says (the role and level, the state, the hours: the bar says them,
    in whichever week): 'usually works then'; '' when nothing is left. why_line writes the state in lower case after
    the role, and a state the card shortens ('Working that day, free then (adds hours)') starts with its words."""
    said = {role_words(ctx, person, ev), state_words(person), str(person.get("status") or "")}
    said = {p.strip().lower() for w in said for p in w.split(" · ") if p.strip()}
    parts = [p.strip() for p in str(fixes.why_line(person, limit) or "").split(" · ")]

    def repeats(part: str) -> bool:
        low = part.lower()
        return (low in said or any(low.startswith(s) for s in said if len(s) > 3)
                or "this week" in low or "in the week of" in low)
    return " · ".join(p for p in parts if p and not repeats(p))


def _open_fill(rail: str, at: int, day_iso: str, event_id: str, kind: str = "staff", replaces: str = "",
               why: str = "", hit: str = "", pick: str = "") -> None:
    """Fill this booking from Fix first (a callback): fill.open_fill with back='' (Fix first isn't To do, so the
    pop-up never offers 'Back to To do'). Remembers which item opened it, so what the pop-up saves settles that item in
    place."""
    from . import fill
    from .home import PAGE
    fill.open_fill(event_id, kind, replaces, why, page=PAGE, pick=pick, hit=hit, back="")
    st.session_state.setdefault(OPENED, {})[rail] = {"eid": str(event_id), "at": int(at), "day": day_iso}


def _save(ctx, asg, summary, what, title, key, publish_now, rail="home", at=0, day_iso="") -> None:
    """Assign and publish / Save as a draft (save_buttons' on_save): saved as Details' best fit saves it, and its line
    kept where the item was (the item leaves the list once it's filled), until the next save there."""
    from . import assign
    assign.save_assignment(ctx, asg, summary, what, title, key, publish_now)
    st.session_state.setdefault(SETTLED, {})[rail] = {"how": "said", "key": key, "eid": str(asg["event_id"]),
                                                     "at": int(at), "day": day_iso}
    st.session_state.get(OPENED, {}).pop(rail, None)


def _fit_block(ctx: ui.Context, it: fixfirst.Item, ev: dict, k: str, rail: str, at: int = 0,
               day_iso: str = "") -> None:
    """The best fit with its role, level and state, an hours bar for their week and why, then its buttons; or Nobody
    on file and Find someone. Other options and Find someone open Fill this booking."""
    from . import assign, team_day
    found = _fit(ctx, ev)
    if found is None:
        st.markdown(f"<span class='rb-ff-fit'>{_words('Nobody on file is free for all of it.')}</span>",
                    unsafe_allow_html=True)
        st.button("Find someone", key=f"{k}-find", icon=":material/person_search:", on_click=_open_fill,
                  args=(rail, at, day_iso, it.event_id, "staff", "", ""))
        ui.name_button(f"{k}-find", f"Find someone: {it.head}")
        return
    f, new, person, instead, why = found
    name = ctx.staff_name(person["staff_id"])
    hours, limit = hours_of(ctx, person)
    reason = why_words(ctx, person, limit, ev)
    st.markdown(f"<div class='rb-ff-card'><span class='rb-ff-fit rb-ff-best'>{_words(fit_words(ctx, person, ev))}</span>"
                f"<span class='rb-ff-hours'>{team_day.hours_html(hours, limit, fixes._week_words(person))}</span>"
                + (f"<span class='rb-ff-fit'>{_words(reason[:1].upper() + reason[1:])}</span>" if reason else "")
                + "</div>", unsafe_allow_html=True)
    if new is not None and not new.empty:
        st.markdown(assign.problems_html(new, ""), unsafe_allow_html=True)
    asg = {"event_id": it.event_id, "kind": "staff", "value": person["staff_id"], "replaces": instead}
    what = name + (f" instead of {ui.name_or_someone(ctx, instead, short=False)}" if instead else "")
    title = ui.title_words(ev, ctx) or str(ev["title"])  # in words, as Your changes reads it back
    summary = f"{what} on {title} ({assign.when(ev)})"
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_ff_acts_{k}"):
        assign.save_buttons(ctx, asg, summary, what, title, f"{k}-fit", int(f.breaks_conflict),
                            on_save=lambda *a: _save(*a, rail=rail, at=at, day_iso=day_iso))
        st.button("Other options", key=f"{k}-other", type="tertiary", icon=":material/more_horiz:",
                  on_click=_open_fill, args=(rail, at, day_iso, it.event_id, "staff", instead, why))
        ui.name_button(f"{k}-other", f"Other options: {it.head}")


def _ask(ctx: ui.Context, eid: str, spots: int, words: str, rail: str) -> None:
    """Ask the volunteer team to offer a spot (offer._ask_team), said here."""
    from . import answer, offer
    offer._ask_team(ctx.store, ctx.view.role, eid, "volunteers", spots, words)
    done = st.session_state.pop(answer.DONE, None)
    if done:
        st.session_state.setdefault(ASKED, {})[rail] = (done[0], done[1])


def _volunteers(ctx: ui.Context, it: fixfirst.Item, ev: dict, k: str, rail: str) -> None:
    """Volunteer spots: the ask's words once the volunteer team was asked; else Ask the volunteer team (a program
    manager or Leadership, whose volunteer offers the team signs off). Never a volunteer's name."""
    if ctx.store is None:
        return
    role = ctx.view.role
    found = signoffs.rows(ctx.plans)
    found = found[(found["event_id"].astype(str) == it.event_id) & (found["kind"] == signoffs.KIND)] \
        if not found.empty else found
    today = ui.today(ctx)
    last = found.iloc[-1].to_dict() if not found.empty else None
    if last is not None and str(last.get("state")) in (*signoffs.OPEN, signoffs.OFFERED):
        st.markdown(f"<span class='rb-ff-fit'>{icons.icon('waiting')}"
                    f"{_words(signoffs.words({**last, 'state': signoffs.state(last, today)}))}</span>",
                    unsafe_allow_html=True)
        return
    if not rstore.needs_sign_off(role, "volunteers"):
        return
    start = pd.Timestamp(ev["start"])
    words = f"{ev['title']}, {start:%a %b} {start.day}, {rules.fmt_range(ev['start'], ev['end'])}"
    st.button("Ask the volunteer team", key=f"{k}-ask", icon=":material/campaign:", on_click=_ask,
              args=(ctx, it.event_id, it.count, words, rail))
    ui.name_button(f"{k}-ask", f"Ask the volunteer team to offer {words}")


def due_words(ctx: ui.Context, hit: dict, today: date | None = None, now=None) -> str:
    """When a conflict has to be decided, as Conflicts says it: 'Decide by Wed Dec 16, 12:15 PM', or 'Decide now
    (due Wed Dec 16, 9:00 AM)' once that has passed."""
    from . import conflicts
    today = today or ui.today(ctx)
    now = now or todo.now_for(ctx.snap.mode, ctx.default_day)
    try:
        _, text, overdue = conflicts._due(hit, ctx, today, now)
    except Exception:  # noqa: BLE001 - a hit the page can't date: no line rather than a broken rail
        return ""
    return f"Decide now (due {text})" if overdue else f"Decide by {text}"


def _due_html(ctx: ui.Context, hit: dict) -> str:
    """'Decide by Wed 12:15 PM · You decide' in navy (never orange): Fix first and Only Leadership decides list only
    the hits that are this role's to decide."""
    when = due_words(ctx, hit)
    # "You decide" stays on one line: a line never ends "· You" with "decide" alone under it.
    return (f"<span class='rb-ff-due'>{_words(' · '.join(x for x in (when, f'You{ui.NBSP}decide') if x))}</span>"
            if when else "")


def _actions(ctx: ui.Context, it: fixfirst.Item, day: date, program: str, k: str, rail: str, at: int = 0) -> None:
    from .home import _open_conflicts
    ev = ctx.by_id.get(it.event_id)
    if ev is None:
        return
    assigns = ctx.can("assignments")
    iso = day.isoformat()
    if it.kind in (fixfirst.COVER, fixfirst.INSTRUCTOR, fixfirst.STAFF):
        if assigns:
            _fit_block(ctx, it, ev, k, rail, at, iso)
    elif it.kind == fixfirst.CONFLICT and it.hit is not None:
        h = it.hit
        kind = fixes.fix_kind(str(h.get("rule_id") or ""))
        repl = fixes.replaces_of(h, ev, kind, ctx.snap.staff, ctx.snap.resources) if kind else ""
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_ff_cacts_{k}"):
            if assigns and kind and repl and ev.get("event_type") not in ("time off", rules.CLOSURE):
                st.button("Fix it", key=f"{k}-fix", icon=":material/build:", on_click=_open_fill,
                          args=(rail, at, iso, it.event_id, kind, repl, fixes.why_of(h, kind, repl, ctx.snap.staff),
                                str(h.get("key") or "")))
                ui.name_button(f"{k}-fix", f"Fix it: {it.head}")
            st.button("Ways to fix it", key=f"{k}-ways", icon=":material/build:", type="tertiary",
                      on_click=_open_conflicts, args=(iso, [str(h.get("key") or "")], program))
            ui.name_button(f"{k}-ways", f"Ways to fix it: {it.head}")
    elif it.kind == fixfirst.VOLUNTEERS:
        _volunteers(ctx, it, ev, k, rail)
    elif it.kind == fixfirst.HORSE and assigns:
        st.button("Find a horse", key=f"{k}-horse", icon=":material/pets:", on_click=_open_fill,
                  args=(rail, at, iso, it.event_id, "horse"))
        ui.name_button(f"{k}-horse", f"Find a horse: {it.head}")


def tomorrow_words(row: dict | None) -> str:
    """'✕ 1 needs an instructor · ⚠︎ 6 conflicts · ? 2 staffing unknown' for the next day's program line (its problems,
    in the order a card says them); '' when it has none."""
    if not row:
        return ""
    from .chips import MARKS, PROBLEMS, label
    out = []
    for k in PROBLEMS:
        n = int(row.get(k) or 0)
        if n:  # how many conflicts there are (a chip counts the bookings with one)
            out.append(f"{MARKS[k]}{ui.NBSP}{n} {'conflict' if n == 1 else 'conflicts'}" if k == "conflicts"
                       else label(k, n))
    return " · ".join(out)


def _tomorrow(day: date, today: date, row: dict | None, k: str) -> bool:
    """The next day's problems in one line, with a way to open it. False when it has none."""
    words = tomorrow_words(row)
    if not words:
        return False
    nxt = day + timedelta(days=1)
    name = "Tomorrow" if nxt == today + timedelta(days=1) else f"{nxt:%a %b} {nxt.day}"
    parts = words.split(" · ")
    body = " ".join(f"<span class='rb-pl-item'>{_words(p)}{f'{ui.NBSP}·' if i < len(parts) - 1 else ''}</span>"
                    for i, p in enumerate(parts))
    st.markdown(f"<p class='rb-ff-next'><span class='rb-pl-head'>{html.escape(name)}:</span> {body}</p>",
                unsafe_allow_html=True)
    st.button(f"Open {'tomorrow' if name == 'Tomorrow' else f'{nxt:%A}'}", key=f"{k}-tomorrow", type="tertiary",
              icon=":material/arrow_forward:", on_click=ui.set_day, args=(nxt,))
    return True


def nothing_words(day: date, today: date, tomorrow_clear: bool) -> str:
    """'✓ Nothing to fix today.', 'Nothing to fix on Wed Dec 23.', 'Nothing to fix today or tomorrow.'"""
    if day == today:
        return "Nothing to fix today or tomorrow." if tomorrow_clear else "Nothing to fix today."
    return f"Nothing to fix on {day:%a %b} {day.day}."


def _settled(ctx: ui.Context, key: str, day: date) -> dict | None:
    """The save whose done line shows where its item was: one made with the card's buttons (SETTLED), or one the Fill
    this booking pop-up opened from an item made (OPENED, then fill.filled: copied while the pop-up is open, so the
    line stays once it closes). None on another day, or once what it saved was taken back."""
    from . import assign, fill
    iso = day.isoformat()
    opened = (st.session_state.get(OPENED) or {}).get(key)
    if opened:
        done = fill.filled(opened["eid"])
        if done:
            st.session_state.setdefault(SETTLED, {})[key] = {"how": "filled", "done": dict(done), **opened}
        elif not st.session_state.get(ui.ASSIGN):
            st.session_state.get(OPENED, {}).pop(key, None)  # closed with nothing saved
    found = (st.session_state.get(SETTLED) or {}).get(key)
    if not found or found.get("day") != iso:
        return None
    if found["how"] == "filled":
        done = found["done"]
        if done.get("row_id") and not assign.still_saved(ctx.store, done["row_id"], done.get("saved")):
            st.session_state.get(SETTLED, {}).pop(key, None)  # taken back since: the item is back in the list
            return None
    return found


def _done_line(ctx: ui.Context, found: dict, key: str) -> None:
    """A settled item's done line, in a box of its own (rb_hold_): what the card's save said (assign.show_said: the
    line, where it shows, Undo), or what the pop-up's save did (fill.done_block: the same words as in the pop-up)."""
    from . import assign, fill
    from .home import PAGE
    with st.container(key=f"rb_hold_ff_done_{key}"):
        if found["how"] == "said":
            assign.show_said(ctx, found["key"])
            return
        ev = ctx.by_id.get(found["eid"])
        if ev is None:
            return
        fill.done_block(ctx, ev, found["done"], PAGE, f"ff-{key}", links=True)


def fix_first(ctx: ui.Context, day: date, items: list[fixfirst.Item], *, key: str = "home",
              tomorrow: dict | None = None, program: str = "") -> None:
    """The rail's Fix first, in one box of its own (home_ff_<key>): 'Fix first (N)', up to five items each with its
    fix, the done line of the last save here in the place its item had (the next open item takes the first number),
    'N more' with the pages that list them, then the next day's line and 'All conflicts on Conflicts'."""
    _css()
    today = ui.today(ctx)
    with st.container(key=f"home_ff_{key}"):
        _head("warning", f"Fix first ({len(items)})" if items else "Fix first")
        asked = (st.session_state.get(ASKED) or {}).pop(key, None)
        if asked:
            from . import answer
            st.markdown(answer.done_html(*asked), unsafe_allow_html=True)
        settled = _settled(ctx, key, day)
        shown = items[:SHOWN]
        at = min(int(settled["at"]), len(shown)) if settled else -1
        if not items:
            if settled:
                _done_line(ctx, settled, key)
            clear = not tomorrow_words(tomorrow)
            _ok(nothing_words(day, today, clear))
            if not clear:
                _tomorrow(day, today, tomorrow, ui.wkey("home-ff", key))
            _all_conflicts(key)
            return
        for i, it in enumerate(shown):
            if i == at:
                _done_line(ctx, settled, key)
            k = ui.wkey("home-ff", f"{it.n}-{it.what}", it.event_id)
            with st.container(key=f"rb_ff_item_{k}"):
                st.markdown(item_html(it, ctx), unsafe_allow_html=True)
                _actions(ctx, it, day, program, k, key, i)
        if at == len(shown):
            _done_line(ctx, settled, key)
        rest = len(items) - SHOWN
        if rest > 0:
            st.markdown(f"<p class='rb-ff-more'>{_words(f'{rest} more:')}</p>", unsafe_allow_html=True)
            with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_ff_more_{key}"):
                if ui.PAGES.get("needs") is not None:
                    st.page_link(ui.PAGES["needs"], label="Open needs", icon=":material/person_search:",
                                 query_params={"day": day.isoformat()})
        _tomorrow(day, today, tomorrow, ui.wkey("home-ff", key))
        _all_conflicts(key)


def _all_conflicts(key: str) -> None:
    """Under Fix first, one quiet way to every conflict."""
    if ui.PAGES.get("conflicts") is not None:
        st.page_link(ui.PAGES["conflicts"], label="All conflicts on Conflicts", icon=":material/arrow_forward:")


# ---------------------------------------------------------------------------
# To approve
# ---------------------------------------------------------------------------
# What waits, by kind, as one line reads it: (kind, one, many).
WAIT_WORDS = (("time_off", "time-off request", "time-off requests"),
              ("answers", "availability answer", "availability answers"),
              ("hours", "change to hours", "changes to hours"),
              ("drafts", "draft to publish", "drafts to publish"),
              ("cover", "shift someone can't make", "shifts someone can't make"))


def waiting_words(found: dict) -> str:
    """'1 time-off request · 1 availability answer · 1 change to hours · 1 draft to publish · 1 shift someone can't
    make' (only the kinds there are)."""
    return " · ".join(f"{len(found[k])} {one if len(found[k]) == 1 else many}"
                      for k, one, many in WAIT_WORDS if found.get(k))


def approve_count(ctx: ui.Context) -> int:
    """The number the menu shows beside Team availability (app.py: avail.to_approve(avail.waiting_for(ctx)), for a
    role that approves)."""
    return avail.to_approve(avail.waiting_for(ctx)) if ctx.can("approve") else 0


def _go_drafts() -> None:
    """Review when only drafts wait: Assignments on its Drafts tab, "View as" kept across the switch (as
    home._go_team keeps it)."""
    from . import home
    page = ui.PAGES.get("assign")
    if page is None:
        return
    for k in home._VIEW_KEYS:
        if k in st.session_state:
            st.session_state[k] = st.session_state[k]
    st.switch_page(page, query_params={"tab": "drafts"})


# Where each kind that waits but isn't an approval is done: (page, query, words' kind).
ALSO_LINKS = {"drafts": ("assign", {"tab": "drafts"}), "cover": ("needs", None)}


def _also(found: dict, key: str, lead: bool) -> None:
    """'Also waiting: 1 draft to publish · 1 shift someone can't make', each part a link to where it is done
    (Assignments' Drafts, Open needs), never plain or italic text."""
    parts = [(k, f"{len(found[k])} {one if len(found[k]) == 1 else many}")
             for k, one, many in WAIT_WORDS if found.get(k) and k in ALSO_LINKS]
    if not parts:
        return
    if lead:
        st.markdown(f"<p class='rb-ff-also'>{_words('Also waiting:')}</p>", unsafe_allow_html=True)
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"home_appr_also_{key}"):
        for k, words in parts:
            page, query = ALSO_LINKS[k]
            if ui.PAGES.get(page) is not None:
                st.page_link(ui.PAGES[page], label=words, icon=":material/arrow_forward:", query_params=query)


def to_approve(ctx: ui.Context, *, key: str = "home") -> None:
    """'To approve (N)': N is the menu's number; a line of what N counts ("1 time-off request · 1 availability
    answer") with Review (Team availability's To approve), then "Also waiting:" and a link for each other kind (a draft
    to publish opens Assignments' Drafts, a shift someone can't make Open needs). A clear zero when nothing does."""
    from . import home
    now = todo.now_for(ctx.snap.mode, ctx.default_day)
    found = avail.waiting_for(ctx, now) if (ctx.can("approve") or ctx.can("publish")) else {}
    if not ctx.can("approve"):
        found = {k: v for k, v in found.items() if k not in avail.APPROVALS}
    if not ctx.can("publish"):
        found.pop("drafts", None)
    n = approve_count(ctx)
    with st.container(key=f"home_appr_{key}"):
        _head("approve", f"To approve ({n})" if n else "To approve")
        if ctx.can("approve"):
            # What the last Approve or Decline here did (Find cover, their week, Undo), drawn every run in one keyed
            # box, so it shows when that yes was the last thing waiting too.
            from . import team_availability as ta
            with st.container(key=f"home_ap_said_{key}"):
                ta._show_said(ctx, f"home-ap-{key}", page="home")
        words = waiting_words(found)
        if not words:
            _ok("Nothing waiting for your yes.")
            return
        asks = waiting_words({k: v for k, v in found.items() if k in avail.APPROVALS})
        if asks:
            # Each count stays with its words: a line never ends "· 1" with "change to hours" under it.
            st.markdown(f"<p class='rb-ff-next'>{ui.soft_breaks(html.escape(ui.keep_counts(asks)))}</p>",
                        unsafe_allow_html=True)
            if ctx.can("approve"):
                _approval_rows(ctx, found, key)
            k = "home_appr_review" if key == "home" else f"home_appr_review_{key}"
            st.button("Review", key=k, type="secondary", icon=":material/arrow_forward:", on_click=home._go_team,
                      args=(bool(n),))
            ui.name_button(k, f"Review: {asks}")
        _also(found, key, lead=bool(asks))


def _approval_rows(ctx: ui.Context, found: dict, key: str) -> None:
    """Each waiting approval this role may decide, at most APPROVE_SHOWN, in Team availability's words (its
    item_html: who and what, their week in one line, what a yes leaves uncovered, the suggested answer), with Approve,
    Decline and Decide later under it (one left for later goes last, still waiting, and keeps Approve and Decline);
    "Approve the N that are clear" first when two or more are clear. What a click did is one line at the top (Team
    availability's done line: after a yes that leaves a booking short, "Find cover: <title>" opens Fill this booking
    over Home; their week; Undo on time off). The same store calls as Team availability's, so My programs holds."""
    from . import team_availability as ta
    spot = f"home-ap-{key}"
    mine = avail.team(ctx.snap.staff, ctx.view.programs)  # whom this role approves (None: anyone)
    listed = [it for _, _, its in approvals.grouped(found) for it in its if avail.may_approve(it.staff_id, mine)]
    # Decide later (Team availability's, one session list): the row goes to the end, still waiting, and out of
    # "Approve the N that are clear".
    later = st.session_state.get(ta.LATER) or set()
    listed = [it for it in listed if it.id not in later] + [it for it in listed if it.id in later]
    today = ui.today(ctx)
    res = getattr(ctx.snap, "resources", None)
    effects = {it.id: approvals.effect_of(it, ctx.snap.events, ctx.plans, ctx.snap.staff, today=today, resources=res)
               for it in listed}
    clear = approvals.clear_ones([it for it in listed if it.id not in later], ctx.snap.events, ctx.plans,
                                 ctx.snap.staff, effects=effects)
    st.html(f"<style>{ta.CSS}</style>")
    # One keyed box drawn every run: the rows under it never move when the bulk button comes or goes.
    with st.container(key=f"home_ap_box_{key}"):
        if len(clear) >= 2:
            picks = [it for it in listed if it.id in clear]
            label = f"Approve the {len(picks)} that are clear"
            ui.action_button("approve", label, f"home_ap_clear_{key}",
                             f"{label}: " + "; ".join(ta._spoken(ctx, it) for it in picks),
                             on_click=ta._approve_clear, args=(ctx, [ta._pick(ctx, it) for it in picks], spot))
        for it in listed[:APPROVE_SHOWN]:
            row_id = int(it.row["id"])
            # Team availability's words, the person's week in one line with them (ta.week_words: "32 of 41 hours
            # this week · days off Sat, Sun"), so the two lists read alike.
            st.markdown(ta.item_html(ctx, it, effects[it.id], week=ta.week_words(ctx, it, today)),
                        unsafe_allow_html=True)
            spoken = ta._spoken(ctx, it)
            pick = ta._pick(ctx, it, effects[it.id])
            with st.container(horizontal=True, gap="small", vertical_alignment="center",
                              key=ui.wkey("home_ap_acts", key, it.table, row_id)):
                ui.action_button("approve", "Approve", ui.wkey("home_ap_ok", key, it.table, row_id),
                                 f"Approve: {spoken}", on_click=ta._decide, args=(ctx, pick, True, spot))
                ui.action_button("decline", "Decline", ui.wkey("home_ap_no", key, it.table, row_id),
                                 f"Decline: {spoken}", on_click=ta._decide, args=(ctx, pick, False, spot))
                if it.id not in later:
                    ui.action_button("later", "Decide later", ui.wkey("home_ap_later", key, it.table, row_id),
                                     f"Decide later: {spoken}", on_click=ta._later, args=(it.id, pick["said"], spot))
        if len(listed) > APPROVE_SHOWN:
            more = len(listed) - APPROVE_SHOWN
            st.markdown(f"<p class='rb-ff-more rb-muted'>{_words(f'{more} more waiting on Team availability.')}</p>",
                        unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Only Leadership decides
# ---------------------------------------------------------------------------
LEAD_KEY = "lead-approve"
LEAD_SHOWN = 5


def lead_items(ctx: ui.Context, found: list | None = None) -> list:
    """To do's exceptions only Leadership approves (todo._leadership's 'lead-approve' row), for Leadership only."""
    if ctx.view.role != "Leadership":
        return []
    found = todo.items(ctx, dismissed=ui.dismissed()) if found is None else found
    return [t for t in found if t.key == LEAD_KEY]


def lead_hits(ctx: ui.Context) -> list[dict]:
    """The hits behind To do's 'lead-approve' row, found as todo._leadership finds them (this week's open conflicts
    that are Leadership's to decide, todo._yours, whose rule only Leadership approves), soonest first. Leadership
    only."""
    if ctx.view.role != "Leadership" or ctx.violations is None or ctx.violations.empty:
        return []
    now = todo.now_for(ctx.snap.mode, ctx.default_day)
    v = todo._yours(ctx, todo._this_week(todo._open_conflicts(ctx.violations, ui.dismissed()), now.date()))
    if v.empty:
        return []
    mine = v["rule_id"].map(lambda r: getattr(catalog.rule(r), "exception_approver", "") == "Leadership")
    # A weekly hit whose week nothing can change any more (Sunday evening, nothing left that week) isn't asked.
    v = todo.weeks_still_open(v[mine.astype(bool)], ctx.snap.events, ctx.snap.staff, now)
    rows = v.to_dict("records") if not v.empty else []
    return sorted(rows, key=lambda h: (str(h.get("date") or ""), str(h.get("key") or "")))


def _lead_row(ctx: ui.Context, h: dict, key: str) -> None:
    """One hit only Leadership decides: what to do about it, when, and Decide, which opens Home's Conflicts pop-up on
    it (I'm on it and Fine as booked are inside it; nothing here decides)."""
    from .home import _open_conflicts
    by_id = {**ctx.by_id}
    ids = list(ctx.kept_ids(h.get("event_ids") or ()))
    from .. import clash
    head = fixfirst._stop(fixfirst.headline({**h, "event_ids": tuple(ids)}, by_id,
                                            names=clash.staff_names(ctx.snap.staff), resources=ctx.snap.resources))
    try:
        day = pd.Timestamp(h.get("date")).date()
    except (TypeError, ValueError):
        day = ui.today(ctx)
    lead = (f"<button type='button' class='rb-pl'{ui.open_attr(ids, head)}>{_words(head)}</button>" if ids else
            f"<span class='rb-lead-head'>{_words(head)}</span>")
    mark = (f"<span class='rb-st rb-st-conflict'><span aria-hidden='true'>{fixfirst.CONFLICT_MARK}</span>"
            "<span class='rb-sr'> Conflict</span></span>")
    st.markdown(f"<div class='rb-ff'>{mark}<span class='rb-ff-text'>{lead}{_due_html(ctx, h)}</span></div>",
                unsafe_allow_html=True)
    k = ui.wkey("home-lead", key, str(h.get("key") or ""))
    st.button("Decide", key=k, type="secondary", icon=":material/open_in_new:", on_click=_open_conflicts,
              args=(day.isoformat(), [str(h.get("key") or "")], ""))
    ui.name_button(k, f"Decide: {head}")


def only_leadership(ctx: ui.Context, *, key: str = "home", found: list | None = None) -> None:
    """'Only Leadership decides (N)': one row per hit, its headline and Decide (Home's Conflicts pop-up on it), or a
    clear zero. Nothing for any other role. `found` (To do's items) is kept for callers; the hits are read as
    todo._leadership reads them."""
    if ctx.view.role != "Leadership":
        return
    _css()  # its rows' looks (Whole center's rail has no Fix first to bring them)
    hits = lead_hits(ctx)
    with st.container(key=f"home_lead_{key}"):
        _head("approve", f"Only Leadership decides ({len(hits)})" if hits else "Only Leadership decides")
        if not hits:
            _ok("Nothing only Leadership decides this week.")
            return
        for h in hits[:LEAD_SHOWN]:
            with st.container(key=f"rb_lead_{ui.wkey(key, str(h.get('key') or ''))}"):
                _lead_row(ctx, h, key)
        if len(hits) > LEAD_SHOWN and ui.PAGES.get("conflicts") is not None:
            st.page_link(ui.PAGES["conflicts"], label=f"All {len(hits)} on Conflicts", icon=":material/arrow_forward:")
