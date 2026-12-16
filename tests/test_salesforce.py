"""The Salesforce seam (roundup/salesforce/): mapping, backends, adapters, tools. Invented data only."""
from __future__ import annotations

import json
from datetime import date

import pandas as pd
import pytest

from roundup import config as C
from roundup import data
from roundup.salesforce import adapters, check_mapping, propose_mapping, settings
from roundup.salesforce.mapping import (Mapping, MappingError, MappingNotReady, build_count_query, build_query,
                                        load_mapping, parse_mapping)
from roundup.salesforce.records import EXTRA, coerce, get_path, make_record, to_text
from roundup.salesforce.sample import SampleReader
from roundup.salesforce.sensitive import is_sensitive, normalize
from roundup.salesforce.snapshot import SnapshotReader
from roundup.sources import metabase


@pytest.fixture(scope="module")
def example() -> Mapping:
    return load_mapping(prefer_private=False)


# ---------------------------------------------------------------------------
# Golden: the new path gives exactly what metabase.load gave
# ---------------------------------------------------------------------------
def test_sample_reader_matches_the_csv_path(example):
    before = metabase.load(C.SAMPLE_DIR)
    after = adapters.load_events(SampleReader(C.SF_SAMPLE_DIR, example))
    pd.testing.assert_frame_equal(before, after)


def test_snapshot_reader_matches_the_csv_path(example):
    before = metabase.load(C.SAMPLE_DIR)
    after = adapters.load_events(SnapshotReader(C.SAMPLE_DIR, example))
    pd.testing.assert_frame_equal(before, after)


def test_sample_snapshot_reports_salesforce_sources(sample_snapshot):
    assert sample_snapshot.sf_mode == "sample"
    st = sample_snapshot.salesforce
    assert {"offerings", "gomeddo_reservations", "group_estimates"} <= set(st)
    assert all(s.as_of for s in st.values()) and st["offerings"].rows > 0


def test_snapshot_never_reads_columns_outside_the_whitelist(tmp_path, example):
    pd.DataFrame([{"id": "a0X000000000000001", "name": "Demo", "start_date_c": "2026-12-09T00:00:00Z",
                   "start_time_c": "09:00:00.000Z", "contact_phone": "435-555-0100"}]
                 ).to_csv(tmp_path / metabase.PORTAL_FILE, index=False)
    recs = SnapshotReader(tmp_path, example).offerings()
    assert len(recs) == 1
    assert "435-555-0100" not in json.dumps(recs)


def test_columns_with_no_salesforce_field_travel_as_extra(tmp_path, example):
    pd.DataFrame([{"id": "a0X000000000000001", "am_pm": "AM", "start_date_c": "2026-12-09T00:00:00Z"}]
                 ).to_csv(tmp_path / metabase.PORTAL_FILE, index=False)
    rec = SnapshotReader(tmp_path, example).offerings()[0]
    assert rec[EXTRA]["am_pm"] == "AM"
    assert rec["Id"] == "a0X000000000000001" and rec["attributes"]["type"] == "<object behind aa.portal_offering>"
    assert adapters.to_metabase_row(rec, example.source("offerings"))["am_pm"] == "AM"


def test_snapshot_has_no_equestrian_gomeddo_or_handson(example):
    r = SnapshotReader(C.SAMPLE_DIR, example)
    assert r.gomeddo_reservations(resource_types=C.GOMEDDO_EQ_RESOURCE_TYPES) == []
    assert r.volunteer_occurrences() == [] and r.volunteer_signup_counts(["x"]) == {}
    assert "isn't in the Metabase copy" in r.status()["volunteer_occurrences"].message


# ---------------------------------------------------------------------------
# Sample fixtures: GoMeddo and HandsOn Connect shapes
# ---------------------------------------------------------------------------
def test_sample_gomeddo_lodge_and_equestrian_split_by_resource_type(example):
    r = SampleReader(C.SF_SAMPLE_DIR, example)
    lodge = r.lodge_stays()
    eq = r.gomeddo_reservations(resource_types=C.GOMEDDO_EQ_RESOURCE_TYPES)
    assert lodge and eq
    assert all(get_path(x, "B25__Resource__r.B25__Resource_Type__r.Name") == "Lodge Room" for x in lodge)
    assert all(x["attributes"]["type"] == "B25__Reservation__c" for x in lodge + eq)
    assert {get_path(x, "B25__Status__r.Name") for x in eq} <= {"Open", "Unavailable", "Needs work",
                                                                 "Partly ready", "Ready"}
    assert all(x["B25__StartLocal__c"] and x["B25__Start__c"].endswith("+0000") for x in eq)


