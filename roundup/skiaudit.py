"""Ski & Snowboard: the Audit. Do Salesforce's ski bookings and the ski sheet agree, lesson by lesson?

Pure: frames in, frames out, no Streamlit. Data is loaded only by `main` (the summary command) and `for_snapshot`;
a page calls `audit` with what it has already loaded. Roundup only reads the sheet and Salesforce, and every fix
says where the change is made (on the ski sheet, or in Salesforce): a person makes it there.

What belongs on the schedule (`reading`, `belongs`): a registration status in Salesforce's words, from
roundup/skischema.py's tables. BELONG_STATUSES belong (Waitlist Scheduled reads "offered", the sheet's pale-pink
fill); NOT_BELONG_STATUSES and every status that starts "Cancelled" don't; Alternative Lesson follows
config.SKI_ALTERNATIVE_LESSON_BELONGS; any other status can't be checked yet. An en dash and a hyphen read the same.

Matching (`audit`). A lesson on the sheet's grid and a booking pair on day + half day + participant key (pkey, a
keyed hash; a group has its own key). Several with one key that day and half pair only when both sides have as
many and their starts agree one to one; otherwise each of them is a possible match ("Possible match: check.").
Then, never guessing:
- a row on the grid whose key has only bookings that don't belong that half day is AUD-02 (AUD-04 for a declined
  offer); a booking that belongs whose only row that half day is cancelled on the sheet is AUD-01, saying so;
- the only unmatched row and the only unmatched booking with one key that day are one lesson in another half day
  (AUD-05); failing that, the only ones with that key in the window, on another day;
- the same initials under another key that day and half: a possible match for both, never a pair;
- what is left: a row on the grid is AUD-02, a booking that belongs AUD-01.
A row or booking with no key never pairs ("Can't check yet: needs lesson-by-lesson matching."; the Audit tab then
shows half-day totals), nor does one on a day the other side's copy doesn't reach. One person in the morning and
the afternoon, or on several days, is separate lessons. A row cancelled on the sheet (below the grid) whose booking
doesn't belong is the sheet's normal record.

The checks: AUD-01 to AUD-07 and AUD-11 come from the pairing; AUD-08 and AUD-09 from must(row) and AUD-10 from
needs(row), callables the caller passes (skicover.must_problems and skidays.needs_instructor, wrapped), for every
row on the grid in the window, paired or not, so AUD-10 counts what the TV and the Day tab count; AUD-12 from the
sheet's snapshots (a Deer Valley lesson's instructor changed less than ski_dv_change's hours before its start).
A check that needs a field Salesforce's copy lacks (`fields`) can't be made for that lesson. Labels, severities and
on or off come from the rules catalog each time the audit runs, so a rule turned off on Conflicts > Rules drops its
issues (and the can't-checks only it needed); AUD-12 also follows ski_dv_change, the rule it enforces, which is the
one Conflicts > Rules shows.

Counting: `total` (M) is the window's lessons: a pair once, a group once, each booking that belongs left unpaired,
each row on the grid left unpaired. `matched` (N) is the lessons with no issue, no possible match and nothing that
can't be checked. Each label counts the lessons with that issue, and `issues` has one row per lesson and issue, so
a count always equals the rows its filter lists (`rows_for`, `count_for`); can't-check counts by the field it needs.

What changed (`changes`, `since`): one side's snapshots (roundup/snapshots.py) compared two at a time, a sheet row
keyed on its participant key (else skischema.DIFF_FALLBACK), a booking on its own booking key (else the same),
never an event id. Only days both copies hold are compared, so a copy that moves on a day adds or drops nothing.

`python -m roundup.skiaudit summary [--from YYYY-MM-DD] [--days N]` prints counts only: never initials, a name, a
discipline or a number from the sheet.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable, NamedTuple

import pandas as pd

from . import catalog
from . import config as C
from . import people
from . import skischema as S

RULES = tuple(f"ski_aud_{n:02d}" for n in range(1, 13))
POSSIBLE = "possible"
CANT_CHECK = "cant_check"
# NAC's defaults while the catalog has no entry for a rule (once it has one, the catalog's own severity wins).
DEFAULT_SEVERITY = {r: "check" if r in ("ski_aud_03", "ski_aud_11", "ski_aud_12") else "conflict" for r in RULES}
# The rule a check enforces, as Conflicts > Rules shows it: turned off there, the check's issues go; made a conflict
# or a check there, they count as one (unless the check's own entry was changed).
ENFORCES = {"ski_aud_12": "ski_dv_change"}
# A problem from must(row) named by the must-rule it breaks: the AUD check it is.
MUST_RULES = {"ski_checked_off": "ski_aud_08", "ski_available": "ski_aud_09", "ski_one_lesson_per_half": "ski_aud_09"}
UNKNOWN = "unknown"  # the severity of what can't be checked: Roundup's neutral Unknown
POSSIBLE_LABEL = "Possible match"
CANT_LABEL = "Can't check yet"
POSSIBLE_WORDS = "Possible match: check."
HALVES = ("AM", "PM")
# What a Salesforce backend may lack (its `fields`): a check that needs one it lacks can't be made.
OPTIONAL_FIELDS = ("resort", "discipline", "start", "equipment", "participants")

# Statuses with a part of their own (each is in skischema's tables).
OFFERED_STATUS = "Waitlist Scheduled"                # belongs, and reads "offered"
ACCEPTED_STATUS = "Waitlist Registered"              # an offer taken: the sheet's "offered" fill should go (AUD-03)
DECLINED_STATUS = "Waitlist/Request \u2013 Cancelled"  # a declined offer (AUD-04)
READINGS = ("belongs", "offered", "not", "unknown")

# Each issue's words: what to do, and where.
COVER_FIX = "Find someone with Who could cover, then change it on the ski sheet."
FIX = {
    "ski_aud_01": "Add to the day's grid with a checked-off instructor.",
    "ski_aud_02": "Move below the grid as cancelled.",
    "ski_aud_03": "Change the fill to normal on the ski sheet.",
    "ski_aud_04": "Remove from the grid.",
    "ski_aud_05": "Move to the Salesforce time, or fix Salesforce.",
    "ski_aud_06": "Correct the resort on the ski sheet or in Salesforce.",
    "ski_aud_07": "Correct the lesson on the ski sheet or in Salesforce.",
    "ski_aud_08": COVER_FIX,
    "ski_aud_09": COVER_FIX,
    "ski_aud_10": COVER_FIX,
    "ski_aud_11": "Reminder only: nothing to change.",
    "ski_aud_12": "Call Deer Valley.",
}
NEEDS_INSTRUCTOR_WORDS = {"none": "Needs an instructor.", "draft": "Draft assignment, not published."}
# "Can't check yet: needs <words>." Only these are ever named in the summary; any other field is "another field".
CANT_WORDS = {
    "status": "a known status",
    "resort": "resort",
    "discipline": "discipline",
    "equipment": "the lesson type (equipment or not)",
    "start": "the start time",
    "participants": "the participant count",
    "time": "AM or PM",
    "pkey": "lesson-by-lesson matching",
    "salesforce": "this day's Salesforce bookings",
    "sheet": "this day on the ski sheet",
    "check-offs": "check-offs",
    "mapping": "a check-off mapping",
}
_MATCHING = RULES[:7] + ("ski_aud_11",)
# A can't-check goes with the rule(s) that needed the field: with all of them turned off, it goes too.
CANT_RULES = {
    "status": ("ski_aud_01", "ski_aud_02", "ski_aud_03", "ski_aud_04"),
    "resort": ("ski_aud_06",),
    "discipline": ("ski_aud_07",),
    "equipment": ("ski_aud_07",),
    "start": ("ski_aud_05",),
    "participants": ("ski_aud_11",),
    "time": _MATCHING,
    "pkey": _MATCHING,
    "salesforce": _MATCHING,
    "sheet": _MATCHING,
    "check-offs": ("ski_aud_08",),
    "mapping": ("ski_aud_08",),
}
CANT_FIX = {"status": "Check its status in Salesforce.",
            "pkey": "Compare it with the half-day totals for now."}
CANT_FIX_ANY = "Check this one by hand for now."
NEAR_ON_SHEET = ("Salesforce has a booking with the same initials this half day under another name: check "
                 "whether it's the same lesson.")
NEAR_IN_SALESFORCE = ("The ski sheet has a lesson with the same initials this half day under another name: check "
                      "whether it's the same lesson.")
# What a possible match's missing side says: one may well be there, but Roundup won't guess which.
NOT_PAIRED = "Not paired: check which one goes with it"

# The Audit's own lessons, one row each (`Audit.lessons`). on: "both", "sheet" or "salesforce"; how: how the two
# sides were paired ("exact", "half", "day", "dead" a booking that doesn't belong, "below" a row cancelled on the
# sheet, "" one side alone).
AUDIT_LESSON_COLUMNS = ("day", "half", "start", "initials", "discipline", "on", "how", "event_id", "booking_key",
                        "record_id", "tab", "matched", "possible", "labels", "needs")


class Audit(NamedTuple):
    issues: pd.DataFrame   # skischema.ISSUE_COLUMNS, one row per lesson and issue
    lessons: pd.DataFrame  # AUDIT_LESSON_COLUMNS, one row per lesson
    total: int             # M: the window's lessons
    matched: int           # N: lessons with no issue, no possible match and nothing that can't be checked
    counts: dict           # label -> lessons with that issue: every AUD rule that is on (AUD-01 first, 0s too)
    possible: int          # lessons with a possible match
    cant_check: dict       # field it needs -> lessons that can't be checked for it


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _text(value) -> str:
    if value is None or value is pd.NA or value is pd.NaT:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    return str(value).strip()


def _as_day(value) -> date | None:
    if isinstance(value, datetime):  # a pandas Timestamp is one too
        return None if pd.isna(value) else value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(_text(value)[:10])
    except ValueError:
        return None


def _ts(value) -> pd.Timestamp | None:
    """A time as Utah's wall clock (naive), or None. An instant with a zone is moved to Utah's time."""
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime.combine(value, time(0, 0))
    if not isinstance(value, datetime):
        value = _text(value)
        if not value:
            return None
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    if pd.isna(ts):
        return None
    return ts.tz_convert(C.TIMEZONE).tz_localize(None) if ts.tzinfo is not None else ts


_HHMM = re.compile(r"(\d{1,2}):(\d{2})")


def _start(value) -> time | None:
    """'09:00' (or '9:00 AM', or a date-time) -> 9:00; None when there is no time."""
    if isinstance(value, datetime):
        return None if pd.isna(value) else value.time().replace(second=0, microsecond=0)
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    text = _text(value)
    m = _HHMM.search(text)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    if re.search(r"\bpm\b", text, re.I) and hour < 12:
        hour += 12
    elif re.search(r"\bam\b", text, re.I) and hour == 12:
        hour = 0
    return time(hour, minute) if hour < 24 and minute < 60 else None


def _hhmm(t: time | None) -> str:
    return f"{t:%H:%M}" if t is not None else ""


def _clock(t: time) -> str:
    """9:05 AM, as Roundup writes a time."""
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def _day_words(d: date) -> str:
    return f"{d:%a %b} {d.day}"


def _half_of(value, start: time | None) -> str:
    half = _text(value).upper()
    if half in HALVES:
        return half
    if start is not None:
        return "AM" if start < time(12, 0) else "PM"
    return ""


def _flag(value) -> bool | None:
    text = _text(value).casefold()
    if text in ("1", "1.0", "true", "yes", "y"):
        return True
    if text in ("0", "0.0", "false", "no", "n"):
        return False
    return None


def _resort(value) -> str:
    """A resort as config.SKI_RESORTS' code ("" is the home mountain): a code, or a name Salesforce writes."""
    text = _text(value)
    if not text:
        return ""
    if text.upper() in C.SKI_RESORTS:
        return text.upper()
    low = text.casefold()
    for name, code in C.SKI_RESORT_ALIASES.items():
        if name.casefold() == low:
            return code
    for code, name in C.SKI_RESORTS.items():
        if name.casefold() == low:
            return code
    return text.upper()


