"""Find: one box that answers "when is Pat teaching?", "where's the Scout troop?" and "what's Pepper doing
Saturday?" in one step (pure: no Streamlit, no files; the page is views/search.py).

`search()` reads what was typed and returns ranked `Result`s of seven kinds: a person, a booking, a horse, a
room, a vehicle, a piece of shared equipment and a day. Each one says in words what it is and when it's next
("Teaches 3 lessons in the next 7 days · next: Thu 2:15 PM"). A page that searches as someone types keeps a
`Finder` (the same search, with each booking's words worked out once) and asks it again.

- Words match whatever their case and order: a whole word, the start of one, or (3 letters or more) part of
  one. "scout troop", "troop scout" and "scou" all find "Sample Scout Troop". Question words and parts of the
  day are skipped, so "when is Pat teaching tomorrow morning?" looks for Pat, tomorrow.
- A day in the query ("Saturday", "sat", "12/19", "Dec 19", "December 19, 2026", "tomorrow", "last Saturday")
  narrows everything to that day, and a week or a weekend ("this week", "next week", "the weekend") to its
  days. A date beats a weekday ("Sat 12/26" is Dec 26), and a weekday with a week is that week's day ("Saturday
  next week"). A day or a week on its own finds its days and what's on them. If that finds nothing, every word
  is read as a word ("sun valley" is a place); a word that is a day and a name ("Friday", a horse) finds both.
- A booking matches on its title, group, program (code and name), calendar, type, place, horse, vehicle or
  equipment, and the staff on it. The order: the days asked about; people and things whose name matches (exact
  names first); bookings on or coming up that match by name (the soonest day first, and on one day the better
  match first); people and things that match by something else; bookings on or coming up that match by
  something else; cancelled bookings; what's past (the most recent first). At most LIMIT results.
- "free", "available" or "cover" asks who is free ("who's free Saturday?", "who can cover Pickleball
  tomorrow?"): the first result is "Who's free Saturday in Recreation", Open needs' Who's free on that day, on
  the program the words name, else the first of My programs (Finder.free_result). Not for a volunteer.
- A person is a member of staff. Volunteers are never results and no booking is found by a volunteer's name
  (CLAUDE.md allows their first name and initial only in Day, Agenda and Details), except that a volunteer
  finds themselves, by first name and last initial ("Sam R."), never by surname.
- A role finds what it already sees: a staff member or a volunteer finds themselves, their own bookings (a
  staff member also who is manager on duty) and what anyone may look up: horses, rooms, vehicles, equipment
  and days, each with only their own bookings counted ("On your schedule: ..."). Every other role finds
  everything.
- Participants and riders are never searched: whom an individual lesson is for is left out of its title
  (initials or not), and so is whom a session is for when it comes after " · " (the ski sheet's "SOAR · J.S.",
  initials or not, is found as SOAR; an Equestrian "Group lesson · 2 riders" as Group lesson). Initials in any
  title or group name are never searched; masking a name a source leaves in a subject any other way is the
  source parser's job. Notes and tags are never read, and time off is never a result (nor found by the words
  "time off" in a calendar's name).
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache

import pandas as pd

from . import calendars, people, planning, words
from . import config as C
from .rules import fmt_range, fmt_time

LIMIT = 20       # results shown at most
SOON_DAYS = 7    # a person's or a thing's "next 7 days"
PERSONAL = ("Staff member", "Volunteer")  # roles that find only their own bookings


@dataclass(frozen=True)
class Viewer:
    """Who is searching: the "View as" role, and the person viewing as themselves (a staff member or a
    volunteer). Find names no volunteer but a volunteer themselves, so it never asks whether volunteers may be
    named elsewhere (ui.Context.volunteer_names_ok). `programs`: My programs (departments), which a "who's free"
    search opens on when it names none."""
    role: str = "Leadership"
    staff_id: str = ""
    programs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Query:
    """What was typed: the words to look for, and the day asked about (None: no day). A week or a weekend runs
    from `day` to `last`, and `span` says which in words ("next week"). `free`: it asks who is free ("free",
    "available", "cover": FREE_WORDS), which Find answers first with Who's free for that day."""
    words: tuple[str, ...] = ()
    day: date | None = None
    last: date | None = None
    span: str = ""
    free: bool = False

    @property
    def days(self) -> tuple[date, date] | None:
        """The first and the last day asked about (None: no day)."""
        return None if self.day is None else (self.day, self.last or self.day)


@dataclass(frozen=True)
class Result:
    kind: str                         # "person", "booking", "horse", "room", "vehicle", "equipment", "date" or
                                      # "free" (Who's free that day, on Open needs)
    key: str                          # staff_id, event_id, resource_id, or the day as YYYY-MM-DD
    title: str                        # its name in words, as shown ("Pat Example", "Indoor Climbing · Sample Scout
                                      # Troop" for "IC - Sample Scout Troop", "Bus 05", "Pepper"; words.title)
    what: str                         # what it is, in words ("Instructor · Recreation", "Horse · The Ranch")
    detail: str                       # when it's next, in words ("Teaches 3 lessons in the next 7 days · ...")
    event_ids: tuple[str, ...] = ()   # the bookings it opens (a booking: itself)
    heading: str = ""                 # the Details pop-up's heading for those bookings
    day: date | None = None           # the day asked about (a week's or a weekend's first day), if any
    exact: bool = False               # the whole name was typed
    volunteer: bool = False           # a volunteer (found only where volunteers may be named)
    program: str = ""                 # "free": the program or department Who's free opens on ("": any program)

    @property
    def text(self) -> str:
        """The whole row in words: what a screen reader says."""
        return f"{self.title} · {self.what} · {self.detail}"


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
_INITIALS = re.compile(r"(?<![A-Za-z])(?:[A-Z]\.)+(?![A-Za-z])")  # "J.W.", "S.": a rider's or participant's initials
_TYPED_INITIALS = re.compile(r"(?<![A-Za-z])(?:[A-Za-z]\.)+(?![A-Za-z])")  # the same, typed in any case
_TOKEN = re.compile(r"[a-z0-9]+")
_POSSESSIVE = re.compile(r"['’]s\b", re.I)
_EDGE = "?!.,;:\"'()[]{}“”‘’"
# Question words, little words and parts of the day: "when is Pat teaching tomorrow morning?" looks for "pat".
_STOP = frozenset("""a about afternoon afternoons am an and any anything are at be booked can coming could did do
does doing evening evenings find for from get going how i in is it last me morning mornings my next now of on or
our please pm s schedule see show taught that the their them there these they this those to up upcoming was we
what whats when where wheres which who whos will with work working works teach teaches teaching""".split())
_WEEKDAYS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "thursday": 3,
             "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
