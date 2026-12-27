"""Ski bookings: Salesforce's "Ski and Snowboard daily log", one row per booking, for the managers' Audit.

The only module that reads Salesforce's ski bookings (CLAUDE.md rule 9). One interface, SkiBookingsReader
(`rows(first, last)`, `fields`, `as_of`), with two backends:
- sample: <the snapshot's folder>/salesforce/ski_bookings.json, Salesforce-shaped records
  ({as_of, fields, totalSize, records}; sampleshift moves them by date), each record's Id its record_id;
- export: data/raw/ski_bookings.csv, which `import_schedule ski-bookings` writes from the report's Excel
  export (import_xlsx), through the mapping's [ski_bookings] allowlist and sensitive.py. Its "as of" is when
  it was imported, as the ski sheet's is.
Live Salesforce has no ski bookings yet.

A booking keeps COLUMNS (roundup/skischema.BOOKING_COLUMNS) and nothing more: Roundup's own key, the record's
Id, the day, half day and start, the section, whether it is an equipment lesson, the discipline (only with
ROUNDUP_SKI_AUDIT_DISCIPLINE on), the resort's code, the status in Salesforce's words, whether it is a group
and a group's number of participant rows, the participant's initials and key (roundup/skikey.py), and when it
was made. Never a name, a contact, a support need, a price or a note: a participant's name is in memory only,
long enough to make the initials and key, and a column the mapping doesn't name is never read. With
lesson-by-lesson matching off (ROUNDUP_SKI_AUDIT_PARTICIPANTS) nothing is imported or read in real mode.
"""
from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Protocol, runtime_checkable

import pandas as pd

from .. import config as C
from .. import skikey, skischema
from ..sources import ski
from .mapping import MappingError
from .sensitive import is_sensitive

COLUMNS = list(skischema.BOOKING_COLUMNS)
FIXTURE = "ski_bookings.json"
LABEL = "Ski bookings (Salesforce daily log)"
# What a backend may or may not have: `fields` says which of these it has.
OPTIONAL = ("resort", "discipline", "start", "equipment", "participants")
# The mapping's [ski_bookings.columns] keys: what each of the report's columns is (record_id, date, half, start,
# the campaign (which gives the section), equipment, discipline, resort, status, group, the participant's name and
# when the booking was made). Any other key is refused.
KEYS = ("record_id", "date", "half", "start", "campaign", "equipment", "discipline", "resort", "status", "group",
        "participant", "created")
REQUIRED = ("date", "status")

MATCHING_OFF = "Lesson-by-lesson matching is off on this computer."
NOT_IMPORTED = MATCHING_OFF + " Nothing was imported."
NO_KEY = ("Lesson-by-lesson matching has no key on this computer: set ROUNDUP_MATCH_KEY there first. "
          "Nothing was imported.")
NO_FILE = "No copy yet: import the ski bookings report to add it."
NO_SAMPLE = "No copy in this sample yet."
UNREADABLE = "Roundup's copy couldn't be read: import the ski bookings report again."

# The report's words, TO CONFIRM against its export (the profile, roundup/profile_exports.py):
# - a campaign's name gives the section when it says one of config.SKI_SECTIONS' words (first in that order);
SECTION_WORDS = {
    "Equipment": ("equipment",),
    "Priority Booking": ("priority",),
    "Single": ("single", "singles"),
    "Session": ("session", "sessions"),
}
# - a half day written out;
HALF_WORDS = {"am": "AM", "morning": "AM", "pm": "PM", "afternoon": "PM",
              "full day": "DAY", "full-day": "DAY", "all day": "DAY", "day": "DAY"}
# - yes in a checkbox or a type column.
_YES = ("1", "true", "yes", "y", "x", "checked")
_NO = ("", "0", "false", "no", "n", "none", "-")
_ID_RE = re.compile(r"^[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?$")
_HEADER_ROWS = 30


