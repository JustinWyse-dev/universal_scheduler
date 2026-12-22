"""Ski & Snowboard check-offs: which check-offs each instructor holds.

The ski team keeps a check-off document (a Google Sheet, downloaded as Excel): instructors down the side, one
column per check-off across the top, an X where the instructor is checked off, and the season's new hires
under a divider row ("New hires") or on a tab named like it. It is imported with

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski-checkoffs "C:\\path\\Check-offs.xlsx"

into ski_checkoffs.csv (skischema.CHECKOFF_COLUMNS): one row per X, with the staff id the instructor's name
matched, the check-off (its column's heading, as the document writes it; the catalog's [[ski_checkoff]] tables
say which disciplines each one covers) and new_hire "1" under the divider.

Names are matched to the staff list in memory (`staff_matcher`, which the lesson coverage reader uses too) and
never written. A name that matches nobody, or more than one person, is only counted. Nothing else in a row is
kept: a cell that isn't an X is never read past telling that it isn't one.

The layout words (NAME_HEADERS, NEW_HIRE_WORDS, MARKS) are TO CONFIRM once the real document's profile
(roundup/profile_exports.py) is in hand.
"""
from __future__ import annotations

import re
import unicodedata
import warnings
from collections.abc import Callable, Mapping
from datetime import date, datetime

import pandas as pd

from .. import skischema

# Headings over the instructors' names (a document may split them into first and last name). TO CONFIRM.
NAME_HEADERS = ("instructor", "instructors", "instructor name", "name", "names", "staff", "staff name")
FIRST_NAME_HEADERS = ("first", "first name")
LAST_NAME_HEADERS = ("last", "last name")
# A row whose first filled cell says one of these (numbers and punctuation aside, so "New Hires 2026-27:" too)
# starts the new hires: every instructor under it is new_hire "1". TO CONFIRM.
NEW_HIRE_WORDS = ("new hires", "new hire", "new instructors", "new staff")
# What marks a check-off in a cell, besides a ticked box (which Excel reads as TRUE). TO CONFIRM: a date or a
# word in the cell is not a check-off until the profile shows the document uses one.
MARKS = ("x", "✓", "✔")
# Name endings that are never a last name.
_SUFFIXES = ("jr", "sr", "ii", "iii", "iv")


def plain(text, hyphens: bool = False) -> str:
    """'  Néw-Hires: ' -> 'new hires': no accents, lower case, no apostrophes, anything else that isn't a letter
    or a digit a space (with hyphens=True a hyphen inside a word stays: 'rivers-smith')."""
    if isinstance(text, (datetime, date)):
        text = text.isoformat()
    text = unicodedata.normalize("NFKD", "" if text is None else str(text))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    text = re.sub(r"['’`]", "", text)
    text = re.sub(r"[^0-9a-z-]+" if hyphens else r"[^0-9a-z]+", " ", text)
    return " ".join(w.strip("-") for w in text.split() if w.strip("-"))


def _name_words(name, hyphens: bool) -> list[str]:
    """'Rivers, Sam (new)' -> ['sam', 'rivers']: notes in brackets, anything with a digit and Jr./Sr. dropped;
    'Last, First' turned round."""
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", "" if name is None else str(name))
    if text.count(",") == 1:
        last, first = text.split(",")
        if plain(first) and plain(last) and plain(first) not in _SUFFIXES:
            text = f"{first} {last}"
    return [w for w in plain(text, hyphens).split()
            if not any(ch.isdigit() for ch in w) and w not in _SUFFIXES]


def _people(staff) -> list[tuple[str, str]]:
    """(staff_id, name) for everyone a sheet's name may match: the staff list as a DataFrame (staff_id, name and,
    when there, role), a {staff_id: name} mapping, or (staff_id, name) pairs. Volunteers never match."""
    if staff is None:
        return []
    if isinstance(staff, pd.DataFrame):
        if staff.empty or "staff_id" not in staff.columns:
            return []
        df = staff.fillna("")
        names = df["name"] if "name" in df.columns else df["staff_id"]
        roles = df["role"] if "role" in df.columns else pd.Series("", index=df.index)
        pairs = [(str(s), str(n)) for s, n, r in zip(df["staff_id"], names, roles)
                 if str(r).strip().lower() != "volunteer"]
    elif isinstance(staff, Mapping):
        pairs = [(str(s), str(n)) for s, n in staff.items()]
    else:
        pairs = []
        for item in staff:
            if isinstance(item, Mapping):
                if str(item.get("role") or "").strip().lower() == "volunteer":
                    continue
                pairs.append((str(item.get("staff_id") or ""), str(item.get("name") or "")))
            else:
                pairs.append((str(item[0]), str(item[1])))
    return [(sid, name or sid) for sid, name in pairs if sid.strip()]


def _agrees(said: str, known: str) -> bool:
    """Does a sheet's last name or initial fit the staff list's? A list name with no last name fits any."""
    if not said or not known:
        return True
    if len(said) == 1 or len(known) == 1:
        return said[0] == known[0]
    return said == known


