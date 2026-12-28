"""NAC scheduling rules as small, pure functions.

Every check takes DataFrames in the unified model (roundup/schema.py) and
returns Violation records with the evidence (event ids) attached. Nothing
here touches Streamlit, files or the network, so the same rules drive the
pages and the tests. Rule values (blocks, buffers) live in config.py; the
numbers each rule checks against come from the rules catalog through
`catalog.setting`, so a rule changed on Conflicts > Rules takes effect here.
"""
from __future__ import annotations

import contextvars
import math
import re
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Callable, Iterable

import pandas as pd

from . import catalog
from . import config as C
from . import skisync

# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    rule_id: str
    rule: str
    date: date
    event_ids: tuple[str, ...]
    subject: str
    message: str
    recommendation: str = ""
    # True when the booking isn't wrong but needs a request/approval first.
    request_only: bool = False
    # "conflict" = a rule is broken; "check" = worth a look (times not confirmed,
    # tight turnaround, custom group times). Checks are hidden unless asked for.
    # "approved" = an allowed exception (the catalog's list, or approved on Conflicts): still shown,
    # never counted as a conflict.
    severity: str = "conflict"
    approved_by: str = ""   # the role that approved it, for "approved"

    @property
    def key(self) -> str:
        return f"{self.rule_id}|{self.date}|{'+'.join(sorted(self.event_ids))}|{self.subject}"


# Every check's name comes from the rules catalog (roundup/rules_catalog.toml), with its source document
# and the role that may approve an exception. export_stale is enforced on Prepare files, not here.
RULE_NAMES = {r.id: r.name for r in catalog.rules().values() if r.id != "export_stale"}
# Most urgent first: two things in one place at once, then capacity and timing, then hours.
RULE_URGENCY = ("staff_double_booked", "vehicle_double_booked", "room_double_booked", "room_closed",
                "horse_double_booked",
                "on_time_off", "horse_unavailable", "double_booked_program", "block_capacity", "program_vs_session",
                "bike_sharing", "time_blocks", "weekdays_only", "oc_groups_by_request", "weekly_hours",
                "arena_horse_limit", "equipment_pool", "specialist_hours", "days_off", "horse_work_limit",
                "staffable_capacity", "volunteer_unfilled", "lodge_turnover", "outside_availability",
                "two_departments")
RESOURCE_RULES = ("vehicle_double_booked", "room_double_booked", "room_closed", "horse_double_booked", "bike_sharing",
                  "horse_unavailable", "horse_work_limit", "arena_horse_limit", "equipment_pool", "lodge_turnover")
STAFF_RULES = ("staff_double_booked", "weekly_hours", "days_off", "specialist_hours", "on_time_off",
               "outside_availability", "two_departments", "staffable_capacity")
# Rules that judge a whole week. Their hits are dated on the Monday of that week.
WEEKLY_RULES = ("weekly_hours", "days_off", "specialist_hours")
# A review on Conflicts (store table `reviews`): "in_hand" (someone is on it) or "not_a_problem".
REVIEW_COLUMNS = ["review_state", "review_note", "reviewed_by", "reviewed_at"]
VIOLATION_COLUMNS = ["key", "rule_id", "rule", "date", "event_ids", "subject", "message",
                     "recommendation", "request_only", "severity", "approved_by", *REVIEW_COLUMNS]
# "cleared": someone said it's not a problem. Still listed on Conflicts, counted nowhere.
SEVERITY_LABELS = {"conflict": "Conflict", "check": "Check", "approved": "Approved", "cleared": "Not a problem"}
QUIET = ("approved", "cleared")  # severities that never count as something to fix

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def fmt_time(t) -> str:
    """9:05 AM style without platform-specific strftime flags."""
    hour = t.hour % 12 or 12
    return f"{hour}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def fmt_range(start, end) -> str:
    return f"{fmt_time(start)}–{fmt_time(end)}"


def _day(ts) -> str:
    return f"{ts:%a %b} {ts.day}"


def describe(ev) -> str:
    if ev.get("all_day", False):
        last = ev["end"] - pd.Timedelta(days=1)  # all-day ends are exclusive
        when = _day(ev["start"]) if last.date() <= ev["start"].date() else f"{_day(ev['start'])} – {_day(last)}"
    else:
        when = f"{_day(ev['start'])}, {fmt_range(ev['start'], ev['end'])}"
    return f"“{ev['title']}” ({when})"


def codes_of(ev) -> list[str]:
    return [c for c in str(ev["program_code"]).split("/") if c in C.PROGRAMS]


def active(events: pd.DataFrame) -> pd.DataFrame:
    """Everything that still holds time: all statuses except cancelled."""
    return events[events["status"] != "cancelled"]


def timed(events: pd.DataFrame) -> pd.DataFrame:
    return events[~events["all_day"].astype(bool)]


def program_rows(events: pd.DataFrame) -> pd.DataFrame:
    """Active, timed program events, one row per program code (an 'AR/IC' group gives two rows)."""
    df = timed(active(events))
    df = df[df["event_type"].isin(C.PROGRAM_EVENT_TYPES)].copy()
    if df.empty:
        return df.assign(code=pd.Series(dtype=str))
    # codes_of for each row, reading only its program code (a row-by-row apply is many times slower)
    df["code"] = pd.Series([codes_of({"program_code": c}) for c in df["program_code"]], index=df.index, dtype=object)
    df = df.explode("code")
    return df[df["code"].notna()]


def overlaps(a_start, a_end, b_start, b_end) -> bool:
    """Half-open overlap: touching end-to-start is not an overlap."""
    return a_start < b_end and b_start < a_end


def padded_window(ev) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Event time plus its staff buffer before and after."""
    return (ev["start"] - pd.Timedelta(minutes=int(ev["buffer_before_min"])),
            ev["end"] + pd.Timedelta(minutes=int(ev["buffer_after_min"])))


def staff_overlap(a, b) -> bool:
    """A person's buffer time can't overlap another of their events.

    Buffers may touch each other: back-to-back programs in consecutive blocks
    (15 minutes apart) with 15-minute buffers are fine.
    """
    a_pad, b_pad = padded_window(a), padded_window(b)
    return overlaps(*a_pad, b["start"], b["end"]) or overlaps(a["start"], a["end"], *b_pad)


def raw_overlap(a, b) -> bool:
    return overlaps(a["start"], a["end"], b["start"], b["end"])


def same_booking(a, b) -> bool:
    """The same booking seen in two systems (e.g. a Portal offering and its calendar entry)."""
    if "candidate" in (a["source"], b["source"]):
        return False
    return (a["source"] != b["source"] and bool(set(codes_of(a)) & set(codes_of(b)))
            and abs((a["start"] - b["start"]).total_seconds()) <= 30 * 60)


_STOPWORDS = {"the", "and", "for", "with", "from", "meeting", "group", "groups", "session", "time",
              "day", "due", "switched", "changed", "snow", "weather", "all", "half", "new", "weekly", "wkly",
              # too generic to tell two groups apart
              "school", "schools", "district", "elementary", "middle", "high", "academy", "center", "program",
              "salt", "lake", "slc", "city", "county", "sample", "demo", "winter", "summer", "fall", "spring"}


_RESOURCE_TOKEN = re.compile(r"^(?:b|v|tr|c)?\d+$")  # B05, 202: names of the resource itself


def _words(text) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower())
            if len(w) > 2 and w not in _STOPWORDS and w.upper() not in C.PROGRAMS and not _RESOURCE_TOKEN.match(w)}


def same_activity(a, b) -> bool:
    """Two calendar entries for one activity: the same group, or near-identical subjects.

    Staff rotating with one school group through several programs, or a prep
    block entered twice, aren't double-bookings. Lodge stays and the candidate in
    Find availability are never merged this way (their titles are generic).
    """
    if {a["event_type"], b["event_type"]} & {"lodge stay"} or "candidate" in (a["source"], b["source"]):
        return False
    if a["event_type"] == b["event_type"] == "individual lesson":
        # Lesson titles are masked ("Ski lesson · J.H."), so they all look alike: two lessons are
        # one activity only when they are the same entry twice.
        return a["title"] == b["title"] and a["start"] == b["start"]
    ga, gb = _norm(a.get("group_name")), _norm(b.get("group_name"))
    if ga and ga == gb:
        return True
    wa, wb = _words(a["title"]), _words(b["title"])
    if not (wa and wb):
        return False
    shared = len(wa & wb)
    inside = (a["start"] <= b["start"] and b["end"] <= a["end"]) or (b["start"] <= a["start"] and a["end"] <= b["end"])
    # "Set up for Movie" inside "Holiday Movie Night" is part of the same thing.
    return shared / min(len(wa), len(wb)) >= 0.6 or (inside and shared >= 1)


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def same_trip(a, b) -> bool:
    """A vehicle booking and the program it carries people to (both list the vehicle)."""
    if (a["event_type"] == "vehicle") == (b["event_type"] == "vehicle"):
        return False
    trip, other = (a, b) if a["event_type"] == "vehicle" else (b, a)
    if not (trip["start"] <= other["start"] and other["end"] <= trip["end"]):
        return False
    words = set(re.findall(r"[A-Za-z0-9]+", trip["title"].lower()))
    mentioned = {c.lower() for c in codes_of(other)} | {
        w for w in re.findall(r"[A-Za-z0-9]+", str(other.get("group_name", "")).lower()) if len(w) > 3}
    return bool(words & mentioned)


def _pairs(rows: list[dict], overlap_fn: Callable, padded: bool = False):
    """Yield (a, b) pairs that overlap according to overlap_fn (sweep on start time)."""
    def window(r):
        return padded_window(r) if padded else (r["start"], r["end"])

    ordered = sorted(rows, key=lambda r: window(r)[0])
    for i, a in enumerate(ordered):
        a_end = window(a)[1]
        for b in ordered[i + 1:]:
            if window(b)[0] >= a_end:
                break
            if a["event_id"] != b["event_id"] and overlap_fn(a, b):
                yield a, b


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


# A day -> the day whose time of year judges it (season_for, in_ski_season); None: the day itself. Sample mode sets
# it while the sample follows today (sampleshift.seasons): every week of the moving sample is one of its December
# weeks, so it is judged as that December whatever the real date. A context variable, as the catalog's rule changes
# are: one run's setting never reaches another run going at the same time.
SEASON_DAY: contextvars.ContextVar[Callable[[date], date] | None] = contextvars.ContextVar("roundup_season_day",
                                                                                          default=None)


@contextmanager
def judging_seasons_by(fn: Callable[[date], date] | None):
    """Season rules judge `fn(day)` for the code inside (None: each day itself). Nested blocks restore the outer
    one on the way out."""
    token = SEASON_DAY.set(fn)
    try:
        yield
    finally:
        SEASON_DAY.reset(token)


def judge_seasons_by(fn: Callable[[date], date] | None) -> None:
    """The same for the rest of this run (ui.context() calls it once per Streamlit script run, beside
    catalog.activate; each script thread has its own context)."""
    SEASON_DAY.set(fn)


def seasons_key() -> str:
    """Which days the season rules judge, as stable text ("": each day itself): part of every kept rule result's
    key (roundup/rulecache.py), so hits worked out one way are never reused for the other."""
    fn = SEASON_DAY.get()
    return "" if fn is None else f"{fn.__module__}.{fn.__qualname__}"


def season_day(d: date) -> date:
    """The day whose time of year judges `d`: `d` itself, or SEASON_DAY's day for it."""
    fn = SEASON_DAY.get()
    return d if fn is None else fn(d)


def season_for(d: date) -> str:
    d = season_day(d)
    md = (d.month, d.day)
    for name, start, end in C.SEASONS:
        if start <= end:
            if start <= md <= end:
                return name
        elif md >= start or md <= end:
            return name
    return "Summer"


def in_ski_season(d: date) -> bool:
    return C.SKI_SEASON[0] <= season_day(d) <= C.SKI_SEASON[1]


def max_programs_per_block(d: date) -> int:
    season = season_for(d)
    caps = catalog.setting("block_capacity", "max_per_block", C.MAX_PROGRAMS_PER_BLOCK) or {}
    return int(caps.get(season, C.MAX_PROGRAMS_PER_BLOCK[season]))


def min_days_off() -> int:
    """Days off everyone but volunteers gets each week (days_off; 2 unless changed on Conflicts > Rules)."""
    return int(catalog.setting("days_off", "min_per_week", C.MIN_DAYS_OFF_PER_WEEK))


def specialist_range() -> tuple[int, int]:
    """Hours a week a program specialist works (specialist_hours)."""
    lo, hi = catalog.setting("specialist_hours", "range", C.SPECIALIST_HOURS_RANGE)
    return int(lo), int(hi)


