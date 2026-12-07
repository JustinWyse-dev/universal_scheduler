"""Staff & hours: weekly hours scheduled on the shared calendars, with rule flags and open hours."""
from __future__ import annotations

from datetime import timedelta

import altair as alt
import pandas as pd
import streamlit as st

from .. import config as C
from .. import rules, ui


def _week_label(wk, complete: set) -> str:
    end = wk + timedelta(days=6)
    tag = "" if wk in complete else " (partial: snapshot edge)"
    return f"Week of {wk:%b} {wk.day} – {end:%b} {end.day}{tag}"


def render(ctx: ui.Context) -> None:
    st.title("Staff & hours")
    st.markdown("<div class='rb-banner' role='note'><strong>ⓘ Hours scheduled on shared calendars.</strong> "
                "Not timesheets or payroll. Hours = calendar time plus setup/takedown buffers, overlapping events "
                "counted once. Time off and manager-on-duty entries don't count.</div>", unsafe_allow_html=True)
    events = ctx.snap.events
    weeks = rules.staffed_weeks(events)
    if not weeks:
        st.info("No one appears on the shared calendars in this snapshot.")
        return
    complete = set(rules.snapshot_weeks(events, ctx.snap.window))
    default_wk = rules.week_start(ctx.default_day)
    c = st.columns([2, 2, 2])
    wk = c[0].selectbox("Week", weeks, index=weeks.index(default_wk) if default_wk in weeks else 0,
                        format_func=lambda w: _week_label(w, complete), key="staff_week")
    staff = ctx.snap.staff
    if ctx.view.role == "Program manager" and ctx.view.department:
        staff = staff[staff["department"] == ctx.view.department]
    elif ctx.view.role == "Staff member" and ctx.view.staff_id:
        staff = staff[staff["staff_id"] == ctx.view.staff_id]
    depts = c[1].multiselect("Department", sorted(staff["department"].unique()), key="staff_dept")
    roles = c[2].multiselect("Role", sorted(staff["role"].unique()), key="staff_role")
    if depts:
        staff = staff[staff["department"].isin(depts)]
    if roles:
        staff = staff[staff["role"].isin(roles)]
    summary = rules.staff_week_summary(events, staff, [wk])
    if summary.empty:
        st.info("No staff match these filters.")
        return
    if wk not in complete:
        st.warning("This week is cut off by the edge of the snapshot, so hours and days off are incomplete and "
                   "aren't checked against the rules.")
        summary["flags"] = [[] for _ in range(len(summary))]
    summary = summary.sort_values(["hours"], ascending=False)
    idle = summary[summary["hours"] <= 0]
    show_idle = st.toggle(f"Include people with nothing scheduled this week ({len(idle)})", value=False,
                          key="staff_idle", help="They may work from calendars Roundup doesn't read, so their "
                          "'open hours' aren't real availability.")
    if not show_idle:
        summary = summary[summary["hours"] > 0]
    if summary.empty:
        st.info("Nobody on the shared calendars has time scheduled this week.")
        return
    flagged = summary[summary["flags"].apply(len) > 0]
    m = st.columns(4)
    m[0].metric("People", len(summary))
    m[1].metric("Scheduled hours", f"{summary['hours'].sum():.0f} h")
    m[2].metric("Flagged", len(flagged), help="Over 41 h (or their own max), fewer than 2 days off, or a program "
                "specialist outside 30–40 h")
    open_h = summary["open_hours"].dropna()
    m[3].metric("Open hours (hourly staff)", f"{open_h[open_h > 0].sum():.0f} h",
                help="Hours left before each hourly person's weekly limit")

    table = pd.DataFrame({
        "Name": summary["name"], "Role": summary["role"], "Department": summary["department"],
        "Pay": summary["hourly"].map({True: "Hourly", False: "Salaried / volunteer"}),
        "Hours": summary["hours"], "Limit": summary["limit"], "Open hours": summary["open_hours"],
        "Days worked": summary["days_worked"], "Days off": summary["days_off"],
        "Flags": summary["flags"].apply(lambda f: "⚠ " + "; ".join(f) if f else ""),
    })
    st.dataframe(table, hide_index=True, column_config={
        "Hours": st.column_config.ProgressColumn("Hours", min_value=0, max_value=60, format="%.1f h"),
        "Limit": st.column_config.NumberColumn(format="%.0f h"),
        "Open hours": st.column_config.NumberColumn(format="%.1f h"),
        "Flags": st.column_config.TextColumn(width="large")})

    chart_df = summary[summary["hours"] > 0].copy()
    if not chart_df.empty:
        chart_df["Status"] = chart_df["flags"].apply(lambda f: "Flagged" if f else "OK")
        chart_df["label"] = chart_df.apply(lambda r: f"{r['hours']:.1f} h" + (" ⚠" if r["flags"] else ""), axis=1)
        chart_df = chart_df.drop(columns=["flags", "week_start"])
        base = alt.Chart(chart_df).encode(
            y=alt.Y("name:N", sort="-x", title=None),
            tooltip=[alt.Tooltip("name:N", title="Name"), alt.Tooltip("role:N", title="Role"),
                     alt.Tooltip("hours:Q", title="Hours", format=".1f"),
                     alt.Tooltip("days_worked:Q", title="Days worked")])
        bars = base.mark_bar(cornerRadiusEnd=3).encode(
            x=alt.X("hours:Q", title="Hours scheduled this week"),
            color=alt.Color("Status:N", scale=alt.Scale(domain=["OK", "Flagged"], range=[C.NAVY, C.ORANGE]),
                            legend=alt.Legend(title=None, orient="top")))
        labels = base.mark_text(align="left", dx=4, color=C.INK).encode(
            x="hours:Q", text=alt.Text("label:N"))
        limit = alt.Chart(pd.DataFrame({"x": [C.HOURLY_MAX_WEEKLY_HOURS], "t": [f"{C.HOURLY_MAX_WEEKLY_HOURS} h max (hourly)"]}))
        rule = limit.mark_rule(color=C.GREY, strokeDash=[4, 3]).encode(x="x:Q")
        rule_text = limit.mark_text(align="left", dx=4, dy=-6, color=C.GREY).encode(x="x:Q", text="t:N", y=alt.value(0))
        chart = alt.layer(bars, labels, rule, rule_text).properties(
            height=max(160, 22 * len(chart_df)),
            title=alt.TitleParams("Hours by person", subtitle="Bars marked ⚠ break a staffing rule", anchor="start"))
        st.altair_chart(chart, width="stretch")

    st.markdown("### One person's week")
    names = dict(zip(summary["staff_id"], summary["name"]))
    default = ctx.view.staff_id if ctx.view.staff_id in names else next(iter(names))
    sid = st.selectbox("Person", list(names), index=list(names).index(default), format_func=names.get,
                       key="staff_person")
    mine = ui.in_range(ctx.snap.events, wk, wk + timedelta(days=6))
    mine = mine[mine["staff"].apply(lambda s: sid in s)].sort_values("start")
    if mine.empty:
        st.caption("Nothing on the shared calendars for this person this week.")
    else:
        ui.event_expanders(mine, ctx, key="staffweek")
        ui.downloads(mine, ctx, f"{sid}-week", key="staffweek")
    st.download_button("Download hours table (CSV)", table.to_csv(index=False).encode("utf-8"),
                       file_name=f"roundup-hours-{wk:%Y%m%d}.csv", mime="text/csv", key="hours_csv",
                       on_click="ignore")
