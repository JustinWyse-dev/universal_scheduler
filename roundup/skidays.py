"""The days that need a ski instructor, and the ski sheet's lessons they come from: the facts every ski screen
shares (the Audit, the TV board, the Ski lessons page and the Day tab's Short strip), so each counts the same
lessons.

- `posted_window(today)`: the days the ski sheet is posted for, today and the next C.SKI_POSTED_DAYS - 1.
- `lessons(events, ski_rows)`: the sheet's lessons on the grid (rows of kind "lesson", sessions included; never a
  row below the grid), each joined to its merged event (planning.merge: Roundup's published assignments and, for
  the roles that see them, drafts; someone who said they can't make it is off it), one row each:
  skischema.LESSON_COLUMNS, then `need` (needs_instructor's answer).
- `needs_instructor(ev)`: "none" when readiness says No instructor (time off included, through away.py's mark),
  "draft" when every instructor on it comes from a draft (planning.drafts_on), else "". A draft swap counts only
  when the instructor it replaces is on time off then: otherwise published plans still have them on it.
- `day_lines(lessons, first, last)` and `line_words(line)`: one line per day with a lesson that needs an
  instructor, soonest first ("Thu Dec 31 · 3 lessons need an instructor · AM 2, PM 1 · Deer Valley 1").
- `type_words(section, booked)` and `lesson_words(row, booked)`: a lesson's type in plain words ("Private lesson",
  "Group lesson · 3 participants", "Equipment lesson"), for Ski lessons and the ski Day board; never a discipline.
- `salesforce_start(ev, snap)` and `salesforce_line(ev, snap)`: when Salesforce has a sheet lesson at another time,
  that time ("Salesforce says 12:30 PM."), for Details only. Every page shows the sheet's time (owner, Dec 23,
  2026; sources/ski.lesson_window), and the Audit keeps showing both as a check.

Nothing else makes a day need an instructor: a lesson short only of volunteers isn't listed. A volunteer is never
an instructor here, and never named.

Pure: no Streamlit, no store. Tests: tests/test_skidays.py.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import NamedTuple

import pandas as pd

from . import away as away_mod
from . import config as C
from . import needs as needs_mod
from . import planning, readiness, skiaudit, skisync
from .rules import fmt_time
from .skischema import LESSON_COLUMNS
from .sources.common import staff_id_for
from .theme import NO_INSTRUCTOR
from .words import resort as resort_words

# The event types the sheet's lesson rows make.
LESSON_TYPES = ("individual lesson", "session")
NEED = "need"  # the column lessons() adds after LESSON_COLUMNS: "none", "draft" or ""
COLUMNS = [*LESSON_COLUMNS, NEED]
HALVES = ("AM", "PM")
NONE, DRAFT = "none", "draft"
_RESORT_AT_RE = re.compile(r"\bAt (" + "|".join(re.escape(v) for v in C.SKI_RESORTS.values()) + r")\b")
_RESORT_CODES = {v: k for k, v in C.SKI_RESORTS.items()}
_TYPE_WORDS = (("snowboard", "Snowboard"), ("session", "Session"), ("equipment", "Equipment"), ("ski", "Ski"))


def _day(value) -> date:
    """A date from a date, a datetime, a Timestamp or ISO text."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return pd.Timestamp(value).date()


def posted_window(today) -> tuple[date, date]:
    """(first, last): the days the ski sheet is posted for. Day C.SKI_POSTED_DAYS + 1 is never in it."""
    first = _day(today)
    return first, first + timedelta(days=C.SKI_POSTED_DAYS - 1)


# ---------------------------------------------------------------------------
# Does a lesson need an instructor?
# ---------------------------------------------------------------------------
def _ids(value) -> list[str]:
    return [str(s) for s in value] if isinstance(value, (list, tuple)) else []


def _whole(value) -> int | None:
    """A whole number from the away mark, or None when there isn't one."""
    if value is None or isinstance(value, (list, tuple, dict, str)):
        return None
    try:
        return None if pd.isna(value) else int(value)
    except (TypeError, ValueError):
        return None


