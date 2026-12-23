"""Vehicles & rooms: a timeline of vehicles and rooms, with anything double-booked highlighted, and the shared
equipment pools (adaptive bikes, fat tire bikes) against what the programs on at once need."""
from __future__ import annotations

import html
from datetime import timedelta

import pandas as pd
import streamlit as st

from .. import catalog
from .. import help as page_help
from .. import rules, theme, ui

_TYPE_LABELS = {"vehicle": "Vehicles", "room": "Bookable rooms", "lodge room": "Lodge rooms",
                "area": "Shared areas", "horse": "Horses", "bike fleet": "Bike fleets"}
CLASH = "⚠︎ Double-booked"
# A closure ("CLOSED - MPR2: floor refinishing") is never one side of a double-booking: its bar says the room is
# closed, and a booking in the room then says so (rule room_closed).
CLOSED = "Closed"
IN_CLOSED = "⚠︎ In a closed room"
PAGE = "resources"
# A vehicle, room or horse with two bookings at once. Other resource hits (a booking in a closed room, bike sharing,
# the equipment pools, the arena's horse limit, lodge turnovers) are things to check, never called double-bookings.
DOUBLE_BOOKED = ("vehicle_double_booked", "room_double_booked", "horse_double_booked")
# Hits about the one vehicle, room or horse they name, so Show finds them by that thing's own kind.
NAMES_ITS_PLACE = (*DOUBLE_BOOKED, "room_closed")
# The kind of thing (a Show choice) each resource rule is about. A double-booking (or a booking in a closed room) is
# about the vehicle, room or horse it names (a room may be a lodge room or a shared area); the others name a place or
# a pool that isn't one ("Lodge", the Indoor Arena, "Fat tire bikes"), so the rule says. Every rules.RESOURCE_RULES
# id is here (tests).
RULE_TYPES = {"vehicle_double_booked": "vehicle", "room_double_booked": "room", "horse_double_booked": "horse",
              "room_closed": "room", "lodge_turnover": "lodge room", "arena_horse_limit": "horse",
              "horse_unavailable": "horse", "horse_work_limit": "horse", "bike_sharing": "bike fleet",
              "equipment_pool": "bike fleet"}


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
                         "When": ui.when_text(pd.Series(ev)), "closure": ev["event_type"] == rules.CLOSURE})
    return pd.DataFrame(rows)


def _default_types(present: list[str]) -> list[str]:
    return [t for t in ("vehicle", "room", "lodge room") if t in present]


def _show_defaults(present: list[str]) -> None:
    st.session_state["res_types"] = _default_types(present)


def _four_weeks(first, hi):
    """The last day "Look 4 weeks ahead" shows."""
    return min(hi, first + timedelta(days=27))


def _look_further(first, hi) -> None:
    st.session_state["res_dates"] = (first, _four_weeks(first, hi))


