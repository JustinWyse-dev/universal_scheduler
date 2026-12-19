"""My schedule: one person's next two weeks, their weekly hours and time off.

What a staff member or volunteer opens on their phone: everything they're on (lessons, groups, shifts,
duties, meetings), day by day, each one a tap away from its details, and under each shift whether
they've confirmed it, with Confirm and Can't make it (views/answer.py; a program manager can answer
for someone who phoned in). Something they can't make stays listed, marked so, with "I can make it after
all". Then a calendar file to add to Outlook or a phone; a link to My availability (where weekly hours
are sent) and "Ask for time off", which a program manager approves on Team availability. Neither time off
nor Can't make it asks why.

Other roles pick a person (a manager checking someone's week). A staff member or volunteer Roundup can't
match to anyone sees nothing personal and never a list of staff: only UNMATCHED. Drafts show only to
people who plan.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import config as C
from .. import help as page_help
from .. import planning, rules, ui
from ..ics import to_ics
from . import answer, assign

PAGE = "my"
PERSONAL = ("Staff member", "Volunteer")
UNMATCHED = "We couldn't match you to a schedule yet; the Roundup administrator can link you."


def _person(ctx: ui.Context) -> tuple[str, str] | None:
    if ctx.view.role in PERSONAL:
        # Their own schedule or nothing: never a picker of everyone's. Picked by number under "View as"
        # (real data, volunteer names off): the calendar file isn't named either.
        if not ctx.view.staff_id:
            return None
        return ctx.view.staff_id, ctx.view.role if ctx.view.hide_name else ctx.view.staff_name
    staff = ctx.snap.staff[ctx.snap.staff["role"] != "volunteer"].sort_values("name")
    if staff.empty:
        return None
    names = dict(zip(staff["staff_id"], staff["name"] + " · " + staff["role"]))
    sid = st.selectbox("Whose schedule", list(names), format_func=names.get, key="my_person",
                       width=round(360 * ui.text_scale()),
                       help="Viewing as a staff member shows your own schedule here without asking.")
    return sid, ctx.staff_name(sid)


def mine(ctx: ui.Context, staff_id: str, first: date, last: date) -> pd.DataFrame:
    """Everything the person is on from `first` to `last` (both included), cancelled ones left out."""
    ev = ui.in_range(ctx.snap.events, first, last)
    if ev.empty:
        return ev
    ev = ev[planning.on_mask(ev, staff_id) & (ev["status"] != "cancelled")]
    return ev.sort_values(["start", "title"])


def given_up(ctx: ui.Context, staff_id: str, first: date, last: date) -> pd.DataFrame:
    """What the person said they can't make, from `first` to `last`. They're off it now (no hours, not in
    the calendar file), but it stays listed so they can take it back."""
    ev = ui.in_range(ctx.snap.events, first, last)
    if ev.empty or "tags" not in ev.columns:
        return ev.iloc[0:0]
    ev = ev[ev["tags"].apply(lambda t: staff_id in planning.declined_by({"tags": t})).astype(bool)
            & (ev["status"] != "cancelled")]
    return ev.sort_values(["start", "title"])


def _time_off_days(ctx: ui.Context, staff_id: str, first: date, last: date) -> dict[date, str]:
    """Days with time off (approved, or asked for and waiting), in words. Never a reason."""
    out: dict[date, str] = {}
    exc = ctx.plans.availability_exceptions
    if exc.empty:
        return out
    exc = exc[(exc["staff_id"] == staff_id) & (exc["kind"] == "off") & exc["status"].isin(["approved", "proposed"])]
    for r in exc.to_dict("records"):
        d = date.fromisoformat(str(r["day"])[:10])
        if first <= d <= last:
            span = (f"{assign._t12(r['start_time'])}–{assign._t12(r['end_time'])}" if r.get("start_time")
                    else "all day")
            out[d] = f"Time off, {span}" + (" · waiting for approval" if r["status"] == "proposed" else "")
    return out


def time_off_list(ctx: ui.Context, staff_id: str, first: date, last: date) -> pd.DataFrame:
    """Time off from both places it lives: Outlook entries (read-only) and Roundup (asked for or approved
    here). Never a reason."""
    rows = []
    for d, text in _time_off_days(ctx, staff_id, first, last).items():
        rows.append({"_d": d, "Day": f"{d:%a %b} {d.day}", "Time": text.split(", ", 1)[1].split(" · ")[0],
                     "Status": "Waiting for approval" if "waiting" in text else "Approved", "Kept in": "Roundup"})
    ev = ui.in_range(ctx.snap.events, first, last)
    if not ev.empty:
        ev = ev[(ev["event_type"] == "time off") & ev["staff"].apply(lambda s: staff_id in s)]
        for e in ev.to_dict("records"):
            d = e["start"].date()
            rows.append({"_d": d, "Day": f"{d:%a %b} {d.day}",
                         "Time": "all day" if e["all_day"] else rules.fmt_range(e["start"], e["end"]),
                         "Status": "On the calendar", "Kept in": "Outlook"})
    out = pd.DataFrame(rows, columns=["_d", "Day", "Time", "Status", "Kept in"])
    return out.sort_values("_d").drop(columns="_d").reset_index(drop=True)


def _hours(ev) -> float:
    return 0.0 if ev["all_day"] else (ev["end"] - ev["start"]).total_seconds() / 3600


def _answer_row(ctx: ui.Context, ev: dict, staff_id: str, key: str, now, state: str) -> None:
    """Under a shift: whether it's confirmed (words and an icon, never color alone), then Confirm and
    Can't make it, or "I can make it after all" for one they gave up."""
    may = answer.can_answer(ctx, staff_id) and answer.answerable(ev, now)
    if not (may or state):
        return
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_myans_{key}"):
        st.markdown(answer.state_chip(state), unsafe_allow_html=True, width="content")
        if may:
            answer.buttons(ctx, ev, staff_id, key, state=state, name=answer.words(ev))