def _draft_staff(ev) -> tuple[set[str], set[str]]:
    """(who a draft put on it, who a draft swap took off it): planning.drafts_on's staff drafts, a swap reading
    "new instead of old"."""
    added: set[str] = set()
    swapped: set[str] = set()
    if isinstance(ev.get("tags"), (list, tuple)):
        for kind, value in planning.drafts_on(ev):
            if kind == "staff":
                new, _sep, old = str(value).partition(" instead of ")
                added.add(new)
                if old:
                    swapped.add(old)
    return added, swapped


def drafted(ev) -> set[str]:
    """Who a draft put on it (staff ids; a draft swap's new person): planning.drafts_on's staff drafts."""
    return _draft_staff(ev)[0]


def _days_of(ev) -> list[date]:
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    last = (end - pd.Timedelta(microseconds=1)).date() if end > start else start.date()
    return [start.date() + timedelta(days=i) for i in range(min((last - start.date()).days, 31) + 1)]


def needs_instructor(ev, away=None, volunteer_ids=None, *, off=None) -> str:
    """'none' when readiness.status_of says No instructor (W3's time-off mark, away.py, included; `away` as there),
    'draft' when it has instructors and every one of them comes from a draft (planning.drafts_on: the TV and a
    staff member's pages load published plans only, so there the same lesson is 'none'), '' when an instructor
    covers it, it's cancelled or it isn't a staffed program. A lesson short only of volunteers is ''.

    A draft swap leaves the instructor it replaces on the lesson in published plans: the lesson is 'draft' only when
    that instructor is on time off then (`away`, or `off(staff_id, start, end)`: away.Off, such as the frame's own
    time off, as lessons() passes it); otherwise published plans cover it too, and it is ''.

    `ev` is a row of the merged events (planning.merge). Who on it is a volunteer: `volunteer_ids` when given;
    otherwise its away mark, which counts everyone on it but volunteers (an unmarked event counts everyone)."""
    if ev.get("status") == "cancelled" or not readiness.applies(ev):
        return ""
    added, swapped = _draft_staff(ev)
    left = _whole(ev.get("away_left"))
    if volunteer_ids is None and away is None and left is not None:
        # The mark: needs.needs_of folds its time off in exactly as status_of does with the volunteers known.
        kinds = {kind for kind, _n, _detail in needs_mod.needs_of(ev)}
        if "instructor" in kinds or ("staff" in kinds and left <= 0):
            return NONE
        gone = set(away_mod.who(ev))
        mine = [s for s in dict.fromkeys(_ids(ev.get("staff"))) if s in added and s not in gone]
        only_drafts = 0 < left <= len(mine)
    else:
        vols = frozenset(str(v) for v in (volunteer_ids or ()))
        if readiness.status_of(ev, vols, away, drafts=False).key == NO_INSTRUCTOR:
            return NONE
        marked = set(away_mod.who(ev))
        days = _days_of(ev) if away is not None else []
        teaching = [s for s in readiness.instructors(ev, vols)
                    if s not in marked and not any(away(s, d) for d in days)]
        only_drafts = bool(teaching) and all(s in added for s in teaching)
    if not only_drafts:
        return ""
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    days = _days_of(ev)
    replaced_away = [s for s in swapped if (off is not None and off(s, start, end))
                     or (away is not None and any(away(s, d) for d in days))]
    return DRAFT if len(replaced_away) == len(swapped) else ""


# ---------------------------------------------------------------------------
# The sheet's lessons
# ---------------------------------------------------------------------------
def _text(row: dict, key: str) -> str:
    value = row.get(key, "")
    return "" if value is None or (not isinstance(value, str) and pd.isna(value)) else str(value).strip()


def lesson_rows(ski_rows: pd.DataFrame | None) -> pd.DataFrame:
    """The sheet's rows that are lessons on the grid with an event: kind "lesson" (sessions included), never below
    the grid, one row per event."""
    if ski_rows is None or ski_rows.empty or "kind" not in ski_rows.columns or "event_id" not in ski_rows.columns:
        return pd.DataFrame(columns=list(ski_rows.columns) if ski_rows is not None else [])
    below = ski_rows["below_grid"].astype(str).str.strip() if "below_grid" in ski_rows.columns else ""
    eid = ski_rows["event_id"].fillna("").astype(str).str.strip()
    keep = (ski_rows["kind"].astype(str) == "lesson") & (below != "1") & (eid != "")
    return ski_rows[keep].assign(event_id=eid[keep]).drop_duplicates("event_id")


