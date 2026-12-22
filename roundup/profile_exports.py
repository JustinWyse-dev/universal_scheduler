"""Profile the ski exports without writing a name: what each file, tab and column holds, as counts and kinds.

    .\\.venv\\Scripts\\python.exe -m roundup.profile_exports "data_private\\schedule-sources\\ski\\2026-12-18"

Step 1 of the ski audit (structure only, before any import). The owner saves NAC's exports (the 2-week ski
schedule as .xlsx, so its fills survive, the check-off document, the lesson coverage sheet and the Salesforce
"Ski and Snowboard daily log" report) in a folder git ignores and runs this on it. It reads every .xlsx and .csv
there and writes PROFILE.md beside them, so the owner can pass on what the readers' layout settings need (what
each fill marks, the heading over cancelled rows, the section headings, how a start time is written, the column
headings, the check-offs' new-hire divider, whether rows carry a Salesforce or HandsOn Connect id) without
copying anything off the sheets. It refuses a folder git doesn't ignore, so PROFILE.md and the exports can never
be committed.

PROFILE.md holds, for each file and tab:
- the file's name only in words Roundup knows (KNOWN_WORDS), and a tab's name only when it is a date
  ("MON 12-7") or in ALLOWED_TABS; otherwise its number ("File 2", "tab 3");
- the heading row, each heading only in words Roundup knows, else "(heading not shown)";
- how many rows hold something, and the kind of value in each column (date, time, number, text, true/false,
  empty);
- a column's values (the MAX_VALUES most common, with counts) only when its heading is in ALLOWED_HEADERS
  (resort, AM/PM, status, section, campaign, lesson type; not with a word such as "notes" or "name" in it) or
  every value in it is a known code (resort codes and names, Salesforce registration statuses, sections, lesson
  types; not under a heading for people when a value is a bare resort code, which initials can look like); a
  phone number, and a number of four digits or more (a season's year aside), is written with "#"s;
- how many cells hold a Salesforce record id or a 4- to 6-digit number (never the ids or the numbers);
- a column whose heading looks like health, age, contact or payment details (salesforce/sensitive.py), marked
  as one to delete from the export;
- the rows with one filled cell (headings, dividers, start times), each only in known words or as a time;
- the fill colors, with how many cells have each and what Roundup reads each as.
Nothing else from a cell is written. It prints only how many files, tabs and rows it read and the fill colors
with counts. Run it only on the owner's own exports; PROFILE.md stays beside them, never in the repository.
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import subprocess
import sys
import unicodedata
import warnings
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from . import config as C
from . import skischema
from .salesforce import sensitive
from .sources import ski_checkoffs, ski_coverage

PROFILE_FILE = "PROFILE.md"
SUFFIXES = (".xlsx", ".csv")
MAX_VALUES = 20
VALUE_WIDTH = 60
HEADER_SCAN = 30
MAX_ROW_NUMBERS = 10
# Tab names written as they are, in plain words (any other tab that isn't a date is written as its number).
# TO CONFIRM once the real exports' tabs are known.
ALLOWED_TABS = ("key", "legend", "template", "master", "instructors", "check offs", "checkoffs", "new hires",
                "coverage", "lesson coverage", "requests", "approved", "archive", "form responses",
                "form responses 1", "responses", "sheet1", "sheet 1", "report", "daily log", "summary", "ski",
                "snowboard", "schedule", "season", "front of house", "back of house")
# A column's values are written when its heading, in plain words, is one of these or ends with one
# ("Registration Status"), unless the heading also has a word of _FREE_TEXT ("Notes / Status"). TO CONFIRM.
ALLOWED_HEADERS = ("resort", "am pm", "status", "section", "campaign", "lesson type")
_FREE_TEXT = frozenset(("note", "notes", "comment", "comments", "description", "detail", "details", "reason",
                        "reasons", "name", "names", "who", "instructor", "instructors", "participant",
                        "participants", "staff", "volunteer", "volunteers", "contact", "initials"))
# Words in a heading over people (their names or initials). Under one, a column of known codes doesn't show its
# values when one is a bare resort code: initials can look like one ("BR" under "Init").
_PEOPLE_WORDS = frozenset(("name", "names", "init", "inits", "initial", "initials", "instructor", "instructors",
                           "inst", "participant", "participants", "rider", "riders", "student", "students", "staff",
                           "volunteer", "volunteers", "sub", "who", "guest", "guests", "person", "people"))
# Words a file name, a heading or a lone cell may hold and still be written: the exports' layout words, never a
# name. TO CONFIRM: add the words the real exports use.
_LAYOUT_WORDS = """
    a about account after all am an and approval approved archive as assigned at available back before below bi
    bike board booked booking bookings by cancellation cancellations cancelled canceled cart center check checked
    checkoff checkoffs checks class code comment comments contact count cover coverage covered covering created
    cxl daily date dates day days description discipline disciplines done end ends equipment export file first
    flex for form four from front full grid group groups half hire hires house id ids in initials instructor
    instructors is item key kind last legend lesson lessons level levels location log made make manager master
    member mono nac name names needs new no not note notes number of off offering offerings offs on online or
    owner participant participants per pm priority program programs reason record records registered
    registration report request requested requests resort resorts response responses role roster schedule
    scheduled season section sections session sessions shift shifts single sit ski skis slider snowboard staff
    stage start status sub subject submitted substitute summary supervisor template three time times timestamp
    title to total track training two type types up vi visually volunteer volunteers waitlist week weekend
    weeks with
