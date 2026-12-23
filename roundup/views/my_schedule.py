"""My schedule: one person's next two weeks, their weekly hours and time off.

What a staff member or volunteer opens on their phone: everything they're on (lessons, groups, shifts,
duties, meetings), day by day, each one a tap away from its details, and under each shift whether
they've confirmed it, with Confirm and Can't make it (views/answer.py; a program manager can answer
for someone who phoned in), and Confirm all when two or more wait. A booking during time off they asked
for (or were given) in Roundup asks for no answer: a program manager finds cover. Something they can't
make stays listed, marked so, with "I can make it after all". The week's hours count Monday to Sunday,
spots picked up in Roundup too. Then a calendar file to add to Outlook or a phone; a link to My
availability (where weekly hours are sent) and "Ask for time off", which a program manager approves on
Team availability. Neither time off nor Can't make it asks why.

Other roles pick a person (a manager checking someone's week): the picker starts empty ("Pick a person"),
a program manager's own programs first. A staff member or volunteer Roundup can't match to anyone sees
nothing personal and never a list of staff: only UNMATCHED. Drafts show only to people who plan.

A link opens someone's schedule for a role that plans: /my?person=<staff id>&day=<date>&span=day|week (the day
panel's "Their day" and "Their week", views/day_panel.py). The address carries a staff id, never a name, and stays
in the address while that person is shown, so the link reloads. A staff member or volunteer is always shown their
own schedule, whatever the address says. "Show" picks one day, its week (Monday to Sunday) or two weeks.
"""
from __future__ import annotations

import html
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import assistant
from .. import config as C
from .. import help as page_help
from .. import icons, planning, rules, ui
from ..ics import to_ics
from . import answer, assign

PAGE = "my"
PERSONAL = ("Staff member", "Volunteer")
UNMATCHED = "We couldn't match you to a schedule yet; the Roundup administrator can link you."
NOBODY = ("", "")  # _person: a planner hasn't picked anyone yet
PICK = "Pick a person to see their schedule."
# How much the page shows ("Show"), in days; ?span=day|week in the address picks the first two.
DAY, WEEK = "Day", "Week"
TWO_WEEKS = "Two weeks" if C.MY_SCHEDULE_DAYS == 14 else f"{C.MY_SCHEDULE_DAYS} days"
SPANS = {DAY: 1, WEEK: 7, TWO_WEEKS: C.MY_SCHEDULE_DAYS}
SPAN_SLUGS = {"day": DAY, "week": WEEK}
SPAN_KEY = "my_span"
ADDRESS_QP = "_rb_my_qp"  # the last ?person=&day=&span= read: only a new address counts (ui.current_day's way)
STEP_NAMES = {DAY: ("Previous day", "Next day"), WEEK: ("Previous week", "Next week")}  # ui.BUTTON_NAMES: two weeks


def pool(ctx: ui.Context) -> pd.DataFrame:
    """Whom a planner may pick: staff (volunteers aren't listed), a program manager's own programs (My programs)
    first, then everyone else, each by name."""
    staff = ctx.snap.staff[ctx.snap.staff["role"] != "volunteer"]
    if staff.empty:
        return staff
    later = ~staff["department"].isin(ctx.view.programs) if ctx.view.programs else False
    return staff.assign(_later=later).sort_values(["_later", "name"], kind="stable").drop(columns="_later")


def _person(ctx: ui.Context) -> tuple[str, str] | None:
    """(staff_id, name) of the person shown; NOBODY while a planner's picker is empty; None when there's nobody
    to show (no staff, or a staff member or volunteer Roundup can't match)."""
    if ctx.view.role in PERSONAL:
        # Their own schedule or nothing: never a picker of everyone's. Picked by number under "View as"
        # (real data, volunteer names off): the calendar file isn't named either.
        if not ctx.view.staff_id:
            return None
        return ctx.view.staff_id, ctx.view.role if ctx.view.hide_name else ctx.view.staff_name
    staff = pool(ctx)
    if staff.empty:
        return None
    names = dict(zip(staff["staff_id"], staff["name"] + " · " + staff["role"]))
    if ui.role_plans(ctx.view.role):
        from_address(names)
    # Starts empty: a planner opens it to look someone up, so it asks whom rather than showing whoever comes
    # first by name. Find fills it in (views/search.py sets "my_person"), and so does a link (from_address).
    sid = st.selectbox("Whose schedule", list(names), format_func=names.get, key="my_person", index=None,
                       placeholder="Pick a person", width=round(360 * ui.text_scale()),
                       help="Viewing as a staff member shows your own schedule here without asking.")
    if sid is None or sid not in names:
        return NOBODY
    return sid, ctx.staff_name(sid)