def split_hits(hits: pd.DataFrame, resources: pd.DataFrame, types: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(double-bookings, other things to check) among the resource hits, for what Show picks. A double-booking
    (and a booking in a closed room) is about the vehicle, room or horse it names; any other hit about what its
    rule concerns (RULE_TYPES: a
    lodge turnover is about lodge rooms, the arena's limit and a horse's days about horses, bike sharing and
    the equipment pools about bike fleets). A hit about a kind of thing Show leaves out is left out too."""
    if hits.empty:
        return hits, hits
    named = {**dict(zip(resources["resource_id"], resources["resource_type"])),
             **dict(zip(resources["name"], resources["resource_type"]))}
    double = hits["rule_id"].isin(DOUBLE_BOOKED)
    about = [(named.get(subject) if rule in NAMES_ITS_PLACE else None) or RULE_TYPES.get(rule)
             for rule, subject in zip(hits["rule_id"], hits["subject"])]
    # A rule Roundup doesn't know the kind of yet is never hidden.
    shown = pd.Series([kind is None or kind in types for kind in about], index=hits.index, dtype=bool)
    return hits[shown & double], hits[shown & ~double]


def listed_on_conflicts(hits: pd.DataFrame, scoped: pd.DataFrame) -> int:
    """How many of these hits the role's own Conflicts page lists (ui.Context.scoped_violations): for
    every role but Leadership, only its own."""
    if hits.empty or scoped.empty:
        return 0
    return int(hits["key"].isin(set(scoped["key"])).sum())


def _answer(n_total: int, n_used: int, n_double: int, n_check: int, first, last, below: bool = True,
            lists: bool = False) -> str:
    """The answer under "Is it free?": how many are free the whole time, and what is double-booked or worth a
    check. below: the page lists them under it (else they're on Conflicts); lists: bookings are a table."""
    free = n_total - n_used
    span = f"{'on' if first == last else 'from'} {page_help.dates(first, last)}"
    rest = "times not listed below are free" if lists else "a gap in its row below is free time"
    text = (f"{free} of {n_total} {'is' if free == 1 else 'are'} free the whole time {span}"
            + (f"; for the rest, {rest}." if n_used else "."))
    where = ", below" if below else " on Conflicts"
    if n_double:
        todo = f"{ui.plural(n_double, 'double-booking')} to fix"
        if n_check:
            todo += f" and {ui.plural(n_check, 'other thing')} to check"
        return page_help.answer(f"{text} {todo}{where}.", ok=False)
    if n_check:
        return page_help.answer(f"{text} Nothing is double-booked; {ui.plural(n_check, 'other thing')} to check"
                                f"{where}.", ok=False)
    return page_help.answer(f"{text} Nothing is double-booked.", ok=True)


def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, "Vehicles & rooms")
    answer = st.container()  # filled once the dates are read, so the answer sits under the question
    st.caption("Vehicles, bookable rooms and lodge rooms take one booking at a time: two at once means it is "
               "double-booked. Shared areas (The Hub, Observation Room…) can hold several groups. Horses and bike "
               "fleets appear once real data exists.")
    c = st.columns([2, 3])
    with c[0]:
        first, last = ui.date_range_input("Dates", ctx, default_days=7, key="res_dates")
    present = [t for t in _TYPE_LABELS if t in set(ctx.snap.resources["resource_type"])]
    types = c[1].multiselect("Show", present, default=_default_types(present),
                             format_func=_TYPE_LABELS.get, key="res_types")
    if not types:
        page_help.empty("Nothing is picked to show.", "Pick vehicles, rooms or lodge rooms under Show.")
        st.button("Show vehicles and rooms", key="res_defaults", on_click=_show_defaults, args=(present,),
                  icon=":material/restart_alt:")
        return
    events = ui.in_range(ctx.snap.events, first, last)  # every team: a van booked by another team isn't free
    book = _bookings(events, ctx.snap.resources, types)

    v = ctx.violations
    res_v = v[v["rule_id"].isin(rules.RESOURCE_RULES)] if not v.empty else v
    res_v = res_v[~res_v["key"].isin(ui.dismissed()) & ~res_v["severity"].isin(rules.QUIET)] \
        if not res_v.empty else res_v
    res_v = res_v[(res_v["date"] >= first) & (res_v["date"] <= last)] if not res_v.empty else res_v
    double, others = split_hits(res_v, ctx.snap.resources, types)
    clash_pairs = {(s, e) for s, ids in zip(double["subject"], double["event_ids"]) for e in ids} \
        if not double.empty else set()
    shut = others[others["rule_id"] == "room_closed"] if not others.empty else others
    closed_pairs = {(s, e) for s, ids in zip(shut["subject"], shut["event_ids"]) for e in ids} \
        if not shut.empty else set()

    n_total = int(ctx.snap.resources["resource_type"].isin(types).sum())
    n_used = book["resource_id"].nunique() if not book.empty else 0
    n_double, n_check = len(double), len(others)
    if book.empty:  # nothing is listed below: count only what this role's Conflicts page lists
        n_double = listed_on_conflicts(double, ctx.scoped_violations)
        n_check = listed_on_conflicts(others, ctx.scoped_violations)
    answer.markdown(_answer(n_total, n_used, n_double, n_check, first, last, below=not book.empty,
                            lists=ui.use_lists()), unsafe_allow_html=True)
    m = st.columns(3)
    m[0].metric("Vehicles & rooms in use", n_used)
    m[1].metric("Bookings", int((~book["closure"]).sum()) if not book.empty else 0)  # a closure is no booking
    m[2].metric("Double-booked", len(double), help="Times a vehicle or room has two bookings at once")
    if book.empty:
        shown = ", ".join(_TYPE_LABELS.get(t, t).lower() for t in types)
        page_help.empty(f"Nothing is booked {'on' if first == last else 'from'} {page_help.dates(first, last)}.",
                        f"Every one of these ({shown}) is free then. Look further ahead to find the next booking.")
        hi = ui.covered_dates(ctx)[1]
        if last < _four_weeks(first, hi):  # only when it looks further than the dates already picked
            st.button("Look 4 weeks ahead", key="res_further", on_click=_look_further, args=(first, hi),
                      icon=":material/date_range:")
        return

    def booking_word(r) -> str:
        pair = {(r["Resource"], r["event_id"]), (r["resource_id"], r["event_id"])}
        if r["closure"]:
            return CLOSED  # the closure itself, never one side of a double-booking
        return CLASH if pair & clash_pairs else IN_CLOSED if pair & closed_pairs else "OK"

    book["Booking"] = book.apply(booking_word, axis=1)
    lo, hi = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    book["s"] = book["start"].clip(lower=lo)
    book["e"] = book["end"].clip(upper=hi)

    book = book.sort_values(["Type", "Resource", "start"], kind="stable")
    # What a phone shows first: which room or vehicle, when, for what, and whether it is double-booked.
    table = book[["Resource", "When", "Event", "Booking", "Status", "Type", "Department"]]
    if ui.use_lists():
        # The same bookings as a table (phones, and "Show schedules as: Lists").
        ui.section("Bookings")
        ui.event_table(table, book["event_id"], "res-book", PAGE)
    else:
        _chart(book, lo, hi, len(double))
        with st.expander("All bookings in this range (table)"):
            ui.event_table(table, book["event_id"], "res-book", PAGE)

    ui.section("Double-booked")
    if double.empty:
        st.success("✔︎ No vehicle, room or lodge room is double-booked in this range.")
    for row in double.to_dict("records"):
        _hit_card(ctx, row)
    if not others.empty:
        ui.section("Other things to check")
        for row in others.to_dict("records"):
            _hit_card(ctx, row)

    _pools(ctx, events, first, last)

    with st.expander("Every vehicle and room Roundup knows about"):
        st.dataframe(known_table(ctx.snap.resources), hide_index=True)
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)