def hourly_max() -> int:
    """The most hours a week for hourly staff (weekly_hours)."""
    return int(catalog.setting("weekly_hours", "hourly_max", C.HOURLY_MAX_WEEKLY_HOURS))


def rule_name(rule_id: str) -> str:
    """The rule's name with its numbers as they are now ("Fewer than 2 days off")."""
    if rule_id == "days_off":
        n = min_days_off()
        return f"Fewer than {n} day{'' if n == 1 else 's'} off"
    if rule_id == "specialist_hours":
        lo, hi = specialist_range()
        return f"Program specialist outside {lo}–{hi} hours"
    return RULE_NAMES.get(rule_id) or (catalog.rule(rule_id).name if catalog.rule(rule_id) else rule_id)


def blocks_overlapping(start, end, blocks: list[dict]) -> list[dict]:
    day = start.date()
    return [b for b in blocks
            if overlaps(start, end, datetime.combine(day, b["start"]), datetime.combine(day, b["end"]))]


def block_label_for(ev) -> str:
    """The time-block label an event sits in, or its plain time range."""
    if ev["all_day"]:
        return "All day"
    codes = codes_of(ev)
    blocks = C.BLOCK_SETS[C.PROGRAMS[codes[0]]["blocks"]] if codes else C.REC_BLOCKS
    for b in blocks:
        if ev["start"].time() == b["start"] and ev["end"].time() == b["end"]:
            return b["label"]
    return fmt_range(ev["start"], ev["end"])


# ---------------------------------------------------------------------------
# Booking priority
# ---------------------------------------------------------------------------
_STATUS_RANK = {"confirmed": 0, "hold": 1, "request": 2, "draft": 3, "estimate": 4, "cancelled": 5}


def booking_priority(ev) -> int | None:
    """1 sessions, 2 camps/community/overnight/adventure groups, 3 day groups, 4 individual lessons."""
    p = C.PRIORITY_BY_TYPE.get(ev["event_type"])
    if ev["event_type"] == "day group" and ev["department"] in C.PRIORITY_2_DAY_GROUP_DEPARTMENTS:
        p = 2
    return p


def _keep_order(ev) -> tuple:
    p = booking_priority(ev)
    updated = ev.get("updated_at") if hasattr(ev, "get") else None
    updated = updated if isinstance(updated, pd.Timestamp) and not pd.isna(updated) else pd.Timestamp.max
    return (p if p is not None else 9, _STATUS_RANK.get(ev["status"], 9), updated)


# A booking's own status after "it is" ("it is on hold; the other is confirmed").
_STATUS_SAID = {"confirmed": "confirmed", "hold": "on hold", "request": "requested", "draft": "a draft",
                "estimate": "an estimate", "cancelled": "cancelled"}


def recommend_resolution(a, b) -> str:
    """Which of two clashing bookings keeps the slot, and why."""
    keep, move = (a, b) if _keep_order(a) <= _keep_order(b) else (b, a)
    pk, pm = booking_priority(keep), booking_priority(move)
    if pk is not None and pm is not None and pk != pm:
        why = f"{C.PRIORITY_LABELS[pk].lower()} come before {C.PRIORITY_LABELS[pm].lower()}"
    elif pk is not None and pm is None:
        why = "participant programs come before meetings, shifts and internal bookings"
    elif keep["status"] != move["status"]:
        why = f"it is {_STATUS_SAID.get(keep['status'], keep['status'])}; the other is " \
              f"{_STATUS_SAID.get(move['status'], move['status'])}"
    else:
        why = "same priority: decide in the scheduling meeting"
    return f"Keep “{keep['title']}” ({why}); move or decline “{move['title']}”."


# ---------------------------------------------------------------------------
# Program rules
# ---------------------------------------------------------------------------


def check_no_double_booked_programs(events: pd.DataFrame) -> list[Violation]:
    """Never double-book CC, PS, WS, OC, AR, SH or PB."""
    df = program_rows(events)
    codes = [c for c, p in C.PROGRAMS.items() if p["no_double_book"]]
    out = []
    for code, grp in df[df["code"].isin(codes)].groupby("code"):
        for a, b in _pairs(grp.to_dict("records"), lambda x, y: raw_overlap(x, y) and not same_booking(x, y)):
            out.append(Violation(
                "double_booked_program", RULE_NAMES["double_booked_program"], a["start"].date(),
                (a["event_id"], b["event_id"]), code,
                f"{C.PROGRAMS[code]['name']} ({code}) can't run twice at once: {describe(a)} and {describe(b)}.",
                recommend_resolution(a, b),
            ))
    return out


def check_bike_sharing(events: pd.DataFrame) -> list[Violation]:
    """CY and MTB share bikes: not at the same time unless manager-approved."""
    df = program_rows(events)
    df = df[df["code"].isin(set(catalog.setting("bike_sharing", "codes", C.BIKE_SHARING_CODES)))]
    out = []
    for a, b in _pairs(df.to_dict("records"), raw_overlap):
        if a["code"] == b["code"] or a["manager_approved"] or b["manager_approved"]:
            continue
        out.append(Violation(
            "bike_sharing", RULE_NAMES["bike_sharing"], a["start"].date(), (a["event_id"], b["event_id"]),
            "Adaptive bike fleet",
            f"Cycling and Mountain Biking overlap without manager approval: {describe(a)} and {describe(b)}.",
            recommend_resolution(a, b) + " Or mark one as manager-approved.",
        ))
    return out


def check_program_vs_session(events: pd.DataFrame) -> list[Violation]:
    """Don't book a program in the same block as a session of that same program."""
    df = program_rows(events)
    out = []
    for code, grp in df.groupby("code"):
        # Campus programs share a block's space; on the mountain, ski teams and lessons run side by side.
        if code not in C.BLOCK_CAP_CODES or not (grp["event_type"] == "session").any():
            continue
        for a, b in _pairs(grp.to_dict("records"), lambda x, y: raw_overlap(x, y) and not same_booking(x, y)):
            if (a["event_type"] == "session") == (b["event_type"] == "session"):
                continue
            session, other = (a, b) if a["event_type"] == "session" else (b, a)
            out.append(Violation(
                "program_vs_session", RULE_NAMES["program_vs_session"], a["start"].date(),
                (session["event_id"], other["event_id"]), code,
                f"{describe(other)} is in the same block as the {C.PROGRAMS[code]['name']} session {describe(session)}.",
                f"Sessions come first: move “{other['title']}” to another block.",
            ))
    return out


def check_block_capacity(events: pd.DataFrame) -> list[Violation]:
    """Max programs per time block: 6 in Summer/Fall, 2 in Winter/Spring."""
    df = program_rows(events)
    df = df[df["code"].isin(C.BLOCK_CAP_CODES)].drop_duplicates("event_id")
    buckets: dict[tuple[date, str], list[dict]] = {}
    for ev in df.to_dict("records"):
        for b in blocks_overlapping(ev["start"], ev["end"], C.REC_BLOCKS):
            if b["kind"] != "lunch":
                buckets.setdefault((ev["start"].date(), b["label"]), []).append(ev)
    out = []
    for (d, label), evs in sorted(buckets.items()):
        unique: list[dict] = []
        # The same booking from two sources counts once. Calendar entries go first: one entry per group,
        # so a copy in another system folds into its own group's entry, never into a different group's
        # copy that happened to come first (the count must not depend on row order).
        for ev in sorted(evs, key=lambda e: (e["source"] != "outlook", e["source"], e["start"], e["event_id"])):
            if not any(same_booking(ev, u) for u in unique):
                unique.append(ev)
        cap = max_programs_per_block(d)
        if len(unique) <= cap:
            continue
        ranked = sorted(unique, key=_keep_order)
        out.append(Violation(
            "block_capacity", RULE_NAMES["block_capacity"], d, tuple(e["event_id"] for e in ranked), label,
            f"{len(unique)} programs in the {label} block on {d:%a %b} {d.day}; the {season_for(d)} limit is {cap}.",
            ("Move the lowest-priority booking: " if len(ranked) - cap == 1 else "Move the lowest-priority bookings: ")
            + ", ".join(f"“{e['title']}”" for e in ranked[cap:]) + ".",
        ))
    return out


def overnight_groups_by_day(events: pd.DataFrame) -> dict[date, set[str]]:
    """Names of overnight groups and camps on site each day (from their stay, camp days or GF shifts)."""
    df = active(events)
    multi_day_camp = (df["event_type"] == "camp") & df["all_day"]
    df = df[(df["event_type"].isin(["overnight group", "GF shift"]) | multi_day_camp) & (df["group_name"] != "")]
    out: dict[date, set[str]] = {}
    for ev in df.to_dict("records"):
        d, last = ev["start"].date(), (ev["end"] - pd.Timedelta(seconds=1)).date()
        while d <= last:
            out.setdefault(d, set()).add(_norm(ev["group_name"]))
            d += timedelta(days=1)
    return out


def is_overnight_program(ev, groups_by_day: dict[date, set[str]]) -> bool:
    """An overnight group's own booking, or a program for a group staying that night."""
    if ev["event_type"] in ("overnight group", "camp"):
        return True
    names = groups_by_day.get(ev["start"].date(), set())
    mine = _norm(ev["group_name"]) or _norm(ev["title"])
    return any(n and mine and (n in mine or (len(mine) >= 6 and mine in n)) for n in names)


def check_time_blocks(events: pd.DataFrame) -> list[Violation]:
    """Programs use their block set; no lunch programming; evening blocks are for overnight groups."""
    out = []
    overnight = overnight_groups_by_day(events)
    df = program_rows(events).drop_duplicates("event_id")
    for ev in df.to_dict("records"):
        prog = C.PROGRAMS[ev["code"]]
        blocks = C.BLOCK_SETS[prog["blocks"]]
        d = ev["start"].date()

        # Calendar times that weren't matched to a block (or a "Lesson Time" note) may
        # include staff setup or a group's own lunch, so they raise a check, not a conflict.
        known = (ev["buffer_before_min"] > 0 or ev["buffer_after_min"] > 0
                 or (any(ev["start"].time() == b["start"] for b in blocks)
                     and any(ev["end"].time() == b["end"] for b in blocks)))
        sev = "conflict" if known else "check"
        caveat = "" if known else " The calendar time may include setup or the group's own lunch."

        def add(msg: str, rec: str, request_only: bool = False, severity: str = sev):
            out.append(Violation("time_blocks", RULE_NAMES["time_blocks"], d, (ev["event_id"],),
                                 ev["code"], msg, rec, request_only, severity))

        if ev["location"] in C.OFFSITE_LOCATIONS:
            continue  # time blocks are for programs on NAC campuses
        if ev["source"] in C.TIME_BLOCK_EXEMPT_SOURCES:
            continue  # contracted schedules (school district) set their own times
        if prog["blocks"] == "rec":
            spanned = blocks_overlapping(ev["start"], ev["end"], blocks)
            kinds = {b["kind"] for b in spanned}
            if "lunch" in kinds:
                add(f"{describe(ev)} overlaps the 12:00–12:30 PM lunch block (no programming).{caveat}",
                    "Move it to 12:45 or to a morning block.")
            elif kinds & {"overnight_only", "overnight_by_request"} and not is_overnight_program(ev, overnight):
                add(f"{describe(ev)} is in an evening block, which is for overnight groups only.{caveat}",
                    "Move it to a daytime block.")
            elif "overnight_by_request" in kinds and ev["status"] == "confirmed" and not ev["manager_approved"]:
                add(f"{describe(ev)} uses the 8:15–9:30 PM block, which overnight groups get by request only.",
                    "Log it as a request and get manager approval.", request_only=True)
            elif not (spanned and ev["start"].time() == spanned[0]["start"] and ev["end"].time() == spanned[-1]["end"]):
                add(f"{describe(ev)} doesn't line up with the Recreation time blocks.",
                    "Check the times; use the standard block start and end.", severity="check")
        else:
            if not any(ev["start"].time() == b["start"] and ev["end"].time() == b["end"] for b in blocks):
                allowed = " or ".join(b["label"] for b in blocks)
                add(f"{describe(ev)} isn't at the usual {prog['name']} times: {allowed}.",
                    "Check the times, or confirm the custom time is intended.", severity="check")
            if prog.get("ski_season_only") and not in_ski_season(d):
                add(f"{describe(ev)} is outside ski season ({C.SKI_SEASON[0]:%b %d, %Y} – {C.SKI_SEASON[1]:%b %d, %Y}).",
                    "Cancel it or move it into the season.", severity="conflict")
    return out


