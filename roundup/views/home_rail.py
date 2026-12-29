"""Needs you today: the right column of a planner's Home (Wave 23; it was Fix first, To approve and Only Leadership
decides).

- needs_today: the day's problems that are this role's to fix (roundup/fixfirst.py), numbered as their pins on the
  day's picture are, then for Leadership the decisions only it makes that are due that day or overdue (lead_due over
  lead_hits); at most SHOWN (3) rows, each with its one fix right here: the best fit ("Best fit: Wren G. · Instructor ·
  Level 3 · Already at work", fixes.best_add's one order), an hours bar for their week (team_day.hours_html), why and
  a line for each check it would break ("ⓘ Outside their weekly hours", check_words: never the rule's message), then
  Assign and publish and Save as a draft (assign.save_buttons: Leadership's yes publishes at once; one that breaks a
  conflict saves as a draft only) and Other options (Fill this booking, fill.open_fill with back='': never "Back to To
  do"). A conflict leads with what to do (fixfirst.headline), then "Conflict · due by 1:00 PM today" in navy (due_words), with
  one Decide (Home's Conflicts pop-up on that hit, whose pane holds its ways to fix it); a Leadership decision has the
  same Decide. A save here settles the item in place: its done line where it was (SETTLED, in an rb_hold_ box) until
  the next save there.
  Then "N more on Open needs" (or on Conflicts), and last, never counted, "Waiting for your yes: 1 time off · 3
  drafts" with one Review (Team availability's To approve; Assignments' Drafts when only drafts wait). The heading's
  number counts the needs only: "Needs you today (3)". With nothing: "✓ Nothing needs you today."
- needs_compact: the same in two lines across the full width, for the ski manager's Home above the board: the first
  need with its best fit and one Assign (Fill this booking with that person picked), then "2 more · Show" and the
  Waiting row.

Volunteers are counted, never named; nothing asks or keeps a reason for time off or for not making a shift. Every
click is a callback that says what it did in place. Tests: tests/test_home_rail.py, tests/test_home_w23.py.
"""
from __future__ import annotations

import dataclasses
import html
from datetime import date

import pandas as pd
import streamlit as st

from .. import avail, catalog, fixes, fixfirst, icons, rules, signoffs, skicover, todo, ui
from .. import store as rstore

SHOWN = 3                     # Needs you today's rows before "N more" (the Waiting row is never one of them)
FIT = "_rb_ff_fit"            # best fits worked out: {(plans key, event id): (fix, new hits, person) or None}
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
p.rb-ff-wait { margin:0 !important; line-height:1.5; }
.rb-ff-wait-head { font-weight:700; color:var(--rb-heading); }
.rb-ff-inline { margin:0 !important; }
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
    if it.kind == fixfirst.CONFLICT and it.hit is not None:
        return ""  # its due line says "Conflict" (_due_html)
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
    reason, under = check_words(new, why_words(ctx, person, limit, ev))
    st.markdown(f"<div class='rb-ff-card'><span class='rb-ff-fit rb-ff-best'>{_words(fit_words(ctx, person, ev))}</span>"
                f"<span class='rb-ff-hours'>{team_day.hours_html(hours, limit, fixes._week_words(person))}</span>"
                + "".join(f"<span class='rb-ff-fit'>{_words(line)}</span>" for line in [reason, *under] if line)
                + "</div>", unsafe_allow_html=True)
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


