"""What every export shares: the checks, the manifest and where the files go.

Every file Roundup prepares goes the same way: a preview, a check, then a CSV (never Excel) and a
JSON manifest. The manifest says what the file is, when and by which role it was built, each source's
"as of", the row count, its SHA-256 and when it expires.

A file is refused when a source is older than `EXPORT_MAX_AGE_HOURS`, when the rules find a conflict
in its rows, or when a row fails the template. The page checks again right before the download.

A conflict is one problem per hit (conflict_problems): its day, the rows it blocks and who decides it ("Tue
Dec 29: Bramble is on two lessons at once · the Equestrian program manager decides"), so the page can offer to
leave that day out of the file (hoc.build's `leave_out`; the manifest's `left_out`).

Files hold IDs and initials only. In real mode they're saved in `data/raw/exports/` (git-ignored);
the screen tells the person to delete each one after upload and never to email it. In sample mode
nothing is written to disk.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .. import config as C

STOP, WARN = "stop", "warn"
SF_ID = re.compile(r"^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$")
INITIALS = re.compile(r"^(?:[A-Z]\.){1,3}$")


def is_sf_id(value) -> bool:
    return bool(SF_ID.match(str(value or "")))


@dataclass
class Problem:
    level: str          # "stop": the file can't be made; "warn": check it before upload
    message: str
    row: int | None = None  # 1-based row in the file, when it's about one row
    day: date | None = None  # the day it's about: leaving that day out of the file takes it away
    decider: str = ""   # who decides it, in words ("the Equestrian program manager"; a conflict's)
    hit: str = ""       # the rule hit's key (a conflict's)
    event_ids: list[str] = field(default_factory=list)  # the bookings it's about
    rows: list[int] = field(default_factory=list)       # 1-based rows it blocks, when more than `row`

    @property
    def all_rows(self) -> list[int]:
        """Every row it's about: `rows`, else `row` alone, else none (a problem with the whole file)."""
        return list(self.rows) or ([self.row] if self.row else [])


@dataclass
class Built:
    """One prepared file, before anyone downloads it."""
    kind: str                       # hoc | gomeddo | change_requests
    label: str                      # plain words for the screen
    rows: pd.DataFrame              # exactly the file's columns, in order
    sources: dict[str, str]         # source label -> its "as of" (ISO)
    problems: list[Problem] = field(default_factory=list)
    event_ids: list[list[str]] = field(default_factory=list)  # per row: the events it comes from
    draft: bool = False             # a pilot file: not for upload until the owners confirm
    notes: list[str] = field(default_factory=list)
    record_ids: list[int] = field(default_factory=list)  # Roundup's own rows it carries (change requests)
    titles: list[str] = field(default_factory=list)  # per row: the lesson's name, for the preview only
    left_out: list[date] = field(default_factory=list)  # days left out of the file on purpose (hoc.build)
    span: tuple[date, date] | None = None  # the dates it covers, for the line that says it's made

    @property
    def stops(self) -> list[Problem]:
        return [p for p in self.problems if p.level == STOP]

    @property
    def warnings(self) -> list[Problem]:
        return [p for p in self.problems if p.level == WARN]

    @property
    def ok(self) -> bool:
        return not self.stops and not self.rows.empty

    def csv_bytes(self) -> bytes:
        buf = io.StringIO()
        self.rows.to_csv(buf, index=False, lineterminator="\n")
        return buf.getvalue().encode("utf-8")

    def sha256(self) -> str:
        return hashlib.sha256(self.csv_bytes()).hexdigest()


def file_name(kind: str, built_at: datetime) -> str:
    return f"roundup-{kind}-{built_at:%Y%m%d-%H%M%S}.csv"


def manifest(built: Built, role: str, built_at: datetime, mode: str) -> dict:
    """The JSON that travels with the CSV (never inside it)."""
    return {
        "type": built.kind, "label": built.label, "file": file_name(built.kind, built_at),
        "built_at": built_at.replace(microsecond=0).isoformat(), "built_by_role": role,
        "data_mode": mode, "draft_only": built.draft, "rows": int(len(built.rows)),
        "sha256": built.sha256(),
        "expires_at": (built_at + timedelta(hours=C.EXPORT_EXPIRES_HOURS)).replace(microsecond=0).isoformat(),
        "sources_as_of": built.sources, "warnings": [p.message for p in built.warnings],
        "handling": "Upload it, then delete it. Never email it. IDs and initials only.",
        **({"left_out": [d.isoformat() for d in sorted(built.left_out)]} if built.left_out else {}),
    }


