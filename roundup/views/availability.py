"""Booking: find a time for one program (or every program, or a department's), or build a whole group's schedule
at once. It opens on Find a time, on My programs. A closed day (rules.closed_days: a red day, the center closed on
the calendars, the lodge full for an overnight group) is never offered, and each says why.

Both tabs only suggest. Nothing is booked in Outlook or Salesforce."""
from __future__ import annotations

import json
import re
from datetime import timedelta

import pandas as pd
import streamlit as st

from .. import booking, catalog, planning, todo
from .. import config as C
from .. import help as page_help
from .. import data, rules, ui
from ..needs import ANY_PROGRAM
from ..schema import normalize_events

PAGE = "availability"

_STATUS_ICON = {"Open": "✔︎ Open", "Request only": "? Request only", "Blocked": "✖ Blocked"}
# Find a time's table, in the words on screen: a table's own column names are read aloud too, never a field's name.
_COLUMNS = {"block": "Block", "staff_free": "Qualified staff free", "staff_needed": "Staff needed",
            "portal_spots": "Salesforce spots left", "reasons": "Why"}


def _rules_in(rules_key: str):
    """The rules as changed on Conflicts > Rules (catalog.overrides_key()), inside a cached function: the
    cache is shared by every session, so the changes come in as part of its key."""
    return catalog.using(json.loads(rules_key) if rules_key else {})


def _schedule(ctx: ui.Context) -> tuple[str, data.Snapshot | None, planning.Plans | None]:
    """(plans_key, _snap, _plans) for _find and _plan: the page's own schedule, ctx.snap (the snapshot with
    Roundup's plans in it as this role sees them: published ones, and drafts too for a role that publishes,
    ui.load_planned) and ctx.plans. The cache hashes neither, so plans_key stands for them, the key load_planned
    keeps the snapshot under (ui.plans_key: the store's fingerprint, which changes with every write the schedule
    reads, and whether drafts are in). It is the key ui.context read just before the plans (ctx.plans_key), not
    the store's fingerprint now: a write landing since would otherwise keep this answer, worked out on the
    schedule from before it, under the new key. Without a store, the snapshot as the sources have it."""
    if ctx.store is None:
        return "", None, None
    key = ctx.plans_key or ui.plans_key(ctx.store.fingerprint(), ctx.can("publish"))
    return key, ctx.snap, ctx.plans


def _now(ctx: ui.Context) -> pd.Timestamp:
    """The time Booking and Sales count from: Utah's clock, in sample mode too while the sample shows today
    (todo.now_for), so a time block that has already started is never offered."""
    return pd.Timestamp(todo.now_for(ctx.snap.mode, ui.today(ctx)))


def _with_time_off(events: pd.DataFrame, plans: planning.Plans | None, first, last) -> pd.DataFrame:
    """`events` and, from `first` to `last`, the time off approved in Roundup: one time-off entry for each person
    and day (planning.off_on), so Find a time leaves them out as it leaves out time off on the calendars
    (rules.free_staff: anyone with time off that day). planning.merge marks the lessons they're on but adds no
    entry of its own."""
    if plans is None:
        return events
    rows, d = [], first
    while d <= last:
        rows += [{"event_id": f"roundup-off:{sid}:{d:%Y%m%d}", "source": planning.SOURCE, "title": "Time off",
                  "event_type": "time off", "start": pd.Timestamp(d), "end": pd.Timestamp(d) + pd.Timedelta(days=1),
                  "all_day": True, "staff": [sid]} for sid in sorted(planning.off_on(plans, d))]
        d += timedelta(days=1)
    return pd.concat([events, normalize_events(pd.DataFrame(rows))], ignore_index=True) if rows else events