_MONTHS = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
           "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
           "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12}
# Asking who is free ("who's free Saturday?", "who can cover Pickleball tomorrow?"): Who's free comes first.
FREE_WORDS = frozenset("free available availability cover covers covering".split())
_RELATIVE = {"today": 0, "tonight": 0, "now": 0, "tomorrow": 1, "tmrw": 1, "yesterday": -1}
_WEEKS = {"this": 0, "next": 1, "last": -1}  # before "week" or "weekend"
_WEEK_WORDS = {shift: word for word, shift in _WEEKS.items()}
_PERIODS = ("week", "weekend")
_SLASH_DATE = re.compile(r"^(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2}|\d{4}))?$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_DAY_NUMBER = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?$")
_YEAR = re.compile(r"^20\d\d$")


def _text(value) -> str:
    if type(value) is str:
        return value
    return "" if value is None or value is pd.NA or value is pd.NaT or value != value else str(value)


def _fold(text) -> str:
    """Lower case, without accents or apostrophes: "José O'Neil" -> "jose oneil"."""
    t = _text(text)
    if not t.isascii():
        t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    return t.lower().replace("'", "").replace("’", "")


@lru_cache(maxsize=8192)
def _words(text: str) -> tuple[str, ...]:
    return tuple(_TOKEN.findall(_fold(text)))


def words_of(text) -> tuple[str, ...]:
    """The words a name is found by: "IC - Sample Scout Troop" -> ("ic", "sample", "scout", "troop")."""
    return _words(_text(text))


