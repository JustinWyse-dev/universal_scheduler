"""Team availability: approve what waits knowing what a yes does, see how many are free when, and ask
instructors or volunteers for their availability.

Tabs, so only one thing is on screen at a time, and only the open one is worked out:
- **To approve (N)**: what waits for a program manager's (or Leadership's) yes, grouped ("Availability answers ·
  1", "Hours to approve · 1", "Time off · 2"). Each item says who and what (never a reason), what a yes leaves
  uncovered ("Leaves Archery · Morning Group, Thu 12:45 PM, without an instructor · 2 others off that day") and
  suggests an answer ("Fine to approve: nothing else needs them" or "Approve, then find cover";
  roundup/approvals.py, pure, which Home's To approve reads too). "Approve the N that are clear" approves the
  easy ones in one click. After Approve one line says whose and which day, with "Find cover: <title>" (Fill this
  booking, views/fill.py) for each booking it leaves short, their week and Undo. Approve and Decline show only
  for people in My programs (anyone when none are picked, and for Leadership, whose yes is final). N, the note
  above the tabs and the page menu count the same (avail.waiting). Nothing of a volunteer's waits here: what
  they send counts at once (store.SELF_APPROVED), so no volunteer is ever listed, and the volunteer team has no
  To approve tab: it opens on Requests.
- **Coverage**: By day, how many people are free in each part of each day from this week's Monday (or the
  first day of an open request to the team when that is later), "! Only 1 free" where it is short, which staff
  they are and who has nothing on file; By person, the weekly hours on file, time off coming up and instructor
  levels (for volunteers, how many have a regular week on file, never who).
- **Requests**: each open request, "8 of 11 answered · due Sat Jan 2", who hasn't answered (instructors by name;
  volunteers as a count only: Roundup has no HandsOn Connect IDs, and an ID made from a name would name them),
  and a form to ask for more.

Volunteers are never named here: counts only. Tables whose words must all show are HTML (ui.table_html).
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import approvals, assistant, avail, fixes, icons, people as people_mod, planning, ui, words
from .. import config as C
from .. import help as page_help
from . import assign, fill
from ..store import NotAllowed, NothingToUndo

PAGE = "team"


# "Staff" covers instructors and everyone else on a program's team (approvals, hours, coverage); requests
# to staff go to the instructor roles in config.REQUEST_AUDIENCES.
AUDIENCE = {"Staff": "instructors", "Volunteers": "volunteers"}
NOUN = {"Staff": "staff member", "Volunteers": "volunteer"}  # one of the team: "No volunteer has sent ..."
APPROVE, COVERAGE, REQUESTS = "To approve", "Coverage", "Requests"
TABS = [APPROVE, COVERAGE, REQUESTS]  # To approve carries its count: "To approve (3)" (tab_labels)
TEAM_TABS = [REQUESTS, COVERAGE]  # the volunteer team: volunteers need no approval, so it opens on Requests
ASK_OPEN = "team_ask_open"  # the Requests tab's "Ask for availability" expander, open or shut
SPANS = {"1 week": 7, "2 weeks": 14, "4 weeks": 28}  # how much of Coverage to show, from its first day
PHONE_SPAN, SPAN = "1 week", "2 weeks"  # Coverage opens on one week on a phone (nothing scrolls sideways), else two
EVERYONE = "everyone"  # Coverage's "Count" choice for the whole team, in place of one request's own people
LATER = "_rb_team_later"  # {(table, row id)}: rows Decide later moved to the end of To approve, for this session
SEE_APPROVE = "See To approve"  # the note's link to the tab
VIEWS = ["By day", "By person"]  # Coverage: each part of each day, or each person's weekly hours
SAID = "_rb_team_said"  # {where: what an Approve, Decline or Undo there did}: drawn once, in place (_show_said)
COVER_BUTTONS = 3  # "Find cover: …" buttons under an approval before the rest are left to Open needs
LINES_SHOWN = 3  # bookings a yes leaves short, named under an item before "and N more"

CSS = """
.rb-appr-head { display:flex; flex-wrap:wrap; align-items:baseline; gap:.15rem .5rem; }
.rb-appr-req { display:inline-flex; align-items:center; gap:.2rem; color:var(--rb-muted); font-size:.85rem; }
.rb-appr-tip { display:block; margin-top:.3rem; font-weight:600; color:var(--rb-ink); }
.rb-appr-mark { display:inline-block; min-width:1.1rem; font-weight:700; }
.rb-cov-short { display:block; font-size:.8rem; font-weight:600; color:var(--rb-ink); }
.rb-appr-week { display:block; margin-top:.2rem; color:var(--rb-muted); font-size:.85rem; }
/* A request waiting for a yes: the hourglass and "Requested" say it, on a solid grey edge (dashed is a conflict's). */
.rb-attn.rb-attn-check.rb-appr { border-left-style:solid; }
/* Coverage grows to fit its days: no scroll box inside the page (the page scrolls, as everywhere else) */
.rb-board-wrap.rb-cov { max-height:none !important; overflow:visible !important; }
"""


def _audience_default(ctx: ui.Context) -> str:
    return "Volunteers" if ctx.view.role in ("Volunteer team",) else "Staff"


def filters_on(ctx: ui.Context) -> int:
    """How many of the filters are off their opening choice, for a phone's "Filters (N on)": Who, and the Program
    (ui.program_choice opens on My programs, else every program)."""
    ss = st.session_state
    who = ss.get("team_who")
    n = int(bool(who) and who != _audience_default(ctx))
    mine = [d for d in ctx.view.programs if d in C.DEPARTMENTS and d != C.UNASSIGNED]
    opening = ui.MY_PROGRAMS if len(mine) > 1 else (mine[0] if mine else "Every program")
    pick = ss.get("team_dept")
    return n + int(pick is not None and pick != opening and who != "Volunteers")


def filters_label(n: int) -> str:
    """'Filters (2 on)', or 'Filters' with every filter on its opening choice (as Home's and the Calendar's)."""
    return f"Filters ({n} on)" if n else "Filters"


def _filters(ctx: ui.Context) -> tuple[str, list[str] | None]:
    """Who, and which programs (None: every program; volunteers belong to every program). On a phone they fold into
    one "Filters (N on)" pop-over, so the first row of the open tab is on the first screen."""
    phone = ui.is_phone()
    box = st.container(key="team_filters_box")
    with box:
        holder = (st.popover(filters_label(filters_on(ctx)), icon=":material/filter_list:")
                  if phone else st.container(horizontal=True, gap="small", vertical_alignment="bottom",
                                             key="team_filters"))
    with holder:
        who = st.segmented_control("Who", list(AUDIENCE), default=_audience_default(ctx),
                                   key="team_who", required=True) or _audience_default(ctx)
        depts = ui.program_choice(ctx, "team_dept", every="Every program",
                                  width="stretch" if phone else round(320 * ui.text_scale()),
                                  disabled=who == "Volunteers")
    return who, (None if who == "Volunteers" else depts)


def _people(ctx: ui.Context, who: str, depts: list[str] | None) -> pd.DataFrame:
    """Everyone on the team being looked at: volunteers, or every staff member in the programs."""
    staff = ctx.snap.staff
    if who == "Volunteers":
        return staff[staff["role"] == "volunteer"].sort_values("name")
    team = staff[staff["role"] != "volunteer"]
    return (team[team["department"].isin(depts)] if depts is not None else team).sort_values("name")


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------
def _progress_html(p: dict) -> str:
    total = max(p["total"], 1)
    sent, waiting = p["sent"] / total * 100, p["waiting"] / total * 100
    return (f"<div class='rb-progress' role='img' aria-label='{p['sent']} of {p['total']} sent, {p['waiting']} "
            f"waiting for approval, {p['missing']} not yet'><span class='rb-progress-sent' style='width:{sent:.1f}%'>"
            f"</span><span class='rb-progress-wait' style='width:{waiting:.1f}%'></span></div>")


def _request_card(ctx: ui.Context, req: dict, today: date, where: str = "") -> None:
    """One open request with its progress. `where`: its place in the list, where Close says what it did."""
    volunteers = req["audience"] == "volunteers"
    table = avail.status_table(ctx.plans, ctx.snap.staff, req, names=not volunteers)
    p = avail.progress(table)
    due = avail.due_text(req, today)
    late = p["missing"] and planning._d(req["due_day"]) < today
    soon = p["missing"] and 0 <= (planning._d(req["due_day"]) - today).days <= C.AVAILABILITY_REMIND_DAYS
    where = "every volunteer" if volunteers else (f"{req['department']} instructors" if req.get("department")
                                                  else "instructors in every program")
    with st.container(border=True, key=ui.wkey("team_req", req["id"])):
        st.markdown(
            f"<div class='rb-card-head'><strong>{html.escape(req['title'])}</strong>"
            f"<span class='rb-muted'>{html.escape(where)}</span></div>"
            f"<div class='rb-muted'>{icons.icon('date')}{html.escape(avail.period_text(req))} · "
            f"{html.escape(ui.keep_together(answered_words(p)))} · {icons.icon('time')}"
            f"<span class='{'rb-late' if late or soon else ''}'>{html.escape(due)}</span></div>"
            + _progress_html(p)
            + f"<div class='rb-progress-key'><span><b>{p['sent']}</b> of {p['total']} sent</span>"
              f"<span><b>{p['waiting']}</b> waiting for approval</span><span><b>{p['missing']}</b> not yet</span></div>",
            unsafe_allow_html=True)
        if volunteers:
            # No list to download: Roundup has no HandsOn Connect IDs, and its own IDs are made from names.
            if p["missing"]:
                st.caption(reminder_words(p["missing"], team=ctx.view.role == "Volunteer team"))
        else:
            with st.expander("Who has answered", icon=":material/fact_check:"):
                shown = table[["Person", "Role", "Status", "Sent", "Availability"]]
                st.markdown(ui.table_html(shown, f"Who has answered {req['title']}", "rb-team-answers"),
                            unsafe_allow_html=True)
        if ctx.can("requests"):
            k = ui.wkey("team_close", req["id"])
            st.button("Close this request", key=k, type="tertiary", icon=":material/check_circle:",
                      on_click=_close, args=(ctx, int(req["id"]), req["title"], where))


def answered_words(p: dict) -> str:
    """'8 of 11 answered': everyone who sent theirs, approved or waiting for approval (avail.progress)."""
    return f"{p['total'] - p['missing']} of {p['total']} answered"


def reminder_words(missing: int, team: bool = False) -> str:
    """'5 volunteers haven't answered yet: the volunteer team reminds them from HandsOn Connect.' Counted, never
    named: Roundup has no HandsOn Connect IDs. To the volunteer team (`team`), who sends it, what to do."""
    who = ui.plural(missing, "volunteer hasn't", "volunteers haven't")
    if team:
        return (f"{who} answered yet. Roundup never names volunteers and has no HandsOn Connect IDs, so send the "
                "reminder to every volunteer from HandsOn Connect; anyone who already answered can ignore it.")
    return f"{who} answered yet: the volunteer team reminds them from HandsOn Connect."


def _close(ctx: ui.Context, req_id: int, title: str, where: str) -> None:
    """Close this request (a callback): said where its card was."""
    try:
        ctx.store.update("availability_requests", req_id, ctx.view.role, f"Closed: {title}", status="closed")
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.note(f"Closed: {title}", where)


def _ask_form(ctx: ui.Context, today: date) -> None:
    depts = sorted(d for d in C.DEPARTMENTS if d != C.UNASSIGNED)
    mine = ctx.view.department if ctx.view.role == "Program manager" else ""
    options = ["Volunteers"] if ctx.view.role == "Volunteer team" else ["Instructors", "Volunteers"]
    who = st.segmented_control("Ask", options, default=options[0], key="team_ask_who", required=True) or options[0]
    dept = ""
    if who == "Instructors":
        dept = st.selectbox("In", ["Every program", *depts], index=(depts.index(mine) + 1) if mine in depts else 0,
                            key="team_ask_dept")
        dept = "" if dept == "Every program" else dept
    c1, c2, c3 = st.columns(3)
    start = c1.date_input("From", value=today + timedelta(days=14), key="team_ask_from", format="MM/DD/YYYY")
    end = c2.date_input("To", value=today + timedelta(days=45), key="team_ask_to", format="MM/DD/YYYY")
    due = c3.date_input("Answers due", value=today + timedelta(days=7), key="team_ask_due", format="MM/DD/YYYY")
    default = f"{start:%B} availability" if start.month == end.month else f"Availability {start:%b} {start.day} – {end:%b} {end.day}"
    title = st.text_input("Title", value=default, key="team_ask_title", max_chars=80)
    n = len(avail.audience(ctx.snap.staff, {"audience": who.lower(), "department": dept}))
    problem = ("The end date is before the start." if end < start else
               "The due date is after the dates start." if due > start else "")
    if problem:
        st.warning(problem)
    st.button(f"Ask {ui.plural(n, 'person', 'people')}", type="primary", icon=":material/schedule_send:",
              key="team_ask_send", disabled=bool(problem) or not n or not title.strip(), on_click=_ask,
              args=(ctx, (who, dept, start, end, due, title)))
    assign.show_done("team-ask")
    st.caption("Roundup doesn't send email: people see the request when they open Roundup, and on Home. "
               "Tell them it's there the way you usually do.")


def _ask(ctx: ui.Context, drawn: tuple) -> None:
    """Ask N people (a callback): the form as it is at the click (a title typed and Ask clicked at once arrive
    together); said under the button, and the new request is in the list above."""
    ss = st.session_state
    who, dept, start, end, due, title = drawn
    who = ss.get("team_ask_who") or who
    if who == "Instructors":
        dept = ss.get("team_ask_dept", dept)
        dept = "" if dept == "Every program" else dept
    else:
        dept = ""
    start, end, due = (ss.get(k, v) for k, v in zip(("team_ask_from", "team_ask_to", "team_ask_due"), (start, end, due)))
    title = str(ss.get("team_ask_title", title) or "").strip()
    n = len(avail.audience(ctx.snap.staff, {"audience": who.lower(), "department": dept}))
    problem = ("The end date is before the start." if end < start else
               "The due date is after the dates start." if due > start else
               "Give the request a title." if not title else "Nobody to ask." if not n else "")
    if problem:
        assign.note(problem, "team-ask", ok=False)
        return
    try:
        ctx.store.add("availability_requests", ctx.view.role,
                      f"Asked {who.lower()}{' in ' + dept if dept else ''} for availability {start:%b} {start.day} – "
                      f"{end:%b} {end.day}", title=title, audience=who.lower(), department=dept,
                      first_day=start, last_day=end, due_day=due, status="open", created_by_role=ctx.view.role)
    except NotAllowed as e:
        assign.note(str(e), "team-ask", ok=False)
        return
    assign.note(f"Asked {ui.plural(n, 'person', 'people')}. They'll see it on My availability.", "team-ask")


def _open_requests(ctx: ui.Context, who: str, depts: list[str] | None) -> pd.DataFrame:
    """The open requests to this team: its audience, and for staff the programs shown (or every program)."""
    reqs = ctx.plans.availability_requests
    reqs = reqs[reqs["status"] == "open"] if reqs is not None and not reqs.empty else pd.DataFrame()
    if not reqs.empty:
        reqs = reqs[reqs["audience"] == AUDIENCE[who]]
        if depts is not None and who == "Staff":
            reqs = reqs[reqs["department"].fillna("").isin([*depts, ""])]
    return reqs


def _requests_tab(ctx: ui.Context, who: str, depts: list[str] | None, today: date) -> None:
    reqs = _open_requests(ctx, who, depts)
    where = f" in {ui.programs_phrase(depts)}" if depts else ""
    if reqs.empty:
        assign.show_rest("team-req", 0)  # the last one, just closed
        st.markdown(f"<div class='rb-empty-state'>{icons.icon('requests')}<span>No open requests to "
                    f"{html.escape(AUDIENCE[who])}{html.escape(where)}.</span></div>",
                    unsafe_allow_html=True)
    found = reqs.sort_values("due_day").to_dict("records") if not reqs.empty else []
    for n, r in enumerate(found):
        assign.show_done(f"team-req-{n}")  # one just closed: said where its card was
        _request_card(ctx, r, today, f"team-req-{n}")
    if found:
        assign.show_rest("team-req", len(found))
    if ctx.can("requests"):
        # Kept open or shut across runs (a key), so "Ask for availability" on Coverage opens it.
        with st.expander("Ask for availability", icon=":material/schedule_send:", key=ASK_OPEN, on_change="rerun"):
            _ask_form(ctx, today)


def _may_ask(ctx: ui.Context, who: str) -> bool:
    """May this role ask this team for its availability (the volunteer team asks volunteers only)?"""
    return ctx.can("requests") and (who == "Volunteers" or ctx.view.role != "Volunteer team")


def _ask_button(ctx: ui.Context, who: str, key: str) -> None:
    """"Ask for availability": opens Requests with its Ask form set for this team. A role that can't ask is
    told who can."""
    if _may_ask(ctx, who):
        st.button("Ask for availability", key=key, icon=":material/schedule_send:", on_click=_go_ask,
                  args=(ctx.view.role, who))
    else:
        st.caption("A program manager, or the volunteer team for volunteers, can ask for it under Requests.")


def _go_ask(role: str, who: str) -> None:
    """Ask for availability (a callback): the Requests tab, with its Ask form open and asking this team."""
    st.session_state["team_tabs"] = "Requests"
    st.session_state[ASK_OPEN] = True
    if who == "Volunteers" or role == "Volunteer team":
        st.session_state["team_ask_who"] = "Volunteers"
    else:
        st.session_state["team_ask_who"] = "Instructors"


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------
def _approve_tab(ctx: ui.Context, people: pd.DataFrame, who: str, today: date | None = None) -> None:
    """To approve: what waits, grouped (approvals.GROUPS), each with what a yes leaves uncovered, the person's week in
    one line and a suggested answer, then Approve, Decline and Decide later (ui.decision_row); "Approve the N that are
    clear" above them when two or more are clear. Decide later moves a row to "Left for later" at the end, for this
    session, out of the clear ones. With Who on the default (My programs) its items are avail.waiting_for's: the menu's
    number."""
    if who == "Volunteers":
        # Never a list here: a row left waiting from before would name a volunteer, and none needs a yes.
        st.markdown(f"<div class='rb-empty-state'>{icons.icon('approve')}<span>Volunteers' availability and time "
                    "off need no approval: what a volunteer sends counts at once.</span></div>",
                    unsafe_allow_html=True)
        return
    today = today or ui.today(ctx)
    found = avail.pending(ctx.plans, set(people["staff_id"]))
    groups = approvals.grouped(found)
    listed = [it for _, _, its in groups for it in its]
    mine = avail.team(ctx.snap.staff, ctx.view.programs)  # who this role approves (None: anyone)
    yes = ctx.can("approve")
    if yes and any(not avail.may_approve(it.staff_id, mine) for it in listed):
        assign.outside_note(ctx)
    effects = {it.id: approvals.effect_of(it, ctx.snap.events, ctx.plans, ctx.snap.staff, today=today,
                                          resources=getattr(ctx.snap, "resources", None)) for it in listed}
    later = st.session_state.get(LATER) or set()
    mayd = [it for it in listed if yes and avail.may_approve(it.staff_id, mine) and it.id not in later]
    clear = approvals.clear_ones(mayd, ctx.snap.events, ctx.plans, ctx.snap.staff, effects=effects)
    weeks = {it.id: week_words(ctx, it, today) for it in listed}
    # One keyed box, drawn every run, so the list under it never moves when the button comes or goes.
    with st.container(key="team_ap_bulk_box"):
        if len(clear) >= 2:
            picks = [it for it in mayd if it.id in clear]
            label = f"Approve the {len(picks)} that are clear"
            ui.action_button("approve", label, "team_ap_clear",
                             f"{label}: " + "; ".join(_spoken(ctx, it) for it in picks),
                             on_click=_approve_clear, args=(ctx, [_pick(ctx, it) for it in picks], "team-ap-bulk"))
        _show_said(ctx, "team-ap-bulk")
    if not listed:
        st.markdown(f"<div class='rb-empty-state'>{icons.icon('approve')}<span>Nothing waiting for approval."
                    "</span></div>", unsafe_allow_html=True)
    shown = {kind: [it for it in its if it.id not in later] for kind, _, its in groups}
    for kind, _ in approvals.GROUPS:
        its = shown.get(kind, [])
        if its:
            ui.subsection(approvals.heading(kind, len(its)))
        for n, it in enumerate(its):
            spot = f"team-ap-{kind}-{n}"
            _show_said(ctx, spot)  # one just approved or declined: said where its row was
            acts = ui.decision_row(item_html(ctx, it, effects[it.id], week=weeks[it.id]),
                                   ui.wkey("team_row", it.table, it.row["id"], n))
            _buttons(ctx, acts, it, effects[it.id], n, spot, may=yes and avail.may_approve(it.staff_id, mine))
        _show_rest(ctx, f"team-ap-{kind}", len(its))
    left = [it for it in listed if it.id in later]
    if left:
        ui.subsection(f"Left for later · {len(left)}")
    for n, it in enumerate(left):
        spot = f"team-ap-later-{n}"
        _show_said(ctx, spot)
        acts = ui.decision_row(item_html(ctx, it, effects[it.id], week=weeks[it.id]),
                               ui.wkey("team_row_later", it.table, it.row["id"], n))
        _buttons(ctx, acts, it, effects[it.id], n, spot, may=yes and avail.may_approve(it.staff_id, mine), later=False)
    _show_rest(ctx, "team-ap-later", len(left))


def week_words(ctx: ui.Context, it: approvals.Item, today: date) -> str:
    """The person's week in one line, for their approval row: "32 of 41 hours this week · days off Sat, Sun", or "in
    the week of Mon Jan 4" for a day off or hours in a later week whose bookings are loaded (assistant.week_line, as
    Fill this booking's cards say it; a week past where the schedule's copy stops would read as empty, so this week
    then); '' for someone not on the staff list or a volunteer (never named here)."""
    sid = it.staff_id
    if not sid or sid not in ctx._names or sid in ctx.volunteer_ids:
        return ""
    day = approvals.week_day(it, today)
    if day - timedelta(days=day.weekday()) + timedelta(days=6) > ui.covered_dates(ctx)[1]:
        day = today
    try:
        return assistant.week_line(ctx.snap.events, ctx.snap.staff, ctx.plans, sid, day, today=today)
    except (KeyError, ValueError, TypeError):
        return ""


def _short(ctx: ui.Context, staff_id: str) -> str:
    """First name and initial ("Sky L."); "Someone" for an id Roundup doesn't know (ui.name_or_someone)."""
    found = ui.name_or_someone(ctx, staff_id)
    return found[:1].upper() + found[1:]


