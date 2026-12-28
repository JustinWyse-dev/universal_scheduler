"""HandsOn Connect volunteer occurrences from the Equestrian session sheet (the pilot).

One occurrence per lesson, on the opportunity for its kind of lesson (private, group, equine assisted
learning), with how many volunteers it needs and its volunteer times. Named the way existing
occurrences are ("Leader; Sidewalker · Private lesson · J.W."): roles and initials, never a person.

- **Columns** come from HandsOn Connect's import template: the real one is kept privately
  (`data_private/salesforce/hoc_import_template.csv`); sample mode uses an invented one. Roundup fills
  every column it recognises by name; anything else is left blank and listed as a warning.
- **IDs** (opportunity, location, coordinator) are checked against existing occurrences, the reference.
- **Re-importing updates:** a lesson that already has an occurrence carries that occurrence's ID.
- **Leave a day out:** `build(..., leave_out=)` drops every lesson on those days before the checks run, so a
  conflict on a day left out goes with it; with no day left out the file is byte for byte what it was.
- **Draft only.** HandsOn Connect takes imported occurrences only on date-and-time-specific
  opportunities, and NAC uses recurring ones. Until the volunteer team and the Salesforce admin confirm
  how the two fit, this file is a draft for review, not for upload.

Roundup never imports sign-ups (Connections): volunteers sign themselves up in HandsOn Connect.
"""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from .. import config as C
from ..sources import equestrian
from .common import STOP, WARN, Built, Problem, conflict_problems, is_sf_id, template_problems

SAMPLE_TEMPLATE = C.SAMPLE_DIR / "hoc_import_template.csv"
PRIVATE_TEMPLATE = C.ROOT / "data_private" / "salesforce" / "hoc_import_template.csv"

# What Roundup can fill, and the template headings it recognises for each (case and spaces ignored).
FIELDS: dict[str, tuple[str, ...]] = {
    "occurrence_id": ("occurrence id", "id", "volunteer occurrence id"),
    "opportunity_id": ("opportunity id", "volunteer opportunity id", "volunteer opportunity", "opportunity"),
    "name": ("occurrence name", "name", "title"),
    "start_date": ("start date", "occurrence start date", "date"),
    "start_time": ("start time", "occurrence start time"),
    "end_date": ("end date", "occurrence end date"),
    "end_time": ("end time", "occurrence end time"),
    "needed": ("volunteers needed", "maximum attendance", "max volunteers", "needed"),
    "location_id": ("location id", "location"),
    "coordinator_id": ("coordinator id", "volunteer coordinator id", "coordinator"),
    "key": ("roundup key", "external id", "import id"),
}
REQUIRED = ("opportunity_id", "start_date", "start_time", "end_time", "needed")


def opportunities(mode: str) -> dict[str, str]:
    """Lesson kind -> opportunity name: NAC's own (kept privately) in real mode, the sample's otherwise."""
    if mode == "real" and C.HOC_OPPORTUNITIES_PRIVATE.exists():
        import json
        return json.loads(C.HOC_OPPORTUNITIES_PRIVATE.read_text(encoding="utf-8"))
    return dict(C.HOC_OPPORTUNITIES)


def _norm(text: str) -> str:
    return " ".join(str(text).replace("_", " ").replace("__c", "").lower().split())


def template_path(mode: str) -> Path:
    return SAMPLE_TEMPLATE if mode == "sample" else PRIVATE_TEMPLATE


def template_columns(mode: str) -> list[str] | None:
    path = template_path(mode)
    if not path.exists():
        return None
    with path.open(encoding="utf-8-sig", newline="") as f:
        return next(csv.reader(f), None)


def column_map(columns: list[str]) -> tuple[dict[str, str], list[str]]:
    """{our field: template column} and the template columns Roundup leaves blank."""
    out: dict[str, str] = {}
    for col in columns:
        n = _norm(col)
        for fld, names in FIELDS.items():
            if fld not in out and n in names:
                out[fld] = col
                break
    unknown = [c for c in columns if c not in out.values()]
    return out, unknown


