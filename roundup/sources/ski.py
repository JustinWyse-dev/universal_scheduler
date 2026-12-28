"""Ski & Snowboard daily schedule: the Excel workbook with one sheet per day.

Each day sheet has the weekday and date at the top, optional day banners
("New Hire Snowboard Training Day", "Session 1"), then a grid:

    INSTRUCTOR | AM | Volunteer | PM | Volunteer

An AM/PM cell is a participant lesson ("First Last BI SKI (28082)"), a shared
program or training ("Team Flyers AM", "RIT (2) Day 1"), SUPERVISOR or OFF.
Rows under FLEX are on-call instructors; rows with no instructor are lessons
still needing one. The sheet's key (A: "Key:") ends the grid.

Data minimization happens here, at import:
- participant names become initials (config.MASK_PARTICIPANT_NAMES);
- equipment and support notes (bi-ski, mono, slider, kart, VI…) and
  volunteer numbers are dropped;
- request markers from the sheet's key become plain notes: (r) "Requested
  this instructor"; (m), (f) and (c) "Instructor preference on file" (which
  preference, and why, is never kept);
- the side columns (group rosters) are only counted: a roster under a
  program's name becomes that program's head count. Names are never stored,
  and unlabeled lists and "… STAFF" lists (partner staff) are skipped.

FLEX rows are flex instructors: they work only what they're given that day
(no regular shift). Each becomes a "flex" marker for the day; one with nothing
assigned becomes "on call", so the board can show who is free to step in.

What else each row carries (roundup/skischema.SHEET_COLUMNS, after the ten
above), for the Audit, the ski TV board and Who could cover:
- start: the lesson's start time ("09:30"), from a time in its cell or the
  start-time heading over its group (START_TIME_RE), else "". The lesson's
  event starts then (lesson_window; else at its half day's start), so every
  page shows the sheet's time;
- section: the section heading over it (config.SKI_SECTIONS: a row whose first
  filled cell is one of them starts that section; FLEX and the rows under the
  grid start none);
- lesson_type: a lesson's section-level type (config.SKI_LESSON_TYPES; every
  equipment lesson is "Equipment"), never more. The lesson's event title says
  it ("Equipment lesson · R.B.", lesson_title); the row keeps its own title;
- fill: what its cell's fill marks (config.SKI_FILLS, "other" for any fill
  they don't name, "" for none). The fill the front desk highlights arrivals
  with (config.SKI_DESK_FILLS) reads as none: Roundup never reads a highlight
  as a check-in (check-in is Roundup's own, roundup/checkin.py), and the
  desk's colour must never read as no_instructor, needs_volunteer, offered
  (AUD-03) or session;
- below_grid: "1" for a row under the day's grid (BELOW_GRID_WORDS heads it):
  the sheet's record of a cancellation. Such a row is "cancelled", is never a
  lesson that needs an instructor and makes no event;
- resort: the resort's code (config.SKI_RESORTS, names through
  config.SKI_RESORT_ALIASES; "" is the home mountain);
- hoc: "1" when the cell held a number like a HandsOn Connect appointment's
  (the number itself is dropped, as before);
- initials and pkey: the participant's initials, and their key
  (roundup/skikey.py; "" while lesson-by-lesson matching is off). Two
  participants in one cell: "A.B. & C.D.", and their keys sorted and joined
  by "+" (skikey.combined). A program cell that names a participant
  ("SOAR - Jo Smith VI") carries them too: it is that person's lesson;
- discipline: a generic term (DISCIPLINE_WORDS) from the equipment and support
  words, kept only with config.SKI_AUDIT_DISCIPLINE on (parse_sheet's
  `disciplines`), else "";
- tab: the workbook tab it came from.
A participant's name is only ever in memory, long enough to make their
initials and key.

`parse_workbook()` writes the cleaned snapshot rows; `load()` turns the
snapshot CSV into events (`load(..., rows=True)` also returns the rows, each
with its event's id).
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from .. import config as C
from .. import skikey, skischema
from .common import clean_subject, staff_id_for
from .outlook import _GROUPISH_RE

SNAPSHOT_COLUMNS = list(skischema.SHEET_COLUMNS)
SOURCE = "ski_schedule"
_WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
# Text that marks a shared program, team, group or training rather than one participant.
_PROGRAM_RE = re.compile(
    r"training|new hire|\brit\b|\bteam\b|club|camp|clinic|session\s*\d|orientation|meeting|\brace\b|"
    r"flyers|howlers|tether|supervis|lesson plan|soar|recovery|\bgroup\b|academy", re.I)
# Equipment, support and booking notes: never kept.
_NOTE_TOKENS_RE = re.compile(
    r"\bbi[\s-]*ski\b|\bbi\b|\bmono\b|\bslider\b|\bkart\b|\bbike\b|\btct\b|\bss\b|\bvi\b|\bpeer\b|\bshadow\b|"
    r"\bm/u\b|\bcxl\b|\bsess(?:ion)?\b|\bsb\b|\bsnowboard\b|\bski\b|\badd\b|\bcs\b|\binstr?\b|"
    r"\((?:[^)]*)\)|\b\d{3,}\b|[*?!]+", re.I)
_RESORT_RE = re.compile(r"\b(" + "|".join(C.SKI_RESORTS) + r")\b")
# Resort names written out ("Deer Valley"): config.SKI_RESORT_ALIASES, longest first.
_ALIASES = {re.sub(r"\s+", " ", k).casefold(): v for k, v in C.SKI_RESORT_ALIASES.items()}
_RESORT_NAME_RE = (re.compile(r"\b(?:" + "|".join(re.escape(k).replace(r"\ ", r"\s+")
                                                  for k in sorted(C.SKI_RESORT_ALIASES, key=len, reverse=True))
                              + r")\b", re.I) if C.SKI_RESORT_ALIASES else None)
_VOL_SPLIT_RE = re.compile(r"\s*(?:\+|&|/|,|\band\b)\s*", re.I)
# Request markers (the sheet's key): (r) = asked for this instructor; (m), (f), (c) = an instructor preference.
_REQUESTED_RE = re.compile(r"\(\s*r\s*\)|®", re.I)
_PREFERENCE_RE = re.compile(r"\(\s*[mfc]\s*\)|©", re.I)
REQUESTED_NOTE = "Requested this instructor"
REQUESTED_OPEN_NOTE = "An instructor was requested: check the ski sheet"
PREFERENCE_NOTE = "Instructor preference on file: check the ski sheet before reassigning"
FLEX_NOTE = "Listed under FLEX on the ski sheet."
ON_CALL_NOTE = "Listed under FLEX with nothing assigned: free to cover."
NOT_STAFFED_NOTE = "NOT STAFFED: needs an instructor"
# Side columns: rosters sit in F..M under a program's name.
_SIDE_COLUMNS = range(6, 14)

# The sheet's layout words, TO CONFIRM against the real sheet (the export profile, roundup/profile_exports.py):
# - a row whose first filled cell is one of these ends the day's grid, and every row after it (up to the Key or
#   the next day) is the sheet's record of a cancellation (below_grid "1");
BELOW_GRID_WORDS = ("cancelled", "canceled", "cancellation", "cancelation", "cancellations", "cancelations",
                    "cancelled lessons", "canceled lessons", "cxl")
# - a start time, alone in a row's cells (a heading over its group of lessons) or inside a lesson's cell: 9:30,
#   9:30 AM, 1:00 pm, 10am (a whole hour only with am or pm written on it: "Session 2 PM" is no time). Without AM
#   or PM, 1:00 to 6:59 is in the afternoon; a time outside START_HOURS is none.
START_TIME_RE = re.compile(
    r"(?<![\d:])(?P<h>\d{1,2}):(?P<m>[0-5]\d)(?::[0-5]\d)?(?:\s*(?P<ap>[AaPp])\.?[Mm]\b\.?)?(?![\d:])"
    r"|(?<![\d:])(?P<h2>\d{1,2})(?P<ap2>[AaPp])\.?[Mm]\b\.?")
_AFTERNOON_HOURS = range(1, 7)
START_HOURS = range(6, 21)
# What may sit between the two times of a range ("9:30 - 11:30", "9:30 to 11:30").
_RANGE_REST_RE = re.compile(r"[\s\-–—]*(?:to[\s\-–—]*)?", re.I)
# What may follow a below-grid heading on its row: a count, a date or marks ("Cancelled (3)", "CANCELLED 12/7:").
_HEADING_TAIL_RE = re.compile(r"(?P<word>[^\d(]*?)[\s\d/().:,\-–]*")
# A number like a HandsOn Connect appointment's in a cell: only that there was one is kept (hoc "1").
_APPOINTMENT_RE = re.compile(r"(?<![\d:])\d{4,}(?![\d:])")
# The equipment and support words a lesson's cell carries, as generic terms (the catalog's [[ski_checkoff]]
# disciplines), first match first. TO CONFIRM against the real sheet. Kept only for the managers' Audit, and only
# with config.SKI_AUDIT_DISCIPLINE on.
DISCIPLINE_WORDS = (
    ("bi-ski", re.compile(r"\bbi[\s-]*ski\b|\bbi\b", re.I)),
    ("mono-ski", re.compile(r"\bmono(?:[\s-]*ski)?\b", re.I)),
    ("two-track", re.compile(r"\b(?:2|two)[\s-]*(?:t|track)\b", re.I)),
    ("ski bike", re.compile(r"\b(?:ski[\s-]*)?bike\b", re.I)),
    ("slider", re.compile(r"\bslider\b", re.I)),
    ("snowboard", re.compile(r"\bsnowboard\b|\bsb\b", re.I)),
    ("VI", re.compile(r"\bvi\b|\bvisual(?:ly)?\b", re.I)),
)
# Adaptive equipment: such a lesson's type is "Equipment", whatever its section.
_EQUIPMENT_RE = re.compile(r"\bbi[\s-]*ski\b|\bbi\b|\bmono\b|\bslider\b|\bkart\b|\bbike\b", re.I)
_SESSION_RE = re.compile(r"\bsess(?:ion)?\b", re.I)
_SNOWBOARD_RE = re.compile(r"\bsb\b|snowboard", re.I)


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"\s+", " ", str(value)).strip()


def clean_person(text: str) -> str:
    """Instructor or volunteer name without notes, numbers or markers."""
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\b(?:add|shadow|peer|am or pm)\b|\d+|[*?]", " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip(" -.,")


def volunteer_names(text: str) -> list[str]:
    names = []
    for part in _VOL_SPLIT_RE.split(text or ""):
        name = clean_person(part)
        if name and re.search(r"[A-Za-z]{2}", name) and not name.lower().startswith("no "):
            names.append(name)
    return names


def _initials(name: str) -> str:
    return skikey.initials(name)


def resort_code(text) -> str:
    """The resort a cell or a value names: its code (config.SKI_RESORTS), a name through
    config.SKI_RESORT_ALIASES, or "" (the home mountain, or none named)."""
    text = str(text or "")
    code = _RESORT_RE.search(text)
    if code:
        return code.group(1)
    named = _RESORT_NAME_RE.search(text) if _RESORT_NAME_RE else None
    return _ALIASES.get(re.sub(r"\s+", " ", named.group(0)).casefold(), "") if named else ""


def discipline_of(text) -> str:
    """'Jo Smith BI SKI' -> 'bi-ski': the first generic term (DISCIPLINE_WORDS) the text names, or ""."""
    for term, pattern in DISCIPLINE_WORDS:
        if pattern.search(str(text or "")):
            return term
    return ""


def lesson_type_of(text, section: str = "") -> str:
    """A lesson's section-level type (config.SKI_LESSON_TYPES): Equipment for every equipment lesson, then
    Session, Snowboard or Ski. Never a discipline."""
    text = str(text or "")
    if section == "Equipment" or _EQUIPMENT_RE.search(text):
        return "Equipment"
    if section == "Session" or _SESSION_RE.search(text):
        return "Session"
    return "Snowboard" if _SNOWBOARD_RE.search(text) else "Ski"


def _to_clock(hour: int, minute: int, ampm: str | None) -> str:
    if ampm:
        if not 1 <= hour <= 12:
            return ""
        hour = hour % 12 + (12 if ampm.lower() == "p" else 0)
    elif hour in _AFTERNOON_HOURS:
        hour += 12
    return f"{hour:02d}:{minute:02d}" if hour in START_HOURS else ""


def _clock_match(m: re.Match) -> str:
    if m.group("h") is not None:
        return _to_clock(int(m.group("h")), int(m.group("m")), m.group("ap"))
    return _to_clock(int(m.group("h2")), 0, m.group("ap2"))


def clock_of(value) -> str:
    """A cell that holds only a time (an Excel time, or text such as "9:30 AM") -> "HH:MM", else "". A time read
    as 1:00 to 6:59 is in the afternoon, as in text ("1:00" typed into a sheet reads 1:00 AM)."""
    if isinstance(value, datetime):
        excel_day = value.year < 1901  # a time typed into a cell Excel dates 1899-12-30
        return _to_clock(value.hour, value.minute, None) if excel_day or value.time() != time(0) else ""
    if isinstance(value, time):
        return _to_clock(value.hour, value.minute, None)
    if isinstance(value, date):
        return ""
    text = _text(value)
    m = START_TIME_RE.fullmatch(text)
    if m:
        return _clock_match(m)
    # A time range heading a group ("9:30 - 11:30", "9:30 to 11:30"): its first time.
    found = list(START_TIME_RE.finditer(text))
    if found and _RANGE_REST_RE.fullmatch(START_TIME_RE.sub(" ", text)):
        return _clock_match(found[0])
    return ""


def clock_in(text: str) -> tuple[str, str]:
    """('Jo Smith 9:30 AM BI SKI') -> ('09:30', 'Jo Smith BI SKI'): the first time in a cell, and the cell without
    it ("" and the text unchanged when it has none)."""
    for m in START_TIME_RE.finditer(text or ""):
        clock = _clock_match(m)
        if clock:
            return clock, re.sub(r"\s+", " ", text[:m.start()] + " " + text[m.end():]).strip()
    return "", text or ""


def _describe(text: str, mask: bool = True, assigned: bool = True) -> tuple[str, str, str, str, list[str]]:
    """describe_lesson's four, and the participants' names (for their initials and keys only; never kept)."""
    requested, preference = bool(_REQUESTED_RE.search(text)), bool(_PREFERENCE_RE.search(text))
    status = "cancelled" if re.search(r"\bcxl\b", text, re.I) else "confirmed"
    kind = "Snowboard lesson" if re.search(r"\bsb\b|snowboard", text, re.I) else "Ski lesson"
    if re.search(r"\bsess(ion)?\b", text, re.I):
        kind = "Session lesson"
    notes = []
    location = C.SKI_DEFAULT_LOCATION
    resort = resort_code(text)
    if resort:
        location = "Offsite"
        notes.append(f"At {C.SKI_RESORTS.get(resort, resort)}")
    text = _RESORT_RE.sub(" ", text)
    if _RESORT_NAME_RE:
        text = _RESORT_NAME_RE.sub(" ", text)
    if re.search(r"\bm/u\b", text, re.I):
        notes.append("Make-up lesson")
    if requested:
        notes.append(REQUESTED_NOTE if assigned else REQUESTED_OPEN_NOTE)
    if preference:
        notes.append(PREFERENCE_NOTE)
    names = []
    for part in re.split(r"\s*(?:&|\band\b|\+)\s*", _NOTE_TOKENS_RE.sub(" ", text), flags=re.I):
        name = re.sub(r"[^A-Za-z' -]", " ", part)
        name = re.sub(r"\s+", " ", name).strip(" -'")
        if re.search(r"[A-Za-z]{2}", name):
            names.append(name)
    who = " & ".join(_initials(n) if mask else n for n in names)
    return (f"{kind} · {who}" if who else kind), location, status, "; ".join(notes), names


def describe_lesson(text: str, mask: bool = True, assigned: bool = True) -> tuple[str, str, str, str]:
    """'Jo Smith BI SKI DV (r)' -> (title, location, status, notes). Support details never survive."""
    return _describe(text, mask, assigned)[:4]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


_TRAINING_RE = re.compile(r"training|new hire|\brit\b|clinic|orientation", re.I)


def _looks_personal(text: str) -> bool:
    """'Jo Smith BI SKI' -> True: a person's name once notes are removed, with no program words."""
    if _PROGRAM_RE.search(text) or _GROUPISH_RE.search(text):
        return False
    words = re.sub(r"[^A-Za-z' -]", " ", _NOTE_TOKENS_RE.sub(" ", text)).split()
    return 1 <= len(words) <= 4 and all(w[:1].isupper() for w in words)