def lesson_type_of(row: dict, title: str) -> str:
    """The sheet's section-level type (C.SKI_LESSON_TYPES); a sheet from before Wave 4 has it only in the title
    ("Snowboard lesson · N.H.")."""
    kind = _text(row, "lesson_type")
    if kind:
        return kind
    head = title.split(" · ")[0].lower()
    return next((word for key, word in _TYPE_WORDS if key in head), "")


# A section of the ski sheet (C.SKI_SECTIONS) in plain words, as the ski team says it (owner, Dec 27, 2026: the
# defaults of Wave 22's question 1). A session is a group lesson; the rest are a private lesson or an equipment one.
SECTION_WORDS = {"single": "Private lesson", "priority booking": "Private lesson", "equipment": "Equipment lesson",
                 "session": "Group lesson"}
# A sheet lesson with no section says its type (C.SKI_LESSON_TYPES) instead, as the TV board does.
TYPE_WORDS = {"ski": "Ski lesson", "snowboard": "Snowboard lesson", "equipment": "Equipment lesson",
              "session": "Group lesson"}


def _count(value) -> int | None:
    """A whole count of 1 or more from a booked column ('3', 3, 3.0), else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return int(n) if n == n and n >= 1 and n == int(n) else None


def type_words(section, booked=None) -> str:
    """A ski sheet section in plain words: "Single" and "Priority Booking" read "Private lesson", "Equipment"
    "Equipment lesson", "Session" "Group lesson · 3 participants" (with the count when the lesson has one, `booked`,
    else "Group lesson"). Any other section stays as it is; "" for none. Never a discipline or a support need."""
    text = str(section or "").strip()
    if not text or text.casefold() == "nan":
        return ""
    words = SECTION_WORDS.get(text.casefold())
    if words is None:
        return text
    n = _count(booked) if text.casefold() == "session" else None
    return f"{words} · {n} participant{'' if n == 1 else 's'}" if n else words


def lesson_words(row: dict, booked=None) -> str:
    """One sheet lesson's type in plain words (a skidays.lessons row, or the sheet's): its section (type_words),
    else its type ("Ski lesson", "Snowboard lesson"), else "Lesson". What Ski lessons and the ski Day board say."""
    found = type_words(_text(row, "section"), booked)
    if found:
        return found
    kind = _text(row, "lesson_type")
    return TYPE_WORDS.get(kind.casefold(), kind) if kind and kind.casefold() != "nan" else "Lesson"


def lesson_label(row: dict, title="", booked=None) -> str:
    """A sheet lesson's type in words, then the participant's initials: "Private lesson · R.B.", "Group lesson · 3
    participants" (lesson_words; the type and the initials from the sheet, or from the title on a sheet from before
    Wave 4). What the ski Day board says of each lesson, as Ski lessons does."""
    title = str(title or "")
    kind = lesson_words({**row, "lesson_type": lesson_type_of(row, title)}, booked)
    return " · ".join(b for b in (kind, _initials(row, title)) if b)


def resort_of(row: dict, notes: str) -> str:
    """The sheet's resort code ('' is the home mountain); a sheet from before Wave 4 says "At Deer Valley" in the
    lesson's notes instead."""
    found = _RESORT_AT_RE.search(str(notes or ""))
    return _text(row, "resort") or (_RESORT_CODES[found.group(1)] if found else "")


def _initials(row: dict, title: str) -> str:
    """The sheet's initials; a sheet from before Wave 4 has them only in the title ("Ski lesson · N.H.")."""
    return _text(row, "initials") or (title.split(" · ", 1)[1] if " · " in title else "")


