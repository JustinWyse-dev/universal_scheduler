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

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski-volunteers "C:\\path\\FOH.xlsx"
    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski-ce "C:\\path\\CE sign-ups.xlsx"

The Ski & Snowboard volunteer sheets (front and back of house) and the CE training sign-up sheet are
kept as counts only: how many spots each shift or training has and how many are filled. Names are
dropped before anything is written (roundup/sources/ski_extra.py). Importing the volunteer sheet again
replaces the rows for the dates it covers and keeps the others, so the front-of-house and
back-of-house files can be imported one after the other.

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule bigpicture "C:\\path\\Big Picture Scheduling - 2027 Calendar.xlsx"

The Big Picture workbook (Groups & Military and Adventure's plan) is kept as groups, days, head counts
and lodge rooms only (roundup/sources/bigpicture.py), in data/raw/big_picture.csv.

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
from .sources import bigpicture, equestrian, ski, ski_extra


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["ski", "equestrian", "ski-volunteers", "ski-ce", "bigpicture"],
                    help="which program's schedule this is")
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
    if args.kind in ("ski-volunteers", "ski-ce"):
        import_ski_extra(args.kind, src, raw)
        return
    if args.kind == "bigpicture":
        import_big_picture(src, raw)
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


def import_big_picture(src: Path, raw: Path) -> None:
    rows = bigpicture.parse_workbook(src)
    if rows.empty:
        sys.exit("Found no groups. A sheet needs either a heading row with Group and Date (or Arrive), or a row "
                 "of dates across the top with group names under them. Send a copy to adjust the reader.")
    out = raw / C.BIG_PICTURE_FILE
    rows.to_csv(out, index=False, encoding="utf-8")
    over = rows[rows["kind"] == "overnight"]
    print(f"Wrote {out} ({len(rows)} group stays: {len(over)} overnight, {len(rows) - len(over)} day; "
          f"{rows['first_day'].min()} to {rows['last_day'].max()}).")
    print("  Kept: group names, days, head counts and lodge rooms. Nothing else from the workbook.")


def import_ski_extra(kind: str, src: Path, raw: Path) -> None:
    rows = ski_extra.import_file("volunteers" if kind == "ski-volunteers" else "ce", src)
    if rows.empty:
        need = ("date, area, shift, role, and needed/filled (or one name per row)" if kind == "ski-volunteers"
                else "date, title, start, end, and capacity/signed_up (or one name per row)")
        sys.exit(f"Found no rows. The sheet needs a header row with: {need}.")
    out = raw / (C.SKI_VOLUNTEERS_FILE if kind == "ski-volunteers" else C.SKI_CE_FILE)
    if kind == "ski-volunteers" and out.exists():  # keep other dates (front and back of house come separately)
        old = ski_extra.clean_volunteers(pd.read_csv(out, dtype=str, keep_default_na=False))
        keep = old[~(old["date"].isin(set(rows["date"])) & old["area"].isin(set(rows["area"])))]
        rows = pd.concat([keep, rows], ignore_index=True).sort_values(["date", "area", "shift", "role"])
    rows.to_csv(out, index=False, encoding="utf-8")
    if kind == "ski-volunteers":
        print(f"Wrote {out} ({len(rows)} shifts, {rows['date'].min()} to {rows['date'].max()}; "
              f"{int(rows['filled'].sum())} of {int(rows['needed'].sum())} spots filled). No names were kept.")
    else:
        print(f"Wrote {out} ({len(rows)} trainings, {rows['date'].min()} to {rows['date'].max()}). No names were kept.")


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
