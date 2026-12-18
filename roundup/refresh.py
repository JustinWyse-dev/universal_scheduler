"""Build the data/raw snapshot from /refresh-data staging files.

    .\\.venv\\Scripts\\python.exe -m roundup.refresh --start 2026-11-30 --end 2027-01-04

Reads data/raw/staging/outlook/<calendar>/*.jsonl and
data/raw/staging/metabase/<name>*.json, cleans everything a second time,
writes the snapshot CSVs plus refreshed_at.txt, then deletes staging (unless
--keep-staging). Last it works the rules out once and keeps them beside the CSVs
(rule_results.json, roundup/rulecache.py), so the app's first page only reads
them. It never calls a connector.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import config as C
from .sources import metabase, outlook
from .sources.common import (EMAIL_RE, clean_location, clean_notes, clean_person_name, clean_subject,
                             is_org_address)

METABASE_FILES = {
    "portal_offerings": (metabase.PORTAL_FILE, metabase.PORTAL_COLUMNS, ["id"]),
    "lodge": (metabase.LODGE_FILE, metabase.LODGE_COLUMNS, ["name", "resource_name", "b_25_start_date_c"]),
    "group_estimates": (metabase.GROUP_FILE, metabase.GROUP_COLUMNS, ["id"]),
    "group_history": (metabase.GROUP_HISTORY_FILE, metabase.GROUP_HISTORY_COLUMNS, ["id"]),
}
# Two years of past bookings change little from one refresh to the next: if this pull failed or was
# skipped, keep the last file rather than writing an empty one.
OPTIONAL = {"group_history"}


def clean_group_history(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Past group bookings, second pass: organizations only. Cancelled bookings and names that look
    like a private party (a family or household) are never written. Returns (rows kept, rows dropped)."""
    if df.empty:
        return df, 0
    stage = df["opp_stage"].astype(str) if "opp_stage" in df.columns else pd.Series("", index=df.index)
    name = df["group_name"].astype(str) if "group_name" in df.columns else pd.Series("", index=df.index)
    drop = stage.str.contains("cancel", case=False) | name.str.contains(metabase.PRIVATE_GROUP_RE)
    return df[~drop], int(drop.sum())


CLEANERS = {"group_history": clean_group_history}