def _spoken(ctx: ui.Context, it: approvals.Item) -> str:
    return f"{_short(ctx, it.staff_id)}, {approvals.what(it)}"


def item_html(ctx: ui.Context, it: approvals.Item, eff: approvals.Effect, week: str = "") -> str:
    """One item's words: the Requested mark (hourglass), who and what, the person's week in one line (`week`,
    week_words; it wraps between its parts, never inside a number or a day), what a yes leaves uncovered (the first
    LINES_SHOWN, then "and N more"), the notes that need nobody, and the suggested answer. Never a reason."""
    head = (f"<div class='rb-appr-head'><span class='rb-appr-req'>{icons.icon('waiting')}Requested</span>"
            f"<strong>{html.escape(ui.keep_together(_short(ctx, it.staff_id)))}</strong>"
            f"<span>{html.escape(ui.keep_together(approvals.what(it)))}</span></div>")
    if week:  # each "·" stays with the part before it: no line starts with one
        head += ("<span class='rb-appr-week'>"
                 + f"{ui.NBSP}· ".join(html.escape(ui.keep_together(part)) for part in week.split(" · ")) + "</span>")
    lines = eff.uncovered[:LINES_SHOWN] + ([f"and {len(eff.uncovered) - LINES_SHOWN} more"]
                                           if len(eff.uncovered) > LINES_SHOWN else []) + eff.notes
    body = "".join(f"<span class='rb-fix'>{html.escape(ui.keep_together(x))}</span>" for x in lines)
    key, words = approvals.suggestion(eff)
    mark = icons.icon("ok") if key == approvals.CLEAR else "<span class='rb-appr-mark' aria-hidden='true'>!</span>"
    tip = f"<span class='rb-appr-tip rb-appr-{key}'>{mark}{html.escape(words)}</span>"
    return f"<div class='rb-attn rb-attn-check rb-appr'>{head}{body}{tip}</div>"