def check_weekdays_only(events: pd.DataFrame) -> list[Violation]:
    """PS and WS run Monday–Friday only (EAL Tuesday–Thursday)."""
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    hard_codes = set(catalog.setting("weekdays_only", "codes", C.WEEKDAYS_ONLY_CODES))
    out = []
    for ev in program_rows(events).to_dict("records"):
        prog = C.PROGRAMS[ev["code"]]
        wd = ev["start"].weekday()
        if wd not in prog["days"]:
            allowed = f"{names[min(prog['days'])]}–{names[max(prog['days'])]}"
            hard = ev["code"] in hard_codes
            out.append(Violation(
                "weekdays_only", RULE_NAMES["weekdays_only"], ev["start"].date(), (ev["event_id"],), ev["code"],
                f"{describe(ev)} is on a {names[wd]}; {prog['name']} runs {allowed}"
                + (" only." if hard else " in the standard schedule."),
                f"Move it to a {allowed} date." if hard else "Confirm the special arrangement.",
                severity="conflict" if hard else "check"))
    return out


def check_oc_groups_by_request(events: pd.DataFrame) -> list[Violation]:
    """Outdoor Climbing for groups is by request only."""
    out = []
    for ev in program_rows(events).to_dict("records"):
        if not C.PROGRAMS[ev["code"]].get("groups_by_request") or ev["event_type"] not in C.GROUP_EVENT_TYPES:
            continue
        if ev["status"] == "confirmed" and not ev["manager_approved"]:
            out.append(Violation(
                "oc_groups_by_request", RULE_NAMES["oc_groups_by_request"], ev["start"].date(), (ev["event_id"],),
                ev["code"], f"{describe(ev)} is a confirmed group Outdoor Climbing booking with no recorded approval.",
                "Treat it as a request: get manager approval, then mark it approved.", request_only=True))
    return out


# ---------------------------------------------------------------------------
# Staff rules
# ---------------------------------------------------------------------------


def _staff_names(staff: pd.DataFrame | None) -> dict[str, str]:
    if staff is None or staff.empty:
        return {}
    return dict(zip(staff["staff_id"], staff["name"]))


def explode_staff(events: pd.DataFrame) -> pd.DataFrame:
    df = active(events)
    df = df[df["staff"].apply(len) > 0].explode("staff").rename(columns={"staff": "staff_id"})
    return df


def is_gathering(ev) -> bool:
    """An optional gathering (an intern lunch, an all-staff breakfast): a meeting typed by a calendar in
    config.GATHERING_CALENDARS, with more NAC people invited than config.COACH_SHIFT_MAX_PEOPLE.

    Merged copies list the deciding calendar first, so a meeting that only also sits on COACH
    keeps its own reading."""
    if ev.get("event_type") != "meeting":
        return False
    first = str(ev.get("calendar") or "").split(" + ")[0].strip()
    labels = {C.OUTLOOK_CALENDARS.get(k) for k in C.GATHERING_CALENDARS}
    staff = ev.get("staff")
    return first in labels and isinstance(staff, list) and len(staff) > C.COACH_SHIFT_MAX_PEOPLE


def _work(events: pd.DataFrame) -> pd.DataFrame:
    """Timed, active events that count as someone working."""
    df = explode_staff(events)
    return df[~df["all_day"].astype(bool) & (df["event_type"] != "time off")]


def _groups(df: pd.DataFrame, column: str) -> list[tuple]:
    """What df.groupby(column) gives, as records: keys sorted, each group's rows in order, no empty key. One
    to_dict for them all instead of one per group (the slow part of the staff checks)."""
    codes, keys = pd.factorize(df[column], sort=True)
    groups: list[list[dict]] = [[] for _ in range(len(keys))]
    for code, rec in zip(codes.tolist(), df.to_dict("records")):
        if code >= 0:
            groups[code].append(rec)
    return list(zip(keys, groups))


def check_staff_double_booking(events: pd.DataFrame, staff: pd.DataFrame | None = None) -> list[Violation]:
    """Never double-book a person (buffers count), or schedule them during their time off.

    A shift is the window someone is working, so programs inside their own
    shift are fine; two shifts, or two programs, at once are not. An optional
    gathering (is_gathering) at the same time as their program is only a check.
    """
    names = _staff_names(staff)
    out = []
    work = _work(events)
    meetings = active(events)
    meetings = meetings[meetings["event_type"] == "meeting"]  # only a meeting can be a gathering
    gatherings = {e["event_id"] for e in meetings.to_dict("records") if is_gathering(e)}
    for sid, recs in _groups(work, "staff_id"):
        for a, b in _pairs(recs, staff_overlap, padded=True):
            if (a["event_type"] in C.SHIFT_EVENT_TYPES) != (b["event_type"] in C.SHIFT_EVENT_TYPES):
                continue
            if same_booking(a, b) or same_activity(a, b):
                continue
            who = names.get(sid, sid)
            optional = next((x for x in (a, b) if x["event_id"] in gatherings), None)
            if optional is not None and raw_overlap(a, b):
                other = b if optional is a else a
                out.append(Violation(
                    "staff_double_booked", RULE_NAMES["staff_double_booked"], a["start"].date(),
                    (a["event_id"], b["event_id"]), who,
                    f"{who} is on {describe(other)} and invited to {describe(optional)} at the same time.",
                    "They'll likely skip the gathering; no action unless they're needed.", severity="check"))
            elif raw_overlap(a, b):
                out.append(Violation(
                    "staff_double_booked", RULE_NAMES["staff_double_booked"], a["start"].date(),
                    (a["event_id"], b["event_id"]), who, f"{who} is on {describe(a)} and {describe(b)} at the same time.",
                    recommend_resolution(a, b) + " Or assign another staff member."))
            else:
                out.append(Violation(
                    "staff_double_booked", RULE_NAMES["staff_double_booked"], a["start"].date(),
                    (a["event_id"], b["event_id"]), who,
                    f"Tight turnaround for {who}: {describe(a)} and {describe(b)} overlap only in setup/takedown time.",
                    "Confirm the hand-off works, or give one to another staff member.", severity="check"))
    off = explode_staff(events)
    off = off[off["event_type"] == "time off"]
    for t in off.to_dict("records"):
        mine = work[(work["staff_id"] == t["staff_id"]) & (work["start"] < t["end"]) & (work["end"] > t["start"])]
        for ev in mine.to_dict("records"):
            who = names.get(t["staff_id"], t["staff_id"])
            meeting = ev["event_type"] in ("meeting", "training")
            out.append(Violation(
                "staff_double_booked", RULE_NAMES["staff_double_booked"], ev["start"].date(),
                (t["event_id"], ev["event_id"]), who,
                f"{who} is scheduled for {describe(ev)} during time off {describe(t)}.",
                "They'll likely miss it; no action unless they're needed."
                if meeting else "Assign someone else or confirm the time off changed.",
                severity="check" if meeting else "conflict"))
    return out


def _merged_hours(intervals) -> float:
    total, cur_s, cur_e = 0.0, None, None
    for s, e in sorted(intervals):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += (cur_e - cur_s).total_seconds()
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += (cur_e - cur_s).total_seconds()
    return total / 3600


def staff_daily_hours(events: pd.DataFrame) -> pd.DataFrame:
    """Hours per person per day from shared calendars: merged event time plus buffers."""
    df = _work(events)
    if df.empty:
        return pd.DataFrame(columns=["staff_id", "date", "hours"])
    # padded_window for every row at once (whole minutes, as int() takes them)
    df = df.assign(pad_start=df["start"] - pd.to_timedelta(df["buffer_before_min"].astype(int), unit="m"),
                   pad_end=df["end"] + pd.to_timedelta(df["buffer_after_min"].astype(int), unit="m"),
                   date=df["start"].dt.date)
    rows = [{"staff_id": sid, "date": d, "hours": _merged_hours(zip(g["pad_start"], g["pad_end"]))}
            for (sid, d), g in df.groupby(["staff_id", "date"])]
    return pd.DataFrame(rows)


def staffed_weeks(events: pd.DataFrame) -> list[date]:
    df = _work(events)
    return sorted({week_start(d) for d in df["start"].dt.date})


def complete_weeks(first: date, last: date) -> list[date]:
    """Monday-start weeks that lie entirely inside [first, last]."""
    wk = week_start(first)
    if wk < first:
        wk += timedelta(days=7)
    out = []
    while wk + timedelta(days=6) <= last:
        out.append(wk)
        wk += timedelta(days=7)
    return out


def snapshot_weeks(events: pd.DataFrame, window: tuple | None = None) -> list[date]:
    """Weeks the weekly staff rules can judge: whole weeks inside the snapshot window.

    A week cut off by the window would show too few hours, so it isn't judged.
    """
    if window and all(window):
        first, last = (pd.Timestamp(w).date() for w in window)
    else:
        work = _work(events)
        if work.empty:
            return []
        first, last = work["start"].min().date(), work["end"].max().date()
    return complete_weeks(first, last)


def hour_limit(person) -> float | None:
    """Weekly cap for hourly staff: the weekly_hours rule (41 unless changed on Conflicts > Rules), or
    their own lower max (staff_overrides.csv). Everyone starts with the catalog's 41 (data.build_staff),
    so a person still on it follows the rule as changed."""
    if not person["hourly"]:
        return None
    cap = float(hourly_max())
    own = person["max_weekly_hours"]
    if own is None or pd.isna(own) or float(own) == float(C.HOURLY_MAX_WEEKLY_HOURS):
        return cap
    return float(min(cap, own))


def staff_week_summary(events: pd.DataFrame, staff: pd.DataFrame, weeks: Iterable[date] | None = None) -> pd.DataFrame:
    """One row per person per week: hours, days worked/off, limit, open hours and flags."""
    weeks = sorted(set(weeks)) if weeks is not None else staffed_weeks(events)
    daily = staff_daily_hours(events)
    if not daily.empty:
        daily["week_start"] = daily["date"].apply(week_start)
    lo, hi = specialist_range()
    min_off = min_days_off()
    rows = []
    for wk in weeks:
        wk_daily = daily[daily["week_start"] == wk] if not daily.empty else daily
        hours = wk_daily.groupby("staff_id")["hours"].sum().to_dict() if not wk_daily.empty else {}
        days = wk_daily.groupby("staff_id")["date"].nunique().to_dict() if not wk_daily.empty else {}
        for person in staff.to_dict("records"):
            sid = person["staff_id"]
            h, worked, limit = round(hours.get(sid, 0.0), 2), int(days.get(sid, 0)), hour_limit(person)
            flags = []
            if limit is not None and h > limit:
                flags.append(f"Over {limit:g} h")
            if person["role"] not in C.NO_DAYS_OFF_RULE_ROLES and worked > 7 - min_off:
                flags.append(days_off_text(7 - worked))
            if person["role"] == "program specialist":
                if h < lo:
                    flags.append(f"Specialist under {lo} h")
                elif h > hi and not (limit is not None and h > limit):  # else "Over" already says it
                    flags.append(f"Specialist over {hi} h")
            rows.append({
                "week_start": wk, "staff_id": sid, "name": person["name"], "role": person["role"],
                "department": person["department"], "hourly": person["hourly"], "limit": limit,
                "hours": h, "days_worked": worked, "days_off": 7 - worked,
                "open_hours": round(limit - h, 2) if limit is not None else None, "flags": flags,
            })
    return pd.DataFrame(rows)


def _summary_violations(summary, rule_id, predicate, message, rec) -> list[Violation]:
    name = rule_name(rule_id)
    return [Violation(rule_id, name, r["week_start"], (), r["name"], message(r), rec(r))
            for r in summary.to_dict("records") if predicate(r)]


def _wk(r) -> str:
    return f"the week of {r['week_start']:%b} {r['week_start'].day}"


def days_off_text(days_off: int) -> str:
    """'No days off', 'Only 1 day off'."""
    return "No days off" if days_off <= 0 else f"Only {days_off} day{'' if days_off == 1 else 's'} off"


def check_weekly_hours(events, staff, summary=None) -> list[Violation]:
    """Hourly staff stay at or under the weekly limit (41 hours unless changed), or their own lower max."""
    s = summary if summary is not None else staff_week_summary(events, staff)
    if s.empty:
        return []
    return _summary_violations(
        s, "weekly_hours", lambda r: r["limit"] is not None and pd.notna(r["limit"]) and r["hours"] > r["limit"],
        lambda r: f"{r['name']} ({r['role']}) is scheduled {r['hours']:g} h in {_wk(r)}; limit {r['limit']:g} h.",
        lambda r: f"Move about {r['hours'] - r['limit']:.1f} h to someone with open hours.")


def check_days_off(events, staff, summary=None) -> list[Violation]:
    """Staff need at least 2 days off a week (or as changed on Conflicts > Rules)."""
    s = summary if summary is not None else staff_week_summary(events, staff)
    if s.empty:
        return []
    min_off = min_days_off()
    return _summary_violations(
        s, "days_off",
        lambda r: r["role"] not in C.NO_DAYS_OFF_RULE_ROLES and r["days_off"] < min_off,
        lambda r: f"{r['name']} ({r['role']}) works {r['days_worked']} days in {_wk(r)}: "
                  f"{days_off_text(r['days_off']).lower()}.",
        lambda r: "Give at least one of those shifts to someone else.")


