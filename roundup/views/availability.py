"""Booking: find a time for one program (or every program, or a department's), or build a whole group's schedule
at once. It opens on Find a time, on My programs. A closed day (rules.closed_days: a red day, the center closed on
the calendars, the lodge full for an overnight group) is never offered, and each says why.

Find a time answers "When can a program take this group?" as a picture: the days down the side, the program's time
blocks across, every cell a word with an icon where it's open (cell_words: "Open · 3 staff free", "Full", "Closed:
Christmas Day", "Out of season", "Needs staff", "Room in use", "By request"), its full reason on a click with how many people are
left ("Staff: 6 working · 4 in use · 2 free"). A picked time becomes a card with Copy for Salesforce, Print for the
group and Plan a group day. On a phone or with lists on, one row per open time.

Both tabs only suggest. Nothing is booked in Outlook or Salesforce, and nothing is saved in Roundup (owner question
5: the owner chose Copy for Salesforce and Print only, Dec 23, 2026)."""
from __future__ import annotations

import contextlib
import html
import json
import re
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import booking, catalog, icons, planning, todo, words
from .. import config as C
from .. import help as page_help
from .. import data, rules, ui
from ..needs import ANY_PROGRAM
from ..schema import normalize_events

PAGE = "availability"
GROUP_TAB = "Build a group schedule"

# Find a time's grid. A cell's tone (its look) from its mark and word: open (quiet, the calendar-tick icon), by
# request (the hourglass icon), closed or out of season or already started (grey words), and not open (plain words:
# nothing is booked yet, so nobody is short; never orange, never ✕ or ⚠︎). The marks are icons (roundup/icons.py),
# never ✓ or ?: those mean Ready and Staffing unknown on every card (readiness.py), and a time block is neither.
OPEN, ASK, SHUT, NOT_OPEN = "open", "ask", "shut", "no"
OPEN_MARK, ASK_MARK = "available", "waiting"  # icons.ICONS names, drawn by mark_html / mark_md
STARTED = "Already started"
OUT_OF_SEASON = "Out of season"
ROOM_CLOSED = "Room closed"
FULL, NEEDS_STAFF, ROOM_IN_USE, BY_REQUEST, NONE_OPEN = "Full", "Needs staff", "Room in use", "By request", "Not open"
# What else keeps a block from being booked, by the rule that does (rules.find_availability's checks), most telling
# first: a cell names one, and its reason on a click says them all.
_RULE_WORDS = (("room_closed", ROOM_CLOSED), ("room_double_booked", ROOM_IN_USE),
               ("horse_double_booked", "Horse in use"), ("double_booked_program", "Already running"),
               ("program_vs_session", "Session then"), ("block_capacity", "Block full"),
               ("bike_sharing", "Bikes in use"), ("weekdays_only", "Weekdays only"),
               ("time_blocks", "Not a time block"))
_GREY = {STARTED, OUT_OF_SEASON, ROOM_CLOSED}
PICK, USE, SHOW, PRINT_NOW = "_rb_bk_pick", "_rb_bk_use", "_rb_bk_show", "_rb_bk_print_now"
COPY_NOW = "_rb_bk_copy_now"  # session: Copy for Salesforce clicks, so the copy to the clipboard runs once a click
SAVED_NOTHING = "Paste it into the booking in Salesforce. Nothing is saved in Roundup."
_PARTS = (("morning", "Morning"), ("afternoon", "Afternoon"), ("evening", "Evening"))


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


def rule_words(events: pd.DataFrame, resources: pd.DataFrame, first, last, code: str, size: int,
               booking_type: str) -> dict[tuple[date, str], str]:
    """What keeps each of a program's time blocks from `first` to `last` from being booked, beyond the closed days,
    the season, Salesforce's spots and staff (cell_words reads those from the row): {(day, block label): a word},
    from the rules themselves, never from the reasons' words. The blocks find_availability checks, put on the
    schedule as it puts them, through the same checks (rules._CANDIDATE_CHECKS and the room checks, with the rules
    as changed on Conflicts > Rules); a part of a day the center is closed reads "Closed: <why>". A check, a rule
    that only asks for a request, and a clash with a Salesforce offering the group can join leave a block open, as
    there."""
    prog = C.PROGRAMS[code]
    lo, hi = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    act = rules.active(events)
    act = act[(act["start"] < hi) & (act["end"] > lo)]
    dept = ("Groups & Military" if booking_type == "overnight group"
            else C.PROGRAM_DEPARTMENTS.get(code, C.UNASSIGNED))
    cands: dict[str, dict] = {}
    d = first
    while d <= last:
        for b in rules.candidate_blocks(code, booking_type):
            cid = f"{rules.CANDIDATE_ID}{d:%Y%m%d}{b['start']:%H%M}"
            cands[cid] = {
                "event_id": cid, "source": "candidate", "title": f"New {prog['name']} {booking_type}",
                "department": dept, "event_type": booking_type, "program": prog["name"], "program_code": code,
                "start": pd.Timestamp(datetime.combine(d, b["start"])),
                "end": pd.Timestamp(datetime.combine(d, b["end"])), "all_day": False,
                "buffer_before_min": prog["before"], "buffer_after_min": prog["after"],
                "location": prog["location"], "rooms": [prog["room"]] if prog["room"] else [], "vehicles": [],
                "equipment": [prog["equipment"]] if prog["equipment"] else [], "staff": [],
                "group_name": "New booking", "status": "confirmed", "manager_approved": False,
                "parse_confidence": "high", "spots_remaining": float("nan"), "staff_expected": float("nan"),
                "staff_assigned": float("nan"), "notes": "", "calendar": "", "updated_at": pd.Timestamp.max,
                "_block": b["label"]}
        d += timedelta(days=1)
    if not cands:
        return {}
    trial = pd.concat([act, pd.DataFrame(list(cands.values())).drop(columns=["_block"])], ignore_index=True)
    trial["all_day"] = trial["all_day"].astype(bool)
    trial["manager_approved"] = trial["manager_approved"].astype(bool)
    found = [v for check in rules._CANDIDATE_CHECKS for v in check(trial)]
    found += [v for check in (rules.check_room_double_booking, rules.check_room_closed,
                              rules.check_horse_double_booking) for v in check(trial, resources)]
    found = rules.apply_rule_settings(found)
    portal = act[(act["source"] == "portal")
                 & act["program_code"].astype(str).str.split("/").apply(lambda cs: code in cs)]
    hit: dict[str, set[str]] = {}
    for v in found:
        if v.severity == "check" or v.request_only:
            continue
        for cid in set(v.event_ids) & set(cands):
            cand, others = cands[cid], set(v.event_ids) - {cid}
            offers = portal[(portal["start"] < cand["end"]) & (portal["end"] > cand["start"])]
            known = offers["spots_remaining"].dropna()
            if not known.empty and int(known.clip(lower=0).sum()) >= size and others \
                    and others <= set(offers["event_id"]):
                continue  # the clash is the offering itself, which has room to join
            hit.setdefault(cid, set()).add(v.rule_id)
    shut = rules.center_closures(act)
    out: dict[tuple[date, str], str] = {}
    for cid, cand in cands.items():
        part = next((c for c in shut if rules.overlaps(c["start"], c["end"], cand["start"], cand["end"])), None)
        if part is not None:
            out[(cand["start"].date(), cand["_block"])] = _closed_word(rules.CLOSED, rules.closure_reason(part))
            continue
        word = next((w for rule, w in _RULE_WORDS if rule in hit.get(cid, ())), "")
        if word:
            out[(cand["start"].date(), cand["_block"])] = word
    return out


@st.cache_data(show_spinner=False, max_entries=32)
def _rule_words(mode: str, stamp: float, plans_key: str, first, last, code: str, size: int, btype: str,
                rules_key: str = "", _snap=None) -> dict:
    """rule_words on the page's own schedule, kept as _find is (`plans_key` stands for `_snap`)."""
    snap = _snap if _snap is not None else ui._load(mode, stamp, ui._today_key())[0]
    with _rules_in(rules_key):
        return rule_words(snap.events, snap.resources, first, last, code, size, btype)


