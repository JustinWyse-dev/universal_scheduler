"""Ski & Snowboard lesson coverage: the sheet where an instructor asks for someone to cover a lesson.

One row per request (skischema.COVERAGE_COLUMNS), imported with

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski-coverage "C:\\path\\Lesson coverage.xlsx"

into ski_coverage.csv. Only the columns whose heading is in HEADER_WORDS are read: the lesson's date, AM, PM or
full day, the resort, the section, the instructor, the sub, when it was asked for and when it was approved. A
reason column, the manager's initials and every other column are never read, so nothing in them can reach
Roundup.

- state: "approved" when the approved column is filled in (a date, a tick, "yes") or a cell Roundup reads has
  one of config.SKI_COVERAGE_APPROVED_FILLS; else "pending" when a sub has signed up; else "open".
- day and requested_on: "YYYY-MM-DD". A date typed without its year ("12/18") takes the year that puts it
  nearest the request's date (else today), so a January lesson asked for in December lands in the next year.
- half: "AM", "PM" or "" for a full day. resort: a config.SKI_RESORTS code, names through
  config.SKI_RESORT_ALIASES ("" is the home mountain). section: one of config.SKI_SECTIONS, or "".
- staff_id and sub_staff_id: the instructor and the sub, matched to the staff list in memory
  (ski_checkoffs.staff_matcher). A name that matches nobody, or more than one person, is counted and left ""
  (the request still stands). Names are never written.
- request_id: a stable hash of staff_id, day, half and requested_on (`request_id`).

HEADER_WORDS and the words for AM, PM, a full day, approved and no sub are TO CONFIRM once the real sheet's
profile (roundup/profile_exports.py) is in hand.
"""
from __future__ import annotations

import hashlib
import re
import warnings
from datetime import date, datetime, time

import pandas as pd
from dateutil import parser as dateparser  # pandas' own date parser

from .. import config as C
from .. import skischema
from .ski_checkoffs import is_mark, plain, staff_matcher

# The headings Roundup reads, by what they hold (matched whole, in plain words: "AM/PM" is "am pm"). A column
# whose heading isn't here is never read. Where two columns name one field, the heading earlier in its list wins
# ("Lesson date" over "Date", "Requested on" over "Timestamp"). TO CONFIRM against the real sheet.
HEADER_WORDS = {
    "day": ("lesson date", "date of lesson", "date of the lesson", "date", "day"),
    "half": ("am pm", "am pm full day", "am pm or full day", "am or pm", "am pm all day", "half day", "half",
             "time"),
    "resort": ("resort", "mountain", "location"),
    "section": ("section", "lesson section"),
    "instructor": ("instructor", "instructor name", "your name", "requested by", "name"),
    "sub": ("sub", "sub name", "substitute", "covered by", "covering instructor", "cover"),
    "requested_on": ("requested on", "date requested", "request date", "requested", "submitted", "timestamp"),
    "approved": ("approved", "approved on", "date approved", "approval date"),
}
# A heading row is looked for in a tab's first rows.
HEADER_SCAN = 20
# What the AM/PM column says for a whole day, and what the sub column says when nobody has signed up. TO CONFIRM.
FULL_DAY_WORDS = ("full day", "full", "all day", "day", "both", "am pm", "am and pm", "am pm full day")
NO_SUB_WORDS = ("none", "no", "no sub", "n a", "na", "tbd", "nobody", "open", "needed", "needs sub")
# The approved column filled in: a date, a tick, or one of these as its first word ("Approved by ..."). TO CONFIRM.
APPROVED_WORDS = ("yes", "y", "approved", "ok", "done", "x")
_DATE_START_RE = re.compile(r"^\s*(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?)\b")
# Text that may be a date: a month and a day ("12/18") or a word ("Dec 18"), never a lone number or a time.
_DATEISH_RE = re.compile(r"\d{1,2}\s*[/.-]\s*\d{1,2}|[a-z]{3}", re.I)
# A month and a day with no year, a weekday before them or not ("12/18", "Fri 12.18").
_MONTH_DAY_RE = re.compile(r"^(?:[a-z]{3,9}\.?,?\s+)?(\d{1,2})\s*[/.-]\s*(\d{1,2})$", re.I)
# A clock time at the start of a cell ("9:30", "1 PM", "9:30-11:30"), never a date ("12/18").
_CLOCK_RE = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?\s*m\b\.?)?(?![\d/:])", re.I)
_FIELD_OF = {word: (field, rank) for field, words in HEADER_WORDS.items() for rank, word in enumerate(words)}
_HALF_ORDER = {"AM": 0, "PM": 1, "": 2}