def _keys(it: approvals.Item, n: int) -> tuple[str, str]:
    """Approve's and Decline's keys: a week sent in keeps its own (team_ok, team_no), hours and time off theirs."""
    if it.table == "availability_responses":
        return ui.wkey("team_ok", it.row["id"], n), ui.wkey("team_no", it.row["id"], n)
    return (ui.wkey("team-pend", "ok", it.table, it.row["id"], n),
            ui.wkey("team-pend", "no", it.table, it.row["id"], n))


def _buttons(ctx: ui.Context, acts, it: approvals.Item, eff: approvals.Effect, n: int, spot: str, may: bool,
             later: bool = True) -> None:
    """Approve, Decline and Decide later (`later`; not on a row already left for later) in a decision row's place
    for its buttons, all in its one keyed container, or why there are none."""
    with acts:
        if not ctx.can("approve"):
            st.caption("Waiting for a program manager")
            return
        if not may:
            st.caption(assign.OUTSIDE)
            return
        ok, no = _keys(it, n)
        spoken = _spoken(ctx, it)
        pick = _pick(ctx, it, eff)
        ui.action_button("approve", "Approve", ok, f"Approve: {spoken}", on_click=_decide,
                         args=(ctx, pick, True, spot))
        ui.action_button("decline", "Decline", no, f"Decline: {spoken}", on_click=_decide,
                         args=(ctx, pick, False, spot))
        if later:
            ui.action_button("later", "Decide later", ui.wkey("team_later", it.table, it.row["id"], n),
                             f"Decide later: {spoken}", on_click=_later, args=(it.id, pick["said"], spot))