@st.cache_data(show_spinner="Checking every time block…", max_entries=32)
def _find(mode: str, stamp: float, plans_key: str, first, last, code: str, size: int, support: str, btype: str,
          rules_key: str = "", _snap=None, _plans=None) -> pd.DataFrame:
    """rules.find_availability on `_snap`, the page's own schedule with Roundup's plans in it, and the time off
    approved in `_plans` (_schedule gives all three). The leading underscore keeps both out of the cache's hash;
    `plans_key` keeps the cache honest. Without `_snap`, the snapshot as the sources have it, from the main
    cache (one copy of the schedule, its rules worked out once)."""
    snap = _snap if _snap is not None else ui._load(mode, stamp, ui._today_key())[0]
    events = _with_time_off(snap.events, _plans, first, last)
    with _rules_in(rules_key):
        return rules.find_availability(events, snap.staff, snap.resources, first, last, code, size, support,
                                       btype)


@st.cache_data(show_spinner="Checking every program's time blocks…", max_entries=8)
def _find_each(mode: str, stamp: float, plans_key: str, first, last, codes: tuple, size: int, support: str,
               btype: str, rules_key: str = "", _snap=None, _plans=None) -> pd.DataFrame:
    """_find for several programs at once, under one spinner, each row with its program's `code`."""
    snap = _snap if _snap is not None else ui._load(mode, stamp, ui._today_key())[0]
    events = _with_time_off(snap.events, _plans, first, last)
    found = []
    with _rules_in(rules_key):
        for code in codes:
            one = rules.find_availability(events, snap.staff, snap.resources, first, last, code, size, support, btype)
            if not one.empty:  # spots as numbers in every frame, so one with none listed keeps the column's type
                found.append(one.assign(code=code, portal_spots=pd.to_numeric(one["portal_spots"], errors="coerce")))
    return pd.concat(found, ignore_index=True) if found else pd.DataFrame()


def _out_of_season(code: str, days) -> str:
    """Why the program runs on none of `days`, in plain words ("Challenge Course runs in Spring, Summer and Fall
    only.", rules.out_of_season), or "" when it runs on at least one of them."""
    reasons = [rules.out_of_season(code, d) for d in dict.fromkeys(days)]
    return " ".join(dict.fromkeys(reasons)) if reasons and all(reasons) else ""


def _by_department() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for code in C.PROGRAMS:
        out.setdefault(C.PROGRAM_DEPARTMENTS.get(code, C.UNASSIGNED), []).append(code)
    return out


def _choices(ctx: ui.Context) -> tuple[list[str], str]:
    """Find a time's programs and the one it starts on. Any program, then each department with more than one program
    (all of them) and each program, My programs first. It starts on My programs: Indoor Climbing when it's one of
    them (and for a role with none), else their first program."""
    by_dept = _by_department()
    mine = [d for d in ctx.view.programs if d in by_dept]
    options = [ANY_PROGRAM]
    for dept in [*mine, *(d for d in by_dept if d not in mine)]:
        options += ([dept] if len(by_dept[dept]) > 1 else []) + by_dept[dept]
    own = [c for d in mine for c in by_dept[d]] or list(C.PROGRAMS)
    return options, "IC" if "IC" in own else own[0]


def _choice_label(choice: str) -> str:
    """"Indoor Climbing (IC)", "All Recreation programs", "Any program"."""
    if choice in C.PROGRAMS:
        return f"{C.PROGRAMS[choice]['name']} ({choice})"
    return choice if choice == ANY_PROGRAM else f"All {choice} programs"


def _codes_of(choice: str) -> list[str]:
    """The programs a choice searches: the program itself, a department's programs, or every program."""
    if choice in C.PROGRAMS:
        return [choice]
    return [c for c in C.PROGRAMS
            if choice == ANY_PROGRAM or C.PROGRAM_DEPARTMENTS.get(c, C.UNASSIGNED) == choice]


def _keep_choice(ctx: ui.Context, key: str, options: list[str]) -> None:
    """When My programs change, Find a time starts on the new ones: an older pick is dropped (one no longer listed
    too). A pick made before the page first draws (an address, a test) stays."""
    seen, mine = f"_rb_seen_{key}", list(ctx.view.programs)
    if seen in st.session_state and st.session_state[seen] != mine:
        st.session_state.pop(key, None)
    st.session_state[seen] = mine
    if key in st.session_state and st.session_state[key] not in options:
        st.session_state.pop(key, None)