def start_of(day: date, row: dict, event_start) -> pd.Timestamp:
    """The lesson's start: the sheet's start time ("HH:MM") on its day, else its event's start."""
    text = _text(row, "start")
    found = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if found and int(found.group(1)) < 24 and int(found.group(2)) < 60:
        return pd.Timestamp(datetime(day.year, day.month, day.day, int(found.group(1)), int(found.group(2))))
    return pd.Timestamp(event_start)


def _time_off_test(events: pd.DataFrame):
    """away.Off from the frame's own time-off entries (a cancelled one never counts): is this person off at any
    moment from start to end?"""
    off = events[(events["event_type"] == away_mod.TIME_OFF) & (events["status"] != "cancelled")]
    spans: dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]] = {}
    for start, end, people in zip(off["start"], off["end"], off["staff"]):
        for sid in _ids(people):
            spans.setdefault(sid, []).append((pd.Timestamp(start), pd.Timestamp(end)))
    return lambda sid, start, end: any(a < end and start < b for a, b in spans.get(str(sid), ()))


def lessons(events: pd.DataFrame, ski_rows: pd.DataFrame | None, *, staff: pd.DataFrame | None = None,
            off=None) -> pd.DataFrame:
    """The sheet's lessons on the grid joined to their merged events, one row each, soonest first (COLUMNS).

    `events` are the merged events (planning.merge), so a lesson a published Roundup assignment staffs has its
    instructor and one whose instructor said they can't make it has none. A cancelled lesson isn't one.
    `staff` (optional): the staff list, for names and to know volunteers; without it the sheet row's volunteers
    are the volunteers and the sheet's own name is the instructor's (anyone else on it is "Someone").
    `off` (optional, away.Off): Roundup's approved time off (planning.off_during for the plans), for the instructor
    a draft swap replaces; the frame's own time-off entries always count.

    day: a date; start and end: Timestamps (start from the sheet's start time when it has one); staff: the
    instructors' ids (never a volunteer); instructor: their names, ", " between; need: needs_instructor's answer."""
    rows = lesson_rows(ski_rows)
    if rows.empty or events is None or events.empty:
        return pd.DataFrame(columns=COLUMNS)
    wanted = set(rows["event_id"])
    evs = events[events["event_id"].astype(str).isin(wanted)]
    by_id = {str(e["event_id"]): e for e in evs.to_dict("records")}
    names, vols = {}, set()
    if staff is not None and not staff.empty:
        names = dict(zip(staff["staff_id"].astype(str), staff["name"].astype(str)))
        vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"].astype(str))
    frame_off = _time_off_test(events)

    def away_then(sid, start, end) -> bool:
        return frame_off(sid, start, end) or (off is not None and bool(off(sid, start, end)))

    out = []
    for r in rows.to_dict("records"):
        ev = by_id.get(r["event_id"])
        if ev is None or ev.get("status") == "cancelled" or ev.get("event_type") not in LESSON_TYPES:
            continue
        sheet_vols = {staff_id_for(n) for n in _text(r, "volunteers").split("; ") if n.strip()}
        volunteers = vols | sheet_vols
        teach = [s for s in dict.fromkeys(_ids(ev.get("staff"))) if s not in volunteers]
        sheet_name = _text(r, "instructor")
        who = [names.get(s) or (sheet_name if sheet_name and staff_id_for(sheet_name) == s else "Someone")
               for s in teach]
        day = _day(ev["start"])
        title, notes = str(ev.get("title") or _text(r, "title")), str(ev.get("notes") or "")
        half = _text(r, "half") or ("AM" if pd.Timestamp(ev["start"]).hour < 12 else "PM")
        # Marked (as merged events always are): the very call every other page makes, so all count the same.
        need = needs_instructor(ev, off=away_then) if _whole(ev.get("away_left")) is not None else \
            needs_instructor(ev, volunteer_ids=volunteers, off=away_then)
        out.append({
            "event_id": r["event_id"], "day": day, "half": half, "start": start_of(day, r, ev["start"]),
            "end": pd.Timestamp(ev["end"]), "section": _text(r, "section"), "lesson_type": lesson_type_of(r, title),
            "resort": resort_of(r, notes), "initials": _initials(r, title), "pkey": _text(r, "pkey"),
            "discipline": _text(r, "discipline"), "hoc": _text(r, "hoc"), "fill": _text(r, "fill"),
            "tab": _text(r, "tab"), "instructor": ", ".join(who), "staff": teach, NEED: need})
    frame = pd.DataFrame(out, columns=COLUMNS)
    return frame.sort_values(["start", "event_id"], kind="stable").reset_index(drop=True)