def _later(item_id: tuple[str, int], said: str, where: str) -> None:
    """Decide later (a callback): the row moves to "Left for later" at the end of the tab for this session, still
    waiting (the count doesn't change), and out of "Approve the N that are clear". Said once where it was."""
    st.session_state.setdefault(LATER, set()).add(tuple(item_id))
    _say(where, f"Left for later: {assign.full_stop(said)} It's at the end of the list, still waiting.")


def _pick(ctx: ui.Context, it: approvals.Item, eff: approvals.Effect | None = None) -> dict:
    """What a callback needs of an item, worked out while it is drawn: the row, whose it is in words, and the bookings
    a yes leaves short (Find cover)."""
    r = it.row
    day = r.get("day") if it.table == "availability_exceptions" else r.get("effective_from")
    return {"table": it.table, "id": int(r["id"]), "staff_id": it.staff_id, "day": str(day or "")[:10],
            "said": approvals.said(it, _short(ctx, it.staff_id)),
            "log": f"{ctx.staff_name(it.staff_id)} · {approvals.what(it)}",
            "cover": list(eff.event_ids) if eff is not None else []}


def _write(ctx: ui.Context, pick: dict, yes: bool) -> bool:
    """Approve or decline one item through the store, as its own button does (the store checks My programs too).
    False when it was decided meanwhile (nothing to do); NotAllowed when the store refuses."""
    word = "Approved" if yes else "Declined"
    row = ctx.store.get(pick["table"], pick["id"])
    if row is None or row.get("status") != "proposed":
        return False
    team = avail.team(ctx.snap.staff, ctx.view.programs)
    if pick["table"] == "availability_responses":
        ctx.store.decide_submission(pick["id"], ctx.view.role, yes, f"{word}: {pick['log']}", team=team)
    else:
        ctx.store.decide(pick["table"], pick["id"], ctx.view.role, yes, f"{word}: {pick['log']}", team=team)
    return True


def _decide(ctx: ui.Context, pick: dict, yes: bool, where: str) -> None:
    """Approve or Decline one item (a callback): one line where its row was, "Approved: Sky L.'s time off, Thu Dec
    24", with Find cover for each booking a yes leaves short, their week, and Undo."""
    word = "Approved" if yes else "Declined"
    try:
        done = _write(ctx, pick, yes)
    except NotAllowed as e:
        _say(where, str(e), ok=False)
        return
    if not done:
        _say(where, f"Already decided: {pick['said']}", ok=False)
        return
    undo = None
    if pick["table"] == "availability_exceptions":
        undo = (pick["table"], pick["id"], "approved" if yes else "declined", pick["said"])
    elif yes and pick["table"] == "availability_responses":
        line = _approved_line(ctx, pick["id"])  # the audit line the yes wrote: Store.undo takes it back
        undo = (pick["table"], pick["id"], f"audit:{line}", pick["said"]) if line else None
    st.session_state.get(LATER, set()).discard((pick["table"], int(pick["id"])))
    _say(where, f"{word}: {pick['said']}", cover=pick["cover"] if yes else [], staff_id=pick["staff_id"],
         day=pick["day"], undo=undo)