def check_specialist_hours(events, staff, summary=None) -> list[Violation]:
    """Program specialists should get 30–40 hours a week (or as changed on Conflicts > Rules)."""
    lo, hi = specialist_range()
    s = summary if summary is not None else staff_week_summary(events, staff)
    if s.empty:
        return []
    def off_target(r) -> bool:
        over_limit = r["limit"] is not None and pd.notna(r["limit"]) and r["hours"] > r["limit"]
        return r["role"] == "program specialist" and (r["hours"] < lo or (r["hours"] > hi and not over_limit))

    return _summary_violations(
        s, "specialist_hours", off_target,
        lambda r: f"{r['name']} (program specialist) has {r['hours']:g} h in {_wk(r)}; target {lo}–{hi} h.",
        lambda r: "Add programs or shifts." if r["hours"] < lo else "Move some hours to another specialist.")


# ---------------------------------------------------------------------------
# Resource rules
# ---------------------------------------------------------------------------
EXCLUSIVE_RESOURCE_TYPES = ("vehicle", "room", "lodge room", "horse")


def resource_lookup(resources: pd.DataFrame, types: Iterable[str] | None = None) -> dict[str, str]:
    df = resources if types is None else resources[resources["resource_type"].isin(list(types))]
    lookup = dict(zip(df["resource_id"], df["resource_id"]))
    lookup.update(dict(zip(df["name"], df["resource_id"])))
    return lookup


def event_resource_ids(ev, lookup: dict[str, str]) -> list[str]:
    found = []
    for token in [*ev["rooms"], *ev["vehicles"], *ev["equipment"]]:
        rid = lookup.get(token)
        if rid and rid not in found:
            found.append(rid)
    return found


def _resource_double_booking(events, resources, types, rule_id) -> list[Violation]:
    lookup = resource_lookup(resources, types)
    names = dict(zip(resources["resource_id"], resources["name"]))
    by_res: dict[str, list[dict]] = {}
    for ev in active(events).to_dict("records"):
        for rid in event_resource_ids(ev, lookup):
            by_res.setdefault(rid, []).append(ev)
    out = []
    for rid, evs in by_res.items():
        out += _resource_hits(evs, names.get(rid, rid), rule_id)
    return out


# A closure ("CLOSED - MPR2: floor refinishing", sources/outlook.py) is its own kind of entry: the room, lodge room
# or shared area it names is closed then. It is never one side of a double-booking; a booking in the place while
# it's closed is a room_closed hit. One that names no place closes the whole center (closed_days). The school
# district's "Unavailable: MPR2, MPR3" (sources/school.py) is one too, and "unavailable" says no more than "closed".
CLOSURE = "closure"
CLOSED_PLACE_TYPES = ("room", "lodge room", "area")
_CLOSED_HEAD = re.compile(r"^\s*(?:closed|closure)\b\s*[-–:]?\s*", re.I)
_CLOSED_WORDS = re.compile(r"\b(?:rooms?\s+)?(?:(?:is|are)\s+)?(?:closed|unavailable)\b", re.I)
# What may join the places a closure names ("MPR2 and MPR3", "MPR2, The Hub & MPR3"): nothing said about why.
_PLACE_JOINS = re.compile(r"(?<![\w-])(?:and|the)(?![\w-])|[,&+/]", re.I)


def closure_reason(ev, place: str = "") -> str:
    """What a closure says about itself in a few words: its title without "CLOSED -", the places it names (`place`
    and its rooms) and the word "closed", and when its places come before a colon, what follows it ("CLOSED - MPR2:
    floor refinishing" and "CLOSED - MPR2 and MPR3: floor refinishing" -> "floor refinishing", "MPR2 closed for
    cleaning" -> "for cleaning"), or "" when it says nothing more ("Room closed - MPR3")."""
    text = _CLOSED_HEAD.sub("", str(ev.get("title") or ""), count=1)
    rooms = ev.get("rooms")
    names = {str(place), *(str(r) for r in (rooms if isinstance(rooms, (list, tuple)) else ()))} - {""}
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<![\w-]){re.escape(name)}(?![\w-])", " ", text, flags=re.I)
    text = _CLOSED_WORDS.sub(" ", text)
    head, colon, tail = text.partition(":")
    if colon and not _PLACE_JOINS.sub(" ", head).strip(" -–;,."):
        text = tail  # only the places came before the colon
    if not _PLACE_JOINS.sub(" ", text).strip(" -–:;,."):
        return ""  # nothing but the places and what joins them
    text = re.sub(r"\s+([:;,.])", r"\1", " ".join(text.split()))
    return text.strip(" -–:;,.")


def _closed_hits(evs: list[dict], label: str) -> list[Violation]:
    """One room, lodge room or shared area: each active booking in it while a closure says it's closed."""
    shut = [e for e in evs if e["event_type"] == CLOSURE]
    if not shut:
        return []
    out = []
    for b in evs:
        c = None if b["event_type"] == CLOSURE else next((s for s in shut if raw_overlap(b, s)), None)
        if c is None:
            continue
        why = closure_reason(c, label)
        out.append(Violation(
            "room_closed", RULE_NAMES["room_closed"], max(b["start"], c["start"]).date(), (c["event_id"], b["event_id"]),
            label, f"{describe(b)} is booked in {label}, which is closed then{f' ({why})' if why else ''}.",
            "Move the booking to another room, or to a time the room is open."))
    return out


def _resource_hits(evs: list[dict], label: str, rule_id: str) -> list[Violation]:
    """One vehicle, room or horse: its active bookings (in schedule order) that overlap. A closure is never one of
    them: for room_closed, the bookings in the place while it's closed (_closed_hits)."""
    if rule_id == "room_closed":
        return _closed_hits(evs, label)
    evs = [e for e in evs if e["event_type"] != CLOSURE]
    # A program carried by a vehicle booking is judged through that booking only.
    trips = [e for e in evs if e["event_type"] == "vehicle"]
    evs = [e for e in evs if not any(same_trip(t, e) for t in trips)]
    # Dated the day the two meet (the later start, as room_closed does): a lodge stay from Sunday that another
    # joins on Tuesday is double-booked on Tuesday.
    return [_two_holds(a, b, label, rule_id) if _both_held(a, b, rule_id) else
            Violation(rule_id, RULE_NAMES[rule_id], max(a["start"], b["start"]).date(), (a["event_id"], b["event_id"]),
                      label, f"{label} is booked for {describe(a)} and {describe(b)}.", recommend_resolution(a, b))
            for a, b in _pairs(evs, lambda x, y: raw_overlap(x, y) and not same_trip(x, y)
                               and not same_booking(x, y) and not same_activity(x, y))]


# Two holds or requests on one room or vehicle are a check, not a conflict: early holds may share a date until one
# is confirmed. A hold against a confirmed booking stays a conflict.
HELD_STATUSES = ("hold", "request")
TWO_HOLDS_RULES = ("room_double_booked", "vehicle_double_booked")


def _both_held(a, b, rule_id: str) -> bool:
    return rule_id in TWO_HOLDS_RULES and a.get("status") in HELD_STATUSES and b.get("status") in HELD_STATUSES


def _two_holds(a, b, label: str, rule_id: str) -> Violation:
    kinds = {a.get("status"), b.get("status")}
    head = "A hold and a request" if len(kinds) > 1 else "Two requests" if kinds == {"request"} else "Two holds"
    meet = max(a["start"], b["start"])
    return Violation(rule_id, RULE_NAMES[rule_id], meet.date(), (a["event_id"], b["event_id"]), label,
                     f"{head} on {label}, {_day(meet)}: {describe(a)} and {describe(b)}.",
                     "Decide which to confirm, then release the other where it was booked.", severity="check")


def check_vehicle_double_booking(events: pd.DataFrame, resources: pd.DataFrame) -> list[Violation]:
    """No double-booked vehicles."""
    return _resource_double_booking(events, resources, ("vehicle",), "vehicle_double_booked")


def check_room_double_booking(events: pd.DataFrame, resources: pd.DataFrame) -> list[Violation]:
    """No double-booked rooms (meeting rooms, MPRs, lodge rooms). Shared areas like The Hub don't count, and
    neither does a closure."""
    return _resource_double_booking(events, resources, ("room", "lodge room"), "room_double_booked")


def check_room_closed(events: pd.DataFrame, resources: pd.DataFrame) -> list[Violation]:
    """No booking in a room, lodge room or shared area while a closure says it's closed."""
    return _resource_double_booking(events, resources, CLOSED_PLACE_TYPES, "room_closed")


def check_horse_double_booking(events: pd.DataFrame, resources: pd.DataFrame) -> list[Violation]:
    """A horse can't be in two places at once."""
    return _resource_double_booking(events, resources, ("horse",), "horse_double_booked")


# ---------------------------------------------------------------------------
# Checks that read Roundup's own plans (roundup/planning.py): availability and the horse roster
# ---------------------------------------------------------------------------
def check_availability(events: pd.DataFrame, staff: pd.DataFrame, plans) -> list[Violation]:
    """Someone scheduled on approved time off (a conflict), or outside the weekly hours on file (a check).
    People with no weekly hours on file aren't judged; volunteers never are."""
    from . import planning
    if plans is None or (plans.availability_patterns.empty and plans.availability_exceptions.empty):
        return []
    names = _staff_names(staff)
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"]) if staff is not None and not staff.empty else set()
    found: list[Violation] = []
    work = _work(events)
    for ev in work.to_dict("records"):
        sid = ev["staff_id"]
        if sid in vols:
            continue
        who = names.get(sid, sid)
        d = ev["start"].date()
        if planning.time_off(plans, sid, d):
            spans = planning.hours_on(plans, sid, d)
            if spans == [] or not planning.available(plans, sid, ev["start"], ev["end"]):
                found.append(Violation(
                    "on_time_off", RULE_NAMES["on_time_off"], d, (ev["event_id"],), who,
                    f"{who} has time off on {_day(ev['start'])} but is on {describe(ev)}.",
                    f"Give {ev['title']} to someone else, or check the time off with {who}."))
                continue
        if ev["event_type"] in C.SHIFT_LIKE_TYPES:
            continue  # a shift is the working time itself
        ok = planning.available(plans, sid, ev["start"], ev["end"])
        if ok is False:
            hours = planning.hours_on(plans, sid, d)
            when = ", ".join(fmt_range(pd.Timestamp.combine(d, a), pd.Timestamp.combine(d, b)) for a, b in hours) \
                if hours else "not a working day"
            found.append(Violation(
                "outside_availability", RULE_NAMES["outside_availability"], d, (ev["event_id"],), who,
                f"{describe(ev)} is outside {who}'s weekly hours on {ev['start']:%A}s ({when}).",
                f"Check with {who} before counting on them, or update their weekly hours.", severity="check"))
    return found


def _horse_rows(events: pd.DataFrame, resources: pd.DataFrame) -> list[tuple[dict, str]]:
    horses = set(resources.loc[resources["resource_type"] == "horse", "name"]) if not resources.empty else set()
    out = []
    for ev in active(events).to_dict("records"):
        if ev["all_day"]:
            continue
        for h in ev["equipment"]:
            if h in horses:
                out.append((ev, h))
    return out


def check_horses(events: pd.DataFrame, resources: pd.DataFrame, plans) -> list[Violation]:
    """A horse booked while it's resting, with the vet or farrier, or retired (a conflict), and a horse
    over its daily or weekly lesson limit (a check: the limits are TO CONFIRM)."""
    from . import planning
    if plans is None:
        return []
    found: list[Violation] = []
    per_day: dict[tuple[str, date], list[dict]] = {}
    per_week: dict[tuple[str, date], list[dict]] = {}
    for ev, h in _horse_rows(events, resources):
        d = ev["start"].date()
        why = planning.horse_out(plans, h, d)
        if why:
            found.append(Violation(
                "horse_unavailable", RULE_NAMES["horse_unavailable"], d, (ev["event_id"],), h,
                f"{h} is out on {_day(ev['start'])} ({why.lower()}) but is booked for {describe(ev)}.",
                f"Swap {h} for another horse on {str(ev['title']).rstrip('.')}."))  # a title may end in initials
        per_day.setdefault((h, d), []).append(ev)
        per_week.setdefault((h, week_start(d)), []).append(ev)
    for (h, d), evs in per_day.items():
        daily, _ = planning.horse_limits(plans, h)
        if daily and len(evs) > daily:
            found.append(Violation(
                "horse_work_limit", RULE_NAMES["horse_work_limit"], d, tuple(e["event_id"] for e in evs), h,
                f"{h} has {len(evs)} lessons on {_day(evs[0]['start'])}; the limit is {daily} a day.",
                f"Give one of {h}'s lessons another horse.", severity="check"))
    for (h, wk), evs in per_week.items():
        _, weekly = planning.horse_limits(plans, h)
        if weekly and len(evs) > weekly:
            found.append(Violation(
                "horse_work_limit", RULE_NAMES["horse_work_limit"], wk, tuple(e["event_id"] for e in evs), h,
                f"{h} has {len(evs)} lessons the week of {wk:%b} {wk.day}; the limit is {weekly} a week.",
                f"Spread {h}'s lessons over other horses.", severity="check"))
    return found


