"""Team availability: ask instructors or volunteers for their availability, see who has answered,
approve it, and see how many are free when.

Tabs, so only one thing is on screen at a time:
- **Requests**: each open request with its progress ("9 of 14 sent · 2 waiting · 3 not yet"), who
  hasn't answered (instructors by name; volunteers as a count only: Roundup has no HandsOn Connect IDs,
  and an ID made from a name would name them), and a form to ask for more.
- **To approve**: instructors' weeks, time off and hours waiting for a program manager. Approve and
  Decline show only for people in My programs (anyone when none are picked). The note above the tabs
  and the page menu count the same (avail.waiting). Nothing of a volunteer's waits here: what they send
  counts at once (store.SELF_APPROVED), so no volunteer is ever listed.
- **Coverage**: how many people are free in each part of each day, with gaps marked, and which staff
  they are (on a phone too, where each cell also says its part of the day), and who isn't counted.
- **Weekly hours**: the hours on file for a team, time off coming up, and instructor levels.

Volunteers are never named here: counts only.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import avail, icons, people as people_mod, planning, ui
from .. import config as C
from .. import help as page_help
from . import assign
from ..store import NotAllowed

PAGE = "team"


# "Staff" covers instructors and everyone else on a program's team (approvals, hours, coverage); requests
# to staff go to the instructor roles in config.REQUEST_AUDIENCES.
AUDIENCE = {"Staff": "instructors", "Volunteers": "volunteers"}


def _audience_default(ctx: ui.Context) -> str:
    return "Volunteers" if ctx.view.role in ("Volunteer team",) else "Staff"


def _filters(ctx: ui.Context) -> tuple[str, list[str] | None]:
    """Who, and which programs (None: every program; volunteers belong to every program)."""
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="team_filters"):
        who = st.segmented_control("Who", list(AUDIENCE), default=_audience_default(ctx),
                                   key="team_who", required=True) or _audience_default(ctx)
        depts = ui.program_choice(ctx, "team_dept", every="Every program", width=round(320 * ui.text_scale()),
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
            f"<div class='rb-muted'>{icons.icon('date')}{html.escape(avail.period_text(req))} · {icons.icon('time')}"
            f"<span class='{'rb-late' if late or soon else ''}'>{html.escape(due)}</span></div>"
            + _progress_html(p)
            + f"<div class='rb-progress-key'><span><b>{p['sent']}</b> of {p['total']} sent</span>"
              f"<span><b>{p['waiting']}</b> waiting for approval</span><span><b>{p['missing']}</b> not yet</span></div>",
            unsafe_allow_html=True)
        if volunteers:
            # No list to download: Roundup has no HandsOn Connect IDs, and its own IDs are made from names.
            if p["missing"] and ctx.can("requests"):
                not_yet = ui.plural(p["missing"], "volunteer hasn't", "volunteers haven't")
                st.caption(f"{not_yet} answered yet. Roundup never names volunteers and has no HandsOn Connect "
                           "IDs, so send the reminder to every volunteer from HandsOn Connect; anyone who already "
                           "answered can ignore it.")
        else:
            with st.expander("Who has answered", icon=":material/fact_check:"):
                st.dataframe(table[["Person", "Role", "Status", "Sent", "Availability"]], hide_index=True,
                             key=ui.wkey("team_tbl", req["id"]),
                             column_config={"Availability": st.column_config.TextColumn(width="large")})
        if ctx.can("requests"):
            k = ui.wkey("team_close", req["id"])
            st.button("Close this request", key=k, type="tertiary", icon=":material/check_circle:",
                      on_click=_close, args=(ctx, int(req["id"]), req["title"], where))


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


def _requests_tab(ctx: ui.Context, who: str, depts: list[str] | None, today: date) -> None:
    reqs = ctx.plans.availability_requests
    reqs = reqs[reqs["status"] == "open"] if reqs is not None and not reqs.empty else pd.DataFrame()
    if not reqs.empty:
        reqs = reqs[reqs["audience"] == AUDIENCE[who]]
        if depts is not None and who == "Staff":
            reqs = reqs[reqs["department"].fillna("").isin([*depts, ""])]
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
        with st.expander("Ask for availability", icon=":material/schedule_send:"):
            _ask_form(ctx, today)


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------
def _approve_tab(ctx: ui.Context, people: pd.DataFrame, who: str) -> None:
    if who == "Volunteers":
        # Never a list here: a row left waiting from before would name a volunteer, and none needs a yes.
        st.markdown(f"<div class='rb-empty-state'>{icons.icon('approve')}<span>Volunteers' availability and time "
                    "off need no approval: what a volunteer sends counts at once.</span></div>",
                    unsafe_allow_html=True)
        return
    ids = set(people["staff_id"])
    found = avail.pending(ctx.plans, ids)
    mine = avail.team(ctx.snap.staff, ctx.view.programs)  # who this role approves (None: anyone)
    if ctx.can("approve") and any(not avail.may_approve(row["staff_id"], mine)
                                  for kind in avail.APPROVALS for _, row in found[kind]):
        assign.outside_note(ctx)
    weeks = found["answers"]
    if not weeks:
        assign.show_rest("team-wk", 0)  # the last one, just approved or declined
        st.markdown(f"<div class='rb-empty-state'>{icons.icon('approve')}<span>No weeks waiting for approval."
                    "</span></div>", unsafe_allow_html=True)
    for n, (_, s) in enumerate(weeks):
        assign.show_done(f"team-wk-{n}")  # one just approved or declined: said where its row was
        a = planning._d(s["effective_from"])
        to = "" if planning._blank(s.get("effective_to")) else planning._d(s["effective_to"])
        when = f"{a:%b} {a.day} – {to:%b} {to.day}" if to else f"from {a:%b} {a.day}"
        text = f"{ctx.staff_name(s['staff_id'])} · {when}: {s.get('details') or ''}"
        c1, c2, c3 = st.columns([6, 1.3, 1.3], vertical_alignment="center", gap="small")
        c1.markdown(f"<div class='rb-attn rb-attn-check'>{ui.status_badge('request')} {html.escape(text)}</div>",
                    unsafe_allow_html=True)
        if not ctx.can("approve"):
            c2.caption("Waiting for a program manager")
            continue
        if not avail.may_approve(s["staff_id"], mine):
            c2.caption(assign.OUTSIDE)
            continue
        k = ui.wkey("team_ok", s["id"], n)
        c2.button("Approve", key=k, icon=":material/check:", type="tertiary", on_click=_decide_week,
                  args=(ctx, int(s["id"]), True, text, f"team-wk-{n}"))
        ui.name_button(k, f"Approve: {text}")
        k = ui.wkey("team_no", s["id"], n)
        c3.button("Decline", key=k, icon=":material/close:", type="tertiary", on_click=_decide_week,
                  args=(ctx, int(s["id"]), False, text, f"team-wk-{n}"))
        ui.name_button(k, f"Decline: {text}")
    if weeks:
        assign.show_rest("team-wk", len(weeks))
    ui.subsection("Hours and time off asked for one at a time")
    assign.pending_list(ctx, ids, key="team-pend", explain=False)  # said once, above


def _decide_week(ctx: ui.Context, sid: int, yes: bool, text: str, where: str) -> None:
    """Approve or Decline a week someone sent (a callback): said where its row was."""
    word = "Approved" if yes else "Declined"
    try:
        ctx.store.decide_submission(sid, ctx.view.role, yes, f"{word}: {text}")
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.note(f"{word}: {text}", where)


# ---------------------------------------------------------------------------
# Coverage
# ---------------------------------------------------------------------------
def _coverage_tab(ctx: ui.Context, people: pd.DataFrame, who: str, today: date) -> None:
    start = rules_week(ui.current_day(ctx))
    weeks = st.segmented_control("Show", ["This week", "Next 2 weeks", "Next 4 weeks"], default="Next 2 weeks",
                                 key="team_cov_span", required=True) or "Next 2 weeks"
    n_days = {"This week": 7, "Next 2 weeks": 14, "Next 4 weeks": 28}[weeks]
    ids = list(people["staff_id"])
    if not ids:
        st.info(f"No {who.lower()} in this program.")
        return
    cov = avail.coverage(ctx.plans, ids, start, start + timedelta(days=n_days - 1))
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
            word = "nobody free" if r["free"] == 0 else f"{r['free']} free"
            names = (f"<div class='rb-muted' style='font-size:.8rem'>"
                     f"{html.escape(', '.join(short[s] for s in r['free_ids']))}</div>" if named and r["free"] else "")
            cells.append(f"<td data-label='{html.escape(part)}'><span class='rb-cov-cell {level}'>{r['free']}</span>"
                         f"<span class='rb-sr'> {word}</span>{names}</td>")
        today_cls = " class='rb-is-today'" if d == today else ""
        body.append(f"<tr{today_cls}><th scope='row' class='rb-name'>{d:%a %b} {d.day}</th>{''.join(cells)}</tr>")
    name = f"{who} free by part of the day"
    st.markdown(f"<div class='rb-board-wrap rb-cov' role='region' aria-label='{html.escape(name)}' tabindex='0'>"
                f"<table class='rb-board'><caption class='rb-sr'>{html.escape(name)}</caption><thead><tr>"
                f"<th scope='col'>Day</th>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>",
                unsafe_allow_html=True)
    left_out = not_on_file(cov, ids, short)
    st.caption(f"How many of {ui.plural(len(ids), 'person', 'people')} can work then"
               + (", and who" if named else "") + ", from the availability on file (time off taken out). "
               "Bold outline = nobody free; dashed = 2 or fewer." + (f" {left_out}" if left_out else ""))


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


def rules_week(d: date) -> date:
    return d - timedelta(days=d.weekday())


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def render(ctx: ui.Context) -> None:
    assign.show_done()
    page_help.title(PAGE, "Team availability")
    today = ui.today(ctx)
    who, dept = _filters(ctx)
    people = _people(ctx, who, dept)
    # The same count as Home's To do, Assignments and the page menu: My programs, whatever the filter shows.
    found = avail.waiting_for(ctx)
    if avail.to_approve(found) and ctx.can("approve"):
        where = f" in {ui.programs_phrase(ctx.view.programs)}" if ctx.view.programs else ""
        head, _, kinds = avail.label(found, "to approve" + where).partition(": ")
        st.markdown(f"<div class='rb-note'>{icons.icon('waiting')}<span><strong>{html.escape(head)}</strong>"
                    + (f": {html.escape(kinds)}" if kinds else "") + ". See <em>To approve</em>.</span></div>",
                    unsafe_allow_html=True)
    # Tab names stay the same whatever the counts, so a change doesn't jump back to the first tab. Home's
    # To do ("Approve 3 availability answers") opens on To approve (?tab=approve).
    tabs = st.tabs(["Requests", "To approve", "Coverage", "Weekly hours"], key="team_tabs",
                   default="To approve" if st.query_params.get("tab") == "approve" else None)
    with tabs[0]:
        _requests_tab(ctx, who, dept, today)
    with tabs[1]:
        _approve_tab(ctx, people, who)
    with tabs[2]:
        _shortages(ctx, who, dept, today)
        _coverage_tab(ctx, people, who, today)
    with tabs[3]:
        if who == "Staff":
            assign.availability_tab(ctx, ui.current_day(ctx), people)
        else:
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('people')}<span>Volunteers are counted, not named: "
                        "see <em>Coverage</em> for how many are free when.</span></div>", unsafe_allow_html=True)
    ui.show_details(ctx, PAGE)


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
