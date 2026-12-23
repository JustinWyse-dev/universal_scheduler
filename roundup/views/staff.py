"""Staff & hours: weekly hours scheduled on the shared calendars, with rule flags and open hours.

Staff only. Volunteers are never listed here (no name, hours or pay): one line counts those with time on the
shared calendars in the week picked."""
from __future__ import annotations

from datetime import timedelta
from functools import partial

import pandas as pd
import streamlit as st

from .. import help as page_help
from .. import config as C
from .. import privacy, rules, theme, ui
from .. import store as rstore
from . import assign

PAGE = "staff"


def _week_label(wk, complete: set) -> str:
    """"Dec 14 – 20" or "Dec 28 – Jan 3" under the label Week: short enough for the picker at extra-large
    text. A week the data doesn't cover whole is "(partial)" (the picker's help says why)."""
    end = wk + timedelta(days=6)
    last = f"{end.day}" if end.month == wk.month else f"{end:%b} {end.day}"
    return f"{wk:%b} {wk.day} – {last}" + ("" if wk in complete else " (partial)")


def _clear_filters() -> None:
    st.session_state["staff_dept"] = []
    st.session_state["staff_role"] = []


def _show_everyone() -> None:
    st.session_state["staff_idle"] = True


def _answer(summary: pd.DataFrame, checked: bool, wk) -> str:
    """The answer under "Who is over their hours?": who is flagged in the week picked, by name."""
    week = _week_words(wk)
    if not checked:
        return page_help.answer(f"{week[0].upper()}{week[1:]} runs past the edge of the data, so nobody's hours "
                                "are checked.", ok=False)
    flagged = summary[summary["flags"].apply(len) > 0]
    if flagged.empty:
        return page_help.answer(f"Nobody in {week}: everyone is within their hours and has their days off.",
                                ok=True)
    names = list(flagged["name"])
    shown = names[:3] + ([f"{len(names) - 3} more"] if len(names) > 3 else [])
    who = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]
    return page_help.answer(f"{who} {'is' if len(names) == 1 else 'are'} flagged in {week}; the table below says "
                            "why.", ok=False)


def _week_words(wk) -> str:
    return f"the week of {wk:%b} {wk.day}"


def _volunteers_line(n: int, wk) -> str:
    """The one line about volunteers: counted, never named."""
    return (f"Volunteers aren't listed here. {n} {'has' if n == 1 else 'have'} time on the shared calendars in "
            f"{_week_words(wk)}.")


def _nobody(ctx: ui.Context, wk, filtered: bool) -> None:
    """Nobody to list: the page's own filters, or My programs (which these filters can't undo)."""
    if filtered:
        page_help.empty(f"Nobody matches these filters in {_week_words(wk)}.",
                        "Clear the Department and Role filters to see everyone.")
        st.button("Clear filters", key="staff_clear", on_click=_clear_filters, icon=":material/filter_alt_off:")
    elif ctx.view.programs:
        page_help.empty(f"Nobody on the shared calendars works in {ui.programs_phrase(ctx.view.programs)} in "
                        f"{_week_words(wk)}.",
                        "Pick other programs under My programs in the sidebar, or clear it to see every program.")
    else:
        page_help.empty(f"Nobody is on the shared calendars in {_week_words(wk)}.", "Pick another week.")


def _open_person(key: str, ids: list[str]) -> None:
    """A row ticked in the hours table (its on_select callback): that person's week opens under the chart, and
    the table starts fresh (a new key) so the next tick works too. A callback, so the tick is one run."""
    picked = st.session_state.get(key) or {}
    try:
        rows = list(picked["selection"]["rows"])
    except (KeyError, TypeError):
        rows = []
    if rows and 0 <= rows[0] < len(ids):
        st.session_state["staff_person"] = ids[rows[0]]
        ui.bump("staffhours")


def render(ctx: ui.Context) -> None:
    _hours_page(ctx)
    _privacy_section(ctx)