# ---------------------------------------------------------------------------
# What the review says: counts, rows, days and who decides, in words
# ---------------------------------------------------------------------------
def review_counts(built: Built) -> tuple[int, int]:
    """(Ready, Needs a look): the file's rows with no problem against the rows with one (every problem's rows,
    each row once). A problem with the whole file (an old source, say) counts no row: it's a stop of its own."""
    rows = {n for p in built.problems for n in p.all_rows if 1 <= n <= len(built.rows)}
    return len(built.rows) - len(rows), len(rows)


def rows_words(rows: list[int]) -> str:
    """"row 4", "rows 23 to 25" (one run), "rows 3, 7 and 9"."""
    got = sorted(set(rows))
    if not got:
        return ""
    if len(got) == 1:
        return f"row {got[0]}"
    if got == list(range(got[0], got[-1] + 1)):
        return f"rows {got[0]} to {got[-1]}"
    return "rows " + ", ".join(map(str, got[:-1])) + f" and {got[-1]}"


def day_words(d: date) -> str:
    """"Tue Dec 29"."""
    return f"{d:%a %b} {d.day}"


def short_day(d: date) -> str:
    """"Dec 29", as a button says it ("Leave Dec 29 out")."""
    return f"{d:%b} {d.day}"


def decider_words(rule_id: str, departments=()) -> str:
    """Who decides a rule's hits, in words, with the program: "the Equestrian program manager", "Lodge &
    operations", "the volunteer team", "Leadership"; "" when the catalog names nobody."""
    from .. import rulesettings
    who = rulesettings.decider(rule_id)
    if who == rulesettings.PROGRAM_MANAGER:
        depts = [d for d in departments if d] or sorted(rulesettings.rule_departments(rule_id) or [])
        return f"the {depts[0]} program manager" if len(depts) == 1 else "the program manager"
    return rulesettings.ROLE_WORDS.get(who, who)


def _initials(name: str) -> str:
    return "".join(f"{p[0].upper()}." for p in str(name).split() if p[:1].isalpha())


def hit_words(hit, events_by_id: dict | None = None, staff: pd.DataFrame | None = None) -> str:
    """A conflict in a few words, starting with a capital: "Bramble is on two lessons at once", "P.E. is on two
    lessons at once", "Indoor Arena over its horse limit" (clash.what_words). A person by initials only, as the
    file names riders; a volunteer never ("Someone")."""
    from .. import clash, people
    rid, subject = str(hit.get("rule_id") or ""), str(hit.get("subject") or "")
    if rid == "horse_double_booked" and subject:
        return f"{subject} is on two lessons at once"
    arena = re.match(r"(\d+) horses would be working in the (.+?) at (\d{1,2}:\d{2} [AP]M)\b.*it holds (\d+)",
                     str(hit.get("message") or ""))
    if rid == "arena_horse_limit" and arena:
        n, where, at, limit = arena.groups()
        return f"{n} horses in the {where} at {at}; it holds {limit}"
    names: dict = {}
    if staff is not None and not staff.empty:
        keep = staff[staff["role"] != "volunteer"] if "role" in staff.columns else staff
        names = dict(zip(keep["staff_id"].astype(str), keep["name"].astype(str)))
    what = clash.what_words(hit, events_by_id or {}, names)
    if subject and subject in set(names.values()):
        what = what.replace(people.short_name(subject), _initials(subject), 1)
    if " on two " in what and rid in ("staff_double_booked", "ski_one_lesson_per_half"):
        what = what.replace(" on two ", " is on two ", 1) + " at once"
    return what[:1].upper() + what[1:]


# ---------------------------------------------------------------------------
# The checks every export runs
# ---------------------------------------------------------------------------
def age_hours(as_of: str, now: datetime) -> float | None:
    from ..data import _age_hours
    return _age_hours(as_of, now) if as_of else None