def _names(codes) -> str:
    names = [C.PROGRAMS[c]["name"] for c in codes]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


_SUPPORT_HELP = {"I": "Level I · mostly independent", "II": "Level II · some support",
                 "III": "Level III · one-to-one support"}
# The Support level pickers show the level alone: a picked choice is drawn in a one-line box that can't wrap, and
# "Level III · one-to-one support" is cut off in a narrow column. What each level means is in the picker's help.
_SUPPORT_SHORT = {"I": "Level I", "II": "Level II", "III": "Level III"}
SUPPORT_TIP = "Level I: mostly independent. Level II: some support. Level III: one-to-one support."


def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, "Booking")
    # Only the open tab is worked out (picking the other one reruns the page). Both forms are always drawn,
    # so what someone filled in on one tab is still there when they come back to it. Find a time opens first.
    time_tab, group_tab = st.tabs(["Find a time", "Build a group schedule"], key="booking_tab", on_change="rerun")
    with time_tab:
        _find_a_time(ctx, shown=time_tab.open)
    with group_tab:
        _group_schedule(ctx, shown=group_tab.open)


def _find_a_time(ctx: ui.Context, shown: bool = True) -> None:
    ui.section("Find a time")
    st.caption("Pick a program (or any program), dates and group size. Open time blocks come first, and every "
               "closed block says why. It only suggests times: nothing is booked.")
    options, start_on = _choices(ctx)
    _keep_choice(ctx, "avail_prog", options)
    with st.form("avail_form", border=True):
        top = st.columns([1, 1])
        lo, hi = ui.covered_dates(ctx)
        start = min(max(lo, ctx.default_day), hi)
        end = min(start + timedelta(days=13), hi)
        ui.keep_dates_inside("avail_dates", lo, hi)
        dates = top[0].date_input("Dates", value=(start, end), min_value=lo, max_value=hi, key="avail_dates",
                                  format="MM/DD/YYYY", help=ui.covered_help(ctx))
        choice = top[1].selectbox("Program", options, format_func=_choice_label, index=options.index(start_on),
                                  key="avail_prog", help="Any program, or all of a department's, checks each program "
                                                         "that runs on these dates.")
        c = st.columns([1, 2, 2])
        size = c[0].number_input("Group size", min_value=1, max_value=200, value=8, step=1, key="avail_size")
        support = c[1].selectbox("Support level", C.SUPPORT_LEVELS, format_func=lambda s: _SUPPORT_SHORT[s],
                                 key="avail_support", help=SUPPORT_TIP)
        btype = c[2].selectbox("Booking type", C.BOOKING_TYPES, key="avail_type")
        st.form_submit_button("Find open times", type="primary")
    if not shown:
        return
    if isinstance(dates, (list, tuple)) and len(dates) == 2:
        first, last = dates
    else:
        first = last = dates[0] if isinstance(dates, (list, tuple)) and dates else start
    if (last - first).days > 62:
        st.warning("Showing the first 63 days of that range.")
        last = first + timedelta(days=62)

    key, snap, plans = _schedule(ctx)
    codes = _codes_of(choice)
    many = choice not in C.PROGRAMS  # any program, or a department's: each one in season, with its name
    code = codes[0] if codes else choice
    span = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    left = [c for c in codes if _out_of_season(c, span)] if many else []
    if many and len(left) == len(codes):
        st.info("None of these programs runs on these dates. Pick other dates, or another program.")
        return
    if many:
        result = _find_each(ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode), key, first, last,
                            tuple(c for c in codes if c not in left), int(size), support, btype,
                            catalog.overrides_key(), _snap=snap, _plans=plans)
    else:
        result = _find(ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode), key, first, last, code, int(size), support,
                       btype, catalog.overrides_key(), _snap=snap, _plans=plans)
    closed = rules.closed_days(first, last, ctx.snap.events, btype)
    if not result.empty:
        # Blocks that have already started today can't be booked.
        started = result["start"] < _now(ctx)
        result = result[~started].reset_index(drop=True)
        if result.empty:
            st.info("Those dates have already passed. Pick dates from today on.")
            return
        if not many and (season := _out_of_season(code, result["date"])):
            # The one line that answers, with no count of blocks that started: it doesn't run then either.
            st.info(ui.keep_together(f"{season} Pick dates in its season, or another program."))
            return
        if closed and set(result["date"]) <= set(closed):
            # Closed is closed: every day left is, and the reason is the whole answer.
            st.info(ui.keep_together(f"{booking.closed_line(closed, result['date'])} Pick other dates."))
            return
        if started.any():
            n = int(started.sum())
            st.caption(f"{n} time block{' is' if n == 1 else 's are'} left out: already started.")
    if result.empty:
        st.info("No time blocks to check for that program and booking type.")
        return
    shut = booking.closed_line(closed, result["date"])
    if shut or left:
        out = f"Left out: {_names(left)} {'runs' if len(left) == 1 else 'run'} in another season." if left else ""
        st.caption(ui.keep_together(" ".join(x for x in (shut, out) if x)))
    counts = result["status"].value_counts()
    m = st.columns(4)
    m[0].metric("Open", int(counts.get("Open", 0)))
    m[1].metric("Request only", int(counts.get("Request only", 0)))
    m[2].metric("Blocked", int(counts.get("Blocked", 0)))
    m[3].metric("Staff needed", int(result["staff_needed"].iloc[0]),
                help=f"{ui.plural(int(size), 'participant')} at support level {support}: one staff member per "
                     f"{C.SUPPORT_RATIO[support]} (this ratio is still to be confirmed)")
    if "avail_show" not in st.session_state:  # first time, or back from the other tab: the last choice
        st.session_state["avail_show"] = st.session_state.get("avail_show_kept", ["Open", "Request only"])
    show = st.segmented_control("Show", ["Open", "Request only", "Blocked"], selection_mode="multi", key="avail_show")
    st.session_state["avail_show_kept"] = show
    view = result[result["status"].isin(show or ["Open", "Request only", "Blocked"])].copy()
    if view.empty:
        hidden = ", ".join(f"{int(counts.get(k, 0))} {k.lower()}" for k in ("Open", "Request only", "Blocked")
                           if counts.get(k, 0))
        st.info(f"Nothing to show with this choice ({hidden} in those dates). Pick Blocked under Show to see "
                "why each block is closed, or try other dates or a smaller group.")
        return
    order = {"Open": 0, "Request only": 1, "Blocked": 2}
    view = view.assign(_rank=view["status"].map(order)).sort_values(["_rank", "start", *(["code"] if many else [])])
    view = view.drop(columns="_rank")
    view["Status"] = view["status"].map(_STATUS_ICON)
    view["Date"] = view["date"].apply(lambda d: f"{d:%a %b} {d.day}")
    view["portal_spots"] = view["portal_spots"].apply(lambda v: "—" if pd.isna(v) else f"{int(v)}")
    if many:
        view["Program"] = view["code"].map(lambda c: C.PROGRAMS[c]["name"])
    table = view[["Status", "Date", "block", *(["Program"] if many else []), "staff_free", "staff_needed",
                  "portal_spots", "reasons"]].rename(columns=_COLUMNS)
    st.dataframe(
        table, hide_index=True, height=min(640, 38 + 35 * max(1, len(view))),
        column_config={
            "Salesforce spots left": st.column_config.TextColumn(help="Only for programs people book through "
                                                                      "Salesforce; — means none are listed for "
                                                                      "that block"),
            "Why": st.column_config.TextColumn(width="large"),
        })
    st.caption("“Qualified staff” are people whose role and department fit the program and who aren't already "
               "booked or on time off (on the calendars or in Roundup), over their weekly hours or out of working "
               "days that week. About the data explains where roles come from.")
    slug = re.sub(r"[^a-z0-9]+", "-", choice.lower()).strip("-") if many else code
    st.download_button("Download CSV", result.to_csv(index=False).encode("utf-8"),
                       file_name=f"roundup-availability-{slug}-{first:%Y%m%d}.csv", mime="text/csv",
                       key="avail_csv", on_click="ignore")