def test_sample_ids_are_unique_salesforce_length(example):
    r = SampleReader(C.SF_SAMPLE_DIR, example)
    ids = [x["Id"] for x in r.gomeddo_reservations() + r.gomeddo_resources() + r.volunteer_occurrences()]
    assert len(ids) == len(set(ids)) and all(len(i) == 18 for i in ids)


def test_volunteer_signups_are_counts_only(example):
    r = SampleReader(C.SF_SAMPLE_DIR, example)
    occ = r.volunteer_occurrences()
    counts = r.volunteer_signup_counts([o["Id"] for o in occ])
    assert counts and all(isinstance(v, int) for v in counts.values())
    raw = json.loads((C.SF_SAMPLE_DIR / "volunteer_signup_counts.json").read_text(encoding="utf-8"))
    for row in raw["records"]:  # an aggregate row: the shift and a number, never a person
        assert set(row) == {"attributes", "Occurrence__c", "n"}


def test_sample_window_filter(example):
    r = SampleReader(C.SF_SAMPLE_DIR, example)
    every = r.offerings()
    some = r.offerings(C.SAMPLE_ANCHOR_DATE, C.SAMPLE_ANCHOR_DATE)
    assert 0 < len(some) < len(every)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------
def test_record_paths_and_types():
    rec = make_record("B25__Reservation__c", "a0R000000000000001", {"B25__Resource__r.Name": "Room 1", "Name": "R-1"})
    assert rec["B25__Resource__r"] == {"Name": "Room 1"} and get_path(rec, "B25__Resource__r.Name") == "Room 1"
    assert get_path(rec, "Missing__r.Name") is None
    assert coerce("12", "double") == 12.0 and coerce("", "double") is None and coerce("True", "boolean") is True
    assert to_text(None) == "" and to_text(True) == "True" and to_text(12.0) == "12.0"


def test_live_datetimes_become_mountain_wall_clock():
    # Salesforce sends UTC with an offset; the parsers want Mountain wall-clock time.
    assert to_text("2026-12-09T22:00:00.000+0000") == "2026-12-09T15:00:00"
    assert to_text("2026-07-09T22:00:00.000+0000") == "2026-07-09T16:00:00"  # summer time
    assert to_text("2026-12-09T00:00:00Z") == "2026-12-09T00:00:00Z"  # the BigQuery copy: unchanged


def test_adapter_reads_native_salesforce_values(example):
    src = example.source("offerings")
    rec = make_record(src.object, "a0X000000000000009", {
        "Name": "Demo", "Start_Date__c": "2026-12-09", "Start_Time__c": "09:00:00.000Z",
        "Duration_Mins__c": 150.0, "Program__c": "Ski", "Total_Spots_Available__c": 4.0,
        "Waitlisted__c": None, "Schedule_Status__c": None, "Cancelled__c": 0.0})
    ev = metabase.parse_offering(adapters.to_metabase_row(rec, src))
    assert ev["start"] == pd.Timestamp("2026-12-09 09:00") and ev["end"] == pd.Timestamp("2026-12-09 11:30")
    assert ev["capacity"] == 4.0 and ev["status"] == "confirmed"


# ---------------------------------------------------------------------------
# Deep links
# ---------------------------------------------------------------------------
def test_deep_link_uses_lightning_record_page(monkeypatch, example):
    monkeypatch.setattr(C, "SALESFORCE_BASE_URL", "https://demo.lightning.force.com/")
    gm = example.source("gomeddo_reservations")
    rec = make_record(gm.object, "a0R000000000000001")
    assert adapters.record_link(rec, gm) == \
        "https://demo.lightning.force.com/lightning/r/B25__Reservation__c/a0R000000000000001/view"
    assert adapters.record_link(make_record("x", None), gm) == ""  # no Id (today's lodge copy): no link
    assert adapters.record_link(rec, example.source("offerings")) == ""  # placeholder object: no guessing


def test_sample_mode_never_links(sample_snapshot):
    assert (sample_snapshot.events["web_link"] == "").all()


# ---------------------------------------------------------------------------
# Mapping: the allowlist and the sensitive-field rule
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name,label,flagged", [
    ("Participant_Age__c", "", True), ("", "Participant Age", True), ("Age__c", "", True),
    ("Birthdate", "", True), ("MobilePhone", "", True), ("Support_Level__c", "Support Level", True),
    ("Emergency_Contact__c", "", True), ("Scholarship_Amount__c", "", True), ("Contact__r.Email", "", True),
    ("Weight_Limit__c", "", True), ("Dietary_Needs__c", "", True), ("Incident_Report__c", "", True),
    ("opp_stage", "Opp Stage", False), ("StageName", "Stage", False), ("B25__Start__c", "Start", False),
    ("Page_Count__c", "", False), ("Name", "Name", False), ("Expected_Staff__c", "Expected Staff", False),
])
def test_sensitive_names_and_labels(name, label, flagged):
    assert is_sensitive(name, label) is flagged