def known_table(resources: pd.DataFrame) -> pd.DataFrame:
    """Every vehicle and room, in words: its name, what it is ("Vehicle", one of the Show choices) and where.
    The ID shows only where it isn't the name already, beside it ("Bus 05 (B05)", as bookings write it), and
    never for Roundup's own stand-ins (the bike fleets); where each was found is left out."""
    res = resources
    own = res["resource_id"].astype(str)
    show = (own != res["name"].astype(str)) & (res.get("source", pd.Series("", index=res.index)) != "placeholder")
    names = res["name"].astype(str).where(~show, res["name"].astype(str) + " (" + own + ")")
    kind = res["resource_type"].map(lambda t: _TYPE_LABELS.get(t, t)).map(lambda w: str(w).removesuffix("s"))
    return pd.DataFrame({"Name": names, "Type": kind, "Location": res["location"]}).reset_index(drop=True)


def _hit_card(ctx: ui.Context, row: dict) -> None:
    """One hit: the rule, what happened, what to do, and each booking with its details."""
    with st.container(border=True):
        st.markdown(f"<div class='rb-alert'><strong>⚠︎ {html.escape(row['rule'])}</strong>{ui.NBSP}· "
                    f"{html.escape(ui.keep_together(row['message']))}</div>", unsafe_allow_html=True)
        if row["recommendation"]:
            st.markdown(f"**Suggested:** {ui._md(row['recommendation'])}")
        for eid in row["event_ids"]:
            ev = ctx.event(eid)
            if ev is None:
                continue
            st.markdown(f"**{ui._md(ev['title'])}** · {ui.when_text(ev)}")
            with st.container(horizontal=True, vertical_alignment="center", gap="small"):
                st.button("Details", key=ui.wkey("res-det", row["key"], eid), on_click=ui.open_details,
                          args=([eid], PAGE), icon=":material/open_in_new:",
                          help=f"Everything about “{ev['title']}”")
                ui.name_button(ui.wkey("res-det", row["key"], eid), f"Details: {ev['title']}")
                if ev["web_link"]:
                    st.link_button(f"Open in {'Outlook' if ev['source'] == 'outlook' else 'Salesforce'}",
                                   ev["web_link"], key=ui.wkey("res-src", row["key"], eid))