# ---------------------------------------------------------------------------
# Build a group schedule (roundup/booking.py)
# ---------------------------------------------------------------------------
_PART_LABELS = list(C.DAY_PARTS.values())
_PART_CODES = {v: k for k, v in C.DAY_PARTS.items()}
_CODE_RE = re.compile(r"\(([A-Z]+)\)$")


def _program_label(code: str) -> str:
    return f"{C.PROGRAMS[code]['name']} ({code})"


def _needs_table(preset: dict) -> pd.DataFrame:
    rows = [{"Program": _program_label(code), "How many": int(count), "When": C.DAY_PARTS.get(part, "Any time")}
            for code, count, part in preset["needs"] if code in C.PROGRAMS]
    return pd.DataFrame(rows, columns=["Program", "How many", "When"])


def _needs_from(table: pd.DataFrame) -> tuple[tuple[str, int, str], ...]:
    out = []
    for row in table.to_dict("records"):
        m = _CODE_RE.search(str(row.get("Program") or ""))
        count = row.get("How many")
        if not m or m.group(1) not in C.PROGRAMS or pd.isna(count) or int(count) < 1:
            continue
        out.append((m.group(1), int(count), _PART_CODES.get(row.get("When"), "any")))
    return tuple(out)


def _in_season(needs: tuple[tuple[str, int, str], ...], days: list) -> tuple[tuple[tuple[str, int, str], ...], str]:
    """The needs whose program runs on at least one of the group's days, and one line naming the rest and when
    they run ("Left out: Challenge Course runs in Spring, Summer and Fall only."), so a preset works all year:
    what doesn't run on the dates is left out, never failed."""
    if not days:
        return needs, ""
    kept, why = [], {}
    for need in needs:
        reasons = [rules.out_of_season(need[0], d) for d in days]
        if all(reasons):
            why.setdefault(need[0], reasons[0])
        else:
            kept.append(need)
    return tuple(kept), ("Left out: " + " ".join(why.values())) if why else ""


