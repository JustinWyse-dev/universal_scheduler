"""Phase 5: files a person checks and uploads. Invented data only; nothing is written outside tmp_path."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time

import pandas as pd

from roundup import config as C
from roundup.exports import change_requests as crq
from roundup.exports import common, gomeddo, hoc
from roundup.rules import violations_frame, Violation

NOW = datetime(2026, 12, 9, 12, 0)
TEMPLATE = ["Occurrence ID", "Volunteer Opportunity ID", "Occurrence Name", "Start Date", "Start Time", "End Date",
            "End Time", "Volunteers Needed", "Location ID", "Coordinator ID", "Roundup Key", "Notes for Volunteers"]
OPP, LOC, COORD = "a0VT00000000000001", "a0LT00000000000001", "003T00000000000001"


def eq_rows(*rows: dict) -> pd.DataFrame:
    base = {"date": "2026-12-09", "start": "15:00", "end": "15:50", "kind": "private", "title": "Private lesson · J.W.",
            "group_name": "", "instructors": "Pat", "horses": "Comet", "riders": "1", "volunteer_roles": "Leader",
            "volunteers_filled": "0", "volunteer_start": "14:45", "volunteer_end": "16:00", "status": "confirmed",
            "sheet": "Week of Dec 07", "row": 3}
    return pd.DataFrame([{**base, **r} for r in rows])


def occurrence(name="Leader · Private lesson · J.W.", start="2026-12-09T21:45:00.000+0000", oid="a0OT00000000000001"):
    return {"Id": oid, "Name": name, "Start_Date_Time__c": start, "Volunteer_Opportunity__c": OPP,
            "Volunteer_Opportunity__r": {"Name": "Private lessons"}, "Location__c": LOC,
            "Volunteer_Coordinator__c": COORD}


OPPS = {"private": "Private lessons", "group lesson": "Group lessons"}


# ---------------------------------------------------------------------------
# The shared checks
# ---------------------------------------------------------------------------
def test_old_or_unknown_sources_stop_a_file():
    fresh = common.stale_problems({"Sheet": "2026-12-09T08:00"}, NOW, 24)
    old = common.stale_problems({"Sheet": "2026-12-07T08:00"}, NOW, 24)
    never = common.stale_problems({"Sheet": ""}, NOW, 24)
    assert fresh == [] and len(old) == 1 and old[0].level == common.STOP and "2 days old" in old[0].message
    assert never[0].level == common.STOP
    zulu = common.stale_problems({"Salesforce": "2026-12-09T15:00:00Z"}, NOW, 24)  # 8 AM in Utah
    assert zulu == []


def test_a_conflict_in_a_row_stops_the_file_but_a_check_does_not():
    v = violations_frame([
        Violation("horse_unavailable", "Horse out", date(2026, 12, 9), ("eq:1",), "Comet", "Comet is out.", "Swap."),
        Violation("horse_work_limit", "Limit", date(2026, 12, 9), ("eq:2",), "Pepper", "Over.", "Spread.",
                  severity="check")])
    found = common.conflict_problems([["eq:1"], ["eq:2"], []], v)
    assert [(p.level, p.row) for p in found] == [(common.STOP, 1)]


def test_manifest_matches_the_file_and_saving_writes_both(tmp_path):
    built = common.Built("hoc", "Test", pd.DataFrame({"a": [1, 2]}), {"Sheet": "2026-12-09T08:00"})
    meta = common.manifest(built, "Program manager", NOW, "sample")
    assert meta["sha256"] == hashlib.sha256(built.csv_bytes()).hexdigest() and meta["rows"] == 2
    assert meta["built_by_role"] == "Program manager" and meta["sources_as_of"] == {"Sheet": "2026-12-09T08:00"}
    assert meta["expires_at"] > meta["built_at"] and "Never email" in meta["handling"]
    csv_path, json_path = common.save(built, meta, tmp_path)
    assert csv_path.read_bytes() == built.csv_bytes() and json.loads(json_path.read_text())["file"] == csv_path.name


# ---------------------------------------------------------------------------
# HandsOn Connect
# ---------------------------------------------------------------------------
def test_hoc_fills_the_template_and_matches_existing_occurrences():
    rows = eq_rows({}, {"row": 4, "start": "16:00", "end": "16:50", "volunteer_start": "15:45", "volunteer_end": "17:00",
                        "volunteer_roles": "Leader; Sidewalker; Sidewalker", "title": "Private lesson · B.K."},
                   {"row": 5, "kind": "mod", "title": "MOD: Pat", "volunteer_roles": ""})
    built = hoc.build(rows, [occurrence()], date(2026, 12, 9), date(2026, 12, 9), TEMPLATE, pd.DataFrame(),
                      {"Sheet": "x"}, OPPS)
    assert list(built.rows.columns) == TEMPLATE and len(built.rows) == 2 and built.draft
    first, second = built.rows.iloc[0], built.rows.iloc[1]
    assert first["Occurrence ID"] == "a0OT00000000000001"            # re-import updates
    assert second["Occurrence ID"] == "" and second["Volunteers Needed"] == 3
    assert second["Occurrence Name"] == "Leader; Sidewalker; Sidewalker · Private lesson · B.K."
    assert (first["Volunteer Opportunity ID"], first["Location ID"], first["Coordinator ID"]) == (OPP, LOC, COORD)
    assert first["Start Time"] == "14:45" and first["End Time"] == "16:00"  # the volunteer times
    assert not built.stops and [p.level for p in built.warnings] == [common.WARN]  # "Notes for Volunteers" is blank


def test_hoc_stops_on_unknown_opportunities_full_names_and_a_missing_template():
    rows = eq_rows({"kind": "eal", "title": "EAL · Sample School"}, {"row": 4, "title": "Private lesson · Jane Doe"})
    built = hoc.build(rows, [occurrence()], date(2026, 12, 9), date(2026, 12, 9), TEMPLATE, pd.DataFrame(),
                      {"Sheet": "x"}, OPPS)
    msgs = " ".join(p.message for p in built.stops)
    assert "No opportunity for “eal”" in msgs and "more than the rider's initials" in msgs
    assert not hoc.build(rows, [occurrence()], date(2026, 12, 9), date(2026, 12, 9), None, pd.DataFrame(),
                         {}, OPPS).ok
    assert not hoc.build(rows, [], date(2026, 12, 9), date(2026, 12, 9), TEMPLATE, pd.DataFrame(), {}, OPPS).ok


def test_hoc_never_holds_volunteer_names_or_sign_ups():
    built = hoc.build(eq_rows({}), [occurrence()], date(2026, 12, 9), date(2026, 12, 9), TEMPLATE, pd.DataFrame(),
                      {}, OPPS)
    text = built.csv_bytes().decode()
    assert "Pat" not in text and "Comet" not in text and "@" not in text
    assert not any("connection" in c.lower() or "contact" in c.lower() for c in built.rows.columns)


def test_the_sample_template_and_sample_sheet_make_a_valid_file(sample_snapshot):
    from roundup.salesforce import settings as sf
    s = sample_snapshot
    reader, _ = sf.get_reader("sample", s.folder, s.refreshed_at)
    cols = hoc.template_columns("sample")
    built = hoc.build(s.eq_rows, reader.volunteer_occurrences(), date(2026, 12, 8), date(2026, 12, 19), cols,
                      pd.DataFrame(), {"Sheet": s.refreshed_at}, hoc.opportunities("sample"))
    assert built.ok and list(built.rows.columns) == cols
    assert set(built.rows["Volunteer Opportunity ID"]) <= {o["Volunteer_Opportunity__c"]
                                                          for o in reader.volunteer_occurrences()}


# ---------------------------------------------------------------------------
# GoMeddo
# ---------------------------------------------------------------------------
RES = pd.DataFrame([{"id": "a0QT00000000000001", "name": "Track 1", "type": "Track", "capacity": 2.0}])


def _existing(*rows) -> pd.DataFrame:
    return pd.DataFrame([{"id": f"a0RT0000000000000{i}", "resource_id": "a0QT00000000000001", "title": t,
                          "start": pd.Timestamp(s), "end": pd.Timestamp(e), "status": "Ready"}
                         for i, (t, s, e) in enumerate(rows, start=1)],
                        columns=["id", "resource_id", "title", "start", "end", "status"])


def test_a_season_skips_blackout_days_and_the_raw_format_never_writes_gomeddo_fields():
    blocks = gomeddo.season("a0QT00000000000001", "Track 1", "Open block", "Equestrian", [1, 3], time(15), time(16),
                            date(2026, 12, 1), date(2026, 12, 17), {date(2026, 12, 10)}, 2)
    assert [b.start.day for b in blocks] == [1, 3, 8, 15, 17]
    built = gomeddo.build(blocks, "b", RES, _existing(), {})
    assert built.ok and list(built.rows.columns) == gomeddo.FORMAT_B
    assert not set(gomeddo.NEVER_WRITE) & set(built.rows.columns)
    assert built.rows.iloc[0]["B25__StartLocal__c"] == "2026-12-01T15:00:00"
    a = gomeddo.build(blocks, "a", RES, _existing(), {})
    assert list(a.rows.columns) == gomeddo.FORMAT_A and a.rows.iloc[0]["External ID"].startswith("RU-GM-")


def test_gomeddo_stops_on_an_overlap_and_leaves_out_what_is_already_there():
    blocks = gomeddo.season("a0QT00000000000001", "Track 1", "Open block", "", [1], time(15), time(16),
                            date(2026, 12, 1), date(2026, 12, 8), set())
    there = _existing(("Open block", "2026-12-01 15:00", "2026-12-01 16:00"),
                      ("Private lesson · J.W.", "2026-12-08 15:30", "2026-12-08 16:30"))
    built = gomeddo.build(blocks, "a", RES, there, {})
    assert len(built.rows) == 1 and any("already in GoMeddo" in n for n in built.notes)
    assert [p.level for p in built.stops] == [common.STOP] and "already booked" in built.stops[0].message


def test_cloning_a_week_drops_the_riders_initials():
    there = _existing(("Private lesson · J.W.", "2026-12-08 15:00", "2026-12-08 15:50"))
    blocks = gomeddo.clone_week(there, {"a0QT00000000000001": "Track 1"}, ["a0QT00000000000001"], date(2026, 12, 9),
                                date(2026, 12, 14), date(2026, 12, 31), {date(2026, 12, 22)})
    assert [b.start.date() for b in blocks] == [date(2026, 12, 15), date(2026, 12, 29)]
    assert {b.title for b in blocks} == {"Private lesson"}


# ---------------------------------------------------------------------------
# Change requests
# ---------------------------------------------------------------------------
def _request(**kw) -> dict:
    row = {"id": 1, "type": "Capacity drop", "target_object": "Offering", "target_record_id": "a1WT00000000000001",
           "field": "Capacity__c", "current_value": "8", "proposed_value": "6", "reason": "Weather",
           "requested_by_role": "Program manager", "requested_at": "2026-12-09T08:00:00", "status": "Proposed",
           "source_as_of": "2026-12-09T07:00"}
    row.update(kw)
    return row


def test_change_requests_follow_the_staging_object():
    reqs = pd.DataFrame([_request(), _request(id=2, status="Withdrawn")])
    built = crq.build(reqs, {})
    assert built.ok and list(built.rows.columns) == crq.COLUMNS and len(built.rows) == 1
    assert built.rows.iloc[0]["Status__c"] == "Proposed" and built.rows.iloc[0]["Requested_By_Role__c"] == "Program manager"


def test_change_requests_stop_on_a_bad_target_a_free_text_reason_or_an_email():
    reqs = pd.DataFrame([_request(target_record_id="outlook:abc"), _request(id=2, reason="Her knee surgery"),
                         _request(id=3, proposed_value="someone@example.org")])
    rows = sorted(p.row for p in crq.build(reqs, {}).stops)
    assert rows == [1, 2, 3]
    assert crq.target_of({"source": "portal", "source_id": "a1WT00000000000001"}) == ("Offering", "a1WT00000000000001")
    assert crq.target_of({"source": "outlook", "source_id": "x"}) is None


# ---------------------------------------------------------------------------
# The volunteer reminder (Team availability)
# ---------------------------------------------------------------------------
def test_the_volunteer_reminder_holds_no_ids_made_from_names(monkeypatch, tmp_path):
    """Roundup's staff ids are made from names, and it has no HandsOn Connect IDs: the volunteer team gets a
    count and what to do, never a file of IDs. Nothing the page lets anyone download holds part of a name."""
    from roundup import data
    from roundup.store import Store

    from .test_approvals_count import captured_downloads, run_as, use_sample
    from .test_pages import errors
    use_sample(monkeypatch, tmp_path)
    got = captured_downloads(monkeypatch)
    at = run_as(monkeypatch, "team", "Volunteer team")
    db: Store = at.session_state["_rb_store_sample"]
    db.add("availability_requests", "Volunteer team", "Asked volunteers for January", title="January volunteers",
           audience="volunteers", department="", first_day=date(2027, 1, 4), last_day=date(2027, 1, 31),
           due_day=date(2026, 12, 23), status="open", created_by_role="Volunteer team")
    at.run()
    assert errors(at) == []
    vols = data.load_snapshot("sample").staff.query("role == 'volunteer'")
    assert len(vols)
    shown = " ".join([c.value for c in at.caption] + [m.value for m in at.markdown])
    assert "volunteers haven't answered yet" in shown or "volunteer hasn't answered yet" in shown
    assert "send the reminder to every volunteer from HandsOn Connect" in shown
    assert not [b for b in at.get("download_button") if "Reminder" in b.proto.label]
    assert got == []  # nothing to download on the page at all


def test_the_volunteer_file_that_exists_holds_no_part_of_a_volunteers_name(sample_snapshot):
    """The one file made for the volunteer team (HandsOn Connect occurrences, on Prepare files), made from the
    whole sample: no part of a volunteer's name and no Roundup id (ids are made from names)."""
    import re

    from roundup.salesforce import settings as sf
    s = sample_snapshot
    reader, _ = sf.get_reader("sample", s.folder, s.refreshed_at)
    first, last = (date.fromisoformat(d) for d in s.window)
    built = hoc.build(s.eq_rows, reader.volunteer_occurrences(), first, last, hoc.template_columns("sample"),
                      pd.DataFrame(), {"Sheet": s.refreshed_at}, hoc.opportunities("sample"))
    text = built.csv_bytes().decode("utf-8")
    assert len(built.rows)
    vols = s.staff[s.staff["role"] == "volunteer"]
    parts = {p for v in vols.to_dict("records") for p in [*re.split(r"[\s.\-]+", str(v["name"])), str(v["staff_id"])]
             if len(p) >= 3}
    assert parts
    assert [p for p in parts if re.search(rf"(?<![\w-]){re.escape(p)}(?![\w-])", text, flags=re.I)] == []


