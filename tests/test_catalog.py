"""The rules catalog (roundup/rules_catalog.toml): sound, complete, and the one source of the rule settings. The
Ski & Snowboard entries too: the Audit's checks (AUD-01 to AUD-12), the must-rules, the preferences (SKI-PREF-01
to 03), the check-offs each kind of lesson needs, the Rules tab's group, and About the data's lines."""
from __future__ import annotations

import re

import pandas as pd
import pytest

from roundup import catalog, rules, rulesettings
from roundup import config as C

SKI_SOURCE = "Ski & Snowboard scheduler, call on Dec 18, 2026"
SKI_IDS = (*(f"ski_aud_{i:02d}" for i in range(1, 13)), "ski_pref_01", "ski_pref_02", "ski_pref_03",
           "ski_available", "ski_checked_off", "ski_one_lesson_per_half", "ski_dv_change", "ski_request_notice")
SKI_FIELDS = (("ski_dv_change", "hours"), ("ski_request_notice", "days"), ("ski_pref_01", "max_instructors"),
              ("ski_pref_03", "weekly_equipment_max"))


def test_the_catalog_is_sound_and_lists_every_rule():
    assert catalog.problems(roles=C.VIEW_ROLES, rule_ids=[*rules.RULE_NAMES, "export_stale"]) == []


