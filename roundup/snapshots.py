"""Dated copies of the ski sheet and the ski bookings, kept so the Audit can say what changed between imports.

    <folder>/snapshots/<source>/<YYYYMMDD-HHMMSS>.csv

Each import of the ski sheet (`import_schedule ski`) and of the ski bookings (`import_schedule ski-bookings`)
writes one, then prunes the ones older than config.SNAPSHOT_KEEP_DAYS. Every file starts with the column
skischema.TAKEN_AT (when the copy was taken, Utah wall-clock time, the same on every row), then the source's own
columns, and nothing else: "ski" has skischema.SHEET_COLUMNS (initials and keys, never a participant's name) and
"ski_bookings" skischema.BOOKING_COLUMNS. A frame's other columns (event ids among them) are never written:
What changed matches two copies' rows on pkey, else skischema.DIFF_FALLBACK, never on an event id.

- `write(source, frame, taken_at, folder)`: one snapshot. Real data is written only where git ignores it
  (refresh.ensure_ignored); the sample's folder is never checked, and a folder outside the repository can't be
  committed by accident.
- `load(source, folder)`: [(taken_at, frame)], oldest first by the time inside each file, so a file named
  otherwise (the sample's 1.csv and 2.csv, which roundup/sampleshift.py makes for each sample world) sorts
  right. taken_at is a naive datetime (Utah time); the frame keeps TAKEN_AT as its first column.
- `prune(folder, keep_days)`: removes the copies older than that, by the time in their file names; a file whose
  name isn't a time is left alone.

Pure file work: config, skischema and pandas only (refresh is imported inside write, for real data).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from . import config as C
from . import skischema

FOLDER = "snapshots"
SOURCES = {"ski": skischema.SHEET_COLUMNS, "ski_bookings": skischema.BOOKING_COLUMNS}
_NAME = re.compile(r"^(\d{8}-\d{6})(?:-(\d+))?$")  # 20261207-070000, or 20261207-070000-2 for a second that second


def utah_now() -> datetime:
    """Wall-clock time in Utah (naive, to the second), whatever the machine's own time zone."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(C.TIMEZONE)).replace(tzinfo=None, microsecond=0)
    except Exception:  # noqa: BLE001 - no time zone database: the machine's clock
        return datetime.now().replace(microsecond=0)


def _when(value) -> datetime | None:
    """A time as written in a snapshot (ISO text, a datetime or a Timestamp) -> naive Utah time, or None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    if ts is pd.NaT:
        return None
    if ts.tzinfo is not None:
        ts = ts.tz_convert(C.TIMEZONE).tz_localize(None)
    return ts.to_pydatetime().replace(microsecond=0)


def _columns(source: str) -> list[str]:
    if source not in SOURCES:
        raise ValueError(f"No snapshots are kept of '{source}'.")
    return list(SOURCES[source])


def _within(path: Path, folder: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(Path(folder).resolve())
    except (OSError, ValueError):
        return False


def folder_of(source: str, folder) -> Path:
    _columns(source)
    return Path(folder) / FOLDER / source


def write(source: str, frame: pd.DataFrame, taken_at, folder) -> Path:
    """Write one snapshot of `source` taken at `taken_at` into <folder>/snapshots/<source>/ and return its path."""
    columns = _columns(source)
    when = _when(taken_at)
    if when is None:
        raise ValueError(f"'{taken_at}' isn't a time.")
    where = folder_of(source, folder)
    if not _within(where, C.SAMPLE_DIR):  # real data: only where git ignores it (sys.exit otherwise)
        from .refresh import ensure_ignored
        ensure_ignored(where)
    where.mkdir(parents=True, exist_ok=True)
    out = (frame if frame is not None else pd.DataFrame()).reindex(columns=columns).fillna("").astype(str)
    out.insert(0, skischema.TAKEN_AT, when.isoformat(timespec="seconds"))
    stem = f"{when:%Y%m%d-%H%M%S}"
    path, n = where / f"{stem}.csv", 1
    while path.exists():  # two imports in one second: keep both
        n += 1
        path = where / f"{stem}-{n}.csv"
    out.to_csv(path, index=False, encoding="utf-8")
    return path


def _name_time(path: Path) -> datetime | None:
    m = _NAME.match(path.stem)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def load(source: str, folder) -> list[tuple[datetime, pd.DataFrame]]:
    """Every snapshot of `source` in `folder`, oldest first: (when it was taken, its rows). A file from before a
    column existed reads that column as ""; one whose time can't be read (inside it or in its name) is skipped."""
    columns = [skischema.TAKEN_AT, *_columns(source)]
    where = folder_of(source, folder)
    if not where.is_dir():
        return []
    found = []
    for path in where.glob("*.csv"):
        try:
            frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        except (OSError, ValueError, pd.errors.ParserError):
            continue
        inside = frame[skischema.TAKEN_AT].iloc[0] if skischema.TAKEN_AT in frame and len(frame) else None
        when = _when(inside) or _name_time(path)
        if when is None:
            continue
        found.append((when, _written_order(path), frame.reindex(columns=columns, fill_value="")))
    found.sort(key=lambda t: (t[0], t[1]))
    return [(when, frame) for when, _, frame in found]


def _written_order(path: Path) -> tuple[int, str]:
    """Two copies taken in one second: the one written first (no number) before 20261207-070000-2 and on."""
    m = _NAME.match(path.stem)
    return (int(m.group(2)) if m and m.group(2) else 1), path.name


def prune(folder, keep_days: int | None = None, now: datetime | None = None) -> int:
    """Remove every source's snapshots taken more than `keep_days` days before `now` (Utah time), going by the
    time in each file's name; a file named otherwise stays. Returns how many were removed."""
    keep = C.SNAPSHOT_KEEP_DAYS if keep_days is None else keep_days
    cutoff = (now or utah_now()) - timedelta(days=keep)
    removed = 0
    for source in SOURCES:
        where = folder_of(source, folder)
        if not where.is_dir():
            continue
        for path in where.glob("*.csv"):
            when = _name_time(path)
            if when is not None and when < cutoff:
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
    return removed
