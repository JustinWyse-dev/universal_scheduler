"""GoMeddo schedule import: set up a season of blocks, or clone a week, as a file for GoMeddo.

Two formats (setting `GOMEDDO_IMPORT_FORMAT`):

- **"a", GoMeddo's own schedule CSV** (preferred: it runs through GoMeddo's own import). Its exact
  columns are TO CONFIRM with the Salesforce admin; `FORMAT_A` is the shape shown so far (date,
  start and program, plus end, resource, capacity, title and an external ID).
- **"b", a raw `B25__Reservation__c` import:** title, resource ID and local start and end. Roundup never
  writes `B25__Start_Date__c`, `B25__End_Date__c`, `B25__Local_Start_Time__c` or
  `B25__Local_End_Time__c`: GoMeddo sets those itself.

Each block has a Roundup key, so importing the same file again can update rather than duplicate (in
format "b" that needs an external ID field, TO CONFIRM). A block that overlaps another booking on the
same resource stops the file; one already in GoMeddo exactly as planned is left out.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import pandas as pd

from .. import config as C
from .common import STOP, WARN, Built, Problem, is_sf_id, template_problems

FORMAT_A = ["Date", "Start Time", "End Time", "Program", "Resource", "Capacity", "Title", "External ID"]
FORMAT_B = ["B25__Title__c", "B25__Resource__c", "B25__StartLocal__c", "B25__EndLocal__c", "Roundup_Key__c"]
NEVER_WRITE = ("B25__Start_Date__c", "B25__End_Date__c", "B25__Local_Start_Time__c", "B25__Local_End_Time__c")
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


@dataclass
class Block:
    resource_id: str
    resource: str
    title: str
    program: str
    start: datetime
    end: datetime
    capacity: int | None = None


def resources(records: list[dict]) -> pd.DataFrame:
    rows = [{"id": r["Id"], "name": r.get("Name", ""), "type": (r.get("B25__Resource_Type__r") or {}).get("Name", ""),
             "capacity": r.get("B25__Capacity__c")} for r in records]
    return pd.DataFrame(rows, columns=["id", "name", "type", "capacity"])


def reservations(records: list[dict]) -> pd.DataFrame:
    """Existing bookings by resource, local time (only what the overlap check needs)."""
    rows = []
    for r in records:
        start, end = r.get("B25__StartLocal__c"), r.get("B25__EndLocal__c")
        if not start or not end or not r.get("B25__Resource__c"):
            continue
        rows.append({"id": r["Id"], "resource_id": r["B25__Resource__c"], "title": r.get("B25__Title__c", ""),
                     "start": pd.Timestamp(start), "end": pd.Timestamp(end),
                     "status": (r.get("B25__Status__r") or {}).get("Name", "")})
    return pd.DataFrame(rows, columns=["id", "resource_id", "title", "start", "end", "status"])


def season(resource_id: str, resource: str, title: str, program: str, weekdays: list[int], start: time, end: time,
           first: date, last: date, blackout: set[date], capacity: int | None = None) -> list[Block]:
    """A block on each chosen weekday from first to last, skipping blackout days."""
    out, d = [], first
    while d <= last:
        if d.weekday() in weekdays and d not in blackout:
            out.append(Block(resource_id, resource, title, program, datetime.combine(d, start),
                             datetime.combine(d, end), capacity))
        d += timedelta(days=1)
    return out


def clone_week(existing: pd.DataFrame, names: dict[str, str], resource_ids: list[str], week_of: date,
               first: date, last: date, blackout: set[date], program: str = "") -> list[Block]:
    """Every booking on these resources in the week of `week_of`, repeated each week from first to last
    on the same weekday and time, skipping blackout days."""
    monday = week_of - timedelta(days=week_of.weekday())
    src = existing[existing["resource_id"].isin(resource_ids)
                   & (existing["start"].dt.date >= monday) & (existing["start"].dt.date <= monday + timedelta(days=6))]
    out = []
    for r in src.to_dict("records"):
        d = first + timedelta(days=(r["start"].weekday() - first.weekday()) % 7)
        while d <= last:
            if d not in blackout:
                out.append(Block(r["resource_id"], names.get(r["resource_id"], r["resource_id"]),
                                 generic_title(r["title"]), program,
                                 datetime.combine(d, r["start"].time()), datetime.combine(d, r["end"].time())))
            d += timedelta(days=7)
    return sorted(out, key=lambda b: (b.start, b.resource))


def generic_title(title: str) -> str:
    """A cloned block is an open slot: drop the rider's initials ("Private lesson · J.W." -> "Private lesson")."""
    return str(title).split("·")[0].strip() or "Open block"