def _approved_line(ctx: ui.Context, response_id: int) -> int | None:
    """The newest audit line that approved this availability answer (what its Undo takes back), or None."""
    log = ctx.store.rows("audit_log", table_name="availability_responses", record_id=int(response_id),
                         action="approved")
    return int(log.iloc[-1]["id"]) if not log.empty else None


def _approve_clear(ctx: ui.Context, picks: list[dict], where: str) -> None:
    """Approve the N that are clear (a callback): each through the same store call as its own Approve, then one
    line."""
    done, refused = [], ""
    for pick in picks:
        try:
            if _write(ctx, pick, True):
                done.append(pick["said"])
        except NotAllowed as e:
            refused = str(e)
    if not done:
        _say(where, refused or "Nothing left to approve: they were decided meanwhile.", ok=False)
        return
    text = done[0] if len(done) == 1 else ", ".join(done[:-1]) + " and " + done[-1]
    head = f"Approved the {len(done)} that were clear: " if len(done) > 1 else "Approved: "
    _say(where, head + text + (f" {refused}" if refused else ""))


def _undo(ctx: ui.Context, table: str, row_id: int, status: str, said: str, where: str) -> None:
    """Undo an approval or a decline of time off or an extra day (a callback): it waits for a yes again, only while
    the row is still as that click left it. An approved week sent in (`status` "audit:<line id>") is taken back by
    Store.undo: it waits for a yes again and the hours its yes ended stand again; refused once a newer answer or yes
    stands (store.NOTHING_LEFT), and for a program manager outside My programs."""
    if status.startswith("audit:"):
        words = f"Undone: {assign.full_stop(said)} It's waiting for approval again."
        try:
            ctx.store.undo(ctx.view.role, int(status.removeprefix("audit:")), words=words,
                           team=avail.team(ctx.snap.staff, ctx.view.programs))
        except NothingToUndo:
            _say(where, assign.NOTHING_TO_UNDO, ok=False)
            return
        except NotAllowed as e:
            _say(where, str(e), ok=False)
            return
        _say(where, words)
        return
    row = ctx.store.get(table, row_id)
    if row is None or row.get("status") != status:
        _say(where, assign.NOTHING_TO_UNDO, ok=False)
        return
    try:
        ctx.store.update(table, row_id, ctx.view.role, f"Undone: {said}", status="proposed")
    except NotAllowed as e:
        _say(where, str(e), ok=False)
        return
    _say(where, f"Undone: {said}, waiting for approval again.")


def _say(where: str, message: str, ok: bool = True, **more) -> None:
    """Keep what a click did, for _show_said(where) to draw on the run the click starts (no st.rerun)."""
    st.session_state.setdefault(SAID, {})[where] = {"ok": ok, "message": message, **more}


def _show_said(ctx: ui.Context, where: str, page: str = PAGE) -> None:
    """What the last click there did, once: the line (assign.done_html), then "Find cover: <title>" for each booking
    the approval leaves short (Fill this booking over `page`: this one, or Home's To approve), the person's week and
    Undo."""
    found = st.session_state.get(SAID, {}).pop(where, None)
    if not found:
        return
    st.markdown(assign.done_html(found["message"], found["ok"]), unsafe_allow_html=True)
    if not found["ok"]:
        return
    covers = []
    for eid in found.get("cover") or []:
        ev = ctx.by_id.get(str(eid))
        if ev is None or not fill.fillable(ctx, ev):
            continue
        need = next((x for x in fill.needs_here(ctx, ev) if x["kind"] in ("instructor", "staff")), None)
        if need is None:
            continue  # someone has it covered since
        covers.append((ev, need))
    sid, undo = str(found.get("staff_id") or ""), found.get("undo")
    week = (sid and sid in ctx._names and sid not in ctx.volunteer_ids and ui.role_plans(ctx.view.role)
            and ui.PAGES.get("my") is not None and found.get("day"))
    if not (covers or week or undo):
        return
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_said_{ui.wkey(where)}"):
        for ev, need in covers[:COVER_BUTTONS]:
            title = ui.keep_together(ui.title_words(ev, ctx))
            k = ui.wkey("team_cover", where, ev["event_id"])
            st.button(f"Find cover: {title}", key=k, icon=":material/person_search:", on_click=fill.open_fill,
                      args=(str(ev["event_id"]), fixes.FORM_KIND[need["kind"]], need["replaces"], need["why"]),
                      kwargs={"page": page})
            ui.name_button(k, f"Find cover: {ui.title_words(ev, ctx)}")
        if week:
            day = planning._d(found["day"])
            who = ui.keep_together(people_mod.short_name(ctx.staff_name(sid)))
            st.page_link(ui.PAGES["my"], label=f"{who}'s week", icon=":material/date_range:",
                         query_params={"person": sid, "day": day.isoformat(), "span": "week"})
        if undo:
            table, row_id, status, said = undo
            ui.action_button("undo", "Undo", ui.wkey("team_undo", where, table, row_id), f"Undo: {said}",
                             on_click=_undo, args=(ctx, table, int(row_id), status, said, where))


def _show_rest(ctx: ui.Context, prefix: str, start: int) -> None:
    """The lines for rows from `start` on (the list got shorter: the row approved was its last)."""
    left = st.session_state.get(SAID, {})
    spots = [w for w in left if w.startswith(f"{prefix}-") and w[len(prefix) + 1:].isdigit()
             and int(w[len(prefix) + 1:]) >= start]
    for where in sorted(spots, key=lambda w: int(w[len(prefix) + 1:])):
        _show_said(ctx, where)


# ---------------------------------------------------------------------------
# Coverage
# ---------------------------------------------------------------------------
def coverage_start(ctx: ui.Context, who: str, depts: list[str] | None, today: date) -> tuple[date, dict | None]:
    """Coverage's first day: the Monday of this week (or of the day picked, if later), so the whole week shows and
    today is on the first screen, even with a request open for later dates (its own people are counted when it is
    picked, and "Start on its first day" moves the grid there). The second value is kept for callers: always None,
    since nothing moves the start on its own."""
    picked = max(today, ui.current_day(ctx))
    return picked - timedelta(days=picked.weekday()), None


def request_choices(ctx: ui.Context, who: str, depts: list[str] | None, today: date) -> dict:
    """Coverage's "Count" choices: EVERYONE, then each open request to this team still to come, soonest due first,
    as {key: (words, request or None)}: "Everyone on the team", "“Winter session availability” · 11 asked"."""
    reqs = _open_requests(ctx, who, depts)
    live = sorted((r for r in (reqs.to_dict("records") if not reqs.empty else [])
                   if planning._d(r["last_day"]) >= today), key=lambda r: (str(r["due_day"]), int(r["id"])))
    out = {EVERYONE: ("Everyone on the team", None)}
    for r in live:
        n = len(avail.audience(ctx.snap.staff, r))
        out[str(int(r["id"]))] = (f"“{r['title']}” · {n} asked", r)
    return out