def staff_matcher(staff) -> Callable[[object], str]:
    """A function giving the staff id a name on a sheet stands for, or "" when it matches nobody or more than
    one person. The whole name first; then the first name, kept only where the last name or its initial agrees
    ("Sam R." is Sam Rivers when no other Sam's last name starts with R), as eqsync.link_instructors does for the
    Equestrian sheet's first names. Volunteers never match. Names stay in memory."""
    whole: dict[str, set[str]] = {}
    by_first: dict[str, dict[str, str]] = {}  # first name -> {staff_id: last name}
    for sid, name in _people(staff):
        words = _name_words(name, hyphens=True)
        if not words:
            continue
        whole.setdefault(" ".join(_name_words(name, hyphens=False)), set()).add(sid)
        by_first.setdefault(words[0], {})[sid] = words[-1] if len(words) > 1 else ""

    def match(name) -> str:
        words = _name_words(name, hyphens=True)
        if not words:
            return ""
        same = whole.get(" ".join(_name_words(name, hyphens=False)), set())
        if len(same) == 1:
            return next(iter(same))
        last = words[-1] if len(words) > 1 else ""
        found = [sid for sid, known in by_first.get(words[0], {}).items() if _agrees(last, known)]
        return found[0] if len(found) == 1 else ""

    return match


def _filled(value) -> bool:
    if value is None or value is False:
        return False
    return bool(str(value).strip())


def is_mark(value) -> bool:
    """An X (or a tick, or a ticked box) in a cell."""
    if value is True:
        return True
    return isinstance(value, str) and value.strip().casefold() in MARKS


def _text(value) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return " ".join(str(value).split())


def _is_divider(text: str) -> bool:
    return " ".join(w for w in plain(text).split() if not w.isdigit()) in NEW_HIRE_WORDS


def _person_row(cells) -> bool:
    """A row with an X and something before its first X (a name), unlike a key such as "X | checked off"."""
    marks = [col for col, v in cells if is_mark(v)]
    return bool(marks) and any(col < min(marks) for col, v in cells if not is_mark(v))


def parse_sheet(ws, match: Callable[[object], str]) -> tuple[list[dict], set[str]]:
    """One tab -> (one row per X, the names that matched nobody, in plain words, kept only to be counted).

    The headings are the rows above the first instructor's row with two or more filled cells (a lower heading
    wins for its column); a later row repeats them only when it names the name column again. The name is the
    cell under a name heading, else the first cell left of the row's first X that holds a word (a row number
    doesn't). Everyone under the new-hire divider, or on a tab named like it, is a new hire."""
    grid = [[(c.column, c.value) for c in row if _filled(c.value)] for row in ws.iter_rows(min_row=1, min_col=1)]
    grid = [cells for cells in grid if cells]
    first_x = next((i for i, cells in enumerate(grid) if _person_row(cells)), None)
    if first_x is None:
        return [], set()
    labels: dict[int, str] = {}
    name_col = first_col = last_col = None

    def read_headings(cells) -> None:
        nonlocal name_col, first_col, last_col
        for col, value in cells:
            word = plain(value)
            if word in NAME_HEADERS:
                name_col = col
            elif word in FIRST_NAME_HEADERS:
                first_col = col
            elif word in LAST_NAME_HEADERS:
                last_col = col
            else:
                labels[col] = _text(value)

    new_hire = _is_divider(getattr(ws, "title", ""))  # a tab of its own for the new hires ("New Hires") too
    rows: list[dict] = []
    missed: set[str] = set()
    for i, cells in enumerate(grid):
        marks = [col for col, v in cells if is_mark(v)]
        if not marks:
            if _is_divider(cells[0][1]):
                new_hire = True
            elif len(cells) >= 2 and (i < first_x or any(plain(v) in NAME_HEADERS for _, v in cells)):
                read_headings(cells)
            continue
        by_col = dict(cells)
        if name_col is not None or first_col is not None:
            parts = [by_col.get(c) for c in (name_col, first_col, last_col) if c is not None]
            name = " ".join(_text(p) for p in parts if _filled(p) and not is_mark(p))
        else:
            left = [v for col, v in cells if col < min(marks) and _name_words(v, hyphens=False)]
            name = _text(left[0]) if left else ""
        if not _name_words(name, hyphens=False):
            continue
        sid = match(name)
        if not sid:
            missed.add(" ".join(_name_words(name, hyphens=False)))
            continue
        for col in marks:
            label = labels.get(col, "")
            if label:
                rows.append({"staff_id": sid, "checkoff": label, "new_hire": "1" if new_hire else ""})
    return rows, missed


def parse_workbook(path, staff) -> tuple[pd.DataFrame, int]:
    """Every tab of the check-off document -> (skischema.CHECKOFF_COLUMNS, one row per check-off, and how many
    names matched nobody on the staff list). `staff` is the staff list (data.Snapshot.staff, or a {staff_id:
    name} mapping). Nothing is printed: the import says the counts."""
    from openpyxl import load_workbook  # optional dependency, only needed to import

    match = staff_matcher(staff)
    rows: list[dict] = []
    missed: set[str] = set()
    with warnings.catch_warnings():
        # openpyxl's warnings can name a tab, and a tab can be named for a person: none reaches the console.
        warnings.simplefilter("ignore")
        wb = load_workbook(path, data_only=True)
        for ws in wb.worksheets:
            found, unmatched = parse_sheet(ws, match)
            rows.extend(found)
            missed |= unmatched
    columns = list(skischema.CHECKOFF_COLUMNS)
    if not rows:
        return pd.DataFrame(columns=columns), len(missed)
    out = pd.DataFrame(rows, columns=columns)
    # One row per person and check-off; a new hire on any tab is a new hire.
    out = (out.sort_values("new_hire", ascending=False).drop_duplicates(["staff_id", "checkoff"])
           .sort_values(["staff_id", "checkoff"]).reset_index(drop=True))
    return out[columns], len(missed)