"""
_WEEKDAYS = ("monday", "mon", "tuesday", "tue", "tues", "wednesday", "wed", "weds", "thursday", "thu", "thur",
             "thurs", "friday", "fri", "saturday", "sat", "sunday", "sun")
_MONTHS = ("january", "jan", "february", "feb", "march", "mar", "april", "apr", "may", "june", "jun", "july",
           "jul", "august", "aug", "september", "sep", "sept", "october", "oct", "november", "nov", "december",
           "dec")
_TIME_RE = re.compile(r"^\d{1,2}(?::\d{2}){1,2}\s*(?:[ap]\.?\s*m\.?)?$|^\d{1,2}\s*[ap]\.?\s*m\.?$", re.I)
# A time range ("9:00-11:30", "9 AM - 12 PM", "9:30 to 11:30"); with no colon and no AM or PM it is a date
# ("12-7").
_TIME_RANGE_RE = re.compile(r"^\d{1,2}(?::\d{2})?\s*(?:[ap]\.?\s*m\.?)?\s*(?:[-‐‑‒–—]|to)\s*"
                            r"\d{1,2}(?::\d{2})?\s*(?:[ap]\.?\s*m\.?)?$", re.I)
_CLOCK_MARK_RE = re.compile(r":|\d\s*[ap]\.?\s*m\b", re.I)
_DATE_RES = (
    re.compile(r"^\d{4}-\d{1,2}-\d{1,2}(?:[ t]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:z|[+-]\d{2}:?\d{2})?)?$", re.I),
    re.compile(r"^\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?(?:,?\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]\.?\s*m\.?)?)?$",
               re.I),
    re.compile(r"^(?:(?:" + "|".join(_WEEKDAYS) + r")\.?,?\s+)?(?:" + "|".join(_MONTHS) +
               r")\.?\s+\d{1,2}(?:st|nd|rd|th)?,?(?:\s+\d{4})?$", re.I),
)
_NUMBER_RE = re.compile(r"^[-+]?\$?\(?[-+]?\d[\d,]*(?:\.\d+)?\)?%?$")
_SF_ID_RE = re.compile(r"^[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?$")
# A number standing on its own in a cell's text ("Jo Smith BI SKI (28082)"), never part of a date, a time, a
# phone number or a record id.
_NUMBER_IN_TEXT_RE = re.compile(r"(?<![\w/:.,-])\d{4,6}(?![\w/:.,-])")
# A season's year ("2026-27"): the one run of four digits or more a written word may hold.
_YEAR_RE = re.compile(r"20\d\d")
# A phone number ("435-555-0142", "(435) 555-0142", "555-0142"): never written, whatever its digits.
_PHONE_RE = re.compile(r"(?<![\d/])(?:\(?\d{3}\)?[\s.-]*)?\d{3}[\s.-]\d{4}(?![\d/])")
_DASHES = "‐‑‒–—―"
# What Roundup reads each ski sheet fill as (config.SKI_FILLS), in words.
_FILL_WORDS = {"no_instructor": "a lesson with no instructor", "needs_volunteer": "a lesson that needs a volunteer",
               "offered": "a shift offered", "session": "a session"}


def _tokens(text) -> list[str]:
    """Words and numbers, lower case, accents off ('Bi-Ski 2' -> ['bi', 'ski', '2']). Letters outside a-z stay as
    they are, so they never pass for a known word."""
    text = unicodedata.normalize("NFKD", "" if text is None else str(text))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return re.findall(r"[^\W_]+", re.sub(r"['’`]", "", text))


def _words_of(*texts) -> set[str]:
    return {t for text in texts for t in _tokens(text) if not any(ch.isdigit() for ch in t)}


def _plain_all(texts) -> tuple[str, ...]:
    return tuple(" ".join(_tokens(t)) for t in texts)


ALLOWED_TABS_PLAIN = _plain_all(ALLOWED_TABS)
ALLOWED_HEADERS_PLAIN = _plain_all(ALLOWED_HEADERS)
# Resort codes and names aren't words here: a lone "Park" can be a surname and "BR" initials. A whole resort
# name or code still shows in a resort column or a column of known codes (KNOWN_CODES).
KNOWN_WORDS = frozenset(
    _words_of(_LAYOUT_WORDS, *_WEEKDAYS, *ALLOWED_TABS, *ALLOWED_HEADERS, *C.SKI_SECTIONS, *C.SKI_LESSON_TYPES,
              *skischema.BELONG_STATUSES, *skischema.NOT_BELONG_STATUSES, skischema.ALTERNATIVE_STATUS,
              *(c.replace("_", " ") for c in skischema.SHEET_COLUMNS + skischema.BOOKING_COLUMNS
                + skischema.CHECKOFF_COLUMNS + skischema.COVERAGE_COLUMNS),
              *(w for words in ski_coverage.HEADER_WORDS.values() for w in words), *ski_checkoffs.NAME_HEADERS,
              *ski_checkoffs.FIRST_NAME_HEADERS, *ski_checkoffs.LAST_NAME_HEADERS, *ski_checkoffs.NEW_HIRE_WORDS)
    - {""})


def _code_key(text) -> str:
    """A code compared without case, extra spaces or the kind of dash ('Waitlist/Request - Cancelled')."""
    text = " ".join(str(text).split()).casefold()
    return re.sub(r"\s*[" + _DASHES + r"-]\s*", " - ", text)


KNOWN_CODES = frozenset(_code_key(x) for x in (
    *C.SKI_RESORTS, *C.SKI_RESORTS.values(), *C.SKI_RESORT_ALIASES, *(v for v in C.SKI_RESORT_ALIASES.values() if v),
    *skischema.BELONG_STATUSES, *skischema.NOT_BELONG_STATUSES, skischema.ALTERNATIVE_STATUS, *C.SKI_SECTIONS,
    *C.SKI_LESSON_TYPES))
_RESORT_CODES = frozenset(_code_key(code) for code in C.SKI_RESORTS)


def is_known_code(value) -> bool:
    """A resort code or name, a Salesforce registration status, a section or a lesson type. A status that starts
    with Cancelled is one too ("Cancelled by Participant"), but only in words Roundup knows: never with a name or
    a reason after it ("Cancelled - Illness")."""
    key = _code_key(value)
    return key in KNOWN_CODES or (key.startswith(("cancelled", "canceled")) and known_words(value))


def code_column(heading, values) -> bool:
    """Every value a known code, and not a column of people whose initials only look like a resort's code ("BR"
    under "Init")."""
    if not values or not all(is_known_code(v) for v in values):
        return False
    people = _PEOPLE_WORDS & set(_tokens(heading))
    return not (people and any(_code_key(v) in _RESORT_CODES for v in values))


def kind(value) -> str:
    """'date', 'time', 'number', 'text', 'true/false' or 'empty'."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return "empty"
    if isinstance(value, bool):
        return "true/false"
    if isinstance(value, (datetime, date)):
        return "date"
    if isinstance(value, time):
        return "time"
    if isinstance(value, (int, float)):
        return "number"
    text = " ".join(str(value).split())
    if _TIME_RE.match(text) or (_TIME_RANGE_RE.match(text) and _CLOCK_MARK_RE.search(text)):
        return "time"
    if any(r.match(text) for r in _DATE_RES):
        return "date"
    if _NUMBER_RE.match(text):
        return "number"
    if text.casefold() in ("true", "false"):
        return "true/false"
    return "text"


