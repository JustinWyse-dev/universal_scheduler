"""Find: one box that answers "when is Pat teaching?", "where's the Scout troop?" and "what's Pepper doing
Saturday?" in one step (pure: no Streamlit, no files; the page is views/search.py).

`search()` reads what was typed and returns ranked `Result`s of seven kinds: a person, a booking, a horse, a
room, a vehicle, a piece of shared equipment and a day. Each one says in words what it is and when it's next
("Teaches 3 lessons in the next 7 days · next: Thu 2:15 PM"). A page that searches as someone types keeps a
`Finder` (the same search, with each booking's words worked out once) and asks it again.

- Words match whatever their case and order: a whole word, the start of one, or (3 letters or more) part of
  one. "scout troop", "troop scout" and "scou" all find "Sample Scout Troop". Question words are skipped, so
  "when is Pat teaching?" looks for Pat. A day in the query ("Saturday", "sat", "12/19", "Dec 19",
  "tomorrow") narrows everything to that day; a day on its own finds the day and what's on it. If that finds
  nothing, every word is read as a word ("sun valley" is a place).
- A booking matches on its title, group, program (code and name), calendar, type, place, horse, vehicle or
  equipment, and the staff on it. Exact names come first, then whatever matches by name before whatever
  matches by something else, people and things before bookings, what's coming up before what's past
  (soonest first). At most LIMIT results.
- A person is a member of staff. A volunteer is found only where volunteers may be named (sample mode, or
  SHOW_VOLUNTEER_NAMES with real data), and then only by first name and last initial ("Sam R."), never by
  surname. With names off, no volunteer is ever a result, and none is matched on a booking.
- A role finds what it already sees: a staff member or a volunteer finds themselves, their own bookings (a
  staff member also who is manager on duty) and what anyone may look up: horses, rooms, vehicles, equipment
  and days, each with only their own bookings counted ("On your schedule: ..."). Every other role finds
  everything.
- Participants and riders are never searched: whom an individual lesson is for is left out of its title
  (initials or not), and so are initials in any title or group name; notes and tags are never read, and time
  off is never a result.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache

import pandas as pd

from . import calendars, people, planning
from . import config as C
from .rules import fmt_range, fmt_time

LIMIT = 20       # results shown at most
SOON_DAYS = 7    # a person's or a thing's "next 7 days"
PERSONAL = ("Staff member", "Volunteer")  # roles that find only their own bookings


@dataclass(frozen=True)
class Viewer:
    """Who is searching: the "View as" role, the person viewing as themselves (a staff member or a volunteer)
    and whether volunteers may be named here (ui.Context.volunteer_names_ok)."""
    role: str = "Leadership"
    staff_id: str = ""
    volunteer_names: bool = False


@dataclass(frozen=True)
class Query:
    """What was typed: the words to look for, and the day asked about (None: no day)."""
    words: tuple[str, ...] = ()
    day: date | None = None


@dataclass(frozen=True)
class Result:
    kind: str                         # "person", "booking", "horse", "room", "vehicle", "equipment" or "date"
    key: str                          # staff_id, event_id, resource_id, or the day as YYYY-MM-DD
    title: str                        # its name, as shown ("Pat Example", "IC - Sample Scout Troop", "Pepper")
    what: str                         # what it is, in words ("Instructor · Recreation", "Horse · The Ranch")
    detail: str                       # when it's next, in words ("Teaches 3 lessons in the next 7 days · ...")
    event_ids: tuple[str, ...] = ()   # the bookings it opens (a booking: itself)
    heading: str = ""                 # the Details pop-up's heading for those bookings
    day: date | None = None           # the day asked about, if any
    exact: bool = False               # the whole name was typed
    volunteer: bool = False           # a volunteer (found only where volunteers may be named)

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
# Question words and little words: "when is Pat teaching?" looks for "pat".
_STOP = frozenset("""a about am an and any anything are at be booked can could do does doing find for from get
going how i in is it me my next now of on or our please s schedule see show that the their them there these they
this those to up upcoming was we what whats when where wheres which who whos will with work working works teach
teaches teaching""".split())
_WEEKDAYS = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "thursday": 3,
             "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
_MONTHS = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
           "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
           "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12}
_RELATIVE = {"today": 0, "tonight": 0, "now": 0, "tomorrow": 1, "tmrw": 1, "yesterday": -1}
_SLASH_DATE = re.compile(r"^(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2}|\d{4}))?$")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_DAY_NUMBER = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?$")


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


def _date_at(pieces: list[str], i: int, today: date) -> tuple[date | None, int]:
    """The day named at pieces[i] and how many pieces name it, or (None, 0)."""
    p = pieces[i]
    nxt = pieces[i + 1] if i + 1 < len(pieces) else ""
    if p in _RELATIVE:
        return today + timedelta(days=_RELATIVE[p]), 1
    if p in _WEEKDAYS:  # the coming one (today, if today is that day)
        return today + timedelta(days=(_WEEKDAYS[p] - today.weekday()) % 7), 1
    m = _ISO_DATE.match(p)
    if m:
        found = _full_date(int(m[1]), int(m[2]), int(m[3]))
        return (found, 1) if found else (None, 0)
    m = _SLASH_DATE.match(p)
    if m:
        found = _full_date(int(m[3]), int(m[1]), int(m[2])) if m[3] else _nearest(int(m[1]), int(m[2]), today)
        return (found, 1) if found else (None, 0)
    if p in _MONTHS and _DAY_NUMBER.match(nxt):  # "Dec 19", "december 19th"
        found = _nearest(_MONTHS[p], int(_DAY_NUMBER.match(nxt)[1]), today)
        return (found, 2) if found else (None, 0)
    if _DAY_NUMBER.match(p) and nxt in _MONTHS:  # "19 Dec"
        found = _nearest(_MONTHS[nxt], int(_DAY_NUMBER.match(p)[1]), today)
        return (found, 2) if found else (None, 0)
    return None, 0


def parse(query: str, today: date, dates: bool = True) -> Query:
    """The words to look for and the day asked about (the first day named), from what was typed. dates=False
    reads every word as a word ("sun valley" is a place, not Sunday). Initials are never searched ("Pat E." looks
    for Pat; "M.R." for nothing)."""
    typed = _TYPED_INITIALS.sub(" ", _POSSESSIVE.sub("", _text(query)))
    pieces = [_fold(p.strip(_EDGE)) for p in typed.split()]
    pieces = [p for p in pieces if p]
    day, rest, i = None, [], 0
    while i < len(pieces):
        found, used = _date_at(pieces, i, today) if dates else (None, 0)
        if used:
            day = day or found
            i += used
            continue
        rest.append(pieces[i])
        i += 1
    tokens = [t for p in rest for t in _TOKEN.findall(p)]
    words = [t for t in tokens if t not in _STOP]
    if not words and day is None:
        words = tokens  # nothing but little words ("the hub" is not): look for them as typed
    return Query(tuple(dict.fromkeys(words)), day)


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
    order: int = 0         # 0 on or coming up (or on the day asked about), 1 coming up but cancelled, 2 past
    when: float = 0.0      # sort time: soonest first; past ones most recent first


_KIND_RANK = {"date": 0, "booking": 2}


def _rank(h: _Hit) -> tuple:
    """Exact names first, then names before other matches, people and things before bookings, what's coming
    up (a cancelled one after) before what's past, the better match, then the sooner."""
    return (0 if h.exact else 1 if h.strong else 2, _KIND_RANK.get(h.result.kind, 1), h.order, -h.score, h.when,
            h.result.title.lower())


