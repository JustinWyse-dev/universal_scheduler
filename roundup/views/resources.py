"""Vehicles & rooms: what to fix this week first, "Is it free?" answered in a sentence, then the day by hour.

From the top:

- To fix this week (N): the same items, in the same order, as Lodge & operations' Fix first on Home (fixfirst.items
  with scope LODGE: a double-booked vehicle or room, a booking in a closed room, then the checks, marked ⓘ: more
  lodge rooms turning over than housekeeping can turn, two holds on one room or vehicle), for each day from today to Sunday
  (counts.this_week), without Home's numbers and pins. Each a card: the headline, the clash drawn (clash_view.strip),
  then, for a role that may (store right "assignments", or "places": Lodge & operations, owner question 7's default),
  "Find another vehicle" or "Find another room" on the booking that gives way (Fill this booking, views/fill.py, in
  places' order) and "Change this booking" where edit.can_change allows; everyone else reads "Lodge & operations
  fixes these".
- Is it free?: a vehicle or room by name, or a kind ("Any 12-seat van", "Any room at The Ranch"), a day, From and To
  on the quarter hour, and the answer in one sentence (places.free_sentence), with a way to see that day below.
- The day by hour: a row per room, lodge room and vehicle with something that day (resday.lanes), drawn as Lodge's
  Home draws it (lodge_home.grid_html): in use quiet grey, a double-booked overlap dashed in the conflict colors, a
  closure grey hatching with its reason ("Closed: floor refinishing"); never a red fill (red means No instructor).
  Then what is free all day. On a phone, a list.
- Lodge turnovers: one line per day in the next two weeks with more rooms turning over than housekeeping can turn
  (ⓘ, a check), opening its stays in Details.
- Folded at the end: every booking by date (a table), shared equipment, every vehicle and room Roundup knows about.

Group reservations sees rooms first (Is it free? and the day open on rooms). Reads every team's bookings: a van
booked by another team isn't free. Writes nothing itself: a move is Fill this booking's (Store.move_place).
"""
from __future__ import annotations

import html
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import catalog, clash, fixes, fixfirst, groupsplan, icons, places, resday, rules, rulesettings, todo, ui
from .. import counts as counts_mod
from .. import help as page_help
from . import clash_view, day_panel, edit, fill, lodge_home

_TYPE_LABELS = {"vehicle": "Vehicles", "room": "Bookable rooms", "lodge room": "Lodge rooms",
                "area": "Shared areas", "horse": "Horses", "bike fleet": "Bike fleets"}
CLASH = "⚠︎ Double-booked"
# A closure ("CLOSED - MPR2: floor refinishing") is never one side of a double-booking: its bar says the room is
# closed, and a booking in the room then says so (rule room_closed).
CLOSED = "Closed"
IN_CLOSED = "⚠︎ In a closed room"
# Two holds or requests on one place (rules._two_holds): a check until one is confirmed, never "Double-booked".
TWO_HOLDS = "ⓘ Two holds"
BOOKED = "Booked"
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

FIX_HEAD = "To fix this week"
NOTHING_TO_FIX = "✓ Nothing double-booked, in a closed room or to check this week."
LODGE_FIXES = "Lodge & operations fixes these"
NOTHING_DOUBLE = "✓ Nothing is double-booked."  # the day by hour, when no lane that day has two bookings at once
LODGE = "Lodge & operations"
WARN, INFO = "⚠︎", "ⓘ"
# What the day by hour (and the table of every booking) shows, and the kinds of resource each choice means.
SHOW = ("Everything", "Rooms", "Lodge rooms", "Vehicles")
SHOW_TYPES = {"Everything": ("room", "lodge room", "vehicle", "area"), "Rooms": ("room", "area"),
              "Lodge rooms": ("lodge room",), "Vehicles": ("vehicle",)}
NONE_BOOKED = {"Everything": "Nothing is booked on this day.", "Rooms": "No room is booked on this day.",
               "Lodge rooms": "No lodge room is booked on this day.", "Vehicles": "No vehicle is booked on this day."}
ROOMS_FIRST = ("Group reservations",)   # the roles that see rooms first (tailored)
LANES_SHOWN = 12                        # lanes drawn before the rest fold under one line
MORE_KEY = "_rb_res_more"               # session: the days whose folded lanes are shown
TURNOVER_DAYS = 14                      # Lodge turnovers looks this far ahead, as Lodge's Turnovers tab does
FIRST_HOUR, LAST_HOUR = 6, 22           # Is it free?'s From and To run from 6:00 AM to 10:00 PM
KEY_LINE = f"{WARN} dashed: double-booked · hatched: closed, with why · grey: in use · navy line: now"