# ---------------------------------------------------------------------------
# Someone's schedule by address: ?person=<staff id>&day=<date>&span=day|week (a role that plans only)
# ---------------------------------------------------------------------------
def _address() -> tuple[str, str, str]:
    q = st.query_params
    return str(q.get("person") or ""), str(q.get("day") or ""), str(q.get("span") or "")


def from_address(names: dict) -> None:
    """Open the person, day and span a link names (the picker, the shared day, "Show"), before the picker is drawn.
    Only a new address counts, so a choice made on the page since isn't undone by the address it left behind; a
    link back to the same person counts again once the picker has been cleared (leaving the page clears it). A
    staff id that isn't on the picker's list (a volunteer, someone gone from the calendars) opens nobody."""
    person, day, span = _address()
    if not person:
        return
    seen = "|".join((person, day, span))
    if seen == st.session_state.get(ADDRESS_QP) and st.session_state.get("my_person"):
        return
    st.session_state[ADDRESS_QP] = seen
    if person not in names:
        return
    st.session_state["my_person"] = person
    try:
        ui.set_day(date.fromisoformat(day))
        st.session_state["_rb_day_qp"] = day  # read here: ui.current_day needn't read it again
    except ValueError:
        pass
    st.session_state[SPAN_KEY] = SPAN_SLUGS.get(span.lower(), TWO_WEEKS)


def keep_address(staff_id: str, day: date, span: str) -> None:
    """Keep whom, which day and how much the page shows in the address while it's shown, so the link reloads (a
    staff id, never a name)."""
    slug = next((k for k, v in SPAN_SLUGS.items() if v == span), "")
    want = {"person": str(staff_id), "day": day.isoformat()}
    for k, v in want.items():
        if st.query_params.get(k) != v:
            st.query_params[k] = v
    if slug and st.query_params.get("span") != slug:
        st.query_params["span"] = slug
    elif not slug and "span" in st.query_params:
        del st.query_params["span"]
    st.session_state[ADDRESS_QP] = "|".join((want["person"], want["day"], slug))
    st.session_state["_rb_day_qp"] = want["day"]


def shown_range(day: date, span: str) -> tuple[date, date]:
    """(first, last) day shown: the day itself, its week Monday to Sunday, or two weeks from it."""
    if span == DAY:
        return day, day
    if span == WEEK:
        first = rules.week_start(day)
        return first, first + timedelta(days=6)
    return day, day + timedelta(days=SPANS[TWO_WEEKS] - 1)


def span_words(span: str) -> str:
    """'this day', 'this week', 'these two weeks': what the page shows, in a sentence."""
    return {DAY: "this day", WEEK: "this week"}.get(span, "these two weeks" if SPANS[TWO_WEEKS] == 14 else
                                                      f"these {SPANS[TWO_WEEKS]} days")


def range_words(first: date, last: date) -> str:
    """'Wed Dec 16' for one day, 'Mon Dec 14 – Sun Dec 20' for more."""
    one = f"{first:%a %b} {first.day}"
    return one if first == last else f"{one} – {last:%a %b} {last.day}"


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
    """Days with time off (approved, or asked for and waiting), in words. Never a reason. A day with both says the
    approved one: a copy still waiting never hides it."""
    out: dict[date, str] = {}
    exc = ctx.plans.availability_exceptions
    if exc.empty:
        return out
    exc = exc[(exc["staff_id"] == staff_id) & (exc["kind"] == "off") & exc["status"].isin(["approved", "proposed"])]
    exc = exc.assign(_ok=exc["status"] == "approved").sort_values("_ok", kind="stable")  # approved last: wins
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


def off_words(row: dict) -> str:
    """A row of time_off_list in words: "all day · Waiting for approval in Roundup", "all day · On the Outlook
    calendar". Never a reason."""
    where = "On the Outlook calendar" if row["Kept in"] == "Outlook" else f"{row['Status']} in Roundup"
    return f"{row['Time']} · {where}"


def _hours(ev) -> float:
    return 0.0 if ev["all_day"] else (ev["end"] - ev["start"]).total_seconds() / 3600


