"""The rules catalog (roundup/rules_catalog.toml): sound, complete, and the one source of the rule settings."""
from __future__ import annotations

from roundup import catalog, rules
from roundup import config as C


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


def test_pools_and_pilots():
    pools = {p.name: p for p in catalog.pools()}
    assert pools and all(p.count > 0 and p.programs for p in pools.values())
    assert {p.department for p in catalog.pilots()} <= set(C.DEPARTMENTS)
    assert catalog.checks_off() == {}  # no pilot turns a check off yet