def _long_number(token: str) -> bool:
    """Four digits or more in a row, other than a season's year: an appointment number, a phone number or an id."""
    return any(not _YEAR_RE.fullmatch(run) for run in re.findall(r"\d{4,}", token))


def known_words(value) -> bool:
    """Safe to write: a date or a time, or text whose every word is one Roundup knows (KNOWN_WORDS; short numbers
    in it are fine, "Bi-Ski 2", "2026-27"). A number on its own isn't, nor one of four digits or more (an
    appointment number looks like one), nor a phone number."""
    what = kind(value)
    if what in ("date", "time"):
        return True
    if what != "text" or _PHONE_RE.search(" ".join(str(value).split())):
        return False
    tokens = _tokens(value)
    for token in tokens:
        if any(ch.isdigit() for ch in token):
            if not re.fullmatch(r"[0-9a-z]+", token) or _long_number(token):
                return False
        elif token not in KNOWN_WORDS:
            return False
    return any(not any(ch.isdigit() for ch in t) for t in tokens)


def is_date_label(text) -> bool:
    """'MON 12-7', '12/7', 'Dec 7' or 'Saturday 12.19.26': only weekdays, months and numbers, with a weekday or
    a month, or two numbers or more (a lone number could be anything)."""
    tokens = _tokens(text)
    numbers = [t for t in tokens if t.isdigit()]
    named = [t for t in tokens if t in _WEEKDAYS or t in _MONTHS]
    if not numbers or not (named or len(numbers) >= 2):
        return False
    return all((t.isdigit() and len(t) <= 4) or t in _WEEKDAYS or t in _MONTHS
               or re.fullmatch(r"\d{1,2}(?:st|nd|rd|th)", t) for t in tokens)