def asked_ids(ctx: ui.Context, req: dict) -> list[str]:
    """The people a request went to (avail.audience: the instructors of its program, or every volunteer), by name:
    the people Coverage counts when it is picked, as Requests counts "8 of 11 answered"."""
    return list(avail.audience(ctx.snap.staff, req).sort_values("name")["staff_id"])


def nobody_on_file(cov: pd.DataFrame, ids: list[str]) -> bool:
    """Has nobody of `ids` anything on file for any day shown (not_on_file's "nothing on file" is everyone)?"""
    return bool(ids) and not cov.empty and all(set(ids) <= set(found) for found in cov["unknown_ids"])


def from_line(start: date, title: str) -> str:
    """Why Coverage starts on a later day than this week: "From Mon Jan 18, the first day asked for in “Winter
    session availability.”", one period even when the request's title ends in its own (assign.full_stop); the date
    kept whole (ui.keep_together). Plain text: escape it for markdown (ui._md)."""
    return ui.keep_together(f"From {start:%a %b} {start.day}, the first day asked for in "
                            f"“{assign.full_stop(title)}”")


def short_words(free: int) -> str:
    """A part of a day short of people, in words: "! Nobody free", "! Only 1 free", "! Only 2 free"; '' when there
    are more (a "!" for what needs people; ⚠︎ is a conflict's)."""
    if free == 0:
        return "! Nobody free"
    return f"! Only {free} free" if free <= 2 else ""


def _coverage_tab(ctx: ui.Context, people: pd.DataFrame, who: str, today: date,
                  depts: list[str] | None = None) -> None:
    """By day (the default: the instructors short ahead, then each part of each day) or By person (weekly hours)."""
    view = st.segmented_control("View", VIEWS, default=VIEWS[0], key="team_cov_view", required=True) or VIEWS[0]
    if view == "By person":
        _by_person(ctx, people, who, today, depts)
        return
    _shortages(ctx, who, depts, today)
    start, _ = coverage_start(ctx, who, depts, today)
    choices = request_choices(ctx, who, depts, today)
    span = PHONE_SPAN if ui.is_phone() else SPAN
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="team_cov_pick"):
        weeks = st.segmented_control("Show", list(SPANS), default=span, key="team_cov_days", required=True) or span
        if st.session_state.get("team_cov_req") not in choices:
            st.session_state.pop("team_cov_req", None)
        picked = st.selectbox("Count", list(choices), key="team_cov_req", format_func=lambda k: choices[k][0],
                              width="stretch" if ui.is_phone() else round(380 * ui.text_scale()),
                              help="Everyone on the team, or only the people one open request went to.") \
            if len(choices) > 1 else EVERYONE
    n_days = SPANS[weeks]
    req = choices.get(picked or EVERYONE, ("", None))[1]
    ids = asked_ids(ctx, req) if req else list(people["staff_id"])
    if not ids:
        st.info(f"No {who.lower()} in this program.")
        return
    asked = None
    if req is not None:
        first = planning._d(req["first_day"])
        if first > start + timedelta(days=n_days - 1) and st.toggle(
                ui.keep_together(f"Start on its first day, {first:%a %b} {first.day}"), key="team_cov_req_from"):
            start, asked = first, req
    if asked:  # not this week: say why it starts where it does
        st.caption(ui._md(from_line(planning._d(asked["first_day"]), asked["title"])))
    cov = avail.coverage(ctx.plans, ids, start, start + timedelta(days=n_days - 1))
    if nobody_on_file(cov, ids):  # a grid of zeros would read as "nobody free"; it means nothing is on file
        st.markdown(f"<div class='rb-empty-state'>{icons.icon('requests')}<span>No {NOUN[who]} has sent "
                    "availability for these dates yet.</span></div>", unsafe_allow_html=True)
        _ask_button(ctx, who, "team_cov_ask")
        return
    # Staff are named under each number (short names, as on Home); volunteers are counted, never named. The
    # names are muted text, not .rb-sub (hidden on a phone); data-label says the part of the day on a phone,
    # where the board's head row is hidden (access.RESPONSIVE_CSS).
    named = who == "Staff"
    short = {sid: people_mod.short_name(ctx.staff_name(sid)) for sid in ids} if named else {}
    head = "".join(f"<th scope='col'>{html.escape(p)}</th>" for p in avail.PARTS)
    body = []
    for d, grp in cov.groupby("day", sort=True):
        cells = []
        for part in avail.PARTS:
            r = grp[grp["part"] == part].iloc[0]
            level = "rb-cov-none" if r["free"] == 0 else ("rb-cov-low" if r["free"] <= 2 else "rb-cov-ok")
            low = short_words(int(r["free"]))
            word = (f"<span class='rb-cov-short'>{html.escape(ui.keep_together(low))}</span>" if low
                    else f"<span class='rb-sr'> {r['free']} free</span>")
            names = (f"<div class='rb-muted' style='font-size:.8rem'>"
                     f"{html.escape(', '.join(short[s] for s in r['free_ids']))}</div>" if named and r["free"] else "")
            cells.append(f"<td data-label='{html.escape(part)}'><span class='rb-cov-cell {level}'>{r['free']}</span>"
                         f"{word}{names}</td>")
        today_cls = " class='rb-is-today'" if d == today else ""
        body.append(f"<tr{today_cls}><th scope='row' class='rb-name'>{d:%a %b} {d.day}</th>{''.join(cells)}</tr>")
    name = f"{who} free by part of the day"
    st.markdown(f"<div class='rb-board-wrap rb-cov' role='region' aria-label='{html.escape(name)}' tabindex='0'>"
                f"<table class='rb-board'><caption class='rb-sr'>{html.escape(name)}</caption><thead><tr>"
                f"<th scope='col'>Day</th>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>",
                unsafe_allow_html=True)
    left_out = not_on_file(cov, ids, short)
    st.caption(f"How many of {counted_words(ctx, ids, req)} can work then"
               + (", and who" if named else "") + ", from the availability on file (time off taken out). "
               "Orange outline: nobody free; navy outline: 2 or fewer." + (f" {left_out}" if left_out else ""))


def counted_words(ctx: ui.Context, ids: list[str], req: dict | None = None) -> str:
    """Whom Coverage counts, in words: "14 people", or for a request picked "the 11 asked in “Winter session
    availability” (8 answered)", the same numbers as its card under Requests."""
    if req is None:
        return ui.plural(len(ids), "person", "people")
    p = avail.progress(avail.status_table(ctx.plans, ctx.snap.staff, req, names=False))
    return f"the {len(ids)} asked in “{req['title']}” ({p['total'] - p['missing']} answered)"


