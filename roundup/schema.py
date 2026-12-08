"""Unified data model: column lists and cleanup shared by sources, rules and tests.

List columns (rooms, vehicles, staff, equipment) are Python lists in memory
and semicolon-separated text in CSV exports.
"""
from __future__ import annotations

from typing import Iterable

import pandas as pd

EVENT_COLUMNS = [
    "event_id", "source", "source_id", "web_link", "title", "department", "event_type",
    "program", "program_code", "start", "end", "all_day", "buffer_before_min",
    "buffer_after_min", "location", "rooms", "vehicles", "equipment", "staff",
    "group_name", "capacity", "booked", "spots_remaining", "waitlisted", "staff_expected",
    "staff_assigned", "status", "manager_approved", "parse_confidence", "notes",
    "calendar", "tags", "updated_at",
]
STAFF_COLUMNS = ["staff_id", "name", "email", "department", "role", "roles_seen",
                 "hourly", "max_weekly_hours"]
RESOURCE_COLUMNS = ["resource_id", "name", "resource_type", "location", "source"]

LIST_COLUMNS = ("rooms", "vehicles", "equipment", "staff", "tags")
TEXT_COLUMNS = ("event_id", "source", "source_id", "web_link", "title", "department",
                "event_type", "program", "program_code", "location", "group_name",
                "status", "parse_confidence", "notes", "calendar")
NUMBER_COLUMNS = ("capacity", "booked", "spots_remaining", "waitlisted", "staff_expected", "staff_assigned")


def split_list(value) -> list[str]:
    """'a; b' -> ['a', 'b']; lists pass through; blanks -> []."""
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    return [part.strip() for part in str(value).split(";") if part.strip()]


def join_list(values: Iterable[str]) -> str:
    return "; ".join(split_list(list(values)))


def to_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return False
    return str(value).strip().lower() in {"true", "1", "1.0", "yes", "y"}


def normalize_events(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with every event column present and typed."""
    out = df.copy()
    for col in EVENT_COLUMNS:
        if col not in out.columns:
            out[col] = None
    for col in TEXT_COLUMNS:
        out[col] = out[col].fillna("").astype(str)
    for col in ("start", "end", "updated_at"):
        out[col] = pd.to_datetime(out[col], errors="coerce")
    for col in ("buffer_before_min", "buffer_after_min"):
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0).astype(int)
    for col in NUMBER_COLUMNS:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    for col in LIST_COLUMNS:
        out[col] = out[col].apply(split_list)
    for col in ("all_day", "manager_approved"):
        out[col] = out[col].apply(to_bool)
    out.loc[out["status"] == "", "status"] = "confirmed"
    out.loc[out["parse_confidence"] == "", "parse_confidence"] = "high"
    return out[EVENT_COLUMNS].reset_index(drop=True)


def empty_events() -> pd.DataFrame:
    return normalize_events(pd.DataFrame(columns=EVENT_COLUMNS))


def events_for_csv(df: pd.DataFrame) -> pd.DataFrame:
    """Flatten list columns back to text for CSV export."""
    out = df.copy()
    for col in LIST_COLUMNS:
        if col in out.columns:
            out[col] = out[col].apply(join_list)
    return out


def normalize_staff(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in STAFF_COLUMNS:
        if col not in out.columns:
            out[col] = None
    for col in ("staff_id", "name", "email", "department", "role"):
        out[col] = out[col].fillna("").astype(str)
    out["roles_seen"] = out["roles_seen"].apply(split_list)
    out["max_weekly_hours"] = pd.to_numeric(out["max_weekly_hours"], errors="coerce")
    out["hourly"] = out["hourly"].apply(to_bool)
    return out[STAFF_COLUMNS].reset_index(drop=True)


def normalize_resources(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in RESOURCE_COLUMNS:
        if col not in out.columns:
            out[col] = ""
    for col in RESOURCE_COLUMNS:
        out[col] = out[col].fillna("").astype(str)
    return out[RESOURCE_COLUMNS].drop_duplicates("resource_id").reset_index(drop=True)