def request_id(staff_id: str, day: str, half: str, requested_on: str) -> str:
    """A request's stable id: the same instructor, day, half and request date give the same id in every import."""
    text = "|".join(str(x or "") for x in (staff_id, day, half, requested_on))
    return "cov-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def _iso(value, near: date | None = None) -> str:
    """A date cell or a date written as text -> 'YYYY-MM-DD'; '' when it isn't one. A date written without its
    year ("12/18", "Dec 18") takes the year that puts it nearest `near` (the request's date; else today)."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = " ".join(str(value or "").split())
    if not re.search(r"\d", text) or not _DATEISH_RE.search(text):
        return ""
    month_day = _MONTH_DAY_RE.match(text)
    try:
        if month_day:
            month, day = int(month_day[1]), int(month_day[2])
            if month > 12 >= day:  # written day first ("18/12")
                month, day = day, month
            found, yearless = date(2000, month, day), True  # 2000 has a Feb 29
        else:
            one = dateparser.parse(text, default=datetime(2000, 1, 1))
            other = dateparser.parse(text, default=datetime(2004, 1, 1))
            found, yearless = one.date(), one.year != other.year
    except (ValueError, OverflowError, TypeError):
        return ""
    if not yearless:
        return found.isoformat()
    if near is None:
        from ..data import mountain_today  # Utah's today, never the server's own date
        near = mountain_today()
    years = []
    for year in (near.year - 1, near.year, near.year + 1):
        try:
            years.append(found.replace(year=year))
        except ValueError:  # Feb 29 in a year without one
            continue
    return min(years, key=lambda d: abs((d - near).days)).isoformat() if years else ""


def _half(value) -> str:
    """'AM', 'PM' or '' (a full day, or not said). A clock time reads as its half: 8-11 the morning, 12 and
    1-7 the afternoon, as the sheet writes times without AM or PM."""
    if isinstance(value, datetime):
        value = value.time()
    if isinstance(value, time):
        return "AM" if value.hour < 12 else "PM"
    words = plain(value)
    if not words or words in FULL_DAY_WORDS:
        return ""
    has_am = bool(re.search(r"\b(am|a m|morning)\b", words))
    has_pm = bool(re.search(r"\b(pm|p m|afternoon)\b", words))
    if has_am != has_pm:
        return "AM" if has_am else "PM"
    clock = _CLOCK_RE.match(str(value))
    if clock and not has_am and not has_pm:
        hour = int(clock.group(1))
        if clock.group(3):
            return "AM" if clock.group(3).lower() == "a" and hour != 12 else "PM"
        return "AM" if 8 <= hour <= 11 else "PM"
    return ""


def resort_code(value) -> str:
    """'Deer Valley', 'DV' or 'Deer Valley Resort' -> 'DV' (config.SKI_RESORTS' codes, names through
    config.SKI_RESORT_ALIASES); '' for the home mountain or a resort Roundup doesn't know."""
    words = plain(value)
    if not words:
        return ""
    names = {plain(name): code for code, name in C.SKI_RESORTS.items()}
    names.update({plain(name): code for name, code in C.SKI_RESORT_ALIASES.items()})
    codes = {plain(code): code for code in C.SKI_RESORTS}
    if words in codes:
        return codes[words]
    if words in names:
        return names[words]
    padded = f" {words} "
    for name in sorted(names, key=len, reverse=True):
        if name and f" {name} " in padded:
            return names[name]
    found = [code for low, code in codes.items() if f" {low} " in padded]
    return found[0] if len(found) == 1 else ""


def section_of(value) -> str:
    """One of config.SKI_SECTIONS when the cell names it (alone or in a few words), else ''."""
    words = plain(value)
    if not words:
        return ""
    known = {plain(s): s for s in C.SKI_SECTIONS}
    if words in known:
        return known[words]
    found = [s for low, s in known.items() if f" {low} " in f" {words} "]
    return found[0] if len(found) == 1 else ""


def _approved(value) -> bool:
    if value is None or value is False:
        return False
    if value is True or isinstance(value, (datetime, date)):
        return True
    text = str(value).strip()
    if not text:
        return False
    words = plain(text).split()
    return is_mark(text) or bool(words and words[0] in APPROVED_WORDS) or bool(_DATE_START_RE.match(text))


def _fill(cell) -> str:
    """A cell's solid fill as openpyxl reads it ('FFD9EAD3'), or ''."""
    fill = getattr(cell, "fill", None)
    if fill is None or getattr(fill, "fill_type", None) in (None, "none"):
        return ""
    color = getattr(fill, "fgColor", None)
    rgb = getattr(color, "rgb", None)
    return rgb.upper() if getattr(color, "type", "") == "rgb" and isinstance(rgb, str) else ""