def tab_label(name, number: int) -> str:
    """A tab's name when it is a date or in ALLOWED_TABS, else 'tab <number>'."""
    if is_date_label(name) or " ".join(_tokens(name)) in ALLOWED_TABS_PLAIN:
        return " ".join(str(name).split())
    return f"tab {number}"


def allowed_heading(heading) -> bool:
    """A heading whose column's values may be written: one of ALLOWED_HEADERS, or ending with one with no word
    of a free-text column before it ("Registration Status" is, "Notes / Status" isn't)."""
    tokens = _tokens(heading)
    words = " ".join(tokens)
    if not words or _FREE_TEXT & set(tokens):
        return False
    return any(words == h or words.endswith(" " + h) for h in ALLOWED_HEADERS_PLAIN)


def _fill(cell) -> str:
    """A cell's solid fill: 'FFFF0000' (ARGB, as openpyxl reads it), 'theme 4' or 'indexed 5'; '' for none."""
    fill = getattr(cell, "fill", None)
    if fill is None or getattr(fill, "fill_type", None) in (None, "none"):
        return ""
    color = getattr(fill, "fgColor", None)
    kind_of = getattr(color, "type", "")
    if kind_of == "rgb" and isinstance(getattr(color, "rgb", None), str):
        return color.rgb.upper()
    if kind_of == "indexed":
        return f"indexed {color.indexed}"
    if kind_of == "theme":
        return f"theme {color.theme}"
    return ""


def fill_meaning(code: str) -> str:
    if code in C.SKI_FILLS:
        what = C.SKI_FILLS[code]
        return f"the ski sheet reads it as {_FILL_WORDS.get(what, what)}"
    if code in {f.upper() for f in C.SKI_COVERAGE_APPROVED_FILLS}:
        return "the lesson coverage sheet reads it as approved"
    return "not read by Roundup"


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
@dataclass
class Tab:
    label: str                  # what PROFILE.md calls it: "MON 12-7", "tab 3", or "" for a CSV
    rows: list[list]            # cell values, row by row
    fills: list[list[str]] | None = None  # each cell's fill, when the file keeps fills


@dataclass
class File:
    label: str
    csv: bool = False
    tabs: list[Tab] = field(default_factory=list)
    error: str = ""