def _and(items: list[str]) -> str:
    """'a', 'a and b', 'a, b and c'."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


# ---------------------------------------------------------------------------
# What was typed
# ---------------------------------------------------------------------------
def _full_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


def _nearest(month: int, day: int, today: date) -> date | None:
    """A month and day in the year that puts it nearest today ("1/4" typed in December is next January)."""
    found = [d for d in (_full_date(y, month, day) for y in (today.year - 1, today.year, today.year + 1)) if d]
    return min(found, key=lambda d: (abs((d - today).days), d < today)) if found else None


def _dated(found: date | None, used: int) -> tuple[date | None, int, str]:
    return (found, used, "date") if found else (None, 0, "")


def _month_day(month: int, day: int, pieces: list[str], j: int, today: date) -> tuple[date | None, int, str]:
    """A month and a day, in the year typed after them ("Dec 19 2026", "December 19, 2026") or else the
    nearest one ("Dec 19")."""
    if j < len(pieces) and _YEAR.match(pieces[j]):
        return _dated(_full_date(int(pieces[j]), month, day), 3)
    return _dated(_nearest(month, day, today), 2)


def _date_at(pieces: list[str], i: int, today: date) -> tuple[date | None, int, str]:
    """The day named at pieces[i], how many pieces name it, and how: "date" (12/19, Dec 19, Dec 19 2026,
    2026-12-19), "weekday" (Saturday, sat, last Saturday) or "relative" (today, tomorrow); (None, 0, "") when
    none is named there."""
    p = pieces[i]
    nxt = pieces[i + 1] if i + 1 < len(pieces) else ""
    if p in _RELATIVE:
        return today + timedelta(days=_RELATIVE[p]), 1, "relative"
    if p in _WEEKDAYS:  # the coming one (today, if today is that day)
        return today + timedelta(days=(_WEEKDAYS[p] - today.weekday()) % 7), 1, "weekday"
    if p == "last" and nxt in _WEEKDAYS:  # the one before today
        return today - timedelta(days=(today.weekday() - _WEEKDAYS[nxt]) % 7 or 7), 2, "weekday"
    m = _ISO_DATE.match(p)
    if m:
        return _dated(_full_date(int(m[1]), int(m[2]), int(m[3])), 1)
    m = _SLASH_DATE.match(p)
    if m:
        return _dated(_full_date(int(m[3]), int(m[1]), int(m[2])) if m[3]
                      else _nearest(int(m[1]), int(m[2]), today), 1)
    if p in _MONTHS and _DAY_NUMBER.match(nxt):  # "Dec 19", "december 19th", "Dec 19 2026"
        return _month_day(_MONTHS[p], int(_DAY_NUMBER.match(nxt)[1]), pieces, i + 2, today)
    if _DAY_NUMBER.match(p) and nxt in _MONTHS:  # "19 Dec", "19 December 2026"
        return _month_day(_MONTHS[nxt], int(_DAY_NUMBER.match(p)[1]), pieces, i + 2, today)
    return None, 0, ""


def _week_at(pieces: list[str], i: int, today: date) -> tuple[tuple[date, date, str] | None, int]:
    """The week or weekend named at pieces[i] ("this week", "next week", "last week", "the weekend": Monday to
    Sunday, or Saturday and Sunday), as (first day, last day, in words), and how many pieces name it."""
    p = pieces[i]
    nxt = pieces[i + 1] if i + 1 < len(pieces) else ""
    if p in _WEEKS and nxt in _PERIODS:
        shift, word, used = _WEEKS[p], nxt, 2
    elif p in _PERIODS:
        shift, word, used = 0, p, 1
    else:
        return None, 0
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=shift)
    first = monday + timedelta(days=5 if word == "weekend" else 0)
    return (first, monday + timedelta(days=6), f"{_WEEK_WORDS[shift]} {word}"), used


def parse(query: str, today: date, dates: bool = True, names: frozenset[str] = frozenset()) -> Query:
    """The words to look for and the day or days asked about, from what was typed. A date beats a weekday or a
    word like "tomorrow" ("Sat 12/26" is Dec 26), and either beats a week or a weekend; a weekday with a week is
    that week's day ("Saturday next week"). Of each, the first named counts. dates=False reads every word as a
    word ("sun valley" is a place, not Sunday); `names` are read as words even so (a horse called Friday).
    Initials are never searched ("Pat E." looks for Pat; "M.R." for nothing). "free", "available" or "cover"
    (FREE_WORDS) asks who is free: `free`, and not a word to look for."""
    typed = _TYPED_INITIALS.sub(" ", _POSSESSIVE.sub("", _text(query)))
    pieces = [_fold(p.strip(_EDGE)) for p in typed.split()]
    pieces = [p for p in pieces if p]
    dated = named = weekday = week = None  # the first date; weekday or "tomorrow" (and which weekday); week
    rest, i = [], 0
    while i < len(pieces):
        found, used, how = _date_at(pieces, i, today) if dates else (None, 0, "")
        if used and not names.intersection(pieces[i:i + used]):
            if how == "date":
                dated = dated or found
            elif named is None:
                named, weekday = found, (_WEEKDAYS.get(pieces[i + used - 1]) if how == "weekday" else None)
            i += used
            continue
        span, used = _week_at(pieces, i, today) if dates else (None, 0)
        if used and not names.intersection(pieces[i:i + used]):
            week = week or span
            i += used
            continue
        rest.append(pieces[i])
        i += 1
    day, last, label = dated or named, None, ""
    if dated is None and weekday is not None and week is not None:  # that week's Saturday
        day = week[0] - timedelta(days=week[0].weekday() - weekday)
    elif day is None and week is not None:
        day, last, label = week
    tokens = [t for p in rest for t in _TOKEN.findall(p)]
    free = any(t in FREE_WORDS for t in tokens)
    words = [t for t in tokens if t not in _STOP and t not in FREE_WORDS]
    if not words and day is None and not free:
        words = tokens  # nothing but little words ("the hub" is not): look for them as typed
    return Query(tuple(dict.fromkeys(words)), day, last, label, free)


def has_initials(query: str) -> bool:
    """Whether what was typed has initials in it ("M.R."): riders and participants are never searched."""
    return bool(_TYPED_INITIALS.search(_text(query)))


def day_word(day: date, today: date) -> str:
    """A day as a person would type it: "today", "tomorrow", "Saturday" (this week) or "12/19"."""
    gap = (day - today).days
    if gap == 0:
        return "today"
    if gap == 1:
        return "tomorrow"
    return f"{day:%A}" if 1 < gap < 7 else f"{day.month}/{day.day}"


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------
def _forms(word: str) -> tuple[str, ...]:
    """The word, and its singular for a plural: "lessons" also finds "lesson", "classes" "class"."""
    out = [word]
    if len(word) > 3 and word.endswith("s"):
        out.append(word[:-1])
        if word.endswith("es"):
            out.append(word[:-2])
    return tuple(out)


def _strength(forms: tuple[str, ...], tokens: tuple[str, ...], blob: str) -> int:
    """How well one typed word matches: 3 a whole word, 2 the start of a word, 1 inside a word (only for 3
    letters or more), 0 not at all. `blob` is the tokens joined, to rule most things out at once."""
    short = len(forms[0]) < 3
    if not any(((" " + f) in blob) if short else (f in blob) for f in forms):
        return 0
    best = 0
    for t in tokens:
        for f in forms:
            if t == f:
                return 3
            if t.startswith(f):
                best = 2
            elif best < 1 and not short and f in t:
                best = 1
    return best


@dataclass
class _Cand:
    """Something that can be found, with the words it is found by."""
    kind: str
    key: str
    title: str
    names: tuple[str, ...]                   # words of its name(s): count double
    others: tuple[str, ...] = ()             # the words of everything else about it
    phrases: tuple[tuple[str, ...], ...] = ()  # each whole name, for an exact match

    def __post_init__(self) -> None:
        self.name_blob = " " + " ".join(self.names) + " "
        self.other_blob = " " + " ".join(self.others) + " "

    def match(self, words: tuple[str, ...]) -> tuple[int, bool, bool] | None:
        """(score, strong, exact) when every word matches, else None. Strong: every word is in the name."""
        total, strong = 0, True
        for w in words:
            forms = _forms(w)
            s = _strength(forms, self.names, self.name_blob)
            if s:
                total += 2 * s
                continue
            s = _strength(forms, self.others, self.other_blob)
            if not s:
                return None
            total += s
            strong = False
        exact = strong and any(len(p) == len(words) and sorted(p) == sorted(words) for p in self.phrases)
        return total, strong, exact


@dataclass
class _Hit:
    result: Result
    score: int = 0
    strong: bool = True
    exact: bool = False
    order: int = 0         # 0 on or coming up (or on the days asked about), 1 coming up but cancelled, 2 past
    when: float = 0.0      # sort time: soonest first; past ones most recent first
    day: int = 0           # a booking's day as a number (past: negative); a better match goes first within a day


def _rank(h: _Hit) -> tuple:
    """The days asked about first (in order); then people and things whose name matches (exact names first);
    bookings on or coming up that match by name, the soonest day first and on one day the better match first;
    people and things that match by something else (a role, a department, a place); bookings on or coming up
    that match by something else; cancelled bookings; what's past, the most recent first. So a past booking
    never goes above one coming up, even when its whole name was typed."""
    r = h.result
    tier = 0 if h.exact else 1 if h.strong else 2
    if r.kind == "date":
        return 0, h.when, 0, 0, 0, ""
    if r.kind != "booking":
        return (1 if tier < 2 else 3), tier, h.order, -h.score, h.when, r.title.lower()
    band = (2 if tier < 2 else 4) if h.order == 0 else 5 if h.order == 1 else 6
    return band, h.day, tier, -h.score, h.when, r.title.lower()


# ---------------------------------------------------------------------------
# Words about a booking, a person or a thing
# ---------------------------------------------------------------------------
_TYPE_WHAT = {"individual lesson": "Lesson", "session": "Session", "offering": "Salesforce offering",
              "day group": "Day group", "overnight group": "Overnight group", "camp": "Camp",
              "GF shift": "Group facilitator shift", "staff shift": "Shift", "flex": "Flex shift",
              "MOD": "Manager on duty", "on call": "On call", "meeting": "Meeting", "training": "Training",
              "vehicle": "Vehicle trip", "room booking": "Room booking", "lodge stay": "Lodge stay",
              "banner": "Runs several days", "closure": "Closure"}
_RES_KIND = {"horse": "horse", "room": "room", "lodge room": "room", "area": "room", "vehicle": "vehicle"}
_RES_WHAT = {"horse": "Horse", "room": "Room", "lodge room": "Lodge room", "area": "Shared area",
             "vehicle": "Vehicle", "bike fleet": "Bike fleet"}
_RES_WORDS = {"horse": "horse", "room": "room", "lodge room": "lodge room", "area": "shared area", "vehicle": "vehicle",
              "bike fleet": "bike fleet equipment"}
# A pending status in Find's words ("Requested", never "Request" alone); any other status says its label.
_STATUS_WORDS = {"hold": "On hold", "request": "Requested"}
# The vehicles' own department: a van trip's line names the program it carries, never this ("Vehicle trip", never
# "Vehicle trip · Equipment").
_FLEET = C.PROGRAM_DEPARTMENTS.get("TRANSPORT", "Equipment")
# Which copy of a booking says a time, for "Times differ": the row Find shows (its source), against Salesforce's.
_SAYS = {"outlook": "the calendar", "ski_schedule": "the ski sheet", "equestrian_schedule": "the session sheet",
         "school_district": "the school district's list"}
SALESFORCE = "portal"


def times_differ(ev: dict, twins: list[dict]) -> str:
    """'Times differ: the calendar says 10:00 AM, Salesforce 10:30 AM' for a booking shown once whose Salesforce twin
    (twins.pairs, folded away) starts at another time; '' when they agree or it has none."""
    start = pd.Timestamp(ev["start"])
    theirs = sorted({pd.Timestamp(t["start"]) for t in twins if _text(t.get("source")) == SALESFORCE} - {start})
    if not theirs:
        return ""
    says = _SAYS.get(_text(ev.get("source")), "the calendar")
    return f"Times differ: {says} says {fmt_time(start)}, Salesforce {' or '.join(fmt_time(s) for s in theirs)}"


# How a person's or a thing's bookings are counted, in words.
_TALLY = (("lesson", "lessons", {"individual lesson", "session", "offering"}),
          ("group", "groups", {"day group", "overnight group", "camp"}),
          ("shift", "shifts", {"staff shift", "GF shift", "flex"}),
          ("duty", "duties", {"MOD", "on call"}),
          ("meeting", "meetings", {"meeting"}),
          ("training", "trainings", {"training"}),
          ("trip", "trips", {"vehicle"}),
          ("lodge stay", "lodge stays", {"lodge stay"}))
_TEACHING = {"lesson", "group"}


def tally(types: list[str], verb: bool = False) -> str:
    """'2 lessons and 1 shift'; with verb, 'Teaches 2 lessons and 1 group' or 'Works 3 shifts' when that's
    all there is."""
    counts = []
    for one, many, kinds in _TALLY:
        n = sum(t in kinds for t in types)
        if n:
            counts.append((one, n, many))
    rest = len(types) - sum(n for _, n, _ in counts)
    if rest:
        counts.append(("booking", rest, "bookings"))
    if not counts:
        return ""
    text = _and([f"{n} {one if n == 1 else many}" for one, n, many in counts])
    kinds = {one for one, _, _ in counts}
    if verb and kinds <= _TEACHING:
        return f"Teaches {text}"
    if verb and kinds == {"shift"}:
        return f"Works {text}"
    return text


def _day_text(day: date, today: date) -> str:
    """'Today', 'Tomorrow', 'Yesterday' or 'Sat Dec 19'."""
    gap = (day - today).days
    return {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(gap, f"{day:%a %b} {day.day}")


def _on_day(day: date, today: date) -> str:
    """'today', 'tomorrow', 'yesterday' or 'on Sat Dec 19' (after a count: '2 lessons on Sat Dec 19')."""
    text = _day_text(day, today)
    return text.lower() if text in ("Today", "Tomorrow", "Yesterday") else f"on {text}"


def _when(ts: pd.Timestamp, today: date, all_day: bool = False) -> str:
    """'today 2:15 PM', 'Thu 2:15 PM' (this week), 'Mon Dec 28, 9:00 AM'; '(all day)' for an all-day one."""
    gap = (ts.date() - today).days
    if 0 <= gap < 7:
        day = "today" if gap == 0 else "tomorrow" if gap == 1 else f"{ts:%a}"
        return f"{day} (all day)" if all_day else f"{day} {fmt_time(ts)}"
    day = f"{ts:%a %b} {ts.day}"
    return f"{day} (all day)" if all_day else f"{day}, {fmt_time(ts)}"


def _last_day(end: pd.Timestamp) -> date:
    """The day a timed booking ends on (one that ends at midnight ends the day before)."""
    return (end - pd.Timedelta(microseconds=1)).date()


def _next_words(ev: dict, today: date, now: pd.Timestamp) -> str:
    if ev["start"] <= now < ev["end"]:
        if ev["all_day"]:
            return "on now (all day)"
        end = ev["end"]  # a booking over several days says the day it ends: "until Wed 11:00 AM"
        return f"on now until {fmt_time(end) if _last_day(end) <= now.date() else _when(end, today)}"
    return "next: " + _when(ev["start"], today, ev["all_day"])


def _span(ev: dict, today: date, now: pd.Timestamp) -> str:
    """'Tomorrow, 10:30 AM–11:45 AM', 'Mon Dec 21 – Fri Dec 25, all day', 'Sun Dec 13, 4:00 PM – Wed Dec 16,
    11:00 AM', plus 'on now' or '(past)'."""
    start, end = ev["start"], ev["end"]
    if ev["all_day"]:
        last = (end - pd.Timedelta(days=1)).date()
        text = _day_text(start.date(), today)
        text += ("" if last <= start.date() else f" – {_day_text(last, today)}") + ", all day"
    elif _last_day(end) > start.date():  # over several days (or overnight): the day it ends too
        text = (f"{_day_text(start.date(), today)}, {fmt_time(start)} – "
                f"{_day_text(end.date(), today)}, {fmt_time(end)}")
    else:
        text = f"{_day_text(start.date(), today)}, {fmt_range(start, end)}"
    if start <= now < end:
        return text + " · on now"
    return text + " (past)" if end <= now else text


