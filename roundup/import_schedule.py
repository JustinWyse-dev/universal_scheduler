"""Import a program's own schedule file into the real snapshot (data/raw/).

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski "C:\\path\\26-27 SCHEDULE.xlsx"

The Ski & Snowboard workbook is cleaned at import (participants become
initials; equipment, support notes and group rosters are dropped) and only
the cleaned rows are written, to data/raw/ski_schedule.csv. The original
workbook is not copied. The app picks the new file up automatically.

The SLC School District schedule is a hand-maintained CSV, so it needs no
import: edit data/raw/school_district.csv directly (columns in README).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import config as C
from .refresh import ensure_ignored
from .sources import ski


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["ski"], help="which program's schedule this is")
    ap.add_argument("path", help="the schedule file")
    ap.add_argument("--raw-dir", default=str(C.RAW_DIR))
    args = ap.parse_args(argv)

    src = Path(args.path)
    if not src.exists():
        sys.exit(f"No file at {src}")
    raw = Path(args.raw_dir)
    ensure_ignored(raw)
    raw.mkdir(parents=True, exist_ok=True)

    rows = ski.parse_workbook(src, C.MASK_PARTICIPANT_NAMES)
    if rows.empty:
        sys.exit("Found no day sheets (a sheet needs the weekday and date at the top and an INSTRUCTOR row).")
    out = raw / C.SKI_SCHEDULE_FILE
    rows.to_csv(out, index=False, encoding="utf-8")
    days = rows["date"].nunique()
    counts = rows["kind"].value_counts().to_dict()
    print(f"Wrote {out} ({len(rows)} rows, {days} days: {rows['date'].min()} to {rows['date'].max()}).")
    print("  " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    unstaffed = rows["notes"].str.contains("NOT STAFFED", na=False).sum()
    if unstaffed:
        print(f"  {unstaffed} lesson(s) have no instructor yet.")


if __name__ == "__main__":
    main()