# What staff see of their co-workers on Home (owner answer 3, Dec 22, 2026: every name for now, with settings program
# managers can use for privacy). Only for a role with the "privacy" right: program managers and Leadership.
PRIVACY_PROGRAM = "privacy_program"
PRIVACY_DONE = "privacy"
NEVER_SHOWN = ("Hours, availability, levels and time off are never shown to staff; volunteers' names follow their "
               "own rule.")


def _privacy_key(program: str, setting: str) -> str:
    return f"privacy_{program}_{setting}"


def _set_privacy(db, role: str, program: str, setting: str, mine: list[str]) -> None:
    """A toggle's callback: save what it now says for this program, and say so in place (one run, no toast)."""
    on = bool(st.session_state.get(_privacy_key(program, setting)))
    try:
        db.set_privacy(role, program, setting, on, mine=mine)
    except (rstore.NotAllowed, ValueError) as e:
        assign.note(str(e), PRIVACY_DONE, ok=False)
        return
    assign.note(f"{privacy.SETTINGS[setting]}: {'on' if on else 'off'} for {program}.", PRIVACY_DONE)


def _privacy_section(ctx: ui.Context) -> None:
    """'What your staff see': for one program, a toggle per privacy setting (both on unless a program manager or
    Leadership turned one off). Each change is saved at once, for everyone, in Roundup's own store."""
    if not ctx.can("privacy") or ctx.store is None:
        return
    depts = [d for d in C.DEPARTMENTS if d != C.UNASSIGNED]
    mine = [d for d in ctx.view.programs if d in depts]
    # A program manager changes My programs (every program when none are picked); Leadership any program.
    options = mine or depts
    ui.section("What your staff see")
    if st.session_state.get(PRIVACY_PROGRAM) not in options:
        st.session_state.pop(PRIVACY_PROGRAM, None)
    program = st.selectbox("Program", options, key=PRIVACY_PROGRAM,
                           help="Whose settings to change: My programs first.")
    now = privacy.settings_of(ctx.plans, program)
    for setting, words in privacy.SETTINGS.items():
        key = _privacy_key(program, setting)
        st.session_state[key] = now[setting]  # what the store says, also after someone else changed it
        st.toggle(words, key=key, on_change=_set_privacy,
                  args=(ctx.store, ctx.view.role, program, setting, list(ctx.view.programs)),
                  help=f"On: names show. Off: counted instead, as in 3 others working in {program} today.")
    assign.show_done(PRIVACY_DONE)
    st.caption(privacy.REACH)
    st.caption(assign.mode_note(ctx))
    st.caption(NEVER_SHOWN)