# ---------------------------------------------------------------------------
# Department checks (Phase 6): arena, volunteers, staffable capacity, lodge turnovers, equipment pools,
# one person in two departments. Their numbers are in the rules catalog.
# ---------------------------------------------------------------------------
def _sweep(recs: list[dict]) -> list[tuple[pd.Timestamp, list[dict]]]:
    """At each start time, what's going on (half-open: something ending at 3:00 isn't on at 3:00)."""
    return [(t, [r for r in recs if r["start"] <= t < r["end"]]) for t in sorted({r["start"] for r in recs})]


def _maximal(groups: list[tuple[pd.Timestamp, list[dict]]]) -> list[tuple[pd.Timestamp, list[dict]]]:
    """Drop a moment whose bookings are all part of a bigger moment already listed (one hit per clash)."""
    out: list[tuple[pd.Timestamp, list[dict]]] = []
    for t, on in sorted(groups, key=lambda g: -len(g[1])):
        ids = {r["event_id"] for r in on}
        if any(ids <= {r["event_id"] for r in o} for _, o in out):
            continue
        out.append((t, on))
    return sorted(out, key=lambda g: g[0])


def check_arena_horse_limit(events: pd.DataFrame, resources: pd.DataFrame) -> list[Violation]:
    """More horses working in the indoor arena at once than its limit (GoMeddo's setup says 5)."""
    from .sources import equestrian
    limit = int(catalog.setting("arena_horse_limit", "limit", 5))
    arena = catalog.setting("arena_horse_limit", "arena", "Indoor Arena")
    seasons = set(catalog.setting("arena_horse_limit", "indoor_seasons", ["Winter"]))
    horses = set(resources.loc[resources["resource_type"] == "horse", "name"]) if not resources.empty else set()
    df = timed(active(events))
    df = df[(df["location"] == equestrian.LOCATION) & df["equipment"].apply(lambda e: bool(set(e) & horses))]
    out = []
    for day, grp in df.groupby(df["start"].dt.date):
        if season_for(day) not in seasons:
            continue
        hits = []
        for t, on in _sweep(grp.to_dict("records")):
            working = sorted({h for r in on for h in r["equipment"] if h in horses})
            if len(working) > limit:
                hits.append((t, on))
        for t, on in _maximal(hits):
            working = sorted({h for r in on for h in r["equipment"] if h in horses})
            out.append(Violation(
                "arena_horse_limit", RULE_NAMES["arena_horse_limit"], day, tuple(r["event_id"] for r in on), arena,
                f"{len(working)} horses would be working in the {arena} at {fmt_time(t)} on {_day(t)} "
                f"({', '.join(working)}); it holds {limit}.",
                "Move a lesson to another time, or hold it in the outdoor arena if the weather allows."))
    return out


def _days_away(d: date, today: date) -> str:
    n = (d - today).days
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def check_volunteer_unfilled(events: pd.DataFrame, today: date | None) -> list[Violation]:
    """A lesson that still needs volunteers within the catalog's days_out (a check)."""
    if today is None:
        return []
    from . import needs
    days = int(catalog.setting("volunteer_unfilled", "days_out", 3))
    act = timed(active(events))
    act = act[(act["start"].dt.date >= today) & (act["start"].dt.date <= today + timedelta(days=days))]
    out = []
    for ev in act.to_dict("records"):
        for kind, n, _ in needs.needs_of(ev):
            if kind != "volunteers":
                continue
            out.append(Violation(
                "volunteer_unfilled", RULE_NAMES["volunteer_unfilled"], ev["start"].date(), (ev["event_id"],),
                ev["title"], f"{describe(ev)} still needs {n} volunteer{'s' if n != 1 else ''}, "
                             f"{_days_away(ev['start'].date(), today)}.",
                "Ask the volunteer team to offer it.",
                severity="check"))
    return out


def check_staffable_capacity(events: pd.DataFrame, staff: pd.DataFrame, plans) -> list[Violation]:
    """More lessons at once than the department's instructors free then (a check): people on time off or
    outside their weekly hours don't count. Departments with nobody's hours on file aren't judged."""
    from . import planning
    if plans is None or plans.availability_patterns.empty or staff is None or staff.empty:
        return []
    depts = catalog.setting("staffable_capacity", "departments", [])
    types = catalog.setting("staffable_capacity", "event_types", list(C.PROGRAM_EVENT_TYPES))
    with_hours = set(plans.availability_patterns["staff_id"])
    out = []
    for dept in depts:
        team = staff[(staff["department"] == dept) & staff["role"].isin(("instructor", "program specialist"))]
        if not set(team["staff_id"]) & with_hours:
            continue  # nobody's hours on file: nothing to judge by
        lessons = timed(active(events))
        lessons = lessons[(lessons["department"] == dept) & lessons["event_type"].isin(types)]
        for day, grp in lessons.groupby(lessons["start"].dt.date):
            hits = []
            for t, on in _sweep(grp.to_dict("records")):
                end = min(r["end"] for r in on)
                free = [p for p in team["staff_id"]  # no hours on file: can't say they're not free
                        if not planning.time_off(plans, p, day) and planning.available(plans, p, t, end) is not False]
                if len(on) > len(free):
                    hits.append((t, on))
            for t, on in _maximal(hits):
                end = min(r["end"] for r in on)
                free = [p for p in team["staff_id"]  # no hours on file: can't say they're not free
                        if not planning.time_off(plans, p, day) and planning.available(plans, p, t, end) is not False]
                out.append(Violation(
                    "staffable_capacity", RULE_NAMES["staffable_capacity"], day, tuple(r["event_id"] for r in on),
                    dept, f"{len(on)} {dept} lessons at {fmt_time(t)} on {_day(t)}, but only "
                          f"{len(free)} instructor{'s' if len(free) != 1 else ''} usually work then.",
                    "Close the extra spot in booking, or add an instructor's hours for that day.", severity="check"))
    return out


def turnover_limit() -> tuple[int, int, str]:
    """(rooms, hours, check-in): housekeeping turns `rooms` lodge rooms in the `hours` before check-in (the catalog's
    lodge_turnover settings rooms, window_hours and check_in, as changed on Conflicts > Rules), check-in as "4:00
    PM". Every page that counts turnovers reads it here."""
    try:
        check_in = fmt_time(datetime.strptime(str(catalog.setting("lodge_turnover", "check_in", "16:00")), "%H:%M"))
    except ValueError:
        check_in = "4:00 PM"
    rooms = int(catalog.setting("lodge_turnover", "rooms", 25))
    return rooms, int(catalog.setting("lodge_turnover", "window_hours", 6)), check_in


def check_lodge_turnover(events: pd.DataFrame) -> list[Violation]:
    """More lodge rooms checking out on one day than housekeeping can turn in its window before check-in (a check).
    Every room out that day is turned in that one window, whenever its guests leave."""
    cap, hours, check_in = turnover_limit()
    stays = active(events)
    stays = stays[stays["event_type"] == "lodge stay"]
    out_by_day: dict[date, list[dict]] = {}
    for ev in stays.to_dict("records"):
        for room in ev["rooms"] or [ev["title"]]:
            out_by_day.setdefault(ev["end"].date(), []).append({**ev, "_room": room})
    found = []
    for d, rows in sorted(out_by_day.items()):
        rooms = sorted({r["_room"] for r in rows})
        if len(rooms) > cap:
            found.append(Violation(
                "lodge_turnover", RULE_NAMES["lodge_turnover"], d, tuple(dict.fromkeys(r["event_id"] for r in rows)),
                "Lodge", f"{len(rooms)} lodge rooms check out on {d:%a %b} {d.day}; housekeeping can turn {cap} in "
                         f"the {hours} hour{'s' if hours != 1 else ''} before the {check_in} check-in.",
                "Stagger a group's arrival or departure by a day, or line up extra housekeeping help.",
                severity="check"))
    return found


def _pool_draw(ev, pool) -> int:
    if isinstance(pool.draw, int):
        return pool.draw
    n = ev.get("booked")
    if n is not None and pd.notna(n) and n > 0:
        return int(n)
    cap = ev.get("capacity")
    return int(cap) if cap is not None and pd.notna(cap) and cap > 0 else pool.default_draw


def check_equipment_pools(events: pd.DataFrame) -> list[Violation]:
    """Programs at the same time drawing more from a shared pool than it holds. Sessions come first."""
    out = []
    rows = program_rows(events)
    for pool in catalog.pools():
        df = rows[rows["code"].isin(pool.programs)].drop_duplicates("event_id")
        for day, grp in df.groupby(df["start"].dt.date):
            hits = []
            for t, on in _sweep(grp.to_dict("records")):
                if sum(_pool_draw(r, pool) for r in on) > pool.count and len(on) > 1:
                    hits.append((t, on))
            for t, on in _maximal(hits):
                used = sum(_pool_draw(r, pool) for r in on)
                last = sorted(on, key=_keep_order)[-1]
                out.append(Violation(
                    "equipment_pool", RULE_NAMES["equipment_pool"], day, tuple(r["event_id"] for r in on), pool.name,
                    f"{pool.name}: {used} needed at {fmt_time(t)} on {_day(t)} ({len(on)} programs), "
                    f"and there are {pool.count}.",
                    f"Sessions come first: move “{last['title']}”, or book it for fewer people."))
    return out



POOL_USE_COLUMNS = ["date", "pool", "at", "needed", "count", "programs", "event_ids"]


def pool_use(events: pd.DataFrame) -> pd.DataFrame:
    """Each shared pool's busiest moment each day: how many the programs on then need, against how many there
    are (Vehicles & rooms, "Shared equipment"). The same sums as check_equipment_pools."""
    rows = []
    prog = program_rows(events)
    for pool in catalog.pools():
        df = prog[prog["code"].isin(pool.programs)].drop_duplicates("event_id")
        for day, grp in df.groupby(df["start"].dt.date):
            best = None
            for t, on in _sweep(grp.to_dict("records")):
                used = sum(_pool_draw(r, pool) for r in on)
                if best is None or used > best[1]:
                    best = (t, used, on)
            if best:
                t, used, on = best
                on = sorted(on, key=_keep_order)
                rows.append({"date": day, "pool": pool.name, "at": t, "needed": used, "count": pool.count,
                             "programs": [r["title"] for r in on], "event_ids": [r["event_id"] for r in on]})
    return pd.DataFrame(rows, columns=POOL_USE_COLUMNS)

def check_two_departments(events: pd.DataFrame, staff: pd.DataFrame) -> list[Violation]:
    """A first name on a program sheet that matches exactly one person in another department may be one
    person counted twice, with their hours split (a check)."""
    if staff is None or staff.empty:
        return []
    people = staff[staff["role"] != "volunteer"]
    full = people[people["name"].str.split().str.len() >= 2]
    first_names = full["name"].str.split().str[0].str.lower()
    out = []
    staffed = None  # active bookings with someone on them, looked up only when there's a match
    for p in people[people["name"].str.split().str.len() == 1].to_dict("records"):
        match = full[(first_names == p["name"].lower()) & (full["department"] != p["department"])]
        if len(match) != 1:
            continue
        m = match.iloc[0]
        if staffed is None:
            staffed = active(events)
            staffed = staffed[staffed["staff"].apply(len) > 0]
        mine = staffed["start"][[p["staff_id"] in ids for ids in staffed["staff"]]]
        if mine.empty:
            from .data import mountain_today  # Utah's today, never the server's own date
            d = mountain_today()
        else:
            d = mine.min().date()
        out.append(Violation(
            "two_departments", RULE_NAMES["two_departments"], d, (), p["name"],
            f"“{p['name']}” ({p['department']}) may be {m['name']} ({m['department']}). If so, their hours are "
            "split across two departments, and the weekly hour and days-off checks see each half.",
            "If it's the same person, ask the Roundup administrator to link them (or ask for full names on the "
            "sheet).",
            severity="check"))
    return out


