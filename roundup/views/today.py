"""Today: what's happening by location and time block, who's working, MOD, vehicles and rooms."""
from __future__ import annotations

import html
from datetime import timedelta

import pandas as pd
import streamlit as st

from .. import config as C
from .. import rules, ui

_LOCATION_ORDER = [*C.LOCATIONS, "Offsite", ""]


def _block_for(ev) -> str:
    if ev["all_day"]:
        return "All day"
    for b in C.REC_BLOCKS:
        if rules.overlaps(ev["start"].time(), ev["end"].time(), b["start"], b["end"]) and ev["start"].time() < b["end"]:
            return b["label"]
    return "Other times"


def _by_location(day_events: pd.DataFrame, ctx: ui.Context) -> None:
    shown = day_events[~day_events["event_type"].isin(["MOD", "time off", "vehicle"])]
    if shown.empty:
        st.info("Nothing scheduled in this view for this day.")
        return
    locs = sorted(shown["location"].replace("", "Location not given").unique(),
                  key=lambda l: (_LOCATION_ORDER.index(l) if l in _LOCATION_ORDER else 50, l))
    block_order = ["All day", *[b["label"] for b in C.REC_BLOCKS], "Other times"]
    for loc in locs:
        rows = shown[shown["location"].replace("", "Location not given") == loc]
        with st.container(border=True):
            st.markdown(f"#### {html.escape(loc)} <span class='rb-muted'>· {len(rows)}</span>", unsafe_allow_html=True)
            groups = rows.assign(block=rows.apply(_block_for, axis=1))
            for block in block_order:
                part = groups[groups["block"] == block].sort_values("start")
                if part.empty:
                    continue
                left, right = st.columns([1, 5])
                left.markdown(f"**{html.escape(block)}**")
                right.markdown("".join(ui.event_line(e, ctx) for e in part.to_dict("records")), unsafe_allow_html=True)


def _working(day, ctx: ui.Context, events: pd.DataFrame) -> None:
    day_all = ui.on_day(rules.active(events), day)
    work = rules._work(day_all)
    work = work[work["start"].dt.date == day]
    if work.empty:
        st.info("No one is on the shared calendars for this day in this view.")
    else:
        hours = rules.staff_daily_hours(day_all)
        hours = hours[hours["date"] == day].set_index("staff_id")["hours"].to_dict() if not hours.empty else {}
        staff = ctx.snap.staff.set_index("staff_id")
        rows = []
        for sid, grp in work.groupby("staff_id"):
            person = staff.loc[sid] if sid in staff.index else None
            rows.append({
                "Name": ctx.staff_name(sid),
                "Role": person["role"] if person is not None else "",
                "Department": person["department"] if person is not None else "",
                "First": rules.fmt_time(grp["start"].min()), "Last": rules.fmt_time(grp["end"].max()),
                "Hours": round(hours.get(sid, 0.0), 2),
                "On": "; ".join(dict.fromkeys(grp.sort_values("start")["title"])),
            })
        st.dataframe(pd.DataFrame(rows).sort_values(["Department", "Name"]), hide_index=True,
                     column_config={"Hours": st.column_config.NumberColumn(format="%.2f h"),
                                    "On": st.column_config.TextColumn("Scheduled on", width="large")})
    off = rules.explode_staff(day_all)
    off = off[off["event_type"] == "time off"]
    if not off.empty:
        st.markdown("**Time off:** " + ", ".join(sorted({ctx.staff_name(s) for s in off["staff_id"]})))


def _resources(day_events: pd.DataFrame) -> None:
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Vehicles")
        rows = [{"Vehicle": v, "When": ui.when_text(pd.Series(e)).split(" · ", 1)[-1], "For": e["title"],
                 "Status": ui.status_text(e["status"])}
                for e in day_events.to_dict("records") for v in e["vehicles"]]
        if rows:
            st.dataframe(pd.DataFrame(rows).sort_values("Vehicle"), hide_index=True)
        else:
            st.caption("No vehicles booked.")
    with c2:
        st.markdown("#### Rooms")
        rows = [{"Room": r, "When": ui.when_text(pd.Series(e)).split(" · ", 1)[-1], "For": e["title"],
                 "Status": ui.status_text(e["status"])}
                for e in day_events.to_dict("records") for r in e["rooms"]]
        if rows:
            st.dataframe(pd.DataFrame(rows).sort_values("Room"), hide_index=True)
        else:
            st.caption("No rooms booked.")


def render(ctx: ui.Context) -> None:
    st.title("Today")
    c1, c2 = st.columns([1, 3])
    day = c1.date_input("Day", value=ctx.default_day, key="today_day", format="MM/DD/YYYY",
                        help="Defaults to today, or the nearest day the snapshot covers.")
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b %d} – {ctx.last_day:%b %d, %Y}; this day may be incomplete.")
    events = ctx.events
    day_events = ui.on_day(events, day).sort_values(["all_day", "start"], ascending=[False, True])
    live = rules.active(day_events)
    programs = live[live["event_type"].isin(C.PROGRAM_EVENT_TYPES)]
    pending = live[live["status"].isin(["hold", "request", "draft"])]
    conflicts = ui.active_violations(ctx)
    conflicts_today = conflicts[conflicts["date"] == day] if not conflicts.empty else conflicts
    working = rules._work(live)
    working = working[working["start"].dt.date == day]["staff_id"].nunique() if not working.empty else 0

    m = st.columns(5)
    m[0].metric("Programs", len(programs), help="Sessions, lessons, offerings, groups and camps")
    m[1].metric("Groups", int(live["event_type"].isin(C.GROUP_EVENT_TYPES).sum()))
    m[2].metric("People working", working, help="People on the shared calendars that day")
    m[3].metric("Pending", len(pending), help="Holds, requests and drafts")
    m[4].metric("Conflicts", len(conflicts_today), help="Rule conflicts that day (see the Conflicts page)")

    mod = ui.on_day(ctx.snap.events, day)
    mod = mod[mod["event_type"] == "MOD"]
    if not mod.empty:
        names = "; ".join(t.replace("MOD:", "").strip() for t in mod["title"])
        st.markdown(f"**Manager on duty:** {ui._md(names)}")
    else:
        st.caption("No manager on duty listed for this day.")

    if not conflicts_today.empty:
        with st.container(border=True):
            st.markdown(f"**⚠ {len(conflicts_today)} conflict(s) today**")
            for v in conflicts_today.head(5).to_dict("records"):
                st.markdown(f"<div class='rb-alert'>{html.escape(v['message'])}</div>", unsafe_allow_html=True)
            if len(conflicts_today) > 5:
                st.caption("More on the Conflicts page.")

    tabs = st.tabs(["By location", "Who's working", "Vehicles & rooms", "All events"])
    with tabs[0]:
        _by_location(day_events, ctx)
    with tabs[1]:
        _working(day, ctx, events)
    with tabs[2]:
        _resources(live)
    with tabs[3]:
        ui.event_expanders(day_events, ctx, key="today")
        ui.downloads(day_events, ctx, f"today-{day:%Y%m%d}", key="today")
    nxt = day + timedelta(days=1)
    upcoming = rules.active(ui.on_day(events, nxt))
    st.caption(f"Tomorrow ({nxt:%a %b} {nxt.day}): {len(upcoming)} events in this view.")