# ---------------------------------------------------------------------------
# Words about a booking, a person or a thing
# ---------------------------------------------------------------------------
_TYPE_WHAT = {"individual lesson": "Lesson", "session": "Session", "offering": "Salesforce offering",
              "day group": "Day group", "overnight group": "Overnight group", "camp": "Camp",
              "GF shift": "Group facilitator shift", "staff shift": "Shift", "flex": "Flex shift",
              "MOD": "Manager on duty", "on call": "On call", "meeting": "Meeting", "training": "Training",
              "vehicle": "Vehicle trip", "room booking": "Room booking", "lodge stay": "Lodge stay",
              "banner": "Runs several days"}
_RES_KIND = {"horse": "horse", "room": "room", "lodge room": "room", "area": "room", "vehicle": "vehicle"}
_RES_WHAT = {"horse": "Horse", "room": "Room", "lodge room": "Lodge room", "area": "Shared area",
             "vehicle": "Vehicle", "bike fleet": "Bike fleet"}
_RES_WORDS = {"horse": "horse", "room": "room", "lodge room": "lodge room", "area": "shared area", "vehicle": "vehicle",
              "bike fleet": "bike fleet equipment"}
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


def _next_words(ev: dict, today: date, now: pd.Timestamp) -> str:
    if ev["start"] <= now < ev["end"]:
        return "on now (all day)" if ev["all_day"] else f"on now until {fmt_time(ev['end'])}"
    return "next: " + _when(ev["start"], today, ev["all_day"])