# ---------------------------------------------------------------------------
# Allowed exceptions: the catalog's standing list, and ones a role approved on Conflicts
# ---------------------------------------------------------------------------
def check_allowed_overlaps(events: pd.DataFrame, staff: pd.DataFrame | None = None) -> list[Violation]:
    """Double-bookings the catalog allows (a facilitator's whole day with a group, helping with a program
    during it): shown as approved, so everyone still sees them."""
    names = _staff_names(staff)
    work = _work(events)
    out = []
    people = None  # each person's bookings, worked out once for every allowed pair
    for rule_ok in catalog.allowed():
        if rule_ok.rule != "staff_double_booked":
            continue
        if people is None:
            people = _groups(work, "staff_id")
        for sid, recs in people:
            for a in recs:
                if a["event_type"] not in rule_ok.first_types:
                    continue
                for b in recs:
                    if (b["event_type"] not in rule_ok.second_types or not raw_overlap(a, b)
                            or same_booking(a, b) or same_activity(a, b)
                            or (a["group_name"] and a["group_name"] == b["group_name"])):
                        continue
                    who = names.get(sid, sid)
                    out.append(Violation(
                        rule_ok.rule, RULE_NAMES[rule_ok.rule], b["start"].date(), (a["event_id"], b["event_id"]),
                        who, f"{who} is on {describe(a)} and helps with {describe(b)}: allowed "
                             f"({rule_ok.description[0].lower() + rule_ok.description[1:].rstrip('.')}).",
                        "Nothing to do. It's on the allowed list in the rules catalog.", severity="approved",
                        approved_by=rule_ok.approver))
    return out


def apply_approvals(found: pd.DataFrame, overrides: pd.DataFrame | None) -> pd.DataFrame:
    """Hits a role approved on Conflicts (store table `overrides`) become "approved": still listed."""
    if found.empty or overrides is None or overrides.empty:
        return found
    ok = overrides[overrides["status"] == "active"]
    by_key = dict(zip(ok["violation_key"], ok["approved_by_role"]))
    hit = found["key"].isin(by_key)
    if not hit.any():
        return found
    found = found.copy()
    found.loc[hit, "severity"] = "approved"
    found.loc[hit, "approved_by"] = found.loc[hit, "key"].map(by_key)
    return found


def apply_reviews(found: pd.DataFrame, reviews: pd.DataFrame | None) -> pd.DataFrame:
    """Hits someone reviewed on Conflicts (store table `reviews`; the newest active review per hit):
    "not_a_problem" becomes severity "cleared" (still listed, counted nowhere); "in_hand" keeps counting
    and says who has it. An approved exception stays approved."""
    if found.empty or reviews is None or reviews.empty:
        return found
    ok = reviews[reviews["status"] == "active"]
    if ok.empty:
        return found
    latest = ok.sort_values("id").drop_duplicates("violation_key", keep="last").set_index("violation_key")
    hit = found["key"].isin(latest.index)
    if not hit.any():
        return found
    found = found.copy()
    keys = found.loc[hit, "key"]

    def note(r) -> str:
        reason = r.get("reason") if r.get("state") == "not_a_problem" else ""
        parts = [str(x).strip() for x in (reason, r.get("note")) if x is not None and not pd.isna(x) and str(x).strip()]
        return " · ".join(parts)

    notes = {k: note(r) for k, r in latest.to_dict("index").items()}
    found.loc[hit, "review_state"] = keys.map(latest["state"]).fillna("")
    found.loc[hit, "review_note"] = keys.map(notes).fillna("")
    found.loc[hit, "reviewed_by"] = keys.map(latest["reviewed_by_role"]).fillna("")
    found.loc[hit, "reviewed_at"] = keys.map(latest["created_at"]).fillna("").astype(str)
    cleared = hit & (found["review_state"] == "not_a_problem") & found["severity"].isin(["conflict", "check"])
    found.loc[cleared, "severity"] = "cleared"
    return found


def apply_rule_settings(found: list[Violation]) -> list[Violation]:
    """Rules as changed on Conflicts > Rules (catalog.using / catalog.activate): a rule turned off loses its
    hits; a rule switched to "check" (or "conflict") switches its conflicts and checks. Approved ones stay."""
    changed = catalog.overrides()
    if not changed:
        return found
    out = []
    for v in found:
        o = changed.get(v.rule_id)
        if not o:
            out.append(v)
            continue
        if not o.get("enabled", True):
            continue
        sev = o.get("severity") or ""
        if sev in catalog.SEVERITIES and v.severity in catalog.SEVERITIES and v.severity != sev:
            v = replace(v, severity=sev)
        out.append(v)
    return out