def _program_parts(text: str, banners: list[str], mask: bool = True) -> tuple[str, list[str]]:
    """_program_title's title, and the participant's name when the cell names one (in memory only)."""
    n = _norm(text)
    for b in banners:
        nb = _norm(b)
        if nb and (n.startswith(nb) or nb.startswith(n)):
            return clean_subject(b), []
    text = re.sub(r"\(\s*\d+\s*\)", "", text)
    parts = re.split(r"\s*[-–]\s+|\s+[-–]\s*", text, maxsplit=1)
    if len(parts) == 2 and not _TRAINING_RE.search(text) and _looks_personal(parts[1]):
        lesson_title, _, _, _, names = _describe(parts[1], mask)
        who = lesson_title.split(" · ", 1)[1] if " · " in lesson_title else ""
        return clean_subject(parts[0]).strip() + (f" · {who}" if who else ""), names
    return clean_subject(text).strip(), []


def _program_title(text: str, banners: list[str], mask: bool = True) -> str:
    """Use the day banner's wording when a cell is a shortened copy of it.

    A group cell that names a participant after a dash ("SOAR - Jo Smith VI")
    keeps the group and the participant's initials only.
    """
    return _program_parts(text, banners, mask)[0]


def _is_program(text: str, banners: list[str], repeated: set[str]) -> bool:
    n = _norm(text)
    if not n:
        return False
    if _PROGRAM_RE.search(text) or _GROUPISH_RE.search(text):
        return True
    if any(_norm(b) and (n.startswith(_norm(b)) or _norm(b).startswith(n)) for b in banners):
        return True
    # Two instructors on the same cell text: a shared program, unless it's one participant's name.
    return n in repeated and not _looks_personal(text)


