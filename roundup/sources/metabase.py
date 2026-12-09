"""Salesforce data (via Metabase snapshots) -> unified events.

Three snapshot files written by /refresh-data:
- portal_offerings.csv  aa.portal_offering   scheduled offerings with capacity
- lodge.csv             aa.lodge_reservations Booker25 lodge room reservations
- group_estimates.csv   aa.group_exp          future group bookings (estimates)

And one that isn't an event, for the Sales page (load_group_history):
- group_history.csv     aa.group_exp          past group bookings: organization, date, program,
                                              group size. No revenue, contacts or participants.

The live version would query BigQuery directly (see load_live_bigquery).
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from .. import config as C
from .common import map_location, parse_wallclock, program_codes_from_names, to_float

PORTAL_FILE = "portal_offerings.csv"
LODGE_FILE = "lodge.csv"
GROUP_FILE = "group_estimates.csv"

PORTAL_COLUMNS = ["id", "name", "start_date_c", "start_time_c", "am_pm", "duration_mins_c", "program_c",
                  "location_name", "lesson_type", "class_name", "custom_type_c", "total_spots_available_c",
                  "spots_remaining", "capacity_booked", "waitlisted_c", "expected_staff_c", "staff_c",
                  "schedule_status_c", "is_request", "is_waitlist", "cancelled_c"]
LODGE_COLUMNS = ["name", "b_25_start_date_c", "b_25_end_date_c", "reservation_type", "reservation_status",
                 "resource_name", "number_of_rooms", "number_of_guests_c", "type_c", "last_modified_date"]
GROUP_COLUMNS = ["id", "service_date", "group_name", "opp_stage", "opp_type", "product_name",
                 "product_program_c", "program_bucket", "exp_people", "experiences", "opp_days",
                 "last_modified_date"]
GROUP_HISTORY_FILE = "group_history.csv"
GROUP_HISTORY_COLUMNS = ["id", "service_date", "group_name", "opp_stage", "opp_type", "product_program_c",
                         "program_bucket", "exp_people", "opp_days"]
# A group name like this is a private party, not an organization: never stored (refresh.py drops it).
PRIVATE_GROUP_RE = re.compile(r"\b(?:famil(?:y|ies)|household)\b", re.I)
_STAGE_RE = re.compile(r"stage: ([^·|]+)")

_TRUE = ("true", "1", "1.0")
_CXL_RE = re.compile(r"\s*cxl\b", re.I)
CXL_NOTE = "Name starts with CXL, so it is shown as cancelled"


def _read(folder: Path, name: str, columns: list[str]) -> pd.DataFrame:
    path = Path(folder) / name
    if not path.exists():
        return pd.DataFrame(columns=columns)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    keep = [c for c in columns if c in df.columns]  # never read columns outside the whitelist
    return df[keep]


def _date(value) -> pd.Timestamp | None:
    ts = parse_wallclock(value)
    return ts.normalize() if ts is not None else None


def _event(**kw) -> dict:
    base = {"source_id": "", "web_link": "", "program": "", "program_code": "", "all_day": False,
            "buffer_before_min": 0, "buffer_after_min": 0, "location": "", "rooms": [], "vehicles": [],
            "equipment": [], "staff": [], "group_name": "", "capacity": None, "booked": None,
            "spots_remaining": None, "staff_expected": None, "staff_assigned": None,
            "manager_approved": False, "parse_confidence": "high", "notes": "", "calendar": "",
            "tags": [], "updated_at": None}
    base.update(kw)
    return base


def salesforce_link(record_id: str) -> str:
    return f"{C.SALESFORCE_BASE_URL.rstrip('/')}/{record_id}" if C.SALESFORCE_BASE_URL and record_id else ""


# ---------------------------------------------------------------------------
# Portal offerings
# ---------------------------------------------------------------------------
def parse_offering(r: dict) -> dict | None:
    day = _date(r.get("start_date_c"))
    clock = str(r.get("start_time_c", "")).strip().rstrip("Z")
    if day is None or not clock:
        return None
    # start_time_c carries a "Z" but is Mountain wall-clock time (ski lessons read 09:00 / 12:30).
    start = pd.Timestamp(f"{day.date()}T{clock[:8]}")
    duration = to_float(r.get("duration_mins_c")) or 0
    end = start + pd.Timedelta(minutes=duration)
    program_c = str(r.get("program_c", ""))
    class_name = str(r.get("class_name", ""))
    codes = program_codes_from_names(program_c, class_name)
    dept = C.PORTAL_PROGRAM_DEPARTMENTS.get(program_c.lower()) or (
        C.PROGRAM_DEPARTMENTS.get(codes[0]) if codes else C.UNASSIGNED)
    capacity = to_float(r.get("total_spots_available_c"))
    remaining = to_float(r.get("spots_remaining"))
    booked = (capacity - remaining) if capacity is not None and remaining is not None else None
    # A class renamed with a leading "CXL" is how an offering is marked as off (the same marker the ski
    # sheet uses). cancelled_c is not that: it counts bookings cancelled on an offering that still runs
    # (a full camp can show 2), so it only becomes a note.
    retired = bool(_CXL_RE.match(class_name))
    sched = str(r.get("schedule_status_c", "")).lower()
    if retired or sched == "cancelled":
        status = "cancelled"
    elif str(r.get("is_request", "")).lower() in _TRUE:
        status = "request"
    else:
        status = {"draft": "draft", "hold": "hold"}.get(sched, "confirmed")
    prog = C.PROGRAMS.get(codes[0]) if codes else None
    notes = []
    confidence = "high" if codes else "medium"
    if retired:
        notes.append(CXL_NOTE)
        confidence = "medium"
    if remaining is not None and remaining < 0:
        notes.append(f"Overbooked by {int(-remaining)}")
    waitlisted = to_float(r.get("waitlisted_c")) or 0
    if waitlisted:
        notes.append(f"{int(waitlisted)} waitlisted")
    cancels = int(to_float(r.get("cancelled_c")) or 0)
    if cancels and not retired:
        notes.append(f"{cancels} booking{'s' if cancels != 1 else ''} cancelled")
    rid = str(r.get("id", ""))
    return _event(
        event_id=f"portal:{rid}", source="portal", source_id=rid, web_link=salesforce_link(rid),
        title=class_name or program_c or str(r.get("name", "")), department=dept or C.UNASSIGNED,
        event_type="offering", program=program_c, program_code="/".join(codes),
        start=start, end=end, buffer_before_min=prog["before"] if prog else 0,
        buffer_after_min=prog["after"] if prog else 0,
        location=offering_location(str(r.get("location_name", "")), prog),
        capacity=capacity, booked=booked, spots_remaining=remaining, waitlisted=waitlisted or None,
        staff_expected=to_float(r.get("expected_staff_c")), staff_assigned=to_float(r.get("staff_c")),
        status=status, parse_confidence=confidence, notes=" | ".join(notes),
        calendar="Salesforce", tags=[str(r.get("custom_type_c", ""))] if r.get("custom_type_c") else [],
    )


def offering_location(raw: str, prog: dict | None) -> str:
    """Where an offering runs. The organization's own name isn't a place, so a program that runs
    somewhere else (ski lessons at the mountain) keeps its usual location."""
    place = map_location(raw) or raw
    if prog and raw.strip().lower() == C.ORG_NAME.lower() and prog["location"]:
        return prog["location"]
    return place


# ---------------------------------------------------------------------------
# Lodge (Booker25)
# ---------------------------------------------------------------------------
_ROOM_RE = re.compile(r"(Room\s*\d+[A-Z]?)\s*-?\s*([^()]*)?(\(([^)]*)\))?", re.I)


def lodge_room_name(resource_name: str) -> tuple[str, str]:
    """'Room 215 - 2 Twin (Lodge, National Ability Center)' -> ('Lodge Room 215', '2 Twin')."""
    text = resource_name or ""
    m = _ROOM_RE.search(text)
    if not m:
        return (text.split("(")[0].strip() or "Lodge room"), ""
    detail = re.sub(r"\((Lodge|National Ability Center)[^)]*\)", "", text[m.end(1):]).strip(" -")
    return f"Lodge {m.group(1).title()}", detail


def parse_lodge(r: dict) -> dict | None:
    start, end = _date(r.get("b_25_start_date_c")), _date(r.get("b_25_end_date_c"))
    if start is None:
        return None
    if end is None or end <= start:
        end = start + pd.Timedelta(days=1)
    room, detail = lodge_room_name(str(r.get("resource_name", "")))
    status = C.LODGE_STATUS.get(str(r.get("reservation_status", "")).strip().lower(), "request")
    guests = to_float(r.get("number_of_guests_c"))
    kind = str(r.get("type_c", "")).strip()
    rid = str(r.get("name", ""))
    return _event(
        event_id=f"lodge:{rid}:{room}", source="lodge", source_id=rid,
        title=f"{room}{' – ' + kind if kind else ''}", department="Lodge", event_type="lodge stay",
        start=start, end=end, all_day=True, location="The Ranch", rooms=[room],
        booked=guests, status=status, notes=detail, calendar="Booker25 lodge",
        tags=[t for t in (str(r.get("reservation_type", "")), kind) if t],
        updated_at=parse_wallclock(r.get("last_modified_date")),
    )


# ---------------------------------------------------------------------------
# Group estimates
# ---------------------------------------------------------------------------
def parse_group_estimate(r: dict) -> dict | None:
    day = _date(r.get("service_date"))
    if day is None:
        return None
    days = int(to_float(r.get("opp_days")) or 1)
    stage = str(r.get("opp_stage", "")).strip()
    status = "cancelled" if any(s in stage.lower() for s in C.GROUP_CANCELLED_STAGES) else "estimate"
    product = str(r.get("product_name", ""))
    codes = program_codes_from_names(str(r.get("product_program_c", "")), product)
    bucket = str(r.get("program_bucket", "")).strip().upper()
    dept = C.BUCKET_DEPARTMENTS.get(bucket) or (C.PROGRAM_DEPARTMENTS.get(codes[0]) if codes else C.UNASSIGNED)
    opp_type = str(r.get("opp_type", ""))
    event_type = "overnight group" if days > 1 or "overnight" in product.lower() else "day group"
    group = str(r.get("group_name", ""))
    rid = str(r.get("id", ""))
    people = to_float(r.get("exp_people"))
    return _event(
        event_id=f"group:{rid}", source="group_estimates", source_id=rid, web_link=salesforce_link(rid),
        title=f"{group} – {product} (estimate)", department=dept, event_type=event_type,
        program=str(r.get("product_program_c", "")), program_code="/".join(codes),
        start=day, end=day + pd.Timedelta(days=1), all_day=True,
        location=map_location(product) or (C.PROGRAMS[codes[0]]["location"] if codes else ""),
        group_name=group, booked=people,
        status=status, notes=f"Estimate from Salesforce opportunity · stage: {stage} · type: {opp_type}",
        calendar="Salesforce groups (estimates)", tags=[opp_type] if opp_type else [],
        updated_at=parse_wallclock(r.get("last_modified_date")),
    )


def group_stage(notes: str) -> str:
    """The Salesforce opportunity stage parse_group_estimate wrote into a group booking's notes."""
    m = _STAGE_RE.search(str(notes or ""))
    return m.group(1).strip() if m else ""