# ---------------------------------------------------------------------------
# Change requests move on, and previews in words (prepare-files-real)
# ---------------------------------------------------------------------------
def test_a_file_carries_only_the_change_requests_waiting_to_go():
    """A request a file has carried is sent ("Requested"): the next file leaves it out, as it leaves out one done,
    turned down or withdrawn. The file still asks for each as "Proposed"; record_ids says which requests it
    carries, so the page can mark them sent once it is made."""
    reqs = pd.DataFrame([_request(), _request(id=2, status="Requested", target_record_id="a1WT00000000000002"),
                         _request(id=3, status="Done"), _request(id=4, status="Rejected"),
                         _request(id=5, status="Withdrawn"), _request(id=6, target_record_id="a1WT00000000000006")])
    built = crq.build(reqs, {})
    assert built.ok and built.record_ids == [1, 6]
    assert list(built.rows["Target_Record_Id__c"]) == ["a1WT00000000000001", "a1WT00000000000006"]
    assert set(built.rows["Status__c"]) == {"Proposed"}
    assert "a1WT00000000000002" not in built.csv_bytes().decode("utf-8")
    assert crq.TO_SEND == ("Proposed",) and crq.SENT == "Requested" and crq.SENT in crq.OPEN  # still in details


def test_nothing_waiting_to_go_stops_the_change_request_file():
    for reqs in (pd.DataFrame([_request(status="Requested"), _request(id=2, status="Done")]), pd.DataFrame()):
        built = crq.build(reqs, {})
        assert not built.ok and built.record_ids == []
        assert [p.message for p in built.stops] == ["No change requests waiting to go."]
    assert common.Built("hoc", "Volunteer occurrences", pd.DataFrame(), {}).record_ids == []


