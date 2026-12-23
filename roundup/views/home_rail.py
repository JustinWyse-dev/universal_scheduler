"""The rail beside Home's day for the roles that plan (the Dec 22 Home benchmark): "Fix first", "To approve" and, for
Leadership, "Only Leadership decides".

- fix_first: the day's problems (roundup/fixfirst.py), numbered as their bars are, at most five, each with its one
  fix right here: the best fit with Assign and publish (assign.save_buttons, as Details' best fit has them: Leadership's
  yes publishes at once; one that breaks a conflict saves as a draft only), Other options (the Assign pop-up over Home),
  Fix it or Ways to fix it on a conflict, Ask the volunteer team for volunteer spots, Find a horse. Then a line for
  tomorrow, or a clear all-clear.
- to_approve: the one count the menu shows ("Team availability (N)"), what it counts by kind, then what else waits,
  and Review.
- only_leadership: the exceptions only Leadership approves (To do's "lead-approve" row), with its Review.

Volunteers are counted, never named; nothing asks or keeps a reason for time off or for not making a shift. Every
click is a callback that says what it did in place. Tests: tests/test_home_rail.py.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import avail, fixes, fixfirst, icons, rules, signoffs, skicover, todo, ui
from .. import store as rstore

SHOWN = 5                     # Fix first's items before "N more"
FIT = "_rb_ff_fit"            # best fits worked out: {(plans key, event id): (fix, new hits, person) or None}
SAID = "_rb_ff_said"          # {rail key: the save_buttons key whose line shows at the top of Fix first}
ASKED = "_rb_ff_asked"        # {rail key: (ok, words)}: what Ask the volunteer team just did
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
"""


def _words(text: str) -> str:
    from . import home
    return home._words(text)


def _css() -> None:
    st.html(f"<style>{_CSS}</style>")


def _head(icon: str, text: str) -> None:
    st.markdown(f"<div class='rb-rail-head'>{icons.icon(icon)}{html.escape(text)}</div>", unsafe_allow_html=True)


def _ok(text: str) -> None:
    st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}{_words(text)}</div>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Fix first
# ---------------------------------------------------------------------------
def item_html(it: fixfirst.Item, ctx: ui.Context | None = None) -> str:
    """One item's words: its number in a navy badge, its mark in its look, its booking (a button that opens Details),
    then what's wrong. HTML."""
    head = f"<button type='button' class='rb-pl'{ui.open_attr(list(it.event_ids), it.head)}>{_words(it.head)}</button>"
    mark = (f"<span class='rb-st rb-st-{it.look}'><span aria-hidden='true'>{html.escape(it.mark)}</span>"
            f"<span class='rb-sr'>{html.escape(_mark_word(it))}</span></span>")
    # The number and the mark side by side, the booking and its words beside them (wrapping under the booking, never
    # under the mark).
    return (f"<div class='rb-ff'><span class='rb-ff-n' aria-label='Number {it.n}'>{it.n}</span>{mark}"
            f"<span class='rb-ff-text'>{head}<span class='rb-ff-what'>{_words(it.what)}</span></span></div>")


def _mark_word(it: fixfirst.Item) -> str:
    return {"no_instructor": " No instructor", "conflict": " Conflict"}.get(it.look, " Needs people")


def _fit(ctx: ui.Context, ev: dict) -> tuple | None:
    """The best fit for a booking that needs an instructor or staff (fixes.best_add, as Details' best fit: a ski
    sheet lesson from its Who could cover lists), worked out once for each picture of the plans and kept in the
    session. (fix, new hits, person, replaces) or None when nobody qualified is free then."""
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


def _save(ctx, asg, summary, what, title, key, publish_now, rail="home") -> None:
    """Assign and publish / Save as a draft (save_buttons' on_save): saved as Details' best fit saves it, and its line
    kept at the top of Fix first, where the item was (the item leaves the list once it's filled)."""
    from . import assign
    assign.save_assignment(ctx, asg, summary, what, title, key, publish_now)
    st.session_state.setdefault(SAID, {})[rail] = key