def _agenda(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date, last: date,
            gone: pd.DataFrame | None = None) -> None:
    off = _time_off_days(ctx, staff_id, first, last)
    gone = gone if gone is not None and not gone.empty else events.iloc[0:0]
    both = pd.concat([events, gone]) if not gone.empty else events
    days = sorted({d for d in both["start"].dt.date} | set(off)) if not both.empty else sorted(off)
    if not days:
        st.info(f"Nothing on the shared calendars for {first:%b} {first.day} – {last:%b} {last.day}.")
        return
    now = answer.now(ctx)
    gone_ids = set(gone["event_id"])
    for d in days:
        today = d == ui.today(ctx)
        ui.subsection(f"{d:%A, %B} {d.day}" + (" · today" if today else ""))
        hours = planning.hours_on(ctx.plans, staff_id, d)
        if hours:
            st.caption("Weekly hours: " + ", ".join(rules.fmt_range(datetime.combine(d, a), datetime.combine(d, b))
                                                   for a, b in hours))
        if d in off:
            st.markdown(f"<div class='rb-cell rb-off'>{html.escape(off[d])}</div>", unsafe_allow_html=True)
        todays = both[both["start"].dt.date == d].sort_values(["start", "title"]) if not both.empty else both
        for n, ev in enumerate(todays.to_dict("records")):
            when = "All day" if ev["all_day"] else rules.fmt_range(ev["start"], ev["end"])
            draft = planning.is_draft(ev)
            dropped = ev["event_id"] in gone_ids
            status = ("Can't make it · " if dropped else "✎ Draft · " if draft else
                      ("" if ev["status"] == "confirmed" else f"{ui.status_text(ev['status'])} · "))
            where = ", ".join(x for x in [ev["location"], *ev["rooms"]] if x)
            label = (f"**{ui._md(when)}** · {status}{ui._md(ev['title'])}"
                     + (f" · {ui._md(where)}" if where else "") + f" · {ui._md(ui.type_label(ev))}")
            cal = ev.get("cal") or "other"
            key = ui.wkey("my", d, n, ev["event_id"])
            # Given up: struck through (as a cancelled one is), and the words say so too.
            flag = ui.card_flag("cancelled" if dropped else "draft" if draft else ev["status"])
            st.button(label, key=f"evb-{cal}-{flag}-{key}",
                      on_click=ui.open_details, args=([ev["event_id"]], PAGE, ev["title"]), width="stretch")
            state = "declined" if dropped else planning.answer_for(ctx.plans, ev["event_id"], staff_id)
            _answer_row(ctx, ev, staff_id, f"my-a-{key}", now, state)
    if days[-1] < last:
        st.caption(f"Nothing else on the shared calendars through {last:%a %b} {last.day}.")


def _summary(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date) -> None:
    week = rules.week_start(first)
    wk = events[(events["start"].dt.date >= week) & (events["start"].dt.date <= week + timedelta(days=6))] \
        if not events.empty else events
    daily = rules.staff_daily_hours(wk) if not wk.empty else pd.DataFrame(columns=["staff_id", "date", "hours"])
    mine_daily = daily[daily["staff_id"] == staff_id] if not daily.empty else daily
    hours = float(mine_daily["hours"].sum()) if not mine_daily.empty else 0.0
    days = int(mine_daily["date"].nunique()) if not mine_daily.empty else 0
    v = ctx.violations
    v = v[~v["severity"].isin(rules.QUIET)] if not v.empty else v  # allowed or "not a problem": nothing to do
    probs = v[v["event_ids"].apply(lambda e: bool(set(e) & set(events["event_id"])))] if not v.empty and not events.empty \
        else v.iloc[0:0]
    probs = probs[(~probs["rule_id"].isin(rules.STAFF_RULES)) | (probs["subject"] == ctx.staff_name(staff_id))] \
        if not probs.empty else probs
    c1, c2, c3 = st.columns(3)
    c1.metric(f"Hours, week of {week:%b} {week.day}", f"{hours:.1f}")
    c2.metric("Days working that week", days)
    c3.metric("Conflicts and checks", len(probs),
              help="On anything this person is booked on in these two weeks. See them on the Conflicts page.")


