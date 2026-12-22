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

`parse_workbook()` writes the cleaned snapshot rows; `load()` turns the
snapshot CSV into events.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from .. import config as C
from .common import clean_subject, staff_id_for
from .outlook import _GROUPISH_RE

SNAPSHOT_COLUMNS = ["date", "half", "kind", "title", "instructor", "volunteers", "location", "status", "notes",
                    "booked"]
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
_VOL_SPLIT_RE = re.compile(r"\s*(?:\+|&|/|,|\band\b)\s*", re.I)
# Request markers (the sheet's key): (r) = asked for this instructor; (m), (f), (c) = an instructor preference.
_REQUESTED_RE = re.compile(r"\(\s*r\s*\)|®", re.I)
_PREFERENCE_RE = re.compile(r"\(\s*[mfc]\s*\)|©", re.I)
REQUESTED_NOTE = "Requested this instructor"
REQUESTED_OPEN_NOTE = "An instructor was requested: check the ski sheet"
PREFERENCE_NOTE = "Instructor preference on file: check the ski sheet before reassigning"
FLEX_NOTE = "Listed under FLEX on the ski sheet."
ON_CALL_NOTE = "Listed under FLEX with nothing assigned: free to cover."
# Side columns: rosters sit in F..M under a program's name.
_SIDE_COLUMNS = range(6, 14)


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
    return "".join(w[0].upper() + "." for w in name.split() if w[:1].isalpha())


def describe_lesson(text: str, mask: bool = True, assigned: bool = True) -> tuple[str, str, str, str]:
    """'Jo Smith BI SKI DV (r)' -> (title, location, status, notes). Support details never survive."""
    requested, preference = bool(_REQUESTED_RE.search(text)), bool(_PREFERENCE_RE.search(text))
    status = "cancelled" if re.search(r"\bcxl\b", text, re.I) else "confirmed"
    kind = "Snowboard lesson" if re.search(r"\bsb\b|snowboard", text, re.I) else "Ski lesson"
    if re.search(r"\bsess(ion)?\b", text, re.I):
        kind = "Session lesson"
    notes = []
    location = C.SKI_DEFAULT_LOCATION
    resort = _RESORT_RE.search(text)
    if resort:
        location = "Offsite"
        notes.append(f"At {C.SKI_RESORTS[resort.group(1)]}")
        text = _RESORT_RE.sub(" ", text)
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
    return (f"{kind} · {who}" if who else kind), location, status, "; ".join(notes)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


_TRAINING_RE = re.compile(r"training|new hire|\brit\b|clinic|orientation", re.I)


def _looks_personal(text: str) -> bool:
    """'Jo Smith BI SKI' -> True: a person's name once notes are removed, with no program words."""
    if _PROGRAM_RE.search(text) or _GROUPISH_RE.search(text):
        return False
    words = re.sub(r"[^A-Za-z' -]", " ", _NOTE_TOKENS_RE.sub(" ", text)).split()
    return 1 <= len(words) <= 4 and all(w[:1].isupper() for w in words)


def _program_title(text: str, banners: list[str], mask: bool = True) -> str:
    """Use the day banner's wording when a cell is a shortened copy of it.

    A group cell that names a participant after a dash ("SOAR - Jo Smith VI")
    keeps the group and the participant's initials only.
    """
    n = _norm(text)
    for b in banners:
        nb = _norm(b)
        if nb and (n.startswith(nb) or nb.startswith(n)):
            return clean_subject(b)
    text = re.sub(r"\(\s*\d+\s*\)", "", text)
    parts = re.split(r"\s*[-–]\s+|\s+[-–]\s*", text, maxsplit=1)
    if len(parts) == 2 and not _TRAINING_RE.search(text) and _looks_personal(parts[1]):
        lesson_title = describe_lesson(parts[1], mask)[0]
        who = lesson_title.split(" · ", 1)[1] if " · " in lesson_title else ""
        return clean_subject(parts[0]).strip() + (f" · {who}" if who else "")
    return clean_subject(text).strip()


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


