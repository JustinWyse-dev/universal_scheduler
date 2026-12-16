"""The Big Picture workbook (Groups & Military and Adventure): which groups are planned on which days,
how many people and how many lodge rooms. It's the plan; GoMeddo and Salesforce hold what's reserved.

Import it with

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule bigpicture "<Big Picture Scheduling - 2027 Calendar.xlsx>"

Only group (organization) names, dates, head counts and room counts are kept, never a person's name,
a contact or a note. The workbook's exact layout is TO CONFIRM (nobody has sent a copy yet), so the
reader accepts the two shapes a planning workbook usually takes:

- **A table**: a heading row with a group column ("Group", "Organization" or "Program") and a date
  ("Date", "Arrive", "Start" or "First day"); optionally "Depart"/"End"/"Last day", "People"/"Participants"/
  "Head count"/"#" and "Rooms"/"Lodge rooms".
- **A calendar grid**: a row of dates across the top, then a row per lane (a room, a space or "Groups")
  with the group's name in each day's cell. A run of the same name on side-by-side days is one stay. A
  number in the cell ("Sample Veterans Retreat (24)", "24 ppl") is the head count, and "5 rooms" the rooms.

The cleaned rows go to data/raw/big_picture.csv (columns below). The original workbook isn't copied.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .. import config as C
from .common import BRACKET_NAMES_RE, EMAIL_RE, PHONE_RE, strip_contact

COLUMNS = ["first_day", "last_day", "group", "kind", "people", "lodge_rooms", "sheet", "row"]
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
_PEOPLE_RE = re.compile(r"\(?\b(\d{1,3})\s*(?:ppl|people|pax|participants|guests|ps)?\)?", re.I)
_ROOMS_RE = re.compile(r"\b(\d{1,2})\s*(?:lodge\s*)?rooms?\b", re.I)
HEADS = {
    "group": ("group", "organization", "organisation", "org", "program", "client"),
    "first": ("date", "arrive", "arrival", "start", "first day", "check in", "check-in", "from"),
    "last": ("depart", "departure", "end", "last day", "check out", "check-out", "to"),
    "people": ("people", "participants", "head count", "headcount", "#", "group size", "size", "pax"),
    "rooms": ("rooms", "lodge rooms", "lodge", "# rooms"),
}


def clean_group(text) -> str:
    """An organization's name only: no contact details, links or bracketed notes; 60 characters at most."""
    t = str(text or "").strip()
    t = _URL_RE.sub("", EMAIL_RE.sub("", PHONE_RE.sub("", t)))
    t = strip_contact(BRACKET_NAMES_RE.sub("", t))
    t = _ROOMS_RE.sub("", t)
    t = re.sub(r"\(\s*\d+\s*(?:ppl|people|pax|participants|guests)?\s*\)", "", t, flags=re.I)
    t = re.sub(r"\b\d+\s*(?:ppl|people|pax|participants|guests)\b", "", t, flags=re.I)
    t = re.split(r"\s+[-–|:]\s+(?:contact|c/o|attn|poc)\b", t, flags=re.I)[0]
    return re.sub(r"\s{2,}", " ", t).strip(" -–|,;:()")[:60]


def _people(text) -> int | None:
    t = _ROOMS_RE.sub("", str(text or ""))
    found = [int(m.group(1)) for m in _PEOPLE_RE.finditer(t) if m.group(1)]
    return found[-1] if found else None


def _rooms(text) -> int | None:
    m = _ROOMS_RE.search(str(text or ""))
    return int(m.group(1)) if m else None


def _as_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if v is None or str(v).strip() == "":
        return None
    try:
        return pd.Timestamp(str(v).strip()).date()
    except (ValueError, TypeError):
        return None


def _heading(cell) -> str:
    return re.sub(r"\s+", " ", str(cell or "").strip().lower())


def _find_table(rows: list[list]) -> tuple[int, dict[str, int]] | None:
    for i, row in enumerate(rows[:15]):
        heads = [_heading(c) for c in row]
        found = {}
        for key, words in HEADS.items():
            for j, h in enumerate(heads):
                if h in words and key not in found and j not in found.values():
                    found[key] = j
        if "group" in found and "first" in found:
            return i, found
    return None


