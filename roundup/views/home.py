"""Home: the day at a glance, calm and in order of importance.

Every role starts with "To do" (roundup/todo.py): what's waiting on them, most urgent first, each with
where to do it (Confirm and Can't make it right here for a shift; "Pick it up" for a shift a manager
offered them, views/offer.py). A manager then sees the shifts they offered and who took them.

For the people who plan (Leadership, program managers, the volunteer team, lodge and groups): then a row
of numbers for the day (tiles), filters (calendars, how to show the day, only what needs attention, and for
a program manager their own program or the whole center), then the schedule with a narrow rail beside it:
the few things that need attention first, who is on duty, and availability answers waiting. Everything
else (tomorrow, who's working, vehicles and rooms) is one tab away under the schedule.

For a staff member or a volunteer: then their own day ("My day") and what's coming up, each booking a button
that opens its details. One they said they can't make stays listed, muted, with "I can make it after all".
With nothing to do and nothing booked, one empty state with the next step ("Tell us when you're free").

The tiles count what they open: red is a lesson or program with no instructor; a duty or shift with nobody on
it needs people (orange). The approvals tile is the one count To do and the menu show (avail.to_approve).

The day is shared with Calendar and Program schedules and kept in the address. Ski lessons show once:
from the ski sheet (with the instructor) on days it covers, from Salesforce on days it doesn't yet
(ui.Context.fold_ski).
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import calendars
from .. import config as C
from .. import avail, icons, offers, overlay, people, planning, readiness, rules, todo, ui
from .. import needs as needs_mod
from .. import store as rstore
from . import answer, offer
from .my_schedule import UNMATCHED, given_up
from .programs import _cell

PAGE = "home"


# ---------------------------------------------------------------------------
# To do: the first thing on Home for every role (roundup/todo.py says what's on it)
# ---------------------------------------------------------------------------
TODO_ALL = "home_todo_all"
_PAGE_ICONS = {"my-availability": ":material/event_available:", "team": ":material/groups:",
               "assign": ":material/assignment_ind:", "needs": ":material/person_search:",
               "conflicts": ":material/warning:", "prepare": ":material/upload_file:", "my": ":material/person:",
               "programs": ":material/view_timeline:"}


def _toggle_all() -> None:
    st.session_state[TODO_ALL] = not st.session_state.get(TODO_ALL, False)


def _todo_text(t: todo.Todo) -> str:
    """The words of one row: icon, what to do, and when it's due with one line of detail. HTML."""
    when = (f"<span class='rb-todo-when rb-todo-u{t.urgency}'>{html.escape(t.when)}</span>" if t.when else "")
    info = "<span class='rb-todo-when'>For your information</span>" if t.info else ""
    meta = " · ".join(x for x in (info, when, html.escape(t.detail)) if x)
    return (f"<div class='rb-todo'>{icons.icon(t.icon)}<div class='rb-todo-text'>"
            f"<div class='rb-todo-title'>{html.escape(t.title)}</div>"
            + (f"<div class='rb-todo-meta'>{meta}</div>" if meta else "") + "</div></div>")


STAFFING = ("instructor", "staff")


def can_offer_now(ctx: ui.Context, event_id: str) -> bool:
    """Open needs can open this shift's Who could cover (?offer=) for "Find someone": it's published and still
    needs an instructor or someone on it, and this role may offer that. Volunteer spots don't count: they'd
    open "Offer to volunteers", with nobody to assign. Otherwise (a draft; a shift still covered by someone
    else, short only of volunteers) "Find someone" stays the Assignments page."""
    ev = ctx.by_id.get(event_id)
    return ev is not None and any(k in STAFFING and rstore.can_offer(ctx.view.role, k)
                                  for k, _ in offers.offerable(ev))