def _read_xlsx(path: Path) -> list[Tab]:
    from openpyxl import load_workbook  # optional dependency, only needed to profile

    tabs = []
    with warnings.catch_warnings():
        # openpyxl's warnings can name a tab, and a tab can be named for a person: none reaches the console.
        warnings.simplefilter("ignore")
        wb = load_workbook(path, data_only=True)
        for number, ws in enumerate(wb.worksheets, 1):
            rows, fills = [], []
            for row in ws.iter_rows(min_row=1, min_col=1):
                rows.append([c.value for c in row])
                fills.append([_fill(c) for c in row])
            tabs.append(Tab(tab_label(ws.title, number), rows, fills))
    return tabs


def _read_csv(path: Path) -> list[Tab]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    return [Tab("", [list(r) for r in csv.reader(io.StringIO(text))])]


def file_label(path: Path, number: int, total: int) -> str:
    """'File 1 of 4: `Lesson Coverage.xlsx`', or 'File 1 of 4, a .xlsx file' when its name has a word Roundup
    doesn't know."""
    if known_words(path.stem):
        return f"File {number} of {total}: `{_shown(path.name)}`"
    return f"File {number} of {total}, a {path.suffix.lower()} file (its name not shown)"


def read_file(path: Path, number: int, total: int) -> File:
    out = File(file_label(path, number, total), csv=path.suffix.lower() == ".csv")
    try:
        out.tabs = _read_csv(path) if out.csv else _read_xlsx(path)
    except Exception as e:  # noqa: BLE001 - one unreadable file shouldn't stop the others; never its contents
        out.error = type(e).__name__
    return out


# ---------------------------------------------------------------------------
# Profiling one tab (counts and kinds; a value only where it is allowed)
# ---------------------------------------------------------------------------
def _filled(value) -> bool:
    return kind(value) != "empty"


def _known_cells(row) -> int:
    return sum(1 for v in row if kind(v) == "text" and known_words(v))


def header_row(rows: list[list], csv_file: bool = False) -> int | None:
    """The heading row: a CSV's first row, as an export's headings are (unless a title sits above them);
    otherwise the one of the first rows with the most cells in known words (at least two)."""
    if csv_file and rows and _known_cells(rows[0]) >= 2:
        return 0
    best, best_n = None, 1
    for i, row in enumerate(rows[:HEADER_SCAN]):
        n = _known_cells(row)
        if n > best_n:
            best, best_n = i, n
    if best is None and csv_file and rows:
        return 0
    return best


def _column_letter(n: int) -> str:
    letters = ""
    while n:
        n, r = divmod(n - 1, 26)
        letters = chr(65 + r) + letters
    return letters


def _masked(text: str) -> str:
    """A phone number, and a number of four digits or more but a season's year, written with '#'s."""
    text = _PHONE_RE.sub(lambda m: re.sub(r"\d", "#", m[0]), text)
    return re.sub(r"\d{4,}", lambda m: m[0] if _YEAR_RE.fullmatch(m[0]) else "#" * len(m[0]), text)


def _shown(value) -> str:
    """A value as PROFILE.md writes it (only ever an allowed one): one line, numbers masked (`_masked`) before it
    is cut to at most VALUE_WIDTH characters."""
    if isinstance(value, datetime):
        text = value.isoformat(sep=" ", timespec="minutes")
    elif isinstance(value, (date, time)):
        text = value.isoformat()
    else:
        text = _masked(" ".join(str(value).split()))
    text = text.replace("`", "'")
    return text if len(text) <= VALUE_WIDTH else text[:VALUE_WIDTH - 1] + "…"


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def _rows_list(numbers: list[int]) -> str:
    shown = ", ".join(str(n) for n in numbers[:MAX_ROW_NUMBERS])
    more = len(numbers) - MAX_ROW_NUMBERS
    return ("row " if len(numbers) == 1 else "rows ") + shown + (f" and {more} more" if more > 0 else "")


