"""Import a program's own schedule file into the real snapshot (data/raw/).

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski "C:\\path\\26-27 SCHEDULE.xlsx"

The Ski & Snowboard workbook is cleaned at import (participants become
initials; equipment, support notes and group rosters are dropped) and only
the cleaned rows are written, to data/raw/ski_schedule.csv. The original
workbook is not copied. The app picks the new file up automatically, and the
import ends with a line on how the sheet lines up with the Salesforce bookings
already in data/raw/ (roundup/skisync.py). Import again whenever the sheet
changes: instructors come from it, and it is only as fresh as the last import.
Each import also keeps a dated copy of the cleaned rows in data/raw/snapshots/ski/
(roundup/snapshots.py, for what changed between imports; copies older than
SNAPSHOT_KEEP_DAYS are deleted).

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski-checkoffs "C:\\path\\Check-offs.xlsx"
    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski-coverage "C:\\path\\Lesson coverage.xlsx"

The ski team's check-off sheet and lesson coverage sheet (roundup/sources/ski_checkoffs.py and
ski_coverage.py): names are matched to the staff list in data/raw/ in memory and only staff ids are
written, to data/raw/ski_checkoffs.csv and data/raw/ski_coverage.csv. A coverage request's reason and a
manager's initials are never read. Names that match nobody are counted, never printed.

    .\\.venv\\Scripts\\python.exe -m roundup.import_schedule ski-bookings "C:\\path\\Ski and Snowboard daily log.xlsx"

Salesforce's "Ski and Snowboard daily log" report, exported to Excel, read through the mapping's
[ski_bookings] columns (roundup/salesforce/ski_bookings.py; --mapping names another mapping file). Only
those columns are read; a participant's name becomes initials and a key in memory. Written to
data/raw/ski_bookings.csv, with a dated copy in data/raw/snapshots/ski_bookings/. Nothing is imported
while lesson-by-lesson matching (ROUNDUP_SKI_AUDIT_PARTICIPANTS, with its key ROUNDUP_MATCH_KEY) is off.

Every import prints counts only: never a name, initials or a number from a cell.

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
import warnings
from pathlib import Path

import pandas as pd

from . import config as C
from . import skischema, snapshots
from .refresh import ensure_ignored
from .sources import bigpicture, equestrian, ski, ski_extra

KINDS = ["ski", "equestrian", "ski-volunteers", "ski-ce", "bigpicture", "ski-checkoffs", "ski-coverage",
         "ski-bookings"]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=KINDS,
                    help="which program's schedule this is: ski (the ski sheet), equestrian, ski-volunteers, "
                         "ski-ce, bigpicture, ski-checkoffs (the ski check-off sheet), ski-coverage (the ski lesson "
                         "coverage sheet) or ski-bookings (Salesforce's Ski and Snowboard daily log)")
    ap.add_argument("path", help="the schedule file")
    ap.add_argument("--raw-dir", default=str(C.RAW_DIR))
    ap.add_argument("--mapping", default=None,
                    help="ski-bookings only: the mapping file with the report's [ski_bookings] columns (default: "
                         "data_private/salesforce/mapping.toml, else the committed example)")
    args = ap.parse_args(argv)
    # openpyxl's warnings can name a tab ("Print area cannot be set to ..."), and a tab can be named for a person.
    warnings.filterwarnings("ignore", module="openpyxl")

    src = Path(args.path)
    if not src.exists():
        sys.exit(f"No file at {src}")
    raw = Path(args.raw_dir)
    ensure_ignored(raw)
    if args.kind == "ski-bookings":  # read before anything is written: with matching off, nothing is
        import_ski_bookings(src, raw, args.mapping)
        return
    if args.kind in ("ski-checkoffs", "ski-coverage"):
        import_ski_document(args.kind, src, raw)
        return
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
    print(f"Wrote {out} ({_plural(len(rows), 'row')}, {_plural(days, 'day')}: {rows['date'].min()} to "
          f"{rows['date'].max()}).")
    print("  " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    unstaffed = int(rows["notes"].str.contains("NOT STAFFED", na=False).sum())
    if unstaffed:
        print(f"  {unstaffed} lesson{' has' if unstaffed == 1 else 's have'} no instructor yet.")
    below = int((rows["below_grid"] == "1").sum())
    if below:
        print(f"  {below} line{'s are' if below != 1 else ' is'} under a day's grid: kept as cancelled, "
              "never as a lesson that needs an instructor.")
    keep_copy("ski", rows, raw)
    if raw.resolve() == C.RAW_DIR.resolve():
        check = salesforce_check()
        if check:
            print("  " + check)


def keep_copy(source: str, rows: pd.DataFrame, raw: Path) -> None:
    """A dated copy of what was just imported (roundup/snapshots.py), and old copies pruned."""
    snapshots.write(source, rows, snapshots.utah_now(), raw)
    gone = snapshots.prune(raw)
    kept = len(list(snapshots.folder_of(source, raw).glob("*.csv")))
    print(f"  Kept a dated copy for what changed ({kept} cop{'ies' if kept != 1 else 'y'} on file"
          + (f", {gone} older one{'s' if gone != 1 else ''} deleted" if gone else "") + ").")


def staff_list(raw: Path) -> pd.DataFrame:
    """The staff list names on a ski document are matched against: the real snapshot's in data/raw/ (none for
    another folder, or before the first /refresh-data)."""
    from . import data  # here, not at the top: a plain import shouldn't need the whole snapshot

    if raw.resolve() != C.RAW_DIR.resolve() or not (C.RAW_DIR / data.SNAPSHOT_FILE).exists():
        return pd.DataFrame(columns=["staff_id", "name"])
    return data.load_snapshot("real").staff


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def import_ski_document(kind: str, src: Path, raw: Path) -> None:
    """The ski team's check-off sheet or lesson coverage sheet: matched to the staff list, written as staff
    ids (roundup/sources/ski_checkoffs.py, ski_coverage.py). Counts only are printed."""
    staff = staff_list(raw)
    if staff is None or staff.empty:
        sys.exit("No staff list to match names against yet: run /refresh-data first, then import again. "
                 "Nothing was imported.")
    if kind == "ski-checkoffs":
        from .sources import ski_checkoffs as reader  # here: the reader is only needed for this import
        columns, name = skischema.CHECKOFF_COLUMNS, C.SKI_CHECKOFFS_FILE
    else:
        from .sources import ski_coverage as reader
        columns, name = skischema.COVERAGE_COLUMNS, C.SKI_COVERAGE_FILE
    frame, unmatched = reader.parse_workbook(src, staff)
    frame = frame.reindex(columns=list(columns)).fillna("").astype(str)
    if frame.empty:
        what = "check-offs" if kind == "ski-checkoffs" else "requests"
        sys.exit(f"Found no {what}: nothing was written, and the last copy stays. Send a copy of the sheet to "
                 "adjust the reader.")
    raw.mkdir(parents=True, exist_ok=True)
    out = raw / name
    frame.to_csv(out, index=False, encoding="utf-8")
    if kind == "ski-checkoffs":
        people = frame["staff_id"].nunique()
        new = frame.loc[frame["new_hire"] == "1", "staff_id"].nunique()
        print(f"Wrote {out} ({_plural(len(frame), 'check-off')} for {_plural(people, 'person', 'people')}; "
              f"{_plural(new, 'new hire')}).")
    else:
        by = frame["state"].value_counts().to_dict()
        print(f"Wrote {out} ({_plural(len(frame), 'request')}: {by.get('open', 0)} open, {by.get('pending', 0)} "
              f"pending, {by.get('approved', 0)} approved).")
    unmatched = int(unmatched or 0)
    if unmatched:
        print(f"  {_plural(unmatched, 'name')} matched nobody on the staff list and {'was' if unmatched == 1 else 'were'} "
              "left out: the Roundup administrator can link them.")
    print("  Kept: staff ids only. No names, reasons or initials.")


def import_ski_bookings(src: Path, raw: Path, mapping: str | None = None) -> None:
    """Salesforce's "Ski and Snowboard daily log" export, through the mapping's [ski_bookings] columns
    (roundup/salesforce/ski_bookings.py). Nothing is read or written while lesson-by-lesson matching is off."""
    from .salesforce import ski_bookings  # rule 9: Salesforce's ski bookings are read there only
    from .salesforce.mapping import MappingError

    try:
        rows = ski_bookings.import_xlsx(src, Path(mapping) if mapping else None)
    except ski_bookings.MatchingOff as exc:
        sys.exit(str(exc))
    except MappingError as exc:
        sys.exit(f"Nothing was imported: {exc}")
    if rows.empty:
        sys.exit("Found no bookings: nothing was written, and the last copy stays. Check the mapping's "
                 "[ski_bookings] columns against the report.")
    raw.mkdir(parents=True, exist_ok=True)
    out = raw / C.SKI_BOOKINGS_FILE
    rows.to_csv(out, index=False, encoding="utf-8")
    print(f"Wrote {out} ({ski_bookings.counts(rows)}).")
    keep_copy("ski_bookings", rows, raw)
    print("  Kept: days, times, sections, statuses, initials and keys. No names.")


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