def parse_sheet(ws, mask: bool = True) -> list[dict]:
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
    banners = [_text(ws.cell(r, 2).value) for r in range(3, header) if _text(ws.cell(r, 2).value)]
    full_day = _full_day_cells(ws)

    grid = []  # (instructor, flex, {"AM": (text, vol), "PM": (text, vol)}, whole_day)
    flex = False
    for r in range(header + 1, ws.max_row + 1):
        a = _text(ws.cell(r, 1).value)
        if a.lower().startswith("key"):
            break
        cells = {"AM": (_text(ws.cell(r, 2).value), _text(ws.cell(r, 3).value)),
                 "PM": (_text(ws.cell(r, 4).value), _text(ws.cell(r, 5).value))}
        if a.upper() == "FLEX" and not any(t for t, _ in cells.values()):
            flex = True
            continue
        if not a and not any(t for t, _ in cells.values()):
            continue
        grid.append((clean_person(a), flex, cells, r in full_day))

    # Text used by two or more instructors in the same half is a shared program.
    repeated: set[str] = set()
    for half in ("AM", "PM"):
        seen: dict[str, int] = {}
        for _, _, cells, _ in grid:
            n = _norm(cells[half][0])
            if n:
                seen[n] = seen.get(n, 0) + 1
        repeated |= {n for n, k in seen.items() if k > 1}

    rows: list[dict] = []

    def add(half, kind, title, instructor="", volunteers=(), location=C.SKI_DEFAULT_LOCATION,
            status="confirmed", notes=""):
        rows.append({"date": day.isoformat(), "half": half, "kind": kind, "title": title,
                     "instructor": instructor, "volunteers": "; ".join(volunteers), "location": location,
                     "status": status, "notes": notes, "booked": ""})

    used_programs = set()
    flexed = set()
    for instructor, is_flex, cells, whole_day in grid:
        if is_flex and instructor and instructor not in flexed:
            flexed.add(instructor)
            idle = not any(t for t, _ in cells.values())
            add("DAY", "flex", "Flex (on call)" if idle else "Flex", instructor,
                notes=ON_CALL_NOTE if idle else FLEX_NOTE)
        halves = ["AM", "PM"]
        texts = {h: cells[h][0] for h in halves}
        if whole_day and texts["AM"] and not texts["PM"]:
            texts["PM"] = texts["AM"]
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
            if _is_program(text, banners, repeated):
                title = _program_title(text, banners, mask)
                used_programs.add(_norm(title))
                add(half, "program", title, instructor, vols)
            else:
                title, location, status, notes = describe_lesson(text, mask, assigned=bool(instructor))
                if not instructor:
                    notes = "; ".join(x for x in ("NOT STAFFED: needs an instructor", notes) if x)
                add(half, "lesson", title, instructor, vols, location, status, notes)
        for half, role in working:
            add(half, "shift", "Supervisor" if role else "Instructor", instructor)
    for b in banners:
        title = clean_subject(b)
        if title and _norm(title) not in used_programs and not any(
                _norm(title).startswith(u) or u.startswith(_norm(title)) for u in used_programs if u):
            add("DAY", "banner", title)
    counts = roster_counts(ws, {r["title"] for r in rows if r["kind"] in ("program", "banner")})
    for r in rows:
        if r["kind"] in ("program", "banner") and r["title"] in counts:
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


def parse_workbook(path, mask: bool = True) -> pd.DataFrame:
    """All day sheets -> cleaned snapshot rows (no participant details)."""
    from openpyxl import load_workbook  # optional dependency, only needed to import

    wb = load_workbook(path, data_only=True)
    rows = []
    for ws in wb.worksheets:
        rows.extend(parse_sheet(ws, mask))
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
    ev = {"source": "ski_schedule", "web_link": "", "department": "Ski & Snowboard",
          "program": C.PROGRAMS["SKI"]["name"], "program_code": "SKI", "all_day": False,
          "buffer_before_min": 0, "buffer_after_min": 0, "location": C.SKI_DEFAULT_LOCATION,
          "rooms": [], "vehicles": [], "equipment": [], "group_name": "", "status": "confirmed",
          "manager_approved": False, "parse_confidence": "high", "notes": "",
          "calendar": "Ski & Snowboard schedule", "tags": []}
    ev.update(kw)
    return ev