def reference(occurrences: list[dict]) -> pd.DataFrame:
    """Each opportunity Roundup may add occurrences to, with its location and coordinator IDs, from
    the occurrences HandsOn Connect already has."""
    rows = [{"opportunity_id": o.get("Volunteer_Opportunity__c", ""),
             "opportunity": (o.get("Volunteer_Opportunity__r") or {}).get("Name", ""),
             "location_id": o.get("Location__c", ""), "coordinator_id": o.get("Volunteer_Coordinator__c", "")}
            for o in occurrences]
    df = pd.DataFrame(rows, columns=["opportunity_id", "opportunity", "location_id", "coordinator_id"])
    return df.drop_duplicates("opportunity_id").reset_index(drop=True)


def _existing(occurrences: list[dict]) -> dict[tuple[str, str], str]:
    """(opportunity id, local start "YYYY-MM-DD HH:MM", name) -> occurrence Id."""
    out = {}
    for o in occurrences:
        start = pd.Timestamp(o.get("Start_Date_Time__c"))
        if start.tzinfo is not None:
            start = start.tz_convert(C.TIMEZONE).tz_localize(None)
        out[(o.get("Volunteer_Opportunity__c", ""), f"{start:%Y-%m-%d %H:%M}", o.get("Name", ""))] = o["Id"]
    return out


def _roles(text: str) -> list[str]:
    return [r.strip() for r in str(text or "").split(";") if r.strip()]