def _as_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _text(value)
    if not re.fullmatch(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}", text):
        return None
    try:
        return pd.Timestamp(text).date()
    except (ValueError, TypeError):
        return None


def _sheet_date(ws) -> date | None:
    for row in ws.iter_rows(min_row=1, max_row=6, max_col=3):
        a = _text(row[0].value).upper()
        if a in _WEEKDAYS:
            b = row[1].value
            if isinstance(b, datetime):
                return b.date()
            if isinstance(b, date):
                return b
            try:
                return pd.Timestamp(str(b)).date()
            except (ValueError, TypeError):
                return None
    return None


def _full_day_cells(ws) -> set[int]:
    """Rows whose AM cell is merged across the PM column (one assignment for the whole day)."""
    rows = set()
    for rng in ws.merged_cells.ranges:
        if rng.min_col <= 2 and rng.max_col >= 4:
            rows.update(range(rng.min_row, rng.max_row + 1))
    return rows


def _layout_word(text: str) -> str:
    """'CANCELLED:' -> 'cancelled': a heading as the layout words are written."""
    return re.sub(r"\s+", " ", text).strip(" :-–.").casefold()


def below_heading(text) -> bool:
    """'CANCELLED:', 'Cancellations (3)', 'Cancelled 12/7' -> True: one of BELOW_GRID_WORDS with nothing after it
    but a count, a date or marks. A lesson cell marked "cxl Jo Smith" is a cancelled lesson, never the heading."""
    m = _HEADING_TAIL_RE.fullmatch(_layout_word(str(text or "")))
    return bool(m) and m.group("word").strip() in BELOW_GRID_WORDS