def working(events: pd.DataFrame, staff: pd.DataFrame, plans: planning.Plans | None, first, last, code: str,
            booking_type: str) -> dict[date, int]:
    """How many of the program's qualified people (rules.staff_pool) are at work each day from `first` to `last`:
    with a booking that day, or usual hours on file for it (planning.hours_on), and never anyone on time off that
    day (on the calendars or approved in Roundup). The staffing line's first number ("6 working")."""
    days = list(pd.date_range(first, last).date)
    pool = (set(rules.staff_pool(staff, code, booking_type)["staff_id"])
            if staff is not None and not staff.empty else set())
    if not pool:
        return {d: 0 for d in days}
    act = rules.active(_with_time_off(events, plans, first, last))
    lo, hi = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    act = act[(act["start"] < hi) & (act["end"] > lo)]
    people = rules.explode_staff(act) if not act.empty else pd.DataFrame()
    if not people.empty:
        people = people[people["staff_id"].isin(pool)]
    out: dict[date, int] = {}
    for d in days:
        start, end = pd.Timestamp(d), pd.Timestamp(d) + pd.Timedelta(days=1)
        that_day = people[(people["start"] < end) & (people["end"] > start)] if not people.empty else people
        away = set(that_day.loc[that_day["event_type"] == "time off", "staff_id"]) if not that_day.empty else set()
        at_work = (set(that_day.loc[that_day["event_type"] != "time off", "staff_id"]) if not that_day.empty
                   else set())
        if plans is not None:
            at_work |= {sid for sid in pool if planning.hours_on(plans, sid, d)}
        out[d] = len((at_work & pool) - away)
    return out


def in_use(events: pd.DataFrame, staff: pd.DataFrame, plans: planning.Plans | None, first, last, code: str,
           booking_type: str) -> dict[tuple[date, str], int]:
    """How many of the program's qualified people (rules.staff_pool) are on another booking during each of its time
    blocks from `first` to `last`: {(day, block label): n}. Time off is never a booking, and nobody on time off that
    day counts. The staffing line's middle number ("4 in use")."""
    blocks = rules.candidate_blocks(code, booking_type)
    days = list(pd.date_range(first, last).date)
    out = {(d, b["label"]): 0 for d in days for b in blocks}
    pool = (set(rules.staff_pool(staff, code, booking_type)["staff_id"])
            if staff is not None and not staff.empty else set())
    if not pool or not blocks:
        return out
    act = rules.active(_with_time_off(events, plans, first, last))
    lo, hi = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    act = act[(act["start"] < hi) & (act["end"] > lo)]
    people = rules.explode_staff(act) if not act.empty else pd.DataFrame()
    if people.empty:
        return out
    people = people[people["staff_id"].isin(pool)]
    off = people[people["event_type"] == "time off"]
    on = people[people["event_type"] != "time off"]
    for d in days:
        day_lo, day_hi = pd.Timestamp(d), pd.Timestamp(d) + pd.Timedelta(days=1)
        away = set(off.loc[(off["start"] < day_hi) & (off["end"] > day_lo), "staff_id"])
        for b in blocks:
            s, e = pd.Timestamp(datetime.combine(d, b["start"])), pd.Timestamp(datetime.combine(d, b["end"]))
            busy = set(on.loc[(on["start"] < e) & (on["end"] > s), "staff_id"]) - away
            out[(d, b["label"])] = len(busy)
    return out


@st.cache_data(show_spinner=False, max_entries=32)
def _working(mode: str, stamp: float, plans_key: str, first, last, code: str, btype: str, _snap=None,
             _plans=None) -> dict:
    """{"day": working, "block": in_use} on the page's own schedule, once per range, program and plans key (as _find
    is kept)."""
    snap = _snap if _snap is not None else ui._load(mode, stamp, ui._today_key())[0]
    return {"day": working(snap.events, snap.staff, _plans, first, last, code, btype),
            "block": in_use(snap.events, snap.staff, _plans, first, last, code, btype)}


def staff_line(working_n: int, free: int, busy: int | None = None) -> str:
    """"6 working · 4 in use · 2 free": the program's qualified people at work that day, how many of them can't take
    the group then (the working less the free, never below 0) and how many could (find_availability's staff free).
    Someone free for it, or on another booking then (`busy`, in_use), is at work, so the working never reads fewer
    than those two together, and the three numbers always add up."""
    free = max(0, int(free))
    working_n = max(int(working_n), max(0, int(busy or 0)) + free)
    return f"{working_n} working · {working_n - free} in use · {free} free"


def day_working(staffing: dict, result: pd.DataFrame) -> dict:
    """_working's numbers with one "working" a day, the same in each of its time blocks: at least the most in use
    and free together in any of them (someone free or on a booking is at work), so a day never reads "15 working"
    in one block and "18 working" in the next."""
    day, block = dict(staffing.get("day", {})), staffing.get("block", {})
    for r in result.to_dict("records"):
        d = r["date"]
        day[d] = max(int(day.get(d, 0)), int(block.get((d, r["block"]), 0)) + max(0, int(r["staff_free"])))
    return {"day": day, "block": block}


def _staffing(staffing: dict, d: date, block: str, free: int) -> str:
    """The staffing line for one time block from _working's numbers (an empty dict: none known, all 0)."""
    return staff_line(staffing.get("day", {}).get(d, 0), free, staffing.get("block", {}).get((d, block), 0))


def _closed_word(kind: str, name: str) -> str:
    """A closed day's word in a cell, Home's words without the full stop: "Closed: Christmas Day", "Lodge full:
    Retreat", "Closed"."""
    return rules.closed_reason(kind, name).rstrip(".")


def _known(spots) -> int | None:
    """Salesforce's spots left as a number, or None when none are listed."""
    try:
        return None if spots is None or pd.isna(spots) else int(spots)
    except (TypeError, ValueError):
        return None


def cell_words(row, *, size: int | None = None, closed: dict | None = None,
               blocked: str = "") -> tuple[str, str, str]:
    """(mark, word, reason) for one of find_availability's rows: its cell in Find a time's grid, from the row's
    numbers and the rules' own functions, never by matching the reasons' words.

    - started today (the row's `started`): "Already started";
    - a closed day (rules.closed_days; `closed` as it gives them, the red days alone when None): "Closed: Christmas
      Day";
    - out of season (rules.out_of_season on the row's `code`): "Out of season";
    - Salesforce's spots known and fewer than the group (`size`): "Full";
    - qualified staff free under the staff needed: "Needs staff";
    - blocked for anything else: `blocked` (rule_words: "Room in use", "Block full"), else "Not open";
    - Request only: "By request" (ASK_MARK, the hourglass);
    - open: "Open · 3 staff free" ("Open · 3 staff free · 6 spots" when Salesforce's spots are known; OPEN_MARK, the
      calendar tick).

    The reason is the row's own, in full (find_availability's reasons, or its notes for an open block)."""
    get = row.get if hasattr(row, "get") else (lambda k, default=None: getattr(row, k, default))
    d = get("date")
    d = d.date() if isinstance(d, (pd.Timestamp, datetime)) else d
    reason = str(get("reasons") or "").strip()
    if get("started", False):
        return "", STARTED, "This time block has already started."
    shut = (rules.closed_days(d, d) if closed is None else closed).get(d)
    if shut is not None:
        return "", _closed_word(*shut), reason or rules.closed_reason(*shut)
    code = get("code")
    if isinstance(code, str) and code in C.PROGRAMS and (season := rules.out_of_season(code, d)):
        return "", OUT_OF_SEASON, reason or season
    spots, status = _known(get("portal_spots")), str(get("status") or "")
    if spots is not None and ((spots < size) if size else (spots <= 0 and status == "Blocked")):
        return "", FULL, reason
    free, needed = int(get("staff_free") or 0), int(get("staff_needed") or 0)
    if free < needed:
        return "", NEEDS_STAFF, reason
    if status == "Blocked":
        return "", blocked or NONE_OPEN, reason
    if status == "Request only":
        return ASK_MARK, BY_REQUEST, reason
    return OPEN_MARK, f"Open · {free} staff free" + (f" · {ui.plural(spots, 'spot')}" if spots else ""), reason