# ---------------------------------------------------------------------------
# The days that need an instructor
# ---------------------------------------------------------------------------
class DayLine(NamedTuple):
    day: date
    count: int                      # lessons that need an instructor (a draft's included)
    by_half: dict[str, int]         # {"AM": 2, "PM": 1}: halves with any, in that order
    by_resort: dict[str, int]       # offsite resort codes only ({"DV": 1}); the home mountain isn't listed
    event_ids: tuple[str, ...]      # soonest first
    drafts: int                     # of `count`, those only a draft covers


def _needs(lessons: pd.DataFrame) -> pd.Series:
    """Each lesson's need: its `need` column, or, for a frame without one, "none" when nobody teaches it."""
    if NEED in lessons.columns:
        return lessons[NEED].fillna("").astype(str)
    return lessons["staff"].map(lambda s: "" if (list(s) if isinstance(s, (list, tuple)) else str(s or "").strip())
                                else NONE)


def _resort_order(code: str) -> tuple:
    codes = list(C.SKI_RESORTS)
    return (codes.index(code), "") if code in codes else (len(codes), code)


def day_lines(lessons: pd.DataFrame, first, last, now=None) -> list[DayLine]:
    """One line per day from `first` to `last` (both included) with at least one lesson that needs an instructor
    ("none" or "draft"), soonest first. A day short only of volunteers has no line. `now` (Utah's clock): a lesson
    that has ended by then needs nobody any more and isn't counted (the Short strip, Find someone and AUD-10 today
    count what Fix first counts)."""
    if lessons is None or lessons.empty:
        return []
    first, last = _day(first), _day(last)
    # Columns first, then the rows: a Series assigned to a frame with no rows would bring its own rows back.
    rows = lessons.assign(_need=_needs(lessons), _day=lessons["day"].map(_day))
    rows = rows[rows["_need"].isin((NONE, DRAFT)) & (rows["_day"] >= first) & (rows["_day"] <= last)]
    if now is not None and not rows.empty:
        rows = rows[pd.to_datetime(rows["end"]) > pd.Timestamp(now)]
    out = []
    for day, group in rows.sort_values(["_day", "start"], kind="stable").groupby("_day", sort=True):
        halves = group["half"].astype(str)
        resorts = group["resort"].fillna("").astype(str)
        by_resort = {code: int((resorts == code).sum()) for code in sorted(set(resorts) - {""}, key=_resort_order)}
        out.append(DayLine(day, len(group), {h: int((halves == h).sum()) for h in HALVES if (halves == h).any()},
                           by_resort, tuple(group["event_id"].astype(str)), int((group["_need"] == DRAFT).sum())))
    return out


def line_words(line: DayLine) -> str:
    """'Thu Dec 31 · 3 lessons need an instructor · AM 2, PM 1 · Deer Valley 1' ('(1 with a draft)' after the count
    when a draft covers some), never "red day" and never a resort's code alone (words.resort)."""
    n = line.count
    words = [f"{line.day:%a %b} {line.day.day}",
             f"{n} lesson{'' if n == 1 else 's'} need{'s' if n == 1 else ''} an instructor"
             + (f" ({line.drafts} with a draft)" if line.drafts else "")]
    if line.by_half:
        words.append(", ".join(f"{h} {k}" for h, k in line.by_half.items()))
    if line.by_resort:
        words.append(", ".join(f"{resort_words(code)} {k}" for code, k in line.by_resort.items()))
    return " · ".join(words)


# ---------------------------------------------------------------------------
# Salesforce's time for a sheet lesson (Details only)
# ---------------------------------------------------------------------------
SHEET_SOURCE = "ski_schedule"
# How skiaudit paired a lesson whose booking belongs on it: the same half day, another half day, another day.
_PAIRED = ("exact", "half", "day")