def test_normalize_turns_spaces_into_underscores():
    assert normalize("Participant Age") == "participant_age" and normalize("B25__Start__c") == "b25_start_c"


def test_example_mapping_is_clean(example):
    for src in example.sources.values():
        for f in src.allowlist():
            assert not is_sensitive(f), f
    assert example.source("gomeddo_reservations").object == "B25__Reservation__c"
    assert example.source("offerings").is_placeholder  # NAC's own objects stay placeholders
    assert not any(s.verified for s in example.sources.values())


def _mapping(fields, **extra):
    raw = {"label": "Demo", "object": "Demo__c", "window_start": "Start__c", "fields": fields, **extra}
    return parse_mapping({"sources": {"demo": raw}}, C.SF_MAPPING_EXAMPLE)


def test_mapping_refuses_a_sensitive_field():
    with pytest.raises(MappingError, match="sensitive"):
        _mapping([{"api": "Start__c", "type": "date"}, {"api": "Diagnosis__c"}])
    with pytest.raises(MappingError, match="sensitive"):
        _mapping([{"metabase": "participant_dob", "api": ""}])


def test_mapping_refuses_malformed_names():
    with pytest.raises(MappingError):
        _mapping([{"api": "Name, (SELECT Id FROM Contacts)"}])
    with pytest.raises(MappingError):
        _mapping([{"api": "FIELDS(ALL)"}])


def test_soql_uses_only_the_allowlist():
    src = _mapping([{"api": "Name"}, {"api": "Start__c", "type": "date"}, {"api": "Room__r.Name"}]).source("demo")
    q = build_query(src, date(2026, 12, 1), date(2026, 12, 31))
    assert q == ("SELECT Id, SystemModstamp, Name, Start__c, Room__r.Name FROM Demo__c "
                 "WHERE Start__c >= 2026-12-01 AND Start__c <= 2026-12-31 ORDER BY Id")
    assert "FIELDS(" not in q.upper()


def test_soql_window_overlap_and_incremental_and_types():
    src = _mapping([{"api": "Start__c", "type": "datetime"}, {"api": "End__c", "type": "datetime"},
                    {"api": "Kind__r.Name"}], window_end="End__c", resource_type_field="Kind__r.Name").source("demo")
    q = build_query(src, date(2026, 12, 1), date(2026, 12, 2), since="2026-12-01T10:00:00.000+0000",
                    resource_types=["Lodge Room", "O'Brien's"])
    assert "End__c >= 2026-12-01T00:00:00Z AND Start__c <= 2026-12-02T00:00:00Z" in q
    assert "SystemModstamp > 2026-12-01T10:00:00.000+0000" in q
    assert "Kind__r.Name IN ('Lodge Room', 'O\\'Brien\\'s')" in q
    with pytest.raises(MappingError):
        build_query(src, since="2026-12-01; DELETE")


def test_soql_refuses_placeholders(example):
    with pytest.raises(MappingNotReady):
        build_query(example.source("offerings"))
    with pytest.raises(MappingNotReady):
        build_count_query(example.source("volunteer_signups"), ["a0O000000000000001"])


def test_count_query_counts_and_never_selects_people():
    src = parse_mapping({"sources": {"s": {"label": "S", "object": "Conn__c", "count_by": "Occurrence__c",
                                           "count_statuses": ["Confirmed"],
                                           "fields": [{"api": "Occurrence__c"}, {"api": "Status__c"}]}}},
                        C.SF_MAPPING_EXAMPLE).source("s")
    q = build_count_query(src, ["a0O000000000000001", "bad id'"])
    assert q == ("SELECT Occurrence__c, COUNT(Id) n FROM Conn__c WHERE Occurrence__c IN ('a0O000000000000001') "
                 "AND Status__c IN ('Confirmed') GROUP BY Occurrence__c")


# ---------------------------------------------------------------------------
# Modes and the live-mode guard
# ---------------------------------------------------------------------------
def test_sf_mode_follows_data_mode(monkeypatch):
    monkeypatch.setattr(C, "SF_MODE", "")
    assert settings.sf_mode("sample") == "sample" and settings.sf_mode("real") == "snapshot"
    monkeypatch.setattr(C, "SF_MODE", "live")
    assert settings.sf_mode("real") == "live"


def _no_cloud(monkeypatch):
    monkeypatch.setattr(settings, "_request_host", lambda: "")
    monkeypatch.delenv("HOSTNAME", raising=False)