def tone(mark: str, word: str) -> str:
    """A cell's look: open, by request, grey (closed, out of season, already started) or not open."""
    if mark == OPEN_MARK:
        return OPEN
    if mark == ASK_MARK:
        return ASK
    if word in _GREY or word.startswith((rules.CLOSED, rules.LODGE_FULL)):
        return SHUT
    return NOT_OPEN


_JOIN = tuple((re.compile(p), r) for p, r in (
    (r"\bLevel (I{1,3})\b", "Level\u00a0\\1"),                     # Level II
    (r"\b(\d+) (?=staff|spots?\b|programs?\b|people\b|person\b)", "\\1\u00a0"),  # 3 staff, 6 spots
    (r"\bstaff (free|needed)\b", "staff\u00a0\\1"),                # staff free
))


def _keep(text: str) -> str:
    """ui.keep_together, and a support level ("Level II"), a count and its noun ("3 staff", "6 spots") and "staff
    free" kept whole too: the words on the grid, its list and the card never leave one of those split."""
    out = ui.keep_together(text)
    for pattern, repl in _JOIN:
        out = pattern.sub(repl, out)
    return out


def _head(text: str) -> str:
    """A time block's heading as HTML: kept whole, but free to break after its dash ("10:30–" over "11:45 AM") in a
    narrow column, never inside "AM"."""
    return html.escape(_keep(text)).replace("–\u2060", "–<wbr>")


def _said(mark: str, word: str) -> str:
    """A cell in plain words (a screen reader's name, a reason's line): its word alone, the mark being an icon."""
    return str(word).strip()


def mark_html(mark: str) -> str:
    """A cell's mark as HTML: the open or by-request icon (hidden from screen readers: the word says it), or ''."""
    return icons.icon(mark) if mark in (OPEN_MARK, ASK_MARK) else ""


def mark_md(mark: str) -> str:
    """A cell's mark in a button's own words (Streamlit's :material/...: syntax), with the space after it, or ''."""
    return f"{icons.md(mark)} " if mark in (OPEN_MARK, ASK_MARK) else ""


def said_html(mark: str, word: str) -> str:
    """A cell as HTML: its icon, then its word kept whole (_keep)."""
    return f"{mark_html(mark)}{html.escape(_keep(_said(mark, word)))}"


def _day_words(d) -> str:
    return f"{d:%a %b} {d.day}"


def _part_of(start) -> str:
    """The part of the day a time block starts in, as Build a group schedule's When says it."""
    h = pd.Timestamp(start).hour
    return "morning" if h < 12 else "afternoon" if h < 17 else "evening"


def _columns(codes: list[str], btype: str, many: bool) -> list[tuple[str, str]]:
    """The grid's columns as (key, heading): the program's time blocks; for several programs that share one set of
    blocks those, else the parts of the day (Morning, Afternoon, Evening)."""
    sets = {C.PROGRAMS[c]["blocks"] for c in codes}
    if not many or len(sets) == 1:
        return [(b["label"], b["label"]) for b in rules.candidate_blocks(codes[0], btype)]
    return [(k, v) for k, v in _PARTS if k != "evening" or btype == "overnight group"]


def grid_cells(result: pd.DataFrame, columns: list[tuple[str, str]], *, many: bool, size: int | None,
               closed: dict, blocked: dict | None = None) -> dict[tuple[date, str], dict]:
    """{(day, column key): {mark, word, reason, rows}} for Find a time's grid. One program: a cell per row
    (cell_words). Several: each cell counts the programs open in it ("3 programs open", "2 by request"), and
    its reason lists each program with its word and staff free."""
    blocked = blocked or {}
    keys = {k for k, _ in columns}
    cells: dict[tuple[date, str], dict] = {}
    for r in result.to_dict("records"):
        col = r["block"] if r["block"] in keys else _part_of(r["start"])
        mark, word, reason = cell_words(r, size=size, closed=closed, blocked=blocked.get((r["date"], r["block"]), ""))
        cells.setdefault((r["date"], col), {"rows": []})["rows"].append({**r, "mark": mark, "word": word,
                                                                          "reason": reason})
    for cell in cells.values():
        rows = cell["rows"]
        if not many:
            cell.update(mark=rows[0]["mark"], word=rows[0]["word"], reason=rows[0]["reason"])
            continue
        opened = {r["code"] for r in rows if r["mark"] == OPEN_MARK}  # programs, not their blocks
        asked = {r["code"] for r in rows if r["mark"] == ASK_MARK} - opened
        same = {r["word"] for r in rows}
        if opened:
            cell.update(mark=OPEN_MARK, word=f"{ui.plural(len(opened), 'program')} open")
        elif asked:
            cell.update(mark=ASK_MARK, word=f"{len(asked)} by request")
        elif len(same) == 1 and tone("", next(iter(same))) == SHUT:
            cell.update(mark="", word=next(iter(same)))
        else:
            cell.update(mark="", word="None open")
        lines = []
        for r in sorted(rows, key=lambda r: (r["mark"] != OPEN_MARK, r["mark"] != ASK_MARK,
                                             C.PROGRAMS[r["code"]]["name"], r["start"])):
            when = "" if r["block"] in keys else f" {r['block']}"
            staff = ("" if "staff free" in r["word"] or tone(r["mark"], r["word"]) == SHUT
                     else f" · {int(r['staff_free'])} staff free")
            lines.append(f"{C.PROGRAMS[r['code']]['name']}{when}: {_said(r['mark'], r['word'])}{staff}")
        cell["reason"] = "\n".join(lines)
    return cells


def grid_html(rows: pd.DataFrame, *, key: str, size: int | None = None, booking_type: str = "day group",
              code: str | None = None, closed: dict | None = None, blocked: dict | None = None) -> str:
    """Find a time's grid as an HTML table, with no clicks: a row per day, a column per time block, each cell its
    mark and word (cell_words). For Sales' Open times for groups, so both pages draw one picture. `rows` are
    find_availability's (with `code` for several programs, or give `code`; a `started` column marks today's blocks
    that have begun); `key` names the table for a screen reader and its CSS class; `blocked` is rule_words' (what
    else keeps a block from being booked: "Block full", "Room in use"), as Booking passes it."""
    if rows is None or rows.empty:
        return ""
    rows = rows.copy()
    if "code" not in rows.columns:
        rows["code"] = code or ""
    codes = sorted(set(rows["code"]))
    many = len(codes) > 1
    days = sorted(set(rows["date"]))
    if closed is None:
        closed = rules.closed_days(days[0], days[-1], booking_type=booking_type)
    if all(c in C.PROGRAMS for c in codes):
        columns = _columns(codes, booking_type, many)
    else:  # programs Roundup doesn't know: the blocks the rows have, in time order
        columns = [(b, b) for b in dict.fromkeys(rows.sort_values("start")["block"])]
    cells = grid_cells(rows, columns, many=many, size=size, closed=closed, blocked=blocked)
    slug = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")
    heads = "<th scope='col'>Day</th>" + "".join(f"<th scope='col'>{_head(h)}</th>" for _, h in columns)
    body = []
    for d in days:
        tds = []
        for k, h in columns:
            cell = cells.get((d, k))
            if cell is None:
                tds.append(f"<td data-label='{html.escape(h)}' class='rb-bk-none'></td>")
                continue
            t = tone(cell["mark"], cell["word"])
            tds.append(f"<td data-label='{html.escape(h)}' class='rb-bk-{t}'>"
                       f"{said_html(cell['mark'], cell['word'])}</td>")
        body.append(f"<tr><th scope='row'>{html.escape(_keep(_day_words(d)))}</th>{''.join(tds)}</tr>")
    return (f"<div class='rb-board-wrap rb-bk-grid rb-bk-{slug}' role='region' aria-label='{html.escape(key)}' "
            f"tabindex='0'><table class='rb-board'><thead><tr>{heads}</tr></thead><tbody>{''.join(body)}</tbody>"
            "</table></div>")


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
    """"Indoor Climbing", "All Recreation programs", "Any program": a program by its name (words.program), never
    its code."""
    if choice in C.PROGRAMS:
        return words.program(choice) or C.PROGRAMS[choice]["name"]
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
# The Support level pickers say each level in a few words (owner question 4): a picked choice is drawn in a one-line
# box that can't wrap, so the words are short enough for Find a time's one row at 1366 px ("III · one-to-one"); the
# long ones stay in words.support (the count line, the card, Copy for Salesforce) and in the picker's help.
_SUPPORT_SHORT = {"I": "I · independent", "II": "II · some support", "III": "III · one-to-one"}
SUPPORT_TIP = ("Support levels, by how much help each person needs: I, mostly independent; II, some support; III, "
               "one-to-one support.")