def not_on_file(cov: pd.DataFrame, ids: list[str], short: dict[str, str]) -> str:
    """Who Coverage leaves out, in real plurals: people with nothing on file for any day shown, then people
    with nothing on file for some of the days (counted on the others). Named by `short` (staff); with no
    names (volunteers), only how many. '' when everyone is counted every day."""
    days: dict[date, set[str]] = {}
    for day, found in zip(cov["day"], cov["unknown_ids"]):
        days.setdefault(day, set()).update(found)
    gaps = {sid: sum(sid in found for found in days.values()) for sid in ids}
    never = [sid for sid in ids if days and gaps[sid] == len(days)]
    some = [sid for sid in ids if 0 < gaps[sid] < len(days)]

    def line(who: list[str], one: str, many: str) -> str:
        if not who:
            return ""
        text = f"{ui.plural(len(who), 'person has', 'people have')} {one if len(who) == 1 else many}"
        if short:
            text += ": " + ", ".join(short.get(s, s) for s in who)
        return text if text.endswith(".") else text + "."  # a short name ends in its initial's period

    return " ".join(x for x in (
        line(never, "nothing on file and isn't counted", "nothing on file and aren't counted"),
        line(some, "nothing on file for some of these days and isn't counted on those",
             "nothing on file for some of these days and aren't counted on those")) if x)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def tab_labels(ctx: ui.Context, n: int) -> list[str]:
    """The page's tabs for this role: "To approve (3)", Coverage, Requests (the count only for a role that approves,
    and only when something waits); the volunteer team's Requests and Coverage (nothing of a volunteer waits)."""
    if ctx.view.role == "Volunteer team":
        return list(TEAM_TABS)
    return [f"{APPROVE} ({n})" if n else APPROVE, COVERAGE, REQUESTS]


def _base(label) -> str:
    """A tab's name without its count: "To approve (3)" -> "To approve"."""
    return str(label or "").split(" (", 1)[0]


def _keep_tab(labels: list[str]) -> None:
    """To approve's label carries its count, so an Approve that changes it would be a new tab and the page would
    open on its first one: the tab that was open stays open under its new label."""
    now = st.session_state.get("team_tabs")
    if isinstance(now, str) and now not in labels:
        same = next((x for x in labels if _base(x) == _base(now)), None)
        if same is not None:
            st.session_state["team_tabs"] = same


def week_title(today: date) -> str:
    """The title row's words: the page and the week it opens on, Monday to Sunday ("Team availability · Dec 28 – Jan
    3"), as Staff & hours writes its week; Coverage starts on that Monday and By person reads hours in effect then."""
    monday = today - timedelta(days=today.weekday())
    end = monday + timedelta(days=6)
    last = f"{end.day}" if end.month == monday.month else f"{end:%b} {end.day}"
    return f"Team availability · {monday:%b}\u00a0{monday.day} – {last.replace(' ', chr(160))}"  # "Dec 21" whole


def opening_tab(labels: list[str], n: int, asked: bool = False) -> str | None:
    """The tab the page opens on (a tab already open in this session, or ?tab=, is kept by st.tabs' key): To approve
    when something waits for this role's yes or the address asks for it (?tab=approve), else Coverage; the volunteer
    team's first tab, Requests (None), since nothing of a volunteer waits."""
    approve = next((x for x in labels if _base(x) == APPROVE), None)
    if approve is not None and (n or asked):
        return approve
    return COVERAGE if COVERAGE in labels and approve is not None else None


def _see_approve(labels: list[str]) -> None:
    """"See To approve" (a callback): the To approve tab opens, under its label with its count."""
    found = next((x for x in labels if _base(x) == APPROVE), None)
    if found is not None:
        st.session_state["team_tabs"] = found


def render(ctx: ui.Context) -> None:
    assign.show_done()
    st.html(f"<style>{CSS}</style>")
    today = ui.today(ctx)
    # The page's own title row (help.title's key, rb_title_<page>): Help shrinks to its icon and the title to fit where
    # the row is narrow (access.PAGE_TITLE_ROW), so a long word is never broken.
    with page_help.title_row("rb_title_team"):
        # One h1 that starts with the page's name, said once ("Team availability · Dec 21 – 27").
        st.markdown(f"<h1>{page_help.title_words(html.escape(week_title(today), quote=False))}</h1>",
                    unsafe_allow_html=True, anchors=False)
        page_help.button(PAGE)
    who, dept = _filters(ctx)
    people = _people(ctx, who, dept)
    # The same count as Home's To approve, To do, Assignments and the page menu: My programs, whatever the filter.
    found = avail.waiting_for(ctx)
    n = avail.to_approve(found) if ctx.can("approve") else 0
    # Home's To approve and To do open on To approve (?tab=approve); with nothing waiting the page opens on Coverage.
    # The open tab is kept (a key that tracks it), so "Ask for availability" on Coverage can open Requests and "See
    # To approve" To approve, and only the open tab is worked out.
    labels = tab_labels(ctx, n)
    _keep_tab(labels)
    default = opening_tab(labels, n, st.query_params.get("tab") == "approve")
    on_approve = _base(st.session_state.get("team_tabs") or default) == APPROVE
    # On a phone the note is left out while To approve is open (its tab says the number and its groups the kinds), so
    # the first row to decide is on the first screen.
    if n and not (on_approve and ui.is_phone()):
        where = f" in {ui.programs_phrase(ctx.view.programs)}" if ctx.view.programs else ""
        head, _, kinds = avail.label(found, "to approve" + where).partition(": ")
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="team_note"):
            st.markdown(f"<div class='rb-note'>{icons.icon('waiting')}<span><strong>{html.escape(head)}</strong>"
                        + (f": {html.escape(kinds)}" if kinds else "") + ".</span></div>", unsafe_allow_html=True)
            if not on_approve:  # not while it is the open tab
                st.button(SEE_APPROVE, key="team_see_approve", type="tertiary", icon=":material/arrow_forward:",
                          on_click=_see_approve, args=(labels,), help="Opens the To approve tab.")
    tabs = st.tabs(labels, key="team_tabs", on_change="rerun", default=default)
    for label, tab in zip(labels, tabs):
        if not tab.open:
            continue
        with tab:
            if _base(label) == APPROVE:
                _approve_tab(ctx, people, who, today)
            elif label == COVERAGE:
                _coverage_tab(ctx, people, who, today, dept)
            else:
                _requests_tab(ctx, who, dept, today)
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)


# ---------------------------------------------------------------------------
# Coverage, By person: the weekly hours on file, time off coming up and instructor levels
# ---------------------------------------------------------------------------
def asked_words(ctx: ui.Context, people: pd.DataFrame, who: str, depts: list[str] | None, today: date,
                req: dict | None = None) -> str:
    """'11 asked in “Winter session availability”: 8 answered.' for `req`, or the soonest open request to this team,
    counted as Requests counts it (volunteers too: counted, never named); '' with no open request."""
    if req is None:
        reqs = _open_requests(ctx, who, depts)
        live = [r for r in (reqs.to_dict("records") if not reqs.empty else [])
                if planning._d(r["last_day"]) >= today]
        if not live:
            return ""
        req = min(live, key=lambda r: str(r["due_day"]))
    p = avail.progress(avail.status_table(ctx.plans, ctx.snap.staff, req, names=False))
    return f"{p['total']} asked in “{req['title']}”: {p['total'] - p['missing']} answered."