def _from_table(rows: list[list], at: int, cols: dict[str, int], sheet: str) -> list[dict]:
    out = []
    for n, row in enumerate(rows[at + 1:], start=at + 2):
        def get(key):
            j = cols.get(key)
            return row[j] if j is not None and j < len(row) else None
        first = _as_date(get("first"))
        group = clean_group(get("group"))
        if not first or not group:
            continue
        last = _as_date(get("last")) or first
        people = get("people")
        rooms = get("rooms")
        out.append({"first_day": first, "last_day": max(first, last), "group": group,
                    "people": int(float(people)) if str(people or "").strip().replace(".", "", 1).isdigit()
                    else _people(people),
                    "lodge_rooms": int(float(rooms)) if str(rooms or "").strip().replace(".", "", 1).isdigit()
                    else _rooms(rooms), "sheet": sheet, "row": n})
    return out


def _from_grid(rows: list[list], sheet: str) -> list[dict]:
    """A row of dates across the top, then one row per lane with the group's name in each day's cell."""
    head_at, dates = None, {}
    for i, row in enumerate(rows[:15]):
        found = {j: _as_date(c) for j, c in enumerate(row) if isinstance(c, (datetime, date))
                 or re.match(r"^\s*\d{1,2}/\d{1,2}(/\d{2,4})?\s*$", str(c or ""))}
        found = {j: d for j, d in found.items() if d}
        if len(found) >= 5:
            head_at, dates = i, found
            break
    if head_at is None:
        return []
    out = []
    for n, row in enumerate(rows[head_at + 1:], start=head_at + 2):
        run = None
        for j in sorted(dates):
            text = str(row[j]).strip() if j < len(row) and row[j] is not None else ""
            name = clean_group(text)
            if run and name and name == run["group"] and dates[j] == run["last_day"] + timedelta(days=1):
                run["last_day"] = dates[j]
                run["people"] = run["people"] or _people(text)
                run["lodge_rooms"] = run["lodge_rooms"] or _rooms(text)
                continue
            if run:
                out.append(run)
                run = None
            if name:
                run = {"first_day": dates[j], "last_day": dates[j], "group": name, "people": _people(text),
                       "lodge_rooms": _rooms(text), "sheet": sheet, "row": n}
        if run:
            out.append(run)
    return out


def finish(rows: list[dict]) -> pd.DataFrame:
    """One row per group stay: overnight when it spans nights or has rooms, else a day group."""
    df = pd.DataFrame(rows, columns=[c for c in COLUMNS if c != "kind"])
    if df.empty:
        return pd.DataFrame(columns=COLUMNS)
    df = df.groupby(["first_day", "last_day", "group"], as_index=False).agg(
        people=("people", "max"), lodge_rooms=("lodge_rooms", "max"), sheet=("sheet", "first"), row=("row", "min"))
    over = (df["last_day"] > df["first_day"]) | df["lodge_rooms"].fillna(0).gt(0)
    df["kind"] = over.map({True: "overnight", False: "day"})
    df["first_day"] = df["first_day"].astype(str)
    df["last_day"] = df["last_day"].astype(str)
    for col in ("people", "lodge_rooms"):
        df[col] = df[col].apply(lambda v: "" if pd.isna(v) else str(int(v)))
    return df[COLUMNS].sort_values(["first_day", "group"]).reset_index(drop=True)


def parse_workbook(path: Path) -> pd.DataFrame:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    rows: list[dict] = []
    for ws in wb.worksheets:
        grid = [list(r) for r in ws.iter_rows(values_only=True)]
        table = _find_table(grid)
        rows += _from_table(grid, *table, ws.title) if table else _from_grid(grid, ws.title)
    return finish(rows)


def load(folder: Path) -> pd.DataFrame:
    path = Path(folder) / C.BIG_PICTURE_FILE
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df["group"] = df["group"].map(clean_group)  # cleaned again on every read
    return df[COLUMNS]