def _default_dates(ctx: ui.Context) -> tuple[date, date]:
    """Find a time's dates before anyone picks: today (Utah's) and the 13 days after, inside what the data covers."""
    lo, hi = ui.covered_dates(ctx)
    start = min(max(lo, ctx.default_day), hi)
    return start, min(start + timedelta(days=13), hi)


def dates_words(first: date, last: date) -> str:
    """'Dec 27 to Jan 9', or one day 'Dec 27': a page's dates on its title row."""
    one = f"{first:%b} {first.day}"
    return one if last == first else f"{one} to {last:%b} {last.day}"


def _picked_dates(key: str, default: tuple[date, date] | None) -> tuple[date, date] | None:
    picked = st.session_state.get(key)
    if isinstance(picked, (list, tuple)) and picked:
        return (picked[0], picked[-1])
    return default


def title_words(ctx: ui.Context) -> str:
    """The title row's words: the page and the dates the open tab searches ("Booking · Dec 27 to Jan 9"): Build a
    group schedule's once it's open and has dates, else Find a time's."""
    dates = _picked_dates("avail_dates", _default_dates(ctx))
    if st.session_state.get("booking_tab") == GROUP_TAB:
        dates = _picked_dates("gb_dates", dates)
    return f"Booking · {dates_words(*dates)}" if dates else "Booking"


def filters_on(ctx: ui.Context, start_on: str) -> int:
    """How many of Find a time's fields differ from how it opens (its dates, program, group of 8, support level I and
    a day group), for a phone's one 'Filters (N on)' pop-over."""
    ss = st.session_state
    dates = _picked_dates("avail_dates", None)
    return sum((dates is not None and tuple(dates) != _default_dates(ctx),
                ss.get("avail_prog", start_on) != start_on,
                int(ss.get("avail_size", 8) or 8) != 8,
                ss.get("avail_support", C.SUPPORT_LEVELS[0]) != C.SUPPORT_LEVELS[0],
                ss.get("avail_type", C.BOOKING_TYPES[0]) != C.BOOKING_TYPES[0]))


def filters_label(n: int) -> str:
    return f"Filters ({n} on)" if n else "Filters"


def render(ctx: ui.Context) -> None:
    with page_help.title_row(f"rb_title_{PAGE}"):  # the dates on the title row, as Open needs and the Calendar do
        page_help.title_beside(PAGE, "Booking", title_words(ctx))
    # Only the open tab is worked out (picking the other one reruns the page). Both forms are always drawn,
    # so what someone filled in on one tab is still there when they come back to it. Find a time opens first.
    time_tab, group_tab = st.tabs(["Find a time", "Build a group schedule"], key="booking_tab", on_change="rerun")
    with time_tab:
        _find_a_time(ctx, shown=time_tab.open)
    with group_tab:
        _group_schedule(ctx, shown=group_tab.open)


def _find_a_time(ctx: ui.Context, shown: bool = True) -> None:
    ui.section("Find a time")
    st.caption("Pick a program (or any program), the dates and the group. Every time block says whether it's open: "
               "click one for why, and to use it. It only suggests times: nothing is booked or saved.")
    options, start_on = _choices(ctx)
    _keep_choice(ctx, "avail_prog", options)
    lo, hi = ui.covered_dates(ctx)
    start, end = _default_dates(ctx)
    ui.keep_dates_inside("avail_dates", lo, hi)
    st.html(FORM_CSS)
    # On a phone the search folds into one pop-over, "Filters (N on)", with the search as it stands in words beside
    # it, so the open times come first on the screen.
    fold = contextlib.nullcontext()
    if ui.is_phone():
        fold = st.popover(filters_label(filters_on(ctx, start_on)), icon=":material/filter_list:")
        st.markdown(f"<p class='rb-bk-search'>{html.escape(_search_words(start_on, (start, end)))}</p>",
                    unsafe_allow_html=True)
    with fold, st.form("avail_form", border=True), st.container(key="avail_fields"):
        # The fields and Find open times in one row where they fit whole, else wrapped onto a second (FORM_CSS: each
        # field as wide as its longest choice, so none is cut off); Streamlit stacks them on a phone.
        spots = st.columns([2.6, 2.3, 0.9, 2.6, 1.7, 1.5], vertical_alignment="bottom")
        dates = spots[0].date_input("Dates", value=(start, end), min_value=lo, max_value=hi, key="avail_dates",
                                    format="MM/DD/YYYY", help=ui.covered_help(ctx))
        choice = spots[1].selectbox("Program", options, format_func=_choice_label, index=options.index(start_on),
                                    key="avail_prog", help="Any program, or all of a department's, checks each "
                                                           "program that runs on these dates.")
        size = spots[2].number_input("Group size", min_value=1, max_value=200, value=8, step=1, key="avail_size")
        support = spots[3].selectbox("Support level", C.SUPPORT_LEVELS, format_func=lambda s: _SUPPORT_SHORT[s],
                                     key="avail_support", help=SUPPORT_TIP)
        btype = spots[4].selectbox("Kind of booking", C.BOOKING_TYPES, format_func=words.kind, key="avail_type")
        spots[5].form_submit_button("Find open times", type="primary")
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
    searched = [c for c in codes if c not in left] if many else [code]
    mode, stamp, rules_key = ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode), catalog.overrides_key()
    if many:
        result = _find_each(mode, stamp, key, first, last, tuple(searched), int(size), support, btype, rules_key,
                            _snap=snap, _plans=plans)
    else:
        result = _find(mode, stamp, key, first, last, code, int(size), support, btype, rules_key, _snap=snap,
                       _plans=plans)
    closed = rules.closed_days(first, last, ctx.snap.events, btype)
    if result.empty:
        st.info("No time blocks to check for that program and kind of booking.")
        return
    now = _now(ctx)
    result = result[result["date"] >= now.date()].reset_index(drop=True)  # days gone by
    started = result["start"] < now  # today's blocks that have begun: in the grid as "Already started"
    if result.empty or started.all():
        st.info("Those dates have already passed. Pick dates from today on.")
        return
    if not many and (season := _out_of_season(code, result.loc[~started, "date"])):
        # The one line that answers: it doesn't run on any of these days.
        st.info(ui.keep_together(f"{season} Pick dates in its season, or another program."))
        return
    if closed and set(result.loc[~started, "date"]) <= set(closed):
        # Closed is closed: every day left is, and the reason is the whole answer.
        st.info(ui.keep_together(f"{booking.closed_line(closed, result['date'])} Pick other dates."))
        return
    result = result.assign(started=started.to_numpy())
    if not many:
        result = result.assign(code=code)
    shut = booking.closed_line(closed, result["date"])
    if shut or left:
        out = f"Left out: {_names(left)} {'runs' if len(left) == 1 else 'run'} in another season." if left else ""
        st.caption(ui.keep_together(" ".join(x for x in (shut, out) if x)))
    blocked = {} if many else _rule_words(mode, stamp, key, first, last, code, int(size), btype, rules_key,
                                          _snap=snap)
    columns = _columns(searched, btype, many)
    cells = grid_cells(result, columns, many=many, size=int(size), closed=closed, blocked=blocked)
    staffing = {} if many else day_working(
        _working(mode, stamp, key, first, last, code, btype, _snap=snap, _plans=plans), result)
    asked = {"codes": tuple(searched), "size": int(size), "support": support, "btype": btype, "many": many,
             "id": f"{'/'.join(searched)}|{first}|{last}|{int(size)}|{support}|{btype}"}
    _count_line(result, cells, asked)
    st.html(GRID_CSS)
    if ui.use_lists() or ui.is_phone():
        _open_list(ctx, cells, asked)
    else:
        _grid(ctx, cells, columns, sorted(set(result["date"])), asked, staffing)
    st.caption("Qualified staff are people whose role and department fit the program and who aren't already "
               "booked or on time off (on the calendars or in Roundup), over their weekly hours or out of working "
               "days that week. About the data explains where roles come from.")
    slug = re.sub(r"[^a-z0-9]+", "-", choice.lower()).strip("-") if many else code
    st.download_button("Download CSV", result.drop(columns=["started"]).to_csv(index=False).encode("utf-8"),
                       file_name=f"roundup-availability-{slug}-{first:%Y%m%d}.csv", mime="text/csv",
                       key="avail_csv", on_click="ignore")


