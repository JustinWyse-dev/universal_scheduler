"""SampleReader: invented, Salesforce-shaped records for the public demo.

The fixtures in data/sample/salesforce/ are written by `python -m roundup.sample_data`
(write_fixtures, below). Offerings, lodge stays and group estimates are the sample CSV rows run through
the example mapping, so sample mode shows exactly what it showed before. Equestrian GoMeddo bookings,
GoMeddo resources and HandsOn Connect shifts and sign-up counts are invented from the sample
Equestrian sheet, so the Winter 2 switch to GoMeddo can be built and tested now. The ski bookings
(ski_bookings.json, write_ski_bookings) are the sample generator's own, one per lesson it plants on the
ski sheet and a few more; roundup/salesforce/ski_bookings.py reads them.
Every name is invented; riders are initials; volunteers are counts.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from .. import config as C
from .. import skischema
from .gateway import BaseReader, in_window, of_types
from .mapping import Mapping
from .records import get_path, make_record, query_response
from .snapshot import SnapshotReader

FIXTURES = {
    "offerings": "offerings.json",
    "gomeddo_reservations": "gomeddo_reservations.json",
    "gomeddo_resources": "gomeddo_resources.json",
    "group_estimates": "group_estimates.json",
    "volunteer_occurrences": "volunteer_occurrences.json",
    "volunteer_signups": "volunteer_signup_counts.json",
}


class SampleReader(BaseReader):
    mode = "sample"

    def __init__(self, folder: Path, mapping: Mapping, as_of: str = ""):
        super().__init__(mapping)
        self.folder = Path(folder)
        # The sample's "as of" (data.load_snapshot's: midnight today in sample mode), or "" for each fixture's own.
        self.as_of = as_of

    def _load(self, name: str) -> list[dict]:
        path = self.folder / FIXTURES[name]
        if not path.exists():
            self._note(name, 0, "", ok=False, message=f"No sample file {path.name}; run roundup.sample_data.")
            return []
        body = json.loads(path.read_text(encoding="utf-8"))
        records = body.get("records", [])
        self._note(name, len(records), self.as_of or body.get("as_of", ""))
        return records

    def offerings(self, start=None, end=None) -> list[dict]:
        src = self.mapping.source("offerings")
        return [r for r in self._load("offerings") if in_window(r, src, start, end)]

    def gomeddo_reservations(self, start=None, end=None, resource_types=None) -> list[dict]:
        src = self.mapping.source("gomeddo_reservations")
        return [r for r in self._load("gomeddo_reservations")
                if in_window(r, src, start, end) and of_types(r, src, resource_types)]

    def gomeddo_resources(self, types=None) -> list[dict]:
        recs = self._load("gomeddo_resources")
        if not types:
            return recs
        return [r for r in recs if str(get_path(r, "B25__Resource_Type__r.Name") or "") in set(types)]

    def group_estimates(self, start=None, end=None) -> list[dict]:
        src = self.mapping.source("group_estimates")
        return [r for r in self._load("group_estimates") if in_window(r, src, start, end)]

    def volunteer_occurrences(self, start=None, end=None) -> list[dict]:
        src = self.mapping.source("volunteer_occurrences")
        return [r for r in self._load("volunteer_occurrences") if in_window(r, src, start, end)]

    def volunteer_signup_counts(self, occurrence_ids) -> dict[str, int]:
        wanted = set(occurrence_ids)
        src = self.mapping.source("volunteer_signups")
        counts: dict[str, int] = {}
        for r in self._load("volunteer_signups"):  # aggregate rows: {count_by: id, "n": count}
            occ = r.get(src.count_by)
            if occ in wanted:
                counts[occ] = int(r.get("n") or 0)
        return counts


# ---------------------------------------------------------------------------
# Writing the fixtures (called by roundup.sample_data)
# ---------------------------------------------------------------------------
def _sf_id(prefix: str, i: int) -> str:
    """An invented 18-character record Id, e.g. a0RS00000000000012."""
    return f"{prefix}{i:0{18 - len(prefix)}d}"


def _utc(day: str, clock: str) -> str:
    """Mountain wall-clock -> the UTC text Salesforce sends ("...T22:00:00.000+0000")."""
    ts = pd.Timestamp(f"{day} {clock}").tz_localize(C.TIMEZONE).tz_convert("UTC")
    return ts.strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def _local(day: str, clock: str) -> str:
    return pd.Timestamp(f"{day} {clock}").strftime("%Y-%m-%dT%H:%M:%S")


def _role_count(text: str) -> int:
    total = 0
    for part in re.split(r"[;,]", str(text or "")):
        part = part.strip()
        if not part:
            continue
        m = re.search(r"(?:x\s*(\d+)|^(\d+)\b)", part, re.I)
        total += int(m.group(1) or m.group(2)) if m else 1
    return total


def _readiness(row: dict) -> str:
    """GoMeddo's lesson readiness colors, worked out from the sample sheet."""
    title = str(row.get("title", ""))
    if row.get("kind") == "blocked" or title.lower().startswith("blocked"):
        return "Unavailable"
    if not row.get("instructors") or not row.get("horses"):
        return "Needs work"
    needed = _role_count(row.get("volunteer_roles", ""))
    filled = int(float(row.get("volunteers_filled") or 0))
    if needed and filled < needed:
        return "Partly ready"
    if "open" in title.lower() and not row.get("riders"):
        return "Open"
    return "Ready"