def test_live_refuses_in_sample_mode(monkeypatch):
    monkeypatch.setattr(C, "SF_MODE", "live")
    for n in settings.SECRET_NAMES:
        monkeypatch.setenv(n, "invented")
    reader, messages = settings.get_reader("sample", C.SAMPLE_DIR)
    assert reader.mode == "sample" and "sample mode" in messages[0]


def test_live_refuses_on_streamlit_cloud(monkeypatch):
    monkeypatch.setattr(C, "SF_MODE", "live")
    for n in settings.SECRET_NAMES:
        monkeypatch.setenv(n, "invented")
    monkeypatch.setattr(settings, "_request_host", lambda: "nac-roundup-demo.streamlit.app")
    reader, messages = settings.get_reader("real", C.SAMPLE_DIR)
    assert reader.mode == "snapshot" and "public Streamlit copy" in messages[0]
    monkeypatch.setattr(settings, "_request_host", lambda: "")
    monkeypatch.setenv("HOSTNAME", "streamlit")
    assert "public Streamlit copy" in settings.live_refusal("real")


def test_live_refuses_without_secrets(monkeypatch):
    _no_cloud(monkeypatch)
    monkeypatch.setattr(C, "SF_AUTH", "integration")
    for n in settings.SECRET_NAMES:
        monkeypatch.delenv(n, raising=False)
    assert "SF_DOMAIN" in settings.live_refusal("real")


def test_live_refuses_as_user_until_sign_in_exists(monkeypatch):
    _no_cloud(monkeypatch)
    monkeypatch.setattr(C, "SF_AUTH", "as_user")
    assert "sign-in" in settings.live_refusal("real")


def test_live_would_start_with_everything_in_place(monkeypatch):
    _no_cloud(monkeypatch)
    monkeypatch.setattr(C, "SF_AUTH", "integration")
    for n in settings.SECRET_NAMES:
        monkeypatch.setenv(n, "invented")
    assert settings.live_refusal("real") == ""


def test_load_snapshot_explains_a_refused_live_mode(monkeypatch):
    monkeypatch.setattr(C, "SF_MODE", "live")
    snap = data.load_snapshot("sample")
    assert snap.sf_mode == "sample"
    assert any("Live Salesforce reading is off" in m for m in snap.messages)


# ---------------------------------------------------------------------------
# The two command-line tools
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("column,api", [
    ("b_25_start_date_c", "B25__Start_Date__c"), ("start_date_c", "Start_Date__c"), ("id", "Id"),
    ("last_modified_date", "LastModifiedDate"), ("total_spots_available_c", "Total_Spots_Available__c"),
    ("resource_name", "B25__Resource__r.Name"), ("am_pm", ""), ("opp_stage", ""),
])
def test_propose_mapping(column, api):
    assert propose_mapping.propose(column)[0] == api


def test_propose_mapping_prints_unverified_fields(capsys):
    propose_mapping.main()
    out = capsys.readouterr().out
    assert "verified = false" in out and 'metabase = "b_25_start_date_c", api = "B25__Start_Date__c"' in out


def _describe(tmp_path, name, fields):
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps({"result": {"name": name, "fields": fields}}), encoding="utf-8")
    return path


def test_check_mapping_reports_missing_mismatched_and_sensitive(tmp_path):
    mapping_file = tmp_path / "mapping.toml"
    mapping_file.write_text(
        '[sources.demo]\nlabel = "Demo"\nobject = "Demo__c"\nfields = [\n'
        '  { api = "Name", type = "string" },\n  { api = "Seats__c", type = "double" },\n'
        '  { api = "Gone__c", type = "string" },\n  { api = "Notes__c", type = "string" },\n'
        '  { api = "Room__r.Name", type = "string" },\n]\n', encoding="utf-8")
    desc = _describe(tmp_path, "Demo__c", [
        {"name": "Name", "type": "string", "label": "Name"},
        {"name": "Seats__c", "type": "string", "label": "Seats"},
        {"name": "Notes__c", "type": "textarea", "label": "Medical notes"},
        {"name": "Room__c", "type": "reference", "label": "Room", "relationshipName": "Room__r"},
    ])
    problems = check_mapping.check(load_mapping(mapping_file), [check_mapping.load_describe(desc)])
    text = "\n".join(problems)
    assert "Gone__c isn't a field" in text and "Seats__c is 'string'" in text and "SENSITIVE" in text
    assert "Room__r" not in text  # the relationship exists
    assert check_mapping.main([str(desc), "--mapping", str(mapping_file)]) == 1


def test_check_mapping_flags_placeholders_and_missing_describes(example):
    text = "\n".join(check_mapping.check(example, []))
    assert "placeholder" in text and "no describe file for B25__Reservation__c" in text
