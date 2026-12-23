"""Sales: spots there is room to sell, classes to push, groups to follow up and past groups to invite back.

Everything comes from the snapshot (roundup/sales.py does the sums). Nothing here changes Salesforce:
it says where the room is and who to call.
"""
from __future__ import annotations

from datetime import timedelta

import pandas as pd
import streamlit as st

from .. import catalog
from .. import config as C
from .. import data
from .. import help as page_help
from .. import rules, sales, ui
from . import availability

PAGE = "sales"
TEAM_PROGRAMS = ("Competition",)  # team training joined for a season, not sold by the day (TO CONFIRM)
_STATUS = {"Open": "✔︎ Open", "Request only": "? Request", "Blocked": "✖ Blocked"}


@st.cache_data(show_spinner=False, max_entries=4)
def _history(mode: str, stamp: float) -> pd.DataFrame:
    return data.load_group_history(mode)


def _when(ts: pd.Timestamp) -> str:
    return f"{ts:%a %b} {ts.day} · {rules.fmt_time(ts)}"


def _day(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{ts:%a %b} {ts.day}"


def _look_further() -> None:
    st.session_state["sales_days"] = max(C.SALES_LOOK_AHEAD_DAYS)


def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, "Sales")
    st.caption("Where there's room to sell, what to push and which groups to call. From the Salesforce offerings "
               "and group bookings in the snapshot; nothing here changes Salesforce.")
    today = ui.today(ctx)
    start = availability._now(ctx)  # what has already started can't be sold
    top = st.columns([3, 2], vertical_alignment="bottom")
    days = top[0].segmented_control("Look ahead", C.SALES_LOOK_AHEAD_DAYS, default=14, key="sales_days",
                                    format_func=lambda d: f"Next {d} days", required=True) or 14
    teams = top[1].toggle("Include team programs", key="sales_teams",
                          help="Competition team training is joined for a season, not sold by the day, so it's left "
                               "out of open spots and classes to push unless this is on.")
    end = pd.Timestamp(today) + timedelta(days=days)
    events = ctx.snap.events  # every team's: sales looks at all of it, whatever "View as" says
    offerings = sales.upcoming_offerings(events, start, end)
    if not teams:
        offerings = offerings[~offerings["program"].isin(TEAM_PROGRAMS)]
    spots = sales.open_spots(offerings)
    classes = sales.by_class(offerings)
    follow = sales.group_followups(events, start)
    history = _history(ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode))
    leads = sales.group_leads(history, events, today)

    soon = spots[spots["start"] < pd.Timestamp(today) + timedelta(days=C.SALES_LAST_MINUTE_DAYS)]
    m = st.columns(4)
    m[0].metric("Open spots", int(spots["spots_remaining"].sum()),
                help=f"Spots left in {ui.plural(len(spots), 'Salesforce session')} in the next {days} days")
    m[1].metric("Last-minute spots", int(soon["spots_remaining"].sum()),
                help=f"Spots left in the next {ui.plural(C.SALES_LAST_MINUTE_DAYS, 'day')}: worth a quick push")
    m[2].metric("Groups to follow up", len(follow), help="Group bookings ahead whose Salesforce stage needs a step")
    m[3].metric("Past groups to invite back", len(leads) if not history.empty else "—",
                help="Groups from the last two years with nothing booked now" if not history.empty
                else "Past group bookings aren't in the snapshot yet")

    # The lists take the full width so their columns show without scrolling sideways.
    _open_spots(ctx, spots, days)
    left, right = st.columns([3, 2], gap="large") if not ui.is_phone() else (st.container(), st.container())
    with left:
        _classes(classes)
    with right:
        _where(offerings)
    _followups(follow)
    _leads(history, leads, events, today)
    _group_times(ctx, today, days, start)
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)