def profile_tab(tab: Tab, csv_file: bool = False) -> tuple[list[str], int, Counter]:
    """(PROFILE.md lines for one tab, how many rows hold something, its fills)."""
    rows = tab.rows
    filled_rows = [i for i, row in enumerate(rows) if any(_filled(v) for v in row)]
    fills = Counter(f for row in (tab.fills or []) for f in row if f)
    lines = []
    if not filled_rows:
        return ["- Nothing in it."], 0, fills
    head = header_row(rows, csv_file)
    body = rows[head + 1:] if head is not None else rows
    body_fills = (tab.fills[head + 1:] if head is not None else tab.fills) if tab.fills else None
    under = sum(1 for row in body if any(_filled(v) for v in row))
    if head is not None:
        lines.append(f"- {_plural(len(filled_rows), 'row')} with something in it. Heading row: {head + 1}, with "
                     f"{_plural(under, 'row')} under it.")
    else:
        lines.append(f"- {_plural(len(filled_rows), 'row')} with something in it. No heading row found: the "
                     "columns below count every row.")
    width = max(len(row) for row in rows)
    lines.append("- Columns:")
    for col in range(width):
        heading = rows[head][col] if head is not None and col < len(rows[head]) else None
        cells = [row[col] if col < len(row) else None for row in body]
        if not _filled(heading) and not any(_filled(v) for v in cells):
            continue
        if not _filled(heading):
            name = _column_letter(col + 1)
        elif known_words(heading):
            name = f"{_column_letter(col + 1)}, {_shown(heading)}"
        else:
            name = f"{_column_letter(col + 1)}, (heading not shown)"
        kinds = Counter(kind(v) for v in cells)
        order = ("date", "time", "number", "text", "true/false", "empty")
        parts = [", ".join(f"{k} {kinds[k]:,}" for k in order if kinds.get(k)) or "nothing under it"]
        values = [v for v in cells if _filled(v)]
        sf_ids = sum(1 for v in values if isinstance(v, str) and _SF_ID_RE.match(v.strip())
                     and any(ch.isdigit() for ch in v) and any(ch.isalpha() for ch in v))
        numbers = sum(1 for v in values if kind(v) == "text" and _NUMBER_IN_TEXT_RE.search(str(v)))
        if sf_ids:
            parts.append(f"like a Salesforce record id: {_plural(sf_ids, 'cell')}")
        if numbers:
            parts.append(f"a 4- to 6-digit number in the text: {_plural(numbers, 'cell')}")
        if _filled(heading) and sensitive.is_sensitive(str(heading)):
            parts.append("its heading looks like health, age, contact or payment details: delete this column "
                         "from the export")
        if body_fills:
            col_fills = Counter(r[col] for r in body_fills if col < len(r) and r[col])
            if col_fills:
                parts.append("fills: " + ", ".join(f"{code} in {_plural(n, 'cell')}"
                                                   for code, n in col_fills.most_common()))
        line = f"  - {name}: " + "; ".join(p for p in parts if p) + "."
        if values and (allowed_heading(heading) or code_column(heading, values)):
            # A phone number and four digits or more (not a season's year) never show, even in an allowed column:
            # _shown writes them with "#"s.
            counts = Counter(_shown(v) for v in values)
            top = counts.most_common(MAX_VALUES)
            line += " Values: " + ", ".join(f"`{v}` {n:,}" for v, n in top)
            if len(counts) > MAX_VALUES:
                line += f", and {_plural(len(counts) - MAX_VALUES, 'other value')}"
            line += "."
            if any(ch in v for v, _ in top for ch in _DASHES):
                line += " (A dash in these is an en or em dash, not a hyphen.)"
        lines.append(line)
    lone: dict[str, list[int]] = {}
    unknown = 0
    for i in filled_rows:
        cells = [v for v in rows[i] if _filled(v)]
        if len(cells) != 1:
            continue
        if known_words(cells[0]):
            lone.setdefault(_shown(cells[0]), []).append(i + 1)
        else:
            unknown += 1
    if lone or unknown:
        shown = [f"`{text}` ({_rows_list(numbers)})" for text, numbers in lone.items()]
        if unknown:
            shown.append(f"{_plural(unknown, 'other row')} not shown (a number, or a word Roundup doesn't know)")
        lines.append("- Rows with one filled cell: " + "; ".join(shown) + ".")
    if fills:
        lines.append("- Fills: " + "; ".join(f"{code} in {_plural(n, 'cell')} ({fill_meaning(code)})"
                                              for code, n in fills.most_common()) + ".")
    return lines, len(filled_rows), fills