def time_off_spans(ctx: ui.Context, staff_id: str, first: date, last: date) -> dict[date, list[tuple]]:
    """The person's time off kept in Roundup, asked for ("proposed") or approved, by day:
    [(start, end, status)], start and end None for all day. Never a reason."""
    out: dict[date, list[tuple]] = {}
    exc = ctx.plans.availability_exceptions
    if exc is None or exc.empty:
        return out
    exc = exc[(exc["staff_id"] == staff_id) & (exc["kind"] == "off") & exc["status"].isin(["approved", "proposed"])]
    for r in exc.to_dict("records"):
        d = date.fromisoformat(str(r["day"])[:10])
        if first <= d <= last:
            start = planning._t(r.get("start_time"))
            span = (start, planning._t(r.get("end_time")) or time.max) if start else (None, None)
            out.setdefault(d, []).append((*span, str(r["status"])))
    return out


def away_from(ev, spans: dict[date, list[tuple]]) -> str:
    """'proposed' or 'approved' when the person's time off covers this booking (all day, or hours that overlap
    it; approved wins), '' when it doesn't."""
    begin, finish = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    d = begin.date()
    found = ""
    for start, end, status in spans.get(d, ()):
        if start is None or ev.get("all_day") or (datetime.combine(d, start) < finish
                                                  and begin < datetime.combine(d, end)):
            found = "approved" if "approved" in (found, status) else status
    return found


def away_words(status: str, volunteer: bool) -> str:
    """What a booking during time off says in place of Confirm and Can't make it."""
    who = "the volunteer team" if volunteer else "a program manager"
    return f"Time off asked for: {who} will find cover." if status == "proposed" else \
        f"Time off: {who} will find cover."


def _answer_row(ctx: ui.Context, ev: dict, staff_id: str, key: str, now, state: str, away: str = "") -> None:
    """Under a shift: whether it's confirmed (words and an icon, never color alone), then Confirm and
    Can't make it, or "I can make it after all" for one they gave up. During time off asked for or approved in
    Roundup (`away`) there's nothing to answer: one line says who finds cover instead."""
    may = answer.can_answer(ctx, staff_id) and answer.answerable(ev, now)
    if not (may or state):
        return
    off = bool(away) and may and state != "declined"
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_myans_{key}"):
        if not (off and not state):  # "Not confirmed yet" would ask for the answer the time off replaces
            st.markdown(answer.state_chip(state), unsafe_allow_html=True, width="content")
        if off:
            st.markdown(f"<span class='rb-muted'>{icons.icon('unavailable')}"
                        f"{html.escape(away_words(away, staff_id in ctx.volunteer_ids))}</span>",
                        unsafe_allow_html=True)
        elif may:
            answer.buttons(ctx, ev, staff_id, key, state=state, name=answer.words(ev))


def unanswered(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date, last: date, now) -> list[str]:
    """The bookings on the page that still show Confirm, soonest first: not started (answer.answerable), no
    answer on file, and not during time off (those ask for no answer). Within the next two weeks these are
    todo.to_confirm's, the shifts Home's To do asks about."""
    if events.empty:
        return []
    spans = time_off_spans(ctx, staff_id, first, last)
    return [str(e["event_id"]) for e in events.to_dict("records")
            if answer.answerable(e, now) and not planning.answer_for(ctx.plans, e["event_id"], staff_id)
            and not away_from(e, spans)]


def _confirm_all(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date, last: date) -> None:
    """Confirm all, above the days, when two or more bookings on the page still wait for a Confirm (the same
    button as Home's To do: answer.confirm_all)."""
    ids = unanswered(ctx, events, staff_id, first, last, answer.now(ctx))
    if len(ids) < 2:
        return
    answer.confirm_all(ctx, ids, staff_id, "my-all")
    n = len(ids)
    ui.name_button("my-all", f"Confirm {'both' if n == 2 else f'all {n}'} shifts not confirmed yet, "
                             f"{first:%a %b} {first.day} to {last:%a %b} {last.day}")