def _open_spots(ctx: ui.Context, spots: pd.DataFrame, days: int) -> None:
    ui.section("Open spots")
    if spots.empty:
        today = ui.today(ctx)
        # upcoming_offerings keeps starts before today + days, so the last day looked at is the day before.
        page_help.empty(f"No open spots from {page_help.dates(today, today + timedelta(days=days - 1))}.",
                        "Every Salesforce session then is full, or none is on. Look further ahead for room to sell.")
        if days < max(C.SALES_LOOK_AHEAD_DAYS):
            st.button(f"Look {max(C.SALES_LOOK_AHEAD_DAYS)} days ahead", key="sales_further", on_click=_look_further,
                      icon=":material/date_range:")
        return
    programs = sorted(spots["program"].replace("", pd.NA).dropna().unique())
    picked = st.pills("Programs", programs, selection_mode="multi", key="sales_progs",
                      help="Pick programs to narrow the list; none picked shows all") or programs
    shown = spots[spots["program"].isin(picked) | (spots["program"] == "")]
    soon = pd.Timestamp(ui.today(ctx)) + timedelta(days=C.SALES_LAST_MINUTE_DAYS)
    table = pd.DataFrame({
        "When": shown["start"].apply(_when),
        "Spots left": shown["spots_remaining"].astype(int),
        "Class": shown["title"],
        "Booked": [f"{int(b)} of {int(c)}" for b, c in zip(shown["booked"].fillna(0), shown["capacity"].fillna(0))],
        "Soon": ["Last-minute" if s < soon else "" for s in shown["start"]],
        "Program": shown["program"],
    })
    ui.event_table(table, shown["event_id"], key="sales_spots", page=PAGE, headings=shown["title"],
                   height=min(390, 38 + 35 * len(table)), column_config={
                       "Spots left": st.column_config.NumberColumn("Spots left", width="small"),
                       "Class": st.column_config.TextColumn("Class", width="large"),
                       "Booked": st.column_config.TextColumn("Booked", width="small"),
                   })
    ui.downloads(shown, ctx, "open-spots", "sales_spots")


def _classes(classes: pd.DataFrame) -> None:
    ui.section("Classes to push")
    if classes.empty:
        st.info("No Salesforce sessions in this period.")
        return
    st.caption(f":material/campaign: **Push**: under {C.SALES_PUSH_BELOW:.0%} booked with room left. "
               ":material/add_circle: **Add a session**: a waitlist, or most sessions full. "
               ":material/check_circle: **On track**: the rest.")
    table = pd.DataFrame({
        "Advice": classes["advice"],
        "Spots left": classes["left"],
        "Booked": classes["fill"],
        "Class": classes["title"],
        "Sessions": classes["sessions"],
        "Waitlisted": classes["waitlisted"],
        "Next open": classes["next_open"].apply(lambda t: _day(t) if pd.notna(t) else "Full"),
    })
    ui.event_table(table, classes["event_ids"], key="sales_classes", page=PAGE, headings=classes["title"],
                   hint="Tick a row to see its sessions.", height=min(390, 38 + 35 * len(table)), column_config={
                       "Spots left": st.column_config.NumberColumn("Spots left", width="small"),
                       "Booked": st.column_config.ProgressColumn("Booked", min_value=0, max_value=1, format="percent",
                                                                 width="small",
                                                                 help="Share of the spots in the period that are taken"),
                       "Class": st.column_config.TextColumn("Class", width="medium"),
                       "Waitlisted": st.column_config.NumberColumn("Waitlisted", help="People on a waitlist"),
                   })


def _where(offerings: pd.DataFrame) -> None:
    ui.section("Where the room is")
    st.caption("Spots left in every class, by weekday: the half days to advertise.")
    st.dataframe(sales.room_by_half_day(offerings), hide_index=True, column_config={
        "Morning": st.column_config.NumberColumn("Morning spots"),
        "Afternoon": st.column_config.NumberColumn("Afternoon spots"),
    })


def _followups(follow: pd.DataFrame) -> None:
    ui.section("Groups to follow up")
    if follow.empty:
        st.info("No group booking ahead is waiting on a step from sales.")
        return
    table = pd.DataFrame({
        "Date": follow["start"].apply(_day),
        "Group": follow["group_name"],
        "Stage": follow["stage"],
        "Next step": follow["step"],
        "People": follow["booked"].apply(lambda n: f"about {int(n)}" if pd.notna(n) else ""),
        "Program": follow["program"],
    })
    ui.event_table(table, follow["event_id"], key="sales_follow", page=PAGE, headings=follow["group_name"],
                   height=min(390, 38 + 35 * len(table)), column_config={
                       "Group": st.column_config.TextColumn("Group", width="medium"),
                       "Next step": st.column_config.TextColumn("Next step", width="large"),
                   })
    st.caption("The stage is the Salesforce opportunity's. Next steps are suggestions, to be confirmed with the "
               "group reservations team.")


