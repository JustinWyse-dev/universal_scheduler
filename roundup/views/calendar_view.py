"""Calendar: month / week / day / list views with filters, colored by department."""
from __future__ import annotations

import hashlib
import html

import pandas as pd
import streamlit as st
from streamlit_calendar import calendar

from .. import config as C
from .. import ui

# Holds, requests, drafts and estimates differ by border style, background and a
# text prefix, not just color.
_CSS = f"""
.fc {{ font-family: {C.BODY_FONT_STACK}; }}
.fc .fc-toolbar-title {{ font-family: {C.HEADING_FONT_STACK}; color: {C.NAVY}; font-weight: 700; }}
.fc .fc-button-primary {{ background: {C.NAVY}; border-color: {C.NAVY}; text-transform: uppercase;
  font-weight: 700; letter-spacing: .03em; }}
.fc .fc-button-primary:not(:disabled).fc-button-active {{ background: {C.INK}; border-color: {C.INK}; }}
.fc-event {{ border-width: 2px !important; }}
.fc-event.rb-hold, .fc-event.rb-request {{ border-style: dashed !important; }}
.fc-event.rb-draft, .fc-event.rb-estimate {{ border-style: dotted !important; border-width: 3px !important; }}
.fc-event.rb-estimate {{ background-image: repeating-linear-gradient(135deg, rgba(0,60,105,.10) 0 6px,
  transparent 6px 12px) !important; }}
.fc-event.rb-cancelled .fc-event-title {{ text-decoration: line-through; }}
.fc-event.rb-cancelled {{ opacity: .75; }}
.fc .fc-timegrid-more-link, .fc .fc-daygrid-more-link {{ color: {C.NAVY}; font-weight: 700; }}
"""


def _fc_event(ev, staff_names: dict[str, str]) -> dict:
    dept = C.DEPARTMENTS.get(ev["department"], C.DEPARTMENTS[C.UNASSIGNED])
    status = C.STATUSES.get(ev["status"], C.STATUSES["confirmed"])
    confirmed = ev["status"] == "confirmed"
    prefix = "" if confirmed else f"{status['icon']} {status['label'].upper()} · "
    classes = [f"rb-{ev['status']}"]
    return {
        "id": ev["event_id"],
        "title": f"{prefix}{ev['title']}",
        "start": ev["start"].strftime("%Y-%m-%d" if ev["all_day"] else "%Y-%m-%dT%H:%M:%S"),
        "end": ev["end"].strftime("%Y-%m-%d" if ev["all_day"] else "%Y-%m-%dT%H:%M:%S"),
        "allDay": bool(ev["all_day"]),
        "backgroundColor": dept["bg"] if confirmed else C.WHITE,
        "borderColor": dept["bg"] if dept["bg"] not in (C.WHITE, "#E7E7E8", "#D9E2E9") else C.GREY,
        "textColor": dept["text"] if confirmed else C.INK,
        "classNames": classes,
        "extendedProps": {"department": ev["department"], "status": status["label"],
                          "staff": ", ".join(staff_names.get(s, s) for s in ev["staff"][:6])},
    }