def drop_pilot_checks(found: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """A department's mini-pilot can turn checks off for its own bookings (catalog: [[pilot]] checks_off)."""
    off = catalog.checks_off()
    if found.empty or not off:
        return found
    dept = dict(zip(events["event_id"], events["department"]))

    def keep(r) -> bool:
        depts = {dept.get(e, "") for e in r["event_ids"]}
        return not depts or not all(r["rule_id"] in off.get(d, set()) for d in depts)
    return found[found.apply(keep, axis=1)].reset_index(drop=True)


# ---------------------------------------------------------------------------
# All checks
# ---------------------------------------------------------------------------


def violations_frame(found: list[Violation]) -> pd.DataFrame:
    blank = {c: "" for c in REVIEW_COLUMNS}
    rows = [{"key": v.key, **asdict(v), **blank} for v in found]
    df = pd.DataFrame(rows, columns=VIOLATION_COLUMNS)
    return df.drop_duplicates("key").sort_values(["date", "rule"]).reset_index(drop=True) if not df.empty else df


@dataclass(frozen=True)
class Check:
    """One check as run_all_checks runs it. `reads`: what it takes after the events, in order ("staff",
    "resources", "summary" (staff_week_summary), "today", "plans"). `split`: how its hits divide, so
    roundup/rulecache.py can work out only the part a change touched: "day" (each hit is dated on a timed
    booking that starts that day), "weekly" (the week a summary row judges), "horses" (the week of the
    booking), "resource" (one vehicle, room or horse: `resource` gives its types and rule id) or "whole"
    (it reads everything, or today's date: run every time)."""
    fn: Callable
    reads: tuple[str, ...] = ()
    split: str = "day"
    plans_only: bool = False
    resource: tuple[tuple[str, ...], str] | None = None

    @property
    def name(self) -> str:
        return self.fn.__name__

    @property
    def live(self) -> Callable:
        """The check as this module holds it now, looked up by name on every run: a stand-in put in its place
        (as a test may do with monkeypatch) is what runs. roundup/rulecache.py runs a stand-in over everything
        and keeps none of its hits. A helper replaced the same way isn't seen by kept results: a test that
        replaces one turns them off (rulecache.ENABLED)."""
        return globals().get(self.name, self.fn)


# Every check, in the order its hits are listed (hits with the same date and rule keep this order). Each run
# calls Check.live, so the functions held here are only the originals, never a test's stand-in.
CHECKS = (
    Check(check_no_double_booked_programs),
    Check(check_bike_sharing),
    Check(check_program_vs_session),
    Check(check_block_capacity),
    Check(check_time_blocks),
    Check(check_weekdays_only),
    Check(check_oc_groups_by_request),
    Check(check_staff_double_booking, ("staff",)),
    Check(check_weekly_hours, ("staff", "summary"), "weekly"),
    Check(check_days_off, ("staff", "summary"), "weekly"),
    Check(check_specialist_hours, ("staff", "summary"), "weekly"),
    Check(check_vehicle_double_booking, ("resources",), "resource", resource=(("vehicle",), "vehicle_double_booked")),
    Check(check_room_double_booking, ("resources",), "resource",
          resource=(("room", "lodge room"), "room_double_booked")),
    Check(check_room_closed, ("resources",), "resource", resource=(CLOSED_PLACE_TYPES, "room_closed")),
    Check(check_horse_double_booking, ("resources",), "resource", resource=(("horse",), "horse_double_booked")),
    Check(check_arena_horse_limit, ("resources",)),
    Check(check_equipment_pools),
    Check(check_lodge_turnover, split="whole"),
    Check(check_two_departments, ("staff",), "whole"),
    Check(check_volunteer_unfilled, ("today",), "whole"),
    Check(check_allowed_overlaps, ("staff",)),
    Check(check_availability, ("staff", "plans"), plans_only=True),
    Check(check_horses, ("resources", "plans"), "horses", plans_only=True),
    Check(check_staffable_capacity, ("staff", "plans"), plans_only=True),
)


def _all_hits(events, staff, resources, window, plans, today) -> list[Violation]:
    """Every check over the whole schedule at once (rulecache.all_hits gives the same, worked out in parts)."""
    given = {"staff": staff, "resources": resources, "plans": plans, "today": today,
             "summary": staff_week_summary(events, staff, snapshot_weeks(events, window))}
    found: list[Violation] = []
    for check in CHECKS:
        if check.plans_only and plans is None:
            continue
        found += check.live(events, *(given[r] for r in check.reads))
    return found


def run_all_checks(events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame,
                   window: tuple | None = None, plans=None, today: date | None = None) -> pd.DataFrame:
    """Every rule over the snapshot. `window` = (first day, last day) of the snapshot. `plans`
    (planning.Plans) adds the checks that read Roundup's own availability, horse roster and approved
    exceptions, and brings the rules as changed on Conflicts > Rules (`rule_settings`) and the reviews
    (`reviews`). Without plans, the rules in effect here (catalog.overrides()). `today` adds
    "volunteers still needed soon".

    The answer is the same as running every check over everything; roundup/rulecache.py only works out
    again the days, weeks and resources whose bookings or settings changed since they were last checked."""
    from . import rulecache, rulesettings
    in_effect = rulesettings.overrides(plans) if plans is not None else catalog.overrides()
    with catalog.using(in_effect):
        found = apply_rule_settings(rulecache.all_hits(events, staff, resources, window, plans, today))
    out = drop_pilot_checks(violations_frame(found), events)
    out = apply_approvals(out, getattr(plans, "overrides", None))
    # As the pages apply them: a review of a hit that has changed since no longer applies (rulesettings).
    return rulesettings.apply_reviews(out, getattr(plans, "reviews", None))


# ---------------------------------------------------------------------------
# What to do about a hit, and by when (the Conflicts page leads with these)
# ---------------------------------------------------------------------------
def _get(v, name, default=None):
    if isinstance(v, Violation):
        return getattr(v, name, default)
    try:
        return v[name]
    except (KeyError, IndexError, TypeError):
        return default


def _evs(v, events) -> list[dict]:
    """The hit's events, soonest first (events: a frame, or a dict event_id -> event)."""
    ids = list(_get(v, "event_ids", ()) or ())
    if events is None or not ids:
        return []
    if isinstance(events, dict):
        found = [events[i] for i in ids if i in events]
    else:
        found = events[events["event_id"].isin(ids)].to_dict("records")
    return sorted(found, key=lambda e: e["start"])


def _next_work(name: str, events, staff, first: date, last: date) -> datetime | None:
    """The start of a person's next booking from `first` to `last` (time off and all-day entries left out)."""
    if events is None or staff is None or not name:
        return None
    ids = set(staff.loc[staff["name"] == name, "staff_id"]) if not staff.empty else set()
    if not ids:
        return None
    rows = events.values() if isinstance(events, dict) else events.to_dict("records")
    starts = [pd.Timestamp(e["start"]) for e in rows
              if ids & set(e.get("staff") or ()) and e.get("status") != "cancelled" and not e.get("all_day")
              and e.get("event_type") != "time off" and first <= pd.Timestamp(e["start"]).date() <= last]
    return min(starts).to_pydatetime() if starts else None


def _due(v, events=None, today: date | None = None, staff=None) -> tuple[datetime, bool]:
    """(when it has to be settled, whether that is a time of day)."""
    d = _get(v, "date")
    d = d.date() if isinstance(d, (datetime, pd.Timestamp)) else d
    if _get(v, "rule_id") in WEEKLY_RULES:
        monday = week_start(d)
        if today is None or today <= monday:
            return datetime.combine(monday, time(0, 0)), False
        # The week has started: the person's next booking is the last chance to change it. Too few hours
        # can be made up any day of the week.
        sunday = monday + timedelta(days=6)
        under = str(_get(v, "recommendation", "") or "").startswith("Add")
        nxt = None if under else _next_work(str(_get(v, "subject", "") or ""), events, staff, today, sunday)
        return (nxt, True) if nxt is not None else (datetime.combine(sunday, time(0, 0)), False)
    # A booking in a closed room: the booking's start, never the closure's.
    evs = [e for e in _evs(v, events) if e.get("event_type") not in ("time off", CLOSURE)] or _evs(v, events)
    if evs:
        first = evs[0]
        if first.get("all_day"):
            timed = [e for e in evs if not e.get("all_day")]
            if timed:  # a room blocked all day and a booking in it: the booking's start
                return pd.Timestamp(timed[0]["start"]).to_pydatetime(), True
            return datetime.combine(pd.Timestamp(first["start"]).date(), time(0, 0)), False
        return pd.Timestamp(first["start"]).to_pydatetime(), True
    return datetime.combine(d, time(0, 0)), False


def decide_by(v, events=None, today: date | None = None, staff=None) -> datetime:
    """When it has to be settled: the earliest start among its events (a time off entry doesn't count).
    For the weekly rules, the Monday of the week; once the week has started (`today`), the person's next
    booking that week (`staff` names them), or its Sunday."""
    return _due(v, events, today, staff)[0]


def has_time(v, events=None, today: date | None = None, staff=None) -> bool:
    """Whether decide_by() is a time of day (not only a date)."""
    return _due(v, events, today, staff)[1]


def _short_title(ev) -> str:
    title = str(ev.get("title") or "the booking")
    return title if len(title) <= 60 else title[:57].rstrip() + "…"


# A period after one of these doesn't end a sentence ("St. George", "Mt. Timpanogos", "Dr. Lee").
_ABBREVIATIONS = {"st.", "mt.", "dr.", "ave.", "mr.", "ms.", "mrs.", "no.", "vs.", "e.g.", "i.e.", "approx.", "ft."}


def _first_sentence(text: str) -> str:
    text = str(text or "").strip()
    if not text:
        return ""
    for m in re.finditer(r"(?<=[.!?])\s+", text):
        before = text[:m.start()]
        if before.split()[-1].lower() in _ABBREVIATIONS:
            continue
        return before.strip().rstrip(".")
    return text.rstrip(".")


def headline(v, events=None) -> str:
    """The one thing to do about a hit, as a short imperative: the first line of its card."""
    rid, subject = _get(v, "rule_id", ""), str(_get(v, "subject", "") or "")
    evs = _evs(v, events)
    work = [e for e in evs if e.get("event_type") != "time off"] or evs
    timed = [e for e in work if not e.get("all_day")]
    first = timed[0] if timed else (work[0] if work else None)
    # When the clash begins: the later of the two starts (a booking in a room blocked all day: its start).
    at = fmt_time(max(pd.Timestamp(e["start"]) for e in timed)) if timed else ""
    at_words = f" at {at}" if at else ""
    title = f"“{_short_title(first)}”" if first is not None else "the booking"
    who = subject or "this person"
    what = subject or "it"
    if rid == "staff_double_booked":
        # Three of its forms are only checks, and their headline says so: a meeting during time off, a
        # gathering they'll likely skip, a hand-off that only shares setup or takedown time.
        if len(evs) > len(work):
            if first is not None and first.get("event_type") in ("meeting", "training"):
                return f"Check whether {who} is needed at {title}"
            return f"Find cover for {title}: {who} has time off then"
        if len(timed) == 2 and not raw_overlap(timed[0], timed[1]):
            return f"Confirm {who}'s hand-off{at_words}"
        gathering = next((e for e in work if is_gathering(e)), None)
        if gathering is not None:
            return f"Check {who} can skip “{_short_title(gathering)}”{at_words}"
        return f"Move one of {who}'s two bookings{at_words}"
    if rid == "on_time_off":
        return f"Find cover for {title}: {who} has time off then"
    if rid == "outside_availability":
        return f"Check {who} can do {title}"
    if rid == "vehicle_double_booked":
        return f"Move one of {what}'s two bookings{at_words} to another vehicle"
    if rid == "room_double_booked":
        return f"Move one of {what}'s two bookings{at_words} to another room"
    if rid == "room_closed":
        booking = next((e for e in work if e.get("event_type") != CLOSURE), None)
        moved = f"“{_short_title(booking)}”" if booking is not None else "the booking"
        return f"Move {moved} to another room or time: {what} is closed then"
    if rid == "horse_double_booked":
        return f"Give one of {what}'s two lessons{at_words} another horse"
    if rid == "horse_unavailable":
        return f"Give {title} another horse: {subject} is out"
    if rid == "horse_work_limit":
        return f"Give one of {subject}'s lessons another horse"
    if rid in WEEKLY_RULES:
        d = _get(v, "date")
        monday = week_start(d.date() if isinstance(d, (datetime, pd.Timestamp)) else d)
        wk = f"the week of {monday:%b} {monday.day}"
        if rid == "weekly_hours":
            return f"Cut {who}'s hours in {wk} (or approve the overtime)"
        if rid == "days_off":
            need = min_days_off()
            had = re.search(r"\b(\d+) days? off\b", str(_get(v, "message", "") or ""))
            if had and int(had.group(1)) == need - 1:
                return f"Give {who} {'a second' if need == 2 else 'another'} day off in {wk}"
            return f"Give {who} {need} day{'s' if need != 1 else ''} off in {wk}"
        lo, _ = specialist_range()
        if str(_get(v, "recommendation", "") or "").startswith("Add"):
            return f"Give {who} more hours in {wk} (target {lo})"
        return f"Move some of {who}'s hours in {wk} to another specialist"
    if rid == "time_blocks":
        return f"Move {title} inside its time block"
    if rid == "volunteer_unfilled":
        return f"Find volunteers for {title}"
    if rid in ("block_capacity", "double_booked_program", "program_vs_session", "bike_sharing", "weekdays_only"):
        first = _first_sentence(_get(v, "recommendation", ""))
        if first:
            return first
    fallback = _first_sentence(_get(v, "recommendation", ""))
    return fallback or str(_get(v, "rule", "") or rule_name(rid))


def _spots(n: int) -> str:
    return f"{n} spot{'' if n == 1 else 's'}"


def needs_attention(events: pd.DataFrame, ski_sync: pd.DataFrame | None = None) -> pd.DataFrame:
    """Not rule breaks, but things the scheduling meeting should see.

    `ski_sync` (skisync.build) adds half days where Salesforce has more ski lessons booked than the
    ski sheet shows; it is worked out here when not given.
    """
    act = active(events)
    rows = []
    for ev in act.to_dict("records"):
        reason = ""
        if "NOT STAFFED" in ev["notes"]:
            reason = ("Lesson with no instructor on the ski schedule" if ev["source"] == "ski_schedule"
                      else "Marked “Not Staffed” on the calendar")
        elif "TBD" in ev["notes"]:
            reason = ev["notes"]
        elif pd.notna(ev["spots_remaining"]) and ev["spots_remaining"] < 0:
            reason = f"Overbooked by {int(-ev['spots_remaining'])} in Salesforce"
        elif (ev["source"] == "portal" and pd.notna(ev["staff_expected"]) and pd.notna(ev["staff_assigned"])
              and ev["staff_assigned"] < ev["staff_expected"]):
            reason = f"{int(ev['staff_assigned'])} of {int(ev['staff_expected'])} expected staff assigned"
        if reason:
            rows.append({"event_id": ev["event_id"], "date": ev["start"].date(), "title": ev["title"], "reason": reason})
    rows += skisync.attention(skisync.build(events) if ski_sync is None else ski_sync, events)
    out = pd.DataFrame(rows, columns=["event_id", "date", "title", "reason"])
    return out.sort_values("date", kind="stable").reset_index(drop=True) if not out.empty else out


# ---------------------------------------------------------------------------
# Who needs to know
# ---------------------------------------------------------------------------
_ROLE_TEAMS = {
    "instructor": "{dept} instructors",
    "group facilitator": "Group facilitators",
    "program specialist": "{dept} program specialists",
    "intern": "Interns",
    "volunteer": "Volunteer coordinator",
    "manager": "{dept} managers",
}


def who_needs_to_know(ev, staff: pd.DataFrame | None = None) -> list[str]:
    """Departments and teams a change to this event touches."""
    teams = [f"{ev['department']} (owner)"]
    if staff is not None and len(ev["staff"]):
        for p in staff[staff["staff_id"].isin(ev["staff"])].to_dict("records"):
            teams.append(_ROLE_TEAMS.get(p["role"], "{dept} staff").format(dept=p["department"]))
    codes = codes_of(ev)
    if set(codes) & set(C.BLOCK_CAP_CODES):
        teams.append("Recreation managers")
    if "SKI" in codes or ev["department"] in ("Ski & Snowboard", "Competition") \
            or ev["location"] == "McGrath Mountain Center":
        teams.append("Ski & Snowboard team")
    if ev["event_type"] in C.GROUP_EVENT_TYPES or ev["group_name"]:
        teams.append("Group reservations")
    if ev["event_type"] in ("overnight group", "lodge stay") or any(r.startswith("Lodge") for r in ev["rooms"]):
        teams.append("Lodge")
    if ev["event_type"] in ("overnight group", "GF shift"):
        teams.append("Group facilitators")
    if ev["vehicles"]:
        teams.append("Vehicle schedule (and the printed copy)")
    if ev["equipment"]:
        teams.append("Equipment")
    return list(dict.fromkeys(teams))


# ---------------------------------------------------------------------------
# Find availability
# ---------------------------------------------------------------------------
CANDIDATE_ID = "__candidate__"


def candidate_blocks(code: str, booking_type: str) -> list[dict]:
    """Blocks a booking of this type could use (evening blocks only for overnight groups)."""
    out = []
    for b in C.BLOCK_SETS[C.PROGRAMS[code]["blocks"]]:
        if b["kind"] == "lunch":
            continue
        if b["kind"] in ("overnight_only", "overnight_by_request") and booking_type != "overnight group":
            continue
        out.append(b)
    return out


def staff_needed(group_size: int, support_level: str) -> int:
    return max(1, math.ceil(group_size / C.SUPPORT_RATIO[support_level]))


def staff_pool(staff: pd.DataFrame, code: str, booking_type: str) -> pd.DataFrame:
    roles, depts = C.STAFF_POOLS[code]
    mask = staff["role"].isin(roles) & staff["department"].isin(depts)
    if booking_type == "overnight group":
        x_roles, x_depts = C.OVERNIGHT_EXTRA_POOL
        mask |= staff["role"].isin(x_roles) & staff["department"].isin(x_depts)
    return staff[mask]


def free_staff(candidate: dict, people_by_id: dict[str, list[dict]], pool: pd.DataFrame,
               week_hours: dict[str, float], week_days: dict[str, set]) -> list[str]:
    """Qualified people who could take this booking without breaking a staff rule.

    `people_by_id` maps staff_id -> that day's events for the person. Each person goes through _left_out, the
    checks why_not also says in words.
    """
    pad_s, pad_e = padded_window(candidate)
    need_h = (pad_e - pad_s).total_seconds() / 3600
    d = candidate["start"].date()
    min_off = min_days_off()
    free = []
    for person in (pool.to_dict("records") if isinstance(pool, pd.DataFrame) else pool):
        sid = person["staff_id"]
        if not _left_out(candidate, person, people_by_id.get(sid, []), week_hours.get(sid, 0.0),
                         week_days.get(sid, set()), pad_s, pad_e, need_h, d, min_off)[0]:
            free.append(sid)
    return free


# Why free_staff leaves someone out (why_not): a code and what it is about. The words are the pages' own
# (fixes.left_out): free_staff is outside the rule results' digest, and so is everything here.
NOT_FREE_TIME_OFF, NOT_FREE_BUSY, NOT_FREE_HOURS, NOT_FREE_DAYS_OFF = "time off", "busy", "hours", "days off"


def _left_out(candidate: dict, person: dict, evs: list[dict], hours: float, days: set, pad_s, pad_e,
              need_h: float, d: date, min_off: int) -> tuple[str, object]:
    """free_staff's checks for one person, in its order: the first that leaves them out and what it is about,
    or ("", None) when none does."""
    if any(e["event_type"] == "time off" for e in evs):
        return NOT_FREE_TIME_OFF, None
    timed_evs = [e for e in evs if not e["all_day"]]
    busy = next((e for e in timed_evs if e["event_type"] not in C.SHIFT_EVENT_TYPES and staff_overlap(candidate, e)),
                None)
    if busy is not None:
        return NOT_FREE_BUSY, busy
    on_shift = any(e["event_type"] in C.SHIFT_EVENT_TYPES and e["start"] <= pad_s and e["end"] >= pad_e
                   for e in timed_evs)
    if not on_shift:
        limit = hour_limit(person)
        if limit is not None and hours + need_h > limit:
            return NOT_FREE_HOURS, limit
        if person["role"] not in C.NO_DAYS_OFF_RULE_ROLES and d not in days and len(days) >= 7 - min_off:
            return NOT_FREE_DAYS_OFF, min_off
    return "", None


def why_not(candidate: dict, person: dict, evs: list[dict], week_hours: float, week_days: set) -> tuple[str, object]:
    """Why free_staff leaves this person out of the candidate booking: (NOT_FREE_TIME_OFF, None), (NOT_FREE_BUSY,
    the booking of theirs it runs into), (NOT_FREE_HOURS, their weekly limit) or (NOT_FREE_DAYS_OFF, the days off
    a week they keep); ("", None) when it lists them. `evs` are their bookings that day, `week_hours` and
    `week_days` their hours and the days they work that week (staff_week). The very checks free_staff runs
    (_left_out), so a reason never disagrees with who it lists."""
    pad_s, pad_e = padded_window(candidate)
    return _left_out(candidate, person, evs, week_hours, week_days, pad_s, pad_e,
                     (pad_e - pad_s).total_seconds() / 3600, candidate["start"].date(), min_days_off())


def staff_week(events: pd.DataFrame, d: date) -> tuple[dict[str, list[dict]], dict[str, float], dict[str, set]]:
    """What free_staff reads for a booking on day `d`, as needs.who_is_free works it out: each person's
    bookings that day (explode_staff), and their hours and the days they work in its week (staff_daily_hours)."""
    act = active(events)
    day = act[(act["start"].dt.date <= d) & (act["end"].dt.date >= d)]
    by_person: dict[str, list[dict]] = {}
    for ev in explode_staff(day).to_dict("records") if not day.empty else []:
        by_person.setdefault(ev["staff_id"], []).append(ev)
    daily = staff_daily_hours(act)
    hours: dict[str, float] = {}
    days: dict[str, set] = {}
    if not daily.empty:
        wk = daily[daily["date"].apply(week_start) == week_start(d)]
        hours = wk.groupby("staff_id")["hours"].sum().to_dict()
        for r in wk.to_dict("records"):
            days.setdefault(r["staff_id"], set()).add(r["date"])
    return by_person, hours, days


_CANDIDATE_CHECKS = (check_no_double_booked_programs, check_bike_sharing, check_program_vs_session,
                     check_block_capacity, check_time_blocks, check_weekdays_only, check_oc_groups_by_request)


def out_of_season(program_code: str, d: date) -> str:
    """Why a program can't be booked on a day for its season, in plain words ("Challenge Course runs in Spring,
    Summer and Fall only."), or "" when it runs then. Find a time's reason, and what Booking's group schedule
    says when it leaves an activity out."""
    prog = C.PROGRAMS[program_code]
    if season_for(d) not in prog["seasons"]:
        runs = [name for name, _, _ in C.SEASONS if name in prog["seasons"]]
        when = ", ".join(runs[:-1]) + " and " + runs[-1] if len(runs) > 1 else "".join(runs)
        return f"{prog['name']} runs in {when} only."
    if prog.get("ski_season_only") and not in_ski_season(d):
        first, last = C.SKI_SEASON
        return f"{prog['name']} runs in ski season only ({first:%b} {first.day} to {last:%b} {last.day})."
    return ""


# Why a day can't be booked (closed_days): the center is closed, or (for an overnight group) the lodge is full.
CLOSED, LODGE_FULL = "Closed", "Lodge full"


def _named_day(days: dict[str, str], d: date) -> str | None:
    """What `days` (config.RED_DAYS or FULL_LODGE_DAYS: "YYYY-MM-DD" for one day, "MM-DD" for every year, -> what
    it is) calls the day `d`, or None. A real date, never a season's template day: a holiday is the calendar's."""
    for key in (d.isoformat(), f"{d:%m-%d}"):
        if key in days:
            return str(days[key])
    return None


def center_closures(events: pd.DataFrame | None) -> list[dict]:
    """Active closures that name no place: the whole center is closed then."""
    if events is None or events.empty:
        return []
    shut = active(events)
    shut = shut[(shut["event_type"] == CLOSURE) & ~shut["rooms"].apply(bool)]
    return shut.to_dict("records")


def closed_days(first: date, last: date, events: pd.DataFrame | None = None,
                booking_type: str = "") -> dict[date, tuple[str, str]]:
    """Each day from `first` to `last` nothing may be booked, with (CLOSED or LODGE_FULL, what it is): a red day
    (config.RED_DAYS, "Christmas Day"), a day a closure on the calendars that names no place covers from start to
    end (the center is closed), and for an overnight group a full-lodge day (config.FULL_LODGE_DAYS). Booking's
    group schedule and Find a time skip them and say why (closed_reason)."""
    shut = center_closures(events)
    out: dict[date, tuple[str, str]] = {}
    d = first
    while d <= last:
        start, end = pd.Timestamp(d), pd.Timestamp(d) + pd.Timedelta(days=1)
        whole = next((c for c in shut if c["start"] <= start and c["end"] >= end), None)
        red = _named_day(C.RED_DAYS, d)
        lodge = _named_day(C.FULL_LODGE_DAYS, d) if booking_type == "overnight group" else None
        if red is not None:
            out[d] = (CLOSED, red)
        elif whole is not None:
            out[d] = (CLOSED, closure_reason(whole))
        elif lodge is not None:
            out[d] = (LODGE_FULL, lodge)
        d += timedelta(days=1)
    return out


def closed_reason(kind: str, name: str) -> str:
    """A closed day's reason as Find a time writes it, a sentence: "Closed: Christmas Day" with its full stop."""
    name = str(name or "").strip().rstrip(".")
    return f"{kind}: {name}." if name else f"{kind}."


def find_availability(events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame,
                      start_date: date, end_date: date, program_code: str, group_size: int,
                      support_level: str, booking_type: str = "day group") -> pd.DataFrame:
    """Every candidate block in the range, marked Open, Request only or Blocked, with reasons.

    All candidate blocks are checked in one pass: blocks never overlap each other,
    so adding them together gives the same answers as adding them one at a time.
    Where the program is sold as Portal offerings, a block with enough spots left
    is open to join; one without enough spots is blocked. A closed day (closed_days) and a block the center
    or the program's room is closed for are blocked, and the closure is the whole reason.
    """
    prog = C.PROGRAMS[program_code]
    first, last = pd.Timestamp(start_date), pd.Timestamp(end_date) + pd.Timedelta(days=1)
    act = active(events)
    act = act[(act["start"] < last) & (act["end"] > first)]
    closed = closed_days(start_date, end_date, act, booking_type)
    shut = center_closures(act)
    closures = {c["event_id"]: c for c in act[act["event_type"] == CLOSURE].to_dict("records")}
    daily = staff_daily_hours(events)
    if not daily.empty:
        daily["week_start"] = daily["date"].apply(week_start)
    needed = staff_needed(group_size, support_level)
    pool = staff_pool(staff, program_code, booking_type)
    dept = "Groups & Military" if booking_type == "overnight group" else C.PROGRAM_DEPARTMENTS.get(program_code, C.UNASSIGNED)

    cands: list[dict] = []
    d = start_date
    while d <= end_date:
        for b in candidate_blocks(program_code, booking_type):
            cands.append({
                "event_id": f"{CANDIDATE_ID}{d:%Y%m%d}{b['start']:%H%M}", "source": "candidate",
                "title": f"New {prog['name']} {booking_type}", "department": dept, "event_type": booking_type,
                "program": prog["name"], "program_code": program_code,
                "start": pd.Timestamp(datetime.combine(d, b["start"])), "end": pd.Timestamp(datetime.combine(d, b["end"])),
                "all_day": False, "buffer_before_min": prog["before"], "buffer_after_min": prog["after"],
                "location": prog["location"], "rooms": [prog["room"]] if prog["room"] else [], "vehicles": [],
                "equipment": [prog["equipment"]] if prog["equipment"] else [], "staff": [],
                "group_name": "New booking", "status": "confirmed", "manager_approved": False,
                "parse_confidence": "high", "spots_remaining": float("nan"), "staff_expected": float("nan"),
                "staff_assigned": float("nan"), "notes": "", "calendar": "", "updated_at": pd.Timestamp.max,
                "_block": b["label"],
            })
        d += timedelta(days=1)
    if not cands:
        return pd.DataFrame(columns=["date", "day", "block", "start", "end", "status", "staff_free",
                                     "staff_needed", "portal_spots", "reasons"])
    cand_df = pd.DataFrame(cands)
    trial = pd.concat([act, cand_df.drop(columns=["_block"])], ignore_index=True)
    trial["all_day"] = trial["all_day"].astype(bool)
    trial["manager_approved"] = trial["manager_approved"].astype(bool)

    # Rule hits per candidate, with the other events involved.
    hits: dict[str, list[tuple[Violation, set[str]]]] = {c["event_id"]: [] for c in cands}
    found = [v for check in _CANDIDATE_CHECKS for v in check(trial)]
    found += [v for check in (check_room_double_booking, check_room_closed, check_horse_double_booking)
              for v in check(trial, resources)]
    found = apply_rule_settings(found)  # a rule turned off on Conflicts > Rules doesn't block a block
    for v in found:
        for eid in v.event_ids:
            if eid in hits:
                hits[eid].append((v, set(v.event_ids) - {eid}))

    keep = ["staff_id", "event_type", "start", "end", "all_day", "buffer_before_min", "buffer_after_min"]
    people = explode_staff(act)[keep]
    people_by_day: dict[date, dict[str, list[dict]]] = {}
    pool_rows = pool.to_dict("records")
    portal = act[(act["source"] == "portal") & act["program_code"].str.split("/").apply(lambda cs: program_code in cs)]
    rows = []
    for cand in cands:
        cid, start, end, d = cand["event_id"], cand["start"], cand["end"], cand["start"].date()
        reasons, request_reasons, notes, shut_rooms = [], [], [], []
        if season := out_of_season(program_code, d):
            reasons.append(season)
        offers = portal[(portal["start"] < end) & (portal["end"] > start)]
        known = offers["spots_remaining"].dropna()
        spots = int(known.clip(lower=0).sum()) if not known.empty else None
        joinable = spots is not None and spots >= group_size
        offer_ids = set(offers["event_id"])
        for v, others in hits[cid]:
            if joinable and others and others <= offer_ids:
                continue  # the clash is the offering itself, which has room to join
            text = v.message.replace(f"“{cand['title']}”", "This booking")
            if v.rule_id == "room_closed":
                why = next((closure_reason(closures[e], v.subject) for e in sorted(others) if e in closures), "")
                shut_rooms.append(f"{v.subject} is closed then{f': {why}' if why else ''}.")
                continue
            if v.rule_id in RESOURCE_RULES:
                text = f"{v.subject} is already booked then."
            if v.severity == "check":
                notes.append(text)
            else:
                (request_reasons if v.request_only else reasons).append(text)
        if prog.get("groups_by_request") and booking_type in C.GROUP_EVENT_TYPES:
            request_reasons = ["Outdoor Climbing for groups is by request only."]
        if spots is not None:
            if joinable:
                notes.insert(0, f"Joins the Salesforce offering here ({_spots(spots)} left).")
            else:
                reasons.append(f"Only {_spots(spots)} left in the Salesforce offerings for this block." if spots
                               else "No spots left in the Salesforce offerings for this block.")
        # Staffing.
        if pool.empty:
            free = []
            notes.append("No qualified staff on the shared calendars to check.")
        else:
            wk = daily[daily["week_start"] == week_start(d)] if not daily.empty else daily
            week_hours = wk.groupby("staff_id")["hours"].sum().to_dict() if not wk.empty else {}
            week_days = wk.groupby("staff_id")["date"].apply(set).to_dict() if not wk.empty else {}
            if d not in people_by_day:
                day_people = people[(people["start"] < pd.Timestamp(d) + pd.Timedelta(days=1))
                                    & (people["end"] > pd.Timestamp(d))]
                people_by_day[d] = {sid: g.to_dict("records") for sid, g in day_people.groupby("staff_id")}
            free = free_staff(cand, people_by_day[d], pool_rows, week_hours, week_days)
            if len(free) < needed:
                have = f"Only {len(free)} qualified staff free" if free else "No qualified staff free"
                reasons.append(f"{have}; this booking needs {needed} (support level {support_level}, "
                               f"{group_size} participant{'' if group_size == 1 else 's'}).")
        # Closed is closed: the closure is the whole reason, whatever else the block has.
        whole = closed.get(d)
        part = next((c for c in shut if overlaps(c["start"], c["end"], start, end)), None)
        if whole is not None:
            reasons = [closed_reason(*whole)]
        elif part is not None:
            reasons = [closed_reason(CLOSED, closure_reason(part))]
        elif shut_rooms:
            reasons = shut_rooms
        status = "Blocked" if reasons else ("Request only" if request_reasons else "Open")
        rows.append({
            "date": d, "day": f"{d:%a}", "block": cand["_block"], "start": start, "end": end, "status": status,
            "staff_free": len(free), "staff_needed": needed, "portal_spots": spots,
            "reasons": " ".join(dict.fromkeys(reasons or request_reasons or notes)),
        })
    return pd.DataFrame(rows)