def _todo_actions(ctx: ui.Context, t: todo.Todo, k: str) -> None:
    """Where to do it: Pick it up, Confirm and Can't make it right here, or a button to the page that does it."""
    if t.action == "offer":
        offer.pick_up(ctx, t, k)
    elif t.action == "confirm" and t.event_ids and t.event_ids[0] in ctx.by_id:
        answer.buttons(ctx, ctx.by_id[t.event_ids[0]], t.staff_id, k, name=t.title)
    elif t.action == "confirm_all":
        answer.confirm_all(ctx, t.event_ids, t.staff_id, f"{k}-all")
        ui.name_button(f"{k}-all", f"Confirm all: {t.title}")
    if t.action == "details" or (t.action in ("confirm", "assign", "offer") and t.event_ids):
        label = t.label if t.action == "details" else "Details"
        heading = t.title if len(t.event_ids) > 1 else ""
        st.button(label, key=f"{k}-see", type="tertiary", icon=":material/open_in_new:",
                  on_click=ui.open_details, args=(list(t.event_ids), PAGE, heading))
        ui.name_button(f"{k}-see", f"{label}: {t.title}")
    if t.action == "assign" and len(t.event_ids) == 1 and ui.PAGES.get("needs") is not None \
            and can_offer_now(ctx, t.event_ids[0]):
        # Find someone from what's open now: Open needs works out the need afresh and lists who is free
        # now (never someone who said they can't make it), to offer it to or assign.
        st.page_link(ui.PAGES["needs"], label=t.label or "Find someone", icon=_PAGE_ICONS["needs"],
                     query_params={"offer": t.event_ids[0]})
    elif t.page and ui.PAGES.get(t.page) is not None and t.action not in ("details", "offer"):
        st.page_link(ui.PAGES[t.page], label=t.label or "Open", icon=_PAGE_ICONS.get(t.page, ":material/arrow_forward:"),
                     query_params=t.params or None)


def _todo_row(ctx: ui.Context, t: todo.Todo, i: int) -> None:
    """One thing to do, at least 2.5rem tall: the words, then the buttons (beside them on a wide screen,
    under them on a phone)."""
    k = ui.wkey("todo", t.key, i)
    # Today's and late ones get the accent edge (rb_todo_u0); something for information never does.
    edge = 2 if t.info else t.urgency
    with st.container(key=f"rb_todo_u{edge}{'i' if t.info else ''}_{k}", border=True):
        if ui.is_phone():
            st.markdown(_todo_text(t), unsafe_allow_html=True)
            with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_todo_act_{k}"):
                _todo_actions(ctx, t, k)
            return
        words_col, act_col = st.columns([3, 2], vertical_alignment="center", gap="small")
        with words_col:
            st.markdown(_todo_text(t), unsafe_allow_html=True)
        with act_col, st.container(horizontal=True, gap="small", vertical_alignment="center",
                                   horizontal_alignment="right", key=f"rb_todo_act_{k}"):
            _todo_actions(ctx, t, k)


def _todo_panel(ctx: ui.Context, found: list[todo.Todo] | None = None, next_up: bool = True) -> None:
    """What this person has to do, most urgent first: the bottom line, then up to five rows ("Show all").
    With nothing to do, a staff member or volunteer is told what's next on their schedule, unless the page
    already lists it under the day or Coming up (`next_up` False)."""
    found = todo.items(ctx, dismissed=ui.dismissed()) if found is None else found
    ui.section("To do")
    answer.show_done()
    if not found:
        nxt = todo.next_up(ctx) if next_up else ""
        st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>Nothing to do. You're all set."
                    + (f"<br><span class='rb-muted'>{html.escape(nxt)}</span>" if nxt else "") + "</span></div>",
                    unsafe_allow_html=True)
        return
    st.markdown(f"<p class='rb-todo-sum'>{html.escape(todo.headline(found))}</p>", unsafe_allow_html=True)
    show_all = bool(st.session_state.get(TODO_ALL)) or len(found) <= todo.SHOWN + 1
    for i, t in enumerate(found if show_all else found[:todo.SHOWN]):
        _todo_row(ctx, t, i)
    if len(found) > todo.SHOWN + 1:
        st.button("Show fewer" if st.session_state.get(TODO_ALL) else f"Show all {len(found)}",
                  key="home_todo_more", on_click=_toggle_all, type="tertiary",
                  icon=":material/expand_less:" if st.session_state.get(TODO_ALL) else ":material/expand_more:")


OFFERS_SHOWN = 5


def _offered(ctx: ui.Context) -> None:
    """A manager's offered shifts that haven't happened yet: where each stands and who took it."""
    found = offer.mine(ctx)
    if not found:
        return
    ui.section("Shifts you offered")
    for i, (b, ev) in enumerate(found[:OFFERS_SHOWN]):
        k = ui.wkey("offered", b["batch"], i)
        with st.container(key=f"rb_offer_{k}", horizontal=True, gap="small", vertical_alignment="center"):
            st.markdown(offer.offer_line(ctx, b, ev), unsafe_allow_html=True, width="stretch")
            st.button("Details", key=f"{k}-see", type="tertiary", icon=":material/open_in_new:",
                      on_click=ui.open_details, args=([b["event_id"]], PAGE, ev["title"]))
            ui.name_button(f"{k}-see", f"Details: {ev['title']}")
            if b["open"]:
                offer.withdraw_button(ctx, b, ev, f"{k}-wd")
    if len(found) > OFFERS_SHOWN:
        st.caption(f"{len(found) - OFFERS_SHOWN} more on Open needs.")