def _is_sheet_lesson(ev) -> bool:
    return ev is not None and str(ev.get("source") or "") == SHEET_SOURCE and ev.get("event_type") in LESSON_TYPES


def _booked_start(ev, snap) -> pd.Timestamp | None:
    """The start of the Salesforce booking skiaudit pairs with this sheet lesson (by day, half day and participant
    key; never a booking that doesn't belong or one it can't tell apart), or None. Only with Salesforce's ski
    bookings loaded, which is only where lesson-by-lesson matching is on."""
    rows, books = getattr(snap, "ski_rows", None), getattr(snap, "ski_bookings", None)
    fields = frozenset(getattr(snap, "ski_bookings_fields", frozenset()) or ())
    if rows is None or rows.empty or books is None or books.empty or "start" not in fields:
        return None
    day = _day(ev["start"])
    mine = rows[rows["date"].astype(str).str[:10] == day.isoformat()]
    if mine.empty:
        return None
    found = skiaudit.audit(mine, books, fields, day, day, now=pd.Timestamp(day)).lessons
    found = found[(found["event_id"].astype(str) == str(ev["event_id"])) & (found["on"] == "both")
                  & found["how"].isin(_PAIRED)]
    if found.empty:
        return None
    key = str(found.iloc[0]["booking_key"])
    booking = books[books["booking_key"].astype(str) == key]
    if booking.empty:
        return None
    b = booking.iloc[0]
    at = re.fullmatch(r"(\d{1,2}):(\d{2})", str(b.get("start") or "").strip())
    try:
        on = date.fromisoformat(str(b.get("date") or "")[:10])
    except ValueError:
        return None
    if not at or int(at.group(1)) > 23 or int(at.group(2)) > 59:
        return None
    return pd.Timestamp(datetime(on.year, on.month, on.day, int(at.group(1)), int(at.group(2))))


def _offering_start(ev, snap, half: str) -> pd.Timestamp | None:
    """The start of the half day's one Salesforce ski lesson offering (skisync: by day and half day), or None when
    there is none or more than one."""
    events = getattr(snap, "events", None)
    if events is None or events.empty:
        return None
    day = _day(ev["start"])
    offers = events[(events["source"] == "portal") & (events["department"] == skisync.SKI_DEPARTMENT)]
    starts = [pd.Timestamp(o["start"]) for o in offers.to_dict("records")
              if skisync.is_lesson_offering(o) and skisync.key_for(o) == (day, half)]
    return starts[0] if len(starts) == 1 else None


def salesforce_start(ev, snap) -> pd.Timestamp | None:
    """Salesforce's start for a ski sheet lesson when it isn't the sheet's, else None.

    With Salesforce's ski bookings loaded (lesson-by-lesson matching on), the booking skiaudit pairs with it; without
    them, the half day's Salesforce ski lesson offering when there is exactly one. None for anything that isn't a
    sheet lesson, for a lesson with no such booking or offering, and when Salesforce's time is the sheet's."""
    if not _is_sheet_lesson(ev):
        return None
    start = pd.Timestamp(ev["start"])
    books = getattr(snap, "ski_bookings", None)
    if books is not None and not books.empty:
        found = _booked_start(ev, snap)
    else:
        row = None
        rows = getattr(snap, "ski_rows", None)
        if rows is not None and not rows.empty and "event_id" in rows.columns:
            hit = rows[rows["event_id"].astype(str) == str(ev["event_id"])]
            row = hit.iloc[0].to_dict() if not hit.empty else None
        half = (_text(row, "half") if row is not None else "") or skisync.half_of(start)
        found = _offering_start(ev, snap, half)
    return None if found is None or found == start else found


def salesforce_line(ev, snap) -> str:
    """'Salesforce says 12:30 PM.' (with its day, 'Salesforce says Tue Dec 8, 9:30 AM.', when that's another day)
    for a ski sheet lesson Salesforce has at another time: Details' one quiet line under When. '' otherwise."""
    found = salesforce_start(ev, snap)
    if found is None:
        return ""
    day = "" if found.date() == _day(ev["start"]) else f"{found:%a %b} {found.day}, "
    return f"Salesforce says {day}{fmt_time(found)}."