def test_problems_names_what_is_wrong(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('[[rule]]\nid = "made_up"\nname = "Made up"\ndescription = "x"\nprograms = []\n'
                   'severity = "loud"\nsource = ""\nexception_approver = "Nobody"\nstatus = "maybe"\n',
                   encoding="utf-8")
    found = " ".join(catalog.problems(bad, roles=C.VIEW_ROLES, rule_ids=["staff_double_booked"]))
    for word in ("loud", "maybe", "Nobody", "staff_double_booked", "made_up"):
        assert word in found


def test_every_rule_with_a_number_reads_as_a_sentence_with_its_settings_in_it():
    """Conflicts > Rules reads each rule as a sentence with a box where its number goes (catalog.sentence)."""
    for r in catalog.rules().values():
        if any(catalog.numeric(v) for v in r.settings.values()):
            assert r.sentence, r.id
        if not r.sentence:
            continue
        keys = [p.value for p in catalog.sentence(r.id) if p.kind == "setting"]
        assert keys and set(keys) <= set(r.settings), r.id  # every placeholder is one of its settings
        assert len(keys) == len(set(keys)), r.id
        text = "".join(p.value for p in catalog.sentence(r.id) if p.kind == "text")
        assert "{" not in text and "}" not in text and "_" not in text, r.id
        assert text.startswith(("Flag ", "Prepare files ")) and text.rstrip().endswith((".", ")")), r.id
        # Plain words: no program code, no ski label, never "TO CONFIRM".
        assert not (r.label and r.label in text), r.id
        assert not re.search(r"\b(?:%s)\b" % "|".join(map(re.escape, C.PROGRAMS)), text), r.id
        assert "TO CONFIRM" not in text.upper(), r.id
    # Every setting a sentence holds as a box has a field to edit it with.
    for r in catalog.rules().values():
        for p in catalog.sentence(r.id):
            if p.kind == "setting":
                assert rulesettings.field(r.id, p.value).kind != "fixed" or r.id in rulesettings.FIXED \
                    or p.value == "arena", (r.id, p.value)


def test_problems_names_a_sentence_that_is_wrong(tmp_path):
    bad = tmp_path / "sentences.toml"
    rule = ('[[rule]]\nid = "{id}"\nname = "Made up"\ndescription = "x"\nsource = "here"\n'
            'exception_approver = "Leadership"\nstatus = "confirmed"\n{more}\n')
    bad.write_text("".join(rule.format(id=i, more=m) for i, m in (
        ("no_sentence", "[rule.settings]\nmost = 3"),
        ("wrong_key", 'sentence = "Flag more than {least} things."\n[rule.settings]\nmost = 3'),
        ("stray_brace", 'sentence = "Flag more than {most} things}."\n[rule.settings]\nmost = 3'),
        ("fine", 'sentence = "Flag more than {most} things."\n[rule.settings]\nmost = 3'),
        ("words_only", '[rule.settings]\ncodes = ["AR"]'))), encoding="utf-8")
    found = catalog.problems(bad)
    assert found == ["no_sentence: a rule with a number to set needs a sentence",
                     "wrong_key: the sentence names 'least', which isn't one of its settings",
                     "stray_brace: the sentence has a brace that isn't around a setting's key"]
    assert catalog.sentence("fine", bad) == [catalog.Part("text", "Flag more than "), catalog.Part("setting", "most"),
                                             catalog.Part("text", " things.")]
    assert catalog.sentence("words_only", bad) == [catalog.Part("text", "x")]


def test_config_reads_its_rule_numbers_from_the_catalog():
    assert C.HOURLY_MAX_WEEKLY_HOURS == catalog.setting("weekly_hours", "hourly_max", None)
    assert C.MIN_DAYS_OFF_PER_WEEK == catalog.setting("days_off", "min_per_week", None)
    assert tuple(C.SPECIALIST_HOURS_RANGE) == tuple(catalog.setting("specialist_hours", "range", None))
    assert C.HORSE_DAILY_LIMIT == catalog.setting("horse_work_limit", "daily", None)
    assert C.HORSE_WEEKLY_LIMIT == catalog.setting("horse_work_limit", "weekly", None)
    assert C.EXPORT_MAX_AGE_HOURS == catalog.setting("export_stale", "max_age_hours", None)
    assert set(C.BIKE_SHARING_CODES) == set(catalog.setting("bike_sharing", "codes", []))


def test_rule_names_come_from_the_catalog():
    for rule_id, name in rules.RULE_NAMES.items():
        assert catalog.rule(rule_id).name == name


def test_every_exception_approver_is_a_real_role():
    for r in catalog.rules().values():
        assert r.exception_approver in ("", *C.VIEW_ROLES), r.id
    for a in catalog.allowed():
        assert a.approver in C.VIEW_ROLES and a.rule in rules.RULE_NAMES


def test_a_booking_in_a_closed_room_has_its_catalog_entry():
    """Closed is closed: room_closed is a conflict Lodge & operations decides, still to be confirmed, on the Rules
    tab with the other rooms; a room double-booking says a closure is never one of the two."""
    r = catalog.rule("room_closed")
    assert r is not None and r.name == rules.RULE_NAMES["room_closed"] == "Booked in a closed room"
    assert (r.severity, r.exception_approver, r.status, r.programs) == ("conflict", "Lodge & operations",
                                                                          "TO CONFIRM", ("*",))
    assert r.source and "closure" in r.description and "closure" in catalog.rule("room_double_booked").description
    assert "room_closed" in rulesettings.GROUPS["Rooms, vehicles, horses, equipment"]
    assert any(c.name == "check_room_closed" and c.split == "resource" for c in rules.CHECKS)


def test_the_lodge_turnover_limit_is_rooms_in_a_window_before_check_in():
    """25 rooms in the 6 hours before the 4 PM check-in (TO CONFIRM), each a number on the Rules tab."""
    r = catalog.rule("lodge_turnover")
    assert r.status == "TO CONFIRM" and r.settings == {"rooms": 25, "window_hours": 6, "check_in": "16:00"}
    rooms, hours = rulesettings.field("lodge_turnover", "rooms"), rulesettings.field("lodge_turnover", "window_hours")
    assert (rooms.kind, rooms.unit, rooms.lo <= 25 <= rooms.hi) == ("int", "rooms", True)
    assert (hours.kind, hours.unit, hours.lo <= 6 <= hours.hi) == ("int", "hours", True)
    assert ("lodge_turnover", "rooms_per_day") not in rulesettings.FIELDS


def test_red_days_and_full_lodge_days_come_from_the_catalog():
    """Generic holidays, to be confirmed (never a closure only NAC knows); config reads them from the catalog."""
    assert C.RED_DAYS == catalog.red_days() == {"12-25": "Christmas Day", "01-01": "New Year's Day"}
    assert C.FULL_LODGE_DAYS == catalog.full_lodge_days() == {}
    assert all(t["status"] == "TO CONFIRM" for t in catalog.raw().get("red_day", []))
    assert catalog.day_key_ok("12-25") and catalog.day_key_ok("02-29") and catalog.day_key_ok("2027-02-13")
    assert not any(catalog.day_key_ok(k) for k in ("12-5", "2027-2-13", "13-01", "Dec 25", "", "2027-02-30"))


def test_problems_names_what_is_wrong_with_closed_days(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('[[red_day]]\ndate = "12/25"\nname = "Christmas Day"\n\n[[red_day]]\ndate = "01-01"\n'
                   'name = ""\nstatus = "maybe"\n\n[[full_lodge_day]]\ndate = "2027-02-13"\nname = "Retreat"\n\n'
                   '[[full_lodge_day]]\ndate = "2027-02-13"\nname = "Retreat"\n', encoding="utf-8")
    found = catalog.problems(bad)
    assert "red_day 12/25: date must be MM-DD or YYYY-MM-DD" in found
    assert "red_day 01-01: no name (say what the day is)" in found
    assert any(p.startswith("red_day 01-01: status 'maybe'") for p in found)
    assert "full_lodge_day 2027-02-13: listed twice" in found


def test_pools_and_pilots():
    pools = {p.name: p for p in catalog.pools()}
    assert pools and all(p.count > 0 and p.programs for p in pools.values())
    assert {p.department for p in catalog.pilots()} <= set(C.DEPARTMENTS)
    assert catalog.checks_off() == {}  # no pilot turns a check off yet


# ---------------------------------------------------------------------------
# Ski & Snowboard
# ---------------------------------------------------------------------------
def test_config_reads_its_ski_numbers_from_the_catalog():
    assert C.SKI_DV_CHANGE_HOURS == catalog.setting("ski_dv_change", "hours", None) == 48
    assert C.SKI_MAX_INSTRUCTORS_PER_VISITOR == catalog.setting("ski_pref_01", "max_instructors", None) == 3
    assert C.SKI_REQUEST_NOTICE_DAYS == catalog.setting("ski_request_notice", "days", None) == 14
    assert catalog.setting("ski_pref_03", "weekly_equipment_max", None) == 0  # 0: nothing flagged
    assert C.SKI_WORKLOAD_THRESHOLD == (catalog.setting("ski_pref_03", "weekly_equipment_max", 0) or None)


def test_every_ski_check_has_its_label_source_approver_and_severity():
    labels = {f"ski_aud_{i:02d}": f"AUD-{i:02d}" for i in range(1, 13)} | {
        f"ski_pref_{i:02d}": f"SKI-PREF-{i:02d}" for i in (1, 2, 3)}
    # AUD-01 and AUD-02 are data checks for the ski program manager (owner, Dec 27, 2026: Wave 22 question 2).
    conflict = {f"ski_aud_{i:02d}" for i in (4, 5, 6, 7, 8, 9, 10)} | {
        "ski_available", "ski_checked_off", "ski_one_lesson_per_half"}
    for rid in SKI_IDS:
        r = catalog.rule(rid)
        assert r is not None, rid
        assert r.label == labels.get(rid, ""), rid
        assert (r.programs, r.source, r.exception_approver) == (("SKI",), SKI_SOURCE, "Program manager"), rid
        assert r.severity == ("conflict" if rid in conflict else "check"), rid
        assert r.name and r.description and "TO CONFIRM" not in r.description, rid
    # Each must-rule names the Audit check that finds a lesson breaking it; AUD-12 uses the Deer Valley hours.
    for rid, label in (("ski_available", "AUD-09"), ("ski_checked_off", "AUD-08"),
                       ("ski_one_lesson_per_half", "AUD-09"), ("ski_dv_change", "AUD-12")):
        assert label in catalog.rule(rid).description, rid
    assert catalog.rule("ski_dv_change").name in catalog.rule("ski_aud_12").description
    # NAC still has to sign off the numbers and the preferences.
    for rid in ("ski_pref_01", "ski_pref_02", "ski_pref_03", "ski_dv_change", "ski_request_notice", "ski_aud_12"):
        assert catalog.rule(rid).status == "TO CONFIRM", rid
    used = [r.label for r in catalog.rules().values() if r.label]
    assert sorted(used) == sorted(labels.values())  # each label once, on the ski checks only


def test_the_ski_checkoffs_map_generic_terms_to_check_offs():
    found = catalog.ski_checkoffs()
    assert found == {"bi-ski": ("Bi-ski",), "mono-ski": ("Mono-ski",), "two-track": ("Two-track",),
                     "snowboard": ("Snowboard",), "ski bike": ("Ski bike",), "VI": ("VI",)}
    assert "slider" not in found  # left out on purpose: Roundup says "Can't check: no mapping."
    assert {t.get("status") for t in catalog.raw().get("ski_checkoff", [])} == {"TO CONFIRM"}


def test_problems_names_what_is_wrong_with_labels_and_ski_checkoffs(tmp_path):
    bad = tmp_path / "ski.toml"
    rule = 'name = "A rule"\nsource = "x"\nseverity = "check"\nstatus = "confirmed"\n'
    bad.write_text(
        f'[[rule]]\nid = "one"\nlabel = "AUD-01"\n{rule}[[rule]]\nid = "two"\nlabel = "AUD-01"\n{rule}'
        '[[ski_checkoff]]\ncheckoffs = ["Bi-ski"]\n'
        '[[ski_checkoff]]\ndiscipline = "mono-ski"\ncheckoffs = []\n'
        '[[ski_checkoff]]\ndiscipline = "Mono-Ski"\ncheckoffs = ["Mono-ski"]\n'
        '[[ski_checkoff]]\ndiscipline = "VI"\ncheckoffs = ["VI", " "]\nstatus = "maybe"\n', encoding="utf-8")
    found = catalog.problems(bad)
    assert "label 'AUD-01' is used by more than one rule" in found
    assert "ski_checkoff: a table with no discipline" in found
    assert "ski_checkoff mono-ski: checkoffs must be a list of at least one check-off" in found
    assert "ski_checkoff Mono-Ski: listed twice" in found
    assert "ski_checkoff VI: checkoffs must be a list of at least one check-off" in found
    assert "ski_checkoff VI: status 'maybe' must be one of confirmed, TO CONFIRM" in found
    assert len(found) == 6
    assert catalog.rules(bad)["one"].label == "AUD-01" and catalog.ski_checkoffs(bad)["VI"] == ("VI", " ")


def test_the_rules_tab_has_a_ski_group_with_its_four_numbers():
    assert rulesettings.GROUPS["Ski & Snowboard"] == ("ski_dv_change", "ski_request_notice", "ski_pref_01",
                                                      "ski_pref_02", "ski_pref_03")
    fields = {key: rulesettings.field(*key) for key in SKI_FIELDS}
    assert [(f.kind, f.unit, f.lo, f.hi) for f in fields.values()] == [
        ("int", "hours", 12, 96), ("int", "days", 1, 30), ("int", "instructors", 1, 10), ("int", "lessons", 0, 30)]
    assert fields[("ski_pref_03", "weekly_equipment_max")].help == "0 means no flag."
    for (rid, key), f in fields.items():
        assert f.lo <= catalog.setting(rid, key) <= f.hi, rid  # NAC's number fits its own box
        assert not re.search(r"[A-Z]{2,}_|_", f.label), f.label  # plain words, never a setting's name
    # A program manager with Ski & Snowboard in My programs changes them, as for every rule; Leadership decides
    # their hits (Dec 21, 2026) but changing a program manager's rule stays with program managers.
    for rid in rulesettings.GROUPS["Ski & Snowboard"]:
        assert rulesettings.may_change("Program manager", rid, ["Ski & Snowboard"])
        assert rulesettings.may_change("Program manager", rid)  # no programs picked: every program
        assert not rulesettings.may_change("Program manager", rid, ["Recreation"])
        assert not rulesettings.may_change("Leadership", rid)
        assert rulesettings.answers_for("Leadership", rid)
        assert rulesettings.who_may_change(rid) == "A program manager for Ski & Snowboard"


# ---------------------------------------------------------------------------
# About the data: the rules with their labels, and the administrator's ski lines
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def _rules_table(at) -> pd.DataFrame:
    # A program manager with My programs gets "Rules for My programs" and "Other rules (N)" (health.own_rules): both.
    return pd.concat([d.value for d in at.dataframe if "Exception approved by" in d.value.columns], ignore_index=True)


def test_about_the_data_lists_the_ski_rules_with_their_labels(monkeypatch, sample_only):
    from roundup.views import health

    from .test_pages import errors, run_page
    from .test_words import _texts
    invented = "an-invented-key-for-this-test"
    monkeypatch.setenv("ROUNDUP_MATCH_KEY", invented)
    at = run_page(monkeypatch, "health", "Program manager")
    assert errors(at) == []
    table = _rules_table(at).set_index("Rule")
    row = table.loc["Booked in Salesforce, not on the ski sheet · AUD-01"]  # the name first, then its label
    # The program in full (ui.program_words): never a code on screen (tests/test_words.py), the owner's Dec 23, 2026
    # "names everywhere".
    assert (row["Source"], row["Exception approved by"], row["Programs"]) == (
        SKI_SOURCE, "Program manager", "Ski & Snowboard Lesson")
    assert table.loc["Equipment lessons shared out over the week · SKI-PREF-03", "Numbers"] == "weekly equipment max 0"
    assert "Deer Valley instructor change needs a call" in table.index  # a rule without a label keeps its name
    [box] = [e for e in at.main.expander if e.label == health.ADMIN]
    inside = _texts(box)
    for words in ("ski_checkoffs.csv", "ski_coverage.csv", "ski_bookings.csv", "ski-checkoffs", "[[ski_checkoff]]",
                  "Matching each lesson to its booking: off · ROUNDUP_SKI_AUDIT_PARTICIPANTS",
                  "Each lesson's discipline, on the Audit only: off · ROUNDUP_SKI_AUDIT_DISCIPLINE",
                  "The instructors' page with real data: off · ROUNDUP_SKI_INSTRUCTOR_VIEW",
                  "The key that matches a lesson to its booking: set · ROUNDUP_MATCH_KEY",
                  "The lesson coverage sheet's link: not set · ROUNDUP_SKI_COVERAGE_URL",
                  "the sample data matches each lesson to its booking"):
        assert words in inside, words
    # A "·" never starts a line: the space before it doesn't break.
    [md] = [m.value for m in box.markdown if "The key that matches a lesson to its booking" in m.value]
    assert ": set · " not in md and ": set\u00a0· " in md
    # The key itself is a secret: whether it is set, never what it is.
    page = " ".join([_texts(at.main), *(str(d.value.to_dict()) for d in at.dataframe)])
    assert invented not in page


def test_the_match_key_not_set_says_so_and_a_staff_member_sees_no_switch(monkeypatch, sample_only):
    from roundup.views import health

    from .test_pages import errors, run_page
    from .test_words import SETTING_WORDS, _texts
    monkeypatch.delenv("ROUNDUP_MATCH_KEY", raising=False)
    monkeypatch.setattr(C, "SKI_AUDIT_PARTICIPANTS", True)
    at = run_page(monkeypatch, "health", "Leadership")
    assert errors(at) == []
    [box] = [e for e in at.main.expander if e.label == health.ADMIN]
    inside = _texts(box)
    assert "The key that matches a lesson to its booking: not set · ROUNDUP_MATCH_KEY" in inside
    assert "Matching each lesson to its booking: on · ROUNDUP_SKI_AUDIT_PARTICIPANTS" in inside
    staff = run_page(monkeypatch, "health", "Staff member")
    assert errors(staff) == []
    text = _texts(staff.main)
    assert health.ADMIN not in [e.label for e in staff.main.expander]
    assert [w for w in (*SETTING_WORDS, "ROUNDUP_", "ski_checkoff", ".csv") if w in text] == []
    assert "Booked in Salesforce, not on the ski sheet · AUD-01" in set(_rules_table(staff)["Rule"])