def _weekly_hours(ctx: ui.Context, staff_id: str, on: date) -> None:
    pat = planning.pattern_text(ctx.plans, staff_id, on)
    if not pat:
        st.caption("No weekly hours on file yet. Until there are, Roundup doesn't judge when this person is available.")
    else:
        rows = [{"Day": wd, "Hours": pat.get(i, "Off")} for i, wd in enumerate(assign.WEEKDAYS)]
        st.dataframe(pd.DataFrame(rows), hide_index=True, key="my_hours")
    later = ctx.plans.availability_patterns
    if not later.empty:
        later = later[(later["staff_id"] == staff_id) & (later["status"] == "approved")
                      & (later["effective_from"].astype(str).str[:10] > on.isoformat())]
        for r in later.sort_values(["effective_from", "weekday"]).to_dict("records"):
            start = date.fromisoformat(str(r["effective_from"])[:10])
            st.caption(f"From {start:%a %b} {start.day}: {assign.WEEKDAYS[int(r['weekday'])]}s, "
                       f"{assign._t12(r['start_time'])}–{assign._t12(r['end_time'])}")


def render(ctx: ui.Context) -> None:
    assign.show_done()
    answer.show_done()
    head = st.container()  # the page's h1 goes first, above the person picker
    picked = _person(ctx)
    if picked is None:
        with head:
            page_help.title(PAGE, "My schedule")
        if ctx.view.role in PERSONAL:
            st.info(UNMATCHED, icon=":material/link_off:")
        else:
            st.info("No staff found on the shared calendars.")
        return
    staff_id, name = picked
    first = ui.current_day(ctx)
    last = first + timedelta(days=C.MY_SCHEDULE_DAYS - 1)
    with head:
        page_help.title(PAGE, "My schedule", shown=f"{name}'s schedule" if ctx.view.role not in PERSONAL else "")
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="my_toolbar"):
        st.button("Today", key="my_today", on_click=ui.set_day, args=(ui.today(ctx),))
        st.button("", key="my_prev", on_click=ui.shift_day, args=(-C.MY_SCHEDULE_DAYS,), icon=":material/chevron_left:")
        st.button("", key="my_next", on_click=ui.shift_day, args=(C.MY_SCHEDULE_DAYS,), icon=":material/chevron_right:")
        st.markdown(f"**{first:%a %b} {first.day} – {last:%a %b} {last.day}**")
    events = mine(ctx, staff_id, first, last)
    _summary(ctx, events, staff_id, first)
    phone = ui.is_phone()
    main, side = (st.container(), st.container()) if phone else st.columns([2.1, 1], gap="large")
    with main:
        ui.section("Day by day")
        if answer.can_answer(ctx, staff_id):
            planner = "the volunteer team" if staff_id in ctx.volunteer_ids else "your program manager"
            st.caption(f"Confirm each shift so {planner} knows you'll be there. Can't make one? Say so here, "
                       "no need to say why." if ctx.view.staff_id == staff_id else
                       "Mark a shift confirmed, or can't make it, for someone who phoned in.")
        _agenda(ctx, events, staff_id, first, last, gone=given_up(ctx, staff_id, first, last))
        if not events.empty:
            st.download_button(
                "Add these to my calendar (.ics)", to_ics(events, f"{C.APP_NAME} – {name}").encode("utf-8"),
                file_name=f"roundup-my-schedule-{first:%Y%m%d}.ics", mime="text/calendar", key="my_ics",
                on_click="ignore", icon=":material/download:",
                help="Opens in Outlook, Google Calendar or a phone. It's a copy: download it again after changes.")
            st.caption("A copy of these two weeks, not a live feed: download it again when the schedule changes.")
    with side:
        ui.section("Weekly hours")
        _weekly_hours(ctx, staff_id, first)
        own = ctx.view.role in PERSONAL and ctx.view.staff_id == staff_id
        if own and ui.PAGES.get("my-availability") is not None:
            st.page_link(ui.PAGES["my-availability"], label="Send my availability", icon=":material/event_available:")
        elif ctx.can("availability"):
            with st.expander("Change weekly hours", icon=":material/schedule:"):
                assign.hours_form(ctx, staff_id, "my-h", first)
        ui.section("Time off")
        off = time_off_list(ctx, staff_id, first, first + timedelta(days=60))
        if off.empty:
            st.caption("No time off in Outlook or Roundup in the next 60 days.")
        else:
            st.dataframe(off, hide_index=True, key="my_off")
        if ctx.can("availability") or own:
            with st.expander("Add time off" if assign.time_off_at_once(ctx) else "Ask for time off",
                             icon=":material/event_busy:"):
                assign.time_off_form(ctx, staff_id, "my-o", first)
        ui.section("Waiting for approval")
        assign.pending_list(ctx, {staff_id}, key="my-pend")
        if not (ctx.can("availability") or own):
            st.caption(f"Viewing as {ctx.view.role}: staff send their own availability and ask for time off; "
                       "program managers approve them on Team availability.")
    ui.show_details(ctx, PAGE)