def _search_words(start_on: str, dates: tuple) -> str:
    """The search as it stands, for its folded line on a phone: "Search: Indoor Climbing · Dec 27 to Jan 9 · 8
    people · Day group"."""
    ss = st.session_state
    picked = ss.get("avail_dates", dates)
    first, last = (tuple(picked) * 2)[:2] if isinstance(picked, (list, tuple)) and picked else dates
    when = f"{first:%b} {first.day}" + ("" if last == first else f" to {last:%b} {last.day}")
    bits = [_choice_label(ss.get("avail_prog", start_on)), when,
            ui.plural(int(ss.get("avail_size", 8)), "person", "people"),
            words.kind(ss.get("avail_type", C.BOOKING_TYPES[0]))]
    return _keep("Search: " + " · ".join(bits))


def _count_line(result: pd.DataFrame, cells: dict, asked: dict) -> None:
    """One quiet line over the grid: how many time blocks are open, by request and not open (for several programs,
    programs' times), and the staff the group needs."""
    rows = [r for cell in cells.values() for r in cell["rows"] if not r.get("started")]
    n_open = sum(r["mark"] == OPEN_MARK for r in rows)
    n_ask = sum(r["mark"] == ASK_MARK for r in rows)
    what = "programs' time blocks" if asked["many"] else "time blocks"
    needed = int(result["staff_needed"].iloc[0])
    counts = [f"{n_open} open", *([f"{n_ask} by request"] if n_ask else []),
              f"{len(rows) - n_open - n_ask} not open"]
    st.caption(ui.keep_together(
        f"{', '.join(counts[:-1])} and {counts[-1]} of {len(rows)} {what}. "
        f"{ui.plural(asked['size'], 'person', 'people')} at {words.support(asked['support'])} need "
        f"{ui.plural(needed, 'staff member', 'staff')} (one for every {C.SUPPORT_RATIO[asked['support']]}, still "
        "to be confirmed)."))


def _label(text: str) -> str:
    """A button's words with Markdown's own characters taken literally."""
    return re.sub(r"([\\`*_\[\]#$<>|~])", r"\\\1", _keep(text))


def _picked(asked: dict) -> tuple[date, str] | None:
    pick = st.session_state.get(PICK)
    if not pick or pick.get("id") != asked["id"]:
        return None
    return date.fromisoformat(pick["day"]), pick["col"]


def _pick(day: str, col: str, asked_id: str) -> None:
    """A click on a cell: its reason opens under its day (a second click closes it), and the card of another cell
    goes."""
    if st.session_state.get(PICK) == {"id": asked_id, "day": day, "col": col}:
        st.session_state.pop(PICK, None)
    else:
        st.session_state[PICK] = {"id": asked_id, "day": day, "col": col}
    st.session_state.pop(USE, None)
    st.session_state.pop(SHOW, None)


def _grid(ctx: ui.Context, cells: dict, columns: list[tuple[str, str]], days: list, asked: dict,
          staffing: dict) -> None:
    """The days down the side and the time blocks across, each cell a keyed tertiary button with its mark and word.
    A click opens its reason under its day's row, never a pop-up over the grid."""
    pick = _picked(asked)
    widths = [1.1] + [1] * len(columns)
    with st.container(key="bk_grid"):
        head = st.columns(widths, gap="small", vertical_alignment="bottom")
        head[0].markdown("<div class='rb-bk-head'>Day</div>", unsafe_allow_html=True)
        for col, (_, h) in zip(head[1:], columns):
            col.markdown(f"<div class='rb-bk-head'>{_head(h)}</div>", unsafe_allow_html=True)
        if len(days) == 1 and staffing:  # one day: the staffing under each block's heading
            d = days[0]
            line = st.columns(widths, gap="small")
            line[0].markdown("<div class='rb-bk-sub'>Staff</div>", unsafe_allow_html=True)
            for col, (k, _) in zip(line[1:], columns):
                cell = cells.get((d, k))
                if cell is not None and not cell["rows"][0].get("started"):
                    col.markdown(f"<div class='rb-bk-sub'>"
                                 f"{_staffing(staffing, d, k, cell['rows'][0]['staff_free'])}</div>",
                                 unsafe_allow_html=True)
        for d in days:
            with st.container(key=f"bk_day_{d:%Y%m%d}"):
                row = st.columns(widths, gap="small", vertical_alignment="center")
                row[0].markdown(f"<div class='rb-bk-day'>{html.escape(_keep(_day_words(d)))}</div>",
                                unsafe_allow_html=True)
                for col, (k, h) in zip(row[1:], columns):
                    cell = cells.get((d, k))
                    if cell is None:
                        col.markdown("<div class='rb-bk-none rb-muted'>None</div>", unsafe_allow_html=True)
                        continue
                    said = _said(cell["mark"], cell["word"])
                    on = pick == (d, k)
                    wkey = f"bkc_{tone(cell['mark'], cell['word'])}{'_on' if on else ''}_{ui.wkey(d, k)}"
                    col.button(mark_md(cell["mark"]) + _label(said), key=wkey, type="tertiary", width="stretch",
                               on_click=_pick,
                               args=(d.isoformat(), k, asked["id"]))
                    ui.name_button(wkey, f"{_day_words(d)}, {h}: {said}")
                if pick is not None and pick[0] == d and (cell := cells.get(pick)) is not None:
                    _why(ctx, cell, d, dict(columns)[pick[1]], asked, staffing)