# What a person does about old data, in words for the page: the refresh itself is the administrator's
# (/refresh-data, or importing a sheet again), never named on screen.
ASK_REFRESH = "Ask the Roundup administrator to refresh it, then check again."


def stale_problems(sources: dict[str, str], now: datetime, max_hours: float | None = None) -> list[Problem]:
    """A stop for each source older than the limit, or with no "as of" at all."""
    limit = C.EXPORT_MAX_AGE_HOURS if max_hours is None else max_hours
    out = []
    for label, as_of in sources.items():
        age = age_hours(as_of, now)
        if age is None:
            out.append(Problem(STOP, f"{label} has no “as of” time, so Roundup can't tell how old it is. "
                                     f"{ASK_REFRESH}"))
        elif age > limit:
            nice = f"{age / 24:.0f} days" if age >= 48 else f"{age:.0f} hours"
            out.append(Problem(STOP, f"{label} is {nice} old (the limit is {limit:g} hours). {ASK_REFRESH}"))
    return out


def conflict_problems(event_ids: list[list[str]], violations: pd.DataFrame, *, days: list | None = None,
                      events=None, staff: pd.DataFrame | None = None) -> list[Problem]:
    """A stop for each conflict the rules find in the file's rows, one per hit however many rows it blocks
    (checks don't stop a file): its day, the rows, the bookings and who decides it, in the order of the first row
    it blocks. `days`: each row's day (the file's own), so the problem is dated on the day its rows are on, and
    leaving that day out takes it away. `events` (event_id -> event, or the events) and `staff` name the programs
    and the people in words."""
    if violations is None or violations.empty:
        return []
    hard = violations[violations["severity"] == "conflict"]
    if hard.empty:
        return []
    by_id = events if isinstance(events, dict) else (
        {e["event_id"]: e for e in events.to_dict("records")} if events is not None and not events.empty else {})
    found: dict[str, tuple[dict, list[int]]] = {}
    for n, ids in enumerate(event_ids, start=1):
        if not ids:
            continue
        hit = hard[hard["event_ids"].apply(lambda e, i=set(ids): bool(i & set(e)))]
        for v in hit.to_dict("records"):
            key = str(v.get("key") or "") or f"{v['rule_id']}|{v['message']}"
            found.setdefault(key, (v, []))[1].append(n)
    out = []
    from .. import rulesettings
    for key, (v, rows) in found.items():
        on = {_as_day(days[n - 1]) for n in rows if days is not None and n - 1 < len(days)} - {None}
        day = next(iter(on)) if len(on) == 1 else _as_day(v.get("date"))
        what = hit_words(v, by_id, staff)
        depts = rulesettings.hit_departments(v, by_id, staff) if by_id else []
        out.append(Problem(STOP, f"{day_words(day)}: {what}" if day else what, rows[0] if len(rows) == 1 else None,
                           day=day, decider=decider_words(str(v.get("rule_id") or ""), depts), hit=key,
                           event_ids=list(v.get("event_ids") or []), rows=rows))
    return out


def _as_day(x) -> date | None:
    if x is None or (isinstance(x, float) and pd.isna(x)) or str(x).strip() == "":
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    try:
        return pd.Timestamp(str(x)).date()
    except (ValueError, TypeError):
        return None


def template_problems(rows: pd.DataFrame, template: list[str], required: list[str]) -> list[Problem]:
    out = []
    if list(rows.columns) != list(template):
        out.append(Problem(STOP, "The columns don't match the template, in order. Get a fresh template."))
    for col in required:
        if col in rows.columns:
            for n, v in enumerate(rows[col].tolist(), start=1):
                if v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == "":
                    out.append(Problem(STOP, f"“{col}” is empty.", n))
    return out


# ---------------------------------------------------------------------------
# Saving (real mode only)
# ---------------------------------------------------------------------------
def save(built: Built, meta: dict, folder: Path | None = None) -> tuple[Path, Path]:
    """Write the CSV and its manifest to data/raw/exports/ (git-ignored). Real mode only."""
    folder = Path(folder or (C.RAW_DIR / "exports"))
    folder.mkdir(parents=True, exist_ok=True)
    csv_path = folder / meta["file"]
    csv_path.write_bytes(built.csv_bytes())
    json_path = csv_path.with_suffix(".json")
    json_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return csv_path, json_path
