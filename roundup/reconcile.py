"""Salesforce bookings against the Adventure Schedule, both ways.

Recreation sells its classes and sessions in Salesforce and staffs them on the Adventure Schedule
Outlook calendar. When the two drift apart, either people are signed up for something nobody has
planned staff for, or staff are planned for something nobody can sign up for. This finds both:

- **In Salesforce, not on the calendar**: an offering for a Recreation program with no Adventure
  Schedule entry for the same program within 30 minutes of its start (rules.same_booking). One with
  sign-ups is the urgent kind: people are coming and no one is staffed.
- **On the calendar, not in Salesforce**: an Adventure Schedule *session* with no Salesforce offering.
  Day groups and individual lessons are booked other ways (group reservations, the lesson request
  form), so they aren't expected in Salesforce and aren't listed.

Only days both sources cover are compared. Read-only: the fix is made in Salesforce or Outlook, and
each row links to its record. Ski lessons are matched separately, by totals (skisync).

`compare()` lists every class compared, the ones that agree and the ones whose times differ too, for a program's
"Does it match?" tab (views/match_view.py); NEXT_STEP says each difference's next step in words.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

import pandas as pd

from . import config as C
from . import rules

COLUMNS = ["kind", "date", "start", "event_id", "title", "program", "booked", "message", "fix"]
SF_ONLY = "In Salesforce, not on the Adventure Schedule"
CAL_ONLY = "On the Adventure Schedule, not in Salesforce"
CALENDAR = "Adventure Schedule"
CHECKED_TYPES = ("session",)  # calendar entries that should have a Salesforce offering


def _rec_codes(ev) -> list[str]:
    return [c for c in rules.codes_of(ev) if c in C.BLOCK_CAP_CODES]


def salesforce_side(events: pd.DataFrame) -> pd.DataFrame:
    act = rules.active(events)
    sf = act[act["source"] == "portal"]
    return sf[sf.apply(lambda r: bool(_rec_codes(r)), axis=1)] if not sf.empty else sf


def calendar_side(events: pd.DataFrame) -> pd.DataFrame:
    act = rules.active(events)
    cal = act[(act["source"] == "outlook") & act["calendar"].str.contains(CALENDAR, regex=False)
              & ~act["all_day"]]
    return cal[cal.apply(lambda r: bool(_rec_codes(r)), axis=1)] if not cal.empty else cal


def _program_name(ev) -> str:
    codes = _rec_codes(ev)
    return C.PROGRAMS[codes[0]]["name"] if codes else ""


def build(events: pd.DataFrame, window: tuple[date | None, date | None] = (None, None)) -> pd.DataFrame:
    """Every mismatch, earliest first. `window` limits the days compared (both ends included)."""
    sf, cal = salesforce_side(events), calendar_side(events)
    if sf.empty or cal.empty:
        return pd.DataFrame(columns=COLUMNS)
    # Compare only the days both sides cover.
    first = max(sf["start"].min().date(), cal["start"].min().date())
    last = min(sf["start"].max().date(), cal["start"].max().date())
    if window[0]:
        first = max(first, window[0])
    if window[1]:
        last = min(last, window[1])
    by_day: dict[date, list[dict]] = defaultdict(list)
    for ev in cal.to_dict("records"):
        by_day[ev["start"].date()].append(ev)
    sf_by_day: dict[date, list[dict]] = defaultdict(list)
    for ev in sf.to_dict("records"):
        sf_by_day[ev["start"].date()].append(ev)

    rows = []
    for ev in sf.to_dict("records"):
        d = ev["start"].date()
        if not (first <= d <= last) or any(rules.same_booking(ev, c) for c in by_day[d]):
            continue
        booked = int(ev["booked"]) if pd.notna(ev["booked"]) else 0
        who = (f"{booked} signed up and no one is planned to staff it" if booked
               else "No sign-ups yet, and nothing on the calendar")
        rows.append({"kind": SF_ONLY, "date": d, "start": ev["start"], "event_id": ev["event_id"],
                     "title": ev["title"], "program": _program_name(ev), "booked": booked,
                     "message": f"{who}.",
                     "fix": ("Add it to the Adventure Schedule with staff, or cancel the offering in Salesforce."
                             if booked else "Add it to the Adventure Schedule, or close the offering in Salesforce.")})
    for ev in cal.to_dict("records"):
        d = ev["start"].date()
        if ev["event_type"] not in CHECKED_TYPES or not (first <= d <= last):
            continue
        if any(rules.same_booking(ev, s) for s in sf_by_day[d]):
            continue
        rows.append({"kind": CAL_ONLY, "date": d, "start": ev["start"], "event_id": ev["event_id"],
                     "title": ev["title"], "program": _program_name(ev), "booked": None,
                     "message": "Staff are planned, but there's no offering in Salesforce for people to sign up.",
                     "fix": "Create the offering in Salesforce, or take it off the calendar if it isn't running."})
    out = pd.DataFrame(rows, columns=COLUMNS)
    if out.empty:
        return out
    # People signed up with no staff first, then by day.
    out["_rank"] = out.apply(lambda r: 0 if r["kind"] == SF_ONLY and r["booked"] else 1, axis=1)
    return out.sort_values(["_rank", "start"], kind="stable").drop(columns="_rank").reset_index(drop=True)


# "Does it match?" (views/match_view.py): every class compared, the ones that agree too, each difference with its next
# step in words. Roundup only reads both systems: the next step says who changes what.
TIMES_DIFFER = "times differ"
SAME = "same"
STATUS_WORDS = {TIMES_DIFFER: "Times differ", CAL_ONLY: "Only on the calendar", SF_ONLY: "Only in Salesforce",
                SAME: "Same"}
NEXT_STEP = {TIMES_DIFFER: "Ask Salesforce's admin",
             CAL_ONLY: "check with Group reservations",
             SF_ONLY: "add it to the calendar"}
COMPARE_COLUMNS = ["status", "date", "start", "sf_start", "sf_end", "cal_start", "cal_end", "event_id", "sf_event_id",
                   "cal_event_id", "title", "program", "booked", "cals"]


def _cals(*evs) -> tuple[str, ...]:
    """The program calendars a pair is on (either side's), for a program's own list."""
    out: list[str] = []
    for ev in evs:
        if ev is not None:
            out += [c for c in (ev.get("cals") or ()) if c not in out]
    return tuple(out)


def compare(events: pd.DataFrame, window: tuple[date | None, date | None] = (None, None)) -> pd.DataFrame:
    """Every Recreation and Adventure class compared, on the days both sides cover inside `window`: each Salesforce
    offering with its Adventure Schedule entry ("same" or "times differ"; rules.same_booking pairs them within 30
    minutes of each other), and what is on one side only (build's two kinds). Soonest first. The row's event_id is
    the calendar's entry when there is one (it says who staffs it), else the offering."""
    sf, cal = salesforce_side(events), calendar_side(events)
    if sf.empty or cal.empty:
        return pd.DataFrame(columns=COMPARE_COLUMNS)
    first = max(sf["start"].min().date(), cal["start"].min().date())
    last = min(sf["start"].max().date(), cal["start"].max().date())
    if window[0]:
        first = max(first, window[0])
    if window[1]:
        last = min(last, window[1])
    cal_by_day: dict[date, list[dict]] = defaultdict(list)
    for ev in cal.to_dict("records"):
        cal_by_day[ev["start"].date()].append(ev)
    used: set[str] = set()
    rows = []
    for s in sorted(sf.to_dict("records"), key=lambda e: e["start"]):
        d = s["start"].date()
        if not (first <= d <= last):
            continue
        # Two offerings sold for one session both pair with it (as build matches them): an unpaired entry first.
        near = [c for c in cal_by_day[d] if rules.same_booking(s, c)]
        c = min(near, key=lambda c: (c["event_id"] in used, abs((c["start"] - s["start"]).total_seconds()))) \
            if near else None
        booked = int(s["booked"]) if pd.notna(s.get("booked")) else 0
        if c is None:
            rows.append({"status": SF_ONLY, "date": d, "start": s["start"], "sf_start": s["start"], "sf_end": s["end"],
                         "cal_start": pd.NaT, "cal_end": pd.NaT, "event_id": s["event_id"],
                         "sf_event_id": s["event_id"], "cal_event_id": "", "title": s["title"],
                         "program": _program_name(s), "booked": booked, "cals": _cals(s)})
            continue
        used.add(c["event_id"])
        same = (s["start"], s["end"]) == (c["start"], c["end"])
        rows.append({"status": SAME if same else TIMES_DIFFER, "date": d, "start": min(s["start"], c["start"]),
                     "sf_start": s["start"], "sf_end": s["end"], "cal_start": c["start"], "cal_end": c["end"],
                     "event_id": c["event_id"], "sf_event_id": s["event_id"], "cal_event_id": c["event_id"],
                     "title": c["title"], "program": _program_name(c), "booked": booked, "cals": _cals(c, s)})
    for c in cal.to_dict("records"):
        d = c["start"].date()
        if c["event_id"] in used or c["event_type"] not in CHECKED_TYPES or not (first <= d <= last):
            continue
        rows.append({"status": CAL_ONLY, "date": d, "start": c["start"], "sf_start": pd.NaT, "sf_end": pd.NaT,
                     "cal_start": c["start"], "cal_end": c["end"], "event_id": c["event_id"], "sf_event_id": "",
                     "cal_event_id": c["event_id"], "title": c["title"], "program": _program_name(c),
                     "booked": None, "cals": _cals(c)})
    out = pd.DataFrame(rows, columns=COMPARE_COLUMNS)
    return out.sort_values(["start", "title"], kind="stable").reset_index(drop=True) if not out.empty else out


def summary(found: pd.DataFrame) -> dict[str, int]:
    if found.empty:
        return {"sf_only": 0, "sf_only_booked": 0, "cal_only": 0}
    sf = found[found["kind"] == SF_ONLY]
    return {"sf_only": len(sf), "sf_only_booked": int((sf["booked"].fillna(0) > 0).sum()),
            "cal_only": int((found["kind"] == CAL_ONLY).sum())}