def _period(q: Query, today: date) -> tuple[date, date, str]:
    """The days a person's or a thing's bookings are counted over, and those days in words."""
    if q.day is None:
        return today, today + timedelta(days=SOON_DAYS - 1), f"in the next {SOON_DAYS} days"
    if q.last is not None:
        return q.day, q.last, q.span
    return q.day, q.day, _on_day(q.day, today)


def _within(evs: list[dict], first: date, last: date) -> list[dict]:
    lo, hi = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    return [e for e in evs if e["start"] < hi and e["end"] > lo]


def _next(evs: list[dict], now: pd.Timestamp) -> dict | None:
    """The next booking (one on now counts): a timed one before an all-day duty or banner."""
    ahead = [e for e in evs if e["end"] > now]
    timed = [e for e in ahead if not e["all_day"]]
    return (timed or ahead or [None])[0]


def _outside(first: date, last: date, covered) -> bool:
    """Whether the days asked about all fall outside the days the data covers."""
    return covered is not None and (last < covered[0] or first > covered[1])


def _covered_text(covered) -> str:
    a, b = covered
    return f"{a:%b} {a.day} – {b:%b} {b.day}, {b:%Y}"


# ---------------------------------------------------------------------------
# Who may find what
# ---------------------------------------------------------------------------
def _viewer(role_view) -> Viewer:
    """A Viewer, from a Viewer or anything with .role and .staff_id (and .programs: ui.View)."""
    if isinstance(role_view, Viewer):
        return role_view
    if role_view is None:
        return Viewer()
    return Viewer(_text(getattr(role_view, "role", "")) or "Leadership", _text(getattr(role_view, "staff_id", "")),
                  tuple(str(p) for p in (getattr(role_view, "programs", None) or ())))