def events_from_rows(df: pd.DataFrame) -> pd.DataFrame:
    events = []
    df = df.fillna("")
    for day_text, day_rows in df.groupby("date", sort=True):
        day = pd.Timestamp(day_text).date()
        recs = day_rows.to_dict("records")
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
            events.append(_base(
                event_id=_eid(day, "shift", name), source_id=f"{day_text} · {name}",
                title="Ski & Snowboard shift" + (f" · supervisor {'/'.join(sup)}" if sup else ""),
                event_type="staff shift", start=start, end=end, staff=[staff_id_for(name)],
                staff_names=[name], staff_roles=["instructor"], program="", program_code=""))
        # Time off: whole day when both halves are off.
        off: dict[str, set[str]] = {}
        for r in recs:
            if r["kind"] == "off":
                off.setdefault(r["instructor"], set()).add(r["half"])
        for name, halves in off.items():
            whole = halves >= {"AM", "PM"}
            start, end = (pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(days=1)) if whole \
                else _window(day, next(iter(halves)), shift=True)
            events.append(_base(
                event_id=_eid(day, "off", name), source_id=f"{day_text} · {name}", title=f"{name} OFF",
                event_type="time off", start=start, end=end, all_day=whole, staff=[staff_id_for(name)],
                staff_names=[name], staff_roles=["instructor"], program="", program_code=""))
        # Flex instructors: a marker for the day ("on call" when nothing is assigned). All day, so it never
        # counts as hours worked or a double booking.
        for r in recs:
            if r["kind"] == "flex" and r["instructor"]:
                name = r["instructor"]
                on_call = "on call" in r["title"].lower()
                events.append(_base(
                    event_id=_eid(day, "flex", name), source_id=f"{day_text} · {name} · flex",
                    title=f"{name} · on call (flex)" if on_call else f"{name} · flex",
                    event_type="on call" if on_call else "flex", start=pd.Timestamp(day),
                    end=pd.Timestamp(day) + pd.Timedelta(days=1), all_day=True, staff=[staff_id_for(name)],
                    staff_names=[name], staff_roles=["instructor"], program="", program_code="",
                    notes=r["notes"] or (ON_CALL_NOTE if on_call else FLEX_NOTE)))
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
                events.append(_base(
                    event_id=_eid(day, "program", title, half), source_id=f"{day_text} · {title} · {half}",
                    title=title, event_type="training" if training else "session", start=start, end=end,
                    staff=[staff_id_for(n) for n in people], staff_names=people, staff_roles=roles,
                    group_name=title if not training else "", booked=_booked(parts)))
        # Lessons. An id counts only the same lessons above it that day (same half, instructor and title), never
        # the others: a lesson added to the sheet never moves a plan to a different lesson.
        seen: dict[tuple, int] = {}
        for r in (x for x in recs if x["kind"] == "lesson"):
            start, end = _window(day, r["half"])
            people = ([r["instructor"]] if r["instructor"] else []) + \
                [v for v in str(r["volunteers"]).split("; ") if v]
            roles = (["instructor"] if r["instructor"] else []) + ["volunteer"] * (len(people) - bool(r["instructor"]))
            same = (r["half"], r["instructor"], r["title"])
            seen[same] = seen.get(same, -1) + 1
            events.append(_base(
                event_id=_eid(day, "lesson", *same, seen[same]),
                source_id=f"{day_text} · {r['half']} · {r['instructor'] or 'unassigned'}",
                title=r["title"], event_type="individual lesson", start=start, end=end,
                staff=[staff_id_for(n) for n in people], staff_names=people, staff_roles=roles,
                location=r["location"] or C.SKI_DEFAULT_LOCATION, status=r["status"] or "confirmed",
                notes=r["notes"]))
        # Day banners nobody is assigned to: all-day notes.
        for r in recs:
            if r["kind"] == "banner":
                events.append(_base(
                    event_id=_eid(day, "banner", r["title"]), source_id=f"{day_text} · banner",
                    title=r["title"], event_type="training" if re.search(r"training|new hire", r["title"], re.I)
                    else "session", start=pd.Timestamp(day), end=pd.Timestamp(day) + pd.Timedelta(days=1),
                    all_day=True, staff=[], staff_names=[], staff_roles=[], booked=_booked([r])))
    out = pd.DataFrame(events)
    if not out.empty:
        out["staff_assigned"] = out["staff"].apply(len)
    return out


def load(folder: Path) -> pd.DataFrame:
    path = Path(folder) / C.SKI_SCHEDULE_FILE
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return events_from_rows(df)