def load_group_history(folder: Path) -> pd.DataFrame:
    """Past group bookings, one row per group, day and program: who came, when, for what, how many.

    Organizations only (the group's account name); cancelled bookings are left out."""
    cols = ["date", "group_name", "program", "department", "people", "kind"]
    rows = []
    for r in _read(folder, GROUP_HISTORY_FILE, GROUP_HISTORY_COLUMNS).to_dict("records"):
        day, group = _date(r.get("service_date")), str(r.get("group_name", "")).strip()
        stage = str(r.get("opp_stage", "")).lower()
        if (day is None or not group or any(s in stage for s in C.GROUP_CANCELLED_STAGES)
                or PRIVATE_GROUP_RE.search(group)):
            continue
        program = str(r.get("product_program_c", "")).strip()
        codes = program_codes_from_names(program, "")
        bucket = str(r.get("program_bucket", "")).strip().upper()
        dept = C.BUCKET_DEPARTMENTS.get(bucket) or (C.PROGRAM_DEPARTMENTS.get(codes[0]) if codes else C.UNASSIGNED)
        rows.append({"date": day, "group_name": group, "program": program or dept, "department": dept,
                     "people": to_float(r.get("exp_people")), "kind": str(r.get("opp_type", "")).strip()})
    return pd.DataFrame(rows, columns=cols)


def load(folder: Path) -> pd.DataFrame:
    rows: list[dict] = []
    for parser, name, cols in ((parse_offering, PORTAL_FILE, PORTAL_COLUMNS),
                               (parse_lodge, LODGE_FILE, LODGE_COLUMNS),
                               (parse_group_estimate, GROUP_FILE, GROUP_COLUMNS)):
        for r in _read(folder, name, cols).to_dict("records"):
            ev = parser(r)
            if ev:
                rows.append(ev)
    return pd.DataFrame(rows)


def load_live_bigquery(start, end):  # pragma: no cover - placeholder for the Azure version
    """Future: query the same three tables in BigQuery directly.

    Use a service account with BigQuery Data Viewer on the `aa` dataset,
    run the same column lists and filters as /refresh-data (PORTAL_COLUMNS,
    LODGE_COLUMNS, GROUP_COLUMNS), and pass rows through parse_offering,
    parse_lodge and parse_group_estimate. Credentials would come from Azure
    Key Vault, never from this repo.
    """
    raise NotImplementedError("Live BigQuery access isn't built yet; use /refresh-data snapshots.")