def _hours_page(ctx: ui.Context) -> None:
    page_help.title(PAGE, "Staff & hours")
    answer = st.container()  # filled once the week is known, so the answer sits under the question
    st.markdown("<div class='rb-banner' role='note'><strong>ⓘ Hours scheduled on shared calendars.</strong> "
                "Not timesheets or payroll. Hours = calendar time plus setup/takedown buffers, overlapping events "
                "counted once. Time off and manager-on-duty entries don't count.</div>", unsafe_allow_html=True)
    events = ctx.snap.events
    weeks = rules.staffed_weeks(events)
    if not weeks:
        first, last = ui.covered_dates(ctx)
        page_help.empty(f"Nobody is on the shared calendars from {page_help.dates(first, last)}.",
                        "The calendars may not have been read yet: About the data shows when each one was.")
        if "health" in ui.PAGES:
            st.page_link(ui.PAGES["health"], label="About the data", icon=":material/info:")
        return
    complete = set(rules.snapshot_weeks(events, ctx.snap.window))
    default_wk = rules.week_start(ctx.default_day)
    c = st.columns([3, 2, 2])
    wk = c[0].selectbox("Week", weeks, index=weeks.index(default_wk) if default_wk in weeks else 0,
                        format_func=lambda w: _week_label(w, complete), key="staff_week",
                        help="Monday to Sunday. A week marked partial runs past the edge of the data, so its hours "
                             "aren't complete and aren't checked.")
    staff = ctx.snap.staff
    if ctx.view.programs:
        staff = staff[staff["department"].isin(ctx.view.programs)]
    elif ctx.view.role == "Staff member" and ctx.view.staff_id:
        staff = staff[staff["staff_id"] == ctx.view.staff_id]
    # Staff only: volunteers are left out of the filters, the answer, the table, the chart, the person picker and
    # the CSV, and counted in one line instead.
    vols, staff = staff[staff["role"] == "volunteer"], staff[staff["role"] != "volunteer"]
    depts = c[1].multiselect("Department", sorted(staff["department"].unique()), key="staff_dept")
    roles = c[2].multiselect("Role", sorted(staff["role"].unique()), key="staff_role")
    if depts:
        staff = staff[staff["department"].isin(depts)]
        vols = vols[vols["department"].isin(depts)]
    if roles:
        staff = staff[staff["role"].isin(roles)]
        vols = vols.iloc[0:0]  # the Role filter picks staff roles
    # One pass over the week for both; then the volunteers are only counted.
    summary = rules.staff_week_summary(events, pd.concat([staff, vols]) if not vols.empty else staff, [wk])
    if not summary.empty:
        is_vol = summary["role"] == "volunteer"
        n_vols = int((is_vol & (summary["hours"] > 0)).sum())
        summary = summary[~is_vol].reset_index(drop=True)
        if n_vols:
            st.caption(_volunteers_line(n_vols, wk))
    if summary.empty:
        _nobody(ctx, wk, bool(depts or roles))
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
        page_help.empty(f"Nobody has time on the shared calendars in {_week_words(wk)}.",
                        "Show everyone, including people with nothing scheduled, or pick another week.")
        st.button("Show everyone", key="staff_everyone", on_click=_show_everyone, icon=":material/group:")
        return
    answer.markdown(_answer(summary, wk in complete, wk), unsafe_allow_html=True)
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
        "Name": summary["name"], "Role": summary["role"],
        **({"Level": summary["staff_id"].map(lambda sid: ctx.levels.get(sid, ""))} if ctx.levels else {}),
        "Department": summary["department"],
        "Pay": summary["hourly"].map({True: "Hourly", False: "Salaried"}),
        "Hours": summary["hours"], "Limit": summary["limit"], "Open hours": summary["open_hours"],
        "Days worked": summary["days_worked"], "Days off": summary["days_off"],
        "Flags": summary["flags"].apply(lambda f: "⚠︎ " + "; ".join(f) if f else ""),
    })
    key = f"staff-hours-{ui.nonce('staffhours')}"
    # A ticked row opens that person's week in the click's own run (a callback; st.dataframe takes no args=).
    st.dataframe(table, hide_index=True, on_select=partial(_open_person, key, list(summary["staff_id"])),
                 selection_mode="single-row", key=key, column_config={
        "Hours": st.column_config.ProgressColumn("Hours", min_value=0, max_value=60, format="%.1f h"),
        "Limit": st.column_config.NumberColumn(format="%.0f h"),
        "Open hours": st.column_config.NumberColumn(format="%.1f h"),
        "Flags": st.column_config.TextColumn(width="large")})
    st.caption("Tick a row to see that person's week under the chart.")

    chart_df = summary[summary["hours"] > 0].copy()
    # The table above already has every number; the chart is a picture of it, left out when lists are chosen.
    if not chart_df.empty and not ui.use_lists():
        import altair as alt  # loaded when a chart is drawn, not with the app (it takes about a second)
        k, p = ui.text_scale(), ui.pal()
        chart_df["Status"] = chart_df["flags"].apply(lambda f: "Flagged" if f else "OK")
        chart_df["label"] = chart_df.apply(lambda r: f"{r['hours']:.1f} h" + (" ⚠︎" if r["flags"] else ""), axis=1)
        chart_df = chart_df.drop(columns=["flags", "week_start"])
        base = alt.Chart(chart_df).encode(
            # "max" survives the layers being merged ("-x" doesn't), so the busiest person is on top.
            y=alt.Y("name:N", sort=alt.EncodingSortField("hours", op="max", order="descending"), title=None,
                    axis=alt.Axis(labelOverlap=False, labelLimit=round(200 * k))),
            tooltip=[alt.Tooltip("name:N", title="Name"), alt.Tooltip("role:N", title="Role"),
                     alt.Tooltip("hours:Q", title="Hours", format=".1f"),
                     alt.Tooltip("days_worked:Q", title="Days worked")])
        flagged_color = theme.conflict_colors(ui.is_dark(), ui.settings().contrast)["border"]  # a conflict, never orange
        bars = base.mark_bar(cornerRadiusEnd=3).encode(
            x=alt.X("hours:Q", title="Hours scheduled this week"),
            color=alt.Color("Status:N", scale=alt.Scale(domain=["OK", "Flagged"], range=[p["heading"], flagged_color]),
                            legend=alt.Legend(title=None, orient="top")))
        labels = base.mark_text(align="left", dx=4, color=p["ink"], fontSize=round(11 * k)).encode(
            x="hours:Q", text=alt.Text("label:N"))
        most = rules.hourly_max()  # 41 unless changed on Conflicts > Rules
        limit = alt.Chart(pd.DataFrame({"x": [most], "t": [f"{most} h max (hourly)"]}))
        rule = limit.mark_rule(color=p["muted"], strokeDash=[4, 3]).encode(x="x:Q")
        rule_text = limit.mark_text(align="left", dx=4, dy=-6, color=p["muted"], fontSize=round(11 * k)).encode(
            x="x:Q", text="t:N", y=alt.value(0))
        chart = ui.style_chart(alt.layer(bars, labels, rule, rule_text).properties(
            # A fixed row height (not a fixed chart height) so every name has room and none is hidden.
            height=alt.Step(round(24 * k)),
            title=alt.TitleParams("Hours by person", subtitle="Bars marked ⚠︎ break a staffing rule", anchor="start")))
        n_flag = int((chart_df["Status"] == "Flagged").sum())
        st.altair_chart(chart, width="stretch",
                        alt=f"Bar chart: hours scheduled this week for {len(chart_df)} "
                            f"{'person' if len(chart_df) == 1 else 'people'}, most first; {n_flag} flagged for a "
                            "staffing rule. The table above has the same hours.")

    ui.section("One person's week")
    names = dict(zip(summary["staff_id"], summary["name"]))
    if st.session_state.get("staff_person") not in names:
        st.session_state["staff_person"] = ctx.view.staff_id if ctx.view.staff_id in names else next(iter(names))
    sid = st.selectbox("Person", list(names), format_func=names.get, key="staff_person")
    mine = ui.in_range(ctx.snap.events, wk, wk + timedelta(days=6))
    mine = mine[mine["staff"].apply(lambda s: sid in s)].sort_values("start")
    if mine.empty:
        st.caption("Nothing on the shared calendars for this person this week.")
    else:
        # One heading per day: the same shift on two days would otherwise read the same.
        for d, day_events in mine.groupby(mine["start"].dt.date, sort=True):
            ui.subsection(f"{d:%A, %B} {d.day}")
            ui.event_expanders(day_events, ctx, key="staffweek")
        ui.downloads(mine, ctx, f"{sid}-week", key="staffweek")
    st.download_button("Download hours table (CSV)", table.to_csv(index=False).encode("utf-8"),
                       file_name=f"roundup-hours-{wk:%Y%m%d}.csv", mime="text/csv", key="hours_csv",
                       on_click="ignore")
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)  # the Needs attention strip opens its lists here too