def _fit_block(ctx: ui.Context, it: fixfirst.Item, ev: dict, k: str, rail: str) -> None:
    """The best fit with its buttons, or Nobody on file and Find someone; Other options opens the Assign pop-up."""
    from . import assign
    from .home import PAGE
    found = _fit(ctx, ev)
    if found is None:
        st.markdown(f"<span class='rb-ff-fit'>{_words('Nobody on file is free for all of it.')}</span>",
                    unsafe_allow_html=True)
        st.button("Find someone", key=f"{k}-find", icon=":material/person_search:", on_click=assign._open_assign,
                  args=(it.event_id, "staff", "", ""), kwargs={"page": PAGE})
        ui.name_button(f"{k}-find", f"Find someone: {it.head}")
        return
    f, new, person, instead, why = found
    name = ctx.staff_name(person["staff_id"])
    short = ui.name_or_someone(ctx, person["staff_id"])
    line = fixes.why_line(person)
    st.markdown(f"<span class='rb-ff-fit'>{_words(f'Best fit: {short}' + (f' ({line})' if line else ''))}</span>",
                unsafe_allow_html=True)
    if new is not None and not new.empty:
        st.markdown(assign.problems_html(new, ""), unsafe_allow_html=True)
    asg = {"event_id": it.event_id, "kind": "staff", "value": person["staff_id"], "replaces": instead}
    what = name + (f" instead of {ui.name_or_someone(ctx, instead, short=False)}" if instead else "")
    summary = f"{what} on {ev['title']} ({assign.when(ev)})"
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_ff_acts_{k}"):
        assign.save_buttons(ctx, asg, summary, what, str(ev["title"]), f"{k}-fit", int(f.breaks_conflict),
                            on_save=lambda *a: _save(*a, rail=rail))
        st.button("Other options", key=f"{k}-other", type="tertiary", icon=":material/more_horiz:",
                  on_click=assign._open_assign, args=(it.event_id, "staff", instead, why), kwargs={"page": PAGE})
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


def _actions(ctx: ui.Context, it: fixfirst.Item, day: date, program: str, k: str, rail: str) -> None:
    from . import assign
    from .home import PAGE, _open_conflicts
    ev = ctx.by_id.get(it.event_id)
    if ev is None:
        return
    assigns = ctx.can("assignments")
    if it.kind in (fixfirst.COVER, fixfirst.INSTRUCTOR, fixfirst.STAFF):
        if assigns:
            _fit_block(ctx, it, ev, k, rail)
    elif it.kind == fixfirst.CONFLICT and it.hit is not None:
        h = it.hit
        kind = fixes.fix_kind(str(h.get("rule_id") or ""))
        repl = fixes.replaces_of(h, ev, kind, ctx.snap.staff, ctx.snap.resources) if kind else ""
        if assigns and kind and repl and ev.get("event_type") not in ("time off", rules.CLOSURE):
            st.button("Fix it", key=f"{k}-fix", icon=":material/build:", on_click=assign._open_assign,
                      args=(it.event_id, kind, repl, fixes.why_of(h, kind, repl, ctx.snap.staff)),
                      kwargs={"page": PAGE, "hit": str(h.get("key") or "")})
            ui.name_button(f"{k}-fix", f"Fix it: {it.head}")
        else:
            st.button("Ways to fix it", key=f"{k}-ways", icon=":material/build:", type="tertiary",
                      on_click=_open_conflicts, args=(day.isoformat(), [str(h.get("key") or "")], program))
            ui.name_button(f"{k}-ways", f"Ways to fix it: {it.head}")
    elif it.kind == fixfirst.VOLUNTEERS:
        _volunteers(ctx, it, ev, k, rail)
    elif it.kind == fixfirst.HORSE and assigns:
        st.button("Find a horse", key=f"{k}-horse", icon=":material/pets:", on_click=assign._open_assign,
                  args=(it.event_id, "horse"), kwargs={"page": PAGE})
        ui.name_button(f"{k}-horse", f"Find a horse: {it.head}")


def tomorrow_words(row: dict | None) -> str:
    """'✕ 1 needs an instructor · ⚠︎ 6 conflicts · ? 2 staffing unknown' for the next day's program line (its problems,
    in the order a card says them); '' when it has none."""
    if not row:
        return ""
    from .chips import PROBLEMS, label
    return " · ".join(label(k, int(row.get(k) or 0)) for k in PROBLEMS if int(row.get(k) or 0))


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