def write_fixtures(csv_folder: Path, out_folder: Path, mapping: Mapping, as_of: str) -> dict[str, int]:
    out_folder.mkdir(parents=True, exist_ok=True)
    snap = SnapshotReader(csv_folder, mapping, as_of)
    offerings = snap.offerings()
    lodge = snap.gomeddo_reservations(resource_types=C.GOMEDDO_LODGE_RESOURCE_TYPES)
    for i, rec in enumerate(lodge, 1):  # invented Ids and the resource type the live object would carry
        rec["Id"] = _sf_id("a0RS", i)
        rec["attributes"]["url"] = f"/services/data/{C.SF_API_VERSION}/sobjects/B25__Reservation__c/{rec['Id']}"
        res = rec.setdefault("B25__Resource__r", {})
        res["B25__Resource_Type__r"] = {"Name": C.GOMEDDO_LODGE_RESOURCE_TYPES[0]}
    groups = snap.group_estimates()

    # GoMeddo resources: the lodge rooms above, plus an Equestrian arena with its tracks and horses.
    resources: list[dict] = []
    rooms = sorted({str(get_path(r, "B25__Resource__r.Name") or "") for r in lodge} - {""})
    for room in rooms:
        resources.append(make_record("B25__Resource__c", _sf_id("a0QS", len(resources) + 1),
                                     {"Name": room, "B25__Resource_Type__r.Name": C.GOMEDDO_LODGE_RESOURCE_TYPES[0],
                                      "B25__Parent__r.Name": "Lodge", "B25__Capacity__c": 2.0}))
    arena = "Indoor Arena"
    tracks = ["Indoor Arena · Track 1", "Indoor Arena · Track 2", "Indoor Arena · Track 3"]
    track_ids = {}
    resources.append(make_record("B25__Resource__c", _sf_id("a0QS", len(resources) + 1),
                                 {"Name": arena, "B25__Resource_Type__r.Name": "Arena",
                                  "B25__Parent__r.Name": "Equestrian Center", "B25__Capacity__c": 5.0}))
    for t in tracks:
        rid = _sf_id("a0QS", len(resources) + 1)
        track_ids[t] = rid
        resources.append(make_record("B25__Resource__c", rid, {"Name": t, "B25__Resource_Type__r.Name": "Track",
                                                               "B25__Parent__r.Name": arena, "B25__Capacity__c": 2.0}))

    # Equestrian lessons as GoMeddo would hold them after Winter 2, from the sample session sheet.
    sheet_path = Path(csv_folder) / C.EQUESTRIAN_SCHEDULE_FILE
    sheet = pd.read_csv(sheet_path, dtype=str, keep_default_na=False) if sheet_path.exists() else pd.DataFrame()
    eq: list[dict] = []
    occurrences: list[dict] = []
    signups: list[dict] = []
    opp_ids = {"private": _sf_id("a0VS", 1), "group": _sf_id("a0VS", 2), "eal": _sf_id("a0VS", 3)}
    opp_names = {"private": "Equestrian private lesson volunteers", "group": "Equestrian group lesson volunteers",
                 "eal": "Equine assisted learning volunteers"}
    for row in sheet.to_dict("records"):
        if not row.get("start") or not row.get("end") or row.get("kind") in ("mod", ""):
            continue
        track = tracks[len(eq) % len(tracks)]
        rid = _sf_id("a0RE", len(eq) + 1)
        horses = [h.strip() for h in str(row.get("horses", "")).split(";") if h.strip()]
        teachers = [p.strip() for p in str(row.get("instructors", "")).split(";") if p.strip()]
        eq.append(make_record("B25__Reservation__c", rid, {
            "Name": f"R-E{len(eq) + 1:05d}", "B25__Title__c": row.get("title", ""),
            "B25__Resource__c": track_ids[track], "B25__Resource__r.Name": track,
            "B25__Resource__r.B25__Resource_Type__r.Name": "Track",
            "B25__Start__c": _utc(row["date"], row["start"]), "B25__End__c": _utc(row["date"], row["end"]),
            "B25__StartLocal__c": _local(row["date"], row["start"]), "B25__EndLocal__c": _local(row["date"], row["end"]),
            "B25__Start_Date__c": row["date"], "B25__End_Date__c": row["date"],
            "B25__Status__r.Name": _readiness(row),
            "Instructor__r.Name": teachers[0] if teachers else None,
            "Horse__r.Name": horses[0] if horses else None,
        }))
        needed = _role_count(row.get("volunteer_roles", ""))
        if needed and row.get("volunteer_start"):
            kind = row.get("kind") if row.get("kind") in opp_ids else "private"
            oid = _sf_id("a0OS", len(occurrences) + 1)
            occurrences.append(make_record(mapping.source("volunteer_occurrences").object, oid, {
                "Name": f"{row.get('volunteer_roles')} · {row.get('title', '')}",
                "Start_Date_Time__c": _utc(row["date"], row["volunteer_start"]),
                "End_Date_Time__c": _utc(row["date"], row.get("volunteer_end") or row["end"]),
                "Volunteer_Opportunity__c": opp_ids[kind], "Volunteer_Opportunity__r.Name": opp_names[kind],
                "Location__c": _sf_id("a0LS", 1), "Volunteer_Coordinator__c": _sf_id("003S", 1),
                "Volunteers_Needed__c": float(needed), "Status__c": "Open",
            }))
            signups.append({"attributes": {"type": "AggregateResult"},
                            mapping.source("volunteer_signups").count_by: oid,
                            "n": int(float(row.get("volunteers_filled") or 0))})

    # What GoMeddo knows that the sheet doesn't, so "Sheet and GoMeddo" has something to show: a lesson that
    # runs 15 minutes longer in GoMeddo, an open slot with no rider and an hour the arena is blocked.
    if len(eq) > 4:
        moved = eq[4]
        end = pd.Timestamp(moved["B25__EndLocal__c"]) + pd.Timedelta(minutes=15)
        moved["B25__EndLocal__c"] = _local(f"{end:%Y-%m-%d}", f"{end:%H:%M}")
        moved["B25__End__c"] = _utc(f"{end:%Y-%m-%d}", f"{end:%H:%M}")
        first_day = str(moved["B25__Start_Date__c"])
        for title, clock, until, status in (("Open lesson slot", "18:00", "18:50", "Open"),
                                            ("Blocked · arena footing", "07:00", "08:00", "Unavailable")):
            rid = _sf_id("a0RE", len(eq) + 1)
            eq.append(make_record("B25__Reservation__c", rid, {
                "Name": f"R-E{len(eq) + 1:05d}", "B25__Title__c": title,
                "B25__Resource__c": track_ids[tracks[0]], "B25__Resource__r.Name": tracks[0],
                "B25__Resource__r.B25__Resource_Type__r.Name": "Track",
                "B25__Start__c": _utc(first_day, clock), "B25__End__c": _utc(first_day, until),
                "B25__StartLocal__c": _local(first_day, clock), "B25__EndLocal__c": _local(first_day, until),
                "B25__Start_Date__c": first_day, "B25__End_Date__c": first_day,
                "B25__Status__r.Name": status, "Instructor__r.Name": None, "Horse__r.Name": None}))

    bodies = {
        "offerings": offerings, "gomeddo_reservations": lodge + eq, "gomeddo_resources": resources,
        "group_estimates": groups, "volunteer_occurrences": occurrences, "volunteer_signups": signups,
    }
    for name, records in bodies.items():
        (out_folder / FIXTURES[name]).write_text(json.dumps(query_response(records, as_of), indent=1,
                                                            ensure_ascii=False), encoding="utf-8")
    return {FIXTURES[n]: len(r) for n, r in bodies.items()}