def _leads(history: pd.DataFrame, leads: pd.DataFrame, events: pd.DataFrame, today) -> None:
    ui.section("Past groups to invite back")
    if history.empty:
        st.info("Past group bookings aren't in the snapshot yet. Run /refresh-data in Claude Code to pull them: "
                "two years of Salesforce group bookings (the organization, date, program and group size; no "
                "revenue, contacts or participants).")
        return
    back, total = sales.returning(history, events, today)
    st.caption(f"{back} of {ui.plural(total, 'group')} from the last {C.SALES_LEAD_YEARS} years "
               f"{'has' if back == 1 else 'have'} something booked again. These haven't, likeliest first. "
               "Groups are matched by name.")
    if leads.empty:
        st.success("Every past group has something booked.")
        return
    table = pd.DataFrame({
        "Group": leads["group_name"],
        "Why now": leads["why"],
        "Usually": leads["programs"],
        "Usual size": leads["usual_size"],
        "Last came": leads["last_visit"].apply(lambda t: f"{_day(t)}, {pd.Timestamp(t).year}"),
        "Visits": leads["visits"],
    })
    st.dataframe(table, hide_index=True, height=min(390, 38 + 35 * len(table)), column_config={
        "Group": st.column_config.TextColumn("Group", width="medium"),
        "Why now": st.column_config.TextColumn("Why now", width="medium"),
        "Usually": st.column_config.TextColumn("Usually books", width="medium"),
        "Usual size": st.column_config.NumberColumn("Usual size", help="Middle group size over their visits"),
        "Visits": st.column_config.NumberColumn("Visits", help=f"Days they came in the last {C.SALES_LEAD_YEARS} years"),
    })
    st.download_button("Download CSV", table.to_csv(index=False).encode("utf-8"), file_name="roundup-invite-back.csv",
                       mime="text/csv", key="sales_leads_csv", on_click="ignore")


def _group_times(ctx: ui.Context, today, days: int, now: pd.Timestamp) -> None:
    ui.section("Open times for groups")
    st.caption("Time blocks where a new group could go: staff, rooms and equipment checked the same way as on "
               "Booking. It only suggests times; nothing is booked.")
    codes = list(C.PROGRAMS)
    c = st.columns([2, 1, 1])
    code = c[0].selectbox("Program", codes, index=codes.index("IC") if "IC" in codes else 0, key="sales_gt_prog",
                          format_func=lambda k: f"{C.PROGRAMS[k]['name']} ({k})")
    size = c[1].number_input("Group size", min_value=1, max_value=200, value=10, step=1, key="sales_gt_size")
    support = c[2].selectbox("Support level", C.SUPPORT_LEVELS, index=min(1, len(C.SUPPORT_LEVELS) - 1),
                             key="sales_gt_support")
    lo, hi = ui.covered_dates(ctx)
    first, last = max(today, lo), min(today + timedelta(days=days - 1), hi)
    if first > last:
        st.info("The snapshot doesn't cover these days.")
        return
    key, snap, plans = availability._schedule(ctx)  # Roundup's plans in, as on Booking
    found = availability._find(ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode), key, first, last, code, int(size),
                               support, "day group", catalog.overrides_key(), _snap=snap, _plans=plans)
    if not found.empty:
        found = found[found["start"] >= now]  # a block that has already started can't be offered
    if found.empty:
        st.info(f"{C.PROGRAMS[code]['name']} has no time blocks to offer in these days (season or weekdays).")
        return
    if season := availability._out_of_season(code, found["date"]):
        st.info(ui.keep_together(f"{season} Pick another program."))
        return
    n_open = int((found["status"] == "Open").sum())
    grid = found.assign(Day=found["date"].apply(_day), cell=found["status"].map(_STATUS))
    order = list(dict.fromkeys(grid["block"]))
    pivot = grid.pivot_table(index=["date", "Day"], columns="block", values="cell", aggfunc="first").reset_index()
    pivot = pivot.sort_values("date").drop(columns="date")[["Day", *[b for b in order if b in pivot.columns]]]
    st.caption(f"{ui.plural(n_open, 'open block')} for {C.PROGRAMS[code]['name']} in these days. ✔︎ open, "
               "? only on request, ✖ blocked: Booking → Find a time says why.")
    st.dataframe(pivot.fillna(""), hide_index=True, height=min(520, 38 + 35 * len(pivot)))
    if "availability" in ui.PAGES:
        st.page_link(ui.PAGES["availability"], label="Plan a group on Booking", icon=":material/event_available:")