# The day by hour's own looks over Lodge's grid (no "<" anywhere: Streamlit drops a style block that has one). A bar in
# use is a quiet grey whatever its booking's status or calendar; a closure grey hatching; a double-booked overlap is
# lodge_home's dashed box in the conflict colors. Never the No instructor fill: red means a lesson with nobody to teach.
DAY_CSS = """
.rb-res-day .rb-lg-bar { --bar:var(--rb-muted); --fill:var(--rb-surface); --text:var(--rb-ink);
  background:var(--rb-surface) !important; color:var(--rb-ink) !important; border:1px solid var(--rb-muted) !important;
  border-left:4px solid var(--rb-muted) !important; }
.rb-res-day .rb-lg-bar.rb-lg-closed { background:repeating-linear-gradient(135deg, var(--rb-grid) 0 .3rem,
  transparent .3rem .6rem) !important; border:1px solid var(--rb-muted) !important; }
.rb-res-fix-head { font-weight:700; margin:0 0 .1rem 0; line-height:1.35; }
.rb-res-fix-what { margin:0 0 .25rem 0; line-height:1.4; }
.rb-res-mark { color:var(--st-conflict-text); }
.rb-res-mark.rb-res-check { color:var(--rb-ink); }
p.rb-res-answer { font-size:1.02rem; font-weight:600; margin:.2rem 0 .4rem 0; line-height:1.45; }
p.rb-res-quiet { color:var(--rb-muted); margin:.1rem 0 .3rem 0; }
.rb-res-list-head { font-weight:700; margin:.5rem 0 0 0; }
.rb-res-list-line { color:var(--rb-muted); font-size:.88rem; margin:0 0 .1rem 0; }
.st-key-rb_res_day_list [data-testid="stBaseButton-tertiary"],
.st-key-rb_res_turnovers [data-testid="stBaseButton-tertiary"] { justify-content:flex-start !important;
  text-align:left; padding-left:0 !important; }
.st-key-rb_res_day_list [data-testid="stBaseButton-tertiary"] p,
.st-key-rb_res_turnovers [data-testid="stBaseButton-tertiary"] p { text-align:left; }
"""


# ---------------------------------------------------------------------------
# Which bookings hold which resource (resday reads this too)
# ---------------------------------------------------------------------------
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


