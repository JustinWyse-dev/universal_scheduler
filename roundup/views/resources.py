"""Vehicles & rooms: a timeline of vehicles and rooms, with anything double-booked highlighted."""
from __future__ import annotations

from datetime import timedelta

import altair as alt
import pandas as pd
import streamlit as st

from .. import config as C
from .. import rules, ui

_TYPE_LABELS = {"vehicle": "Vehicles", "room": "Bookable rooms", "lodge room": "Lodge rooms",
                "area": "Shared areas", "horse": "Horses", "bike fleet": "Bike fleets"}
CLASH = "⚠ Double-booked"


def _bookings(events: pd.DataFrame, resources: pd.DataFrame, types: list[str]) -> pd.DataFrame:
    res = resources[resources["resource_type"].isin(types)]
    lookup = rules.resource_lookup(res)
    names = dict(zip(res["resource_id"], res["name"]))
    kinds = dict(zip(res["resource_id"], res["resource_type"]))
    rows = []
    for ev in rules.active(events).to_dict("records"):
        for rid in rules.event_resource_ids(ev, lookup):
            rows.append({"resource_id": rid, "Resource": names[rid], "Type": _TYPE_LABELS.get(kinds[rid], kinds[rid]),
                         "start": ev["start"], "end": ev["end"], "Event": ev["title"], "event_id": ev["event_id"],
                         "Status": ui.status_text(ev["status"]), "Department": ev["department"],
                         "When": ui.when_text(pd.Series(ev))})
    return pd.DataFrame(rows)


def render(ctx: ui.Context) -> None:
    st.title("Vehicles & rooms")
    st.caption("Vehicles, bookable rooms and lodge rooms take one booking at a time: two at once means it is "
               "double-booked. Shared areas (The Hub, Observation Room…) can hold several groups. Horses and bike "
               "fleets appear once real data exists.")
    c = st.columns([2, 3])
    with c[0]:
        first, last = ui.date_range_input("Dates", ctx, default_days=7, key="res_dates")
    present = [t for t in _TYPE_LABELS if t in set(ctx.snap.resources["resource_type"])]
    types = c[1].multiselect("Show", present, default=[t for t in ("vehicle", "room", "lodge room") if t in present],
                             format_func=_TYPE_LABELS.get, key="res_types")
    if not types:
        st.info("Pick at least one thing to show.")
        return
    events = ui.in_range(ctx.events, first, last)
    book = _bookings(events, ctx.snap.resources, types)

    v = ctx.violations
    res_v = v[v["rule_id"].isin(rules.RESOURCE_RULES)] if not v.empty else v
    res_v = res_v[~res_v["key"].isin(ui.dismissed())] if not res_v.empty else res_v
    res_v = res_v[(res_v["date"] >= first) & (res_v["date"] <= last)] if not res_v.empty else res_v
    clash_pairs = {(s, e) for s, ids in zip(res_v["subject"], res_v["event_ids"]) for e in ids} if not res_v.empty else set()

    m = st.columns(3)
    m[0].metric("Vehicles & rooms in use", book["resource_id"].nunique() if not book.empty else 0)
    m[1].metric("Bookings", len(book))
    m[2].metric("Double-booked", len(res_v), help="Times a vehicle or room has two bookings at once")
    if book.empty:
        st.info("Nothing is booked for these in this range and view.")
        return
    book["Booking"] = book.apply(lambda r: CLASH if (r["Resource"], r["event_id"]) in clash_pairs
                                 or (r["resource_id"], r["event_id"]) in clash_pairs else "OK", axis=1)
    lo, hi = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    book["s"] = book["start"].clip(lower=lo)
    book["e"] = book["end"].clip(upper=hi)

    chart = alt.Chart(book).mark_bar(cornerRadius=3, height=alt.RelativeBandSize(0.7)).encode(
        x=alt.X("s:T", title=None, scale=alt.Scale(domain=[lo.isoformat(), hi.isoformat()]),
                axis=alt.Axis(format="%a %b %d", labelAngle=0, tickCount="day")),
        x2="e:T",
        y=alt.Y("Resource:N", title=None, sort=alt.SortField("Type"),
                axis=alt.Axis(labelLimit=240, labelOverlap=False)),
        color=alt.Color("Booking:N", scale=alt.Scale(domain=["OK", CLASH], range=[C.NAVY, C.ORANGE]),
                        legend=alt.Legend(title=None, orient="top")),
        strokeDash=alt.condition(alt.datum.Booking == "OK", alt.value([1, 0]), alt.value([4, 2])),
        # White edges keep back-to-back bookings in one row visibly separate.
        stroke=alt.condition(alt.datum.Booking == "OK", alt.value("#FFFFFF"), alt.value(C.INK)),
        strokeWidth=alt.condition(alt.datum.Booking == "OK", alt.value(1), alt.value(2)),
        tooltip=["Resource:N", "Event:N", "When:N", "Status:N", "Department:N", "Booking:N"],
    ).properties(height=alt.Step(28),
                 title=alt.TitleParams("Bookings by vehicle and room",
                                       subtitle="Orange with a dashed outline = double-booked", anchor="start"))
    st.altair_chart(chart, width="stretch")

    st.markdown("### Double-booked")
    if res_v.empty:
        st.success("✔ No vehicle, room or lodge room is double-booked in this range.")
    for row in res_v.to_dict("records"):
        with st.container(border=True):
            st.markdown(f"<div class='rb-alert'><strong>⚠ {row['rule']}</strong> · {row['message']}</div>",
                        unsafe_allow_html=True)
            if row["recommendation"]:
                st.markdown(f"**Suggested:** {ui._md(row['recommendation'])}")
            for eid in row["event_ids"]:
                ev = ctx.event(eid)
                if ev is not None and ev["web_link"]:
                    st.link_button(f"Open “{ev['title'][:40]}”", ev["web_link"], key=ui.wkey("res-src", row["key"], eid))

    with st.expander("All bookings in this range (table)"):
        st.dataframe(book[["Resource", "Type", "When", "Event", "Status", "Department", "Booking"]]
                     .sort_values(["Type", "Resource"]), hide_index=True)
    with st.expander("Every vehicle and room Roundup knows about"):
        st.dataframe(ctx.snap.resources.assign(resource_type=ctx.snap.resources["resource_type"].map(
            lambda t: _TYPE_LABELS.get(t, t))).rename(columns={"resource_id": "ID", "name": "Name",
                                                              "resource_type": "Type", "location": "Location",
                                                              "source": "From"}), hide_index=True)