def section_of(text) -> str:
    """'PRIORITY BOOKING' -> 'Priority Booking' (config.SKI_SECTIONS, as config writes it), or ""."""
    word = _layout_word(str(text or ""))
    return next((s for s in C.SKI_SECTIONS if s.casefold() == word), "")


def fill_of(cell) -> str:
    """What a cell's fill marks: config.SKI_FILLS by its ARGB as openpyxl reads it (fgColor.rgb; the same color
    with another alpha counts too), "" for no fill or white, "other" for any fill the settings don't name.
    A fill the front desk highlights arrivals with (config.SKI_DESK_FILLS, matched the same way) is "" before
    SKI_FILLS is looked at: Roundup never reads a highlight as a check-in, and the desk's colour must never read
    as no_instructor, needs_volunteer, offered (AUD-03) or session."""
    fill = getattr(cell, "fill", None)
    if fill is None or getattr(fill, "patternType", None) in (None, "none"):
        return ""
    color = getattr(fill, "fgColor", None)
    rgb = getattr(color, "rgb", None) if getattr(color, "type", "rgb") == "rgb" else None
    if not isinstance(rgb, str) or not re.fullmatch(r"[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?", rgb):
        return "other"  # a theme or indexed color: a fill the settings can't name
    rgb = rgb.upper()
    desk = {str(k).upper() for k in C.SKI_DESK_FILLS}
    if rgb in desk or rgb[-6:] in {k[-6:] for k in desk}:
        return ""
    if rgb in C.SKI_FILLS:
        return C.SKI_FILLS[rgb]
    if rgb[-6:] == "FFFFFF":
        return ""
    return {k.upper()[-6:]: v for k, v in C.SKI_FILLS.items()}.get(rgb[-6:], "other")


