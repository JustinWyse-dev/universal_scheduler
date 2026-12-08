"""Import a program's own schedule file into the real snapshot (data/raw/).

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski "C:\\path\\26-27 SCHEDULE.xlsx"

The Ski & Snowboard workbook is cleaned at import (participants become
initials; equipment, support notes and group rosters are dropped) and only
the cleaned rows are written, to data/raw/ski_schedule.csv. The original
workbook is not copied. The app picks the new file up automatically, and the
import ends with a line on how the sheet lines up with the Salesforce bookings
already in data/raw/ (roundup/skisync.py). Import again whenever the sheet
changes: instructors come from it, and it is only as fresh as the last import.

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
    unstaffed = int(rows["notes"].str.contains("NOT STAFFED", na=False).sum())
    if unstaffed:
        print(f"  {unstaffed} lesson{' has' if unstaffed == 1 else 's have'} no instructor yet.")
    if raw.resolve() == C.RAW_DIR.resolve():
        check = salesforce_check()
        if check:
            print("  " + check)


def salesforce_check() -> str:
    """One line on how the sheet now lines up with the Salesforce bookings already in data/raw/."""
    from . import data, skisync  # here, not at the top: a plain import shouldn't need the whole snapshot

    if not (C.RAW_DIR / data.SNAPSHOT_FILE).exists():
        return "No Salesforce snapshot yet: run /refresh-data to compare the sheet with what is booked."
    sync = data.load_snapshot("real").ski_sync
    both = sync[sync["on_sheet"] & (sync["offerings"] > 0)] if not sync.empty else sync
    if both.empty:
        return "Salesforce has no ski lesson bookings on the days this sheet covers."
    levels = [skisync.compare(r)[0] for r in both.to_dict("records")]
    return (f"Against Salesforce, by half day: {levels.count('ok')} match, {levels.count('note')} where the sheet "
            f"has more, {levels.count('alert')} where Salesforce has bookings the sheet doesn't show.")


if __name__ == "__main__":
    main()
