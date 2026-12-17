"""Optional manual drops: CSV/XLSX files in data/raw/manual/.

Each file is matched against config.MANUAL_SOURCES by filename pattern; the
mapping says which columns hold the title, date and times, and which
department, event type and status to use. Unmatched files are listed on the
About the data page and otherwise ignored.
"""
from __future__ import annotations

import fnmatch
from pathlib import Path

import pandas as pd

from .. import config as C
from .common import clean_subject, parse_clock, program_codes_from_names

PATTERNS = ("*.csv", "*.xlsx", "*.xls")
HANDSON = "*handson*"  # the HandsOn Connect volunteer-shift export's pattern in config.MANUAL_SOURCES


def _read_any(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    try:
        return pd.read_excel(path, dtype=str).fillna("")
    except ImportError:
        raise RuntimeError("Reading Excel files needs openpyxl: pip install openpyxl")


def mapping_for(name: str) -> dict | None:
    for pattern, mapping in C.MANUAL_SOURCES.items():
        if fnmatch.fnmatch(name.lower(), pattern.lower()):
            return mapping
    return None


def _files(folder: Path) -> list[Path]:
    folder = Path(folder)
    return sorted({p for pat in PATTERNS for p in folder.glob(pat)}) if folder.exists() else []


def drop_files(folder: Path, pattern: str) -> list[Path]:
    """The files in a drop folder that one MANUAL_SOURCES pattern picks up (HANDSON: the HandsOn Connect
    export). Only names and times are looked at here; load() reads them."""
    return [p for p in _files(folder) if fnmatch.fnmatch(p.name.lower(), pattern.lower())]


def calendar_name(path: Path) -> str:
    """The calendar a drop file's events are on ("Manual: <file name>")."""
    return f"Manual: {Path(path).name}"


def load(folder: Path) -> tuple[pd.DataFrame, list[str]]:
    """Return (events, messages about skipped files)."""
    folder = Path(folder)
    rows, messages = [], []
    if not folder.exists():
        return pd.DataFrame(), messages
    for path in _files(folder):
        mapping = mapping_for(path.name)
        if not mapping:
            messages.append(f"{path.name}: no mapping in MANUAL_SOURCES, skipped.")
            continue
        try:
            df = _read_any(path)
        except Exception as exc:  # noqa: BLE001 - report any read problem on About the data
            messages.append(f"{path.name}: couldn't read ({exc}).")
            continue
        missing = [mapping[k] for k in ("title", "date") if mapping.get(k) not in df.columns]
        if missing:
            messages.append(f"{path.name}: missing column(s) {', '.join(missing)}, skipped.")
            continue
        for i, r in enumerate(df.to_dict("records")):
            day = pd.to_datetime(r.get(mapping["date"]), errors="coerce")
            if pd.isna(day):
                continue
            st = parse_clock(str(r.get(mapping.get("start_time", ""), "")))
            et = parse_clock(str(r.get(mapping.get("end_time", ""), "")))
            all_day = st is None or et is None
            start = day.normalize() + (pd.Timedelta(hours=st.hour, minutes=st.minute) if st else pd.Timedelta(0))
            end = (day.normalize() + pd.Timedelta(hours=et.hour, minutes=et.minute)) if et else start + pd.Timedelta(days=1)
            title = clean_subject(str(r.get(mapping["title"], ""))) or path.stem
            codes = program_codes_from_names(title)
            rows.append({
                "event_id": f"manual:{path.stem}:{i}", "source": "manual", "source_id": f"{path.name}#{i + 2}",
                "web_link": "", "title": title, "department": mapping.get("department", C.UNASSIGNED),
                "event_type": mapping.get("event_type", "meeting"), "program_code": "/".join(codes),
                "program": ", ".join(C.PROGRAMS[c]["name"] for c in codes),
                "start": start, "end": end, "all_day": all_day, "status": mapping.get("status", "confirmed"),
                "parse_confidence": "medium", "calendar": calendar_name(path), "rooms": [], "vehicles": [],
                "equipment": [], "staff": [], "tags": [],
            })
    return pd.DataFrame(rows), messages