# ---------------------------------------------------------------------------
# The day being shown (shared with Calendar and Program schedules)
# ---------------------------------------------------------------------------
def _picked() -> None:
    if st.session_state.get("home_pick"):
        ui.set_day(st.session_state["home_pick"])


def _toolbar(ctx: ui.Context, day: date, title: str = "Home") -> None:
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
            ui.show_title(title, f"{label}{day:%A, %B} {day.day}")
        st.date_input("Go to a day", value=None, key="home_pick", on_change=_picked, format="MM/DD/YYYY",
                      label_visibility="collapsed", width=round(180 * ui.text_scale()))


# ---------------------------------------------------------------------------
# Pieces
# ---------------------------------------------------------------------------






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
    icon, word, cls = ((icons.icon("warning"), "Conflict", "rb-attn") if conflict
                       else (icons.icon("info"), "To check", "rb-attn rb-attn-check"))
    fix = f"<span class='rb-fix'>Suggested fix: {html.escape(it['fix'])}</span>" if it["fix"] else ""
    c1, c2 = st.columns([6, 1.3], vertical_alignment="center", gap="small")
    c1.markdown(f"<div class='{cls}'><span class='rb-kind'>{icon} {word}: "
                f"{html.escape(it['head'])}.</span> {html.escape(it['text'])}{fix}</div>", unsafe_allow_html=True)
    key = ui.wkey("home-x", it["key"])
    c2.button("Details", key=key, type="tertiary", icon=":material/open_in_new:",
              on_click=ui.open_details, args=(it["ids"], PAGE, it["head"]))
    ui.name_button(key, f"Details: {it['head']}")


def _rail_attention(ctx: ui.Context, items: list[dict]) -> None:
    """The three most serious things on this day, then a way to all of them."""
    st.markdown(f"<div class='rb-rail-head'>{icons.icon('warning')}Needs attention</div>", unsafe_allow_html=True)
    if not items:
        st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}Nothing double-booked or against a scheduling rule "
                    "on this day.</div>", unsafe_allow_html=True)
        return
    for it in items[:3]:
        conflict = it["kind"] == "conflict"
        cls = "rb-attn" if conflict else "rb-attn rb-attn-check"
        word = "Conflict" if conflict else "To check"
        st.markdown(f"<div class='{cls}'><span class='rb-kind'>{word}: {html.escape(it['head'])}.</span> "
                    f"<span class='rb-muted'>{html.escape(it['text'])}</span></div>", unsafe_allow_html=True)
        key = ui.wkey("home-x", it["key"])
        st.button("Details", key=key, type="tertiary", icon=":material/open_in_new:",
                  on_click=ui.open_details, args=(it["ids"], PAGE, it["head"]))
        ui.name_button(key, f"Details: {it['head']}")
    if len(items) > 3:
        rest = items[3:]
        with st.expander(f"{len(rest)} more on this day"):
            for it in rest[:12]:
                _item(it)
    if ui.PAGES.get("conflicts") is not None:
        st.page_link(ui.PAGES["conflicts"], label="All conflicts", icon=":material/arrow_forward:")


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
                text = ("Conflict: " if it.conflict else "") + it.text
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
    """Vehicles, rooms and lodge rooms in use, side by side (the "Vehicles & rooms" tab)."""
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





def _working(ctx: ui.Context, day: date) -> None:
    """Everyone working this day, with their hours (the "Who's working" tab)."""
    day_all = ui.on_day(rules.active(ctx.events), day)
    work = rules._work(day_all)
    work = work[work["start"].dt.date == day] if not work.empty else work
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


def _next_day(ctx: ui.Context, events: pd.DataFrame, day: date, on: set[str]) -> None:
    nxt = day + timedelta(days=1)
    evs = calendars.visible(rules.active(ctx.fold_ski(ui.on_day(events, nxt))), on)
    evs = evs[~evs["event_type"].isin(ui.TIMELINE_HIDE)]
    counts = ui.calendar_counts(evs)
    chips = "".join(ui.cal_chip(k, f"{calendars.label(k)} {counts[k]}") for k in C.CALENDARS if counts.get(k))
    st.markdown(f"<div class='rb-legend'><strong>{nxt:%A, %B} {nxt.day}:</strong>&nbsp;"
                f"{chips or '<span class=rb-muted>nothing yet</span>'}</div>", unsafe_allow_html=True)
    st.button(f"Open {nxt:%A}", key="home_nextday", on_click=ui.shift_day, args=(1,), icon=":material/arrow_forward:",
              type="tertiary")


