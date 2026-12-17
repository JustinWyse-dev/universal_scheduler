"""How long Home takes in sample mode: the first view on a server that just started, and a view after a change.

    .\\.venv\\Scripts\\python.exe tests\\time_pages.py            (3 runs; prints each and the median)
    .\\.venv\\Scripts\\python.exe tests\\time_pages.py --runs 5

Each run is a fresh Python process, so imports and caches start cold, as on a server that just started. It
opens Home the way tests/test_pages.py does (Streamlit's AppTest), then a program manager saves one change
to Roundup's store (someone put on a lesson), then Home opens again. Streamlit itself is loaded before the
clock starts (a server has it loaded already). data/raw/ is pointed at an empty folder, so it never reads
real data. Not a test: pytest doesn't collect it.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = str(ROOT / "tests" / "apps" / "page_runner.py")


def _child() -> dict:
    empty = tempfile.mkdtemp(prefix="roundup-timing-")
    os.environ.update({"ROUNDUP_DATA_DIR": empty, "DATA_MODE": "sample", "SF_MODE": "",
                       "ROUNDUP_TEST_PAGE": "home"})
    sys.path.insert(0, str(ROOT))
    from streamlit.testing.v1 import AppTest  # a running server has Streamlit loaded already

    out: dict = {}
    at = AppTest.from_file(RUNNER, default_timeout=300)
    t = time.perf_counter()
    at.run()
    out["first_home"] = time.perf_counter() - t
    out["errors"] = [str(e.value)[:200] for e in at.exception]

    t = time.perf_counter()
    at.run()
    out["home_again"] = time.perf_counter() - t

    # One change, as a program manager would make it on Assignments: someone put on a lesson that day.
    from roundup import config as C
    from roundup import data, ui
    from roundup import store as rstore
    assert C.RAW_DIR == Path(empty), "timing must never read data/raw"
    db = rstore.shared_demo_store(day=data.mountain_today().isoformat())
    snap, _, _ = ui._load("sample", data.snapshot_stamp("sample"), data.mountain_today().isoformat())
    lessons = snap.events[(snap.events["event_type"] == "individual lesson") & (snap.events["status"] != "cancelled")]
    teachers = snap.staff[snap.staff["role"] == "instructor"]["staff_id"].tolist()
    event = lessons.iloc[len(lessons) // 2]
    who = next(s for s in teachers if s not in event["staff"])
    db.add("assignments", "Program manager", "Timing: someone put on a lesson", event_id=event["event_id"],
           kind="staff", value=who, status="published", created_by_role="Program manager")

    t = time.perf_counter()
    at.run()
    out["after_change"] = time.perf_counter() - t
    out["errors"] += [str(e.value)[:200] for e in at.exception]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.child:
        print(json.dumps(_child()))
        return
    results = []
    for i in range(args.runs):
        proc = subprocess.run([sys.executable, __file__, "--child"], cwd=ROOT, capture_output=True, text=True)
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
        if proc.returncode or not lines:
            sys.exit(f"Run {i + 1} failed:\n{proc.stderr[-2000:]}")
        r = json.loads(lines[-1])
        if r["errors"]:
            sys.exit(f"Run {i + 1}: the page had errors: {r['errors']}")
        results.append(r)
        print(f"run {i + 1}: first Home {r['first_home']:.2f} s · Home again {r['home_again']:.2f} s · "
              f"after a change {r['after_change']:.2f} s")
    med = {k: statistics.median(r[k] for r in results) for k in ("first_home", "home_again", "after_change")}
    print(f"median: first Home {med['first_home']:.2f} s · Home again {med['home_again']:.2f} s · "
          f"after a change {med['after_change']:.2f} s")


if __name__ == "__main__":
    main()
