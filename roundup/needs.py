"""Open needs: what still needs an instructor, staff, volunteers or a horse, and who could help.

Staff asked to "spot unstaffed programs and offer help" ("sled hockey is still red") and to re-staff
fast when someone calls out. Everything here is worked out from what's already loaded:

- **Needs an instructor**: a ski lesson on the ski sheet with no instructor.
- **Needs staff**: an Outlook entry in the red "Not Staffed" category, or a Salesforce offering with
  fewer staff assigned than expected.
- **Needs volunteers**: a note line asking for people ("Volunteers: 2 needed", "Interns/Volunteer: 1
  more needed"), as on the Equestrian sheet and the Adventure Schedule.
- **Needs a horse**: an Equestrian lesson with more riders than horses assigned.

Volunteers are counted, never named. Riders are a number.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

import pandas as pd

from . import config as C
from . import people, rules

KINDS = {
    "instructor": {"icon": "teach", "one": "needs an instructor", "many": "need an instructor",
                   "head": "Needs an instructor"},
    "staff": {"icon": "staff", "one": "needs staff", "many": "need staff", "head": "Needs staff"},
    "horse": {"icon": "horse", "one": "needs a horse", "many": "need a horse", "head": "Needs a horse"},
    "volunteers": {"icon": "volunteer", "one": "needs volunteers", "many": "need volunteers", "head": "Needs volunteers"},
}
COLUMNS = ["event_id", "date", "start", "end", "kind", "count", "title", "department", "calendar", "detail",
           "program_code"]


def _volunteers_needed(notes: str) -> int:
    helpers = people.note_value(notes or "", people._HELPERS_HEAD_RE)
    found = people._NEEDED_RE.search(helpers)
    return int(found.group(1)) if found else 0


def needs_of(ev) -> list[tuple[str, int, str]]:
    """(kind, how many, plain detail) for one event; [] when it has everything it needs."""
    from .planning import DECLINED_VOL_TAG, UNCOVERED_TAG, VOL_ADDED_TAG
    out = []
    notes = ev.get("notes") or ""
    tags = [str(t) for t in (ev.get("tags") if isinstance(ev.get("tags"), (list, tuple)) else [])]
    if "NOT STAFFED" in notes:
        if ev["source"] == "ski_schedule":
            out.append(("instructor", 1, "No instructor on the ski sheet"))
        elif ev["source"] == "equestrian_schedule":
            out.append(("instructor", 1, "Booked, with no instructor on the session sheet"))
        elif ev["source"] == "roundup":
            draft = "draft" in (ev.get("tags") or [])
            out.append(("staff", 1, "A duty planned in Roundup with nobody on it yet" + (" (draft)" if draft else "")))
        else:
            out.append(("staff", 1, "In the red “Not Staffed” category on the calendar"))
    elif UNCOVERED_TAG in tags:
        # The one person on it said in Roundup they can't make it.
        kind = "instructor" if ev.get("event_type") in C.PROGRAM_EVENT_TYPES else "staff"
        out.append((kind, 1, "The person on it can't make it (said so in Roundup)"))
    elif (ev["source"] == "portal" and pd.notna(ev.get("staff_expected")) and pd.notna(ev.get("staff_assigned"))
          and ev["staff_assigned"] < ev["staff_expected"]):
        short = int(ev["staff_expected"] - ev["staff_assigned"])
        out.append(("staff", short, f"{int(ev['staff_assigned'])} of {int(ev['staff_expected'])} expected staff "
                                    "assigned in Salesforce"))
    # A volunteer who can't make it leaves a spot to fill again; one who picked a spot up in Roundup fills it.
    vols = max(0, _volunteers_needed(notes) + sum(t.startswith(DECLINED_VOL_TAG + ":") for t in tags)
               - sum(t.startswith(VOL_ADDED_TAG + ":") for t in tags))
    if vols:
        out.append(("volunteers", vols, f"{vols} more volunteer{'s' if vols != 1 else ''} needed"))
    if ev["source"] == "equestrian_schedule" and pd.notna(ev.get("booked")):
        riders, horses = int(ev["booked"]), len(ev.get("equipment") or [])
        if riders > horses:
            short = riders - horses
            out.append(("horse", short, f"{riders} rider{'s' if riders != 1 else ''}, "
                                        f"{horses} horse{'s' if horses != 1 else ''} assigned"))
    return out


def open_needs(events: pd.DataFrame, first: date | None = None, last: date | None = None) -> pd.DataFrame:
    """Every open need in the range (both ends included), soonest first."""
    act = rules.active(events)
    if first is not None:
        act = act[act["start"].dt.date >= first]
    if last is not None:
        act = act[act["start"].dt.date <= last]
    rows = []
    for ev in act.to_dict("records"):
        for kind, n, detail in needs_of(ev):
            rows.append({"event_id": ev["event_id"], "date": ev["start"].date(), "start": ev["start"],
                         "end": ev["end"], "kind": kind, "count": n, "title": ev["title"],
                         "department": ev["department"], "calendar": ev.get("calendar", ""), "detail": detail,
                         "program_code": ev.get("program_code", "")})
    out = pd.DataFrame(rows, columns=COLUMNS)
    order = {k: i for i, k in enumerate(KINDS)}
    if out.empty:
        return out
    return (out.assign(_k=out["kind"].map(order)).sort_values(["start", "_k", "title"], kind="stable")
            .drop(columns="_k").reset_index(drop=True))


def counts(needs: pd.DataFrame) -> dict[str, int]:
    """Events per kind of need (an event short two volunteers counts once)."""
    if needs.empty:
        return {k: 0 for k in KINDS}
    return {k: int(needs.loc[needs["kind"] == k, "event_id"].nunique()) for k in KINDS}


def phrase(kind: str, n: int) -> str:
    """'1 needs an instructor', '3 need volunteers'."""
    k = KINDS[kind]
    return f"{n} {k['one'] if n == 1 else k['many']}"


# ---------------------------------------------------------------------------
# Who's free
# ---------------------------------------------------------------------------
FREE_COLUMNS = ["staff_id", "name", "role", "department", "status", "usual", "hours_this_week", "before", "after"]
AT_WORK = "At work and free"
BETWEEN = "Working today, free then (adds hours)"
OFF_SHIFT = "Not working today (adds hours)"
STATUS_ORDER = {AT_WORK: 0, BETWEEN: 1, OFF_SHIFT: 2}
# Against the weekly hours kept in Roundup (planning.py); blank when the person has none on file.
USUAL_YES = "Usually works then"
USUAL_NO = "Outside their weekly hours"
USUAL_ORDER = {USUAL_YES: 0, "": 1, USUAL_NO: 2}


def _pool(staff: pd.DataFrame, code: str = "") -> pd.DataFrame:
    """Staff who can teach the program. Volunteers are never listed by name: the volunteer team finds
    volunteer cover through HandsOn Connect."""
    pool = rules.staff_pool(staff, code, "day group") if code and code in C.STAFF_POOLS else staff
    return pool[pool["role"] != "volunteer"]


def who_is_free(events: pd.DataFrame, staff: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp,
                code: str = "", plans=None) -> pd.DataFrame:
    """Qualified people who could take start–end without breaking a staff rule.

    People already at work (on a shift that covers the time) come first: asking them costs no extra
    hours. Then people who aren't scheduled, if the hours and days-off rules allow it. Each row says
    what the person has just before and just after, so the call is easy to make.

    With Roundup's `plans` (planning.Plans), people on approved time off are left out, and the weekly
    hours on file say who usually works then (they come first within each group).
    """
    if staff is None or staff.empty:
        return pd.DataFrame(columns=FREE_COLUMNS)
    d = start.date()
    act = rules.active(events)
    day = act[(act["start"].dt.date <= d) & (act["end"].dt.date >= d)]
    by_person: dict[str, list[dict]] = defaultdict(list)
    for ev in rules.explode_staff(day).to_dict("records") if not day.empty else []:
        by_person[ev["staff_id"]].append(ev)
    daily = rules.staff_daily_hours(act)
    week = rules.week_start(d)
    hours: dict[str, float] = {}
    days: dict[str, set] = defaultdict(set)
    if not daily.empty:
        wk = daily[daily["date"].apply(rules.week_start) == week]
        hours = wk.groupby("staff_id")["hours"].sum().to_dict()
        for r in wk.to_dict("records"):
            days[r["staff_id"]].add(r["date"])
    cand = {"event_id": rules.CANDIDATE_ID, "source": "candidate", "start": start, "end": end,
            "buffer_before_min": 0, "buffer_after_min": 0, "event_type": "day group", "all_day": False,
            "title": "", "staff": [], "group_name": ""}
    pool = _pool(staff, code)
    free = set(rules.free_staff(cand, by_person, pool, hours, days))
    rows = []
    for p in pool[pool["staff_id"].isin(free)].to_dict("records"):
        usual = ""
        if plans is not None:
            from . import planning
            ok = planning.available(plans, p["staff_id"], start, end)
            if planning.time_off(plans, p["staff_id"], d) and not ok:
                continue
            usual = USUAL_YES if ok else (USUAL_NO if ok is False else "")
        evs = sorted((e for e in by_person.get(p["staff_id"], []) if not e["all_day"]), key=lambda e: e["start"])
        on_shift = any(e["event_type"] in C.SHIFT_EVENT_TYPES and e["start"] <= start and e["end"] >= end for e in evs)
        before = [e for e in evs if e["end"] <= start and e["event_type"] not in C.SHIFT_EVENT_TYPES]
        after = [e for e in evs if e["start"] >= end and e["event_type"] not in C.SHIFT_EVENT_TYPES]
        rows.append({"staff_id": p["staff_id"], "name": p["name"], "role": p["role"], "department": p["department"],
                     "status": AT_WORK if on_shift else (BETWEEN if evs else OFF_SHIFT), "usual": usual,
                     "hours_this_week": round(hours.get(p["staff_id"], 0.0), 1),
                     "before": (f"{before[-1]['title']} until {rules.fmt_time(before[-1]['end'])}" if before else ""),
                     "after": (f"{after[0]['title']} at {rules.fmt_time(after[0]['start'])}" if after else "")})
    out = pd.DataFrame(rows, columns=FREE_COLUMNS)
    if out.empty:
        return out
    return (out.assign(_s=out["status"].map(STATUS_ORDER), _u=out["usual"].map(USUAL_ORDER))
            .sort_values(["_s", "_u", "hours_this_week", "name"]).drop(columns=["_s", "_u"]).reset_index(drop=True))
