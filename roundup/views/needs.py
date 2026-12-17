"""Open needs: everything that still needs an instructor, staff, volunteers or a horse, and who's free.

Staff asked to spot unstaffed programs and offer help, and managers to re-staff fast when someone
calls out. Each need has one button that opens it and, for staffing, one that lists who could cover
it: people already at work and free first, then people who'd be adding hours, each with what they
have just before and after. A program manager can assign someone from there: it becomes a draft
in Roundup (Assignments page), never a change to the calendar or system that owns the booking. Or
offer it: it goes to the top of each person's Home with one button to pick it up, and the first to
confirm gets it (views/offer.py). Volunteer spots can be offered to the volunteers free then.

The Volunteers tab is the volunteer team's view (it opens first for them): every lesson and program that
still needs volunteers in the next two weeks, how short each is and how soon, counted and never named.
"""
from __future__ import annotations

import html
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import calendars, catalog, icons, offers
from .. import config as C
from .. import needs as needs_mod
from .. import rules, ui
from .. import store as rstore
from . import offer

PAGE = "needs"
RANGES = {"The day": 0, "Next 7 days": 6, "Next 14 days": 13}
STAFFING = ("instructor", "staff")
NEED_KEYS = ("event_id", "title", "start", "end", "program_code", "kind", "count")


def _cover(need: dict) -> None:
    st.session_state["needs_cover"] = need


def _close_cover() -> None:
    st.session_state.pop("needs_cover", None)


def _offer_section(ctx: ui.Context, need: dict) -> None:
    ev = ctx.by_id.get(need["event_id"])
    kind = need.get("kind") or "staff"
    if ev is None or not rstore.can_offer(ctx.view.role, kind):
        return
    ui.section("Offer it to people")
    offer.offer_form(ctx, ev, kind, int(need.get("count") or 1), key=f"offer-{ui.wkey(need['event_id'], kind)}")


@st.dialog("Who could cover", width="large", on_dismiss=_close_cover)
def _cover_dialog(ctx: ui.Context, need: dict) -> None:
    start, end = pd.Timestamp(need["start"]), pd.Timestamp(need["end"])
    ui.subsection(f"{need['title']} · {start:%a %b} {start.day}, {rules.fmt_range(start, end)}")
    code = need.get("program_code") or ""
    free = needs_mod.who_is_free(ctx.snap.events, ctx.snap.staff, start, end, code, ctx.plans)
    ev = ctx.by_id.get(need["event_id"])
    no = offers.decliners(ev, ctx.plans) if ev is not None else set()
    free = free[~free["staff_id"].isin(no)] if not free.empty and no else free  # never who said they can't
    _free_table(free, f"cover-{need['event_id']}", code, ctx.can("assignments"), ctx.levels)
    _offer_section(ctx, need)
    if ctx.can("assignments"):
        from . import assign
        ui.section("Assign someone")
        assign.assign_form(ctx, need["event_id"], "staff", key=f"cover-asg-{need['event_id']}")


@st.dialog("Offer to volunteers", width="large", on_dismiss=_close_cover)
def _volunteer_dialog(ctx: ui.Context, need: dict) -> None:
    start, end = pd.Timestamp(need["start"]), pd.Timestamp(need["end"])
    n = int(need.get("count") or 1)
    ui.subsection(f"{need['title']} · {start:%a %b} {start.day}, {rules.fmt_range(start, end)}")
    st.caption(f"{ui.plural(n, 'more volunteer')} needed. Volunteers free then (nothing else on, no time off) can "
               "be asked here; HandsOn Connect stays the place volunteers sign up for everything else.")
    _offer_section(ctx, need)


def _offer_from_address(ctx: ui.Context) -> None:
    """?offer=<event id> (the "Offer this shift" link in an event's details) opens its offer pop-up once."""
    want = st.query_params.get("offer")
    if not want:
        return
    del st.query_params["offer"]
    ev = ctx.by_id.get(want)
    kinds = [(k, n) for k, n in offers.offerable(ev) if rstore.can_offer(ctx.view.role, k)] if ev is not None else []
    if kinds:
        st.session_state["needs_cover"] = {"event_id": ev["event_id"], "title": ev["title"], "start": ev["start"],
                                           "end": ev["end"], "program_code": offers.code_of(ev),
                                           "kind": kinds[0][0], "count": kinds[0][1]}