def test_the_preview_shows_columns_in_words_and_the_file_never_changes():
    """Prepare files previews a file with its column names (and Salesforce's own names in it) in words; the file
    keeps the names its upload needs, and its SHA-256 is the same after the preview as before."""
    from roundup.views import prepare
    built = crq.build(pd.DataFrame([_request(), _request(id=2, type="Staff swap", field="Instructor__c",
                                                          current_value="", proposed_value="A.P.")]), {})
    before = built.sha256()
    shown = prepare.preview_frame(built.rows)
    assert built.sha256() == before and list(built.rows.columns) == crq.COLUMNS
    assert list(built.rows["Field__c"]) == ["Capacity__c", "Instructor__c"]
    assert [c for c in shown.columns if "__c" in c] == [] and len(set(shown.columns)) == len(shown.columns)
    # What the file says first, its record numbers last; a time in words (tests/test_prepare_review.py: the lesson).
    assert list(shown.columns[:3]) == ["Type", "What it changes", "Field"] and "New value" in shown.columns
    assert shown.columns[-1] == "Record ID"
    assert set(shown["Status"]) == {"Waiting to go"} and set(built.rows["Status__c"]) == {"Proposed"}  # in words
    assert list(prepare.preview_frame(built.rows, ["Sample Session", "Sample Group"], "Booking").columns[:2]) == [
        "Booking", "Type"]
    assert list(shown["Field"]) == ["Capacity", "Instructor"]
    assert list(shown["What it changes"]) == ["Salesforce offering"] * 2
    assert [prepare.header_words(c) for c in gomeddo.FORMAT_B] == ["Title", "Resource ID", "Starts", "Ends",
                                                                    "Roundup key"]
    assert prepare.header_words("B25__Group_Size__c") == "Group Size"
    assert [prepare.header_words(c) for c in TEMPLATE + gomeddo.FORMAT_A] == TEMPLATE + gomeddo.FORMAT_A
