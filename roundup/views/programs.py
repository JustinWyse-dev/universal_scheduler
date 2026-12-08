"""Program schedules: each calendar in the shape its team works in.

Every calendar in config.CALENDARS names a "view". Tailored views:
  ski         the daily board (instructors x AM/PM) and the week at a glance
  school      the school district term: visits, the monthly rotation, room notes
  lodge       lodge rooms x nights
  vehicles    vehicles x days
  volunteers  volunteers x days
Everything else uses "week": seven day columns of colored cards, one per
event; click a card for its details. To tailor a new program (Equestrian,
say): write a function here, add it to VIEWS and set the calendar's "view" in
config.CALENDARS. The week follows the day shared with Home and Calendar.
"""
from __future__ import annotations

import html
from datetime import date, time, timedelta

import pandas as pd
import streamlit as st

from .. import calendars
from .. import config as C
from .. import rules, ui
from ..sources import ski

PAGE = "programs"
NOON, HALF_PAST = time(12, 0), time(12, 30)


# ---------------------------------------------------------------------------
# Which calendar, which week
# ---------------------------------------------------------------------------
def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _week(ctx: ui.Context) -> date:
    return _monday(ui.current_day(ctx))


def _step(n: int) -> None:
    ui.shift_day(7 * n)


def _picked_cal() -> None:
    st.session_state["prog_cal"] = st.session_state.get("prog_pick") or st.session_state.get("prog_cal", "ski")


def _role_cal(ctx: ui.Context) -> str | None:
    """A program manager's own calendar (from "View as")."""
    if ctx.view.role == "Program manager" and ctx.view.department:
        return C.DEPARTMENT_CALENDARS.get(ctx.view.department)
    return None


def _current_cal(ctx: ui.Context) -> str:
    mine = _role_cal(ctx)
    if st.session_state.get("_prog_role") != ctx.view.label:
        st.session_state["_prog_role"] = ctx.view.label
        if mine:
            st.session_state["prog_cal"] = mine
    asked = st.query_params.get("cal")
    if asked in C.CALENDARS and asked != st.session_state.get("_prog_qp"):
        st.session_state["prog_cal"] = asked
    st.session_state["_prog_qp"] = asked
    return st.session_state.setdefault("prog_cal", mine or "ski")


def _selector(ctx: ui.Context, cal: str) -> None:
    if st.session_state.get("prog_pick") != cal:
        st.session_state["prog_pick"] = cal
    counts = ui.calendar_counts(ctx.events)
    keys = [k for k in C.CALENDARS if k not in ("other",)]
    st.pills("Calendar", keys, key="prog_pick", on_change=_picked_cal, required=True, label_visibility="collapsed",
             format_func=lambda k: calendars.label(k) + ("" if counts.get(k) else " · empty"))


def _week_bar(ctx: ui.Context, monday: date) -> list[date]:
    today = ui.today(ctx)
    sunday = monday + timedelta(days=6)
    c = st.columns([0.8, 0.42, 0.42, 7.2], vertical_alignment="center", gap="small")
    c[0].button("Today", key="prog_today", on_click=ui.set_day, args=(today,), width="stretch",
                help=f"Go to the week of {today:%A, %B} {today.day}")
    c[1].button("", key="prog_prev", on_click=_step, args=(-1,), icon=":material/chevron_left:", help="Week before")
    c[2].button("", key="prog_next", on_click=_step, args=(1,), icon=":material/chevron_right:", help="Week after")
    with c[3].container(key="prog_title"):
        span = (f"{monday:%B} {monday.day} – {sunday.day}, {sunday.year}" if monday.month == sunday.month
                else f"{monday:%b} {monday.day} – {sunday:%b} {sunday.day}, {sunday.year}")
        st.markdown(f"Week of {span}")
    return [monday + timedelta(days=i) for i in range(7)]


# ---------------------------------------------------------------------------
# Shared bits
# ---------------------------------------------------------------------------
def _cell(text: str, cal: str = "", cls: str = "", small: str = "", tip: str = "") -> str:
    sub = f"<small>{html.escape(small)}</small>" if small else ""
    title = f' title="{html.escape(tip)}"' if tip else ""
    return f'<span class="rb-cell rb-cal-{cal or "other"} {cls}"{title}>{html.escape(text)}{sub}</span>'