def _preset_changed() -> None:
    preset = C.BOOKING_PRESETS.get(st.session_state.get("gb_preset"))
    if not preset:
        return
    st.session_state.update({"gb_type": preset["booking_type"], "gb_size": preset["size"],
                             "gb_support": preset["support"], "gb_per_day": preset["per_day"],
                             "gb_weekdays": preset["weekdays_only"], "gb_needs": _needs_table(preset)})
    st.session_state.pop("gb_dates", None)  # the preset's own dates are worked out again
    ui.bump("gb_editor")


@st.cache_data(show_spinner="Placing every activity…", max_entries=16)
def _plan(mode: str, stamp: float, plans_key: str, first, last, days: tuple, btype: str, size: int, support: str,
          needs: tuple, per_day: int, group: str, cutoff: str, rules_key: str = "", _snap=None, _plans=None):
    """The group's draft on the page's own schedule (`plans_key`, `_snap` and `_plans` as for _find), checked
    against every rule next to it."""
    snap = _snap if _snap is not None else ui._load(mode, stamp, ui._today_key())[0]

    def availability(code: str) -> pd.DataFrame:
        a = _find(mode, stamp, plans_key, first, last, code, size, support, btype, rules_key, _snap=_snap,
                  _plans=_plans)
        return a[a["start"] >= pd.Timestamp(cutoff)] if cutoff and not a.empty else a

    with _rules_in(rules_key):
        placed, unplaced = booking.plan_group(availability, list(days), [booking.Need(*n) for n in needs], per_day)
        drafts = booking.draft_events(placed, group, btype, size)
        problems = booking.check_draft(snap.events, snap.staff, snap.resources, drafts)
    return placed, unplaced, drafts, problems