def check_words(new: pd.DataFrame | None, reason: str) -> tuple[str, list[str]]:
    """(the best fit's why, capitalized; a line for each thing adding them would break): one short line each, its mark
    and its rule's name ("ⓘ Outside their weekly hours", "⚠︎ Person double-booked"), never the rule's message and
    advice (Fill this booking keeps those). A check the why already says marks the why with ⓘ, never said twice."""
    reason = reason[:1].upper() + reason[1:] if reason else ""
    under: list[str] = []
    for v in ([] if new is None or new.empty else new.to_dict("records")):
        name = str(v.get("rule") or "").replace("the person's", "their").strip().rstrip(".")
        if not name:
            continue
        mark = "\u26a0\ufe0e" if v.get("severity") == "conflict" else "\u24d8"
        if mark == "\u24d8" and reason and name.casefold() in reason.casefold():
            if not reason.startswith(mark):
                reason = f"{mark} {reason}"
            continue
        line = f"{mark} {name[:1].upper() + name[1:]}"
        if line not in under:
            under.append(line)
    return reason, under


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
    """When a conflict has to be decided, as Conflicts dates it: 'due by Wed Dec 16, 12:15 PM', or 'overdue (due Wed
    Dec 16, 9:00 AM)' once that has passed; today's said as today ('due by 1:00 PM today', 'due today', 'overdue (due
    9:00 AM today)'), never the date the title already says. The row's Decide button is its one "Decide"."""
    from . import conflicts
    today = today or ui.today(ctx)
    now = now or todo.now_for(ctx.snap.mode, ctx.default_day)
    try:
        d, text, overdue = conflicts._due(hit, ctx, today, now)
    except Exception:  # noqa: BLE001 - a hit the page can't date: no line rather than a broken rail
        return ""
    if pd.Timestamp(d).date() == today:
        timed = ", " in text
        if not timed:
            return "due today"
        text = f"{rules.fmt_time(pd.Timestamp(d))} today"
    return f"overdue (due {text})" if overdue else f"due by {text}"


CONFLICT_WORD = "Conflict"


def _due_html(ctx: ui.Context, hit: dict) -> str:
    """'Conflict · due by 12:15 PM today' in navy (never orange): the conflict's mark said in a word beside it (its
    badge is the mark alone; Status colors: always an icon plus a word), then when. The heading, Needs you today,
    already says it is this role's to decide, and its Decide button is the one "Decide": never "You decide"."""
    when = due_words(ctx, hit)
    return f"<span class='rb-ff-due'>{_words(' · '.join(x for x in (CONFLICT_WORD, when) if x))}</span>"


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
        # One button, Decide, as a decision only Leadership makes has: Home's Conflicts pop-up on this hit, whose pane
        # holds its ways to fix it (each saved in place) and Fill it another way.
        st.button("Decide", key=f"{k}-decide", type="secondary", icon=":material/open_in_new:",
                  on_click=_open_conflicts, args=(iso, [str(it.hit.get("key") or "")], program))
        ui.name_button(f"{k}-decide", f"Decide: {it.what}")
    elif it.kind == fixfirst.VOLUNTEERS:
        _volunteers(ctx, it, ev, k, rail)
    elif it.kind == fixfirst.HORSE and assigns:
        st.button("Find a horse", key=f"{k}-horse", icon=":material/pets:", on_click=_open_fill,
                  args=(rail, at, iso, it.event_id, "horse"))
        ui.name_button(f"{k}-horse", f"Find a horse: {it.head}")


def nothing_words(day: date, today: date) -> str:
    """'Nothing needs you today.', 'Nothing needs you on Wed Dec 23.'"""
    return "Nothing needs you today." if day == today else f"Nothing needs you on {day:%a %b} {day.day}."


def heading(n: int, day: date, today: date) -> str:
    """'Needs you today (3)', 'Needs you on Wed Dec 23 (1)'; with nothing, without the number."""
    head = "Needs you today" if day == today else f"Needs you on {day:%a %b} {day.day}"
    return f"{head} ({n})" if n else head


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


def lead_due(ctx: ui.Context, day: date, hits: list[dict] | None = None, items: list | None = None) -> list[dict]:
    """The decisions only Leadership makes (lead_hits) that are due on the day shown or overdue (conflicts._due), the
    ones Needs you today already lists as a conflict (`items`) left out. Leadership only."""
    from . import conflicts
    hits = lead_hits(ctx) if hits is None else hits
    if not hits:
        return []
    seen = {str((it.hit or {}).get("key") or "") for it in (items or ()) if it.hit is not None}
    today = ui.today(ctx)
    now = todo.now_for(ctx.snap.mode, ctx.default_day)
    out = []
    for h in hits:
        if str(h.get("key") or "") in seen:
            continue
        try:
            when, _, overdue = conflicts._due(h, ctx, today, now)
        except Exception:  # noqa: BLE001 - a hit the page can't date: it waits on Conflicts
            continue
        if overdue or pd.Timestamp(when).date() <= day:
            out.append(h)
    return out


