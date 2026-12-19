"""My availability: an instructor or a volunteer says when they can work, in a minute, on a phone.

Top: anything they've been asked for ("Winter session availability · due Fri Dec 18") and where their
answer stands. Then one form: tick the parts of each weekday they can work, pick any dates they can't,
and send. An instructor's goes to a program manager to approve; a volunteer's is saved at once. When
nothing has changed, one button says so. Underneath: what they've sent before.

Program managers (and the volunteer team, for volunteers) can open anyone's and fill it in for them. An
instructor or volunteer Roundup can't match to anyone never gets that picker: only UNMATCHED.
No reason is ever asked for or kept for time off.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import avail, icons, planning, people, rules, ui
from .. import config as C
from .. import help as page_help
from . import assign
from .my_schedule import UNMATCHED
from ..store import NotAllowed

PAGE = "my-availability"
OWN_ROLES = ("Staff member", "Volunteer")


def _choices(ctx: ui.Context) -> pd.DataFrame:
    staff = ctx.snap.staff
    if ctx.view.role == "Volunteer team":
        return staff[staff["role"] == "volunteer"]
    if ctx.view.programs:
        mine = staff[staff["department"].isin(ctx.view.programs) & (staff["role"] != "volunteer")]
        return pd.concat([mine, staff[staff["role"] == "volunteer"]])
    return staff


def _person(ctx: ui.Context) -> dict | None:
    staff = ctx.snap.staff
    if ctx.view.role in OWN_ROLES:
        # Their own availability or nothing: never a picker of everyone's.
        row = staff[staff["staff_id"] == ctx.view.staff_id] if ctx.view.staff_id else staff.iloc[0:0]
        return row.iloc[0].to_dict() if not row.empty else None
    pool = _choices(ctx).sort_values("name")
    if pool.empty:
        return None
    labels = {r["staff_id"]: (people.short_name(r["name"]) if r["role"] == "volunteer" else r["name"]) + f" · {r['role']}"
              for r in pool.to_dict("records")}
    sid = st.selectbox("Whose availability", list(labels), format_func=labels.get, key="ma_person",
                       width=round(360 * ui.text_scale()),
                       help="Instructors and volunteers open their own here without being asked.")
    return pool[pool["staff_id"] == sid].iloc[0].to_dict()


def _may_send(ctx: ui.Context, person: dict) -> bool:
    own = ctx.view.role in OWN_ROLES and ctx.view.staff_id == person["staff_id"]
    return own or ctx.can("availability")


def _status_chip(status: str) -> str:
    icon = {"approved": "ok", "proposed": "waiting", "declined": "warning", "missing": "info"}[status]
    return f"<span class='rb-chip-status rb-chip-{status}'>{icons.icon(icon)}{html.escape(avail.STATUS_WORDS[status])}</span>"


def _requests(ctx: ui.Context, person: dict, today: date) -> list[dict]:
    reqs = avail.requests_for(ctx.plans, person, today)
    if not reqs:
        return []
    ui.section("Asked for")
    for r in reqs:
        resp = avail.latest_response(ctx.plans, person["staff_id"], int(r["id"]))
        status = resp["status"] if resp else "missing"
        due = avail.due_text(r, today)
        soon = status in ("missing", "declined") and (planning._d(r["due_day"]) - today).days <= C.AVAILABILITY_REMIND_DAYS
        st.markdown(
            f"<div class='rb-card{' rb-card-alert' if soon else ''}'><div class='rb-card-head'>"
            f"<strong>{html.escape(r['title'])}</strong>{_status_chip(status)}</div>"
            f"<div class='rb-muted'>{icons.icon('date')}{html.escape(avail.period_text(r))} · "
            f"{icons.icon('time')}{html.escape(due)}</div></div>", unsafe_allow_html=True)
    return reqs


def _target(reqs: list[dict], person: dict, ctx: ui.Context, today: date) -> tuple[dict | None, date, date | None]:
    """What this answer is for: an open request (its dates) or "from a date, until changed"."""
    options = {f"req-{r['id']}": f"{r['title']} ({avail.period_text(r)})" for r in reqs}
    options["open"] = "My regular week, from a date until I change it"
    first_open = next((k for k, r in zip(options, reqs)
                       if (avail.latest_response(ctx.plans, person["staff_id"], int(r["id"])) or {}).get("status")
                       not in ("approved", "proposed")), next(iter(options)))
    pick = st.radio("This is for", list(options), format_func=options.get, key=f"ma_for_{person['staff_id']}",
                    index=list(options).index(first_open))
    if pick == "open":
        start = st.date_input("Starting", value=today, min_value=today - timedelta(days=7),
                              key=f"ma_start_{person['staff_id']}", format="MM/DD/YYYY", width=round(200 * ui.text_scale()))
        return None, start, None
    req = next(r for r in reqs if f"req-{r['id']}" == pick)
    return req, planning._d(req["first_day"]), planning._d(req["last_day"])


def _grid_editor(ctx: ui.Context, person: dict, start: date, key: str) -> dict[int, set[str]]:
    spans = avail.week_spans(ctx.plans, person["staff_id"], start) or {}
    current = avail.spans_to_grid(spans)
    df = pd.DataFrame([{"Day": wd, **{p: p in current.get(i, set()) for p in avail.PARTS}}
                       for i, wd in enumerate(avail.WEEKDAYS)])
    hours = " · ".join(f"{p} {rules.fmt_time(pd.Timestamp('2000-01-01 ' + a))}–"
                       f"{rules.fmt_time(pd.Timestamp('2000-01-01 ' + b))}" for p, (a, b) in C.AVAILABILITY_PARTS.items())
    st.caption(f"Tick when you can work. {hours}.")
    edited = st.data_editor(
        df, key=key, hide_index=True, width="stretch", disabled=["Day"], num_rows="fixed",
        column_config={"Day": st.column_config.TextColumn("Day", width="small"),
                       **{p: st.column_config.CheckboxColumn(p, width="small") for p in avail.PARTS}})
    return {i: {p for p in avail.PARTS if bool(row[p])} for i, row in enumerate(edited.to_dict("records"))}


def _form(ctx: ui.Context, person: dict, reqs: list[dict], today: date) -> None:
    sid = person["staff_id"]
    volunteer = person["role"] == "volunteer"
    approves = not (volunteer or ctx.can("availability"))
    ui.section("Send your availability" if ctx.view.role in OWN_ROLES else f"{person['name'] if not volunteer else people.short_name(person['name'])}'s availability")
    req, start, end = _target(reqs, person, ctx, today)
    grid = _grid_editor(ctx, person, start, key=f"ma_grid_{sid}_{req['id'] if req else 'open'}")
    lo, hi = start, end or (start + timedelta(days=90))
    days = [lo + timedelta(days=i) for i in range((hi - lo).days + 1)]
    off = st.multiselect("Dates you can't make it (optional)", days, format_func=lambda d: f"{d:%a %b} {d.day}",
                         key=f"ma_off_{sid}_{req['id'] if req else 'open'}",
                         help="No reason is asked for or kept: it shows as “Time off”.")
    text = avail.summary(grid, off)
    st.markdown(f"<div class='rb-summary'>{icons.icon('available')}<span><strong>You're sending:</strong> "
                f"{html.escape(text)}</span></div>", unsafe_allow_html=True)
    on_file = avail.week_spans(ctx.plans, sid, start) is not None
    keys = (f"ma_grid_{sid}_{req['id'] if req else 'open'}", f"ma_off_{sid}_{req['id'] if req else 'open'}")
    with st.container(horizontal=True, gap="small", key=f"ma_buttons_{sid}"):
        st.button("Send for approval" if approves else "Save my availability", type="primary",
                  icon=":material/send:", key=f"ma_send_{sid}", on_click=_send,
                  args=(ctx, person, req, start, end, approves, keys, (grid, off)))
        st.button("Nothing has changed", icon=":material/task_alt:", key=f"ma_same_{sid}",
                  disabled=not (req and on_file), on_click=_same, args=(ctx, sid, req, start, end),
                  help="Sends what's already on file as your answer." if on_file else
                       "There's nothing on file yet: tick when you can work and send that.")
    assign.show_done(f"ma-{sid}")
    if approves:
        st.caption("A program manager approves it on Team availability. Until then your current availability stands.")


def _grid_now(ctx: ui.Context, person: dict, start: date, key: str, drawn: dict[int, set[str]]) -> dict[int, set[str]]:
    """The grid as ticked at the click: what's on file (as _grid_editor drew it) with the editor's changes laid
    over it, so a box ticked just before Send counts. The grid drawn last run if the changes can't be read."""
    state = st.session_state.get(key)
    if not isinstance(state, dict):
        return drawn
    try:
        current = avail.spans_to_grid(avail.week_spans(ctx.plans, person["staff_id"], start) or {})
        grid = {i: {p for p in avail.PARTS if p in current.get(i, set())} for i in range(len(avail.WEEKDAYS))}
        for row, change in (state.get("edited_rows") or {}).items():
            for part, on in change.items():
                if part in avail.PARTS:
                    (grid[int(row)].add if on else grid[int(row)].discard)(part)
    except (KeyError, TypeError, ValueError):
        return drawn
    return grid