# ---------------------------------------------------------------------------
# The numbers for the day (tiles), per role
# ---------------------------------------------------------------------------
def _waiting(ctx: ui.Context) -> dict[str, list]:
    """What waits for this role's yes: the one count To do, Team availability, Assignments and the menu show
    (avail.waiting_for; avail.to_approve is the number), so Home says the same. A role that can't approve
    (store.RIGHTS) has nothing waiting for it."""
    return avail.waiting_for(ctx) if ctx.can("approve") else {}


def _after_number(found: dict, tail: str) -> str:
    """avail.label's words without the number in front, for a tile or line that shows the number first:
    "availability answers to approve", or for several kinds "to approve: 1 availability answer and 1
    time-off request"."""
    words = avail.label(found, tail)
    return words.split(" ", 1)[1] if words else tail


def _go_team() -> None:
    st.session_state["_rb_goto"] = "team"


def _tile_button(i: int, t: dict, day: date) -> None:
    """One number of the day. Clicking it opens the events it counts (never a dead end)."""
    ids = [str(x) for x in dict.fromkeys(t.get("ids", []))]
    heading = f"{t['label'][:1].upper()}{t['label'][1:]} · {day:%a %b} {day.day}"
    kwargs: dict = {"on_click": ui.open_details, "args": (ids, PAGE, heading)} if ids else {}
    if t.get("page"):
        kwargs = {"on_click": _go_team}
    st.button(f"**{t['n']}** {t['label']}", key=f"rb_kpi_{t.get('tone', 'n')}_{i}", icon=icons.md(t["icon"]),
              disabled=not kwargs, width="stretch",
              help=("Open the list" if ids else "Open Team availability" if t.get("page") else None), **kwargs)


def _says(n: int, one: str, many: str) -> str:
    """A tile's words after its number, in a real plural: 'lodge room booked' for 1, 'lodge rooms booked'."""
    return one if n == 1 else many


def _is_lodge(room) -> bool:
    return str(room).lower().startswith("lodge room")


def _lodge_tile(recs: list[dict]) -> dict:
    """Lodge rooms booked on the day, each room once; opens the bookings that hold them."""
    lodge_ev = [e for e in recs if any(_is_lodge(r) for r in e["rooms"])]
    n = len({r for e in lodge_ev for r in e["rooms"] if _is_lodge(r)})
    return {"n": n, "label": _says(n, "lodge room booked", "lodge rooms booked"), "icon": "lodge",
            "ids": [e["event_id"] for e in lodge_ev]}