def ensure_ignored(raw_dir: Path) -> None:
    """Refuse to write real data unless git ignores data/raw/."""
    if not (raw_dir / "x").is_relative_to(C.ROOT):
        return  # a folder outside the repo (ROUNDUP_DATA_DIR) can't be committed by accident
    probe = (raw_dir / "x").relative_to(C.ROOT).as_posix()
    try:
        res = subprocess.run(["git", "check-ignore", probe], cwd=C.ROOT, capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return
        if res.returncode == 1:
            sys.exit(f"Stopped: git does not ignore {probe}. Add data/raw/ to .gitignore first.")
    except FileNotFoundError:
        pass  # git not on PATH: fall back to reading .gitignore
    text = (C.ROOT / ".gitignore").read_text(encoding="utf-8") if (C.ROOT / ".gitignore").exists() else ""
    if "data/raw/" not in text:
        sys.exit("Stopped: .gitignore doesn't list data/raw/.")


def _clean_attendees(items) -> list[list[str]]:
    """NAC attendees only: partner and guest names/addresses are never written."""
    out = []
    for item in items or []:
        if not (isinstance(item, (list, tuple)) and len(item) >= 2):
            continue
        address = str(item[1]).strip()
        if EMAIL_RE.fullmatch(address) and is_org_address(address):
            out.append([clean_person_name(str(item[0])), address])
    return out


def build_outlook(staging: Path) -> pd.DataFrame:
    rows: dict[tuple[str, str], dict] = {}
    bad = 0
    for path in sorted((staging / "outlook").glob("*/*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            cal = str(e.get("cal") or path.parent.name).split("_")[0]
            # Another spelling of the same mailbox is the same calendar (pulled twice = one copy).
            cal = C.CALENDAR_ALIASES.get(cal, cal)
            key = (cal, str(e.get("id", "")))
            rows[key] = {
                "calendar": cal,
                "event_id": key[1],
                "subject": clean_subject(str(e.get("subject", ""))),
                "start": str(e.get("start", ""))[:19],
                "end": str(e.get("end", ""))[:19],
                "all_day": bool(e.get("all_day")),
                "location": clean_location(str(e.get("location", "") or "")),
                "attendees": json.dumps(_clean_attendees(e.get("attendees"))),
                "categories": json.dumps([str(c) for c in e.get("categories") or []]),
                "show_as": str(e.get("show_as", "")),
                "cancelled": bool(e.get("cancelled")),
                "notes": clean_notes(str(e.get("notes", "") or "")),
            }
    if bad:
        print(f"  skipped {bad} unreadable Outlook line(s)")
    df = pd.DataFrame(list(rows.values()), columns=outlook.SNAPSHOT_COLUMNS)
    return df.sort_values(["start", "calendar"]).reset_index(drop=True)


def _staged(staging: Path, name: str) -> list[Path]:
    return sorted((staging / "metabase").glob(f"{name}*.json"))


def build_metabase(staging: Path, name: str) -> pd.DataFrame:
    _, columns, key = METABASE_FILES[name]
    frames = []
    for path in _staged(staging, name):
        payload = json.loads(path.read_text(encoding="utf-8"))
        df = pd.DataFrame(payload.get("rows", []), columns=payload.get("columns", []))
        frames.append(df[[c for c in columns if c in df.columns]])  # whitelist only
    if not frames:
        return pd.DataFrame(columns=columns)
    df = pd.concat(frames, ignore_index=True)
    key = [k for k in key if k in df.columns]
    return df.drop_duplicates(subset=key, keep="last") if key else df


def write_metabase(staging: Path, raw: Path) -> None:
    """Write each Metabase snapshot file from staging, cleaned and whitelisted."""
    for name, (filename, _, _) in METABASE_FILES.items():
        if name in OPTIONAL and not _staged(staging, name):
            print(f"  {filename}: not pulled this time; kept the last one")
            continue
        df = build_metabase(staging, name)
        dropped = 0
        if name in CLEANERS:
            df, dropped = CLEANERS[name](df)
        df.to_csv(raw / filename, index=False, encoding="utf-8")
        print(f"  {filename}: {len(df)} rows" + (f" ({dropped} dropped: cancelled or private)" if dropped else ""))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True, help="first day of the window (YYYY-MM-DD)")
    ap.add_argument("--end", required=True, help="last day of the window (YYYY-MM-DD)")
    ap.add_argument("--raw-dir", default=str(C.RAW_DIR))
    ap.add_argument("--keep-staging", action="store_true", help="don't delete data/raw/staging afterwards")
    args = ap.parse_args(argv)

    raw = Path(args.raw_dir)
    staging = raw / "staging"
    ensure_ignored(raw)
    if not staging.exists():
        sys.exit(f"No staging folder at {staging}. Run /refresh-data first.")

    out = build_outlook(staging)
    out.to_csv(raw / outlook.SNAPSHOT_FILE, index=False, encoding="utf-8")
    print(f"  {outlook.SNAPSHOT_FILE}: {len(out)} events")
    write_metabase(staging, raw)
    stamp = datetime.now().astimezone().isoformat(timespec="minutes")
    (raw / "refreshed_at.txt").write_text(
        f"refreshed_at={stamp}\nwindow_start={args.start}\nwindow_end={args.end}\n", encoding="utf-8")
    print(f"  refreshed_at.txt: {stamp}")
    if not args.keep_staging:
        shutil.rmtree(staging)
        print("  staging deleted")
    save_rule_results(raw)


def save_rule_results(raw: Path) -> None:
    """Work the rules out once here and keep them beside the CSVs (roundup/rulecache.py), so the app's first
    page after a refresh only reads them. Skipped (the app then works them out itself) when the app reads
    another folder or reads Salesforce live; a failure never fails the refresh."""
    from . import data, rulecache
    from .salesforce import settings as sf_settings
    from .store import DB_FILE, Store
    if raw.resolve() != Path(C.RAW_DIR).resolve() or sf_settings.sf_mode("real") == "live":
        print(f"  {rulecache.RESULTS_FILE}: not saved (the app reads another folder, or Salesforce live)")
        return
    try:
        snap = data.load_snapshot("real")
        store = Store.open("real", raw) if (raw / DB_FILE).exists() else None
        print(f"  {rulecache.RESULTS_FILE}: {rulecache.save(snap, store, raw)} parts")
    except Exception as e:  # noqa: BLE001 - the snapshot is written; the app can work the rules out itself
        print(f"  {rulecache.RESULTS_FILE}: not saved ({type(e).__name__}); the app works the rules out itself")


if __name__ == "__main__":
    main()