def _send(ctx: ui.Context, person: dict, req: dict | None, start: date, end: date | None, approves: bool,
          keys: tuple[str, str], drawn: tuple) -> None:
    """Send (a callback): the grid and dates off as they are at the click; said under the buttons."""
    sid = person["staff_id"]
    grid = _grid_now(ctx, person, start, keys[0], drawn[0])
    off = sorted(st.session_state.get(keys[1], drawn[1]) or [])
    try:
        ctx.store.submit_availability(ctx.view.role, ctx.view.staff_id, sid, spans=avail.grid_to_spans(grid),
                                      off_days=off, effective_from=start, effective_to=end,
                                      request_id=int(req["id"]) if req else None, summary=avail.summary(grid, off))
    except NotAllowed as e:
        assign.note(str(e), f"ma-{sid}", ok=False)
        return
    assign.note("Sent: a program manager will approve it." if approves else "Saved: thank you.", f"ma-{sid}")


def _same(ctx: ui.Context, sid: str, req: dict, start: date, end: date | None) -> None:
    """Nothing has changed (a callback): what's on file is the answer; said under the buttons."""
    try:
        ctx.store.submit_availability(ctx.view.role, ctx.view.staff_id, sid, spans=[], off_days=[],
                                      effective_from=start, effective_to=end, request_id=int(req["id"]),
                                      kind="no_change", summary="No change")
    except NotAllowed as e:
        assign.note(str(e), f"ma-{sid}", ok=False)
        return
    assign.note("Sent: no change from what's on file.", f"ma-{sid}")