def _board(first_col: str, header: list[str], rows: list[tuple]) -> None:
    """A schedule grid with real row and column headers.

    Rows are (name, cells) or (name, cells, css class); cells None = a section heading.
    """
    th = "".join(f"<th scope='col'>{html.escape(h)}</th>" for h in [first_col, *header])
    body = []
    for row in rows:
        name, cells = row[0], row[1]
        cls = row[2] if len(row) > 2 else ""
        if cells is None:
            body.append(f"<tr class='rb-section'><td colspan='{len(header) + 1}'>{html.escape(name)}</td></tr>")
        else:
            body.append(f"<tr class='{cls}'><th scope='row' class='rb-name'>{html.escape(name)}</th>"
                        + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    st.markdown(f"<div class='rb-board-wrap'><table class='rb-board'><thead><tr>{th}</tr></thead>"
                f"<tbody>{''.join(body)}</tbody></table></div>", unsafe_allow_html=True)


def _day_head(d: date, today: date) -> str:
    return f"{d:%a} {d.month}/{d.day}" + (" · today" if d == today else "")


def _halves(ev) -> list[str]:
    s, e = ev["start"].time(), ev["end"].time()
    out = ["AM"] if s < NOON else []
    if ev["end"].date() > ev["start"].date() or (e > NOON and (s >= NOON or e > HALF_PAST)):
        out.append("PM")
    return out


def _tailor_note(cal: str) -> None:
    st.caption(f"{calendars.label(cal)} uses the standard week. If the team keeps its own sheet (as Ski & "
               "Snowboard does), a view shaped like it can be added.")


# ---------------------------------------------------------------------------
# Ski & Snowboard: the daily board
# ---------------------------------------------------------------------------
def _ski_events(ctx: ui.Context, first: date, last: date) -> pd.DataFrame:
    ev = ui.in_range(ctx.events, first, last)
    return ev[ev["source"] == "ski_schedule"]


def _volunteer_ids(ctx: ui.Context) -> set[str]:
    staff = ctx.snap.staff
    return set(staff.loc[staff["role"] == "volunteer", "staff_id"])


# Short forms of the ski sheet's notes for the board (the pop-up and exports keep the full text).
_SHORT_NOTES = {ski.REQUESTED_NOTE: "★ requested", ski.REQUESTED_OPEN_NOTE: "★ instructor requested",
                ski.PREFERENCE_NOTE: "◆ preference on file", "Make-up lesson": "make-up"}


def _short_notes(notes: str) -> list[str]:
    out = []
    for part in (x.strip() for x in str(notes or "").split(";")):
        if part and not part.startswith("NOT STAFFED"):
            out.append(_SHORT_NOTES.get(part, part[:1].lower() + part[1:] if part.startswith("At ") else part))
    return out


def _ski_cell(ev: dict, ctx: ui.Context, vols: set[str], cls: str = "") -> str:
    helpers = [ctx.staff_name(s) for s in ev["staff"] if s in vols]
    bits = []
    if ev["event_type"] == "individual lesson":
        bits += [("with " + ", ".join(helpers)) if helpers else "", *_short_notes(ev["notes"])]
    else:
        if pd.notna(ev.get("booked")):
            bits.append(f"{int(ev['booked'])} on the roster")
        crew = len([s for s in ev["staff"] if s not in vols])
        if crew > 1:
            bits.append(f"{crew} instructors")
        if helpers:
            bits.append(f"{len(helpers)} volunteer{'s' if len(helpers) > 1 else ''}")
    if ev["status"] == "cancelled":
        cls += " rb-cancelled"
        bits.insert(0, "cancelled")
    tip = " · ".join(x for x in [ev["title"], ev["notes"]] if x)
    return _cell(ev["title"], "ski", cls, " · ".join(b for b in bits if b), tip)


def _ski_day(ctx: ui.Context, day: date) -> None:
    evs = ui.on_day(_ski_events(ctx, day, day), day)
    if evs.empty:
        st.info("Nothing on the ski schedule for this day.")
        return
    vols = _volunteer_ids(ctx)
    banners = evs[evs["all_day"] & ~evs["event_type"].isin(calendars.STAFF_TYPES)]
    if not banners.empty:
        st.markdown("<div class='rb-allday-row'><span class='rb-allday-label'>Today</span>" + "".join(
            f"<span class='rb-allday rb-cal-ski'>{html.escape(t)}</span>" for t in banners["title"]) + "</div>",
            unsafe_allow_html=True)
    timed = evs[~evs["all_day"]]
    shifts = timed[timed["event_type"].isin(C.SHIFT_LIKE_TYPES)]
    off = evs[evs["event_type"] == "time off"]
    on_call = {s for ids in evs.loc[evs["event_type"] == "on call", "staff"] for s in ids}
    flex = on_call | {s for ids in evs.loc[evs["event_type"] == "flex", "staff"] for s in ids}
    work = timed[~timed["event_type"].isin([*C.SHIFT_LIKE_TYPES, *calendars.STAFF_TYPES])]

    cells: dict[str, dict[str, list[str]]] = {}
    on_shift = {s for ids in shifts["staff"] for s in ids}
    supervisors = {s for t, ids in zip(shifts["title"], shifts["staff"]) if "supervisor" in t.lower() for s in ids}
    unstaffed: dict[str, list[str]] = {"AM": [], "PM": []}
    for ev in work.sort_values("start").to_dict("records"):
        halves = _halves(ev)
        crew = [s for s in ev["staff"] if s not in vols]
        if not crew and ev["event_type"] == "individual lesson":
            if ev["status"] == "cancelled":
                continue  # nobody needs to staff it
            cell = _ski_cell(ev, ctx, vols, "rb-unstaffed")
            for h in halves:
                unstaffed[h].append(cell)
            continue
        cell = _ski_cell(ev, ctx, vols)
        for sid in crew:
            for h in halves:
                cells.setdefault(sid, {"AM": [], "PM": []})[h].append(cell)
    for ev in off.to_dict("records"):
        for sid in ev["staff"]:
            for h in _halves(ev):
                cells.setdefault(sid, {"AM": [], "PM": []})[h].append(_cell("Off", cls="rb-off"))
    for sid in on_shift | flex:
        slot = cells.setdefault(sid, {"AM": [], "PM": []})
        for h in ("AM", "PM"):
            if slot[h]:
                continue
            if sid in on_call:
                slot[h].append(_cell("On call", cls="rb-open", small="free to cover"))
            elif sid in on_shift:
                slot[h].append(_cell("Open", cls="rb-open", small="on shift, nothing assigned"))
            else:
                slot[h].append("<span class='rb-muted' title='Not scheduled'>—</span>")

    rows: list[tuple[str, list[str] | None]] = []
    if unstaffed["AM"] or unstaffed["PM"]:
        rows.append(("⚠ Not staffed", ["".join(unstaffed["AM"]), "".join(unstaffed["PM"])]))
    team = sorted((s for s in cells if s not in flex), key=lambda s: (s not in supervisors, ctx.staff_name(s)))
    for sid in team:
        name = ctx.staff_name(sid) + (" · supervisor" if sid in supervisors else "")
        rows.append((name, ["".join(cells[sid]["AM"]), "".join(cells[sid]["PM"])]))
    if flex:
        rows.append((f"Flex instructors ({len(flex)})" + (f" · {len(on_call)} on call" if on_call else ""), None))
        for sid in sorted(flex, key=lambda s: (s not in on_call, ctx.staff_name(s))):
            name = ctx.staff_name(sid) + (" · on call" if sid in on_call else "")
            rows.append((name, ["".join(cells[sid]["AM"]), "".join(cells[sid]["PM"])]))
    am, pm = C.SKI_HALF_DAYS["AM"], C.SKI_HALF_DAYS["PM"]
    lessons = work[work["event_type"] == "individual lesson"]
    blocks = work[work["event_type"] != "individual lesson"]
    vol_today = {s for ids in work["staff"] for s in ids if s in vols}
    lessons = lessons[lessons["status"] != "cancelled"]
    pills = [_pill(len(lessons), "lessons"), _pill(len(blocks), "team & training blocks"),
             _pill(len(on_shift), "instructors on shift"), _pill(len(flex), "flex") if flex else "",
             _pill(len(on_call), "on call") if on_call else "", _pill(len(vol_today), "volunteers"),
             _pill(len({x for ids in off["staff"] for x in ids}), "off"),
             _pill(len(unstaffed["AM"]) + len(unstaffed["PM"]), "not staffed", alert=True)]
    st.markdown(f"<div class='rb-stats'>{''.join(pills)}</div>", unsafe_allow_html=True)
    _board("Instructor", [f"AM · {rules.fmt_range(*_t(day, am))}", f"PM · {rules.fmt_range(*_t(day, pm))}"], rows)
    st.caption("Lessons show the participant's initials only. ★ requested = the participant asked for this "
               "instructor. ◆ = an instructor preference is on file: check the ski sheet before reassigning. "
               "“Open” = on shift with nothing assigned. Flex instructors work only what they're given; "
               "“On call” = flex with nothing assigned, free to cover. Hover a lesson for its full notes.")


def _t(day: date, pair) -> tuple[pd.Timestamp, pd.Timestamp]:
    return pd.Timestamp.combine(day, pair[0]), pd.Timestamp.combine(day, pair[1])


def _pill(n, text: str, alert: bool = False) -> str:
    cls = "rb-stat rb-stat-alert" if alert and n else "rb-stat"
    return f"<span class='{cls}'><b>{int(n)}</b> {html.escape(text)}</span>"


_CODES = {"individual lesson": "L", "training": "T", "session": "S"}


def _ski_week(ctx: ui.Context, days: list[date], today: date) -> None:
    evs = _ski_events(ctx, days[0], days[-1])
    evs = evs[~evs["all_day"] | evs["event_type"].isin(["time off", "on call"])]
    if evs.empty:
        st.info("Nothing on the ski schedule this week.")
        return
    vols = _volunteer_ids(ctx)
    grid: dict[str, dict[date, dict[str, str]]] = {}
    for ev in evs.to_dict("records"):
        d = ev["start"].date()
        kind = ev["event_type"]
        for sid in ev["staff"]:
            if sid in vols:
                continue
            slot = grid.setdefault(sid, {}).setdefault(d, {})
            for h in _halves(ev):
                if kind == "time off":
                    slot[h] = "Off"
                elif kind in C.SHIFT_LIKE_TYPES:
                    slot.setdefault(h, "·")
                elif kind == "on call":
                    slot.setdefault(h, "F")
                elif slot.get(h) != "Off":
                    code = _CODES.get(kind, "P")
                    slot[h] = code if slot.get(h) in (None, "·", "F") else slot[h] + "+"
    rows = []
    for sid in sorted(grid, key=ctx.staff_name):
        cells = []
        for d in days:
            slot = grid[sid].get(d, {})
            if not slot:
                cells.append("<span class='rb-muted'>—</span>")
                continue
            am, pm = slot.get("AM", "–"), slot.get("PM", "–")
            cls = "rb-off" if am == "Off" and pm == "Off" else ""
            cells.append(_cell(f"{am} | {pm}", "ski", cls))
        rows.append((ctx.staff_name(sid), cells))
    _board("Instructor", [_day_head(d, today) for d in days], rows)
    st.caption("AM | PM. L = lesson, T = training, S = team or session, + = more than one, · = on shift with "
               "nothing assigned, F = flex (on call), Off = off, — = not scheduled.")


def _picked_ski_day() -> None:
    if st.session_state.get("ski_day"):
        ui.set_day(st.session_state["ski_day"])


def view_ski(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    shared = ui.current_day(ctx)
    day = shared if days[0] <= shared <= days[-1] else days[0]
    if st.session_state.get("ski_day") != day:
        st.session_state["ski_day"] = day
    tab_day, tab_week, tab_portal = st.tabs(["Daily board", "Week at a glance", "Portal offerings"])
    with tab_day:
        st.segmented_control("Day", days, key="ski_day", required=True, label_visibility="collapsed",
                             on_change=_picked_ski_day, format_func=lambda d: _day_head(d, today))
        _ski_day(ctx, st.session_state.get("ski_day") or day)
    with tab_week:
        _ski_week(ctx, days, today)
    with tab_portal:
        portal = ui.in_range(ctx.events, days[0], days[-1])
        portal = portal[(portal["source"] == "portal") & (portal["cal"] == "ski")]
        if portal.empty:
            st.caption("No Ski & Snowboard offerings from the Salesforce portal this week.")
        else:
            ui.event_expanders(portal.sort_values("start"), ctx, key="prog-ski-portal")


# ---------------------------------------------------------------------------
# SLC School District: the term
# ---------------------------------------------------------------------------
def view_school(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    evs = ctx.events[ctx.events["source"] == "school_district"].sort_values("start")
    if evs.empty:
        st.info(f"No {C.SCHOOL_DISTRICT_LABEL} schedule loaded. It comes in as data/raw/{C.SCHOOL_DISTRICT_FILE}.")
        return
    visits = evs[evs["event_type"] != "room booking"]
    closures = evs[evs["event_type"] == "room booking"]
    upcoming = visits[(visits["start"].dt.date >= today) & (visits["status"] != "cancelled")]
    if not upcoming.empty:
        nxt = upcoming.iloc[0]
        st.markdown(f"<div class='rb-banner'><strong>Next visit:</strong> {html.escape(ui.when_text(nxt))} · "
                    f"{html.escape(nxt['group_name'])} · {html.escape(nxt['program'])}</div>", unsafe_allow_html=True)
    levels = [lv for lv in ("Elementary", "Middle", "High") if any(lv in t for t in visits["tags"])]
    chosen = st.pills("Level", levels, selection_mode="multi", default=levels, key="school_levels")
    if chosen:
        visits = visits[visits["tags"].apply(lambda t: bool(set(t) & set(chosen)))]
    tab_term, tab_rot, tab_rooms = st.tabs(["Term schedule", "Monthly rotation", f"Room notes ({len(closures)})"])
    with tab_term:
        table = pd.DataFrame({
            "Date": visits["start"].dt.date, "Day": visits["start"].dt.strftime("%a"),
            "Time": [rules.fmt_range(s, e) for s, e in zip(visits["start"], visits["end"])],
            "School": visits["group_name"], "Level": visits["tags"].apply(lambda t: ", ".join(t)),
            "Programs": visits["program"], "Codes": visits["program_code"],
            "Status": visits["status"].map(ui.status_text), "Notes": visits["notes"]})
        st.dataframe(table, hide_index=True, width="stretch", height=520,
                     column_config={"Date": st.column_config.DateColumn(format="MMM D, YYYY"),
                                    "Notes": st.column_config.TextColumn(width="large")})
        st.caption("Read from the district's Jan–Apr schedule. Visits set their own times, so the Rec time-block "
                   "rules don't apply to them.")
    with tab_rot:
        live = visits[visits["status"] != "cancelled"]
        if live.empty:
            st.caption("No visits for these levels.")
        else:
            pivot = (live.assign(Month=live["start"].dt.strftime("%m %b"))
                     .groupby(["group_name", "Month"])["program_code"]
                     .apply(lambda s: " · ".join(dict.fromkeys(s))).unstack(fill_value=""))
            pivot.columns = [c.split(" ", 1)[1] for c in pivot.columns]
            st.dataframe(pivot.rename_axis("School"), width="stretch")
            st.caption("Program codes per school per month: IC = indoor climbing, TB = teambuilding (life skills), "
                       "SS = snowshoeing, NS = Nordic skiing, EAL = equestrian.")
    with tab_rooms:
        if closures.empty:
            st.caption("No room notes.")
        for ev in closures.to_dict("records"):
            st.markdown(f"<div class='rb-check'><strong>{html.escape(ui.when_text(pd.Series(ev)))}</strong> · "
                        f"{html.escape(ev['title'])}" + (f" · {html.escape(ev['notes'])}" if ev["notes"] else "")
                        + "</div>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Lodge, vehicles, volunteers: resource x day boards
# ---------------------------------------------------------------------------
def _overlaps_day(ev, d: date) -> bool:
    return ev["start"] < pd.Timestamp(d) + pd.Timedelta(days=1) and ev["end"] > pd.Timestamp(d)


def view_lodge(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    evs = rules.active(ui.in_range(ctx.events, days[0], days[-1]))
    evs = evs[evs["cals"].apply(lambda cs: "lodge" in cs)]
    rooms = sorted(set(ctx.snap.resources.loc[ctx.snap.resources["resource_type"] == "lodge room", "name"])
                   | {r for rs in evs["rooms"] for r in rs if str(r).lower().startswith("lodge room")})
    if not rooms:
        st.info("No lodge rooms in the snapshot.")
        return
    nights = []
    rows = []
    for room in rooms:
        cells = []
        for d in days:
            night = pd.Timestamp(d) + pd.Timedelta(hours=20)
            hits = [e for e in evs.to_dict("records") if room in e["rooms"] and e["start"] <= night < e["end"]]
            if hits:
                who = hits[0]["title"].split("–", 1)[-1].strip() if "–" in hits[0]["title"] else hits[0]["title"]
                cells.append(_cell(who, hits[0]["cal"], "" if hits[0]["status"] == "confirmed" else "rb-open"))
            else:
                cells.append("")
        rows.append((room.replace("Lodge Room", "Room"), cells))
    for i, d in enumerate(days):
        nights.append(sum(1 for _, cells in rows if cells[i]))
    rows.append(("Booked", [f"<strong>{n}</strong> <span class='rb-muted'>of {len(rooms)}</span>" for n in nights],
                 "rb-total"))
    _board("Lodge room", [f"{_day_head(d, today)} night" for d in days], rows)
    st.caption("One cell per room per night (who is in the room at 8 PM). From Booker25 via Metabase; guest "
               "names are never pulled.")


def view_vehicles(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    evs = rules.active(ui.in_range(ctx.events, days[0], days[-1]))
    evs = evs[evs["vehicles"].apply(len) > 0]
    fleet = sorted(set(ctx.snap.resources.loc[ctx.snap.resources["resource_type"] == "vehicle", "name"])
                   | {v for vs in evs["vehicles"] for v in vs})
    if not fleet:
        st.info("No vehicles in the snapshot.")
        return
    rows = []
    for vehicle in fleet:
        cells = []
        for d in days:
            hits = sorted((e for e in evs.to_dict("records") if vehicle in e["vehicles"] and _overlaps_day(e, d)),
                          key=lambda e: e["start"])
            cells.append("".join(_cell(e["title"], e["cal"], "" if e["status"] == "confirmed" else "rb-open",
                                       _vehicle_time(e, d)) for e in hits))
        rows.append((vehicle, cells))
    _board("Vehicle", [_day_head(d, today) for d in days], rows)
    st.caption("Each booking takes the color of the program using the vehicle. Two bookings in one cell at the "
               "same time are collisions (see Resources and Conflicts).")


def _vehicle_time(ev, d: date) -> str:
    if ev["all_day"] or ev["start"].date() != ev["end"].date():
        return "all day"
    return rules.fmt_range(ev["start"], ev["end"])


def view_volunteers(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    vols = _volunteer_ids(ctx)
    evs = rules.active(ui.in_range(ctx.events, days[0], days[-1]))
    evs = evs[evs["staff"].apply(lambda s: bool(vols & set(s)))]
    if evs.empty:
        st.info("No volunteers scheduled this week. HandsOn Connect shifts come in as a manual drop in "
                "data/raw/manual/.")
        return
    people = sorted({s for ids in evs["staff"] for s in ids if s in vols}, key=ctx.staff_name)
    rows = []
    for sid in people:
        cells = []
        for d in days:
            hits = sorted((e for e in evs.to_dict("records") if sid in e["staff"] and _overlaps_day(e, d)),
                          key=lambda e: e["start"])
            cells.append("".join(_cell(e["title"], e["cal"], small=" / ".join(_halves(e)) if e["source"] ==
                                       "ski_schedule" else rules.fmt_range(e["start"], e["end"])) for e in hits))
        rows.append((ctx.staff_name(sid), cells))
    per_day = [len({s for e in evs.to_dict("records") if _overlaps_day(e, d) for s in e["staff"] if s in vols})
               for d in days]
    rows.append(("Volunteers", [f"<strong>{n}</strong>" for n in per_day], "rb-total"))
    st.markdown(f"<div class='rb-stats'>{_pill(len(people), 'volunteers this week')}</div>", unsafe_allow_html=True)
    _board("Volunteer", [_day_head(d, today) for d in days], rows)


# ---------------------------------------------------------------------------
# Everything else: the week, day by day
# ---------------------------------------------------------------------------
def _plain(text: str) -> str:
    """Event text safe inside a button label (which reads Markdown)."""
    return str(text).replace("*", "").replace("_", " ").replace("[", "(").replace("]", ")").replace("$", "")


def _card_label(ev: dict, ctx: ui.Context) -> str:
    when = "All day" if ev["all_day"] else rules.fmt_time(ev["start"])
    bits = [f"**{when}** {_plain(ev['title'])}"]
    if ev["status"] != "confirmed":
        bits[0] = f"{ui.status_text(ev['status'])} · {bits[0]}"
    if pd.notna(ev["capacity"]) and pd.notna(ev["booked"]):
        bits.append(f"{int(ev['booked'])} of {int(ev['capacity'])} signed up")
    elif pd.notna(ev["booked"]):
        bits.append(f"{int(ev['booked'])} people")
    if pd.notna(ev["staff_expected"]) and pd.notna(ev["staff_assigned"]) and ev["staff_assigned"] < ev["staff_expected"]:
        bits.append(f"⚠ {int(ev['staff_assigned'])} of {int(ev['staff_expected'])} staff")
    elif len(ev["staff"]):
        bits.append(f"{len(ev['staff'])} staff")
    return " · ".join(bits)


def _flag(status: str) -> str:
    return "x" if status == "cancelled" else ("p" if status in C.PENDING_STATUSES else "c")


def view_week(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    evs = ui.in_range(ctx.events, days[0], days[-1])
    evs = evs[evs["cals"].apply(lambda cs: cal in cs)]
    c1, c2 = st.columns([1, 1])
    show_shifts = c1.toggle("Include staff shifts", key=f"prog_shifts_{cal}", value=False)
    show_cancelled = c2.toggle("Include cancelled", key=f"prog_cancelled_{cal}", value=False)
    if not show_shifts:
        evs = evs[~evs["event_type"].isin(C.SHIFT_LIKE_TYPES)]
    if not show_cancelled:
        evs = evs[evs["status"] != "cancelled"]
    if evs.empty:
        st.info(f"Nothing on {calendars.label(cal)} this week.")
        _tailor_note(cal)
        return
    # Things that run for days (a 9-week session, an intern week) show once, above the days.
    span = evs[(evs["end"] - evs["start"]) > pd.Timedelta(hours=24)].sort_values("start")
    evs = evs[~evs["event_id"].isin(span["event_id"])]
    if not span.empty:
        st.markdown("<div class='rb-allday-label'>Running this week</div>", unsafe_allow_html=True)
        strip = st.columns(4, gap="small")
        for i, ev in enumerate(span.head(12).to_dict("records")):
            last = (ev["end"] - pd.Timedelta(seconds=1)).date()
            label = f"**{ev['start']:%b} {ev['start'].day} – {last:%b} {last.day}** {_plain(ev['title'])}"
            home = ev["cal"] if ev["cal"] in C.CALENDARS else "other"
            strip[i % 4].button(label, key=f"evb-{home}-{_flag(ev['status'])}-{ui.wkey('span', ev['event_id'])}",
                                on_click=ui.open_details, args=([ev["event_id"]], PAGE), width="stretch")
    cols = st.columns(7, gap="small")
    for col, d in zip(cols, days):
        day = ui.on_day(evs, d).sort_values(["all_day", "start"], ascending=[False, True])
        with col:
            cls = "rb-dayhead rb-is-today" if d == today else "rb-dayhead"
            st.markdown(f"<div class='{cls}'>{d:%a} <b>{d.day}</b>"
                        f"<span class='rb-muted'>{len(day) if len(day) else ''}</span></div>", unsafe_allow_html=True)
            if day.empty:
                st.markdown("<div class='rb-muted rb-empty'>Nothing</div>", unsafe_allow_html=True)
            for ev in day.head(40).to_dict("records"):
                home = ev["cal"] if ev["cal"] in C.CALENDARS else "other"
                st.button(_card_label(ev, ctx), key=f"evb-{home}-{_flag(ev['status'])}-{ui.wkey(d, ev['event_id'])}",
                          on_click=ui.open_details, args=([ev["event_id"]], PAGE), width="stretch",
                          help=" · ".join(x for x in [ev["title"], ev["location"], ev["notes"]] if x))
            if len(day) > 40:
                st.caption(f"+{len(day) - 40} more: see Calendar.")
    st.caption("Click a card for details. Striped with a dashed outline = on hold or requested. "
               "⚠ = fewer staff than expected.")
    _tailor_note(cal)
    with st.expander("Download this week", icon=":material/download:"):
        ui.downloads(evs.sort_values("start"), ctx, f"{cal}-{days[0]:%Y%m%d}", key=f"prog-{cal}")


VIEWS = {"ski": view_ski, "school": view_school, "lodge": view_lodge, "vehicles": view_vehicles,
         "volunteers": view_volunteers, "week": view_week}


def render(ctx: ui.Context) -> None:
    cal = _current_cal(ctx)
    st.markdown("<p class='rb-pagehint'>Pick a program. Each one is laid out the way its team works.</p>",
                unsafe_allow_html=True)
    _selector(ctx, cal)
    today = ui.today(ctx)
    view = VIEWS.get(C.CALENDARS[cal].get("view", "week"), view_week)
    days = _week_bar(ctx, _week(ctx)) if view is not view_school else []
    view(ctx, cal, days, today)
    ui.keep_day_in_address(ui.current_day(ctx))
    ui.show_details(ctx, PAGE)