def _heading_starts(values: list, texts: list[str]) -> dict[str, str] | None:
    """A start-time heading row (every filled cell in A..E a time): the start it gives each half (a time in the
    AM column for AM, in the PM column for PM, in column A for the half its clock falls in). None otherwise."""
    filled = [(i, v) for i, (v, t) in enumerate(zip(values, texts)) if t]
    if not filled or not all(clock_of(v) for _, v in filled):
        return None
    out: dict[str, str] = {}
    for i, v in filled:
        clock = clock_of(v)
        if i == 1:
            out["AM"] = clock
        elif i == 3:
            out["PM"] = clock
        elif i == 0:
            out["AM" if clock < "12:00" else "PM"] = clock
    return out


def _who(names: list[str]) -> tuple[str, str]:
    """(initials, pkey) for a cell's participants: "A.B. & C.D." in the cell's order, and their keys (skikey.combined:
    sorted and joined by "+", as a Salesforce booking for the same people is keyed), or "" without a key."""
    return " & ".join(skikey.initials(n) for n in names), skikey.combined(names)


def parse_sheet(ws, mask: bool = True, *, disciplines: bool | None = None) -> list[dict]:
    """One day sheet -> its rows (SNAPSHOT_COLUMNS). `disciplines`: keep each lesson's discipline (None:
    config.SKI_AUDIT_DISCIPLINE, read now)."""
    day = _sheet_date(ws)
    if day is None:
        return []
    header = None
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 15), max_col=1):
        if _text(row[0].value).upper() == "INSTRUCTOR":
            header = row[0].row
            break
    if header is None:
        return []
    keep_discipline = C.SKI_AUDIT_DISCIPLINE if disciplines is None else bool(disciplines)
    tab = _text(ws.title)
    banners = [_text(ws.cell(r, 2).value) for r in range(3, header) if _text(ws.cell(r, 2).value)]
    full_day = _full_day_cells(ws)

    # Each grid row: its instructor, whether it is under FLEX, its AM and PM cells (text, volunteers), whether its
    # AM cell runs across the day, and where it sits: under the grid or not, its section, its group's start times
    # and its cells' fills.
    grid: list[dict] = []
    flex = below = False
    section = ""
    starts = {"AM": "", "PM": ""}
    for r in range(header + 1, ws.max_row + 1):
        a = _text(ws.cell(r, 1).value)
        if a.lower().startswith("key"):
            break
        values = [ws.cell(r, c).value for c in range(1, 6)]
        texts = [_text(v) for v in values]
        if a.upper() in _WEEKDAYS and _as_date(values[1]) is not None:
            break  # the next day starts here
        first = next((t for t in texts if t), "")
        if first and below_heading(first):
            below, section, starts = True, "", {"AM": "", "PM": ""}
            continue
        cells = {"AM": (texts[1], texts[2]), "PM": (texts[3], texts[4])}
        if a.upper() == "FLEX" and not any(t for t, _ in cells.values()):
            flex, section, starts = True, "", {"AM": "", "PM": ""}
            continue
        named = section_of(first)
        if named:  # a section's heading, with its group's start times beside it when it gives them
            section, flex, starts = named, False, {"AM": "", "PM": ""}
            at = texts.index(first)
            starts.update(_heading_starts([v if i > at else None for i, v in enumerate(values)],
                                          [t if i > at else "" for i, t in enumerate(texts)]) or {})
            continue
        heading = _heading_starts(values, texts)
        if heading is not None:
            starts.update(heading)
            continue
        if not a and not any(t for t, _ in cells.values()):
            continue
        grid.append({"instructor": clean_person(a), "flex": flex, "cells": cells, "whole_day": r in full_day,
                     "below": below, "section": section, "starts": dict(starts),
                     "fills": {"AM": fill_of(ws.cell(r, 2)), "PM": fill_of(ws.cell(r, 4))}})

    # Text used by two or more instructors in the same half is a shared program (the grid's own rows only).
    repeated: set[str] = set()
    for half in ("AM", "PM"):
        seen: dict[str, int] = {}
        for g in grid:
            n = _norm(g["cells"][half][0]) if not g["below"] else ""
            if n:
                seen[n] = seen.get(n, 0) + 1
        repeated |= {n for n, k in seen.items() if k > 1}

    rows: list[dict] = []

    def add(half, kind, title, instructor="", volunteers=(), location=C.SKI_DEFAULT_LOCATION,
            status="confirmed", notes="", **extra):
        row = dict.fromkeys(SNAPSHOT_COLUMNS, "")
        row.update({"date": day.isoformat(), "half": half, "kind": kind, "title": title,
                    "instructor": instructor, "volunteers": "; ".join(volunteers), "location": location,
                    "status": status, "notes": notes, "booked": "", "tab": tab, **extra})
        rows.append(row)

    def cell(g: dict, half: str, text: str, fill: str, instructor: str, vols: list[str], known: set[str]) -> None:
        """A lesson or program cell -> its row: on the grid as before, or under it as a cancellation (status
        "cancelled", never "NOT STAFFED"). A program cell that names a participant ("SOAR - Jo Smith VI") is that
        participant's lesson too: it keeps their initials, key, type and discipline."""
        clock, plain = clock_in(text)
        extra = {"start": clock or g["starts"].get(half, ""), "section": g["section"], "fill": fill,
                 "resort": resort_code(text), "hoc": "1" if _APPOINTMENT_RE.search(text) else "",
                 "below_grid": "1" if g["below"] else ""}

        def kind_of(names: list[str]) -> dict:
            initials, pkey = _who(names)
            return {"initials": initials, "pkey": pkey,
                    "lesson_type": lesson_type_of(text, g["section"]) if names else "",
                    "discipline": discipline_of(text) if names and keep_discipline else ""}

        if _is_program(text, banners, known):
            title, names = _program_parts(text, banners, mask)
            if not g["below"]:
                used_programs.add(_norm(title))
            add(half, "program", title, instructor, vols, status="cancelled" if g["below"] else "confirmed",
                **extra, **kind_of(names))
            return
        title, location, status, notes, names = _describe(plain, mask, assigned=bool(instructor))
        if g["below"]:
            status = "cancelled"
        elif not instructor:
            notes = "; ".join(x for x in (NOT_STAFFED_NOTE, notes) if x)
        add(half, "lesson", title, instructor, vols, location, status, notes, **extra,
            **{**kind_of(names), "lesson_type": lesson_type_of(text, g["section"])})

    used_programs = set()
    flexed = set()
    for g in grid:
        instructor, is_flex, cells, whole_day = g["instructor"], g["flex"], g["cells"], g["whole_day"]
        halves = ["AM", "PM"]
        texts = {h: cells[h][0] for h in halves}
        fills = dict(g["fills"])
        if whole_day and texts["AM"] and not texts["PM"]:
            texts["PM"], fills["PM"] = texts["AM"], fills["AM"]
        if g["below"]:  # the sheet's record of a cancellation: a lesson or program, never a shift, flex or OFF
            for half in halves:
                text = texts[half]
                if text and text.upper() != "OFF" and not text.upper().startswith("SUPERVISOR"):
                    cell(g, half, text, fills[half], instructor, volunteer_names(cells[half][1]), set())
            continue
        if is_flex and instructor and instructor not in flexed:
            flexed.add(instructor)
            idle = not any(t for t, _ in cells.values())
            add("DAY", "flex", "Flex (on call)" if idle else "Flex", instructor,
                notes=ON_CALL_NOTE if idle else FLEX_NOTE)
        working = []
        for half in halves:
            text, vol_text = texts[half], cells[half][1]
            vols = volunteer_names(vol_text)
            if text.upper() == "OFF":
                if instructor:
                    add(half, "off", "Time off", instructor)
                continue
            if text.upper().startswith("SUPERVISOR"):
                if instructor:
                    working.append((half, "Supervisor"))
                continue
            if not text:
                if instructor and not is_flex:
                    working.append((half, ""))
                continue
            if instructor and not is_flex:
                working.append((half, ""))
            cell(g, half, text, fills[half], instructor, vols, repeated)
        for half, role in working:
            add(half, "shift", "Supervisor" if role else "Instructor", instructor)
    for b in banners:
        title = clean_subject(b)
        if title and _norm(title) not in used_programs and not any(
                _norm(title).startswith(u) or u.startswith(_norm(title)) for u in used_programs if u):
            add("DAY", "banner", title)
    counts = roster_counts(ws, {r["title"] for r in rows if r["kind"] in ("program", "banner")
                                and r["below_grid"] != "1"})
    for r in rows:
        if r["kind"] in ("program", "banner") and r["below_grid"] != "1" and r["title"] in counts:
            r["booked"] = str(counts[r["title"]])
    return rows