# The ski bookings: an invented object (Salesforce's ski daily log is a report, not an object Roundup queries) and
# Id prefix, and the optional columns the sample has (ski_bookings.OPTIONAL: all of them).
SKI_BOOKINGS_FIXTURE = "ski_bookings.json"
SKI_BOOKING_OBJECT = "Sample_Ski_Booking__c"
SKI_BOOKING_PREFIX = "a0KS"
SKI_BOOKING_FIELDS = ("resort", "discipline", "start", "equipment", "participants")


def write_ski_bookings(out_folder: Path, rows: pd.DataFrame, as_of: str) -> dict[str, int]:
    """The sample's ski bookings as Salesforce-shaped records ({as_of, fields, totalSize, done, records}): each
    record's Id an invented one, every other column of skischema.BOOKING_COLUMNS a key of its own, as text. The
    sample generator makes the rows (sample_data._SkiPlanter); sampleshift moves them by date and gives each
    week's copy its own Ids and keys."""
    out_folder = Path(out_folder)
    out_folder.mkdir(parents=True, exist_ok=True)
    columns = [c for c in skischema.BOOKING_COLUMNS if c != "record_id"]
    records = [make_record(SKI_BOOKING_OBJECT, _sf_id(SKI_BOOKING_PREFIX, i),
                           {c: "" if row.get(c) is None else str(row.get(c)) for c in columns})
               for i, row in enumerate(rows.to_dict("records"), 1)]
    body = query_response(records, as_of)
    body["fields"] = list(SKI_BOOKING_FIELDS)
    (out_folder / SKI_BOOKINGS_FIXTURE).write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
    return {SKI_BOOKINGS_FIXTURE: len(records)}


def anchor_as_of(anchor) -> str:
    """The sample's "as of": 7:00 AM on Utah's clock on the anchor day, with its offset ("2026-12-07T07:00-07:00"),
    as refreshed_at.txt and every fixture say it."""
    return datetime.combine(anchor, time(7)).replace(tzinfo=ZoneInfo(C.TIMEZONE)).isoformat(timespec="minutes")


__all__ = ["SampleReader", "write_fixtures", "write_ski_bookings", "anchor_as_of", "timedelta"]