def free_choice(words: tuple[str, ...], programs=()) -> str:
    """The program or department a "who's free" search is about, as Who's free's Program list has them
    (needs.program_choices): one a word names (a code, "pb", or a word of its name: "pickleball", "equestrian",
    "ski"), else the first of `programs` (My programs) that runs programs, else "" (any program)."""
    from . import needs as needs_mod
    choices, first = needs_mod.program_choices(list(programs))
    for w in words:
        for c in choices[1:]:
            if c in C.PROGRAMS:
                found = w == c.lower() or w in words_of(C.PROGRAMS[c]["name"])
            else:
                found = w in words_of(c) or w in {k.lower() for k, d in C.PROGRAM_DEPARTMENTS.items() if d == c}
            if found:
                return c
    return choices[first] if first else ""


def _choice_words(choice: str) -> str:
    """'Recreation', or a program in full with its code: 'Pickleball (PB)' (needs.program_label)."""
    from . import needs as needs_mod
    return needs_mod.program_label(choice)


def _own(events: pd.DataFrame, viewer: Viewer) -> pd.DataFrame:
    """The bookings this role may find: every one, or a staff member's or a volunteer's own (a staff member
    also sees who is manager on duty, as everywhere else in Roundup). Never time off."""
    if events is None or events.empty:
        return pd.DataFrame(columns=_COLUMNS)
    events = events[events["event_type"] != "time off"]
    if viewer.role not in PERSONAL:
        return events
    mine = (planning.on_mask(events, viewer.staff_id) if viewer.staff_id
            else pd.Series(False, index=events.index, dtype=bool))
    if viewer.role == "Staff member":
        mine = mine | (events["event_type"] == "MOD")
    return events[mine]


# The columns a search reads (never notes): fewer columns make each search quicker.
_COLUMNS = ["event_id", "title", "group_name", "program_code", "program", "calendar", "cal", "cals", "department",
            "location", "event_type", "rooms", "vehicles", "equipment", "staff", "start", "end", "all_day", "status",
            "tags", "source"]
_LISTS = ("rooms", "vehicles", "equipment", "staff", "tags", "cals")


def _records(events: pd.DataFrame) -> list[dict]:
    if events.empty:
        return []
    out = events[[c for c in _COLUMNS if c in events.columns]].sort_values(["start", "title"]).to_dict("records")
    missing = [c for c in _COLUMNS if c not in events.columns and c not in _LISTS]
    for e in out:
        for col in _LISTS:
            value = e.get(col)
            e[col] = list(value) if isinstance(value, (list, tuple)) else []
        for col in missing:  # a source without that column: nothing to match on
            e[col] = False if col == "all_day" else ""
    return out


def _codes(value) -> list[str]:
    """"IC/TB" -> ["IC", "TB"]."""
    return [c for c in re.split(r"[/,; ]+", _text(value)) if c]


_CODE_PREFIX = re.compile(r"^\s*([A-Za-z0-9]+(?:\s*/\s*[A-Za-z0-9]+)*)\s*[-–—]\s*")  # "IC/TB - "


def _lesson_name(title: str) -> str:
    """What an individual lesson is called, without whom it is for, masked or not: "IC - J.W." -> "IC",
    "Ski lesson · P.G." -> "Ski lesson", anything else -> "" (found by its program, place and staff)."""
    head, dot, _ = title.partition(" · ")
    if dot:
        return head
    m = _CODE_PREFIX.match(title)
    return m[1] if m else ""


def _session_name(title: str) -> str:
    """What a session is called, without whom or how many it is for (what comes after its last " · ", as the TV
    board reads it): "SOAR · J.S." -> "SOAR" (a ski sheet cell that names a participant, masked or not),
    "Group lesson · 2 riders" -> "Group lesson"."""
    head, dot, _ = title.rpartition(" · ")
    return head if dot else title


_TIME_OFF = re.compile(r"\s*(?:&|\band\b)?\s*\btime off\b", re.I)


def _calendar_words(key: str) -> str:
    """A calendar's name as a booking on it is found by, never with "time off" in it: time off is never a
    result, so "On duty & time off" finds its duties as "On duty"."""
    return _TIME_OFF.sub("", calendars.label(key))


def _now(today: date, now) -> pd.Timestamp:
    return pd.Timestamp(now) if now is not None else pd.Timestamp(datetime.combine(today, time(0, 0)))