def _why(ctx: ui.Context, cell: dict, d: date, heading: str, asked: dict, staffing: dict) -> None:
    """A picked cell's reason in full, then the staffing line, then Use this time for an open or by-request time
    (and its card once used)."""
    with st.container(border=True, key="bk_why"):
        st.markdown(f"<div class='rb-bk-why-head'><b>{html.escape(_keep(_day_words(d)))} · "
                    f"{html.escape(_keep(heading))}</b> · "
                    f"{said_html(cell['mark'], cell['word'])}</div>",
                    unsafe_allow_html=True)
        # The reason in full, never the cell's own words again ("Closed: Christmas Day." under "Closed: Christmas Day").
        lines = [ln for ln in str(cell.get("reason") or "").split("\n")
                 if ln.strip() and ln.strip().rstrip(".") != cell["word"]]
        first = cell["rows"][0]
        if not lines and cell["mark"] == OPEN_MARK:
            lines = ["Nothing on the calendars or in the scheduling rules stands in the way."]
        for ln in lines:
            st.markdown(f"<p class='rb-bk-why'>{html.escape(_keep(ln))}</p>", unsafe_allow_html=True)
        if not asked["many"] and tone(cell["mark"], cell["word"]) != SHUT:
            st.markdown(f"<p class='rb-bk-why'><b>Staff:</b> "
                        f"{_staffing(staffing, d, first['block'], first['staff_free'])}</p>", unsafe_allow_html=True)
        for r in (r for r in cell["rows"] if r["mark"] in (OPEN_MARK, ASK_MARK)):
            use = _use_of(ctx, r, asked)
            if asked["many"]:
                st.markdown(f"<p class='rb-bk-why rb-bk-prog'><b>{html.escape(C.PROGRAMS[r['code']]['name'])}</b> · "
                            f"{html.escape(_keep(r['block']))} · "
                            f"{said_html(r['mark'], r['word'])}</p>",
                            unsafe_allow_html=True)
            _use_or_card(use)


def _use_of(ctx: ui.Context, r: dict, asked: dict) -> dict:
    """What a picked time's card says, from its row and the question asked (nothing here is saved anywhere)."""
    return {"id": asked["id"], "day": r["date"].isoformat(), "code": r["code"], "block": r["block"],
            "start": str(r["start"]), "size": asked["size"], "support": asked["support"], "btype": asked["btype"],
            "staff_free": int(r["staff_free"]), "spots": _known(r.get("portal_spots")),
            "request": r["mark"] == ASK_MARK, "place": place(r["code"], ctx.snap.resources)}


def _is_used(use: dict) -> bool:
    kept = st.session_state.get(USE)
    return bool(kept) and all(kept.get(k) == use[k] for k in ("id", "day", "code", "block"))


def _use(use: dict) -> None:
    """Use this time: the card, in place (nothing is saved)."""
    st.session_state[USE] = dict(use)
    st.session_state.pop(SHOW, None)


def _use_or_card(use: dict) -> None:
    if not _is_used(use):
        st.button("Use this time", key=f"bk_use_{ui.wkey(use['id'], use['day'], use['code'], use['block'])}",
                  icon=":material/event:", on_click=_use, args=(use,))
        return
    _time_card(use)


def place(code: str, resources: pd.DataFrame | None = None) -> str:
    """Where a program runs, in words: its room (by its name in the resources) and its location ("MPR2, The
    Ranch"), or the location alone ("Offsite")."""
    prog = C.PROGRAMS.get(code, {})
    room, where = str(prog.get("room") or ""), str(prog.get("location") or "")
    if room and resources is not None and not resources.empty and "resource_id" in resources.columns:
        named = resources.loc[resources["resource_id"] == room, "name"]
        room = str(named.iloc[0]) if not named.empty and str(named.iloc[0]).strip() else room
    return ", ".join(x for x in dict.fromkeys((room, where)) if x)


def _when(use: dict, year: bool = False) -> str:
    d = date.fromisoformat(use["day"])
    return f"{d:%a %b} {d.day}{f', {d.year}' if year else ''}, {use['block']}"


def _program_name(code: str) -> str:
    return words.program(code) or C.PROGRAMS[code]["name"]


def card_text(use: dict) -> str:
    """The picked time in words: "Archery · Day group · 12 people · Level II · some support · Thu Jan 7,
    9:00–10:15 AM · MPR2, The Ranch · 3 staff free then"."""
    bits = [_program_name(use["code"]), words.kind(use["btype"]), ui.plural(int(use["size"]), "person", "people"),
            words.support(use["support"]), _when(use), use.get("place") or "",
            f"{int(use['staff_free'])} staff free then"]
    if use.get("spots") is not None:
        bits.append(f"{ui.plural(int(use['spots']), 'spot')} left in Salesforce")
    if use.get("request"):
        bits.append("by request: ask the program manager first")
    return " · ".join(b for b in bits if b)


def copy_text(use: dict) -> str:
    """What Copy for Salesforce gives, a line a field: the program, the kind of booking, the group, its support
    level, the day (with its year), the time and the place. No staff names, and nothing about who is free. The day
    and the time are lines of their own, so a phone's narrow box never splits "9:00–10:15 AM"."""
    d = date.fromisoformat(use["day"])
    lines = [("Program", _program_name(use["code"])), ("Kind of booking", words.kind(use["btype"])),
             ("Group size", ui.plural(int(use["size"]), "person", "people")),
             ("Support level", words.support(use["support"])), ("Day", f"{d:%a %b} {d.day}, {d.year}"),
             ("Time", use["block"]), ("Where", use.get("place") or "")]
    return "\n".join(f"{k}: {v}" for k, v in lines if v)


def copied_words(use: dict) -> str:
    """The one line after Copy for Salesforce, saying what was copied: "Copied: Archery · Sat Dec 19 · 10:00 AM–12:00
    PM · 12 people · Level II"."""
    d = date.fromisoformat(use["day"])
    bits = [_program_name(use["code"]), f"{d:%a %b} {d.day}", use["block"],
            ui.plural(int(use["size"]), "person", "people"), f"Level {use['support']}"]
    return "Copied: " + " · ".join(str(b) for b in bits if b)


def _copy_script(text: str, n: int) -> str:
    """Puts Copy for Salesforce's text on the clipboard, once a click (`n`); where the browser won't, the Copied
    line says to copy it from the box under it instead."""
    return (f"<script>/* copy {n} */ (function () {{ var t = {json.dumps(text)};"
            " function said(ok) { var p = document.querySelector('.rb-bk-copied'); if (!p || ok) return;"
            " p.textContent = 'Not copied yet: copy it from the box below.'; }"
            " try { navigator.clipboard.writeText(t).then(function () { said(true); }, function () { said(false); });"
            " } catch (e) { said(false); } })();</script>")


def print_html(use: dict) -> str:
    """Print for the group: the program, the day, the time, the place and the group size, nothing else."""
    d = date.fromisoformat(use["day"])
    rows = [("Day", f"{d:%A, %B} {d.day}, {d.year}"), ("Time", use["block"]), ("Where", use.get("place") or ""),
            ("Group size", ui.plural(int(use["size"]), "person", "people"))]
    kv = "".join(f"<dt>{html.escape(k)}</dt><dd>{html.escape(_keep(v))}</dd>" for k, v in rows if v)
    return (f"<div class='rb-bk-print' role='region' aria-label='Print for the group'>"
            f"<p class='rb-bk-print-title'>{html.escape(_program_name(use['code']))}</p>"
            f"<dl class='rb-kv'>{kv}</dl></div>")


def _show(what: str) -> None:
    """Copy for Salesforce or Print for the group: shows that under the card (a second click hides it). Print also
    opens the browser's print, once."""
    st.session_state[SHOW] = None if st.session_state.get(SHOW) == what else what
    if st.session_state[SHOW] == "print":
        st.session_state[PRINT_NOW] = st.session_state.get(PRINT_NOW, 0) + 1
    if st.session_state[SHOW] == "copy":
        st.session_state[COPY_NOW] = st.session_state.get(COPY_NOW, 0) + 1


