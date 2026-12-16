"""Home: one day across every NAC calendar.

Top to bottom: Accessibility & display (text size, contrast, dark mode and
the rest, kept in this browser), the day and its arrows, anything that needs
attention (most serious first, each with a suggested fix), then the timeline, a
row per calendar in its color, or the same day as a list on phones and when
"Show schedules as: Lists" is chosen. Underneath: who's on duty, vehicles and
rooms in use, and links to each program's own schedule. The day is shared with
Calendar and Program schedules and kept in the address.

Ski lessons show once: from the ski sheet (with the instructor) on days it
covers, from Salesforce on days it doesn't yet (ui.Context.fold_ski).
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import calendars
from .. import config as C
from .. import data, overlay, people, rules, ui
from .programs import _cell

PAGE = "home"


# ---------------------------------------------------------------------------
# The day being shown (shared with Calendar and Program schedules)
# ---------------------------------------------------------------------------
def _picked() -> None:
    if st.session_state.get("home_pick"):
        ui.set_day(st.session_state["home_pick"])


def _toolbar(ctx: ui.Context, day: date) -> None:
    today = ui.today(ctx)
    if st.session_state.get("home_pick") != day:
        st.session_state["home_pick"] = day
    label = "Today · " if day == today else ("Tomorrow · " if day == today + timedelta(days=1) else
                                             ("Yesterday · " if day == today - timedelta(days=1) else ""))
    # A row that wraps (st.columns would stack every button on its own line on a phone).
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_toolbar"):
        st.button("Today", key="home_today", on_click=ui.set_day, args=(today,),
                  help=f"Go to {today:%A, %B} {today.day}")
        st.button("", key="home_prev", on_click=ui.shift_day, args=(-1,), icon=":material/chevron_left:",
                  help="Previous day")
        st.button("", key="home_next", on_click=ui.shift_day, args=(1,), icon=":material/chevron_right:",
                  help="Next day")
        with st.container(key="home_title", width="stretch"):
            ui.show_title("Home", f"{label}{day:%A, %B} {day.day}")
        st.date_input("Go to a day", value=None, key="home_pick", on_change=_picked, format="MM/DD/YYYY",
                      label_visibility="collapsed", width=round(180 * ui.text_scale()))


# ---------------------------------------------------------------------------
# Pieces
# ---------------------------------------------------------------------------
def _stat(n: int, text: str, alert: bool = False, icon: str = "", one: str = "") -> str:
    cls = "rb-stat rb-stat-alert" if alert and n else "rb-stat"
    return f'<span class="{cls}">{icon}<b>{n}</b> {html.escape(one if n == 1 and one else text)}</span>'


def _stats(day_live: pd.DataFrame) -> None:
    programs = int(day_live["event_type"].isin(C.PROGRAM_EVENT_TYPES).sum())
    work = rules._work(day_live)
    working = work["staff_id"].nunique() if not work.empty else 0
    pending = int(day_live["status"].isin(C.PENDING_STATUSES).sum())
    pills = [_stat(programs, "programs, groups & lessons", one="program, group or lesson"),
             _stat(working, "people working", one="person working"),
             _stat(pending, "on hold or requested")]
    st.markdown(f'<div class="rb-stats">{"".join(pills)}</div>', unsafe_allow_html=True)


def _items(ctx: ui.Context, conflicts: pd.DataFrame, attention: pd.DataFrame) -> list[dict]:
    """Conflicts first, then things to check: each with a plain cause and a suggested fix."""
    out = []
    if not conflicts.empty:
        rank = {r: i for i, r in enumerate(rules.RULE_URGENCY)}
        conflicts = conflicts.assign(_u=conflicts["rule_id"].map(rank).fillna(99)).sort_values("_u")
    for v in conflicts.to_dict("records"):
        out.append({"kind": "conflict", "head": v["rule"], "text": v["message"], "fix": v["recommendation"],
                    "ids": list(v["event_ids"]), "key": v["key"]})
    for a in attention.to_dict("records"):
        ev = ctx.event(a["event_id"])
        when = "" if ev is None else (" · all day" if ev["all_day"] else f" · {rules.fmt_range(ev['start'], ev['end'])}")
        out.append({"kind": "check", "head": a["reason"], "text": f"{a['title']}{when}",
                    "fix": ui.attention_fix(a["reason"]), "ids": [a["event_id"]], "key": a["event_id"]})
    return out


def _item(it: dict) -> None:
    conflict = it["kind"] == "conflict"
    icon, word, cls = ("⚠", "Conflict", "rb-attn") if conflict else ("ⓘ", "To check", "rb-attn rb-attn-check")
    fix = f"<span class='rb-fix'>Suggested fix: {html.escape(it['fix'])}</span>" if it["fix"] else ""
    c1, c2 = st.columns([6, 1.3], vertical_alignment="center", gap="small")
    c1.markdown(f"<div class='{cls}'><span class='rb-kind'>{icon} {word}: "
                f"{html.escape(it['head'])}.</span> {html.escape(it['text'])}{fix}</div>", unsafe_allow_html=True)
    key = ui.wkey("home-x", it["key"])
    c2.button("Details", key=key, type="tertiary", icon=":material/open_in_new:",
              on_click=ui.open_details, args=(it["ids"], PAGE, it["head"]))
    ui.name_button(key, f"Details: {it['head']}")


def _attention(ctx: ui.Context, conflicts: pd.DataFrame, attention: pd.DataFrame) -> None:
    """Above the timeline: the most serious item, the rest one click away."""
    items = _items(ctx, conflicts, attention)
    if not items:
        st.markdown("<div class='rb-ok'>✔ No conflicts on this day: nothing double-booked or against a "
                    "scheduling rule.</div>", unsafe_allow_html=True)
        return
    _item(items[0])
    rest = items[1:]
    if not rest:
        return
    n_conf = sum(1 for it in rest if it["kind"] == "conflict")
    parts = [f"{n_conf} more conflict{'s' if n_conf != 1 else ''}" if n_conf else "",
             f"{len(rest) - n_conf} to check" if len(rest) - n_conf else ""]
    with st.expander(" and ".join(x for x in parts if x), icon=":material/warning:" if n_conf else ":material/info:"):
        for it in rest[:12]:
            _item(it)
        if len(rest) > 12 and ui.PAGES.get("conflicts") is not None:
            st.page_link(ui.PAGES["conflicts"], label=f"See all {len(items)} on the Conflicts page",
                         icon=":material/arrow_forward:")


VIEWS = ["Timeline", "Time blocks", "List"]


def _view_choice() -> str:
    """How the day is drawn. Leadership starts on the time blocks (the whole picture), phones and
    "Show schedules as: Lists" on the list, everyone else on the timeline."""
    if "home_view" not in st.session_state:
        role = st.session_state.get("view_role", "Leadership")
        st.session_state["home_view"] = "List" if ui.use_lists() else (
            "Time blocks" if role == "Leadership" else "Timeline")
    return st.segmented_control(
        "Show the day as", VIEWS, key="home_view",
        help="Timeline: a row per calendar across the day. Time blocks: every program in each of Recreation's "
             "time blocks, side by side. List: every item as a button you can reach with the Tab key.") or "Timeline"


def _overlay(ctx: ui.Context, events: pd.DataFrame, day: date) -> None:
    """Every program in each time block of the day, one row per calendar, no sideways scrolling."""
    conflicts = ui.active_violations(ctx)
    ids = {i for v in conflicts["event_ids"] for i in v} if not conflicts.empty else set()
    o = overlay.build(events, day, ids)
    if o["empty"]:
        st.markdown("<div class='rb-ok'>No programs on the calendars shown for this day.</div>", unsafe_allow_html=True)
        return
    used = {b for _, row in o["rows"] for b in row}
    daytime = {"b0", "b1", "b2", "b3", "b4", "b5"}
    blocks = [b for b in o["blocks"] if b.key in used or b.key in daytime]
    head = "".join(f"<th scope='col'>{html.escape(b.label)}</th>" for b in blocks)
    body = []
    for cal, row in o["rows"]:
        cells = []
        for b in blocks:
            parts = []
            for it in row.get(b.key, []):
                text = ("⚠ " if it.conflict else "") + it.text
                # A counted block already says how many need what; a single booking adds its needs in words.
                small = it.small if it.counted else " · ".join(x for x in (it.small, *it.needs) if x)
                cls = "rb-needs" if it.needs or it.conflict else ""
                if it.status in ("hold", "request"):
                    cls += " rb-open"
                tip = " · ".join(x for x in (text, small, "conflict" if it.conflict else "") if x)
                parts.append(_cell(text, cal, cls, small, tip, it.ids,
                                   f"{calendars.label(cal)} · {b.label}" if it.counted else it.text))
            cells.append("".join(parts))
        body.append(f"<tr><th scope='row' class='rb-name'>{ui.cal_chip(cal)}</th>"
                    + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    name = f"Programs by time block, {day:%A, %B} {day.day}"
    st.markdown(f"<div class='rb-board-wrap rb-overlay' role='region' aria-label=\"{html.escape(name)}\" tabindex='0'>"
                f"<table class='rb-board'><caption class='rb-sr'>{html.escape(name)}</caption>"
                f"<thead><tr><th scope='col'>Calendar</th>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>",
                unsafe_allow_html=True)
    ui.board_clicks(PAGE)


def _rows_html(rows: list[tuple[str, str, str]]) -> str:
    return "".join(f"<div class='rb-line'><strong>{html.escape(a)}</strong> <span class='rb-muted'>{html.escape(b)}"
                   f"</span> · {html.escape(c)}</div>" for a, b, c in rows)


def _time_or_days(ev: dict, day: date) -> str:
    if ev["all_day"] or (ev["end"] - ev["start"]) >= pd.Timedelta(hours=14):
        last = (ev["end"] - pd.Timedelta(seconds=1)).date()
        return "all day" if ev["start"].date() == last else f"until {last:%a %b} {last.day}"
    return rules.fmt_range(ev["start"], ev["end"])


def _resources(ctx: ui.Context, day_live: pd.DataFrame, day: date) -> None:
    """Vehicles, rooms and lodge rooms in use, side by side."""
    ui.section("Vehicles & rooms")
    recs = day_live.to_dict("records")
    vehicles = sorted((v, _time_or_days(e, day), e["title"]) for e in recs for v in e["vehicles"])
    rooms = sorted((r, _time_or_days(e, day), e["title"]) for e in recs for r in e["rooms"]
                   if not str(r).lower().startswith("lodge room"))
    lodge = sorted({r for e in recs for r in e["rooms"] if str(r).lower().startswith("lodge room")})
    n_lodge = int((ctx.snap.resources["resource_type"] == "lodge room").sum())
    c_vehicles, c_rooms, c_lodge = st.columns([1.3, 1.3, 1], gap="small")
    with c_vehicles.container(border=True):
        st.markdown(f"{ui.cal_chip('vehicles')} <strong>{len({v[0] for v in vehicles})}</strong> "
                    "<span class='rb-muted'>in use</span>", unsafe_allow_html=True)
        st.markdown(_rows_html(vehicles[:6]) or "<span class='rb-muted'>No vehicles booked.</span>",
                    unsafe_allow_html=True)
        if len(vehicles) > 6:
            st.caption(f"{len(vehicles) - 6} more on Vehicles & rooms.")
    with c_rooms.container(border=True):
        st.markdown(f"<strong>Rooms</strong> <span class='rb-muted'>· {len(rooms)} "
                    f"booking{'' if len(rooms) == 1 else 's'}</span>", unsafe_allow_html=True)
        st.markdown(_rows_html(rooms[:6]) or "<span class='rb-muted'>No rooms booked.</span>", unsafe_allow_html=True)
        if len(rooms) > 6:
            st.caption(f"{len(rooms) - 6} more on Vehicles & rooms.")
    with c_lodge.container(border=True):
        st.markdown(f"{ui.cal_chip('lodge')} <strong>{len(lodge)}</strong>"
                    f"<span class='rb-muted'> of {n_lodge} rooms booked</span>", unsafe_allow_html=True)
        st.markdown("<span class='rb-muted'>" + (html.escape("Rooms " + ", ".join(
            r.replace("Lodge Room ", "") for r in lodge)) if lodge else "No lodge rooms booked.") + "</span>",
            unsafe_allow_html=True)


def _on_duty(ctx: ui.Context, day: date) -> None:
    ui.section("On duty")
    everyone = ui.on_day(ctx.snap.events, day)
    mod = everyone[everyone["event_type"] == "MOD"]
    managers = "; ".join(t.replace("MOD:", "").strip() for t in mod["title"]) if not mod.empty else ""
    off = rules.explode_staff(rules.active(ui.on_day(ctx.events, day)))
    off = off[off["event_type"] == "time off"] if not off.empty else off
    people = sorted({ctx.staff_name(s) for s in off["staff_id"]}) if not off.empty else []
    oncall = everyone[everyone["event_type"] == "on call"]
    flex = sorted({ctx.staff_name(s) for ids in oncall["staff"] for s in ids})
    st.markdown(ui._kv([("Manager on duty", managers or "None listed"), ("Time off", ", ".join(people) or "No one"),
                        ("On call", (", ".join(flex) + " (ski flex instructors)") if flex else "")]),
                unsafe_allow_html=True)


def _working(ctx: ui.Context, day: date) -> None:
    day_all = ui.on_day(rules.active(ctx.events), day)
    work = rules._work(day_all)
    work = work[work["start"].dt.date == day] if not work.empty else work
    with st.expander(f"Who's working ({work['staff_id'].nunique() if not work.empty else 0})",
                     icon=":material/badge:"):
        if work.empty:
            st.caption("No one is on the shared calendars for this day in this view.")
            return
        hours = rules.staff_daily_hours(day_all)
        hours = hours[hours["date"] == day].set_index("staff_id")["hours"].to_dict() if not hours.empty else {}
        staff = ctx.snap.staff.set_index("staff_id")
        rows = []
        for sid, grp in work.groupby("staff_id"):
            person = staff.loc[sid] if sid in staff.index else None
            rows.append({"Name": ctx.staff_name(sid), "Role": person["role"] if person is not None else "",
                         "Department": person["department"] if person is not None else "",
                         "First": rules.fmt_time(grp["start"].min()), "Last": rules.fmt_time(grp["end"].max()),
                         "Hours": round(hours.get(sid, 0.0), 2),
                         "On": "; ".join(dict.fromkeys(grp.sort_values("start")["title"])),
                         "ids": list(dict.fromkeys(grp.sort_values("start")["event_id"]))})
        table = pd.DataFrame(rows).sort_values(["Department", "Name"])
        ui.event_table(table.drop(columns=["ids"]), table["ids"], "home-duty", PAGE,
                       headings=[f"{n} · {day:%a %b} {day.day}" for n in table["Name"]],
                       hint="Tick a row to open everything that person is on that day.",
                       column_config={"Hours": st.column_config.NumberColumn(format="%.2f h"),
                                      "On": st.column_config.TextColumn("Scheduled on", width="large")})


def _next_day(ctx: ui.Context, day: date, on: set[str]) -> None:
    nxt = day + timedelta(days=1)
    evs = calendars.visible(rules.active(ctx.fold_ski(ui.on_day(ctx.events, nxt))), on)
    evs = evs[~evs["event_type"].isin(ui.TIMELINE_HIDE)]
    counts = ui.calendar_counts(evs)
    chips = "".join(ui.cal_chip(k, f"{calendars.label(k)} {counts[k]}") for k in C.CALENDARS if counts.get(k))
    c1, c2 = st.columns([5, 1.2], vertical_alignment="center")
    c1.markdown(f"<div class='rb-legend'><strong>{nxt:%A}:</strong>&nbsp;{chips or '<span class=rb-muted>nothing yet</span>'}"
                "</div>", unsafe_allow_html=True)
    c2.button(f"Open {nxt:%A}", key="home_nextday", on_click=ui.shift_day, args=(1,), icon=":material/arrow_forward:",
              type="tertiary")


def _program_links(ctx: ui.Context, day: date) -> None:
    page = ui.PAGES.get("programs")
    if page is None:
        return
    ui.section("Program schedules")
    st.caption("Each program's own view, with how much it has on in the next 7 days: the ski board by "
               "instructor, the school district term, lodge nights, vehicles and volunteers.")
    week = ctx.fold_ski(ui.in_range(ctx.events, day, day + timedelta(days=6)))
    counts = ui.calendar_counts(week[~week["event_type"].isin(ui.TIMELINE_HIDE)])
    keys = [k for k, cal in C.CALENDARS.items() if cal.get("view") != "week" or counts.get(k)]
    keys = [k for k in keys if k not in ("other", "estimates")]
    with st.container(key="home_links", horizontal=True, gap="small"):
        for k in keys:
            st.page_link(page, label=f"{calendars.label(k)} · {counts.get(k, 0)}", icon=":material/event_note:",
                         query_params={"cal": k})


def render(ctx: ui.Context) -> None:
    with st.expander("Accessibility & display", icon=":material/accessibility_new:", key="home_access"):
        ui.access_panel("home")
    day = ui.current_day(ctx)
    _toolbar(ctx, day)
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                   f"{ctx.last_day.day}, {ctx.last_day.year}; this day may be incomplete.")
    day_events = ui.on_day(ctx.events, day)
    day_live = rules.active(day_events)
    conflicts = ui.active_violations(ctx)
    conflicts = conflicts[conflicts["date"] == day] if not conflicts.empty else conflicts
    attention = ctx.attention
    if not attention.empty:
        attention = attention[(attention["date"] == day) & attention["event_id"].isin(set(day_events["event_id"]))]
    _attention(ctx, conflicts, attention)
    ui.banner_line(day_events, day, PAGE)
    # From here on each ski lesson counts once (the sheet's row, not its Salesforce copy).
    shown = ctx.fold_ski(day_events)
    day_live = rules.active(shown)
    _stats(day_live)

    on = ui.calendar_picker_compact(day_live[~day_live["event_type"].isin(ui.TIMELINE_HIDE)], key="home_cals")
    ski_note = (" Ski lessons come from the ski sheet, each with its instructor; the Salesforce sign-ups for "
                "the same lessons are on the Ski & Snowboard schedule." if len(shown) < len(day_events) else "")
    view = _view_choice()
    if view == "Time blocks":
        _overlay(ctx, calendars.visible(shown, on), day)
        st.caption("Each program sits in the time block its lesson starts in (staff set-up time left out), using "
                   "Recreation's blocks; Early and Evening hold the rest. ⚠ and an orange edge = a conflict or "
                   "something it still needs, said in words under it. A busy calendar shows one counted item per block. "
                   "Select any item for details." + ski_note)
    elif view == "List":
        ui.day_list(calendars.visible(shown, on), day, ctx, PAGE)
        st.caption(f"Who: {people.LEGEND}. Select any item for details. A busy calendar (a ski morning) shows one counted item per time "
                   "slot. Staff shifts, manager on duty, on call and time off are listed below." + ski_note)
    else:
        ui.day_timeline(calendars.visible(shown, on), day, ctx, PAGE)
        st.caption(f"Who: {people.LEGEND}. Click a bar or an all-day item for details, or show the day as a "
                   "list to use the keyboard. "
                   "A busy calendar (a ski morning) shows one counted block per time slot. Dashed outline = on hold or requested, dotted = draft or estimate. Staff shifts, manager "
                   "on duty, on call and time off are listed below, not on the timeline." + ski_note)
    _next_day(ctx, day, on)

    _on_duty(ctx, day)
    _working(ctx, day)
    _resources(ctx, day_live, day)
    _program_links(ctx, day)
    ui.keep_day_in_address(day)
    ui.show_details(ctx, PAGE)