def _card(p: dict) -> None:
    with st.container(border=True):
        status = "" if p["status"] == "Open" else "  \n**? Request only**"
        st.markdown(f"✎ **{p['block']}**  \n{p['program']}{status}")
        staff = (f"needs {ui.plural(int(p['staff_needed']), 'staff member', 'staff')} · "
                 f"{int(p['staff_free'])} qualified free")
        st.caption(staff + (f" · {p['note']}" if p["note"] else ""))


def _day_head(d) -> str:
    """A day's heading on the draft board: "Mon Dec 21", as every other page writes a day."""
    return f"<div class='rb-dayhead'><span>{d:%a} {d:%b}&nbsp;<b>{d.day}</b></span></div>"


def _board(placed: pd.DataFrame, days: list) -> None:
    for i in range(0, len(days), 7):
        week = days[i:i + 7]
        cols = st.columns(len(week), gap="small")
        for col, d in zip(cols, week):
            mine = placed[placed["date"] == d]
            with col:
                st.markdown(_day_head(d), unsafe_allow_html=True)
                if mine.empty:
                    st.markdown("<div class='rb-muted rb-empty'>Nothing</div>", unsafe_allow_html=True)
                for p in mine.to_dict("records"):
                    _card(p)


def _group_schedule(ctx: ui.Context, shown: bool = True) -> None:
    ui.section("Build a group schedule")
    st.caption("Say what the group needs and Roundup places each activity in an open time block, with the same "
               "checks as Find a time. Then it checks the whole draft against every rule. Nothing is booked: you "
               "get a draft to look over, download and share.")
    presets = list(C.BOOKING_PRESETS)
    if st.session_state.get("gb_preset") not in presets:
        st.session_state["gb_preset"] = presets[0]
        _preset_changed()
    st.selectbox("Start from", presets, format_func=lambda k: C.BOOKING_PRESETS[k]["label"], key="gb_preset",
                 on_change=_preset_changed,
                 help="A preset fills in what the group needs. Change anything before building. "
                      "The presets are examples still to be confirmed with program managers.")
    lo, hi = ui.covered_dates(ctx)
    preset = C.BOOKING_PRESETS[st.session_state["gb_preset"]]
    ui.keep_dates_inside("gb_dates", lo, hi)
    if "gb_dates" not in st.session_state:
        st.session_state["gb_dates"] = booking.preset_dates(preset, ctx.default_day, lo, hi)
    with st.form("gb_form", border=True):
        top = st.columns([2, 2, 1.4])
        group = top[0].text_input("Group", key="gb_name", placeholder="Group or school name",
                                  help="Only shown on this draft. Use the group's name, never a participant's.")
        dates = top[1].date_input("Dates", key="gb_dates", min_value=lo, max_value=hi, format="MM/DD/YYYY",
                                  help=ui.covered_help(ctx))
        btype = top[2].selectbox("Booking type", C.GROUP_BOOKING_TYPES, key="gb_type")
        row = st.columns(4, vertical_alignment="bottom")
        size = row[0].number_input("Group size", min_value=1, max_value=200, step=1, key="gb_size")
        support = row[1].selectbox("Support level", C.SUPPORT_LEVELS, format_func=lambda s: _SUPPORT_SHORT[s],
                                   key="gb_support", help=SUPPORT_TIP)
        per_day = row[2].number_input("Most activities a day", min_value=1, max_value=6, step=1, key="gb_per_day")
        weekdays = row[3].checkbox("Weekdays only", key="gb_weekdays")
        st.markdown("**What the group needs**")
        table = st.data_editor(
            st.session_state["gb_needs"], key=f"gb_editor_{ui.nonce('gb_editor')}", num_rows="dynamic",
            hide_index=True, width="stretch",
            column_config={
                "Program": st.column_config.SelectboxColumn(
                    "Program", options=[_program_label(c) for c in C.PROGRAMS], required=True, width="medium"),
                "How many": st.column_config.NumberColumn("How many", min_value=1, max_value=20, step=1, width="small",
                                                          required=True, help="Times over the whole stay"),
                "When": st.column_config.SelectboxColumn("When", options=_PART_LABELS, required=True, width="small",
                                                         help="Morning starts before noon; evening from 5 PM"),
            })
        st.form_submit_button("Build the schedule", type="primary")
    if not shown:
        return

    if isinstance(dates, (list, tuple)) and len(dates) == 2:
        first, last = dates
    else:
        st.info("Pick a first and a last day.")
        return
    # A closed day (a red day, the center closed, the lodge full for an overnight group) is never one of the
    # group's days, and the page says why (only for the days the group could otherwise come).
    closed = rules.closed_days(first, last, ctx.snap.events, btype)
    days = booking.group_days(first, last, bool(weekdays), closed)
    shut = booking.closed_line(closed, booking.group_days(first, last, bool(weekdays), {}))
    now = _now(ctx)
    if days and max(days) < now.date():
        st.info("Those dates have already passed. Pick dates from today on.")
        return
    if not days and shut:
        st.info(ui.keep_together(f"{shut} Pick other dates."))
        return
    needs, left_out = _in_season(_needs_from(table), days)
    if not days or not needs:
        st.info(ui.keep_together(f"{left_out} Add a program that runs on these dates, or pick other dates.")
                if days and left_out else
                "Add at least one program and pick dates that include a day the group can come.")
        return
    # Blocks that have already started can't be booked. Each block starts on a quarter hour, so counting from now
    # rounded up to one leaves out exactly those, and the draft (cached by its cutoff) holds for 15 minutes.
    cutoff = str(now.ceil("15min"))
    name = group.strip() or "New group"
    key, snap, plans = _schedule(ctx)
    placed, unplaced, drafts, problems = _plan(
        ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode), key, first, last, tuple(days), btype, int(size), support,
        needs, int(per_day), name, cutoff, catalog.overrides_key(), _snap=snap, _plans=plans)

    wanted = sum(n[1] for n in needs)
    conflicts = problems[problems["severity"] == "conflict"] if not problems.empty else problems
    checks = problems[problems["severity"] == "check"] if not problems.empty else problems
    m = st.columns(4)
    m[0].metric("Placed", f"{len(placed)} of {wanted}")
    m[1].metric("Request only", int((placed["status"] == "Request only").sum()) if not placed.empty else 0)
    m[2].metric("Couldn't place", int(unplaced["missing"].sum()) if not unplaced.empty else 0)
    m[3].metric("Conflicts", len(conflicts), help="Rule breaks the draft would cause next to everything already "
                                                  "on the calendars")
    if left_out or shut:
        st.caption(ui.keep_together(" ".join(x for x in (shut, left_out) if x)))
    for u in unplaced.to_dict("records"):
        times = "" if u["missing"] == 1 else f" ({u['missing']} times)"
        st.warning(f"**Couldn't place {u['program']}{times}.** {u['reason']}", icon=":material/event_busy:")
    for v in conflicts.to_dict("records"):
        st.error(f"**{v['rule']}.** {v['message']} {v['recommendation']}", icon=":material/report:")
    for v in checks.to_dict("records"):
        st.info(f"**Worth a look: {v['rule']}.** {v['message']} {v['recommendation']}", icon=":material/info:")

    if placed.empty:
        return
    ui.subsection(f"Draft for {name}")
    if ui.use_lists():
        view = placed.assign(Day=placed["date"].apply(lambda d: f"{d:%a %b} {d.day}"),
                             Status=placed["status"].map(_STATUS_ICON))
        st.dataframe(view[["Day", "block", "program", "Status", "staff_needed", "staff_free", "note"]],
                     hide_index=True, column_config={
                         "block": "Block", "program": "Program", "staff_needed": "Staff needed",
                         "staff_free": "Qualified staff free", "note": st.column_config.TextColumn("Notes", width="large")})
    else:
        _board(placed, days)
    st.caption("✎ = draft, not booked. ? Request only = needs a manager's OK first. To book it, enter each activity "
               "in Salesforce or on the program's Outlook calendar as usual. The downloads below are a copy for "
               "sharing; they don't sync.")
    with st.expander("Download this draft", icon=":material/download:"):
        ui.downloads(drafts, ctx, f"group-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}", key="gb")