def _history(ctx: ui.Context, person: dict) -> None:
    r = ctx.plans.availability_responses
    mine = r[r["staff_id"] == person["staff_id"]] if r is not None and not r.empty else pd.DataFrame()
    ui.section("What you've sent" if ctx.view.role in OWN_ROLES else "What's been sent")
    if mine.empty:
        st.caption("Nothing yet.")
        return
    reqs = ctx.plans.availability_requests
    titles = dict(zip(reqs["id"], reqs["title"])) if reqs is not None and not reqs.empty else {}
    cards = []
    for m in mine.sort_values("id", ascending=False).head(6).to_dict("records"):
        sent = pd.Timestamp(m["created_at"])
        a = planning._d(m["effective_from"])
        to = "" if planning._blank(m.get("effective_to")) else planning._d(m["effective_to"])
        rid = pd.to_numeric(m.get("request_id"), errors="coerce")
        title = titles.get(int(rid), "") if pd.notna(rid) else "Regular week"
        dates = f"{a:%b} {a.day} – {to:%b} {to.day}" if to else f"From {a:%b} {a.day}"
        status = m["status"] if m["status"] in avail.STATUS_WORDS else "replaced"
        cards.append(f"<div class='rb-card'><div class='rb-card-head'><span>{html.escape(title or 'Availability')}"
                     f"</span><span class='rb-chip-status rb-chip-{status}'>"
                     f"{html.escape(avail.STATUS_WORDS.get(m['status'], m['status']))}</span></div>"
                     f"<span class='rb-muted'>{html.escape(dates)} · sent {sent:%a %b} {sent.day}</span><br>"
                     f"{html.escape(m.get('details') or '')}</div>")
    st.markdown("".join(cards), unsafe_allow_html=True)
    if len(mine) > 6:
        st.caption(f"{len(mine) - 6} older not shown.")


def render(ctx: ui.Context) -> None:
    assign.show_done()
    head = st.container()
    person = _person(ctx)
    with head:
        if person is None or ctx.view.role in OWN_ROLES:
            page_help.title(PAGE, "My availability")
        else:
            name = people.short_name(person["name"]) if person["role"] == "volunteer" else person["name"]
            page_help.title(PAGE, "My availability", shown=f"{name}'s availability")
    if person is None:
        if ctx.view.role in OWN_ROLES:
            st.info(UNMATCHED, icon=":material/link_off:")
        else:
            st.info("No staff found on the shared calendars.")
        return
    today = ui.today(ctx)
    narrow = ui.is_phone()
    main, side = (st.container(), st.container()) if narrow else st.columns([1.6, 1], gap="large")
    with main:
        reqs = _requests(ctx, person, today)
        if _may_send(ctx, person):
            _form(ctx, person, reqs, today)
        else:
            st.markdown(f"<div class='rb-attn rb-attn-check'>Viewing as <strong>{html.escape(ctx.view.role)}"
                        "</strong>: instructors and volunteers send their own; program managers can fill it in for "
                        "someone.</div>", unsafe_allow_html=True)
    with side:
        ui.section("Your regular week")
        spans = avail.week_spans(ctx.plans, person["staff_id"], today)
        if spans is None:
            st.caption("Nothing on file yet: until there is, Roundup doesn't judge when you're free. Answers for "
                       "a set of dates are below.")
        else:
            grid = avail.spans_to_grid(spans)
            st.markdown(f"<div class='rb-summary'>{icons.icon('schedule')}<span>{html.escape(avail.summary(grid))}"
                        "</span></div>", unsafe_allow_html=True)
        _history(ctx, person)
    ui.show_details(ctx, PAGE)