# What waits for this role's yes, short, as the Waiting row says it: (kind, one, many). A shift someone can't make is a
# need (Needs you today lists it), never a yes.
WAIT_SHORT = (("time_off", "time off", "time off"), ("answers", "availability", "availability"),
              ("hours", "change to hours", "changes to hours"), ("drafts", "draft", "drafts"))
WAITING_HEAD = "Waiting for your yes:"


def waiting_found(ctx: ui.Context) -> dict:
    """What waits for this role's yes (avail.waiting_for, the one count Team availability and Assignments show),
    only the kinds it may say yes to: approvals for a role that approves, drafts for one that publishes."""
    if not (ctx.can("approve") or ctx.can("publish")):
        return {}
    found = dict(avail.waiting_for(ctx, todo.now_for(ctx.snap.mode, ctx.default_day)))
    if not ctx.can("approve"):
        found = {k: v for k, v in found.items() if k not in avail.APPROVALS}
    if not ctx.can("publish"):
        found.pop("drafts", None)
    kinds = {k for k, _, _ in WAIT_SHORT}
    return {k: v for k, v in found.items() if k in kinds and v}


def waiting_short(found: dict) -> str:
    """'1 time off · 1 availability · 3 drafts' (only the kinds there are); '' with nothing."""
    return " · ".join(f"{len(found[k])} {one if len(found[k]) == 1 else many}"
                      for k, one, many in WAIT_SHORT if found.get(k))


def _review(only_drafts: bool) -> None:
    """Review: Assignments' Drafts when only drafts wait, else Team availability's To approve (a callback)."""
    from . import home
    if only_drafts:
        _go_drafts()
    else:
        home._go_team(True)


def _waiting_row(ctx: ui.Context, key: str, right: bool = False) -> bool:
    """The last row of Needs you today, never counted in its number: 'Waiting for your yes: 1 time off · 3 drafts' and
    one Review button (`right`: in a cell of its own at the line's right end, above a board). False (nothing drawn)
    when nothing waits."""
    found = waiting_found(ctx)
    words = waiting_short(found)
    if not words:
        return False
    only_drafts = set(found) == {"drafts"}
    k = "home_appr_review" if key == "home" else f"home_appr_review_{key}"
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"home_wait_{key}",
                      horizontal_alignment="right" if right else "left"):
        st.markdown(f"<p class='rb-ff-wait'>{icons.icon('waiting')}<span class='rb-ff-wait-head'>"
                    f"{html.escape(WAITING_HEAD)}</span> {ui.soft_breaks(html.escape(ui.keep_counts(words)))}</p>",
                    unsafe_allow_html=True, width="content")
        st.button("Review", key=k, type="secondary", icon=":material/arrow_forward:", on_click=_review,
                  args=(only_drafts,))
    ui.name_button(k, f"Review what is waiting for your yes: {words}")
    return True


def _more(rest: list, day: date, key: str) -> None:
    """'2 more on Open needs' (or on Conflicts, when every one left is a conflict to decide): the page that lists
    them, on the day shown."""
    if not rest:
        return
    n = len(rest)
    conflicts_only = all(isinstance(r, dict) or getattr(r, "kind", "") == fixfirst.CONFLICT for r in rest)
    page, words, query = (("conflicts", f"{n} more on Conflicts", {"range": "week", "mine": "1"}) if conflicts_only
                          else ("needs", f"{n} more on Open needs", {"day": day.isoformat()}))
    if ui.PAGES.get(page) is not None:
        with st.container(key=f"rb_ff_more_{key}"):
            st.page_link(ui.PAGES[page], label=words, icon=":material/arrow_forward:", query_params=query)


def _row(ctx: ui.Context, it: fixfirst.Item, day: date, program: str, key: str, i: int) -> None:
    """One need: its number, mark and words, then its one fix right here."""
    k = ui.wkey("home-ff", f"{it.n}-{it.what}", it.event_id)
    with st.container(key=f"rb_ff_item_{k}"):
        st.markdown(item_html(it, ctx), unsafe_allow_html=True)
        _actions(ctx, it, day, program, k, key, i)