def roster_counts(ws, titles: set[str]) -> dict[str, int]:
    """How many people are listed under each program's name in the side columns.

    A block is a cell naming exactly one of the day's programs, then the
    non-empty cells below it. Only the count is kept; the cells themselves are
    never returned. Unlabeled lists, "… STAFF" lists and labels that could be
    more than one program are skipped.
    """
    by_norm = {_norm(t): t for t in titles if _norm(t)}
    counts: dict[str, int] = {}
    for c in _SIDE_COLUMNS:
        r = 1
        while r <= ws.max_row:
            label = _text(ws.cell(r, c).value)
            n = _norm(label)
            hits = [t for k, t in by_norm.items() if n and "staff" not in n.split() and (
                k == n or ((k.startswith(n + " ") or n.startswith(k + " ")) and len(n.split()) >= 2))]
            if len(hits) != 1:
                r += 1
                continue
            size, rr = 0, r + 1
            while rr <= ws.max_row and _text(ws.cell(rr, c).value):
                size += 1
                rr += 1
            if size:
                counts[hits[0]] = counts.get(hits[0], 0) + size
            r = rr
    return counts


def parse_workbook(path, mask: bool = True, *, disciplines: bool | None = None) -> pd.DataFrame:
    """All day sheets -> cleaned snapshot rows (no participant details)."""
    from openpyxl import load_workbook  # optional dependency, only needed to import

    wb = load_workbook(path, data_only=True)
    rows = []
    for ws in wb.worksheets:
        rows.extend(parse_sheet(ws, mask, disciplines=disciplines))
    return pd.DataFrame(rows, columns=SNAPSHOT_COLUMNS)


# ---------------------------------------------------------------------------
# Snapshot CSV -> events
# ---------------------------------------------------------------------------
def _ts(day: date, t: time) -> pd.Timestamp:
    return pd.Timestamp(datetime.combine(day, t))


def _window(day: date, half: str, shift: bool = False) -> tuple[pd.Timestamp, pd.Timestamp]:
    table = C.SKI_SHIFT_HALVES if shift else C.SKI_HALF_DAYS
    if half == "DAY":
        return _ts(day, table["AM"][0]), _ts(day, table["PM"][1])
    return _ts(day, table[half][0]), _ts(day, table[half][1])


_HHMM_RE = re.compile(r"(\d{1,2}):(\d{2})")