def day_tiles(ctx: ui.Context, day_live: pd.DataFrame, conflicts: pd.DataFrame, found: pd.DataFrame,
              day: date, events: pd.DataFrame | None = None) -> list[dict]:
    """The day's numbers for this role, each with the words after it ("label") and the events it opens
    ("ids"), or the page it opens ("page"). `events` is what the role looks at (ctx.events when None)."""
    role = ctx.view.role
    progs = day_live[day_live["event_type"].isin(C.PROGRAM_EVENT_TYPES)]
    work = rules._work(day_live)
    conf_ids = [i for v in conflicts["event_ids"] for i in v] if not conflicts.empty else []
    n_conf = len(conflicts)

    def need_ids(*kinds: str) -> list:
        return list(found.loc[found["kind"].isin(kinds), "event_id"]) if not found.empty else []

    # The same statuses as every card: red = a lesson or program nobody is teaching; orange = short of
    # volunteers, staff or a horse, or a duty or shift with nobody on it (it needs someone, but it isn't a lesson).
    sts = readiness.statuses(day_live, ctx.volunteer_ids)
    types = dict(zip(day_live["event_id"], day_live["event_type"])) if not day_live.empty else {}
    no_one = [i for i, s in sts.items() if s.applies and s.key == readiness.NO_INSTRUCTOR]
    no_inst = [i for i in no_one if types.get(i) in todo.TEACH_TYPES]
    vol_ids = ([i for i, s in sts.items() if s.applies and s.key == readiness.NEEDS]
               + [i for i in no_one if i not in no_inst]
               if role != "Volunteer team" else list(dict.fromkeys(need_ids("volunteers"))))
    conf = {"n": n_conf, "label": "conflict" if n_conf == 1 else "conflicts", "icon": "warning", "ids": conf_ids,
            "tone": "k" if n_conf else "g"}
    red = {"n": len(no_inst), "label": "has no instructor" if len(no_inst) == 1 else "have no instructor",
           "icon": "needs", "ids": no_inst, "tone": "r" if no_inst else "g"}
    short = "volunteers" if role == "Volunteer team" else "people"
    orange = {"n": len(vol_ids), "label": f"needs more {short}" if len(vol_ids) == 1 else f"need more {short}",
              "icon": "volunteer", "ids": vol_ids, "tone": "o" if vol_ids else "g"}
    programs = {"n": len(progs), "label": _says(len(progs), "program, group or lesson", "programs, groups & lessons"),
                "icon": "date", "ids": list(progs["event_id"])}
    if role == "Volunteer team":
        on = work[work["staff_id"].isin(ctx.volunteer_ids)] if not work.empty else work
        n_on = on["staff_id"].nunique() if not on.empty else 0
        tiles = [{"n": n_on, "label": _says(n_on, "volunteer on shift", "volunteers on shift"),
                  "icon": "volunteer", "ids": list(on["event_id"]) if not on.empty else []}, orange, programs, conf]
    elif role == "Lodge & operations":
        recs = day_live.to_dict("records")
        veh_ev = [e for e in recs if e["vehicles"]]
        room_ev = [e for e in recs if any(not _is_lodge(r) for r in e["rooms"])]
        n_veh = len({v for e in veh_ev for v in e["vehicles"]})
        n_rooms = sum(1 for e in room_ev for r in e["rooms"] if not _is_lodge(r))
        tiles = [_lodge_tile(recs),
                 {"n": n_veh, "label": _says(n_veh, "vehicle in use", "vehicles in use"), "icon": "vehicle",
                  "ids": [e["event_id"] for e in veh_ev]},
                 {"n": n_rooms, "label": _says(n_rooms, "room booking", "room bookings"), "icon": "room",
                  "ids": [e["event_id"] for e in room_ev]}, conf]
    elif role == "Group reservations":
        groups = day_live[day_live["event_type"].isin(C.GROUP_EVENT_TYPES)]
        # On hold or requested from this day through the next two weeks: what To do asks them to follow up on.
        held = todo.on_hold(ctx.events if events is None else events, day)
        tiles = [{"n": len(groups), "label": _says(len(groups), "group", "groups"), "icon": "group",
                  "ids": list(groups["event_id"])},
                 {"n": len(held), "label": f"on hold or requested, next {todo.HOLD_DAYS} days", "icon": "waiting",
                  "ids": list(held["event_id"]) if not held.empty else []},
                 _lodge_tile(day_live.to_dict("records")), conf]
    else:
        working = work["staff_id"].nunique() if not work.empty else 0
        second = {"n": working, "label": "people working" if working != 1 else "person working", "icon": "staff",
                  "ids": list(work["event_id"]) if not work.empty else []}
        if role == "Program manager":
            found = _waiting(ctx)
            waiting = avail.to_approve(found)
            second = {"n": waiting, "icon": "approve", "label": _after_number(found, "to approve"),
                      "tone": "o" if waiting else "n", "page": "team" if ui.PAGES.get("team") is not None else ""}
        tiles = [programs, second, red, orange, conf]
    return tiles


def _tiles(ctx: ui.Context, day_live: pd.DataFrame, conflicts: pd.DataFrame, found: pd.DataFrame,
           day: date, events: pd.DataFrame | None = None) -> None:
    tiles = day_tiles(ctx, day_live, conflicts, found, day, events)
    with st.container(key="rb_kpis", horizontal=True):
        for i, t in enumerate(tiles):
            _tile_button(i, t, day)
    if st.session_state.pop("_rb_goto", None) == "team" and ui.PAGES.get("team") is not None:
        st.switch_page(ui.PAGES["team"])


# ---------------------------------------------------------------------------
# The rail beside the schedule
# ---------------------------------------------------------------------------
def _rail_duty(ctx: ui.Context, day: date) -> None:
    everyone = ui.on_day(ctx.snap.events, day)
    mod = everyone[everyone["event_type"] == "MOD"]
    managers = "; ".join(t.replace("MOD:", "").strip() for t in mod["title"]) if not mod.empty else ""
    off = rules.explode_staff(rules.active(ui.on_day(ctx.events, day)))
    off = off[off["event_type"] == "time off"] if not off.empty else off
    n_off = off["staff_id"].nunique() if not off.empty else 0
    oncall = everyone[everyone["event_type"] == "on call"]
    n_call = len({s for ids in oncall["staff"] for s in ids})
    st.markdown(f"<div class='rb-rail-head'>{icons.icon('staff')}On duty</div>", unsafe_allow_html=True)
    st.markdown(ui._kv([("Manager", managers or "None listed"),
                        ("Time off", ui.plural(n_off, "person", "people") if n_off else "No one"),
                        *([("On call", ui.plural(n_call, "ski flex instructor"))] if n_call else [])]),
                unsafe_allow_html=True)


