"""Golden check: hash what the app shows, before and after a change that should change nothing.

    .\\.venv\\Scripts\\python.exe -m roundup.salesforce.golden record
    .\\.venv\\Scripts\\python.exe -m roundup.salesforce.golden check

Hashes the events, staff, resources, rule results, "needs attention" list and the two sheet
comparisons, in sample mode and (when this machine has one) the real snapshot. The hashes live in
data/raw/golden/ (git-ignored). Only row counts and match / differs are printed, never a row, so
the real snapshot stays private.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys

import pandas as pd

from .. import config as C
from .. import data, rules

GOLDEN_DIR = C.RAW_DIR / "golden"


def _cell(value):
    if isinstance(value, (set, frozenset)):
        return "|".join(sorted(str(v) for v in value))
    if isinstance(value, (list, tuple)):
        return "|".join(str(v) for v in value)
    return value


def frame_hash(df: pd.DataFrame | None) -> str:
    if df is None:
        return hashlib.sha256(b"none").hexdigest()
    flat = df.map(_cell) if not df.empty else df
    return hashlib.sha256(flat.to_csv(index=False).encode("utf-8")).hexdigest()


def fingerprint(mode: str) -> dict[str, dict]:
    # Sample mode: the committed sample on its own dates (not the copy moved to follow today), so a new week
    # never makes the check differ.
    snap = data.load_snapshot(mode, folder=C.SAMPLE_DIR if mode == "sample" else None)
    if snap.mode != mode:
        raise SystemExit(f"There is no {mode} snapshot on this machine.")
    parts = {
        "events": snap.events, "staff": snap.staff, "resources": snap.resources,
        "violations": rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window),
        "needs_attention": rules.needs_attention(snap.events, snap.ski_sync),
        "ski_sync": snap.ski_sync, "eq_sync": snap.eq_sync,
    }
    return {name: {"rows": int(len(df)), "sha256": frame_hash(df)} for name, df in parts.items()}


def _modes() -> list[str]:
    modes = ["sample"]
    if data.resolve_mode("real") == "real":
        modes.append("real")
    return modes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["record", "check"])
    args = ap.parse_args(argv)
    if data.resolve_mode("real") == "real" and not C.RAW_DIR.is_dir():
        return 1
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    ok = True
    for mode in _modes():
        path = GOLDEN_DIR / f"{mode}.json"
        now = fingerprint(mode)
        if args.action == "record":
            path.write_text(json.dumps(now, indent=2), encoding="utf-8")
            print(f"{mode}: recorded " + ", ".join(f"{k} {v['rows']}" for k, v in now.items()))
            continue
        if not path.exists():
            print(f"{mode}: nothing recorded yet; run 'record' first")
            ok = False
            continue
        before = json.loads(path.read_text(encoding="utf-8"))
        for name, cur in now.items():
            old = before.get(name, {})
            same = old.get("sha256") == cur["sha256"]
            ok &= same
            print(f"{mode} {name}: {'matches' if same else 'DIFFERS'} ({old.get('rows', '?')} -> {cur['rows']} rows)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