def _free_table(free: pd.DataFrame, key: str, code: str = "", can_assign: bool = False,
                levels: dict | None = None) -> None:
    who = f"who can teach {C.PROGRAMS[code]['name']}" if code in C.PROGRAMS else "on staff"
    if free.empty:
        st.markdown(f"<div class='rb-attn'>No one {html.escape(who)} is free then without breaking a staff rule "
                    "(hours, days off, or another booking).</div>", unsafe_allow_html=True)
        return
    at_work = int((free["status"] == needs_mod.AT_WORK).sum())
    st.caption(f"{ui.plural(len(free), 'person', 'people')} {who} {'is' if len(free) == 1 else 'are'} free "
               f"then; {at_work} already at work. Ask them first: it adds no hours. Volunteers aren't listed: the "
               "volunteer team finds volunteer cover in HandsOn Connect. "
               + ("Assign and publish below puts them on everyone's Home and the TV board at once (or save it "
                  "as a draft to publish later); it doesn't change Outlook or Salesforce."
                  if can_assign else "Program managers can assign someone in Roundup; Outlook and Salesforce "
                                     "change only in those systems."))
    if not free["usual"].astype(bool).any():
        free = free.drop(columns=["usual"])
    if levels:
        free = free.assign(level=free["staff_id"].map(lambda sid: levels.get(sid, "")))
    table = free.rename(columns={"name": "Name", "role": "Role", "department": "Department", "status": "Status",
                                 "usual": "Weekly hours", "level": "Level",
                                 "hours_this_week": "Hours this week", "before": "Just before",
                                 "after": "Just after"}).drop(columns=["staff_id"])
    st.dataframe(table, hide_index=True, key=key, column_config={
        "Hours this week": st.column_config.NumberColumn(format="%.1f h"),
        "Just before": st.column_config.TextColumn(width="medium"),
        "Just after": st.column_config.TextColumn(width="medium")})


def _need_row(ctx: ui.Context, need: dict, i: int) -> None:
    k = needs_mod.KINDS[need["kind"]]
    start, end = need["start"], need["end"]
    when = "all day" if (end - start) >= pd.Timedelta(hours=14) else rules.fmt_range(start, end)
    cal = ctx.event(need["event_id"])
    chip = ui.cal_chip(cal["cal"]) if cal is not None and cal.get("cal") else ""
    c1, c2, c3 = st.columns([6, 1.3, 1.6], vertical_alignment="center", gap="small")
    waiting = offers.asked(ctx.plans, need["event_id"], need["kind"])
    offered = f" · Offered to {ui.plural(len(waiting), 'person', 'people')}, waiting" if waiting else ""
    c1.markdown(f"<div class='rb-attn{'' if need['kind'] in STAFFING else ' rb-attn-check'}'>"
                f"<span class='rb-kind'>{icons.icon(k['icon'])} {html.escape(k['head'])}:</span> "
                f"{html.escape(need['title'])} · {html.escape(when)} {chip}"
                f"<span class='rb-fix'>{html.escape(need['detail'] + offered)}</span></div>", unsafe_allow_html=True)
    key = ui.wkey("need-d", need["event_id"], need["kind"], i)
    c2.button("Details", key=key, type="tertiary", icon=":material/open_in_new:",
              on_click=ui.open_details, args=([need["event_id"]], PAGE, need["title"]))
    ui.name_button(key, f"Details: {need['title']}")
    # The need's own kind and count go along, so an instructor need is offered as one.
    args = ({k2: need[k2] for k2 in NEED_KEYS},)
    if need["kind"] in STAFFING:
        key = ui.wkey("need-c", need["event_id"], i)
        c3.button("Who could cover", key=key, type="tertiary", icon=":material/person_search:",
                  on_click=_cover, args=args)
        ui.name_button(key, f"Who could cover: {need['title']}")
    elif need["kind"] == "volunteers" and rstore.can_offer(ctx.view.role, "volunteers"):
        key = ui.wkey("need-o", need["event_id"], i)
        c3.button("Offer this shift", key=key, type="tertiary", icon=":material/campaign:", on_click=_cover, args=args)
        ui.name_button(key, f"Offer this shift to volunteers: {need['title']}")


