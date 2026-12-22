"""Shared test helpers. Tests use invented data only, never data/raw/."""
from __future__ import annotations

import os
import sys
from itertools import count
from pathlib import Path

import pandas as pd
import pytest

# Tests read the committed sample on its own dates (Dec 2026), not the world built around today from its two
# weeks (roundup/sampleshift.py; tests/test_sampleshift.py turns it on where it needs it). Set before roundup
# loads, and forced: a shell left with the setting on from trying the app would otherwise test the world.
os.environ["ROUNDUP_SAMPLE_FOLLOWS_TODAY"] = "0"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from roundup.schema import normalize_events, normalize_resources, normalize_staff  # noqa: E402

_ids = count(1)

# Wed Dec 9 2026 (Winter: 2 programs per block), Sat Dec 12, Mon Dec 7.
WED = "2026-12-09"
SAT = "2026-12-12"
MON = "2026-12-07"


def ev(title="AR - Test Group", start=f"{WED} 12:45", end=f"{WED} 14:00", **kw) -> dict:
    """One event row with sensible defaults (a confirmed day group)."""
    code = kw.pop("code", title.split(" - ")[0] if " - " in title else "")
    row = {
        "event_id": kw.pop("event_id", f"e{next(_ids)}"), "source": "outlook", "title": title,
        "department": "Recreation", "event_type": "day group", "program_code": code,
        "start": start, "end": end, "all_day": False, "buffer_before_min": 0, "buffer_after_min": 0,
        "location": "The Ranch", "rooms": [], "vehicles": [], "equipment": [], "staff": [],
        "group_name": title.split(" - ", 1)[1] if " - " in title else "", "status": "confirmed",
        "parse_confidence": "high", "notes": "",
    }
    row.update(kw)
    return row


def events(*rows: dict) -> pd.DataFrame:
    return normalize_events(pd.DataFrame(list(rows)))


def person(staff_id, role="instructor", hourly=True, max_hours=41, name=None, department="Recreation") -> dict:
    return {"staff_id": staff_id, "name": name or staff_id.title(), "email": f"{staff_id}@example.org",
            "department": department, "role": role, "roles_seen": [role], "hourly": hourly,
            "max_weekly_hours": max_hours}


def staff_df(*rows: dict) -> pd.DataFrame:
    return normalize_staff(pd.DataFrame(list(rows)))


def resources_df(*rows: tuple) -> pd.DataFrame:
    return normalize_resources(pd.DataFrame(
        [{"resource_id": rid, "name": name, "resource_type": kind, "location": "", "source": "events"}
         for rid, name, kind in rows]))


@pytest.fixture(scope="session")
def sample_snapshot():
    from roundup import data
    return data.load_snapshot("sample")


def _forget_demo_stores():
    # A page test's run may load Roundup's modules afresh (roundup/code_reload.py), so the demo store
    # can live in a newer copy of roundup.store than the one imported here: clear every copy.
    import sys

    from roundup import store
    for mod in {id(m): m for m in (store, sys.modules.get("roundup.store")) if m is not None}.values():
        mod.forget_demo_stores()


@pytest.fixture(autouse=True)
def _fresh_demo_store():
    """The demo store is shared by every session on a server (roundup/store.py): each test starts
    from the invented seed, so no test sees another's changes."""
    _forget_demo_stores()
    yield
    _forget_demo_stores()