def _header(ws) -> tuple[int, dict[str, int]] | None:
    """(the heading row, the column of each field it names): the first of a tab's first rows with a date and an
    instructor heading, so no row under it is looked at here; None for a tab without one. Two headings for one
    field: the one earlier in HEADER_WORDS wins, then the column further left."""
    for r in range(1, min(ws.max_row, HEADER_SCAN) + 1):
        best: dict[str, tuple[int, int]] = {}  # field -> (rank, column)
        for c in range(1, ws.max_column + 1):
            found = _FIELD_OF.get(plain(ws.cell(r, c).value))
            if found and (found[0] not in best or found[1] < best[found[0]][0]):
                best[found[0]] = (found[1], c)
        if {"day", "instructor"} <= best.keys():
            return r, {field: c for field, (_, c) in best.items()}
    return None


def parse_sheet(ws, match) -> tuple[list[dict], set[str]]:
    """One tab -> (one dict per request, the names that matched nobody, in plain words, kept only to be counted).
    Only the cells under HEADER_WORDS headings are read."""
    head = _header(ws)
    if head is None:
        return [], set()
    row_no, cols = head
    approved_fills = {f.upper() for f in C.SKI_COVERAGE_APPROVED_FILLS}
    asked_by = set(HEADER_WORDS["instructor"])
    rows: list[dict] = []
    missed: set[str] = set()
    for r in range(row_no + 1, ws.max_row + 1):
        cells = {field: ws.cell(r, c) for field, c in cols.items()}
        value = {field: cell.value for field, cell in cells.items()}
        requested_on = _iso(value.get("requested_on"))
        day = _iso(value.get("day"), near=date.fromisoformat(requested_on) if requested_on else None)
        who = " ".join(str(value.get("instructor") or "").split())
        if not day or not plain(who) or plain(who) in asked_by:
            continue
        staff_id = match(who)
        if not staff_id:
            missed.add(plain(who))
        sub = " ".join(str(value.get("sub") or "").split())
        has_sub = bool(plain(sub)) and plain(sub) not in NO_SUB_WORDS
        sub_id = match(sub) if has_sub else ""
        if has_sub and not sub_id:
            missed.add(plain(sub))
        approved = _approved(value.get("approved")) or any(_fill(cell) in approved_fills for cell in cells.values())
        rows.append({
            "staff_id": staff_id, "day": day, "half": _half(value.get("half")),
            "resort": resort_code(value.get("resort")), "section": section_of(value.get("section")),
            "requested_on": requested_on,
            "state": "approved" if approved else ("pending" if has_sub else "open"), "sub_staff_id": sub_id,
        })
    return rows, missed


def parse_workbook(path, staff) -> tuple[pd.DataFrame, int]:
    """Every tab of the lesson coverage sheet -> (skischema.COVERAGE_COLUMNS, one row per request, and how many
    names matched nobody on the staff list). `staff` is the staff list (data.Snapshot.staff, or a {staff_id:
    name} mapping). Nothing is printed: the import says the counts."""
    from openpyxl import load_workbook  # optional dependency, only needed to import

    match = staff_matcher(staff)
    found: list[dict] = []
    missed: set[str] = set()
    with warnings.catch_warnings():
        # openpyxl's warnings can name a tab, and a tab can be named for a person: none reaches the console.
        warnings.simplefilter("ignore")
        wb = load_workbook(path, data_only=True)
        for ws in wb.worksheets:
            rows, unmatched = parse_sheet(ws, match)
            found.extend(rows)
            missed |= unmatched
    columns = list(skischema.COVERAGE_COLUMNS)
    if not found:
        return pd.DataFrame(columns=columns), len(missed)
    # A request copied to a second tab is one request: the furthest along (approved, then pending) is kept.
    rank = {"approved": 0, "pending": 1, "open": 2}
    kept: dict[tuple, dict] = {}
    unnamed: list[dict] = []
    for row in found:
        if not row["staff_id"]:
            unnamed.append(row)
            continue
        key = (row["staff_id"], row["day"], row["half"], row["requested_on"])
        if key not in kept or rank[row["state"]] < rank[kept[key]["state"]]:
            kept[key] = row
    seen: dict[str, int] = {}
    out = []
    for row in [*kept.values(), *unnamed]:
        rid = request_id(row["staff_id"], row["day"], row["half"], row["requested_on"])
        seen[rid] = seen.get(rid, 0) + 1
        out.append({**row, "request_id": rid if seen[rid] == 1 else f"{rid}-{seen[rid]}"})
    df = pd.DataFrame(out, columns=columns)
    df["_h"] = df["half"].map(_HALF_ORDER)
    df = df.sort_values(["day", "_h", "requested_on", "request_id"], kind="stable").drop(columns="_h")
    return df.reset_index(drop=True)[columns], len(missed)