def needs_today(ctx: ui.Context, day: date, items: list[fixfirst.Item], *, key: str = "home", program: str = "",
                lead: list[dict] | None = None, shown: int = SHOWN) -> None:
    """Needs you today, in one box of its own (home_ff_<key>): 'Needs you today (N)', N the needs only; at most `shown`
    rows (the day's problems, numbered as their pins are, each with its one fix right here; then Leadership's decisions
    due today or overdue, `lead`, each with Decide), the done line of the last save here in the place its item had,
    'N more' on the page that lists them, and last 'Waiting for your yes: …' with Review. With nothing: '✓ Nothing
    needs you today.' (and the Waiting row when something waits)."""
    _css()
    today = ui.today(ctx)
    lead = list(lead or ())
    n = len(items) + len(lead)
    with st.container(key=f"home_ff_{key}"):
        _head("warning", heading(n, day, today))
        asked = (st.session_state.get(ASKED) or {}).pop(key, None)
        if asked:
            from . import answer
            st.markdown(answer.done_html(*asked), unsafe_allow_html=True)
        settled = _settled(ctx, key, day)
        rows = items[:shown]
        leads = lead[:max(0, shown - len(rows))]
        at = min(int(settled["at"]), len(rows)) if settled else -1
        if not n:
            if settled:
                _done_line(ctx, settled, key)
            _ok(nothing_words(day, today))
        for i, it in enumerate(rows):
            if i == at:
                _done_line(ctx, settled, key)
            _row(ctx, it, day, program, key, i)
        if n and at == len(rows):
            _done_line(ctx, settled, key)
        for h in leads:
            with st.container(key=f"rb_lead_{ui.wkey(key, str(h.get('key') or ''))}"):
                _lead_row(ctx, h, key)
        _more([*items[len(rows):], *lead[len(leads):]], day, key)
        _waiting_row(ctx, key)


fix_first = needs_today  # Lodge & operations' Home still calls it by its old name (views/lodge_home.py)


# ---------------------------------------------------------------------------
# The ski manager's Needs you today: two lines across the full width, above the board
# ---------------------------------------------------------------------------
SKI_MORE = "_rb_ff_more_shown"  # {rail key: True}: the rest of a compact Needs you today unfolded
FIT_KINDS = (fixfirst.COVER, fixfirst.INSTRUCTOR, fixfirst.STAFF)


def _show_rest(key: str, on: bool) -> None:
    st.session_state.setdefault(SKI_MORE, {})[key] = on


def _compact_fit(ctx: ui.Context, it: fixfirst.Item) -> tuple | None:
    ev = ctx.by_id.get(it.event_id)
    if ev is None or it.kind not in FIT_KINDS or not ctx.can("assignments"):
        return None
    return _fit(ctx, ev)


def compact_words(ctx: ui.Context, it: fixfirst.Item, found: tuple | None = None) -> str:
    """'No instructor · Best fit: Jo K.' (the best fit only where one is free; the need's own full stop, which
    fixfirst gives every need, left off before it, never "No instructor. · Best fit")."""
    if not found:
        return it.what
    what = it.what[:-1] if it.what.endswith(".") else it.what
    return f"{what} · Best fit: {ui.name_or_someone(ctx, found[2]['staff_id'])}"