def key(b: Block) -> str:
    return f"RU-GM-{b.resource_id[-6:]}-{b.start:%Y%m%d%H%M}"


def build(blocks: list[Block], fmt: str, resource_list: pd.DataFrame, existing: pd.DataFrame,
          sources: dict[str, str]) -> Built:
    built = Built("gomeddo", "GoMeddo schedule import", pd.DataFrame(), sources)
    columns = FORMAT_A if fmt == "a" else FORMAT_B
    if fmt == "a":
        built.notes.append("Format a, GoMeddo's own schedule CSV. Its exact columns are TO CONFIRM with the "
                           "Salesforce admin before the first upload.")
    else:
        built.notes.append("Format b, a raw reservation import. Roundup_Key__c needs an external ID field in "
                           "Salesforce (TO CONFIRM); without it, importing twice makes duplicates.")
    caps = dict(zip(resource_list["id"], resource_list["capacity"])) if not resource_list.empty else {}
    known = set(resource_list["id"]) if not resource_list.empty else set()
    rows, skipped = [], 0
    for b in blocks:
        n = len(rows) + 1
        same = existing[existing["resource_id"] == b.resource_id] if not existing.empty else existing
        if not same.empty:
            exact = same[(same["start"] == pd.Timestamp(b.start)) & (same["end"] == pd.Timestamp(b.end))]
            if not exact.empty:
                skipped += 1
                continue
            hit = same[(same["start"] < pd.Timestamp(b.end)) & (same["end"] > pd.Timestamp(b.start))]
            for h in hit.to_dict("records"):
                built.problems.append(Problem(STOP, f"Conflict: {b.resource} is already booked {h['start']:%a %b} "
                                                    f"{h['start'].day}, {h['start']:%H:%M}–{h['end']:%H:%M} "
                                                    f"(“{h['title']}”). Leave that day out, or pick another time.", n))
        if b.resource_id not in known or not is_sf_id(b.resource_id):
            built.problems.append(Problem(STOP, f"{b.resource} isn't on GoMeddo's resource list.", n))
        if b.end <= b.start:
            built.problems.append(Problem(STOP, "The block ends before it starts.", n))
        cap = caps.get(b.resource_id)
        if b.capacity and cap and pd.notna(cap) and b.capacity > cap:
            built.problems.append(Problem(WARN, f"Capacity {b.capacity} is more than {b.resource} holds ({int(cap)}).",
                                          n))
        if fmt == "a":
            rows.append({"Date": f"{b.start:%Y-%m-%d}", "Start Time": f"{b.start:%H:%M}", "End Time": f"{b.end:%H:%M}",
                         "Program": b.program, "Resource": b.resource, "Capacity": b.capacity or "",
                         "Title": b.title, "External ID": key(b)})
        else:
            rows.append({"B25__Title__c": b.title, "B25__Resource__c": b.resource_id,
                         "B25__StartLocal__c": f"{b.start:%Y-%m-%dT%H:%M:%S}",
                         "B25__EndLocal__c": f"{b.end:%Y-%m-%dT%H:%M:%S}", "Roundup_Key__c": key(b)})
    built.rows = pd.DataFrame(rows, columns=columns)
    built.event_ids = [[] for _ in rows]
    required = ["Date", "Start Time", "End Time", "Resource", "Title"] if fmt == "a" else FORMAT_B[:4]
    built.problems += template_problems(built.rows, columns, required)
    if any(c in built.rows.columns for c in NEVER_WRITE):  # belt and braces: GoMeddo sets these itself
        built.problems.append(Problem(STOP, "The file holds a field GoMeddo sets itself."))
    if skipped:
        built.notes.append(f"{skipped} block{'s are' if skipped != 1 else ' is'} already in GoMeddo exactly as "
                           "planned, so left out.")
    if not rows:
        built.problems.append(Problem(STOP, "Nothing to import: every block is either already in GoMeddo or "
                                            "falls on a blackout day."))
    return built