def _agenda(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date, last: date,
            gone: pd.DataFrame | None = None) -> None:
    off = _time_off_days(ctx, staff_id, first, last)
    gone = gone if gone is not None and not gone.empty else events.iloc[0:0]
    both = pd.concat([events, gone]) if not gone.empty else events
    days = sorted({d for d in both["start"].dt.date} | set(off)) if not both.empty else sorted(off)
    if not days:
        st.info(f"Nothing on the shared calendars for {range_words(first, last)}.")
        return
    now = answer.now(ctx)
    gone_ids = set(gone["event_id"])
    spans = time_off_spans(ctx, staff_id, first, last)
    for d in days:
        today = d == ui.today(ctx)
        ui.subsection(f"{d:%A, %B} {d.day}" + (" · today" if today else ""))
        hours = usually(ctx, staff_id, d)
        if hours:
            st.caption(hours)
        if d in off:
            st.markdown(f"<div class='rb-cell rb-off'>{html.escape(off[d])}</div>", unsafe_allow_html=True)
        todays = both[both["start"].dt.date == d].sort_values(["start", "title"]) if not both.empty else both
        for n, ev in enumerate(todays.to_dict("records")):
            when = "All day" if ev["all_day"] else rules.fmt_range(ev["start"], ev["end"])
            draft = planning.is_draft(ev)
            dropped = ev["event_id"] in gone_ids
            status = ("Can't make it · " if dropped else "✎ Draft · " if draft else
                      ("" if ev["status"] == "confirmed" else f"{ui.status_text(ev['status'])} · "))
            if not dropped and ui.changes(ctx, ev):  # a published Roundup plan changed it lately (never a draft's)
                status += f"{ui.CHANGED_LABEL} · "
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
            _answer_row(ctx, ev, staff_id, f"my-a-{key}", now, state, away=away_from(ev, spans))
    if days[-1] < last:
        st.caption(f"Nothing else on the shared calendars through {last:%a %b} {last.day}.")


def usually(ctx: ui.Context, staff_id: str, d: date) -> str:
    """The hours the person said they can work on `d` (their weekly hours, or a week they sent for a set period;
    planning.hours_on), in words that can't be read as hours worked: "Usually available 9:00 AM–5:00 PM". ""
    with nothing on file, or none that day."""
    spans = [rules.fmt_range(datetime.combine(d, a), datetime.combine(d, b))
             for a, b in planning.hours_on(ctx.plans, staff_id, d) or () if a and b]
    return ui.keep_together("Usually available " + ", ".join(spans)) if spans else ""


def week_hours(ctx: ui.Context, staff_id: str, first: date) -> tuple[date, float, int]:
    """(Monday, hours, days working) for the week `first` falls in, Monday to Sunday whatever day the page opens
    on: every booking the person is on that week (rules.staff_daily_hours: merged, setup and takedown time
    included), a spot they picked up in Roundup too (planning.on_it: it never lists them in `staff`). The day
    panel's week line counts the same way (assistant.week_hours, which this is)."""
    return assistant.week_hours(ctx.snap.events, staff_id, first)


def _summary(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date,
             words: str = "these two weeks") -> None:
    week, hours, days = week_hours(ctx, staff_id, first)
    v = ctx.violations
    v = v[~v["severity"].isin(rules.QUIET)] if not v.empty else v  # allowed or "not a problem": nothing to do
    probs = v[v["event_ids"].apply(lambda e: bool(set(e) & set(events["event_id"])))] if not v.empty and not events.empty \
        else v.iloc[0:0]
    probs = probs[(~probs["rule_id"].isin(rules.STAFF_RULES)) | (probs["subject"] == ctx.staff_name(staff_id))] \
        if not probs.empty else probs
    c1, c2, c3 = st.columns(3)
    c1.metric(f"Hours, week of {week:%b} {week.day}", f"{hours:.1f}",
              help="Monday to Sunday: everything this person is on that week, setup and takedown time included.")
    c2.metric("Days working that week", days)
    c3.metric("Conflicts and checks", len(probs),
              help=f"On anything this person is booked on {words}. See them on the Conflicts page.")