def _span(ev: dict, today: date, now: pd.Timestamp) -> str:
    """'Tomorrow, 10:30 AM–11:45 AM', 'Mon Dec 21 – Fri Dec 25, all day', plus 'on now' or '(past)'."""
    start, end = ev["start"], ev["end"]
    if ev["all_day"]:
        last = (end - pd.Timedelta(days=1)).date()
        text = _day_text(start.date(), today)
        text += ("" if last <= start.date() else f" – {_day_text(last, today)}") + ", all day"
    else:
        text = f"{_day_text(start.date(), today)}, {fmt_range(start, end)}"
    if start <= now < end:
        return text + " · on now"
    return text + " (past)" if end <= now else text


def _period(day: date | None, today: date) -> tuple[date, date, str]:
    """The days a person's or a thing's bookings are counted over, and those days in words."""
    if day is not None:
        return day, day, _on_day(day, today)
    return today, today + timedelta(days=SOON_DAYS - 1), f"in the next {SOON_DAYS} days"


def _within(evs: list[dict], first: date, last: date) -> list[dict]:
    lo, hi = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    return [e for e in evs if e["start"] < hi and e["end"] > lo]


def _next(evs: list[dict], now: pd.Timestamp) -> dict | None:
    """The next booking (one on now counts): a timed one before an all-day duty or banner."""
    ahead = [e for e in evs if e["end"] > now]
    timed = [e for e in ahead if not e["all_day"]]
    return (timed or ahead or [None])[0]


def _outside(day: date | None, covered) -> bool:
    return day is not None and covered is not None and not covered[0] <= day <= covered[1]


def _covered_text(covered) -> str:
    a, b = covered
    return f"{a:%b} {a.day} – {b:%b} {b.day}, {b:%Y}"


# ---------------------------------------------------------------------------
# Who may find what
# ---------------------------------------------------------------------------
def _viewer(role_view) -> Viewer:
    """A Viewer, from a Viewer or anything with .role and .staff_id (ui.View: volunteers not named)."""
    if isinstance(role_view, Viewer):
        return role_view
    if role_view is None:
        return Viewer()
    return Viewer(_text(getattr(role_view, "role", "")) or "Leadership", _text(getattr(role_view, "staff_id", "")),
                  bool(getattr(role_view, "volunteer_names", False)))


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
            "tags"]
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


def _now(today: date, now) -> pd.Timestamp:
    return pd.Timestamp(now) if now is not None else pd.Timestamp(datetime.combine(today, time(0, 0)))