def fix_first(ctx: ui.Context, day: date, items: list[fixfirst.Item], *, key: str = "home",
              tomorrow: dict | None = None, program: str = "") -> None:
    """The rail's Fix first, in one box of its own (home_ff_<key>): 'Fix first (N)', the said line of the last save
    here, up to five items each with its fix, 'N more' with the pages that list them, then the next day's line."""
    _css()
    today = ui.today(ctx)
    with st.container(key=f"home_ff_{key}"):
        _head("warning", f"Fix first ({len(items)})" if items else "Fix first")
        said = (st.session_state.get(SAID) or {}).get(key)
        if said:
            from . import assign
            assign.show_said(ctx, said)
        asked = (st.session_state.get(ASKED) or {}).pop(key, None)
        if asked:
            from . import answer
            st.markdown(answer.done_html(*asked), unsafe_allow_html=True)
        if not items:
            clear = not tomorrow_words(tomorrow)
            _ok(nothing_words(day, today, clear))
            if not clear:
                _tomorrow(day, today, tomorrow, ui.wkey("home-ff", key))
            return
        for it in items[:SHOWN]:
            k = ui.wkey("home-ff", f"{it.n}-{it.what}", it.event_id)
            with st.container(key=f"rb_ff_item_{k}"):
                st.markdown(item_html(it, ctx), unsafe_allow_html=True)
                _actions(ctx, it, day, program, k, key)
        rest = len(items) - SHOWN
        if rest > 0:
            st.markdown(f"<p class='rb-ff-more'>{_words(f'{rest} more:')}</p>", unsafe_allow_html=True)
            with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_ff_more_{key}"):
                if ui.PAGES.get("needs") is not None:
                    st.page_link(ui.PAGES["needs"], label="Open needs", icon=":material/person_search:",
                                 query_params={"day": day.isoformat()})
                if ui.PAGES.get("conflicts") is not None:
                    st.page_link(ui.PAGES["conflicts"], label="Conflicts", icon=":material/warning:")
        _tomorrow(day, today, tomorrow, ui.wkey("home-ff", key))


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


def to_approve(ctx: ui.Context, *, key: str = "home") -> None:
    """'To approve (N)': N is the menu's number; a line of what N counts ("1 time-off request · 1 availability
    answer"), then "Also waiting: 1 draft to publish · 1 shift someone can't make"; Review (Team availability's To
    approve, or Assignments' Drafts when only drafts wait). A clear zero when nothing does."""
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
        words = waiting_words(found)
        if not words:
            _ok("Nothing waiting for your yes.")
            return
        # What N counts first, then what else waits (drafts, a shift someone can't make), so the line adds up to N.
        approvals = waiting_words({k: v for k, v in found.items() if k in avail.APPROVALS})
        others = waiting_words({k: v for k, v in found.items() if k not in avail.APPROVALS})
        lines = [approvals] if approvals else []
        if others:
            lines.append(f"Also waiting: {others}" if approvals else others)
        st.markdown("".join(f"<p class='rb-ff-next'>{_words(line)}</p>" for line in lines), unsafe_allow_html=True)
        only_drafts = not n and found.get("drafts") and not found.get("cover")
        k = "home_appr_review" if key == "home" else f"home_appr_review_{key}"
        if only_drafts:
            st.button("Review", key=k, type="secondary", icon=":material/arrow_forward:", on_click=_go_drafts)
        else:
            st.button("Review", key=k, type="secondary", icon=":material/arrow_forward:", on_click=home._go_team,
                      args=(bool(n),))
        ui.name_button(k, f"Review: {words}")


# ---------------------------------------------------------------------------
# Only Leadership decides
# ---------------------------------------------------------------------------
LEAD_KEY = "lead-approve"


def lead_items(ctx: ui.Context, found: list | None = None) -> list:
    """To do's exceptions only Leadership approves (todo._leadership's 'lead-approve' row), for Leadership only."""
    if ctx.view.role != "Leadership":
        return []
    found = todo.items(ctx, dismissed=ui.dismissed()) if found is None else found
    return [t for t in found if t.key == LEAD_KEY]


def only_leadership(ctx: ui.Context, *, key: str = "home", found: list | None = None) -> None:
    """'Only Leadership decides (N)' with To do's row for it, or a clear zero. Nothing for any other role."""
    if ctx.view.role != "Leadership":
        return
    from . import home
    rows = lead_items(ctx, found)
    n = sum(int(t.count or 1) for t in rows)
    with st.container(key=f"home_lead_{key}"):
        _head("approve", f"Only Leadership decides ({n})" if n else "Only Leadership decides")
        if not rows:
            _ok("Nothing only Leadership decides this week.")
            return
        for t in rows:
            home._todo_row(ctx, t, f"{key}-lead")