def _needs_tab(ctx: ui.Context, day: date) -> None:
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="needs_filters"):
        span = st.segmented_control("Show", list(RANGES), default="Next 7 days", key="needs_span",
                                    help="Starting from the day picked at the top.") or "Next 7 days"
        kinds = st.pills("Kinds of need", [needs_mod.KINDS[k]["head"] for k in needs_mod.KINDS],
                         selection_mode="multi", default=[needs_mod.KINDS[k]["head"] for k in needs_mod.KINDS],
                         key="needs_kinds")
    shown = ui.program_choice(ctx, "needs_dept", help="Staff looking for somewhere to help can see every program.",
                              width=round(360 * ui.text_scale()))
    last = day + timedelta(days=RANGES[span])
    events = ctx.fold_ski(ui.in_range(ctx.snap.events, day, last))
    if shown is not None:
        events = events[events["department"].isin(shown)]
    found = needs_mod.open_needs(events, day, last)
    want = {k for k, v in needs_mod.KINDS.items() if v["head"] in (kinds or [])}
    found = found[found["kind"].isin(want)] if not found.empty else found
    counts = needs_mod.counts(found)
    pills = [f'<span class="rb-stat{" rb-stat-alert" if n and k in STAFFING else ""}">'
             f'{icons.icon(needs_mod.KINDS[k]["icon"])}<b>{n}</b> {html.escape(needs_mod.KINDS[k]["one" if n == 1 else "many"])}'
             f'</span>' for k, n in counts.items() if k in want]
    st.markdown(f'<div class="rb-stats">{"".join(pills)}</div>', unsafe_allow_html=True)
    if found.empty:
        st.markdown("<div class='rb-ok'>✔︎ Nothing open in this range: every program has its instructor, staff, "
                    "volunteers and horses.</div>", unsafe_allow_html=True)
        return
    today = ui.today(ctx)
    for d, grp in found.groupby("date", sort=True):
        n = grp["event_id"].nunique()
        is_today = " rb-is-today" if d == today else ""
        st.markdown(f"<div class='rb-agenda-day{is_today}'>{d:%A, %B} {d.day}"
                    f"{' · today' if d == today else ''} <span class='rb-muted'>· {ui.plural(n, 'booking')}</span></div>",
                    unsafe_allow_html=True)
        for i, need in enumerate(grp.to_dict("records")):
            _need_row(ctx, need, i)


def _default_time(ctx: ui.Context, day: date) -> time:
    if day == ui.today(ctx) and ctx.snap.mode == "real":
        from .. import data
        now = data.mountain_now()
        for b in C.BLOCK_SETS["rec"]:
            if b["kind"] == "program" and b["start"] >= now.time():
                return b["start"]
    return C.BLOCK_SETS["rec"][0]["start"]


def _free_tab(ctx: ui.Context, day: date) -> None:
    st.caption("Someone called out? Pick the time and the program: Roundup lists who could take it without "
               "breaking a staff rule (hours, days off, or another booking).")
    blocks = [b for b in C.BLOCK_SETS["rec"] if b["kind"] != "lunch"]
    labels = [b["label"] for b in blocks] + ["Another time"]
    default = _default_time(ctx, day)
    idx = next((i for i, b in enumerate(blocks) if b["start"] == default), 0)
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="free_filters"):
        pick = st.selectbox("Time block", labels, index=idx, key="free_block")
        codes = ["Any program", *C.PROGRAMS]
        code = st.selectbox("Program", codes, key="free_code",
                            format_func=lambda c: c if c == "Any program" else f"{C.PROGRAMS[c]['name']} ({c})")
    if pick == "Another time":
        c1, c2 = st.columns(2)
        t1 = c1.time_input("From", value=time(9, 0), key="free_from", step=900)
        t2 = c2.time_input("To", value=time(11, 0), key="free_to", step=900)
    else:
        b = blocks[labels.index(pick)]
        t1, t2 = b["start"], b["end"]
    if t2 <= t1:
        st.warning("The end time is before the start time.")
        return
    start, end = pd.Timestamp(datetime.combine(day, t1)), pd.Timestamp(datetime.combine(day, t2))
    free = needs_mod.who_is_free(ctx.snap.events, ctx.snap.staff, start, end, "" if code == "Any program" else code,
                                 ctx.plans)
    ui.subsection(f"Free {day:%a %b} {day.day}, {rules.fmt_range(start, end)}")
    _free_table(free, "free-now", "" if code == "Any program" else code, levels=ctx.levels)


def _days_out(d: date, today: date) -> str:
    n = (d - today).days
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days" if n > 1 else f"{-n} days ago"