def render(files: list[File], when: datetime) -> tuple[str, int, int, Counter]:
    """(PROFILE.md, workbook tabs read, rows with something in them, every fill with its count)."""
    tabs = rows = 0
    fills: Counter = Counter()
    sections = []
    for f in files:
        if f.error:
            sections += [f"## {f.label}", "", f"Couldn't be read ({f.error}).", ""]
            continue
        sections += [f"## {f.label}" + ("" if f.csv else f", {_plural(len(f.tabs), 'tab')}"), ""]
        for tab in f.tabs:
            lines, n, tab_fills = profile_tab(tab, f.csv)
            tabs += 0 if f.csv else 1
            rows += n
            fills += tab_fills
            if tab.label:
                sections += [f"### {tab.label}", ""]
            sections += [*lines, ""]
    made = f"{when:%a %b} {when.day}, {when.year} at {when.hour % 12 or 12}:{when:%M} {when:%p}"
    head = [
        "# Profile of the ski exports", "",
        f"Made by roundup.profile_exports on {made}, from {_plural(len(files), 'file')}: "
        f"{_plural(tabs, 'tab')}, {_plural(rows, 'row')}.", "",
        "Written without names. A file's name shows only in words Roundup knows, and a tab's only when it is a date "
        "or a usual tab name (else its number: \"tab 3\"). A heading shows only in words Roundup knows (else "
        "\"(heading not shown)\"). A column's values show only for resort, AM/PM, status, section, campaign and "
        "lesson type columns, or a column of known codes. Read it before you pass anything on, and keep it "
        "beside the exports: never in the repository.", "",
    ]
    if fills:
        head += ["Fills in every file: " + "; ".join(f"{code} in {_plural(n, 'cell')} ({fill_meaning(code)})"
                                                    for code, n in fills.most_common()) + ".", ""]
    return "\n".join(head + sections).rstrip() + "\n", tabs, rows, fills


# ---------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------
def _listed(rel: str) -> bool:
    """Without git: True when .gitignore lists a folder (a line ending in /) the path is under."""
    path = C.ROOT / ".gitignore"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    folders = [ln.strip().lstrip("/") for ln in lines
               if ln.strip().endswith("/") and not ln.strip().startswith(("#", "!"))]
    return any(rel.startswith(f) for f in folders)


def is_ignored(path: Path) -> bool:
    """Whether git ignores this path, so it can never be committed. A path outside the repository isn't (git
    can't say); without git, .gitignore must list a folder it is under."""
    path = Path(path).resolve()
    root = C.ROOT.resolve()
    if not path.is_relative_to(root):
        return False
    rel = path.relative_to(root).as_posix()
    try:
        res = subprocess.run(["git", "check-ignore", "-q", "--", rel], cwd=root, capture_output=True, text=True)
        if res.returncode in (0, 1):
            return res.returncode == 0
    except OSError:
        pass  # no git here: read .gitignore
    return _listed(rel)


def exports_in(folder: Path) -> list[Path]:
    return sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUFFIXES
                   and not p.name.startswith(("~$", "."))), key=lambda p: p.name.casefold())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="the folder that holds the exports (one git ignores, under data_private\\)")
    args = ap.parse_args(argv)
    folder = Path(args.folder)
    if not folder.is_dir():
        sys.exit("No folder there. Give the folder that holds the exports.")
    files = exports_in(folder)
    if not all(is_ignored(p) for p in (folder / PROFILE_FILE, *files)):
        sys.exit("Stopped: git doesn't ignore this folder, so PROFILE.md and the exports could be committed. "
                 "Save the exports under data_private\\ (git ignores it) and run this again.")
    if not files:
        sys.exit("Found no .xlsx or .csv files in that folder.")
    read = [read_file(p, i, len(files)) for i, p in enumerate(files, 1)]
    text, tabs, rows, fills = render(read, datetime.now())
    (folder / PROFILE_FILE).write_text(text, encoding="utf-8")
    print(f"Read {_plural(len(files), 'file')}: {_plural(tabs, 'tab')}, {_plural(rows, 'row')}.")
    failed = sum(1 for f in read if f.error)
    if failed:
        print(f"{_plural(failed, 'file')} couldn't be read: PROFILE.md says which.")
    print("Fill colors: " + (", ".join(f"{code} in {_plural(n, 'cell')}" for code, n in fills.most_common())
                             if fills else "none") + ".")
    print(f"Wrote {PROFILE_FILE} beside them. Read it before you pass anything on.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