def _filters(events: pd.DataFrame, ctx: ui.Context) -> pd.DataFrame:
    with st.expander("Filters", expanded=True, icon=":material/filter_list:"):
        c = st.columns(4)
        depts = c[0].multiselect("Department", sorted(events["department"].unique()), key="cal_dept")
        sources = c[1].multiselect("Source", sorted(events["source"].unique()),
                                   format_func=lambda s: C.SOURCES.get(s, s), key="cal_source")
        locs = c[2].multiselect("Location", sorted(l for l in events["location"].unique() if l), key="cal_loc")
        codes = sorted({code for pc in events["program_code"] for code in pc.split("/") if code})
        progs = c[3].multiselect("Program", codes, format_func=lambda k: f"{k} · {C.PROGRAMS[k]['name']}"
                                 if k in C.PROGRAMS else k, key="cal_prog")
        c = st.columns(4)
        staff_ids = sorted({s for ids in events["staff"] for s in ids}, key=ctx.staff_name)
        people = c[0].multiselect("Staff", staff_ids, format_func=ctx.staff_name, key="cal_staff")
        types = c[1].multiselect("Event type", sorted(events["event_type"].unique()), key="cal_type")
        statuses = c[2].multiselect("Status", [s for s in C.STATUSES if s in set(events["status"])],
                                    format_func=ui.status_text, key="cal_status")
        text = c[3].text_input("Search", placeholder="Title, group, notes…", key="cal_text")
        show_cancelled = st.toggle("Show cancelled", value=False, key="cal_cancelled")
    df = events if show_cancelled or "cancelled" in statuses else events[events["status"] != "cancelled"]
    if depts:
        df = df[df["department"].isin(depts)]
    if sources:
        df = df[df["source"].isin(sources)]
    if locs:
        df = df[df["location"].isin(locs)]
    if progs:
        df = df[df["program_code"].apply(lambda pc: bool(set(pc.split("/")) & set(progs)))]
    if people:
        df = df[df["staff"].apply(lambda s: bool(set(s) & set(people)))]
    if types:
        df = df[df["event_type"].isin(types)]
    if statuses:
        df = df[df["status"].isin(statuses)]
    if text:
        t = text.lower()
        hay = (df["title"] + " " + df["group_name"] + " " + df["notes"] + " " + df["location"]).str.lower()
        df = df[hay.str.contains(t, regex=False)]
    return df


def _legend(events: pd.DataFrame) -> None:
    depts = [d for d in C.DEPARTMENTS if d in set(events["department"])]
    chips = " ".join(f"{ui.dept_chip(d)}<span class='rb-muted'>{html.escape(d)}</span>&nbsp;&nbsp;" for d in depts)
    stats = " ".join(ui.status_badge(s) for s in C.STATUSES)
    st.markdown(f"<div class='rb-line'>{chips}</div><div class='rb-line'>{stats} "
                "<span class='rb-muted'>· Confirmed = solid fill; pending = white with a dashed or dotted border "
                "and the status in the title</span></div>", unsafe_allow_html=True)


def render(ctx: ui.Context) -> None:
    st.title("Calendar")
    events = _filters(ctx.events, ctx)
    _legend(events)
    names = dict(zip(ctx.snap.staff["staff_id"], ctx.snap.staff["name"]))
    fc_events = [_fc_event(ev, names) for ev in events.to_dict("records")]
    options = {
        "initialView": "timeGridWeek", "initialDate": ctx.default_day.isoformat(),
        "headerToolbar": {"left": "prev,next today", "center": "title",
                          "right": "dayGridMonth,timeGridWeek,timeGridDay,listWeek"},
        "buttonText": {"today": "Today", "month": "Month", "week": "Week", "day": "Day", "list": "List"},
        "slotMinTime": "06:00:00", "slotMaxTime": "22:30:00", "scrollTime": "08:00:00", "nowIndicator": True,
        "firstDay": 1, "eventDisplay": "block", "dayMaxEvents": 4, "eventMaxStack": 3, "height": 760,
        "navLinks": True, "moreLinkClick": "day",
        "eventTimeFormat": {"hour": "numeric", "minute": "2-digit", "meridiem": "short"},
    }
    digest = hashlib.md5("|".join(sorted(events["event_id"])).encode()).hexdigest()[:8]
    state = calendar(events=fc_events, options=options, custom_css=_CSS, callbacks=["eventClick"],
                     key=f"cal-{ctx.snap.mode}-{digest}")
    clicked = None
    if isinstance(state, dict) and state.get("callback") == "eventClick":
        clicked = state.get("eventClick", {}).get("event", {}).get("id")
    if clicked:
        st.session_state["cal_selected"] = clicked
    selected = st.session_state.get("cal_selected")
    ev = ctx.event(selected) if selected else None
    st.markdown("### Event details")
    if ev is None:
        st.caption("Click an event in the calendar to see its details, who needs to know and a link to the source.")
    else:
        with st.container(border=True):
            st.markdown(f"**{ui._md(ev['title'])}**")
            ui.event_detail(ev, ctx, key="cal")
    st.markdown("### Download this view")
    ui.downloads(events, ctx, "calendar", key="cal")