class Finder:
    """The schedule as one role may search it: its bookings, people and things, and who and what is on each
    booking. Build one per snapshot and role and keep it: each booking's words are worked out once, so the
    searches after the first are quick."""

    def __init__(self, events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, role_view=None, *,
                 twins: dict[str, list[dict]] | None = None):
        viewer = _viewer(role_view)
        self.viewer = viewer
        # A booking shown once (ui.Context.fold_ski) -> its Salesforce twins folded away (start, source): a result
        # says when their times differ (times_differ).
        self.twins = {str(k): list(v) for k, v in (twins or {}).items() if v}
        self.records = _records(_own(events, viewer))
        self.active = [e for e in self.records if e["status"] != "cancelled"]
        self.staff = staff.to_dict("records") if staff is not None and not staff.empty else []
        self.vols = {str(p["staff_id"]) for p in self.staff if p.get("role") == "volunteer"}
        self.names = {str(p["staff_id"]): _text(p.get("name")) for p in self.staff}
        # The names a booking may be found by: staff in full, never a volunteer's (a volunteer's own, by first
        # name and initial, when they search themselves).
        self.findable = {sid: (people.short_name(n) if sid in self.vols else n) for sid, n in self.names.items()
                         if n and (sid not in self.vols or self._me(sid))}
        self.resources = resources.to_dict("records") if resources is not None and not resources.empty else []
        self.resource_frame = resources if resources is not None and not resources.empty else None
        self.res_names = {_text(r["resource_id"]): _text(r.get("name")) for r in self.resources}
        self.res_type = {_text(r["resource_id"]): _text(r.get("resource_type")) for r in self.resources}
        # As in rules.resource_lookup: a booking names a resource by its id or its name.
        self.lookup = {**{rid: rid for rid in self.res_names}, **{n: rid for rid, n in self.res_names.items() if n}}
        # Words that read as a day or a week and are (part of) a name ("Friday", a horse): searched both ways.
        self.day_names = frozenset(w for n in [*self.findable.values(), *self.res_names.values()]
                                   for w in words_of(n) if w in _WEEKDAYS or w in _RELATIVE or w in _PERIODS)
        self._by_person: dict[str, list[dict]] | None = None
        self._by_res: dict[str, list[dict]] | None = None

    def _me(self, sid: str) -> bool:
        """Whether this is the person searching (a staff member or a volunteer, viewing as themselves)."""
        return bool(self.viewer.staff_id) and sid == self.viewer.staff_id

    def resources_of(self, ev: dict) -> list[str]:
        found = [self.lookup.get(_text(x)) for x in [*ev["rooms"], *ev["vehicles"], *ev["equipment"]]]
        return list(dict.fromkeys(r for r in found if r))

    def _index(self) -> None:
        """Who and what is on each booking that's on (worked out only when a person or a thing is found)."""
        by_person, by_res = defaultdict(list), defaultdict(list)
        for e in self.active:
            for sid in dict.fromkeys([*map(str, e["staff"]), *planning.volunteers_added(e)]):
                by_person[sid].append(e)
            for rid in self.resources_of(e):
                by_res[rid].append(e)
        self._by_res, self._by_person = by_res, by_person

    def on_person(self, sid: str) -> list[dict]:
        if self._by_person is None:
            self._index()
        return self._by_person.get(sid, [])

    def on_resource(self, rid: str) -> list[dict]:
        if self._by_res is None:
            self._index()
        return self._by_res.get(rid, [])

    # -- bookings ---------------------------------------------------------------------------------------
    def booking_cand(self, ev: dict) -> _Cand:
        cand = ev.get("_cand")
        if cand is None:
            cand = ev["_cand"] = self._booking_cand(ev)
        return cand

    def _booking_cand(self, ev: dict) -> _Cand:
        # Participants and riders are never searched: whom a lesson or a session is for is left out, and so are
        # initials anywhere in a title or group name.
        lesson, session = ev["event_type"] == "individual lesson", ev["event_type"] == "session"
        title, group = _text(ev["title"]), _text(ev["group_name"])
        if lesson:
            title, group = _lesson_name(title), ""
        elif session:
            title, group = _session_name(title), _session_name(group)
        title, group = _INITIALS.sub(" ", title), _INITIALS.sub(" ", group)
        name_words, group_words = words_of(title), words_of(group)
        codes = _codes(ev["program_code"])
        # The title without its program code ("IC - Sample Scout Troop" -> "sample scout troop"): typing the
        # whole of that is an exact match; typing only "IC" finds every IC booking, soonest first.
        m = _CODE_PREFIX.match(title)
        core = (words_of(title[m.end():]) if m and {c.strip().lower() for c in m[1].split("/")}
                <= {c.lower() for c in codes} else () if lesson else name_words)
        cals = ev["cals"] or [ev.get("cal") or ""]
        kit = [*ev["rooms"], *ev["vehicles"], *ev["equipment"]]
        others = " ".join(map(_text, [
            *codes, *(C.PROGRAMS.get(c, {}).get("name", "") for c in codes), ev["program"], ev["calendar"],
            *(_calendar_words(k) for k in cals if k), ev["department"], ev["location"], ev["event_type"],
            _TYPE_WHAT.get(ev["event_type"], ""), *kit, *(self.res_names.get(_text(x), "") for x in kit),
            *(words.vehicle(x) for x in ev["vehicles"]),
            *(self.findable[s] for s in map(str, ev["staff"]) if s in self.findable)]))
        return _Cand("booking", _text(ev["event_id"]), _text(ev["title"]), name_words + group_words,
                     words_of(others), tuple(p for p in (core, group_words) if p))

    def booking_result(self, ev: dict, today: date, now: pd.Timestamp, day: date | None,
                       exact: bool = False) -> Result:
        kind = _TYPE_WHAT.get(ev["event_type"], words.kind(ev["event_type"]) or "Booking")
        # Its title in words ("AR - Morning Group" reads "Archery · Morning Group", "B05- Sample School pickup" "Bus
        # 05 · Sample School pickup"); what it's found by is unchanged, so typing "AR" or "B05" still finds it.
        eid, title = _text(ev["event_id"]), words.title(ev, self.resource_frame) or _text(ev["title"])
        # What it's about: its program, else its department, never one that says the kind again ("Lesson · Ski &
        # Snowboard", not "Lesson · Ski & Snowboard Lesson"), nor its title again (a duty's program is its own name:
        # "Duty · Equestrian", never "Barn chores" over "Duty · Barn chores", cp3a #22).
        about = next((a for a in (_text(ev["program"]), _text(ev["department"]))
                      if a and a != C.UNASSIGNED and not set(words_of(kind)) <= set(words_of(a))
                      and words_of(a) != words_of(title)), "")
        what = f"{kind} · {about}" if about else kind
        bits = []
        status = _text(ev["status"])
        if status == "cancelled":
            bits.append("Cancelled")
        elif planning.is_draft(ev):
            bits.append("Draft")
        elif status in C.PENDING_STATUSES:
            bits.append(_STATUS_WORDS.get(status) or C.STATUSES.get(status, {}).get("label", status.title()))
        bits.append(_span(ev, today, now))
        if ev["event_type"] == "vehicle" and what == f"{kind} · {_FLEET}":
            what = kind  # the vehicles' own department says nothing: "Vehicle trip", never "Vehicle trip · Equipment"
        differ = times_differ(ev, self.twins.get(_text(ev["event_id"]), []))
        if differ:
            bits.append(differ)
        # A room by its name on the resources list ("Board Room"), never its id alone.
        rooms = [self.res_names.get(self.lookup.get(_text(x), ""), "") or _text(x) for x in ev["rooms"]]
        where = ", ".join(r for r in rooms if r) or _text(ev["location"])
        if where:
            bits.append(where)
        # A vehicle by its name ("Bus 05", never "B05" alone: words.vehicle), equipment by the resources list's.
        kit = ([words.vehicle(self.lookup.get(_text(x), _text(x)), self.resource_frame) for x in ev["vehicles"]]
               + [self.res_names.get(_text(x)) or _text(x) for x in ev["equipment"]])
        if kit:
            bits.append(", ".join(kit))
        # Volunteers are never listed here, nor the person searching: their own results never end with their name.
        crew = [people.short_name(self.names[s]) for s in map(str, ev["staff"])
                if self.names.get(s) and s not in self.vols and not self._me(s)]
        if crew:
            bits.append(_and(crew) if len(crew) <= 2 else f"{crew[0]}, {crew[1]} and {len(crew) - 2} more")
        if title.startswith(f"{kind} · "):  # "Group facilitator shift · Sample Retreat": its line says the kind
            title = title[len(kind) + 3:]
        return Result("booking", eid, title, what, " · ".join(bits), (eid,), title, day, exact)

    def booking_hits(self, q: Query, today: date, now: pd.Timestamp) -> list[_Hit]:
        days = q.days
        evs = self.records if days is None else _within(self.records, *days)
        out = []
        for ev in evs:
            if q.words:
                found = self.booking_cand(ev).match(q.words)
                if found is None:
                    continue
                score, strong, exact = found
            else:  # a day on its own: everything on it
                score, strong, exact = 0, True, False
            start = ev["start"]
            # A cancelled booking still shows (it says so), after the ones that are on.
            cancelled = 1 if ev["status"] == "cancelled" else 0
            if days is not None:  # each day's own timed bookings by time; all-day ones and longer runs after
                first, last = days
                timed = not ev["all_day"] and first <= start.date() <= last
                order, when = cancelled, start.timestamp() + (0 if timed else 1e10)
                day = max(start.date(), first).toordinal()
            elif ev["end"] > now:  # on or coming up: the soonest first
                soon = max(start, now)
                order, when, day = cancelled, soon.timestamp(), soon.date().toordinal()
            else:  # past: the most recent first
                order, when, day = 2, -start.timestamp(), -start.date().toordinal()
            out.append(_Hit(self.booking_result(ev, today, now, q.day, exact), score, strong, exact, order, when,
                            day))
        return out

    # -- people and things -----------------------------------------------------------------------------
    def _summary(self, title: str, evs: list[dict], q: Query, today: date, now: pd.Timestamp, covered,
                 verb: bool = False, volunteer: bool = False, yours: bool = False) -> tuple[str, tuple[str, ...], str]:
        """(detail, the bookings it opens, the pop-up's heading) for a person or a thing. yours: a thing, as a
        staff member or a volunteer sees it (only their own bookings count, and the words say so)."""
        first, last, label = _period(q, today)
        if q.day is not None and _outside(first, last, covered):
            return f"Outside the data, which covers {_covered_text(covered)}", (), ""
        inside = _within(evs, first, last)
        nxt = _next(evs, now)
        if inside:
            types = [e["event_type"] for e in inside]
            if volunteer:
                text = f"Volunteers at {tally(types)}"
            elif yours:
                text = f"On your schedule: {tally(types)}"
            else:
                text = _cap(tally(types, verb=verb))
            text += f" {label}"
            if q.day is not None and q.last is None:  # one day: at what times
                times = [fmt_time(e["start"]) for e in inside if not e["all_day"]]
                if times:
                    text += f" · at {_and(times)}" if len(times) <= 3 else f" · first at {times[0]}"
            else:  # the next one: in the week or weekend asked about, or at all
                coming = _next(inside, now) if q.last is not None else nxt
                if coming is not None:
                    text += f" · {_next_words(coming, today, now)}"
            heading = (f"{title} · next {SOON_DAYS} days" if q.day is None
                       else f"{title} · {label}" if q.last is not None else f"{title} · {_day_text(q.day, today)}")
            return text, tuple(e["event_id"] for e in inside), heading
        ahead = [e for e in evs if e["end"] > now][:10]
        none = f"Not on your schedule {label}" if yours else f"Nothing {label}"
        if nxt is None:
            return (none if q.day or yours else "Nothing coming up"), (), ""
        return f"{none} · {_next_words(nxt, today, now)}", tuple(e["event_id"] for e in ahead), f"{title} · coming up"

    @staticmethod
    def _thing_hit(found, result: Result, evs: list[dict], now: pd.Timestamp) -> _Hit:
        score, strong, exact = found
        nxt = _next(evs, now)
        when = max(nxt["start"].timestamp(), now.timestamp()) if nxt is not None else float("inf")
        return _Hit(result, score, strong, exact, 0 if nxt is not None else 2, when)

    def people_hits(self, q: Query, today: date, now: pd.Timestamp, covered) -> list[_Hit]:
        out = []
        for p in self.staff:
            sid = str(p["staff_id"])
            vol = sid in self.vols
            if self.viewer.role in PERSONAL and not self._me(sid):
                continue  # a staff member or volunteer finds only themselves
            if vol and not self._me(sid):
                continue  # a volunteer is never found by name, except by themselves
            if not self.names[sid]:
                continue
            name = people.short_name(self.names[sid]) if vol else self.names[sid]
            role, dept = _text(p.get("role")) or "staff", _text(p.get("department"))
            words = words_of(name)
            found = _Cand("person", sid, name, words, words_of(f"{role} {dept}"), (words,)).match(q.words)
            if found is None:
                continue
            evs = self.on_person(sid)
            detail, ids, heading = self._summary(name, evs, q, today, now, covered, verb=True, volunteer=vol)
            what = _cap(role) + (f" · {dept}" if dept and dept != C.UNASSIGNED else "")
            result = Result("person", sid, name, what, detail, ids, heading, q.day, found[2], vol)
            out.append(self._thing_hit(found, result, evs, now))
        return out

    def resource_hits(self, q: Query, today: date, now: pd.Timestamp, covered) -> list[_Hit]:
        out = []
        for r in self.resources:
            rid, name, rtype = _text(r["resource_id"]), _text(r.get("name")), _text(r.get("resource_type"))
            loc = _text(r.get("location"))
            kind = _RES_KIND.get(rtype, "equipment")
            said = words_of(words.vehicle(rid)) if kind == "vehicle" else ()  # "bus 05" for B05 too
            phrases = tuple(dict.fromkeys(p for p in (words_of(name), words_of(rid), said) if p))
            found = _Cand(kind, rid, name, tuple(w for p in phrases for w in p),
                          words_of(f"{_RES_WORDS.get(rtype, rtype)} {loc}"), phrases).match(q.words)
            if found is None:
                continue
            evs = self.on_resource(rid)
            shown = words.vehicle(rid, self.resource_frame) if kind == "vehicle" else (name or rid)  # "Bus 05"
            detail, ids, heading = self._summary(shown, evs, q, today, now, covered,
                                                 yours=self.viewer.role in PERSONAL)
            what = _RES_WHAT.get(rtype, _cap(rtype) or "Equipment") + (f" · {loc}" if loc else "")
            result = Result(kind, rid, shown, what, detail, ids, heading, q.day, found[2])
            out.append(self._thing_hit(found, result, evs, now))
        return out

    def day_hit(self, day: date, today: date, covered) -> _Hit:
        title = f"{day:%A, %B} {day.day}" + (f", {day.year}" if day.year != today.year else "")
        gap = (day - today).days
        what = ({0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(gap)
                or (f"In {gap} days" if gap > 0 else f"{-gap} days ago"))
        personal = self.viewer.role in PERSONAL
        on = _within(self.active, day, day)
        if personal:  # "on your schedule": their own, not who else is manager on duty
            on = [e for e in on if planning.on_it(e, self.viewer.staff_id)]
        where = "on your schedule" if personal else "on the schedule"
        if _outside(day, day, covered):
            detail = f"Outside the data, which covers {_covered_text(covered)}"
        elif on:
            detail = f"{_cap(tally([e['event_type'] for e in on]))} {where}"
        else:
            detail = f"Nothing {where}"
        result = Result("date", day.isoformat(), title, what, detail, tuple(e["event_id"] for e in on),
                        title, day, True)
        return _Hit(result, exact=True, when=day.toordinal())

    # -- the two things the page asks for ----------------------------------------------------------------
    def search(self, query: str, today: date, *, now: datetime | None = None,
               covered: tuple[date, date] | None = None, limit: int = LIMIT) -> list[Result]:
        """Everything this role may find for `query`, best first, at most `limit`.

        now: the time "next" and "past" count from (default: the start of today). covered: the first and last day
        the data covers, so a day outside them says so instead of "nothing on"."""
        q = parse(query, today)
        free = [self.free_result(q, today, covered)] if q.free and self.viewer.role != "Volunteer" else []
        if not q.words and q.day is None:
            return free[:max(0, limit)]
        now_ts = _now(today, now)
        hits = self._hits(q, today, now_ts, covered)
        if not hits and q.day is not None and q.words:
            # A word that reads as a day may be part of a name ("Sun Valley"): look for every word as typed.
            hits = self._hits(parse(query, today, dates=False), today, now_ts, covered)
        elif q.day is not None and self.day_names:
            # A word that is a day or a week and a name ("Friday", a horse): the people and things it names too.
            named = parse(query, today, names=self.day_names)
            if named != q and named.words:
                seen = {(h.result.kind, h.result.key) for h in hits}
                more = [h for h in self._named(named, today, now_ts, covered)
                        if h.strong and (h.result.kind, h.result.key) not in seen]
                hits = sorted(hits + more, key=_rank)
        return [*free, *(h.result for h in hits)][:max(0, limit)]

    def free_result(self, q: Query, today: date, covered=None) -> Result:
        """"Who's free tomorrow in Recreation" for a search that asks who is free (Query.free): Open needs' Who's
        free on that day (a week's: its first day from today on; no day: today), on the program the search names
        (free_choice), else the first of My programs, else any program. Not for a volunteer, whose menu has no
        Open needs."""
        day = q.day or today
        if q.last is not None and day < today <= q.last:
            day = today
        choice = free_choice(q.words, self.viewer.programs)
        where = f" in {_choice_words(choice)}" if choice else ""
        if _outside(day, day, covered):
            detail = f"Outside the data, which covers {_covered_text(covered)}"
        else:
            detail = "Who could take something then, within their hours and days off"
        return Result("free", day.isoformat(), f"Who's free {_on_day(day, today)}{where}", "Open needs", detail,
                      day=day, exact=True, program=choice)

    def _named(self, q: Query, today: date, now: pd.Timestamp, covered) -> list[_Hit]:
        """The people and the things that match."""
        return self.people_hits(q, today, now, covered) + self.resource_hits(q, today, now, covered)

    def _hits(self, q: Query, today: date, now: pd.Timestamp, covered) -> list[_Hit]:
        if q.words:
            hits = self._named(q, today, now, covered)
        else:  # the day asked about, or each day of the week or weekend
            first, last = q.days
            hits = [self.day_hit(first + timedelta(days=n), today, covered) for n in range((last - first).days + 1)]
        return sorted(hits + self.booking_hits(q, today, now), key=_rank)

    def examples(self, today: date, *, now: datetime | None = None) -> list[str]:
        """Three searches that find something right now, made from the schedule itself (for an empty box):
        a person, a group and a horse for the people who plan; your own day, a room and a horse for a staff
        member or a volunteer; days to fill in."""
        now_ts = _now(today, now)
        personal = self.viewer.role in PERSONAL
        soon = [e for e in self.active if e["end"] > now_ts
                and (not personal or planning.on_it(e, self.viewer.staff_id))]
        horses = {rid for rid, t in self.res_type.items() if t == "horse"}
        out: list[str] = []
        asked: set[date] = set()  # days an example already asks about

        def add(text: str, day: date | None = None) -> None:
            if text and text not in out and len(out) < 3 and (day is None or day not in asked):
                out.append(text)
                if day is not None:
                    asked.add(day)

        if personal:
            if soon:
                first = max(soon[0]["start"].date(), today)
                add(f"What am I doing {day_word(first, today)}?", first)
            room = next((_text(r) for e in soon for r in e["rooms"] if _text(r)), "")
            if room:
                add(f"When am I in {room}?")
        else:
            teacher = next((self.names[s] for e in soon if e["event_type"] in C.PROGRAM_EVENT_TYPES
                            for s in map(str, e["staff"]) if self.names.get(s) and s not in self.vols), "")
            if teacher:
                add(f"When is {teacher} teaching?")
            group = next((_text(e["group_name"]) for e in soon if e["event_type"] in C.GROUP_EVENT_TYPES
                          and _text(e["group_name"]) and not _INITIALS.search(_text(e["group_name"]))), "")
            if group:
                add(f"Where's {group}?")
        horse = next(((self.res_names[rid], e["start"].date()) for e in soon if e["start"].date() >= today
                      for rid in self.resources_of(e) if rid in horses), None)
        if horse:
            add(f"What's {horse[0]} doing {day_word(horse[1], today)}?", horse[1])
        # Days to fill in: tomorrow, the coming Saturday (a week on, when that's today or tomorrow), today.
        saturday = today + timedelta(days=(5 - today.weekday()) % 7)
        if saturday <= today + timedelta(days=1):
            saturday += timedelta(days=7)
        for day in (today + timedelta(days=1), saturday, today):
            add(_cap(day_word(day, today)), day)
        return out


# ---------------------------------------------------------------------------
# The two things the page asks for
# ---------------------------------------------------------------------------
def search(query: str, events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, today: date,
           role_view=None, *, now: datetime | None = None, covered: tuple[date, date] | None = None,
           limit: int = LIMIT) -> list[Result]:
    """Everything this role may find for `query`, best first, at most `limit` (Finder.search, once).

    role_view: a Viewer, or anything with .role and .staff_id (ui.View)."""
    return Finder(events, staff, resources, role_view).search(query, today, now=now, covered=covered, limit=limit)


def examples(events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, today: date, role_view=None,
             *, now: datetime | None = None) -> list[str]:
    """Three example searches for an empty box (Finder.examples, once)."""
    return Finder(events, staff, resources, role_view).examples(today, now=now)
