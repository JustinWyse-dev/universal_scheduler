"""Import a program's own schedule file into the real snapshot (data/raw/).

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski "C:\\path\\26-27 SCHEDULE.xlsx"

The Ski & Snowboard workbook is cleaned at import (participants become
initials; equipment, support notes and group rosters are dropped) and only
the cleaned rows are written, to data/raw/ski_schedule.csv. The original
workbook is not copied. The app picks the new file up automatically, and the
import ends with a line on how the sheet lines up with the Salesforce bookings
already in data/raw/ (roundup/skisync.py). Import again whenever the sheet
changes: instructors come from it, and it is only as fresh as the last import.

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule equestrian "C:\\path\\Winter 1.xlsx"

The Equestrian session sheet (one tab per week) is cleaned the same way:
riders become initials, groups are counted, and volunteer names, both notes
columns and support notes are dropped. Only the cleaned rows are written, to
data/raw/equestrian_schedule.csv. The import ends with how the sheet lines up
with the Equestrian Outlook calendar already in data/raw/.

The SLC School District schedule is a hand-maintained CSV, so it needs no
import: edit data/raw/school_district.csv directly (columns in README).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from . import config as C
from .refresh import ensure_ignored
from .sources import equestrian, ski


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["ski", "equestrian"], help="which program's schedule this is")
    ap.add_argument("path", help="the schedule file")
    ap.add_argument("--raw-dir", default=str(C.RAW_DIR))
    args = ap.parse_args(argv)

    src = Path(args.path)
    if not src.exists():
        sys.exit(f"No file at {src}")
    raw = Path(args.raw_dir)
    ensure_ignored(raw)
    raw.mkdir(parents=True, exist_ok=True)
    if args.kind == "equestrian":
        import_equestrian(src, raw)
        return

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


def import_equestrian(src: Path, raw: Path) -> None:
    rows = equestrian.parse_workbook(src, C.MASK_PARTICIPANT_NAMES)
    if rows.empty:
        sys.exit("Found no week tabs (a tab needs a weekday, then a date in column A, then lesson rows "
                 "starting P, G, GRP or EAL).")
    out = raw / C.EQUESTRIAN_SCHEDULE_FILE
    rows.to_csv(out, index=False, encoding="utf-8")
    lessons = rows[rows["kind"] != "mod"]
    print(f"Wrote {out} ({len(lessons)} lessons, {lessons['date'].nunique()} days: "
          f"{rows['date'].min()} to {rows['date'].max()}).")
    names = {"private": "private lessons", "group lesson": "group lessons", "group": "groups", "eal": "EAL sessions"}
    counts = lessons["kind"].value_counts().to_dict()
    print("  " + ", ".join(f"{names.get(k, k)}: {v}" for k, v in sorted(counts.items())))
    roles = [r for v in lessons["volunteer_roles"] for r in str(v).split("; ") if r]
    filled = pd.to_numeric(lessons["volunteers_filled"], errors="coerce").fillna(0).sum()
    print(f"  Volunteer spots: {len(roles)} ({int(filled)} filled).")
    no_time = int((lessons["start"] == "").sum())
    if no_time:
        print(f"  {no_time} line{' has' if no_time == 1 else 's have'} no time and won't show on the calendar.")
    if raw.resolve() == C.RAW_DIR.resolve():
        print("  " + outlook_check())


def outlook_check() -> str:
    """One line on how the sheet lines up with the Equestrian Outlook calendar already in data/raw/."""
    from . import data  # here, not at the top: a plain import shouldn't need the whole snapshot

    if not (C.RAW_DIR / data.SNAPSHOT_FILE).exists():
        return "No Outlook snapshot yet: run /refresh-data to compare the sheet with the Equestrian calendar."
    sync = data.load_snapshot("real").eq_sync
    if sync.empty:
        return "The Equestrian Outlook calendar has nothing on the days this sheet covers."
    c = sync["status"].value_counts().to_dict()
    return (f"Against the Equestrian Outlook calendar: {c.get('same', 0)} match, {c.get('times differ', 0)} "
            f"with different times, {c.get('only in Outlook', 0)} only in Outlook, "
            f"{c.get('only on the sheet', 0)} groups only on the sheet.")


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