def _time_card(use: dict) -> None:
    """The picked time as a card, with Copy for Salesforce, Print for the group and Plan a group day. Nothing is
    saved in Roundup and nothing goes to Salesforce (owner question 5, Dec 23, 2026)."""
    with st.container(key="bk_card"):
        st.markdown(f"<div class='rb-bk-card'>{html.escape(_keep(card_text(use)))}</div>",
                    unsafe_allow_html=True)
        b = st.columns(3, gap="small")
        b[0].button("Copy for Salesforce", key="bk_copy", icon=":material/content_copy:", on_click=_show,
                    args=("copy",), width="stretch")
        b[1].button("Print for the group", key="bk_print", icon=":material/print:", on_click=_show,
                    args=("print",), width="stretch")
        b[2].button("Plan a group day", key="bk_plan", icon=":material/groups:", on_click=_plan_day,
                    args=(use,), width="stretch")
        show = st.session_state.get(SHOW)
        if show == "copy":
            # One line says what was copied, then the text itself (with its own copy button) and where it goes.
            st.markdown(f"<p class='rb-bk-copied'>{icons.icon('ok')}{html.escape(_keep(copied_words(use)))}</p>",
                        unsafe_allow_html=True)
            st.code(copy_text(use), language=None, wrap_lines=True)
            st.caption(SAVED_NOTHING)
            if (n := st.session_state.pop(COPY_NOW, None)) is not None:
                st.html(_copy_script(copy_text(use), n), unsafe_allow_javascript=True)
        elif show == "print":
            st.html(PRINT_CSS + print_html(use))
            st.caption("Only this box prints. If your browser's Print didn't open, use it yourself (Ctrl+P on a "
                       "computer).")
            if (n := st.session_state.pop(PRINT_NOW, None)) is not None:
                st.html(f"<script>/* print {n} */ setTimeout(function () {{ window.print(); }}, 400);</script>",
                        unsafe_allow_javascript=True)


def _plan_day(use: dict) -> None:
    """Plan a group day: Build a group schedule on that day, with that program first (at that part of the day) and
    the same group, in the click's own run."""
    ss = st.session_state
    presets = list(C.BOOKING_PRESETS)
    if ss.get("gb_preset") not in presets:
        ss["gb_preset"] = presets[0]
        _preset_changed()
    d = date.fromisoformat(use["day"])
    table = ss.get("gb_needs")
    if not isinstance(table, pd.DataFrame):
        table = _needs_table(C.BOOKING_PRESETS[ss["gb_preset"]])
    label = _program_label(use["code"])
    rest = [r for r in table.to_dict("records") if r.get("Program") != label]
    ss["gb_needs"] = pd.DataFrame([{"Program": label, "How many": 1, "When": C.DAY_PARTS[_part_of(use["start"])]},
                                   *rest], columns=["Program", "How many", "When"])
    ss["gb_dates"] = (d, d)
    if use["btype"] in C.GROUP_BOOKING_TYPES:
        ss["gb_type"] = use["btype"]
    ss["gb_size"], ss["gb_support"] = int(use["size"]), use["support"]
    if d.weekday() not in C.WEEKDAYS:
        ss["gb_weekdays"] = False
    ui.bump("gb_editor")
    ss["booking_tab"] = GROUP_TAB


def _open_list(ctx: ui.Context, cells: dict, asked: dict) -> None:
    """Lists on, or a phone: one row per open or by-request time (a card each, with Use this time), by day; the
    times that aren't open folded under them, each with why. Nothing scrolls sideways."""
    rows = [r for cell in cells.values() for r in cell["rows"]]
    order = (lambda r: (r["start"], C.PROGRAMS[r["code"]]["name"]))  # noqa: E731
    usable = sorted((r for r in rows if r["mark"] in (OPEN_MARK, ASK_MARK)), key=order)
    if not usable:
        st.info("No time block on these dates is open for this group. Each one's reason is below: try other dates, "
                "a smaller group or another program.")
    for r in usable:
        use = _use_of(ctx, r, asked)
        with st.container(border=True, key=f"bk_li_{ui.wkey(use['id'], use['day'], use['code'], use['block'])}"):
            name = f"{C.PROGRAMS[r['code']]['name']} · " if asked["many"] else ""
            line = f"{_day_words(r['date'])} · {r['block']} · {name}"
            st.markdown(f"<div class='rb-bk-li'>{html.escape(_keep(line))}{said_html(r['mark'], r['word'])}</div>",
                        unsafe_allow_html=True)
            if r["mark"] == ASK_MARK and r["reason"]:
                st.markdown(f"<p class='rb-bk-why'>{html.escape(_keep(r['reason']))}</p>",
                            unsafe_allow_html=True)
            _use_or_card(use)
    rest = sorted((r for r in rows if r["mark"] not in (OPEN_MARK, ASK_MARK) and not r.get("started")), key=order)
    if rest:
        with st.expander(f"Not open ({len(rest)})"):
            for r in rest:
                name = f"{C.PROGRAMS[r['code']]['name']} · " if asked["many"] else ""
                why = f": {r['reason']}" if r["reason"] and r["reason"].rstrip(".") != r["word"] else ""
                line = f"{_day_words(r['date'])} · {r['block']} · {name}{r['word']}{why}"
                st.markdown(f"<p class='rb-bk-why'>{html.escape(_keep(line))}</p>",
                            unsafe_allow_html=True)


# Find a time's fields on one row beside the menu at 1366 px (the Dec 23 research): each field as wide as what it
# holds now (field-sizing: the picked program, "III · one-to-one", the two dates), growing to share the row, never
# narrower than its words, so nothing is cut off; where they don't all fit (extra-large text, a long program) the
# row wraps onto a second. A browser without field-sizing gives each field its usual width and wraps sooner. Never
# wider than the screen (a phone, large text). The phone's folded search line is quiet words under its pop-over.
FORM_CSS = """<style>
:is(.st-key-avail_fields, .st-key-gb_fields, .st-key-gb_fields_top) [data-testid="stHorizontalBlock"] {
  flex-wrap:wrap; row-gap:.75rem; column-gap:.75rem; }
:is(.st-key-avail_fields, .st-key-gb_fields, .st-key-gb_fields_top) [data-testid="stColumn"] {
  flex:1 1 auto !important; width:auto !important; min-width:0 !important; max-width:100%; }
:is(.st-key-avail_fields, .st-key-gb_fields, .st-key-gb_fields_top) input { field-sizing:content; }
.st-key-avail_fields [data-testid="stColumn"]:nth-child(6) { flex:0 0 auto !important; }
p.rb-bk-search { color:var(--rb-muted); margin:.3rem 0 .6rem; line-height:1.4; }
</style>"""
GRID_CSS = """<style>
[class*="st-key-bkc_"] button { width:100%; min-height:2.75rem; height:auto; justify-content:flex-start;
  text-align:left; border:1px solid var(--rb-border); border-radius:6px; padding:.3rem .5rem;
  background:var(--rb-card); color:var(--rb-ink); }
[class*="st-key-bkc_"] button > div, [class*="st-key-bkc_"] button [data-testid="stMarkdownContainer"] {
  justify-content:flex-start; text-align:left; width:100%; }
[class*="st-key-bkc_"] button p { white-space:normal; text-align:left; font-size:.86rem; line-height:1.25;
  margin:0; }
[class*="st-key-bkc_open"] button { border-left:4px solid var(--st-ready-border); }
[class*="st-key-bkc_ask"] button { border-left:4px solid var(--rb-muted); }
[class*="st-key-bkc_shut"] button { background:var(--rb-surface); color:var(--rb-muted); }
[class*="st-key-bkc_"][class*="_on_"] button { outline:2px solid var(--rb-heading); outline-offset:1px;
  background:var(--rb-today); }
[class*="st-key-bkc_"] button:hover { border-color:var(--rb-heading); }
.rb-bk-head { font-weight:700; font-size:.82rem; color:var(--rb-muted); line-height:1.25; }
.rb-bk-sub { font-size:.78rem; color:var(--rb-muted); line-height:1.25; }
.rb-bk-day { font-weight:700; color:var(--rb-ink); line-height:1.25; }
.rb-bk-none { font-size:.86rem; }
.rb-bk-why-head { margin:0 0 .2rem; line-height:1.35; }
.rb-bk-why { margin:.1rem 0; line-height:1.35; }
.rb-bk-prog { margin-top:.45rem; }
.rb-bk-li { font-weight:600; line-height:1.35; }
.rb-bk-draft { margin:0 0 .35rem; }
.rb-bk-card { border-left:4px solid var(--rb-heading); padding:.35rem .7rem; margin:.3rem 0 .4rem;
  background:var(--rb-today); color:var(--rb-ink); line-height:1.4; }
.rb-bk-print { border:1px solid var(--rb-border); border-radius:6px; padding:.6rem .9rem; margin:.4rem 0;
  background:var(--rb-card); color:var(--rb-ink); }
.rb-bk-print-title { font-weight:700; font-size:1.15rem; margin:0 0 .3rem; }
.rb-bk-copied { font-weight:600; margin:.2rem 0 .3rem; line-height:1.4; }
.rb-bk-grid td.rb-bk-shut { color:var(--rb-muted); background:var(--rb-surface); }
.rb-bk-grid td.rb-bk-open { box-shadow:inset 4px 0 0 var(--st-ready-border); }
/* A grid of six blocks with large text, whose blocks don't fit its frame, is a card a day with each block under its
   time, as a week board is (ui's rb-bd container), never a grid cut off at the frame's edge. */
@container rb-bd (max-width: 52rem) {
  .rb-board-wrap.rb-bk-grid:has(thead th:nth-child(5)) { max-height:none; overflow:visible; border:none;
    border-radius:0; }
  .rb-board-wrap.rb-bk-grid:has(thead th:nth-child(5)) :is(.rb-board, tbody, tr, td, tbody th) { display:block;
    width:100%; }
  .rb-board-wrap.rb-bk-grid:has(thead th:nth-child(5)) thead { display:none; }
  .rb-board-wrap.rb-bk-grid:has(thead th:nth-child(5)) tbody tr { border:1px solid var(--rb-border);
    border-radius:8px; margin:0 0 .6rem; overflow:hidden; }
  .rb-board-wrap.rb-bk-grid:has(thead th:nth-child(5)) .rb-name { position:static; white-space:normal;
    box-shadow:none; }
  .rb-board-wrap.rb-bk-grid:has(thead th:nth-child(5)) td { border-bottom:none; padding:.3rem .6rem .45rem; }
  .rb-board-wrap.rb-bk-grid:has(thead th:nth-child(5)) td[data-label]::before { content:attr(data-label);
    display:block; font-size:.72rem; font-weight:700; color:var(--rb-muted); margin-bottom:.15rem; }
  .rb-board-wrap.rb-bk-grid:has(thead th:nth-child(5)) td:empty { display:none; } }
</style>"""
# Print for the group: only the group's box goes on paper (the page, the menus and every button stay off it).
PRINT_CSS = """<style>
@media print {
  body * { visibility:hidden !important; }
  .rb-bk-print, .rb-bk-print * { visibility:visible !important; }
  .rb-bk-print { position:fixed; left:0; top:0; width:100%; border:none !important; font-size:14pt; }
}
</style>"""


