"""What every export shares: the checks, the manifest and where the files go.

Every file Roundup prepares goes the same way: a preview, a check, then a CSV (never Excel) and a
JSON manifest. The manifest says what the file is, when and by which role it was built, each source's
"as of", the row count, its SHA-256 and when it expires.

A file is refused when a source is older than `EXPORT_MAX_AGE_HOURS`, when the rules find a conflict
in its rows, or when a row fails the template. The page checks again right before the download.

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
from datetime import datetime, timedelta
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
    }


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


def conflict_problems(event_ids: list[list[str]], violations: pd.DataFrame) -> list[Problem]:
    """A stop for each row that the rules find a conflict in (checks don't stop a file)."""
    if violations is None or violations.empty:
        return []
    hard = violations[violations["severity"] == "conflict"]
    out = []
    for n, ids in enumerate(event_ids, start=1):
        if not ids:
            continue
        hit = hard[hard["event_ids"].apply(lambda e, i=set(ids): bool(i & set(e)))]
        for v in hit.to_dict("records"):
            out.append(Problem(STOP, f"Conflict: {v['message']} Fix it, or leave that day out.", n))
    return out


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