def lesson_window(day: date, half: str, start="") -> tuple[pd.Timestamp, pd.Timestamp]:
    """A lesson's start and end: its row's own start (the sheet's start column, "HH:MM": a time in its cell or the
    start-time heading over its group) on its day, to its half day's end (config.SKI_HALF_DAYS). A row with no start
    takes its half day's start; one that starts at or after its half day's end keeps the half day's length. So every
    page shows the sheet's time (owner, Dec 23, 2026): the sheet says when the lesson meets."""
    begin, finish = _window(day, half)
    found = _HHMM_RE.fullmatch(str(start or "").strip())
    if found and int(found.group(1)) < 24 and int(found.group(2)) < 60:
        own = _ts(day, time(int(found.group(1)), int(found.group(2))))
        finish = finish if own < finish else own + (finish - begin)
        begin = own
    return begin, finish


def lesson_title(title, lesson_type="") -> str:
    """'Ski lesson · R.B.' with lesson_type "Equipment" -> 'Equipment lesson · R.B.': the title every page shows, its
    kind the row's section-level type (config.SKI_LESSON_TYPES), the word the ski TV board and the Ski lessons page
    say. A row with no type, or a title that isn't "<kind> lesson ...", is left as it is. The sheet's row keeps its
    own title: the lesson's event id and its check-in key (checkin.lesson_keys) are made from that one."""
    title, kind = str(title or ""), str(lesson_type or "").strip()
    head, sep, rest = title.partition(" · ")
    if not kind or not head.casefold().endswith(" lesson"):
        return title
    return f"{kind} lesson{sep}{rest}"


