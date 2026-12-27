"""The sample reads as invented: every organisation in it is "Sample ..." (the school district's schools end
"(sample)"), and nothing in data/sample says "demo". The availability requests the sample store plants are
named from their own first day, so a seed planted for a later week (the sample moved to follow today,
roundup/sampleshift.py) never calls February dates "January". Invented data only."""
from __future__ import annotations

import json
import re
from datetime import date

import pandas as pd
import pytest

from roundup import config as C
from roundup import rules, sample_data, sample_store

# Sample files that name groups, and the column that does.
GROUP_COLUMNS = {"group_history.csv": "group_name", "group_estimates.csv": "group_name",
                 "big_picture.csv": "group", "equestrian_schedule.csv": "group_name"}


def _invented(name: str) -> bool:
    return name.startswith("Sample ") or name.endswith(" (sample)")


def test_nothing_in_the_sample_says_demo():
    files = [p for p in sorted(C.SAMPLE_DIR.rglob("*")) if p.is_file() and p.suffix in {".csv", ".json", ".txt"}]
    assert files
    hits = [f"{p.relative_to(C.SAMPLE_DIR)}:{n}" for p in files
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"\bdemo\b", line, re.IGNORECASE)]
    assert hits == [], "'demo' in the sample (file:line)"


def test_every_organisation_the_sample_invents_is_named_sample(sample_snapshot):
    lists = (sample_data.GROUPS + sample_data.OVERNIGHT + sample_data.PAST_ONLY + sample_data.MORE_GROUPS
             + [sample_data.WEEK_B_GROUP])
    assert [name for name in lists if not name.startswith("Sample ")] == []
    # The classes and trainings the sample sells in Salesforce are invented too.
    offerings = set(pd.read_csv(C.SAMPLE_DIR / "portal_offerings.csv", dtype=str)["class_name"])
    assert {"Sample Adaptive Yoga", "Sample Family Winter Morning", "Sample XC Race Team Training"} <= offerings
    made_up = [n for n in offerings if not n.startswith(("Sample ", "CXL Sample "))]
    assert made_up and all(any(w in n for w in ("Ski", "Monoski", "Session 1")) for n in made_up), made_up
    found = {}
    for file, column in GROUP_COLUMNS.items():
        found[file] = {v for v in pd.read_csv(C.SAMPLE_DIR / file, dtype=str)[column].dropna() if v.strip()}
    fixture = json.loads((C.SAMPLE_DIR / "salesforce" / "group_estimates.json").read_text(encoding="utf-8"))
    found["salesforce/group_estimates.json"] = {
        r.get("_roundup_extra", {}).get("group_name") or "" for r in fixture["records"]} - {""}
    ev = sample_snapshot.events
    groups = ev[ev["event_type"].isin(["day group", "overnight group", "GF shift"])]
    found["groups on the schedule"] = {g for g in groups["group_name"] if g}
    assert all(found.values()), "each of these names groups"
    assert {k: sorted(n for n in v if not _invented(n)) for k, v in found.items()} == {k: [] for k in found}
    assert "Sample Youth League" in found["groups on the schedule"]


@pytest.mark.parametrize("week, season, month", [
    (None, "Winter", "January"),                # the committed seed: the week of Mon Dec 14, 2026
    (date(2027, 1, 11), "Winter", "February"),  # the sample moved to follow a today in the week of Jan 4, 2027
    (date(2027, 4, 12), "Spring", "May"),
])
def test_planted_availability_requests_are_named_from_their_first_day(sample_snapshot, week, season, month):
    s = sample_snapshot
    seed = sample_store.build_seed(s.events, s.staff, s.window, week=week)
    asks = seed["availability_requests"]
    assert [r["title"] for r in asks] == [
        f"{season} session availability", f"{month} volunteer availability", f"{month} ski availability"]
    for r in asks:
        first = date.fromisoformat(r["first_day"])
        assert f"{first:%B}" == month and rules.season_for(first) == season
    logged = [r["summary"] for r in seed["audit_log"] if r["table_name"] == "availability_requests"]
    assert logged == [f"Asked Recreation instructors for their {season.lower()} session availability",
                      f"Asked Ski & Snowboard instructors for their {month} availability"]