def _weekly_hours(ctx: ui.Context, staff_id: str, on: date) -> None:
    pat = planning.pattern_text(ctx.plans, staff_id, on)
    if not pat:
        st.caption("No weekly hours on file yet. Until there are, Roundup doesn't judge when this person is available.")
    else:
        # A list whose words wrap in the narrow side column (a canvas table cut them off there).
        st.markdown(ui._kv([(wd, ui.keep_together(pat.get(i, "Off"))) for i, wd in enumerate(assign.WEEKDAYS)]),
                    unsafe_allow_html=True)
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
    if not staff_id:  # a planner's picker, still empty
        with head:
            page_help.title(PAGE, "My schedule", shown="Someone's schedule")
        st.info(PICK, icon=":material/person_search:")
        return
    day = ui.current_day(ctx)
    span = st.session_state.setdefault(SPAN_KEY, TWO_WEEKS)  # "Show", below: read first, it sets the dates
    span = span if span in SPANS else TWO_WEEKS
    first, last = shown_range(day, span)
    if ui.role_plans(ctx.view.role):
        keep_address(staff_id, day, span)
    with head:
        page_help.title(PAGE, "My schedule", shown=f"{name}'s schedule" if ctx.view.role not in PERSONAL else "")
    step = SPANS[span]
    for key, words in zip(("my_prev", "my_next"), STEP_NAMES.get(span, ())):
        ui.name_button(key, words)  # the arrows' spoken names follow "Show" (ui.BUTTON_NAMES has two weeks)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="my_toolbar"):
        st.button("Today", key="my_today", on_click=ui.set_day, args=(ui.today(ctx),))
        st.button("", key="my_prev", on_click=ui.shift_day, args=(-step,), icon=":material/chevron_left:")
        st.button("", key="my_next", on_click=ui.shift_day, args=(step,), icon=":material/chevron_right:")
        st.markdown(f"**{ui.keep_together(range_words(first, last))}**")
        st.segmented_control("Show", list(SPANS), key=SPAN_KEY, required=True, label_visibility="collapsed")
    events = mine(ctx, staff_id, first, last)
    _summary(ctx, events, staff_id, first, span_words(span))
    # On a phone, or with extra-large text, the side column goes under the days: beside them it's too narrow
    # for its words and the time-off form's dates.
    stacked = ui.is_phone() or ui.text_scale() >= 1.5
    main, side = (st.container(), st.container()) if stacked else st.columns([2.1, 1], gap="large")
    with main:
        ui.section("Day by day")
        if answer.can_answer(ctx, staff_id):
            planner = "the volunteer team" if staff_id in ctx.volunteer_ids else "your program manager"
            st.caption(f"Confirm each shift so {planner} knows you'll be there. Can't make one? Say so here, "
                       "no need to say why." if ctx.view.staff_id == staff_id else
                       "Mark a shift confirmed, or can't make it, for someone who phoned in.")
            _confirm_all(ctx, events, staff_id, first, last)
        _agenda(ctx, events, staff_id, first, last, gone=given_up(ctx, staff_id, first, last))
        if not events.empty:
            st.download_button(
                "Add these to my calendar (.ics)",
                to_ics(events, f"{C.APP_NAME} – {name}", roster=ctx.roster, plans=ctx.plans).encode("utf-8"),
                file_name=f"roundup-my-schedule-{first:%Y%m%d}.ics", mime="text/calendar", key="my_ics",
                on_click="ignore", icon=":material/download:",
                help="Opens in Outlook, Google Calendar or a phone. It's a copy: download it again after changes.")
            st.caption(f"A copy of {span_words(span)}, not a live feed: download it again when the schedule changes.")
    with side:
        ui.section("Weekly hours")
        _weekly_hours(ctx, staff_id, first)
        own = ctx.view.role in PERSONAL and ctx.view.staff_id == staff_id
        if own and ui.PAGES.get("my-availability") is not None:
            st.page_link(ui.PAGES["my-availability"], label="Send my availability", icon=":material/event_available:")
        elif ctx.can("availability") and assign.decides(ctx, staff_id):
            with st.expander("Change weekly hours", icon=":material/schedule:"):
                assign.hours_form(ctx, staff_id, "my-h", first)
        elif ctx.can("availability"):  # the store refuses it too (store.decides_for)
            st.caption("Not in My programs: Leadership or their own program manager changes their weekly hours.")
        ui.section("Time off")
        off = time_off_list(ctx, staff_id, first, first + timedelta(days=60))
        if off.empty:
            st.caption("No time off in Outlook or Roundup in the next 60 days.")
        else:
            st.markdown(ui._kv([(r["Day"], ui.keep_together(off_words(r))) for r in off.to_dict("records")]),
                        unsafe_allow_html=True)
        if ctx.can("availability") or own:
            with st.expander("Add time off" if assign.time_off_at_once(ctx, staff_id) else "Ask for time off",
                             icon=":material/event_busy:"):
                assign.time_off_form(ctx, staff_id, "my-o", first)
        ui.section("Waiting for approval")
        assign.pending_list(ctx, {staff_id}, key="my-pend")
        if not (ctx.can("availability") or own):
            st.caption(f"Viewing as {ctx.view.role}: staff send their own availability and ask for time off; "
                       "program managers approve them on Team availability.")
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)