def _chart(book: pd.DataFrame, lo: pd.Timestamp, hi: pd.Timestamp, n_double: int) -> None:
    """Bookings as bars on a row per vehicle or room."""
    import altair as alt  # loaded when a chart is drawn, not with the app (it takes about a second)
    k = ui.text_scale()
    conflict = theme.conflict_colors(ui.is_dark(), ui.settings().contrast)["border"]
    # OK and double-booked always (the key reads the same every time); a closure and a booking in a closed room only
    # when the range has one. A conflict is dashed; a closure is a quiet grey bar.
    colors = {"OK": ui.pal()["heading"], CLASH: conflict, CLOSED: ui.pal()["muted"], IN_CLOSED: conflict}
    shown = set(book["Booking"])
    domain = [w for w in colors if w in ("OK", CLASH) or w in shown]
    calm = f"datum.Booking == 'OK' || datum.Booking == '{CLOSED}'"  # no conflict's outline
    chart = alt.Chart(book).mark_bar(cornerRadius=3, height=alt.RelativeBandSize(0.7)).encode(
        x=alt.X("s:T", title=None, scale=alt.Scale(domain=[lo.isoformat(), hi.isoformat()]),
                axis=alt.Axis(format="%a %b %d", labelAngle=0, tickCount="day")),
        x2="e:T",
        y=alt.Y("Resource:N", title=None, sort=alt.SortField("Type"),
                axis=alt.Axis(labelLimit=round(240 * k), labelOverlap=False)),
        color=alt.Color("Booking:N", scale=alt.Scale(domain=domain, range=[colors[w] for w in domain]),
                        legend=alt.Legend(title=None, orient="top")),
        strokeDash=alt.condition(calm, alt.value([1, 0]), alt.value([4, 2])),
        # Page-colored edges keep back-to-back bookings in one row visibly separate.
        stroke=alt.condition(calm, alt.value(ui.pal()["card"]), alt.value(ui.pal()["ink"])),
        strokeWidth=alt.condition(calm, alt.value(1), alt.value(2)),
        tooltip=["Resource:N", "Event:N", "When:N", "Status:N", "Department:N", "Booking:N"],
    ).properties(height=alt.Step(round(28 * k)),
                 title=alt.TitleParams("Bookings by vehicle and room",
                                       subtitle="Dashed outline = double-booked"
                                                + (" or in a closed room" if IN_CLOSED in shown else ""),
                                       anchor="start"))
    n_res = book["Resource"].nunique()
    n_book = int((~book["closure"]).sum())  # a closure is no booking: its bar is counted apart
    n_shut = len(book) - n_book
    shut = f" and {n_shut} closure{'s' if n_shut != 1 else ''}" if n_shut else ""
    st.altair_chart(ui.style_chart(chart), width="stretch",
                    alt=f"Timeline: {n_book} booking{'s' if n_book != 1 else ''}{shut} on {n_res} vehicle"
                        f"{'s' if n_res != 1 else ''} and rooms, {n_double} double-booked. The table under the "
                        "chart lists every booking.")


def _pools(ctx: ui.Context, events: pd.DataFrame, first, last) -> None:
    """Shared equipment: each pool's busiest moment each day against how many there are."""
    pools = catalog.pools()
    if not pools:
        return
    ui.section("Shared equipment")
    use = rules.pool_use(events)
    use = use[(use["date"] >= first) & (use["date"] <= last)] if not use.empty else use
    held = " · ".join(f"{p.name}: {p.count} ({ui.program_words(p.programs)})" for p in pools)
    st.caption(f"Programs that share a pool of equipment. {held}. Each program needs one for each person booked "
               "(or its capacity, before anyone books). These counts still need NAC's sign-off.")
    if use.empty:
        st.info("No program in this range uses a shared pool.")
        return
    short = use[use["needed"] > use["count"]]
    if short.empty:
        st.success("✔︎ Every pool covers the programs on at once in this range.")
    table = pd.DataFrame({
        "Day": [f"{d:%a %b} {d.day}" for d in use["date"]],
        "Pool": use["pool"],
        "Busiest at": [rules.fmt_time(t) for t in use["at"]],
        "Needed": use["needed"], "Have": use["count"],
        "Status": ["⚠︎ Short by " + str(n - c) if n > c else "✔︎ Enough" for n, c in zip(use["needed"], use["count"])],
        "Programs on then": [", ".join(p) for p in use["programs"]]})
    ui.event_table(table, list(use["event_ids"]), "res-pool", PAGE, width="stretch",
                   hint="Tick a row to open the programs on at that moment. Sessions come first when a pool runs "
                        "short; it also shows on Conflicts.")