# ---------------------------------------------------------------------------
# Build a group schedule (roundup/booking.py)
# ---------------------------------------------------------------------------
_PART_LABELS = list(C.DAY_PARTS.values())
_PART_CODES = {v: k for k, v in C.DAY_PARTS.items()}
_CODE_RE = re.compile(r"\(([A-Z]+)\)$")


def _program_label(code: str) -> str:
    """A program in the group's needs table by its name ("Indoor Climbing"), never its code, as Find a time names it
    (_program_name, words.program)."""
    return _program_name(code)


def _code_of_label(label) -> str | None:
    """The program a needs-table row names: by its name (_program_label), or an older "Name (CODE)" label."""
    text = str(label or "").strip()
    named = {_program_label(c): c for c in C.PROGRAMS}
    if text in named:
        return named[text]
    m = _CODE_RE.search(text)
    return m.group(1) if m and m.group(1) in C.PROGRAMS else None


def _needs_table(preset: dict) -> pd.DataFrame:
    rows = [{"Program": _program_label(code), "How many": int(count), "When": C.DAY_PARTS.get(part, "Any time")}
            for code, count, part in preset["needs"] if code in C.PROGRAMS]
    return pd.DataFrame(rows, columns=["Program", "How many", "When"])


def _needs_from(table: pd.DataFrame) -> tuple[tuple[str, int, str], ...]:
    out = []
    for row in table.to_dict("records"):
        code = _code_of_label(row.get("Program"))
        count = row.get("How many")
        if code is None or count is None or pd.isna(count) or int(count) < 1:
            continue
        out.append((code, int(count), _PART_CODES.get(row.get("When"), "any")))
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
        status = "" if p["status"] == "Open" else f"  \n{icons.md(ASK_MARK)} **{BY_REQUEST}**"
        st.markdown(f"✎ **{p['block']}**  \n{p['program']}{status}")
        staff = (f"needs {ui.plural(int(p['staff_needed']), 'staff member', 'staff')} · "
                 f"{int(p['staff_free'])} qualified free")
        st.caption(staff + (f" · {p['note']}" if p["note"] else ""))


def _day_head(d) -> str:
    """A day's heading on the draft board: "Mon Dec 21", as every other page writes a day."""
    return f"<div class='rb-dayhead'><span>{d:%a} {d:%b}&nbsp;<b>{d.day}</b></span></div>"


def draft_lines(placed: pd.DataFrame) -> list[tuple[str, str]]:
    """The group's draft as (line, detail) a placed activity, in time order: "✎ Mon Dec 21 · 9:00–10:15 AM ·
    Archery" ("· By request" when it needs a manager's OK first), then "Needs 2 staff · 3 qualified free" and its
    note. Lists on, or a phone with lists: words that wrap, never a table that scrolls sideways or cuts them."""
    out = []
    for p in placed.sort_values("start").to_dict("records"):
        ask = f" · {BY_REQUEST}" if p["status"] == "Request only" else ""
        line = f"✎ {_day_words(p['date'])} · {p['block']} · {p['program']}{ask}"
        detail = (f"Needs {ui.plural(int(p['staff_needed']), 'staff member', 'staff')} · "
                  f"{int(p['staff_free'])} qualified free" + (f" · {p['note']}" if p["note"] else ""))
        out.append((line, detail))
    return out


def _draft_list(placed: pd.DataFrame) -> None:
    st.html(GRID_CSS)
    for line, detail in draft_lines(placed):
        st.markdown(f"<div class='rb-bk-draft'><div class='rb-bk-li'>{html.escape(_keep(line))}</div>"
                    f"<p class='rb-bk-why rb-muted'>{html.escape(_keep(detail))}</p></div>", unsafe_allow_html=True)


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
        # Each field as wide as its words, wrapping onto another row where they don't fit (FORM_CSS): a date range
        # or a picked support level ("II · some support") is drawn in a box that can't wrap.
        st.html(FORM_CSS)
        top = st.container(key="gb_fields_top").columns([2, 2, 1.4])
        group = top[0].text_input("Group", key="gb_name", placeholder="Group or school name",
                                  help="Only shown on this draft. Use the group's name, never a participant's.")
        dates = top[1].date_input("Dates", key="gb_dates", min_value=lo, max_value=hi, format="MM/DD/YYYY",
                                  help=ui.covered_help(ctx))
        btype = top[2].selectbox("Kind of booking", C.GROUP_BOOKING_TYPES, format_func=words.kind, key="gb_type")
        row = st.container(key="gb_fields").columns(4, vertical_alignment="bottom")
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
    m[1].metric(BY_REQUEST, int((placed["status"] == "Request only").sum()) if not placed.empty else 0)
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
        _draft_list(placed)
    else:
        _board(placed, days)
    st.caption(f"✎ = draft, not booked. {icons.md(ASK_MARK)} By request = needs a manager's OK first. To book it, "
               "enter each activity in Salesforce or on the program's Outlook calendar as usual. The downloads below "
               "are a copy for sharing; they don't sync.")
    with st.expander("Download this draft", icon=":material/download:"):
        ui.downloads(drafts, ctx, f"group-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}", key="gb")