def _rail_availability(ctx: ui.Context) -> None:
    """Program managers, the volunteer team and Leadership: how open requests are going, and for a role that
    approves (a program manager) what waits for its yes, counted as the tile and To do count it."""
    if ctx.view.role not in ("Program manager", "Volunteer team", "Leadership"):
        return
    reqs = ctx.plans.availability_requests
    reqs = reqs[reqs["status"] == "open"] if reqs is not None and not reqs.empty else pd.DataFrame()
    if ctx.view.role == "Volunteer team" and not reqs.empty:
        reqs = reqs[reqs["audience"] == "volunteers"]
    if ctx.view.role == "Program manager" and not reqs.empty:
        reqs = reqs[(reqs["audience"] == "instructors")
                    & reqs["department"].fillna("").isin([*ctx.view.programs, ""])]
    found = _waiting(ctx)
    waiting = avail.to_approve(found)
    if reqs.empty and not waiting:
        return
    st.markdown(f"<div class='rb-rail-head'>{icons.icon('available')}Availability</div>", unsafe_allow_html=True)
    lines = []
    for r in (reqs.sort_values("due_day").head(2).to_dict("records") if not reqs.empty else []):
        p = avail.progress(avail.status_table(ctx.plans, ctx.snap.staff, r, names=False))
        lines.append(f"<div class='rb-line'><strong>{html.escape(r['title'])}</strong><br>"
                     f"<span class='rb-muted'>{p['sent']} of {p['total']} sent · "
                     f"{html.escape(avail.due_text(r, ui.today(ctx)))}</span></div>")
    if waiting:
        lines.append(f"<div class='rb-line'>{icons.icon('waiting')}<strong>{waiting}</strong> "
                     f"{html.escape(_after_number(found, 'waiting for approval'))}</div>")
    st.markdown("".join(lines), unsafe_allow_html=True)
    if ui.PAGES.get("team") is not None:
        st.page_link(ui.PAGES["team"], label="Team availability", icon=":material/arrow_forward:")


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
def _filters(ctx: ui.Context, day_live: pd.DataFrame) -> tuple[set[str], str, bool]:
    """Calendars (folded into one button), how to show the day, and "Only what needs attention"."""
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_filters"):
        pickable = day_live[~day_live["event_type"].isin(ui.TIMELINE_HIDE)]
        n_cals = len([k for k, n in ui.calendar_counts(pickable).items() if n])
        n_on = len([k for k in ui.cal_on() if ui.calendar_counts(pickable).get(k)])
        with st.popover(f"Calendars · {n_on} of {n_cals}", icon=":material/filter_list:"):
            on = ui.calendar_picker_compact(pickable, key="home_cals")
        view = _view_choice()
        focus = st.toggle("Only what needs attention", key="home_focus",
                          help="Show only the programs with a conflict or a need (an instructor, staff, a horse "
                               "or volunteers).")
        if _can_widen(ctx):
            st.toggle("Whole center", key="home_whole",
                      help=f"Your programs ({ui.programs_phrase(ctx.view.programs)}) are shown first. Turn this on to see every "
                           "calendar at NAC.")
    return on, view, focus


def _can_widen(ctx: ui.Context) -> bool:
    return bool(ctx.view.programs)


def _whole_center(ctx: ui.Context) -> bool:
    """A program manager starts on their own program; one switch (with the filters) shows the whole center.
    Read before the switch is drawn, since the day's numbers depend on it."""
    return _can_widen(ctx) and bool(st.session_state.get("home_whole"))


# ---------------------------------------------------------------------------
# A staff member's or volunteer's own day
# ---------------------------------------------------------------------------
SOON_SHOWN = 8  # Coming up rows before "N more on My schedule"