def _resort_words(code: str) -> str:
    return C.SKI_RESORTS.get(code, code) if code else "the home mountain"


def _discipline_key(text: str) -> str:
    return re.sub(r"[\s_\-\u2010-\u2015]+", " ", _text(text).casefold()).strip()


def _initials_key(text: str) -> str:
    return re.sub(r"[^A-Za-z]", "", _text(text)).upper()


def _n(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def _who(name) -> str:
    """An instructor as Roundup writes one in a short line: "Avery T."; nobody is "no one"."""
    name = _text(name)
    return people.short_name(name) if name else "no one"


def _full_stop(text: str) -> str:
    """A sentence that ends with a short name ("Avery T.") ends with one period."""
    return text if text.endswith((".", "!", "?")) else f"{text}."


def _attr(obj, name: str, default=None):
    """A field of a problem from must(row): a named tuple, a dataclass or a dict."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _records(frame) -> list[dict]:
    if frame is None:
        return []
    if isinstance(frame, pd.DataFrame):
        return frame.to_dict("records")
    return [dict(r) for r in frame]


def _days(records: list[dict]) -> set[date]:
    return {d for d in (_as_day(r.get("date")) for r in records) if d is not None}


def _lesson_dt(day: date | None, half: str, start: time | None) -> pd.Timestamp | None:
    """When a lesson starts: its start time, else the start of its half day (config.SKI_HALF_DAYS)."""
    if day is None:
        return None
    t = start or (C.SKI_HALF_DAYS[half][0] if half in C.SKI_HALF_DAYS else time(0, 0))
    return pd.Timestamp(datetime.combine(day, t))


# ---------------------------------------------------------------------------
# Rules: label, severity and on or off, from the catalog when the audit runs
# ---------------------------------------------------------------------------
def rule_state(rule_id: str) -> dict:
    """catalog.state(rule_id), with NAC's default severity while the catalog has no entry for the rule. A check
    that enforces another rule (ENFORCES) is off when that rule is, and counts as what that rule was changed to."""
    found = dict(catalog.state(rule_id))
    own = (catalog.overrides().get(rule_id) or {}).get("severity")
    if not own and catalog.rule(rule_id) is None:
        found["severity"] = DEFAULT_SEVERITY.get(rule_id, "conflict")
    parent = ENFORCES.get(rule_id)
    if parent:
        found["enabled"] = bool(found["enabled"] and catalog.state(parent)["enabled"])
        theirs = (catalog.overrides().get(parent) or {}).get("severity")
        if theirs and not own:
            found["severity"] = theirs
    return found


def label(rule_id: str) -> str:
    """'AUD-01': the catalog's label when it has one, else 'AUD-' and the id's number."""
    if rule_id == POSSIBLE:
        return POSSIBLE_LABEL
    if rule_id == CANT_CHECK:
        return CANT_LABEL
    found = getattr(catalog.rule(rule_id), "label", "") or ""
    if found:
        return found
    m = re.fullmatch(r"ski_aud_(\d+)", rule_id)
    return f"AUD-{int(m.group(1)):02d}" if m else rule_id


def cant_words(needs: str) -> str:
    """"Can't check yet: needs resort." """
    return f"Can't check yet: needs {CANT_WORDS.get(needs, needs)}."


# ---------------------------------------------------------------------------
# What belongs on the schedule
# ---------------------------------------------------------------------------
_DASHES = re.compile(r"\s*[\u002d\u2010-\u2015\u2212]\s*")


def _status_key(status) -> str:
    """A status to compare: an en dash and a hyphen (spaced or not) read the same, case doesn't count."""
    text = _DASHES.sub("-", unicodedata.normalize("NFKC", _text(status)))
    return re.sub(r"\s+", " ", text).strip().casefold()


_BELONG = frozenset(_status_key(s) for s in S.BELONG_STATUSES)
_NOT_BELONG = frozenset(_status_key(s) for s in S.NOT_BELONG_STATUSES)


def reading(status) -> str:
    """How a registration status reads: 'belongs', 'offered' (Waitlist Scheduled: it belongs, offered to someone
    waiting), 'not' (doesn't belong) or 'unknown' (can't check yet)."""
    key = _status_key(status)
    if key == _status_key(OFFERED_STATUS):
        return "offered"
    if key in _BELONG:
        return "belongs"
    if key == _status_key(S.ALTERNATIVE_STATUS):
        return "belongs" if C.SKI_ALTERNATIVE_LESSON_BELONGS else "not"
    if key in _NOT_BELONG or key.startswith(("cancelled", "canceled")):
        return "not"
    return "unknown"


def belongs(status) -> bool | None:
    """True when a booking with this status belongs on the schedule, False when it doesn't, None when the status
    isn't one Roundup knows ("Can't check yet: needs a known status."). `reading` says which way it belongs."""
    found = reading(status)
    return None if found == "unknown" else found != "not"


def _declined(status) -> bool:
    return _status_key(status) == _status_key(DECLINED_STATUS)


# ---------------------------------------------------------------------------
# The two sides, read once
# ---------------------------------------------------------------------------
@dataclass
class _Item:
    side: str            # "sheet" or "salesforce"
    raw: dict            # the row as given (what must(row) and needs(row) get)
    order: int
    day: date
    half: str
    start: time | None
    pkey: str
    initials: str
    resort: str
    discipline: str
    section: str = ""
    # the sheet
    kind: str = ""
    cancelled: bool = False      # below the grid (the sheet's record of a cancellation), or marked cancelled
    fill: str = ""
    lesson_type: str = ""
    equipment: bool | None = None
    instructor: str = ""
    event_id: str = ""
    tab: str = ""
    # Salesforce
    status: str = ""
    reading: str = ""
    group: bool = False
    participants: str = ""
    booking_key: str = ""
    record_id: str = ""

    @property
    def uid(self) -> tuple[str, int]:
        return self.side, self.order


def _sheet_item(rec: dict, order: int) -> _Item | None:
    day = _as_day(rec.get("date"))
    if day is None:
        return None
    start = _start(rec.get("start"))
    lesson_type, section = _text(rec.get("lesson_type")), _text(rec.get("section"))
    kind_of = lesson_type or section
    equipment = (kind_of.casefold() == "equipment") if kind_of else None
    title = _text(rec.get("title"))
    initials = _text(rec.get("initials")) or (title.split(" · ", 1)[1] if " · " in title else "")
    return _Item("sheet", rec, order, day, _half_of(rec.get("half"), start), start, _text(rec.get("pkey")),
                 initials, _resort(rec.get("resort")), _text(rec.get("discipline")), section,
                 kind=_text(rec.get("kind")).casefold(),
                 cancelled=_flag(rec.get("below_grid")) is True or _text(rec.get("status")).casefold() == "cancelled",
                 fill=_text(rec.get("fill")).casefold(), lesson_type=lesson_type, equipment=equipment,
                 instructor=_text(rec.get("instructor")), event_id=_text(rec.get("event_id")),
                 tab=_text(rec.get("tab")))


def _booking_item(rec: dict, order: int, fields: frozenset) -> _Item | None:
    day = _as_day(rec.get("date"))
    if day is None:
        return None
    start = _start(rec.get("start")) if "start" in fields else None
    status = _text(rec.get("status"))
    return _Item("salesforce", rec, order, day, _half_of(rec.get("half"), start), start, _text(rec.get("pkey")),
                 _text(rec.get("initials")), _resort(rec.get("resort")) if "resort" in fields else "",
                 _text(rec.get("discipline")) if "discipline" in fields else "", _text(rec.get("section")),
                 equipment=_flag(rec.get("equipment")) if "equipment" in fields else None,
                 status=status, reading=reading(status), group=_flag(rec.get("group")) is True,
                 participants=_text(rec.get("participants")) if "participants" in fields else "",
                 booking_key=_text(rec.get("booking_key")), record_id=_text(rec.get("record_id")))


def _by_start(x: _Item):
    return (x.start is None, x.start if x.start is not None else time(0, 0), x.order)


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------
@dataclass
class _Lesson:
    row: _Item | None = None       # its row on the sheet's grid
    booking: _Item | None = None   # its booking in Salesforce
    how: str = ""                  # exact, half, day, dead, below; "" for one side alone
    cancelled: _Item | None = None  # a booking that belongs: its row cancelled on the sheet ("below")
    possible: str = ""             # why it's a possible match ("" when it isn't one)
    cant: str = ""                 # why it can't be matched at all: pkey, salesforce, sheet or time

    @property
    def lead(self) -> _Item:
        return self.row or self.booking


def _one_to_one(rows: list[_Item], books: list[_Item]) -> list[tuple[_Item, _Item]] | None:
    """Rows and bookings with one key, day and half day: pairs when both sides have as many and (with more than
    one) their starts agree one to one; None when it can't be told which goes with which."""
    if len(rows) != len(books):
        return None
    if len(rows) == 1:
        return [(rows[0], books[0])]
    a, b = [r.start for r in rows], [x.start for x in books]
    if None in a or None in b or sorted(a) != sorted(b):
        return None
    return list(zip(sorted(rows, key=_by_start), sorted(books, key=_by_start)))


def _closest(item: _Item, others: list[_Item]) -> _Item:
    """The booking or row that goes with `item` among several that don't pair: a declined offer first (so a row
    for it is AUD-04, never AUD-02), then the one at the same start, then the earliest."""
    declined = [o for o in others if _declined(o.status)]
    same = [o for o in others if o.start is not None and o.start == item.start]
    return (declined or same or sorted(others, key=_by_start))[0]


def _ambiguous(rows: int, books: int) -> str:
    return (f"{_n(rows, 'row')} on the ski sheet and {_n(books, 'booking')} in Salesforce for this participant "
            "this half day: check which go together.")


def _only_one_each(rows: list[_Item], books: list[_Item], key, how: str) -> list[_Lesson]:
    """Pairs a key's only unmatched row with its only unmatched booking (and takes both off the lists)."""
    by_key: dict = defaultdict(lambda: ([], []))
    for r in rows:
        by_key[key(r)][0].append(r)
    for b in books:
        by_key[key(b)][1].append(b)
    out, used = [], set()
    for k in sorted(by_key, key=str):
        rs, bs = by_key[k]
        if len(rs) == 1 and len(bs) == 1:
            out.append(_Lesson(row=rs[0], booking=bs[0], how=how))
            used |= {rs[0].uid, bs[0].uid}
    rows[:] = [r for r in rows if r.uid not in used]
    books[:] = [b for b in books if b.uid not in used]
    return out


def _pair(grid: list[_Item], cancelled: list[_Item], books: list[_Item], sheet_days: set[date],
          sf_days: tuple[date, date] | None) -> list[_Lesson]:
    lessons: list[_Lesson] = []
    rows_open, books_open = [], []
    for r in grid:
        if not r.pkey:
            lessons.append(_Lesson(row=r, cant="pkey"))
        elif sf_days is None or not sf_days[0] <= r.day <= sf_days[1]:
            lessons.append(_Lesson(row=r, cant="salesforce"))
        elif r.half not in HALVES:
            lessons.append(_Lesson(row=r, cant="time"))
        else:
            rows_open.append(r)
    for b in books:
        if b.pkey and b.day in sheet_days and b.half in HALVES:
            books_open.append(b)
        elif b.reading != "not":  # one that doesn't belong and can't be placed says nothing
            lessons.append(_Lesson(booking=b, cant="pkey" if not b.pkey else
                                   "sheet" if b.day not in sheet_days else "time"))

    slots: dict = defaultdict(lambda: {"grid": [], "off": [], "live": [], "dead": []})
    for r in rows_open:
        slots[(r.day, r.half, r.pkey)]["grid"].append(r)
    for r in cancelled:
        if r.pkey and r.half in HALVES:
            slots[(r.day, r.half, r.pkey)]["off"].append(r)
    for b in books_open:
        slots[(b.day, b.half, b.pkey)]["dead" if b.reading == "not" else "live"].append(b)

    left_rows: list[_Item] = []
    left_books: list[_Item] = []
    for k in sorted(slots, key=lambda k: (k[0], HALVES.index(k[1]), k[2])):
        slot = slots[k]
        rows, live = sorted(slot["grid"], key=_by_start), sorted(slot["live"], key=_by_start)
        if rows and live:
            pairs = _one_to_one(rows, live)
            if pairs is None:
                why = _ambiguous(len(rows), len(live))
                lessons += [_Lesson(row=r, possible=why) for r in rows]
                lessons += [_Lesson(booking=b, possible=why) for b in live]
            else:
                lessons += [_Lesson(row=r, booking=b, how="exact") for r, b in pairs]
        elif rows and slot["dead"]:
            lessons += [_Lesson(row=r, booking=_closest(r, slot["dead"]), how="dead") for r in rows]
        elif live and slot["off"]:
            lessons += [_Lesson(booking=b, cancelled=_closest(b, slot["off"]), how="below") for b in live]
        else:
            left_rows += rows
            left_books += live

    lessons += _only_one_each(left_rows, left_books, lambda x: (x.day, x.pkey), "half")
    lessons += _only_one_each(left_rows, left_books, lambda x: x.pkey, "day")

    near: set = set()
    at: dict = defaultdict(list)
    for b in left_books:
        at[(b.day, b.half)].append(b)
    for r in left_rows:
        mine = _initials_key(r.initials)
        for b in at[(r.day, r.half)] if mine else ():
            if b.pkey != r.pkey and _initials_key(b.initials) == mine:
                near |= {r.uid, b.uid}
    lessons += [_Lesson(row=r, possible=NEAR_ON_SHEET if r.uid in near else "") for r in left_rows]
    lessons += [_Lesson(booking=b, possible=NEAR_IN_SALESFORCE if b.uid in near else "") for b in left_books]
    return lessons


# ---------------------------------------------------------------------------
# AUD-12: snapshots of the sheet
# ---------------------------------------------------------------------------
def _field_key(name: str, rec: dict) -> str:
    if name == "date":
        day = _as_day(rec.get("date"))
        return day.isoformat() if day else ""
    if name == "half":
        return _half_of(rec.get("half"), _start(rec.get("start")))
    if name == "start":
        return _hhmm(_start(rec.get("start")))
    if name == "initials":
        return _initials_key(rec.get("initials"))
    return _text(rec.get(name)).casefold()


def _diff_base(rec: dict) -> tuple:
    """A row's identity from one snapshot to the next: its participant key that day and half day, else
    skischema.DIFF_FALLBACK's fields. Never its event id."""
    pkey = _text(rec.get("pkey"))
    if pkey:
        return ("key", pkey, _field_key("date", rec), _field_key("half", rec))
    return ("row",) + tuple(_field_key(f, rec) for f in S.DIFF_FALLBACK)


def _keys(rows: list[dict], base) -> list[tuple]:
    """Each row's key: its base, then how many rows with that base start earlier (so two stay apart)."""
    seen: dict = defaultdict(int)
    out: list = [None] * len(rows)
    for i in sorted(range(len(rows)), key=lambda i: (_start(rows[i].get("start")) or time(0, 0), i)):
        b = base(rows[i])
        out[i] = b + (seen[b],)
        seen[b] += 1
    return out


def _booking_base(rec: dict) -> tuple:
    found = _text(rec.get("booking_key"))
    return ("booking", found) if found else _diff_base(rec)


def _on_grid(rec: dict) -> bool:
    return (_text(rec.get("kind")).casefold() == "lesson" and _flag(rec.get("below_grid")) is not True
            and _text(rec.get("status")).casefold() != "cancelled")


def _off_grid(rec: dict) -> bool:
    return _text(rec.get("kind")).casefold() == "lesson" and not _on_grid(rec)


def _snapshot_list(snapshots) -> list[tuple[pd.Timestamp, pd.DataFrame]]:
    """[(taken_at, frame)] oldest first. Takes snapshots.load's list; a frame alone is read by its taken_at column."""
    out = []
    for item in snapshots or ():
        if isinstance(item, pd.DataFrame):
            taken, frame = None, item
        else:
            taken, frame = item
        when = _ts(taken)
        if when is None and frame is not None and S.TAKEN_AT in frame.columns and len(frame):
            when = _ts(frame[S.TAKEN_AT].iloc[0])
        if when is not None and frame is not None:
            out.append((when, frame))
    return sorted(out, key=lambda x: x[0])


def latest(snapshots) -> pd.Timestamp | None:
    """When the newest snapshot was taken (What changed's "Last refresh"), or None."""
    found = _snapshot_list(snapshots)
    return found[-1][0] if found else None


def _same_person(a, b) -> bool:
    return _text(a).casefold() == _text(b).casefold()


def _dv_changes(snapshots, hours: float) -> dict[tuple, list[dict]]:
    """Row key -> each change of instructor on a Deer Valley lesson seen less than `hours` before its start (the
    later snapshot's time against the lesson's start)."""
    out: dict = defaultdict(list)
    found = _snapshot_list(snapshots)
    for (t0, f0), (t1, f1) in zip(found, found[1:]):
        before = [r for r in _records(f0) if _on_grid(r)]
        after = [r for r in _records(f1) if _on_grid(r)]
        old = dict(zip(_keys(before, _diff_base), before))
        for k, rec in zip(_keys(after, _diff_base), after):
            was = old.get(k)
            if was is None or _same_person(was.get("instructor"), rec.get("instructor")):
                continue
            if _resort(rec.get("resort")) != C.SKI_DV_CODE:
                continue
            start = _start(rec.get("start"))
            when = _lesson_dt(_as_day(rec.get("date")), _half_of(rec.get("half"), start), start)
            ahead = (when - t1).total_seconds() / 3600 if when is not None else None
            if ahead is not None and ahead < hours:
                out[k].append({"from": _text(was.get("instructor")), "to": _text(rec.get("instructor")),
                               "before_at": t0, "after_at": t1, "hours": ahead})
    return out


def _hours_words(hours: float) -> str:
    if hours < 0:
        return "after the start"
    if hours < 1:
        return "less than an hour before the start"
    return f"{_n(int(hours), 'hour')} before the start"


# ---------------------------------------------------------------------------
# The checks
# ---------------------------------------------------------------------------
@dataclass
class _Run:
    fields: frozenset
    now: pd.Timestamp | None
    must: Callable | None
    needs: Callable | None
    dv: dict
    keys: dict  # a sheet row's uid -> its snapshot key


def _hit(rule: str, what: str, fix: str | None = None, **more) -> dict:
    return {"rule": rule, "what": what, "fix": FIX.get(rule, "") if fix is None else fix, "needs": "", **more}


def _cant(needs: str, what: str = "", for_rule: str = "") -> dict:
    return {"rule": CANT_CHECK, "what": what or cant_words(needs), "fix": CANT_FIX.get(needs, CANT_FIX_ANY),
            "needs": needs, "for_rule": for_rule}


def _must_rule(problem) -> str:
    """The AUD check a problem from must(row) is: its rule id, the must-rule it names, or its label's number."""
    rule = _text(_attr(problem, "rule"))
    if rule in RULES:
        return rule
    if rule in MUST_RULES:
        return MUST_RULES[rule]
    m = re.fullmatch(r"AUD-(\d{1,2})", _text(_attr(problem, "label")))
    return f"ski_aud_{int(m.group(1)):02d}" if m else rule


def _sheet_hits(r: _Item, run: _Run) -> list[dict]:
    """AUD-08, 09, 10 and 12: what the sheet's own row says, whatever Salesforce has."""
    out = []
    for p in (run.must(r.raw) if run.must is not None else None) or ():
        rule, words = _must_rule(p), _text(_attr(p, "words"))
        if _attr(p, "cant_check"):
            out.append(_cant(_text(_attr(p, "needs")) or "check-offs", words, rule))
        else:
            out.append(_hit(rule, words or label(rule), COVER_FIX, label=_text(_attr(p, "label")),
                            severity=_text(_attr(p, "severity"))))
    state = run.needs(r.raw) if run.needs is not None else ""
    if state in NEEDS_INSTRUCTOR_WORDS:
        out.append(_hit("ski_aud_10", NEEDS_INSTRUCTOR_WORDS[state]))
    seen = run.dv.get(run.keys.get(r.uid), ())
    if seen:
        ch = seen[-1]
        when = between(ch["before_at"], ch["after_at"], run.now)
        if ch["from"] and ch["to"]:
            what = f"Instructor changed from {_who(ch['from'])} to {_who(ch['to'])}"
        elif ch["to"]:
            what = f"Instructor put on: {_who(ch['to'])}"
        else:
            what = f"Instructor taken off: {_who(ch['from'])}"
        what = f"{what}, {_hours_words(ch['hours'])}" + (f" ({when[0].lower()}{when[1:]})" if when else "")
        out.append(_hit("ski_aud_12", _full_stop(what)))
    return out


def _pair_hits(ls: _Lesson, fields: frozenset) -> list[dict]:
    """AUD-03, 05, 06 and 07 for a row on the grid and a booking that may belong."""
    r, b = ls.row, ls.booking
    out = []
    if r.fill == "offered" and _status_key(b.status) == _status_key(ACCEPTED_STATUS):
        out.append(_hit("ski_aud_03", f"Marked offered on the ski sheet, but Salesforce says {ACCEPTED_STATUS}."))
    if ls.how == "half":
        out.append(_hit("ski_aud_05", f"Another half day: {r.half} on the ski sheet, {b.half} in Salesforce."))
    elif ls.how == "day":
        out.append(_hit("ski_aud_05", f"Another day: {_day_words(r.day)} on the ski sheet, {_day_words(b.day)} in "
                                      "Salesforce."))
    elif r.start is None or b.start is None:
        out.append(_cant("start"))
    elif r.start != b.start:
        out.append(_hit("ski_aud_05", f"Another start time: {_clock(r.start)} on the ski sheet, {_clock(b.start)} "
                                      "in Salesforce."))
    if "resort" not in fields:
        out.append(_cant("resort"))
    elif r.resort != b.resort:
        out.append(_hit("ski_aud_06", f"Another resort: {_resort_words(r.resort)} on the ski sheet, "
                                      f"{_resort_words(b.resort)} in Salesforce."))
    bits = []
    if "equipment" in fields and b.equipment is not None and r.equipment is not None:
        if r.equipment != b.equipment:
            bits.append("An equipment lesson on the ski sheet, not in Salesforce." if r.equipment else
                        "An equipment lesson in Salesforce, not on the ski sheet.")
    else:
        out.append(_cant("equipment"))
    if r.discipline and b.discipline:
        if _discipline_key(r.discipline) != _discipline_key(b.discipline):
            bits.append(f"Another discipline: {r.discipline} on the ski sheet, {b.discipline} in Salesforce.")
    else:
        out.append(_cant("discipline"))
    if bits:
        out.append(_hit("ski_aud_07", " ".join(bits)))
    return out


def _group_hits(b: _Item) -> list[dict]:
    if not b.participants:
        return [_cant("participants")]
    try:
        none = int(float(b.participants)) == 0
    except ValueError:
        return [_cant("participants")]
    return [_hit("ski_aud_11", "A group with no participants in Salesforce yet.")] if none else []


def _hits(ls: _Lesson, run: _Run) -> list[dict]:
    r, b = ls.row, ls.booking
    out = _sheet_hits(r, run) if r is not None else []
    if ls.cant:
        out.append(_cant(ls.cant))
    if ls.possible:
        out.append(_hit(POSSIBLE, POSSIBLE_WORDS, ls.possible))
    if b is not None and b.reading == "unknown":
        out.append(_cant("status"))
    if ls.how == "dead":
        out.append(_hit("ski_aud_04", "A declined offer is still on the grid.") if _declined(b.status) else
                   _hit("ski_aud_02", f"On the grid, but Salesforce says {b.status or 'no status'}, which doesn't "
                                      "belong on the schedule."))
    elif ls.how == "below":
        if b.reading in ("belongs", "offered"):
            out.append(_hit("ski_aud_01", "Booked in Salesforce, but the ski sheet has it as cancelled."))
    elif ls.how in ("exact", "half", "day"):
        out += _pair_hits(ls, run.fields)
    elif not ls.possible and not ls.cant:
        if r is not None:
            out.append(_hit("ski_aud_02", "On the grid, but Salesforce has no booking for it."))
        elif b.reading in ("belongs", "offered"):
            out.append(_hit("ski_aud_01", "Booked in Salesforce, not on the day's grid."))
    if b is not None and b.group and b.reading != "not":
        out += _group_hits(b)
    return out


def _is_on(hit: dict, states: dict) -> bool:
    rule = hit["rule"]
    if rule in RULES:
        return bool(states[rule]["enabled"])
    if rule == POSSIBLE:
        return any(states[r]["enabled"] for r in _MATCHING)
    if rule == CANT_CHECK:
        tied = (hit["for_rule"],) if hit.get("for_rule") in RULES else CANT_RULES.get(hit["needs"], ())
        return not tied or any(states[r]["enabled"] for r in tied)
    return bool(catalog.state(rule)["enabled"]) if rule else True


def _one_each(hits: list[dict]) -> list[dict]:
    """One hit per rule (per field for a can't-check), words joined: a label's count is then its rows."""
    out: dict = {}
    for h in hits:
        k = (h["rule"], h["needs"] if h["rule"] == CANT_CHECK else "")
        if k not in out:
            out[k] = dict(h)
        elif h["what"] and h["what"] not in out[k]["what"]:
            out[k]["what"] = f"{out[k]['what']} {h['what']}".strip()
    return list(out.values())


_RANK = {r: i for i, r in enumerate(RULES + (POSSIBLE, CANT_CHECK))}


def _when_words(x: _Item, with_day: bool) -> str:
    when = _clock(x.start) if x.start is not None else x.half
    return f"{_day_words(x.day)}, {when}" if with_day else when


def _sheet_says(ls: _Lesson) -> str:
    """What the ski sheet has for the lesson, in a few words (never a discipline: that sits beside the initials)."""
    r = ls.row
    if r is None:  # a possible match's other side is there, but which one goes with it is the question
        return ("Cancelled on the ski sheet" if ls.cancelled is not None else NOT_PAIRED if ls.possible
                else "Not on the grid")
    bits = [_when_words(r, ls.how == "day")]
    if r.resort:
        bits.append(_resort_words(r.resort))
    bits.append(r.lesson_type or r.section)
    if r.fill == "offered":
        bits.append("marked offered")
    bits.append(_who(r.instructor) if r.instructor else "no instructor")
    return " · ".join(x for x in bits if x)


def _salesforce_says(ls: _Lesson) -> str:
    """What Salesforce has for the lesson, in a few words (its status in Salesforce's words; never a discipline)."""
    b = ls.booking
    if b is None:
        return NOT_PAIRED if ls.possible else "No booking"
    bits = [b.status or "no status", _when_words(b, ls.how == "day")]
    if b.resort:
        bits.append(_resort_words(b.resort))
    section = b.section or ""  # an Equipment section says "equipment" once
    bits += [section, "equipment" if b.equipment and "equipment" not in section.casefold() else ""]
    if b.group:
        try:
            n = int(float(b.participants)) if b.participants else None
        except ValueError:
            n = None
        bits.append("group" if n is None else "group, no participants" if n == 0 else f"group of {n}")
    return " · ".join(x for x in bits if x)


def audit(sheet, bookings, fields, first, last, *, now, sheet_snapshots=(), must: Callable | None = None,
          needs: Callable | None = None) -> Audit:
    """The window's lessons (days first to last), matched and checked: see the module's docstring.

    sheet: data.Snapshot.ski_rows (skischema.SHEET_COLUMNS plus event_id; rows of every kind, so the days the sheet
    covers are known). bookings: the whole copy of Salesforce's ski bookings (skischema.BOOKING_COLUMNS; the audit
    keeps the window's itself, and the copy's first and last days say where it reaches). fields: what the backend
    has of OPTIONAL_FIELDS (None: all). now: Utah's clock in real mode, the data's own as-of in sample mode
    (`clock`); it words when a Deer Valley change was seen ("today", "yesterday"). sheet_snapshots:
    snapshots.load('ski', folder), oldest first. must(row) -> [Problem(rule, label, severity, words, cant_check,
    needs)] gives AUD-08 and AUD-09; needs(row) -> 'none', 'draft' or '' gives AUD-10. Each gets a row of `sheet`
    as a dict (event_id included) for every row on the grid in the window; without them those checks aren't made."""
    first_day, last_day = _as_day(first), _as_day(last)
    fields = frozenset(OPTIONAL_FIELDS if fields is None else fields)
    states = {r: rule_state(r) for r in RULES}
    labels = {r: label(r) for r in RULES + (POSSIBLE, CANT_CHECK)}
    items = [x for x in (_sheet_item(rec, i) for i, rec in enumerate(_records(sheet))) if x is not None]
    sheet_days = {x.day for x in items}
    lesson_rows = [x for x in items if x.kind == "lesson"]
    books_all = [x for x in (_booking_item(rec, i, fields) for i, rec in enumerate(_records(bookings)))
                 if x is not None]
    sf_days = (min(b.day for b in books_all), max(b.day for b in books_all)) if books_all else None

    def inside(x: _Item) -> bool:
        return (first_day is None or x.day >= first_day) and (last_day is None or x.day <= last_day)

    grid = [x for x in lesson_rows if not x.cancelled and inside(x)]
    cancelled = [x for x in lesson_rows if x.cancelled and inside(x)]
    on_grid_all = [x for x in lesson_rows if not x.cancelled]
    keys = dict(zip((x.uid for x in on_grid_all), _keys([x.raw for x in on_grid_all], _diff_base)))
    hours = float(catalog.setting("ski_dv_change", "hours", C.SKI_DV_CHANGE_HOURS))
    run = _Run(fields, _ts(now), must, needs, _dv_changes(sheet_snapshots, hours), keys)

    lessons = _pair(grid, cancelled, [b for b in books_all if inside(b)], sheet_days, sf_days)
    lessons.sort(key=lambda ls: (ls.lead.day, HALVES.index(ls.lead.half) if ls.lead.half in HALVES else 2,
                                 _by_start(ls.lead)[:2], _initials_key(ls.lead.initials),
                                 ls.lead.side != "sheet", ls.lead.order))
    issue_rows, lesson_rows_out = [], []
    others: dict = {}  # another rule's label (a problem from must(row) that is no AUD check) -> its rule
    for ls in lessons:
        hits = sorted(_one_each([h for h in _hits(ls, run) if _is_on(h, states)]),
                      key=lambda h: (_RANK.get(h["rule"], len(_RANK)), h["needs"]))
        r, b, lead = ls.row, ls.booking, ls.lead
        sheet_row = r or ls.cancelled
        start = r.start if r is not None and r.start is not None else b.start if b is not None else None
        base = {
            "day": lead.day, "half": lead.half, "start": _hhmm(start),
            "initials": (r.initials if r is not None and r.initials else b.initials if b is not None else ""),
            "discipline": (r.discipline if r is not None and r.discipline else
                           b.discipline if b is not None else ""),
            "event_id": r.event_id if r is not None else "",
            "booking_key": b.booking_key if b is not None else "",
            "tab": sheet_row.tab if sheet_row is not None else "",
            "record_id": b.record_id if b is not None else "",
        }
        says = {"sheet_says": _sheet_says(ls), "salesforce_says": _salesforce_says(ls)}
        mine = []
        for h in hits:
            rule = h["rule"]
            if rule in labels:
                name = labels[rule]
                severity = (states[rule]["severity"] if rule in RULES else "check" if rule == POSSIBLE else UNKNOWN)
            else:
                name = h.get("label") or rule or "Other"
                severity = h.get("severity") or catalog.state(rule)["severity"]
                others.setdefault(name, rule)
            mine.append({**base, **says, "rule": rule, "label": name, "severity": severity, "what": h["what"],
                         "fix": h["fix"], "needs": h["needs"] if rule == CANT_CHECK else ""})
        issue_rows += mine
        lesson_rows_out.append({
            **base, "on": "both" if r is not None and b is not None else "sheet" if r is not None else "salesforce",
            "how": ls.how, "matched": not mine, "possible": any(x["rule"] == POSSIBLE for x in mine),
            "labels": tuple(dict.fromkeys(x["label"] for x in mine if x["rule"] not in (POSSIBLE, CANT_CHECK))),
            "needs": tuple(x["needs"] for x in mine if x["rule"] == CANT_CHECK)})

    issues = pd.DataFrame(issue_rows, columns=list(S.ISSUE_COLUMNS))
    table = pd.DataFrame(lesson_rows_out, columns=list(AUDIT_LESSON_COLUMNS))
    counts = {labels[r]: int((issues["rule"] == r).sum()) for r in RULES if states[r]["enabled"]}
    for name, rule in others.items():
        counts[name] = int(((issues["rule"] == rule) & (issues["label"] == name)).sum())
    cant: dict = {}
    for need in issues.loc[issues["rule"] == CANT_CHECK, "needs"]:
        cant[need] = cant.get(need, 0) + 1
    return Audit(issues, table, len(table), int(table["matched"].sum()) if len(table) else 0, counts,
                 int((issues["rule"] == POSSIBLE).sum()), cant)


def rows_for(result: Audit, which: str, needs: str = "") -> pd.DataFrame:
    """The issues a count lists: a label from `counts`, POSSIBLE_LABEL, or CANT_LABEL (with `needs`, one field's).
    Its length is always the count (`count_for`), so a count that filters the list never says one thing and shows
    another."""
    found = result.issues
    if which == POSSIBLE_LABEL:
        hit = found["rule"] == POSSIBLE
    elif which == CANT_LABEL:
        hit = (found["rule"] == CANT_CHECK) & ((found["needs"] == needs) if needs else True)
    else:
        hit = (found["label"] == which) & ~found["rule"].isin((POSSIBLE, CANT_CHECK))
    return found[hit].reset_index(drop=True)


def count_for(result: Audit, which: str, needs: str = "") -> int:
    """The count beside a filter (see rows_for): a label's, possible matches' or can't-checks' (all, or one field)."""
    if which == POSSIBLE_LABEL:
        return int(result.possible)
    if which == CANT_LABEL:
        return int(result.cant_check.get(needs, 0) if needs else sum(result.cant_check.values()))
    return int(result.counts.get(which, 0))


def match_words(matched: int, total: int) -> str:
    """'3 of 12 lessons match' ('0 of 1 lesson matches')."""
    return f"{matched} of 1 lesson matches" if total == 1 else f"{matched} of {total} lessons match"


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------
CHANGE_COLUMNS = ("side", "kind", "day", "half", "start", "initials", "what", "before", "after", "before_at",
                  "after_at", "between", "unalerted", "note", "tab", "booking_key", "record_id")
SHEET_KINDS = ("instructor swapped", "row added", "row removed", "fill changed")
SALESFORCE_KINDS = ("new booking", "cancellation", "status change", "time change", "resort change", "section change")
SINCE = ("Last refresh", "24 hours", "Since Monday", "Custom")
FILL_WORDS = {"": "normal", "no_instructor": "no instructor", "needs_volunteer": "needs a volunteer",
              "offered": "offered", "session": "session", "other": "another color"}


def _side(side: str) -> str:
    found = _text(side).casefold()
    if found in ("sheet", "ski", "ski sheet"):
        return "sheet"
    if found in ("salesforce", "ski_bookings", "bookings", "sf"):
        return "salesforce"
    raise ValueError(f"No such side: {side!r} (the sheet or Salesforce)")


def unalerted_note() -> str:
    return f"No one was alerted: more than {_n(C.SKI_UNALERTED_DAYS, 'day')} out."


def _when_label(t: pd.Timestamp, today: date | None) -> tuple[str, str]:
    """(the day in words, the time): ('today', '7:00 AM'), ('yesterday', ...), ('on Mon Dec 7', ...)."""
    d = t.date()
    if today is not None and d == today:
        day = "today"
    elif today is not None and d == today - timedelta(days=1):
        day = "yesterday"
    else:
        day = f"on {_day_words(d)}"
    return day, _clock(t.time())


def between(before_at, after_at, now=None) -> str:
    """The two snapshot times a change was seen between: 'Between 1:00 AM and 7:00 AM today', 'Between yesterday
    7:00 PM and today 1:00 AM', 'Between Sun Dec 6, 7:00 PM and Mon Dec 7, 1:00 AM'."""
    t0, t1, ref = _ts(before_at), _ts(after_at), _ts(now)
    if t0 is None or t1 is None:
        return ""
    today = ref.date() if ref is not None else None
    d0, c0 = _when_label(t0, today)
    d1, c1 = _when_label(t1, today)
    if t0.date() == t1.date():
        return f"Between {c0} and {c1} {d1}"

    def one(d: str, c: str) -> str:
        return f"{d[3:]}, {c}" if d.startswith("on ") else f"{d} {c}"
    return f"Between {one(d0, c0)} and {one(d1, c1)}"


def _change(side: str, kind: str, rec: dict, what: str, before: str, after: str, t0, t1, now) -> dict:
    day = _as_day(rec.get("date"))
    start = _start(rec.get("start"))
    half = _half_of(rec.get("half"), start)
    when = _lesson_dt(day, half, start)
    far = when is not None and when - t1 > timedelta(days=C.SKI_UNALERTED_DAYS)
    return {"side": side, "kind": kind, "day": day, "half": half, "start": _hhmm(start),
            "initials": _text(rec.get("initials")), "what": what, "before": before, "after": after,
            "before_at": t0, "after_at": t1, "between": between(t0, t1, now), "unalerted": far,
            "note": unalerted_note() if far else "", "tab": _text(rec.get("tab")),
            "booking_key": _text(rec.get("booking_key")), "record_id": _text(rec.get("record_id"))}


def _sheet_changes(f0, f1, t0, t1, now) -> list[dict]:
    a_all, b_all = _records(f0), _records(f1)
    days0, days1 = _days(a_all), _days(b_all)
    a, b = [r for r in a_all if _on_grid(r)], [r for r in b_all if _on_grid(r)]
    old, new = dict(zip(_keys(a, _diff_base), a)), dict(zip(_keys(b, _diff_base), b))
    old_off = {k[:-1] for k in _keys([r for r in a_all if _off_grid(r)], _diff_base)}
    new_off = {k[:-1] for k in _keys([r for r in b_all if _off_grid(r)], _diff_base)}
    out = []
    for k, rec in new.items():
        was = old.get(k)
        if was is None:
            if _as_day(rec.get("date")) in days0:  # not a day the earlier copy didn't hold yet
                out.append(_change("sheet", "row added", rec, "Moved back onto the grid." if k[:-1] in old_off else
                                   "Added to the grid.", "", "on the grid", t0, t1, now))
            continue
        x, y = _text(was.get("instructor")), _text(rec.get("instructor"))
        if not _same_person(x, y):
            if x and y:
                what = _full_stop(f"Instructor changed from {_who(x)} to {_who(y)}")
            elif y:
                what = _full_stop(f"Instructor put on: {_who(y)}")
            else:
                what = f"No instructor now: {_who(x)} was taken off."
            out.append(_change("sheet", "instructor swapped", rec, what, _who(x), _who(y), t0, t1, now))
        x, y = _text(was.get("fill")).casefold(), _text(rec.get("fill")).casefold()
        if x != y:
            fx, fy = FILL_WORDS.get(x, x), FILL_WORDS.get(y, y)
            out.append(_change("sheet", "fill changed", rec, f"Fill changed from {fx} to {fy}.", fx, fy, t0, t1, now))
    for k, was in old.items():
        if k not in new and _as_day(was.get("date")) in days1:  # not a day the later copy no longer holds
            out.append(_change("sheet", "row removed", was, "Moved below the grid as cancelled." if k[:-1] in new_off
                               else "Taken off the grid.", "on the grid", "", t0, t1, now))
    return out


def _time_words(rec: dict) -> tuple[date | None, str]:
    day, start = _as_day(rec.get("date")), _start(rec.get("start"))
    half = _half_of(rec.get("half"), start)
    return day, (_clock(start) if start is not None else half)


def _reach(records: list[dict]) -> tuple[date, date] | None:
    found = sorted(_days(records))
    return (found[0], found[-1]) if found else None


def _within(day: date | None, reach: tuple[date, date] | None) -> bool:
    return day is not None and reach is not None and reach[0] <= day <= reach[1]


def _salesforce_changes(f0, f1, t0, t1, now) -> list[dict]:
    a, b = _records(f0), _records(f1)
    reach0, reach1 = _reach(a), _reach(b)
    old, new = dict(zip(_keys(a, _booking_base), a)), dict(zip(_keys(b, _booking_base), b))
    out = []
    for k, rec in new.items():
        was = old.get(k)
        status = _text(rec.get("status"))
        if was is None:
            made = _ts(rec.get("created"))
            # New to Salesforce, not only new to the copy's days (a copy of the next 14 days takes a day on each time).
            if _within(_as_day(rec.get("date")), reach0) or (made is not None and made > t0):
                out.append(_change("salesforce", "new booking", rec,
                                   f"New booking in Salesforce: {status or 'no status'}.", "", status, t0, t1, now))
            continue
        before = _text(was.get("status"))
        if _status_key(before) != _status_key(status):
            gone = reading(before) != "not" and reading(status) == "not"
            out.append(_change("salesforce", "cancellation" if gone else "status change", rec,
                               f"Status changed from {before or 'no status'} to {status or 'no status'}.", before,
                               status, t0, t1, now))
        (d0, w0), (d1, w1) = _time_words(was), _time_words(rec)
        if (d0, w0) != (d1, w1):
            x = f"{_day_words(d0)}, {w0}" if d0 else w0
            y = f"{_day_words(d1)}, {w1}" if d1 else w1
            what = (f"Time changed from {w0} to {w1} on {_day_words(d1)}." if d0 == d1 and d1 else
                    f"Time changed from {x} to {y}.")
            out.append(_change("salesforce", "time change", rec, what, x, y, t0, t1, now))
        x, y = _resort(was.get("resort")), _resort(rec.get("resort"))
        if x != y:
            out.append(_change("salesforce", "resort change", rec, f"Resort changed from {_resort_words(x)} to "
                               f"{_resort_words(y)}.", _resort_words(x), _resort_words(y), t0, t1, now))
        x, y = _text(was.get("section")), _text(rec.get("section"))
        if x != y:
            out.append(_change("salesforce", "section change", rec, f"Section changed from {x or 'none'} to "
                               f"{y or 'none'}.", x, y, t0, t1, now))
    for k, was in old.items():
        if k not in new and _within(_as_day(was.get("date")), reach1):  # gone, not only past the copy's days
            out.append(_change("salesforce", "cancellation", was, "No longer in Salesforce's ski bookings.",
                               _text(was.get("status")), "", t0, t1, now))
    return out


def changes(snapshots, side: str, now) -> pd.DataFrame:
    """What changed on one side ('sheet' or 'salesforce'; 'ski' and 'ski_bookings' too), between each two
    snapshots one after the other, newest first (CHANGE_COLUMNS). The sheet: instructor swapped, row added, row
    removed, fill changed. Salesforce: new booking, cancellation, status change, time change, resort change, section
    change. Each carries its two snapshot times (before_at, after_at, and `between` in words, with `now` for "today"
    and "yesterday"); one to a lesson more than config.SKI_UNALERTED_DAYS days after the later snapshot is
    `unalerted`, with its note. Only the days both snapshots hold are compared."""
    which = _side(side)
    found = _snapshot_list(snapshots)
    now = _ts(now) if now is not None else (found[-1][0] if found else None)
    rows: list[dict] = []
    for (t0, f0), (t1, f1) in zip(found, found[1:]):
        rows += (_sheet_changes if which == "sheet" else _salesforce_changes)(f0, f1, t0, t1, now)
    if not rows:
        return pd.DataFrame(columns=list(CHANGE_COLUMNS))
    kinds = SHEET_KINDS + SALESFORCE_KINDS
    rows.sort(key=lambda c: (-c["after_at"].value, c["day"] or date.max,
                             HALVES.index(c["half"]) if c["half"] in HALVES else 2, c["start"], kinds.index(c["kind"])))
    return pd.DataFrame(rows, columns=list(CHANGE_COLUMNS))


def _whole_day(value) -> bool:
    if isinstance(value, datetime):
        return False
    return isinstance(value, date) or bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", _text(value)))


def since(changes: pd.DataFrame, choice, now, last_refresh, custom=None) -> pd.DataFrame:
    """The changes seen (their later snapshot) since a choice of SINCE:
    - "Last refresh": what the newest snapshot brought. last_refresh is its time (`latest(snapshots)`), or a dict
      {side: time} when the sheet and Salesforce were last read at different times; None (or a side left out): that
      side's newest change's.
    - "24 hours" and "Since Monday": counted back from `now` (Utah's clock in real mode, the data's own as-of in
      sample mode, so the sample's changes show on any weekday).
    - "Custom", with custom=(first, last): days, each whole, or times. A (first, last) pair given as the choice is
      Custom too."""
    if changes is None:
        return pd.DataFrame(columns=list(CHANGE_COLUMNS))
    if changes.empty:
        return changes.copy()
    if isinstance(choice, (tuple, list)):
        choice, custom = "Custom", choice
    pick = _text(choice).casefold()
    seen = pd.to_datetime(changes["after_at"])
    ref = _ts(now)
    if ref is None:
        ref = seen.max()
    if pick == "last refresh":
        if isinstance(last_refresh, dict):
            cuts = {_side(k): _ts(v) for k, v in last_refresh.items()}
        else:
            cut = _ts(last_refresh)
            cuts = {} if cut is None else {"sheet": cut, "salesforce": cut}
        keep = pd.Series(False, index=changes.index)
        for side, part in changes.groupby("side"):
            mine = seen[part.index]
            cut = cuts.get(side)
            keep[part.index] = mine >= (mine.max() if cut is None else cut)
    elif pick == "24 hours":
        keep = seen >= ref - timedelta(hours=24)
    elif pick == "since monday":
        keep = seen >= ref.normalize() - timedelta(days=ref.weekday())
    elif pick == "custom":
        if not custom:
            return changes.copy()
        a, b = custom
        lo, hi = _ts(a), _ts(b)
        keep = pd.Series(True, index=changes.index)
        if lo is not None:
            keep &= seen >= lo
        if hi is not None:  # a day (not a time) counts whole
            keep &= seen < hi + timedelta(days=1) if _whole_day(b) else seen <= hi
    else:
        raise ValueError(f"No such choice: {choice!r} (one of {', '.join(SINCE)})")
    return changes[keep.to_numpy()].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Clocks, the summary and the command
# ---------------------------------------------------------------------------
def clock(snap) -> datetime:
    """The audit's "now": Utah's clock in real mode; in sample mode the data's own as-of (its newest source's:
    midnight today, sampleshift.as_of_today), so the sample's changes show on any weekday."""
    from . import data
    if getattr(snap, "mode", "sample") == "real":
        return data.mountain_now()
    stamps = [getattr(snap, name, "") for name in ("refreshed_at", "ski_imported_at", "eq_imported_at",
                                                     "ski_bookings_as_of")]
    stamps += [getattr(s, "as_of", "") for s in (getattr(snap, "salesforce", None) or {}).values()]
    found = [t for t in (_ts(x) for x in stamps) if t is not None]
    return max(found).to_pydatetime() if found else data.mountain_now()


def default_from(snap) -> date:
    """--from's default: the data's as-of day in sample mode (whatever the weekday), Utah's today in real mode."""
    from . import data
    return data.mountain_today() if getattr(snap, "mode", "sample") == "real" else clock(snap).date()


def for_snapshot(snap, first, last, *, events: pd.DataFrame | None = None, now=None, sheet_snapshots=None) -> Audit:
    """The audit of a loaded snapshot (the summary command's; a page may use it with its merged events): its ski
    rows, ski bookings and sheet snapshots, with skicover.must_problems and skidays.needs_instructor on `events`
    (the snapshot's own unless given). The modules built beside this one are imported here, never at the top."""
    import importlib
    skicover = importlib.import_module("roundup.skicover")
    skidays = importlib.import_module("roundup.skidays")
    events = snap.events if events is None else events
    sheet = getattr(snap, "ski_rows", None)
    ski = skicover.inputs(snap)

    def must(row: dict) -> list:
        return skicover.must_problems(row, events, snap.staff, ski)

    ids = {_text(x) for x in sheet["event_id"]} - {""} if sheet is not None and "event_id" in sheet else set()
    mine = events[events["event_id"].isin(ids)] if events is not None and len(events) and ids else None
    by_id = {e["event_id"]: e for e in mine.to_dict("records")} if mine is not None else {}

    def needs(row: dict) -> str:
        ev = by_id.get(_text(row.get("event_id")))
        return skidays.needs_instructor(ev) if ev is not None else ""

    if sheet_snapshots is None:
        sheet_snapshots = importlib.import_module("roundup.snapshots").load("ski", snap.folder)
    return audit(sheet, getattr(snap, "ski_bookings", None), getattr(snap, "ski_bookings_fields", frozenset()),
                 first, last, now=clock(snap) if now is None else now, sheet_snapshots=sheet_snapshots,
                 must=must if ski is not None else None, needs=needs)


def summary(result: Audit) -> dict:
    """Counts only: lessons (M), match (N), counts per label, possible matches, can't-check by field."""
    return {"lessons": int(result.total), "match": int(result.matched), "counts": dict(result.counts),
            "possible": int(result.possible), "cant_check": dict(result.cant_check)}


def summary_lines(found: dict, first: date, last: date, mode: str = "") -> list[str]:
    """The summary command's lines: counts only, never initials, names, disciplines or a number from a source.
    A can't-check field Roundup doesn't know is "another field"."""
    data_words = {"sample": " (sample data)", "real": " (real data)"}.get(mode, "")
    lines = [f"Ski audit{data_words}, {_day_words(first)} to {_day_words(last)}, {last.year}",
             match_words(found["match"], found["lessons"])]
    shown = set()
    for rule in RULES:
        name = label(rule)
        shown.add(name)
        lines.append(f"{name}: {_n(found['counts'][name], 'lesson')}" if name in found["counts"] else
                     f"{name}: turned off")
    other = sum(n for name, n in found["counts"].items() if name not in shown)
    if other:
        lines.append(f"Other checks: {_n(other, 'lesson')}")
    lines.append(f"{POSSIBLE_LABEL}: {_n(found['possible'], 'lesson')}")
    known: dict = {}
    for need, n in found["cant_check"].items():
        words = f"needs {CANT_WORDS[need]}" if need in CANT_WORDS else "another field"
        known[words] = known.get(words, 0) + n
    if not known:
        lines.append(f"{CANT_LABEL}: 0 lessons")
    for words, n in sorted(known.items()):
        lines.append(f"{CANT_LABEL}, {words}: {_n(n, 'lesson')}")
    return lines


def _iso_day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date (YYYY-MM-DD): {text!r}") from None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m roundup.skiaudit",
                                 description="The ski Audit's counts: Salesforce's ski bookings against the ski "
                                             "sheet, lesson by lesson. Counts only.")
    sub = ap.add_subparsers(dest="action", required=True)
    one = sub.add_parser("summary", help="print the counts per issue for a run of days")
    one.add_argument("--from", dest="first", type=_iso_day, default=None,
                     help="the first day (default: the data's as-of day with sample data, today in Utah with real "
                          "data)")
    one.add_argument("--days", type=int, default=14, help="how many days (default 14)")
    args = ap.parse_args(argv)
    if args.days < 1:
        ap.error("--days must be 1 or more")
    import importlib

    from . import data
    snap = data.load_snapshot()
    first = args.first or default_from(snap)
    last = first + timedelta(days=args.days - 1)
    snapshots = importlib.import_module("roundup.snapshots")
    sheet_snaps = snapshots.load("ski", snap.folder)
    now = clock(snap)
    result = for_snapshot(snap, first, last, now=now, sheet_snapshots=sheet_snaps)
    for line in summary_lines(summary(result), first, last, getattr(snap, "mode", "")):
        print(line)
    sheet_changes = changes(sheet_snaps, "sheet", now)
    sf_changes = changes(snapshots.load("ski_bookings", snap.folder), "salesforce", now)
    print(f"What changed: {_n(len(sheet_changes), 'change')} on the ski sheet, {len(sf_changes)} in Salesforce")
    return 0


if __name__ == "__main__":
    sys.exit(main())