class MatchingOff(RuntimeError):
    """Lesson-by-lesson matching is off here (or has no key): nothing was read or written."""


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------
@runtime_checkable
class SkiBookingsReader(Protocol):
    mode: str             # "sample" or "export"
    fields: frozenset     # which of OPTIONAL this copy has
    as_of: str            # ISO time of the copy, "" when unknown

    def rows(self, first: date | None = None, last: date | None = None) -> pd.DataFrame:
        """The bookings from `first` to `last` (inclusive; None: no limit), COLUMNS as text."""


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        if pd.isna(value):
            return ""
        if value.is_integer():
            return str(int(value))
    return re.sub(r"\s+", " ", str(value)).strip()


def _shaped(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.reindex(columns=COLUMNS).fillna("").astype(str).reset_index(drop=True)


@dataclass
class _Bookings:
    mode: str
    frame: pd.DataFrame
    fields: frozenset = frozenset()
    as_of: str = ""

    def rows(self, first: date | None = None, last: date | None = None) -> pd.DataFrame:
        out = _shaped(self.frame)
        if first is None and last is None:
            return out
        days = pd.to_datetime(out["date"], errors="coerce").dt.date
        keep = days.notna()
        if first is not None:
            keep &= days >= first
        if last is not None:
            keep &= days <= last
        return out[keep].reset_index(drop=True)


class SampleBookings(_Bookings):
    """The sample's fixture: {as_of, fields, totalSize, records}, each record Salesforce-shaped (its Id is the
    record_id; every other column is a key of its own)."""

    def __init__(self, path: Path):
        body = json.loads(Path(path).read_text(encoding="utf-8"))
        records = body.get("records") or []
        rows = []
        for rec in records:
            row = {c: _text(rec.get(c)) for c in COLUMNS if c != "record_id"}
            row["record_id"] = _text(rec.get("Id"))
            rows.append(row)
        named = body.get("fields")
        if named is None:  # no list: whichever optional columns the records carry
            named = [c for c in OPTIONAL if any(c in rec for rec in records)]
        super().__init__("sample", _shaped(pd.DataFrame(rows, columns=COLUMNS)),
                         frozenset(c for c in named if c in OPTIONAL), _text(body.get("as_of")))


class ExportBookings(_Bookings):
    """Roundup's copy of the report's export (import_xlsx's columns): its header says which optional columns
    it has, and its "as of" is when it was imported."""

    def __init__(self, path: Path):
        path = Path(path)
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        from ..data import utah_time  # data imports the Salesforce readers, so not at the top
        as_of = utah_time(path.stat().st_mtime).isoformat(timespec="minutes")  # Utah's clock, not the server's
        super().__init__("export", _shaped(df), frozenset(c for c in OPTIONAL if c in df.columns), as_of)


def why_none(mode: str, folder) -> str:
    """Why this mode and folder have no ski bookings to read, in plain words ("" when there is a copy)."""
    folder = Path(folder)
    if mode == "sample":
        return "" if (folder / "salesforce" / FIXTURE).exists() else NO_SAMPLE
    if not C.SKI_AUDIT_PARTICIPANTS:
        return MATCHING_OFF
    return "" if (folder / C.SKI_BOOKINGS_FILE).exists() else NO_FILE


def get_reader(mode: str, folder) -> tuple[SkiBookingsReader | None, str]:
    """The reader for this mode and folder, or None and why there is none: no copy yet, or lesson-by-lesson
    matching off on this computer (real mode)."""
    why = why_none(mode, folder)
    if why:
        return None, why
    folder = Path(folder)
    try:
        if mode == "sample":
            return SampleBookings(folder / "salesforce" / FIXTURE), ""
        return ExportBookings(folder / C.SKI_BOOKINGS_FILE), ""
    except (OSError, ValueError, KeyError, AttributeError, pd.errors.ParserError):
        return None, UNREADABLE


# ---------------------------------------------------------------------------
# The mapping: which of the report's columns Roundup reads
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class BookingsMapping:
    label: str
    columns: dict = field(default_factory=dict)   # KEYS -> the report's header, mapped ones only
    verified: bool = False
    path: Path | None = None


def _placeholder(text: str) -> bool:
    text = text.strip()
    return not text or (text.startswith("<") and text.endswith(">"))


def parse_bookings_mapping(table: dict, path: Path | None = None) -> BookingsMapping:
    """The [ski_bookings] table -> a BookingsMapping. Refuses a key that isn't in KEYS and a header that looks
    sensitive; a <placeholder> or blank header is a column not mapped yet."""
    if not isinstance(table, dict):
        raise MappingError("The mapping has no [ski_bookings] section.")
    given = table.get("columns") or {}
    if not isinstance(given, dict):
        raise MappingError("[ski_bookings.columns] must be a table of column names.")
    columns = {}
    for key, header in given.items():
        if key not in KEYS:
            raise MappingError(f"[ski_bookings.columns]: '{key}' isn't a column Roundup reads.")
        if not isinstance(header, str):
            raise MappingError(f"[ski_bookings.columns]: {key} must be the report's column name.")
        if _placeholder(header):
            continue
        if is_sensitive(header) or is_sensitive(key):
            raise MappingError(f"[ski_bookings.columns]: column '{header}' looks sensitive. Roundup never reads "
                               "those.")
        columns[key] = re.sub(r"\s+", " ", header).strip()
    return BookingsMapping(str(table.get("label") or LABEL), columns, bool(table.get("verified", False)),
                           Path(path) if path else None)


def load_bookings_mapping(path=None) -> BookingsMapping:
    """NAC's mapping (data_private/salesforce/mapping.toml) when it is there, else the committed example."""
    if path is None:
        path = C.SF_MAPPING_PRIVATE if C.SF_MAPPING_PRIVATE.exists() else C.SF_MAPPING_EXAMPLE
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    return parse_bookings_mapping(data.get("ski_bookings"), Path(path))


# ---------------------------------------------------------------------------
# Import: the report's Excel export -> COLUMNS
# ---------------------------------------------------------------------------
def _norm_header(text) -> str:
    return re.sub(r"\s+", " ", _text(text)).casefold()


def _day(value) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = _text(value)
    if not text:
        return ""
    try:
        return pd.Timestamp(text).date().isoformat()
    except (ValueError, TypeError):
        return ""


def _made(value) -> str:
    if isinstance(value, datetime):
        return value.isoformat(timespec="minutes")
    if isinstance(value, date):
        return value.isoformat()
    text = _text(value)
    if not text:
        return ""
    try:
        ts = pd.Timestamp(text)
    except (ValueError, TypeError):
        return ""
    return ts.date().isoformat() if ts == ts.normalize() and ":" not in text else \
        ts.to_pydatetime().replace(tzinfo=None).isoformat(timespec="minutes")


def _start(value) -> str:
    if isinstance(value, (datetime, time)):
        return ski.clock_of(value)
    return ski.clock_in(_text(value))[0]


def _half(value, start: str) -> str:
    text = _norm_header(value)
    if text in HALF_WORDS:
        return HALF_WORDS[text]
    if text:
        first = re.split(r"[\s/,-]+", text)[0]
        if first in HALF_WORDS:
            return HALF_WORDS[first]
    if start:
        return "AM" if start < "12:00" else "PM"
    return ""


def _yes(value) -> bool:
    text = _text(value).casefold()
    return text in _YES or bool(re.search(r"\bgroups?\b", text))


def _equipment(value) -> str:
    text = _text(value).casefold()
    return "0" if text in _NO else "1"


def section_of_campaign(text) -> str:
    """'2026-27 Priority Booking - Ski' -> 'Priority Booking' (SECTION_WORDS, in config.SKI_SECTIONS' order)."""
    exact = ski.section_of(text)
    if exact:
        return exact
    words = _norm_header(text)
    for section in C.SKI_SECTIONS:
        if any(re.search(rf"\b{re.escape(w)}\b", words) for w in SECTION_WORDS.get(section, (section.lower(),))):
            return section
    return ""


def resort_of(text) -> str:
    """A resort's code (config.SKI_RESORTS), through a code, a name in config.SKI_RESORT_ALIASES or the name
    config gives it; "" for the home mountain or none; any other place as written."""
    text = _text(text)
    code = ski.resort_code(text)
    if code or not text:
        return code
    by_name = {name.casefold(): c for c, name in C.SKI_RESORTS.items()}
    if text.casefold() in by_name:
        return by_name[text.casefold()]
    if text.casefold() == C.SKI_DEFAULT_LOCATION.casefold() or any(
            re.sub(r"\s+", " ", k).casefold() == text.casefold() for k in C.SKI_RESORT_ALIASES):
        return ""  # the home mountain, by its own name or an alias
    return text


def _key(*parts) -> str:
    return "skb-" + hashlib.sha1("|".join(map(str, parts)).encode("utf-8")).hexdigest()[:16]


def _find_header(ws, mapping: BookingsMapping) -> tuple[int, dict[str, int]] | None:
    """(the header row's number, KEYS -> column index) on this sheet, or None."""
    wanted = {k: _norm_header(h) for k, h in mapping.columns.items()}
    for number, row in enumerate(ws.iter_rows(min_row=1, max_row=_HEADER_ROWS, values_only=True), start=1):
        headers = [_norm_header(v) for v in row]
        if all(wanted[k] in headers for k in REQUIRED):
            missing = [mapping.columns[k] for k, h in wanted.items() if h not in headers]
            if missing:
                raise MappingError("The export has no column " + ", ".join(f"'{h}'" for h in missing) +
                                   ": check the report or the mapping's [ski_bookings] columns.")
            return number, {k: headers.index(h) for k, h in wanted.items()}
    return None


def import_xlsx(path, mapping: BookingsMapping | str | Path | None = None) -> pd.DataFrame:
    """The report's Excel export -> one row per booking (COLUMNS, the optional ones only where the mapping has
    them). Reads only the columns the mapping names; a participant's name becomes initials and a key in memory.
    Raises MatchingOff (nothing read) while lesson-by-lesson matching is off, and MappingError when the mapping or
    the export doesn't fit."""
    if not C.SKI_AUDIT_PARTICIPANTS:
        raise MatchingOff(NOT_IMPORTED)
    if not skikey.enabled():
        raise MatchingOff(NO_KEY)
    if not isinstance(mapping, BookingsMapping):
        mapping = load_bookings_mapping(mapping)
    lacking = [k for k in REQUIRED if k not in mapping.columns]
    if lacking:
        raise MappingError("The mapping's [ski_bookings] columns need " + " and ".join(lacking) +
                           " before the export can be read.")
    keep_discipline = bool(C.SKI_AUDIT_DISCIPLINE) and "discipline" in mapping.columns

    from openpyxl import load_workbook  # only needed to import

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        found = None
        for ws in wb.worksheets:
            found = _find_header(ws, mapping)
            if found:
                break
        if not found:
            raise MappingError("The export has no header row with the mapping's date and status columns.")
        header, at = found
        lines = []
        last_day = last_half = ""
        for row in ws.iter_rows(min_row=header + 1, values_only=True):
            def cell(key):
                i = at.get(key)
                return row[i] if i is not None and i < len(row) else None

            day = _day(cell("date"))
            start = _start(cell("start")) if "start" in at else ""
            half = _half(cell("half"), start) if ("half" in at or start) else ""
            if day:
                last_day, last_half = day, half
            status = _text(cell("status"))
            if not status:
                continue  # a heading over a day's rows, a subtotal, a blank line or the report's footer
            if not day:  # a grouped report writes the day once, over its rows (TO CONFIRM)
                day, half = last_day, half or last_half
            if not day:
                continue
            name = _text(cell("participant"))
            lines.append({
                "raw_id": _text(cell("record_id")), "date": day, "half": half, "start": start,
                "section": section_of_campaign(cell("campaign")) if "campaign" in at else "",
                "equipment": _equipment(cell("equipment")) if "equipment" in at else "",
                "discipline": ski.discipline_of(_text(cell("discipline"))) if keep_discipline else "",
                "resort": resort_of(cell("resort")) if "resort" in at else "",
                "status": status, "group": "1" if "group" in at and _yes(cell("group")) else "",
                "named": bool(name), "initials": skikey.initials(name), "pkey": skikey.key(name),
                "created": _made(cell("created")) if "created" in at else "",
            })
    finally:
        wb.close()
    return _bookings(lines, mapping)


def _bookings(lines: list[dict], mapping: BookingsMapping) -> pd.DataFrame:
    """The export's rows -> one row per booking: rows sharing a record and half day are one booking (a group's
    participant rows are counted, never named)."""
    by_record = "record_id" in mapping.columns
    groups: dict[tuple, list[dict]] = {}
    for n, line in enumerate(lines):
        key = (line["raw_id"], line["date"], line["half"]) if by_record and line["raw_id"] else ("", n)
        groups.setdefault(key, []).append(line)
    counts = "participants" in _fields(mapping)
    out, seen = [], {}
    for key, parts in groups.items():
        first = parts[0]
        group = any(p["group"] == "1" for p in parts)
        row = {c: first.get(c, "") for c in COLUMNS}
        row["record_id"] = first["raw_id"] if _ID_RE.match(first["raw_id"]) else ""
        row["group"] = "1" if group else ""
        if group or len(parts) > 1:
            # Several people on one booking (a group's participant rows): their initials, and their keys as one
            # (skikey.join_keys), as the sheet keys a cell naming the same people. A group with no participant rows
            # has neither.
            named = [p for p in parts if p["named"]]
            row["initials"] = " & ".join(dict.fromkeys(p["initials"] for p in named if p["initials"]))
            row["pkey"] = skikey.join_keys(p["pkey"] for p in named)
        row["participants"] = str(sum(p["named"] for p in parts)) if group and counts else ""
        if by_record and first["raw_id"]:
            row["booking_key"] = _key(first["raw_id"], first["date"], first["half"])
        else:
            same = (row["date"], row["half"], row["start"], row["pkey"] or row["initials"], row["section"],
                    row["created"])
            seen[same] = seen.get(same, -1) + 1
            row["booking_key"] = _key(*same, seen[same])
        out.append(row)
    fields = _fields(mapping)
    columns = [c for c in COLUMNS if c not in OPTIONAL or c in fields]
    return pd.DataFrame(out, columns=COLUMNS)[columns].fillna("").astype(str)


def _fields(mapping: BookingsMapping) -> frozenset:
    """Which of OPTIONAL an import through this mapping has."""
    has = set(mapping.columns)
    out = {c for c in ("resort", "start", "equipment") if c in has}
    if "discipline" in has and C.SKI_AUDIT_DISCIPLINE:
        out.add("discipline")
    if {"record_id", "group", "participant"} <= has:
        out.add("participants")
    return frozenset(out)


def _status_word(status: str) -> str:
    known = set(skischema.BELONG_STATUSES) | set(skischema.NOT_BELONG_STATUSES) | {skischema.ALTERNATIVE_STATUS}
    if status in known:
        return status
    return "Cancelled" if status.casefold().startswith("cancelled") else "other"


def counts(frame: pd.DataFrame) -> str:
    """'12 bookings on 3 days · 10 Registered, 2 other': counts only, never a name, initials or a number from a
    cell. Statuses Roundup knows (skischema's tables) are named; any other is "other"."""
    if frame is None or frame.empty:
        return "0 bookings"
    n, days = len(frame), frame["date"].replace("", pd.NA).dropna().nunique()
    tally = frame["status"].map(_status_word).value_counts()
    words = ", ".join(f"{v} {k}" for k, v in sorted(tally.items(), key=lambda kv: (kv[0] == "other", -kv[1], kv[0])))
    groups = int((frame["group"] == "1").sum()) if "group" in frame else 0
    return (f"{n} booking{'s' if n != 1 else ''} on {days} day{'s' if days != 1 else ''}"
            + (f" ({groups} group{'s' if groups != 1 else ''})" if groups else "") + (f" · {words}" if words else ""))