def _volunteers_tab(ctx: ui.Context, day: date) -> None:
    """Every lesson and program that still needs volunteers in the next two weeks, soonest first."""
    today = ui.today(ctx)
    first = max(day, today)
    last = first + timedelta(days=13)
    soon = int(catalog.setting("volunteer_unfilled", "days_out", 3))
    found = needs_mod.open_needs(ctx.fold_ski(ui.in_range(ctx.snap.events, first, last)), first, last)
    found = found[found["kind"] == "volunteers"] if not found.empty else found
    if found.empty:
        st.markdown(f"<div class='rb-ok'>✔︎ No lesson or program needs volunteers from {first:%a %b} {first.day} "
                    f"to {last:%a %b} {last.day}.</div>", unsafe_allow_html=True)
        return
    found = found.sort_values(["date", "start"])
    near = found[found["date"] <= today + timedelta(days=soon)]
    st.markdown("<div class='rb-stats'>"
                + f"<span class='rb-stat'><b>{found['event_id'].nunique()}</b> "
                  f"{'booking needs' if found['event_id'].nunique() == 1 else 'bookings need'} volunteers</span>"
                + f"<span class='rb-stat'><b>{int(found['count'].sum())}</b> "
                  f"{'spot' if int(found['count'].sum()) == 1 else 'spots'} to fill</span>"
                + f"<span class='rb-stat{' rb-stat-alert' if len(near) else ''}'><b>{len(near)}</b> within "
                  f"{soon} days</span></div>", unsafe_allow_html=True)
    table = pd.DataFrame({
        "Day": [f"{d:%a %b} {d.day}" for d in found["date"]],
        "Time": [rules.fmt_range(s, e) for s, e in zip(found["start"], found["end"])],
        "What": found["title"],
        "Program": found["department"],
        "Spots to fill": found["count"],
        "How soon": [("⚠︎ " if d <= today + timedelta(days=soon) else "") + _days_out(d, today) for d in found["date"]]})
    ui.event_table(table, list(found["event_id"]), "needs-vol", PAGE, width="stretch",
                   hint=f"Tick a row to open it. Within {soon} days it also shows as a check on Conflicts. Volunteers "
                        "are counted from the program's notes, the session sheet and HandsOn Connect; never named.")
    if rstore.can_offer(ctx.view.role, "volunteers"):
        # Offer a spot to the volunteers free then: it goes to the top of their Home ("Pick it up").
        rows = found.drop_duplicates("event_id").to_dict("records")
        labels = {r["event_id"]: f"{r['title']} · {r['date']:%a %b} {r['date'].day}, {rules.fmt_range(r['start'], r['end'])}"
                  for r in rows}
        with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="needs_vol_offer"):
            pick = st.selectbox("Offer a spot to volunteers", list(labels), format_func=labels.get, key="needs_vol_pick",
                                width=round(420 * ui.text_scale()))
            need = next((r for r in rows if r["event_id"] == pick), None)
            st.button("Offer this shift", key="needs_vol_go", icon=":material/campaign:", disabled=need is None,
                      on_click=_cover, args=({k2: need[k2] for k2 in NEED_KEYS},) if need else ())
        ui.name_button("needs_vol_go", "Offer the spot picked to volunteers")
    if ui.PAGES.get("prepare") is not None:
        st.page_link(ui.PAGES["prepare"], label="Make the HandsOn Connect file for these (Prepare files)",
                     icon=":material/upload_file:")


def _picked() -> None:
    if st.session_state.get("needs_pick"):
        ui.set_day(st.session_state["needs_pick"])


def render(ctx: ui.Context) -> None:
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    if st.session_state.get("needs_pick") != day:
        st.session_state["needs_pick"] = day
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="needs_toolbar"):
        st.button("Today", key="needs_today", on_click=ui.set_day, args=(today,), help=f"Go to {today:%A, %B} {today.day}")
        st.button("", key="needs_prev", on_click=ui.shift_day, args=(-1,), icon=":material/chevron_left:",
                  help="Previous day")
        st.button("", key="needs_next", on_click=ui.shift_day, args=(1,), icon=":material/chevron_right:",
                  help="Next day")
        with st.container(key="needs_title", width="stretch"):
            st.markdown(f"<h1>Open needs · {day:%A, %B} {day.day}</h1>", unsafe_allow_html=True, anchors=False)
        st.date_input("Go to a day", value=None, key="needs_pick", on_change=_picked, format="MM/DD/YYYY",
                      label_visibility="collapsed", width=round(180 * ui.text_scale()))
    tabs = ["What needs people", "Who's free", "Volunteers"]
    # The volunteer team's own view opens first for them (and for anyone coming from Home's To do with
    # ?tab=volunteers); the labels never change, so a tab is always found where it was.
    first = ("Volunteers" if ctx.view.role == "Volunteer team" or st.query_params.get("tab") == "volunteers"
             else tabs[0])
    need_tab, free_tab, vol_tab = st.tabs(tabs, default=first)
    with need_tab:
        _needs_tab(ctx, day)
    with free_tab:
        _free_tab(ctx, day)
    with vol_tab:
        _volunteers_tab(ctx, day)
    ui.keep_day_in_address(day)
    _offer_from_address(ctx)
    need = st.session_state.get("needs_cover")
    if need:
        (_volunteer_dialog if need.get("kind") == "volunteers" else _cover_dialog)(ctx, need)
    ui.show_details(ctx, PAGE)