def needs_compact(ctx: ui.Context, day: date, items: list[fixfirst.Item], *, key: str = "home", program: str = "",
                  lead: list[dict] | None = None) -> None:
    """Needs you today in at most two lines across the full width (the ski and Equestrian Homes, above the board): the
    first line its heading, the first need with its best fit and one Assign (Fill this booking with that person
    picked, saved there) and '2 more · Show', which unfolds the rest as rows with their fixes under it; the Waiting row
    in a cell of its own at the right, on the first line when nothing needs you, else on the second. Each line holds
    one part (research recheck: '1 more · Show' read as part of the Waiting row)."""
    _css()
    today = ui.today(ctx)
    lead = list(lead or ())
    n = len(items) + len(lead)
    iso = day.isoformat()
    rest_items = items[1:]
    rest_lead = lead if items else lead[1:]
    more = len(rest_items) + len(rest_lead)
    opened = bool((st.session_state.get(SKI_MORE) or {}).get(key))
    with st.container(key=f"home_ff_{key}"):
        settled = _settled(ctx, key, day)
        if settled:
            _done_line(ctx, settled, key)
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_ff_line_{key}"):
            st.markdown(f"<div class='rb-rail-head rb-ff-inline'>{icons.icon('warning')}"
                        f"{html.escape(heading(n, day, today))}</div>", unsafe_allow_html=True, width="content")
            if not n:
                st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}{_words(nothing_words(day, today))}</div>",
                            unsafe_allow_html=True, width="content")
                _waiting_row(ctx, key, right=True)  # nothing needs you: the one line holds it, at its right end
            elif items:
                it = items[0]
                k = ui.wkey("home-ffc", f"{it.n}-{it.what}", it.event_id)
                found = _compact_fit(ctx, it)
                with st.container(key=f"rb_ff_item_{k}", width="content"):
                    st.markdown(item_html(dataclasses.replace(it, what=compact_words(ctx, it, found)), ctx),
                                unsafe_allow_html=True)
                if found:
                    _, _, person, instead, why = found
                    st.button("Assign", key=f"{k}-assign", type="primary", icon=":material/person_add:",
                              on_click=_open_fill, args=(key, 0, iso, it.event_id, "staff", instead, why, "",
                                                         str(person["staff_id"])))
                    ui.name_button(f"{k}-assign", f"Assign {ui.name_or_someone(ctx, person['staff_id'])}: {it.head}")
                else:
                    _actions(ctx, it, day, program, k, key, 0)
            else:
                with st.container(key=f"rb_lead_{ui.wkey(key, str(lead[0].get('key') or ''))}", width="content"):
                    _lead_row(ctx, lead[0], key)
            if more:  # on the need's own line, after its fix: it belongs to Needs you today
                k = f"rb_ff_show_{key}"
                st.button(f"{more} more · {'Hide' if opened else 'Show'}", key=k, type="tertiary",
                          icon=":material/expand_less:" if opened else ":material/expand_more:",
                          on_click=_show_rest, args=(key, not opened))
                ui.name_button(k, f"{'Hide' if opened else 'Show'} {more} more that need you")
        if more and opened:
            for i, it in enumerate(rest_items, start=1):
                _row(ctx, it, day, program, key, i)
            for h in rest_lead:
                with st.container(key=f"rb_lead_{ui.wkey(key, str(h.get('key') or ''))}"):
                    _lead_row(ctx, h, key)
        if n:
            with st.container(key=f"rb_ff_line2_{key}"):
                _waiting_row(ctx, key, right=True)


# ---------------------------------------------------------------------------
# Review when only drafts wait
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Decisions only Leadership makes
# ---------------------------------------------------------------------------
def lead_hits(ctx: ui.Context) -> list[dict]:
    """This week's open conflicts that are Leadership's to decide (todo._yours) whose rule only Leadership approves,
    found as To do's 'lead-approve' row finds them (todo._leadership), soonest first. Leadership only."""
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
    """One decision only Leadership makes: what to do about it, when, and Decide, which opens Home's Conflicts pop-up
    on it (I'm on it and Fine as booked are inside it; nothing here decides)."""
    from .. import clash
    from .home import _open_conflicts
    ids = list(ctx.kept_ids(h.get("event_ids") or ()))
    head = fixfirst._stop(fixfirst.headline({**h, "event_ids": tuple(ids)}, {**ctx.by_id},
                                            names=clash.staff_names(ctx.snap.staff), resources=ctx.snap.resources))
    try:
        day = pd.Timestamp(h.get("date")).date()
    except (TypeError, ValueError):
        day = ui.today(ctx)
    lead = (f"<button type='button' class='rb-pl'{ui.open_attr(ids, head)}>{_words(head)}</button>" if ids else
            f"<span class='rb-lead-head'>{_words(head)}</span>")
    mark = (f"<span class='rb-st rb-st-conflict'><span aria-hidden='true'>{fixfirst.CONFLICT_MARK}</span>"
            "</span>")  # its word, "Conflict", leads the due line under it (_due_html)
    st.markdown(f"<div class='rb-ff'>{mark}<span class='rb-ff-text'>{lead}{_due_html(ctx, h)}</span></div>",
                unsafe_allow_html=True)
    k = ui.wkey("home-lead", key, str(h.get("key") or ""))
    st.button("Decide", key=k, type="secondary", icon=":material/open_in_new:", on_click=_open_conflicts,
              args=(day.isoformat(), [str(h.get("key") or "")], ""))
    ui.name_button(k, f"Decide: {head}")