def lessons(eq_rows: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    """Sheet lessons in the range that ask for volunteers (MOD lines and cancelled lessons left out)."""
    if eq_rows is None or eq_rows.empty:
        return pd.DataFrame(columns=list(eq_rows.columns) if eq_rows is not None else [])
    d = pd.to_datetime(eq_rows["date"]).dt.date
    rows = eq_rows[(d >= first) & (d <= last) & (eq_rows["kind"] != "mod") & (eq_rows["status"] != "cancelled")
                   & eq_rows["volunteer_roles"].astype(str).str.strip().ne("")]
    return rows.sort_values(["date", "start", "row"]).reset_index(drop=True)


def _leave(days) -> set[date]:
    """The days to leave out, as dates (dates or ISO strings)."""
    out = set()
    for d in days or ():
        try:
            out.add(d if isinstance(d, date) and not isinstance(d, datetime) else pd.Timestamp(str(d)).date())
        except (ValueError, TypeError):
            continue
    return out


def build(eq_rows: pd.DataFrame, occurrences: list[dict], first: date, last: date, columns: list[str] | None,
          violations: pd.DataFrame, sources: dict[str, str], opportunity_by_kind: dict[str, str] | None = None,
          leave_out=frozenset(), *, events=None, staff: pd.DataFrame | None = None) -> Built:
    """The file for the lessons from `first` to `last`. `leave_out`: days to leave out (the review's "Leave Dec 29
    out"), dropped before any check runs; the ones in the range are the file's `left_out`. `events` and `staff`
    only put the conflicts in words (common.conflict_problems)."""
    built = Built("hoc", "HandsOn Connect volunteer occurrences (Equestrian pilot)", pd.DataFrame(), sources,
                  draft=True, span=(first, last))
    skip = {d for d in _leave(leave_out) if first <= d <= last}
    built.left_out = sorted(skip)
    if columns is None:
        built.problems.append(Problem(STOP, "No HandsOn Connect import template yet. Ask the volunteer team for "
                                            "it and save it privately (see About the data)."))
        return built
    ref = reference(occurrences)
    if ref.empty:
        built.problems.append(Problem(STOP, "No existing HandsOn Connect occurrences to take the opportunity, "
                                            "location and coordinator IDs from. Roundup needs that reference."))
        return built
    by_name = {r["opportunity"]: r for r in ref.to_dict("records")}
    existing = _existing(occurrences)
    cols, unknown = column_map(columns)
    rows, ids, days = [], [], []
    found = lessons(eq_rows, first, last)
    if skip and not found.empty:
        found = found[~pd.to_datetime(found["date"]).dt.date.isin(skip)].reset_index(drop=True)
    for n, r in enumerate(found.to_dict("records"), start=1):
        roles = _roles(r["volunteer_roles"])
        opp_name = (opportunity_by_kind or C.HOC_OPPORTUNITIES).get(r["kind"], "")
        opp = by_name.get(opp_name)
        start_t, end_t = r.get("volunteer_start") or r["start"], r.get("volunteer_end") or r["end"]
        name = f"{'; '.join(roles)} · {r['title']}"
        if r["kind"] == "private" and not rider_ok(r["title"]):
            built.problems.append(Problem(STOP, "A private lesson's name holds more than the rider's initials. "
                                                "Ask the Roundup administrator to import the sheet again.", n))
        rec = {"opportunity_id": opp["opportunity_id"] if opp else "",
               "name": name, "start_date": str(r["date"])[:10], "start_time": start_t,
               "end_date": str(r["date"])[:10], "end_time": end_t, "needed": len(roles),
               "location_id": opp["location_id"] if opp else "", "coordinator_id": opp["coordinator_id"] if opp else "",
               "key": f"RU-EQ-{str(r['date'])[:10].replace('-', '')}-{str(start_t).replace(':', '')}-{r['row']}"}
        rec["occurrence_id"] = existing.get((rec["opportunity_id"], f"{rec['start_date']} {start_t}", name), "")
        if not opp:
            built.problems.append(Problem(STOP, f"No opportunity for “{r['kind']}” lessons in HandsOn Connect "
                                                "yet. Ask the Roundup administrator to add it.", n))
        for fld in ("opportunity_id", "location_id", "coordinator_id"):
            if rec[fld] and not is_sf_id(rec[fld]):
                built.problems.append(Problem(STOP, f"{fld.replace('_', ' ').capitalize()} isn't a Salesforce ID.", n))
        if str(end_t) <= str(start_t):
            built.problems.append(Problem(STOP, "The volunteer time ends before it starts.", n))
        rows.append(rec)
        ids.append([equestrian.row_event_id(r)])
        days.append(pd.Timestamp(str(r["date"])).date())
        built.titles.append(str(r["title"]))
    out = pd.DataFrame([{col: rec.get(fld, "") for fld, col in cols.items()} for rec in rows], columns=columns) \
        if rows else pd.DataFrame(columns=columns)
    for col in unknown:
        out[col] = ""
    built.rows = out[columns] if rows else pd.DataFrame(columns=columns)
    built.event_ids = ids
    built.problems += template_problems(built.rows, columns, [cols[f] for f in REQUIRED if f in cols])
    missing = [f for f in REQUIRED if f not in cols]
    if missing:
        built.problems.append(Problem(STOP, "The template has no column Roundup recognises for: "
                                            + ", ".join(m.replace("_", " ") for m in missing) + "."))
    if unknown:
        built.problems.append(Problem(WARN, "Left blank (Roundup doesn't know what goes there): "
                                            + ", ".join(unknown) + "."))
    built.problems += conflict_problems(ids, violations, days=days, events=events, staff=staff)
    updates = int((built.rows[cols["occurrence_id"]] != "").sum()) if rows and "occurrence_id" in cols else 0
    built.notes.append(f"{len(rows) - updates} new occurrences and {updates} that update existing ones "
                       "(matched by opportunity, start time and name).")
    if not rows:
        built.problems.append(Problem(STOP, "No lessons left in these dates ask for volunteers: put a day back "
                                            "to make the file." if skip else
                                            "No lessons in these dates ask for volunteers."))
    return built


def rider_ok(title: str) -> bool:
    """A private lesson names its rider by initials only ("Private lesson · J.W.") or is "open"."""
    from .common import INITIALS
    rider = str(title).rsplit("·", 1)[-1].strip() if "·" in str(title) else ""
    return rider in ("", "open") or bool(INITIALS.match(rider))