def shift_window(day: date, half: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    """A half day's shift hours (config.SKI_SHIFT_HALVES; "DAY" for both): what an OFF on the sheet covers."""
    return _window(day, half, shift=True)


def _eid(*parts) -> str:
    return "ski:" + hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


def _booked(parts: list[dict]) -> int | None:
    """Roster head count for a program (None when the sheet lists no roster for it)."""
    vals = []
    for p in parts:
        text = str(p.get("booked") or "").strip()
        if text:
            try:
                vals.append(int(float(text)))
            except ValueError:
                continue
    return max(vals) if vals else None


def _base(**kw) -> dict:
    ev = {"source": SOURCE, "web_link": "", "department": "Ski & Snowboard",
          "program": C.PROGRAMS["SKI"]["name"], "program_code": "SKI", "all_day": False,
          "buffer_before_min": 0, "buffer_after_min": 0, "location": C.SKI_DEFAULT_LOCATION,
          "rooms": [], "vehicles": [], "equipment": [], "group_name": "", "status": "confirmed",
          "manager_approved": False, "parse_confidence": "high", "notes": "",
          "calendar": "Ski & Snowboard schedule", "tags": []}
    ev.update(kw)
    return ev


def base_event(**kw) -> dict:
    """A Ski & Snowboard event shaped as the sheet's are, with `kw` laid over it (source, ids, times, people)."""
    return _base(**kw)


def events_from_rows(df: pd.DataFrame, *, row_ids: bool = False):
    """The sheet's rows -> its events. A row under the day's grid (below_grid "1", the sheet's record of a
    cancellation) makes none. With row_ids=True, (events, ids): each row's event_id in df's row order, "" for a
    row that makes no event (the ids are the events' own, unchanged)."""
    events = []
    df = df.fillna("").reset_index(drop=True)
    ids = [""] * len(df)
    below = (df["below_grid"].astype(str).str.strip() == "1") if "below_grid" in df.columns \
        else pd.Series(False, index=df.index)
    for day_text, day_rows in df[~below].groupby("date", sort=True):
        day = pd.Timestamp(day_text).date()
        recs = day_rows.assign(_row=day_rows.index).to_dict("records")
        # Instructor shifts: one event per person per day, from first to last working half.
        shifts: dict[str, list[dict]] = {}
        for r in recs:
            if r["kind"] == "shift":
                shifts.setdefault(r["instructor"], []).append(r)
        for name, parts in shifts.items():
            halves = sorted({p["half"] for p in parts}, key=["AM", "PM"].index)
            start = _window(day, halves[0], shift=True)[0]
            end = _window(day, halves[-1], shift=True)[1]
            sup = [p["half"] for p in parts if p["title"] == "Supervisor"]
            eid = _eid(day, "shift", name)
            events.append(_base(
                event_id=eid, source_id=f"{day_text} · {name}",
                title="Ski & Snowboard shift" + (f" · supervisor {'/'.join(sup)}" if sup else ""),
                event_type="staff shift", start=start, end=end, staff=[staff_id_for(name)],
                staff_names=[name], staff_roles=["instructor"], program="", program_code=""))
            for p in parts:
                ids[p["_row"]] = eid
        # Time off: whole day when both halves are off.
        off: dict[str, set[str]] = {}
        off_rows: dict[str, list[int]] = {}
        for r in recs:
            if r["kind"] == "off":
                off.setdefault(r["instructor"], set()).add(r["half"])
                off_rows.setdefault(r["instructor"], []).append(r["_row"])
        for name, halves in off.items():
            whole = halves >= {"AM", "PM"}
            start, end = (pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(days=1)) if whole \
                else _window(day, next(iter(halves)), shift=True)
            eid = _eid(day, "off", name)
            events.append(_base(
                event_id=eid, source_id=f"{day_text} · {name}", title=f"{name} OFF",
                event_type="time off", start=start, end=end, all_day=whole, staff=[staff_id_for(name)],
                staff_names=[name], staff_roles=["instructor"], program="", program_code=""))
            for i in off_rows[name]:
                ids[i] = eid
        # Flex instructors: a marker for the day ("on call" when nothing is assigned). All day, so it never
        # counts as hours worked or a double booking.
        for r in recs:
            if r["kind"] == "flex" and r["instructor"]:
                name = r["instructor"]
                on_call = "on call" in r["title"].lower()
                eid = _eid(day, "flex", name)
                events.append(_base(
                    event_id=eid, source_id=f"{day_text} · {name} · flex",
                    title=f"{name} · on call (flex)" if on_call else f"{name} · flex",
                    event_type="on call" if on_call else "flex", start=pd.Timestamp(day),
                    end=pd.Timestamp(day) + pd.Timedelta(days=1), all_day=True, staff=[staff_id_for(name)],
                    staff_names=[name], staff_roles=["instructor"], program="", program_code="",
                    notes=r["notes"] or (ON_CALL_NOTE if on_call else FLEX_NOTE)))
                ids[r["_row"]] = eid
        # Shared programs and trainings: one event per title and half, everyone on it.
        programs: dict[tuple[str, str], list[dict]] = {}
        for r in recs:
            if r["kind"] == "program":
                programs.setdefault((r["title"], r["half"]), []).append(r)
        merged: dict[str, dict[str, list[dict]]] = {}
        for (title, half), parts in programs.items():
            merged.setdefault(title, {})[half] = parts
        for title, by_half in merged.items():
            same_people = set(by_half) == {"AM", "PM"} and \
                {p["instructor"] for p in by_half["AM"]} == {p["instructor"] for p in by_half["PM"]}
            groups = [("DAY", by_half["AM"] + by_half["PM"])] if same_people else list(by_half.items())
            for half, parts in groups:
                start, end = _window(day, half)
                people, roles = [], []
                for p in parts:
                    for n, role in ([(p["instructor"], "instructor")] if p["instructor"] else []) + \
                            [(v, "volunteer") for v in str(p["volunteers"]).split("; ") if v]:
                        if n not in people:
                            people.append(n)
                            roles.append(role)
                training = bool(re.search(r"training|new hire|\brit\b|clinic|orientation", title, re.I))
                eid = _eid(day, "program", title, half)
                events.append(_base(
                    event_id=eid, source_id=f"{day_text} · {title} · {half}",
                    title=title, event_type="training" if training else "session", start=start, end=end,
                    staff=[staff_id_for(n) for n in people], staff_names=people, staff_roles=roles,
                    group_name=title if not training else "", booked=_booked(parts)))
                for p in parts:
                    ids[p["_row"]] = eid
        # Lessons. An id counts only the same lessons above it that day (same half, instructor and title), never
        # the others: a lesson added to the sheet never moves a plan to a different lesson. Each starts at its row's
        # own start (lesson_window) and says its section-level type (lesson_title); the id keeps the row's title.
        seen: dict[tuple, int] = {}
        for r in (x for x in recs if x["kind"] == "lesson"):
            start, end = lesson_window(day, r["half"], r.get("start", ""))
            people = ([r["instructor"]] if r["instructor"] else []) + \
                [v for v in str(r["volunteers"]).split("; ") if v]
            roles = (["instructor"] if r["instructor"] else []) + ["volunteer"] * (len(people) - bool(r["instructor"]))
            same = (r["half"], r["instructor"], r["title"])
            seen[same] = seen.get(same, -1) + 1
            eid = _eid(day, "lesson", *same, seen[same])
            events.append(_base(
                event_id=eid,
                source_id=f"{day_text} · {r['half']} · {r['instructor'] or 'unassigned'}",
                title=lesson_title(r["title"], r.get("lesson_type", "")), event_type="individual lesson",
                start=start, end=end,
                staff=[staff_id_for(n) for n in people], staff_names=people, staff_roles=roles,
                location=r["location"] or C.SKI_DEFAULT_LOCATION, status=r["status"] or "confirmed",
                notes=r["notes"]))
            ids[r["_row"]] = eid
        # Day banners nobody is assigned to: all-day notes.
        for r in recs:
            if r["kind"] == "banner":
                eid = _eid(day, "banner", r["title"])
                events.append(_base(
                    event_id=eid, source_id=f"{day_text} · banner",
                    title=r["title"], event_type="training" if re.search(r"training|new hire", r["title"], re.I)
                    else "session", start=pd.Timestamp(day), end=pd.Timestamp(day) + pd.Timedelta(days=1),
                    all_day=True, staff=[], staff_names=[], staff_roles=[], booked=_booked([r])))
                ids[r["_row"]] = eid
    out = pd.DataFrame(events)
    if not out.empty:
        out["staff_assigned"] = out["staff"].apply(len)
    return (out, ids) if row_ids else out


def read_rows(folder: Path) -> pd.DataFrame:
    """The sheet's rows as the import wrote them (SNAPSHOT_COLUMNS; a column the file is older than reads ""), or
    an empty frame with those columns when there is no file."""
    path = Path(folder) / C.SKI_SCHEDULE_FILE
    if not path.exists():
        return pd.DataFrame(columns=SNAPSHOT_COLUMNS)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return df.reindex(columns=SNAPSHOT_COLUMNS, fill_value="")


def load(folder: Path, *, rows: bool = False):
    """The sheet's events; with rows=True, (events, its rows with each one's event_id: "" for none)."""
    df = read_rows(folder)
    if df.empty:
        return (pd.DataFrame(), df.assign(event_id=pd.Series(dtype=object))) if rows else pd.DataFrame()
    events, ids = events_from_rows(df, row_ids=True)
    return (events, df.assign(event_id=ids)) if rows else events