def _by_person(ctx: ui.Context, people: pd.DataFrame, who: str, today: date, depts: list[str] | None) -> None:
    """Each person's weekly hours (what was the Weekly hours tab), as HTML that wraps so no word is cut, with how
    many have hours on file and how many of the request's people answered; then time off coming up and instructor
    levels. Volunteers: how many have a regular week on file, never who."""
    day = max(today, ui.current_day(ctx))
    if who != "Staff":
        _volunteer_weeks(ctx, people, day)
        return
    ui.section("Weekly hours")
    grid = assign.weekly_grid(ctx, people, day)
    if grid.empty:
        st.info("No staff in this program.")
        return
    have = int((grid["On file"] == "Yes").sum())
    st.markdown(ui.table_html(grid, "Weekly hours on file", "rb-team-hours"), unsafe_allow_html=True)
    asked = asked_words(ctx, people, who, depts, today)
    st.caption(f"Hours in effect on {day:%a %b} {day.day}: {have} of {ui.plural(len(grid), 'person', 'people')} "
               f"{'has' if have == 1 else 'have'} weekly hours on file." + (f" {asked}" if asked else "")
               + " Someone booked outside their hours shows as “to check”; on time off, as a conflict.")
    if ctx.can("availability"):
        with st.expander("Set someone's weekly hours", icon=":material/schedule:"):
            assign.hours_form(ctx, None, "avail-h", day)
    ui.section("Time off, next 30 days")
    off = assign.time_off_table(ctx, day, day + timedelta(days=30), set(people["staff_id"]))
    if off.empty:
        st.caption("No time off on file for this team in the next 30 days.")
    else:
        st.markdown(ui.table_html(off, "Time off, next 30 days", "rb-team-off"), unsafe_allow_html=True)
    if ctx.can("availability"):
        with st.expander("Add time off for someone", icon=":material/event_busy:"):
            assign.time_off_form(ctx, None, "avail-o", day)
    _levels(ctx, people)


def _levels(ctx: ui.Context, people: pd.DataFrame) -> None:
    """Instructor levels (assign's levels, drawn as HTML so every word shows), and for a program manager a way to
    set one (assign._set_level, the same callback)."""
    teach = people[people["role"].isin(["instructor", "program specialist", "group facilitator"])]
    ui.section("Instructor levels")
    if teach.empty:
        st.caption("No instructors on this team.")
        return
    rows = pd.DataFrame([{"Name": r["name"], "Role": words.role(r["role"]), "Department": r["department"],
                          "Level": ctx.levels.get(r["staff_id"], "") or "Not set"} for r in teach.to_dict("records")])
    st.markdown(ui.table_html(rows, "Instructor levels", "rb-team-levels"), unsafe_allow_html=True)
    st.caption("Levels show next to names when choosing who to assign and on Staff & hours. The names of the "
               "levels are still to be confirmed with each team.")
    if not ctx.can("levels"):
        st.caption(f"Viewing as {ctx.view.role}: program managers set levels.")
        return
    with st.expander("Set someone's level", icon=":material/military_tech:"):
        with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="team_lvl_row"):
            sid = st.selectbox("Person", list(teach["staff_id"]), key="lvl-who",
                               format_func=dict(zip(teach["staff_id"], teach["name"])).get,
                               width=round(260 * ui.text_scale()))
            now = ctx.levels.get(sid, "")
            level = st.selectbox("Level", C.INSTRUCTOR_LEVELS, key=f"lvl-level-{sid}",
                                 index=C.INSTRUCTOR_LEVELS.index(now) if now in C.INSTRUCTOR_LEVELS else 0,
                                 width=round(200 * ui.text_scale()))
        st.button("Save level", key="lvl-save", type="primary", icon=":material/save:", disabled=level == now,
                  on_click=assign._set_level, args=(ctx, sid, level))
        assign.show_done("lvl")


def _volunteer_weeks(ctx: ui.Context, people: pd.DataFrame, day: date) -> None:
    """Weekly hours for volunteers: how many have a regular week on file, never who, and a way to ask."""
    ids = list(people["staff_id"])
    have = avail.with_regular_week(ctx.plans, ids, day)
    text = (f"{len(have)} of {ui.plural(len(ids), 'volunteer')} {'has' if len(have) == 1 else 'have'} a regular "
            "week on file." if have else "No volunteer has a regular week on file yet.")
    st.markdown(f"<div class='rb-empty-state'>{icons.icon('people')}<span>{html.escape(text)} Volunteers are "
                "counted, not named: see <em>By day</em> for how many are free when.</span></div>",
                unsafe_allow_html=True)
    _ask_button(ctx, "Volunteers", "team_wk_ask")


# ---------------------------------------------------------------------------
# Instructors short in the next 14 days (roundup/forecast.py)
# ---------------------------------------------------------------------------
def wraps_at_slashes(text: str) -> str:
    """A label that may wrap after a slash between names ("Camps/Community/Education" on a phone) but never
    inside a word or a time: ui.soft_breaks with a zero-width space, which nobody sees or hears."""
    return ui.soft_breaks(text, ui.ZWSP)


def _shortages(ctx: ui.Context, who: str, depts: list[str] | None, today: date) -> None:
    """Coverage opens on the half days of the next 14 days with more lessons booked than instructors
    free, worst first; each opens its lessons (tick one for its details). Instructors only: volunteers
    are never counted or named. Then a heading for the coverage grid that follows."""
    if who != "Staff":
        return
    from .. import data, forecast
    now = data.mountain_now()  # today's half days that are over drop off the list
    fc = forecast.forecast(ctx.snap.events, ctx.snap.staff, ctx.plans, today, depts=depts,
                           now=now if now.date() == today else None)
    worst = forecast.shortages(fc)
    ui.section(f"Instructors short in the next {forecast.DAYS} days")
    stops = data.where_data_stops(ctx.snap, forecast.source_keys(depts),
                                  today + timedelta(days=forecast.DAYS - 1))
    if stops:  # past it, lessons aren't counted: say so, so "enough" isn't read as the whole two weeks
        st.caption(stops)
    if worst.empty:
        text = (f"Enough instructors for all {ui.plural(len(fc), 'half day')} with lessons booked." if len(fc)
                else f"No lessons booked in the next {forecast.DAYS} days.")
        st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>{html.escape(text)}</span></div>",
                    unsafe_allow_html=True)
    shown = 6
    show_all = len(worst) > shown and st.toggle(f"Show all {len(worst)}", key="team_short_all")
    many = depts is None or len(depts) != 1
    for r in worst.to_dict("records")[: None if show_all else shown]:
        d = r["date"]
        with st.expander(f"**{wraps_at_slashes(forecast.line(r, program=many))}** · {d:%b} {d.day}",
                         icon=icons.md("warning")):
            st.markdown(html.escape(forecast.detail(r)))
            if r["unknown"]:
                st.caption(f"{ui.plural(int(r['unknown']), 'instructor has', 'instructors have')} no availability "
                           "on file: ask for it under Requests.")
            table = forecast.lesson_rows(ctx.snap.events, r["event_ids"], ctx.snap.staff, twins=r["twins"],
                                         extra=r["extra"])
            ui.event_table(table.drop(columns="event_id"), table["event_id"],
                           key=ui.wkey("team_short", d, r["half"], r["department"]), page=PAGE,
                           headings=list(table["Lesson"]))
    st.caption("Lessons booked in Salesforce and on the ski and Equestrian sheets (each lesson once), at the "
               "busiest time of each half day, against the instructors free then: availability on file, time "
               "off, the sheets' shifts and what else is on their calendars. Volunteers aren't counted. "
               "Programs with no instructors listed come last.")
    ui.section("Free by part of the day")