def split_hits(hits: pd.DataFrame, resources: pd.DataFrame, types: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(double-bookings, other things to check) among the resource hits, for the kinds shown. A double-booking
    (and a booking in a closed room) is about the vehicle, room or horse it names; any other hit about what its
    rule concerns (RULE_TYPES: a lodge turnover is about lodge rooms, the arena's limit and a horse's days about
    horses, bike sharing and the equipment pools about bike fleets). A hit about a kind of thing not shown is left
    out too."""
    if hits.empty:
        return hits, hits
    named = {**dict(zip(resources["resource_id"], resources["resource_type"])),
             **dict(zip(resources["name"], resources["resource_type"]))}
    # Only a conflict is double-booked: two holds on one place are a check (rules._two_holds), so they stay with what
    # to check, whatever the caller passes.
    double = hits["rule_id"].isin(DOUBLE_BOOKED) & ((hits["severity"] == "conflict") if "severity" in hits else True)
    about = [(named.get(subject) if rule in NAMES_ITS_PLACE else None) or RULE_TYPES.get(rule)
             for rule, subject in zip(hits["rule_id"], hits["subject"])]
    # A rule Roundup doesn't know the kind of yet is never hidden.
    shown = pd.Series([kind is None or kind in types for kind in about], index=hits.index, dtype=bool)
    return hits[shown & double], hits[shown & ~double]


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


# ---------------------------------------------------------------------------
# To fix this week
# ---------------------------------------------------------------------------
def _now(ctx: ui.Context):
    """Utah's clock (todo.now_for: the start of the sample's own today when it shows another day)."""
    return todo.now_for(ctx.snap.mode, ui.today(ctx))


def _lodge_items(ctx: ui.Context, day: date) -> list[fixfirst.Item]:
    """One day's items as Lodge & operations' Fix first on Home lists them (fixfirst.items, scope LODGE: the lodge
    rules' conflicts Lodge & operations decides, nothing that has ended, each booking once, in its order). For any
    other role the same hits and order (fixfirst.order), as Lodge & operations sees them."""
    if fill.places_only(ctx):
        return fixfirst.items(ctx, day, scope=fixfirst.LODGE)
    v = ctx.violations
    if v is None or v.empty:
        return []

    def lodges(rows: list[dict]) -> list[dict]:
        return [h for h in rows
                if rulesettings.yours(LODGE, h, rulesettings.hit_departments(h, ctx.by_id, ctx.snap.staff), ())]

    v = todo._open_conflicts(v, ui.dismissed())
    v = v[(v["date"].apply(fixfirst._day_of) == day) & v["rule_id"].isin(ui.LODGE_RULES)] if not v.empty else v
    hits = lodges(v.to_dict("records")) if not v.empty else []
    # Lodge & operations' checks too (a turnover over the limit, two holds on one place), after the conflicts.
    checks = lodges(fixfirst.lodge_checks(ctx, day, yours=False))
    if not hits and not checks:
        return []
    live = rules.active(ctx.fold_ski(ui.on_day(ctx.snap.events, day)))
    by_id = {e["event_id"]: e for e in live.to_dict("records")} if not live.empty else {}
    for h in [*hits, *checks]:
        for i in h.get("event_ids") or ():
            i = ctx.twin_of.get(i, i)
            if i not in by_id and i in ctx.by_id:
                by_id[i] = ctx.by_id[i]
        h["event_ids"] = tuple(ctx.kept_ids(h.get("event_ids") or ()))
    return fixfirst.order([], [], hits, by_id, day, _now(ctx), checks=checks, names=clash.staff_names(ctx.snap.staff),
                          resources=ctx.snap.resources)


def week_items(ctx: ui.Context) -> list[tuple[date, fixfirst.Item]]:
    """To fix this week: each day's items from today to Sunday (counts.this_week), soonest day first, each day in Fix
    first's order."""
    first, last = counts_mod.this_week(ui.today(ctx))
    out: list[tuple[date, fixfirst.Item]] = []
    d = first
    while d <= last:
        out += [(d, it) for it in _lodge_items(ctx, d)]
        d += timedelta(days=1)
    return out


def may_fix(ctx: ui.Context) -> bool:
    """May this role fix a double-booking here: one that assigns, or Lodge & operations ("places")."""
    return ctx.store is not None and (ctx.can("assignments") or ctx.can("places"))


def fix_target(ctx: ui.Context, hit: dict) -> tuple[dict | None, str, str, str]:
    """(the booking that gives way, the kind of pick that fixes it ("vehicle", "room" or ""), the room or vehicle it
    moves from, why in words) for a hit: the booking order's own choice (fixes._move_first), never a closure."""
    evs = [ctx.by_id[i] for i in (hit.get("event_ids") or ()) if i in ctx.by_id]
    evs = [e for e in evs if e.get("event_type") != rules.CLOSURE]
    if not evs:
        return None, "", "", ""
    ev = dict(fixes._move_first(evs)[0])
    kind = fixes.fix_kind(str(hit.get("rule_id") or ""))
    if kind not in ("vehicle", "room"):
        return ev, "", "", ""
    repl = fixes.replaces_of(hit, ev, kind, ctx.snap.staff, ctx.snap.resources)
    return ev, kind, repl, fixes.why_of(hit, kind, repl, ctx.snap.staff)


def _day_words(day: date, today: date) -> str:
    if day == today:
        return "Today"
    if day == today + timedelta(days=1):
        return "Tomorrow"
    return f"{day:%a %b} {day.day}"


def _fix_card(ctx: ui.Context, day: date, it: fixfirst.Item, i: int, phone: bool) -> None:
    """One thing to fix: when and what, the headline, the clash drawn, then its fixes (or who fixes it)."""
    hit = dict(it.hit or {})
    check = it.kind == fixfirst.CHECK
    with st.container(border=True, key=f"rb_res_fix_{i}"):
        # A check says its day once, in front ("Sat Dec 19 · Two holds on Board Room"), never twice.
        said = it.head.removesuffix(f", {day:%a %b} {day.day}") if check else it.head
        head = f"{_day_words(day, ui.today(ctx))} · {said}"
        mark, word = (INFO, "To check") if check else (WARN, "Conflict")
        look = "rb-res-mark rb-res-check" if check else "rb-res-mark"
        st.markdown(f"<p class='rb-res-fix-head'><span class='{look}' aria-hidden='true'>{mark}</span>"
                    f"<span class='rb-sr'>{word}: </span> "
                    f"{html.escape(ui.keep_together(head))}</p><p class='rb-res-fix-what'>"
                    f"{html.escape(ui.keep_together(it.what))}</p>", unsafe_allow_html=True)
        if check and hit.get("rule_id") == "lodge_turnover":
            # A day's rooms, not one booking: what to do, and the stays leaving that day.
            if hit.get("recommendation"):
                st.caption(ui.keep_together(str(hit["recommendation"])))
            ids = list(it.event_ids)
            if ids:
                key = ui.wkey("res-turn-fix", hit.get("key"), day.isoformat())
                st.button(f"See the {ui.plural(len(ids), 'stay')} leaving", key=key, type="tertiary",
                          icon=":material/hotel:", on_click=ui.open_details,
                          args=(ids, PAGE, f"Lodge stays leaving · {day:%a %b} {day.day}"))
            return
        drawn = clash.clash_of(hit, ctx.by_id, {}, ctx.snap.resources)
        clash_view.draw(drawn, phone=phone)
        ev, kind, repl, why = fix_target(ctx, hit)
        if ev is None:
            return
        if not may_fix(ctx):
            st.caption(LODGE_FIXES)
            return
        eid = str(ev["event_id"])
        width = "stretch" if phone else "content"
        with st.container(horizontal=not phone, gap="small", vertical_alignment="center", key=f"rb_res_fixbtns_{i}"):
            if kind and (not fill.places_only(ctx) or fill.fillable(ctx, ev)):
                need = {"kind": kind, "replaces": repl, "count": 1}
                label = fill.button_words(ctx, need)
                key = ui.wkey("res-find", hit.get("key"), eid)
                st.button(label, key=key, icon=fill.BUTTON_ICONS[kind], width=width, on_click=fill.open_fill,
                          args=(eid, kind, repl, why), kwargs={"page": PAGE, "hit": str(hit.get("key") or "")})
                ui.name_button(key, f"{label}: {ev['title']}")
            if edit.can_change(ctx, ev):
                key = ui.wkey("res-edit", hit.get("key"), eid)
                st.button("Change this booking", key=key, icon=":material/edit_calendar:", width=width,
                          on_click=edit.open_edit, args=(eid,), kwargs={"page": PAGE})
                ui.name_button(key, f"Change this booking: {ev['title']}")


def _to_fix(ctx: ui.Context, phone: bool) -> None:
    found = week_items(ctx)
    ui.section(f"{FIX_HEAD} ({len(found)})")
    if not found:
        st.markdown(f"<div class='rb-ok'>{html.escape(NOTHING_TO_FIX)}</div>", unsafe_allow_html=True)
        return
    for i, (day, it) in enumerate(found):
        _fix_card(ctx, day, it, i, phone)


# ---------------------------------------------------------------------------
# Is it free?
# ---------------------------------------------------------------------------
QUARTERS = [time(h, m) for h in range(FIRST_HOUR, LAST_HOUR + 1) for m in (0, 15, 30, 45)
            if (h, m) <= (LAST_HOUR, 0)]


def _clock_words(t: time) -> str:
    return rules.fmt_time(t)


def default_from(ctx: ui.Context, day: date) -> time:
    """Is it free?'s first From: on today, the next whole hour on Utah's clock from 9 AM on (before the working day,
    9 AM); on another day, 9 AM. Never later than two hours before the last To."""
    now = _now(ctx)
    if day == now.date() and now.hour + 1 > 9:
        return time(min(now.hour + 1, LAST_HOUR - 2), 0)
    return time(9, 0)


def _rooms_first(ctx: ui.Context) -> bool:
    return ctx.view.role in ROOMS_FIRST


def _see_day(key: str) -> None:
    day = st.session_state.get(key)
    if isinstance(day, date):
        ui.set_day(day)


def _is_it_free(ctx: ui.Context, day: date) -> None:
    ui.section("Is it free?")
    choices = places.targets(ctx.snap.resources, rooms_first=_rooms_first(ctx))
    if not choices:
        page_help.empty("Roundup knows no vehicle or room yet.", kind=page_help.YET)
        return
    lo, hi = ui.covered_dates(ctx)
    if "res_free_day" not in st.session_state or not lo <= st.session_state["res_free_day"] <= hi:
        st.session_state["res_free_day"] = min(max(day, lo), hi)
    asked_day = st.session_state["res_free_day"]
    start0 = default_from(ctx, asked_day)
    if st.session_state.get("res_free_from") not in QUARTERS:
        st.session_state["res_free_from"] = start0
    if st.session_state.get("res_free_to") not in QUARTERS:
        st.session_state["res_free_to"] = time(min(start0.hour + 2, LAST_HOUR), 0)
    # Each field as wide as its words need at the text size (a picked choice can't wrap: "Park City Mountain
    # Village", "10:00 PM"), the row wrapping where it is too narrow, From and To together; on a phone one field a
    # line, each the whole width.
    wide, box = ui.field_width, ui.field_row
    with box("res_free_row", outer=True):
        with box("res_free_where"):
            what = st.selectbox("Vehicle or room", choices, key="res_free_what", width=wide(300),
                                help="A vehicle or room by name, or any of a kind: each kind of vehicle with its "
                                     "seats, or every room at a place.")
            asked_day = st.date_input("Day", min_value=lo, max_value=hi, key="res_free_day", format="MM/DD/YYYY",
                                      help=ui.covered_help(ctx), width=wide(160))
        with box("res_free_times"):
            a = st.selectbox("From", QUARTERS, format_func=_clock_words, key="res_free_from", width=wide(135))
            b = st.selectbox("To", QUARTERS, format_func=_clock_words, key="res_free_to", width=wide(135))
    if b <= a:
        st.markdown(f"<p class='rb-res-answer'>{icons.icon('info')}Pick a To time after From.</p>",
                    unsafe_allow_html=True)
        return
    start, end = datetime.combine(asked_day, a), datetime.combine(asked_day, b)
    sentence = places.free_sentence(what, start, end, ctx.snap.events, ctx.snap.resources)
    free = " is free " in sentence.split(";")[0] or " are free " in sentence.split(";")[0]
    st.markdown(f"<p class='rb-res-answer'>{icons.icon('ok' if free else 'info')}"
                f"{html.escape(ui.keep_together(sentence))}</p>", unsafe_allow_html=True)
    if asked_day != day:
        st.button(f"See {asked_day:%a %b} {asked_day.day} by hour", key="res_free_see", type="tertiary",
                  icon=":material/arrow_downward:", on_click=_see_day, args=("res_free_day",))


# ---------------------------------------------------------------------------
# The day by hour
# ---------------------------------------------------------------------------
def day_hits(ctx: ui.Context) -> pd.DataFrame:
    """The lodge rules' hits still open (ui.LODGE_RULES, as Lodge's Home reads them: lodge_home.lodge_hits, the
    conflicts and the turnover checks), and beside them the two-holds checks (rules._two_holds: two holds or requests
    on one room or vehicle), which Every booking marks "ⓘ Two holds" and the lanes never call double-booked."""
    v = lodge_home.lodge_hits(ctx)
    held = ui.active_violations(ctx, include_checks=True)
    if not held.empty:
        held = held[held["rule_id"].isin(DOUBLE_BOOKED) & (held["severity"] == "check")]
        if not held.empty:
            v = held if v is None or v.empty else pd.concat([v, held[~held["key"].isin(set(v["key"]))]],
                                                            ignore_index=True)
    if v is None or v.empty:
        return pd.DataFrame(columns=["rule_id", "subject", "event_ids", "date"])
    return v


def day_lanes(ctx: ui.Context, day: date, show: str = "Everything") -> list[dict]:
    """The day's lanes (resday.lanes) for what Show picks: every team's bookings, lodge stays leaving that day too."""
    window = ui.in_range(ctx.snap.events, day - timedelta(days=1), day)
    lanes = resday.lanes(window, ctx.snap.resources, day, turnovers=groupsplan.turnovers(ctx.snap.events, day, day),
                         hits=day_hits(ctx), now=_now(ctx), status_of=ctx.status)
    kinds = set(SHOW_TYPES.get(show, SHOW_TYPES["Everything"]))
    return [ln for ln in lanes if ln["kind"] in kinds]


def free_names(ctx: ui.Context, lanes: list[dict], show: str = "Everything") -> list[str]:
    """What Show picks that has nothing that day (resday.free)."""
    kinds = set(SHOW_TYPES.get(show, SHOW_TYPES["Everything"]))
    res = ctx.snap.resources
    names = resday.free(res[res["resource_type"].isin(kinds)], lanes)
    return names


LODGE_NAMED = 5  # free lodge rooms named one by one up to this many; past it, counted ("and 27 lodge rooms")


def free_html(ctx: ui.Context, names: list[str]) -> str:
    """'Free all day: Board Room, MPR2, Bus 05, Van 03 and 27 lodge rooms': rooms and vehicles by name, lodge rooms
    counted once there are more than LODGE_NAMED of them (a list of thirty names says less than its count)."""
    res = ctx.snap.resources
    lodge = set(res.loc[res["resource_type"] == places.LODGE, "name"].astype(str))
    rooms = [n for n in names if n in lodge]
    if len(rooms) <= LODGE_NAMED:
        return lodge_home.free_line(names)
    rest = [n for n in names if n not in lodge]
    parts = [f"<span style='white-space:nowrap'>{html.escape(ui.keep_together(n))}</span>" for n in rest]
    count = f"<span style='white-space:nowrap'>{html.escape(ui.keep_together(f'{len(rooms)} lodge rooms'))}</span>"
    said = (", ".join(parts) + " and " + count) if parts else count
    return f"<p class='rb-lg-free'><strong>Free all day:</strong> {said}</p>"


def double_booked_on(ctx: ui.Context, day: date, lanes: list[dict]) -> bool:
    """Is anything double-booked on this day: two bookings at once in a lane, or a double-booking dated that day
    (dated the day the two meet, rules._resource_hits). Two holds on one place are a check, never double-booked."""
    if any(ln["overlaps"] for ln in lanes):
        return True
    v = day_hits(ctx)
    if v.empty or "date" not in v.columns:
        return False
    v = v[v["rule_id"].isin(DOUBLE_BOOKED)]
    if "severity" in v.columns:
        v = v[v["severity"] == "conflict"]
    return bool((v["date"].apply(lambda d: pd.Timestamp(d).date()) == day).any())


def _bar_css(widths) -> str:
    """Each bar shows its words only where all of them fit, else its program's name where that fits, else its mark
    (as Lodge's Home styles its grid)."""
    full, short = widths if isinstance(widths, tuple) else (widths, [])
    return "\n".join(
        [f"@container (min-width: {w}rem) {{ .rb-lg-bar.rb-lg-s{w}::after {{ content:attr(data-short); }} }}"
         for w in short]
        + [f"@container (min-width: {w}rem) {{ .rb-lg-bar.rb-lg-w{w}::after {{ content:attr(data-full); }} }}"
           for w in full])


def _toggle_more(day_iso: str) -> None:
    opened = set(st.session_state.get(MORE_KEY) or ())
    opened ^= {day_iso}
    st.session_state[MORE_KEY] = sorted(opened)


def _more_button(n: int, opened: bool, day: date, problems: int = 0) -> None:
    if not n and not opened:
        return
    label = "Show fewer" if opened else lodge_home.more_words(n, problems)
    st.button(ui._md(label), key="res_more_lanes", type="tertiary", on_click=_toggle_more, args=(day.isoformat(),),
              icon=":material/expand_less:" if opened else ":material/expand_more:")


def _stay_words(b: dict, day: date) -> str:
    """A bar that runs past the day, as a list says it: 'From 4:00 PM', 'Until 10:00 AM', 'All day'."""
    d0 = pd.Timestamp(day)
    starts, ends = b["start"] >= d0, b["end"] <= d0 + pd.Timedelta(days=1)
    if starts and not ends:
        return f"From {rules.fmt_time(b['start'])}"
    if ends and not starts:
        return f"Until {rules.fmt_time(b['end'])}"
    return "All day" if not (starts and ends) else rules.fmt_range(b["start"], b["end"])


def _day_list(lanes: list[dict], day: date) -> None:
    """On a phone (or Lists): one row per lane, its name and line, then each booking's time and title, opening
    Details."""
    heading = f"{day:%a %b} {day.day}"
    with st.container(key="rb_res_day_list"):
        for ln in lanes:
            line = " · ".join(lodge_home.kept(p) for p in ln["parts"])
            st.markdown(f"<p class='rb-res-list-head'>{html.escape(ui.keep_together(ln['name']))}</p>"
                        + (f"<p class='rb-res-list-line'>{html.escape(line)}</p>" if line else ""),
                        unsafe_allow_html=True)
            for b in ln["bars"]:
                key = "res-bar-" + ui.wkey(ln["resource_id"], b["event_id"])
                when = "All day" if b["closure"] else rules.fmt_range(b["start"], b["end"]) if \
                    b["start"].date() == b["end"].date() else _stay_words(b, day)
                mark = f"{WARN} " if b["conflict"] else ""
                st.button(ui._md(f"{mark}{ui.keep_together(when)} · {b['label']}"), key=key, type="tertiary",
                          on_click=ui.open_details, args=([b["event_id"]], PAGE, f"{b['label']} · {heading}"))


def _shift(days: int) -> None:
    ui.shift_day(days)


def _the_day(ctx: ui.Context, day: date, phone: bool) -> None:
    ui.section(f"{day:%a %b} {day.day} by hour")
    default = "Rooms" if _rooms_first(ctx) else "Everything"
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="rb_res_day_bar"):
        st.button("Previous day", key="res_day_prev", type="tertiary", icon=":material/chevron_left:",
                  on_click=_shift, args=(-1,))
        if day != ui.today(ctx):
            st.button("Today", key="res_day_today", type="tertiary", icon=":material/today:", on_click=ui.set_day,
                      args=(ui.today(ctx),))
        st.button("Next day", key="res_day_next", type="tertiary", icon=":material/chevron_right:", on_click=_shift,
                  args=(1,))
    if phone:
        # On a phone the filter folds into one pop-over, so the day itself is on the first screen.
        n = int((st.session_state.get("res_show") or default) != default)
        with st.popover(filters_label(n), icon=":material/filter_list:"):
            show = st.segmented_control("Show", SHOW, default=default, key="res_show", required=True) or default
    else:
        show = st.segmented_control("Show", SHOW, default=default, key="res_show", required=True) or default
    lanes = day_lanes(ctx, day, show)
    free = free_names(ctx, lanes, show)
    opened = day.isoformat() in set(st.session_state.get(MORE_KEY) or ())
    shown, more = lodge_home.folded(lanes, opened, shown=LANES_SHOWN)
    problems = lodge_home.folded_problems(lanes, shown)
    with st.container(key="rb_hold_res_day"):
        if lanes and not double_booked_on(ctx, day, lanes):
            st.markdown(f"<div class='rb-ok'>{html.escape(NOTHING_DOUBLE)}</div>", unsafe_allow_html=True)
        if not shown:
            none = NONE_BOOKED.get(show, NONE_BOOKED["Everything"])
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>{none}</span></div>",
                        unsafe_allow_html=True)
        elif phone or ui.use_lists():
            _day_list(shown, day)
        else:
            now = _now(ctx) if day == ui.today(ctx) else None
            body, n, widths = lodge_home.grid_html(ctx, shown, day, now)
            st.html(f"<style>{day_panel.CSS}{day_panel._cols_css(n)}{lodge_home.CSS}{_bar_css(widths)}"
                    f"{DAY_CSS}</style>")
            st.markdown(f"<div class='rb-res-day'>{body}</div>", unsafe_allow_html=True)
        _more_button(more, opened, day, problems)
        grid = bool(shown) and not (phone or ui.use_lists())  # the key says how the grid's bars look; a list has none
        key = f"<p class='rb-res-quiet'>{html.escape(KEY_LINE)}</p>" if grid else ""
        st.markdown(free_html(ctx, free) + key, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Lodge turnovers
# ---------------------------------------------------------------------------
def turnover_lines(events: pd.DataFrame, first: date, days: int = TURNOVER_DAYS) -> list[dict]:
    """Each day from `first` with more lodge rooms turning over than housekeeping can turn (groupsplan.turnovers):
    {"day", "out", "capacity", "ids" (the stays leaving), "words"}: 'ⓘ Sat Dec 26: 26 rooms turn over · 1 more than
    housekeeping can turn in 6 hours'. A check (ⓘ), never a conflict."""
    rows = groupsplan.turnovers(events, first, first + timedelta(days=days - 1))
    if rows.empty:
        return []
    hours = rules.turnover_limit()[1]
    stays = groupsplan.lodge_stays(events, program_only=False)
    out = []
    for r in rows[rows["over"]].to_dict("records"):
        d = pd.Timestamp(r["day"]).date()
        leaving = stays[stays["end"].dt.date == d] if not stays.empty else stays
        ids = list(dict.fromkeys(leaving["event_id"])) if not leaving.empty else list(r["event_ids"])
        extra = int(r["out"]) - int(r["capacity"])
        words = (f"{INFO} {d:%a %b} {d.day}: {r['out']} rooms turn over · {extra} more than housekeeping can turn in "
                 f"{hours} hours")
        out.append({"day": d, "out": int(r["out"]), "capacity": int(r["capacity"]), "ids": ids, "words": words})
    return out


def _turnovers(ctx: ui.Context) -> None:
    ui.section("Lodge turnovers")
    lines = turnover_lines(ctx.snap.events, ui.today(ctx))
    if not lines:
        st.markdown(f"<div class='rb-ok'>{html.escape(f'✓ No day in the next {TURNOVER_DAYS} days turns over more lodge rooms than housekeeping can.')}"
                    "</div>", unsafe_allow_html=True)
        return
    with st.container(key="rb_res_turnovers"):
        for ln in lines:
            d = ln["day"]
            key = f"res-turn-{d.isoformat()}"
            st.button(ui._md(ui.keep_together(ln["words"])), key=key, type="tertiary", on_click=ui.open_details,
                      args=(ln["ids"], PAGE, f"Lodge stays leaving · {d:%a %b} {d.day}"),
                      help=f"See the {ui.plural(len(ln['ids']), 'stay')} leaving that day")
            ui.name_button(key, f"{ln['words'].removeprefix(INFO + ' ')}: see the {ui.plural(len(ln['ids']), 'stay')}")


# ---------------------------------------------------------------------------
# Folded at the end: every booking by date, shared equipment, every vehicle and room
# ---------------------------------------------------------------------------
def _every_booking(ctx: ui.Context, show: str) -> None:
    """Every booking of what Show picks over a range of days, a table whose rows open Details: each says whether it
    is double-booked, in a closed room or the closure itself."""
    types = list(SHOW_TYPES.get(show, SHOW_TYPES["Everything"]))
    with st.expander("Every booking, by date (table)", icon=":material/table_rows:"):
        first, last = ui.date_range_input("Dates", ctx, default_days=7, key="res_dates")
        events = ui.in_range(ctx.snap.events, first, last)  # every team: a van booked by another team isn't free
        book = _bookings(events, ctx.snap.resources, types)
        if book.empty:
            page_help.empty(f"Nothing is booked {'on' if first == last else 'from'} {page_help.dates(first, last)}.",
                            "Every one of these is free then.")
            return
        v = day_hits(ctx)
        v = v[(v["date"] >= first) & (v["date"] <= last)] if not v.empty else v
        double, others = split_hits(v, ctx.snap.resources, types)
        clash_pairs = {(s, e) for s, ids in zip(double["subject"], double["event_ids"]) for e in ids} \
            if not double.empty else set()
        shut = others[others["rule_id"] == "room_closed"] if not others.empty else others
        closed_pairs = {(s, e) for s, ids in zip(shut["subject"], shut["event_ids"]) for e in ids} \
            if not shut.empty else set()
        held = others[others["rule_id"].isin(DOUBLE_BOOKED)] if not others.empty else others
        held_pairs = {(s, e) for s, ids in zip(held["subject"], held["event_ids"]) for e in ids} \
            if not held.empty else set()

        def booking_word(r) -> str:
            pair = {(r["Resource"], r["event_id"]), (r["resource_id"], r["event_id"])}
            if r["closure"]:
                return CLOSED  # the closure itself, never one side of a double-booking
            return (CLASH if pair & clash_pairs else IN_CLOSED if pair & closed_pairs
                    else TWO_HOLDS if pair & held_pairs else BOOKED)

        book["Booking"] = book.apply(booking_word, axis=1)
        book = book.sort_values(["Type", "Resource", "start"], kind="stable")
        n_book = int((~book["closure"]).sum())  # a closure is no booking
        n_shut = len(book) - n_book
        st.caption(f"{ui.plural(n_book, 'booking')}" + (f" and {ui.plural(n_shut, 'closure')}" if n_shut else "")
                   + f" {'on' if first == last else 'from'} {page_help.dates(first, last)}.")
        # Two holds on one place, one line each ("ⓘ Two holds on Board Room, Sat Dec 19"): a check, never a clash.
        for h in (held.to_dict("records") if not held.empty else []):
            head, _ = fixfirst.check_words(h, ctx.by_id)
            st.markdown(f"<p class='rb-res-quiet'>{INFO} {html.escape(ui.keep_together(head))}</p>",
                        unsafe_allow_html=True)
        table = book[["Resource", "When", "Event", "Booking", "Status", "Type", "Department"]]
        ui.event_table(table, book["event_id"], "res-book", PAGE)


def _pools(ctx: ui.Context, events: pd.DataFrame, first, last) -> None:
    """Shared equipment: each pool's busiest moment each day against how many there are."""
    pools = catalog.pools()
    if not pools:
        return
    use = rules.pool_use(events)
    use = use[(use["date"] >= first) & (use["date"] <= last)] if not use.empty else use
    held = " · ".join(f"{p.name}: {p.count} ({ui.program_words(p.programs)})" for p in pools)
    st.caption(f"Programs that share a pool of equipment, {page_help.dates(first, last)}. {held}. Each program needs "
               "one for each person booked (or its capacity, before anyone books). These counts still need NAC's "
               "sign-off.")
    if use.empty:
        st.info("No program in these dates uses a shared pool.")
        return
    short = use[use["needed"] > use["count"]]
    if short.empty:
        st.success("✔︎ Every pool covers the programs on at once in these dates.")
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


def _folded(ctx: ui.Context, show: str) -> None:
    _every_booking(ctx, show)
    first, last = ui.date_range_value(ctx, 7, "res_dates")
    if catalog.pools():
        with st.expander("Shared equipment", icon=":material/pedal_bike:"):
            _pools(ctx, ui.in_range(ctx.snap.events, first, last), first, last)
    with st.expander("Every vehicle and room Roundup knows about", icon=":material/list:"):
        st.dataframe(known_table(ctx.snap.resources), hide_index=True)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def filters_label(n: int) -> str:
    """A phone's one pop-over of filters: "Filters (1 on)", or "Filters" with none changed (as Home's)."""
    return f"Filters ({n} on)" if n else "Filters"


def title_words(day: date) -> str:
    """The title row's words: the page and the day it shows ("Vehicles & rooms · Sun Dec 27")."""
    return f"Vehicles & rooms · {day:%a %b} {day.day}"


def render(ctx: ui.Context) -> None:
    day = ui.current_day(ctx)
    with page_help.title_row(f"rb_title_{PAGE}"):
        page_help.title_beside(PAGE, "Vehicles & rooms", title_words(day))
    ui.had_day_line(ctx, PAGE)
    phone = ui.is_phone()
    st.html(f"<style>{DAY_CSS}</style>")
    _to_fix(ctx, phone)
    _is_it_free(ctx, day)
    _the_day(ctx, day, phone)
    _turnovers(ctx)
    _folded(ctx, st.session_state.get("res_show") or ("Rooms" if _rooms_first(ctx) else "Everything"))
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)  # once: the grid's bars, the clash strips and a person's day in the Assign pop-up
    ui.show_details(ctx, PAGE)