class Finder:
    """The schedule as one role may search it: its bookings, people and things, and who and what is on each
    booking. Build one per snapshot and role and keep it: each booking's words are worked out once, so the
    searches after the first are quick."""

    def __init__(self, events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, role_view=None):
        viewer = _viewer(role_view)
        self.viewer = viewer
        self.records = _records(_own(events, viewer))
        self.active = [e for e in self.records if e["status"] != "cancelled"]
        self.staff = staff.to_dict("records") if staff is not None and not staff.empty else []
        self.vols = {str(p["staff_id"]) for p in self.staff if p.get("role") == "volunteer"}
        self.names = {str(p["staff_id"]): _text(p.get("name")) for p in self.staff}
        # The names a booking may be found by: staff in full; a volunteer by first name and initial, and only
        # where volunteers may be named.
        self.findable = {sid: (people.short_name(n) if sid in self.vols else n) for sid, n in self.names.items()
                         if n and (sid not in self.vols or viewer.volunteer_names)}
        self.resources = resources.to_dict("records") if resources is not None and not resources.empty else []
        self.res_names = {_text(r["resource_id"]): _text(r.get("name")) for r in self.resources}
        self.res_type = {_text(r["resource_id"]): _text(r.get("resource_type")) for r in self.resources}
        # As in rules.resource_lookup: a booking names a resource by its id or its name.
        self.lookup = {**{rid: rid for rid in self.res_names}, **{n: rid for rid, n in self.res_names.items() if n}}
        self._by_person: dict[str, list[dict]] | None = None
        self._by_res: dict[str, list[dict]] | None = None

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
        # Participants and riders are never searched: whom a lesson is for is left out, and so are initials
        # anywhere in a title or group name.
        lesson = ev["event_type"] == "individual lesson"
        title = _INITIALS.sub(" ", _lesson_name(_text(ev["title"])) if lesson else _text(ev["title"]))
        group = "" if lesson else _INITIALS.sub(" ", _text(ev["group_name"]))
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
            *(calendars.label(k) for k in cals if k), ev["department"], ev["location"], ev["event_type"],
            _TYPE_WHAT.get(ev["event_type"], ""), *kit, *(self.res_names.get(_text(x), "") for x in kit),
            *(self.findable[s] for s in map(str, ev["staff"]) if s in self.findable)]))
        return _Cand("booking", _text(ev["event_id"]), _text(ev["title"]), name_words + group_words,
                     words_of(others), tuple(p for p in (core, group_words) if p))

    def booking_result(self, ev: dict, today: date, now: pd.Timestamp, day: date | None,
                       exact: bool = False) -> Result:
        kind = _TYPE_WHAT.get(ev["event_type"], _cap(_text(ev["event_type"])) or "Booking")
        dept = _text(ev["department"])
        about = _text(ev["program"]) or (dept if dept != C.UNASSIGNED else "")
        what = f"{kind} · {about}" if about and about.lower() != kind.lower() else kind
        bits = []
        status = _text(ev["status"])
        if status == "cancelled":
            bits.append("Cancelled")
        elif planning.is_draft(ev):
            bits.append("Draft")
        elif status in C.PENDING_STATUSES:
            bits.append(C.STATUSES.get(status, {}).get("label", status.title()))
        bits.append(_span(ev, today, now))
        where = ", ".join(map(_text, ev["rooms"])) or _text(ev["location"])
        if where:
            bits.append(where)
        kit = [self.res_names.get(_text(x)) or _text(x) for x in [*ev["vehicles"], *ev["equipment"]]]
        if kit:
            bits.append(", ".join(kit))
        crew = [people.short_name(self.names[s]) for s in map(str, ev["staff"])
                if self.names.get(s) and s not in self.vols]  # volunteers are never listed here
        if crew:
            bits.append(_and(crew) if len(crew) <= 2 else f"{crew[0]}, {crew[1]} and {len(crew) - 2} more")
        eid, title = _text(ev["event_id"]), _text(ev["title"])
        return Result("booking", eid, title, what, " · ".join(bits), (eid,), title, day, exact)

    def booking_hits(self, q: Query, today: date, now: pd.Timestamp) -> list[_Hit]:
        evs = self.records if q.day is None else _within(self.records, q.day, q.day)
        out = []
        for ev in evs:
            if q.words:
                found = self.booking_cand(ev).match(q.words)
                if found is None:
                    continue
                score, strong, exact = found
            else:  # a day on its own: everything on it
                score, strong, exact = 0, True, False
            start = ev["start"].timestamp()
            soon = q.day is not None or ev["end"] > now
            if q.day is not None:  # the day's own timed bookings by time; all-day ones and longer runs after
                when = start if (not ev["all_day"] and ev["start"].date() == q.day) else start + 1e10
            else:
                when = max(start, now.timestamp()) if soon else -start
            # A cancelled booking still shows (it says so), after the ones that are on.
            order = 2 if not soon else 1 if ev["status"] == "cancelled" else 0
            out.append(_Hit(self.booking_result(ev, today, now, q.day, exact), score, strong, exact, order, when))
        return out

    # -- people and things -----------------------------------------------------------------------------
    def _summary(self, title: str, evs: list[dict], q: Query, today: date, now: pd.Timestamp, covered,
                 verb: bool = False, volunteer: bool = False, yours: bool = False) -> tuple[str, tuple[str, ...], str]:
        """(detail, the bookings it opens, the pop-up's heading) for a person or a thing. yours: a thing, as a
        staff member or a volunteer sees it (only their own bookings count, and the words say so)."""
        first, last, label = _period(q.day, today)
        if _outside(q.day, covered):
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
            if q.day is not None:
                times = [fmt_time(e["start"]) for e in inside if not e["all_day"]]
                if times:
                    text += f" · at {_and(times)}" if len(times) <= 3 else f" · first at {times[0]}"
            elif nxt is not None:
                text += f" · {_next_words(nxt, today, now)}"
            heading = f"{title} · {_day_text(q.day, today)}" if q.day else f"{title} · next {SOON_DAYS} days"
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
            if self.viewer.role in PERSONAL and sid != self.viewer.staff_id:
                continue  # a staff member or volunteer finds only themselves
            if vol and not self.viewer.volunteer_names:
                continue  # never a volunteer where volunteers may not be named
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
            phrases = tuple(dict.fromkeys(p for p in (words_of(name), words_of(rid)) if p))
            kind = _RES_KIND.get(rtype, "equipment")
            found = _Cand(kind, rid, name, tuple(w for p in phrases for w in p),
                          words_of(f"{_RES_WORDS.get(rtype, rtype)} {loc}"), phrases).match(q.words)
            if found is None:
                continue
            evs = self.on_resource(rid)
            detail, ids, heading = self._summary(name or rid, evs, q, today, now, covered,
                                                 yours=self.viewer.role in PERSONAL)
            what = _RES_WHAT.get(rtype, _cap(rtype) or "Equipment") + (f" · {loc}" if loc else "")
            result = Result(kind, rid, name or rid, what, detail, ids, heading, q.day, found[2])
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
        if _outside(day, covered):
            detail = f"Outside the data, which covers {_covered_text(covered)}"
        elif on:
            detail = f"{_cap(tally([e['event_type'] for e in on]))} {where}"
        else:
            detail = f"Nothing {where}"
        result = Result("date", day.isoformat(), title, what, detail, tuple(e["event_id"] for e in on),
                        title, day, True)
        return _Hit(result, exact=True)

    # -- the two things the page asks for ----------------------------------------------------------------
    def search(self, query: str, today: date, *, now: datetime | None = None,
               covered: tuple[date, date] | None = None, limit: int = LIMIT) -> list[Result]:
        """Everything this role may find for `query`, best first, at most `limit`.

        now: the time "next" and "past" count from (default: the start of today). covered: the first and last day
        the data covers, so a day outside them says so instead of "nothing on"."""
        q = parse(query, today)
        if not q.words and q.day is None:
            return []
        now_ts = _now(today, now)
        hits = self._hits(q, today, now_ts, covered)
        if not hits and q.day is not None and q.words:
            # A word that reads as a day may be part of a name ("Sun Valley"): look for every word as typed.
            hits = self._hits(parse(query, today, dates=False), today, now_ts, covered)
        return [h.result for h in hits[:max(0, limit)]]

    def _hits(self, q: Query, today: date, now: pd.Timestamp, covered) -> list[_Hit]:
        if q.words:
            hits = self.people_hits(q, today, now, covered) + self.resource_hits(q, today, now, covered)
        else:
            hits = [self.day_hit(q.day, today, covered)]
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

    role_view: a Viewer (or ui.View: then volunteers are never named)."""
    return Finder(events, staff, resources, role_view).search(query, today, now=now, covered=covered, limit=limit)


def examples(events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, today: date, role_view=None,
             *, now: datetime | None = None) -> list[str]:
    """Three example searches for an empty box (Finder.examples, once)."""
    return Finder(events, staff, resources, role_view).examples(today, now=now)