def _my_items(ctx: ui.Context, evs: pd.DataFrame, day: date, *, dated: bool = False,
              gone: set[str] | frozenset = frozenset()) -> None:
    """Everything a person is on (shifts too), each a button that opens its details; under Coming up
    (`dated`) each starts with its day. Each card shows its status the same way as the Calendar
    (roundup/readiness.py). One they said they can't make (an id in `gone`) stays, muted, saying so, with
    "I can make it after all" while it hasn't started: a tap by mistake is easy to take back."""
    now = answer.now(ctx) if gone else None
    sid = ctx.view.staff_id
    for n, e in enumerate(evs.to_dict("records")):
        start = pd.Timestamp(e["start"])
        when = _time_or_days(e, start.date() if dated else day)
        when = f"{start:%a %b} {start.day} · {when}" if dated else when
        k = ui.wkey("soon" if dated else "my", day, n, e["event_id"])
        cal = e.get("cal") or "other"
        if e["event_id"] in gone:
            # Grey (the "-sx-" card) and the words say why: never the color alone.
            st.button(f"**{ui._md(when)}** · You said you can't make it · {ui._md(e['title'])}",
                      key=f"evb-{cal}-c-sx-{k}", on_click=ui.open_details, args=([e["event_id"]], PAGE, e["title"]),
                      width="stretch")
            if answer.can_answer(ctx, sid) and answer.answerable(e, now):
                with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_gone_{k}"):
                    answer.buttons(ctx, e, sid, f"home-gone-{k}", state="declined", name=answer.words(e))
            continue
        status = "" if e["status"] in ("confirmed", "cancelled") else f"{ui.status_text(e['status'])} · "
        label = f"**{ui._md(when)}** · {status}{ui._md(ui.card_text(e, ctx, names=True))}"
        flag = ui.status_flag(ctx.status(e), e["event_id"] in ctx.conflict_ids)
        st.button(label, key=f"evb-{cal}-{ui.card_flag(e['status'])}-{flag}-{k}",
                  on_click=ui.open_details, args=([e["event_id"]], PAGE, e["title"]), width="stretch")


def _with_given_up(evs: pd.DataFrame, gone: pd.DataFrame) -> pd.DataFrame:
    """A person's bookings and the ones they said they can't make, in time order (each once)."""
    if gone.empty:
        return evs.sort_values(["start", "title"])
    both = pd.concat([evs, gone[~gone["event_id"].isin(set(evs["event_id"]))]], ignore_index=True)
    return both.sort_values(["start", "title"])


def _nothing_booked(ctx: ui.Context, day: date) -> None:
    """The one empty state for a person with nothing to do and nothing booked this day or the next 7, with
    the next step: telling Roundup when they're free."""
    nxt = todo.next_up(ctx)
    later = nxt.startswith("Next on your schedule")
    last = day + timedelta(days=7)
    title = f"Nothing booked through {last:%a %b} {last.day}." if later else "Nothing booked yet."
    line = nxt if later else "When you're booked on a lesson or shift, it shows here."
    st.markdown(f"<div class='rb-empty-state'>{icons.icon('date')}<span>{html.escape(title)}"
                f"<br><span class='rb-muted'>{html.escape(line)}</span></span></div>", unsafe_allow_html=True)
    if ui.PAGES.get("my-availability") is not None:
        st.page_link(ui.PAGES["my-availability"], label="Tell us when you're free",
                     icon=_PAGE_ICONS["my-availability"])


def _personal(ctx: ui.Context) -> None:
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    person = ctx.snap.staff[ctx.snap.staff["staff_id"] == ctx.view.staff_id]
    # Not greeted by name when "View as" picked them by number (real data with volunteer names off).
    name = person.iloc[0]["name"] if not person.empty and not ctx.view.hide_name else ""
    first = name.split()[0] if name else ""
    _toolbar(ctx, day, title="My day")
    if not ctx.view.staff_id:
        st.info(UNMATCHED, icon=":material/link_off:")
        return
    sid = ctx.view.staff_id
    mine = rules.active(ui.on_day(ctx.events, day))
    mine = mine[planning.on_mask(mine, sid)]
    soon = rules.active(ui.in_range(ctx.events, day + timedelta(days=1), day + timedelta(days=7)))
    soon = soon[planning.on_mask(soon, sid)].sort_values("start")
    # What they said they can't make: off it now, but still listed (muted) so they can take it back.
    gone = given_up(ctx, sid, day, day + timedelta(days=7))
    gone_day = gone[gone["start"].dt.date <= day] if not gone.empty else gone
    gone_soon = gone[gone["start"].dt.date > day] if not gone.empty else gone
    found = todo.items(ctx, dismissed=ui.dismissed())
    if not found and mine.empty and soon.empty and gone.empty:
        # Nothing to do and nothing booked: one empty state with the next step, not three in a row.
        ui.section("To do")
        answer.show_done()
        _nothing_booked(ctx, day)
    else:
        # What's waiting on them comes first: availability they've been asked for, shifts to confirm. What's
        # next on their schedule is said there only when the page doesn't list it below.
        _todo_panel(ctx, found, next_up=soon.empty and gone_soon.empty)
        ui.section(f"{'Today' if day == today else f'{day:%A}'}" + (f", {first}" if first and day == today else ""))
        if mine.empty and gone_day.empty:
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('date')}<span>Nothing on your schedule this day."
                        "</span></div>", unsafe_allow_html=True)
        else:
            _my_items(ctx, _with_given_up(mine, gone_day), day, gone=set(gone_day["event_id"]))
        ui.section("Coming up")
        later = _with_given_up(soon, gone_soon)
        if later.empty:
            st.caption("Nothing on your schedule in the next 7 days.")
        else:
            _my_items(ctx, later.head(SOON_SHOWN), day, dated=True, gone=set(gone_soon["event_id"]))
            if len(later) > SOON_SHOWN:
                st.caption(f"{len(later) - SOON_SHOWN} more on My schedule.")
    if ui.PAGES.get("my") is not None:
        st.page_link(ui.PAGES["my"], label="My schedule", icon=":material/arrow_forward:")
    ui.keep_day_in_address(day)
    ui.show_details(ctx, PAGE)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def render(ctx: ui.Context) -> None:
    if ctx.view.role in ("Staff member", "Volunteer"):
        _personal(ctx)
        return
    day = ui.current_day(ctx)
    _toolbar(ctx, day)
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                   f"{ctx.last_day.day}, {ctx.last_day.year}; this day may be incomplete.")
    _todo_panel(ctx)
    _offered(ctx)
    whole = _whole_center(ctx)
    events = ctx.snap.events if whole else ctx.events
    day_events = ui.on_day(events, day)
    conflicts = ui.active_violations(ctx)
    if whole:
        conflicts = ctx.violations[(ctx.violations["severity"] == "conflict")
                                   & ~ctx.violations["key"].isin(ui.dismissed())] if not ctx.violations.empty else conflicts
    conflicts = conflicts[conflicts["date"] == day] if not conflicts.empty else conflicts
    attention = ctx.attention
    if not attention.empty:
        attention = attention[(attention["date"] == day) & attention["event_id"].isin(set(day_events["event_id"]))]
    # From here on each ski lesson counts once (the sheet's row, not its Salesforce copy).
    shown = ctx.fold_ski(day_events)
    day_live = rules.active(shown)
    found = needs_mod.open_needs(day_live, day, day)
    _tiles(ctx, day_live, conflicts, found, day, events)
    on, view, focus = _filters(ctx, day_live)
    if focus:
        ids = set(found["event_id"]) | {i for v in conflicts["event_ids"] for i in v} | set(attention["event_id"])
        shown = shown[shown["event_id"].isin(ids)]
    items = _items(ctx, conflicts, attention)
    ski_note = (" Ski lessons come from the ski sheet, each with its instructor; the Salesforce sign-ups for "
                "the same lessons are on the Ski & Snowboard schedule." if len(shown) < len(day_events) else "")

    phone = ui.is_phone()
    if phone:
        # One column: what needs attention first, then the day, then who's on duty.
        with st.container():
            _rail_attention(ctx, items)
        main, rail = st.container(), st.container()
    else:
        main, rail = st.columns([3.1, 1], gap="large")
    with main:
        ui.banner_line(day_events, day, PAGE)
        if focus and shown.empty:
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>Nothing needs attention on this day."
                        "</span></div>", unsafe_allow_html=True)
        elif view == "Time blocks":
            _overlay(ctx, calendars.visible(shown, on), day)
            st.caption("Each program sits in the time block its lesson starts in (staff set-up time left out), using "
                       "Recreation's blocks; Early and Evening hold the rest. An orange edge = a conflict or something "
                       "it still needs, said in words under it. Select any item for details." + ski_note)
        elif view == "List":
            ui.day_list(calendars.visible(shown, on), day, ctx, PAGE)
            st.caption(f"Who: {people.LEGEND_MD}. Select any item for details." + ski_note)
        else:
            ui.day_timeline(calendars.visible(shown, on), day, ctx, PAGE)
            st.caption(f"Who: {people.LEGEND_MD}. Click a bar for details, or show the day as a list to use the "
                       "keyboard. Dashed outline = on hold or requested, dotted = draft or estimate." + ski_note)
        more = st.tabs(["Tomorrow", "Who's working", "Vehicles & rooms"], key="home_more")
        with more[0]:
            _next_day(ctx, events, day, on)
        with more[1]:
            _working(ctx, day)
        with more[2]:
            _resources(ctx, day_live, day)
    with rail:
        if not phone:
            _rail_attention(ctx, items)
        _rail_duty(ctx, day)
        _rail_availability(ctx)
    ui.keep_day_in_address(day)
    ui.show_details(ctx, PAGE)
