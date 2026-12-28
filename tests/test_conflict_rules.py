"""Conflicts > Rules in sentences (Wave 18): each rule reads as a sentence with a box where its number goes
(catalog.sentence), says who changes it (rulesettings.change_words), previews what a new number would flag this week
before anything is saved (rulesettings.preview), and has Reset to NAC's number once a saved number differs. The
'Does it match?' tab left Conflicts for each program's page; a line under the tabs says so. Sample data only."""
from __future__ import annotations

import html
import re
from datetime import timedelta

import pytest

from roundup import catalog, rules, rulesettings
from roundup import config as C
from roundup.views import conflicts
from tests.test_conflict_controls import _pin_to_the_sample_week
from tests.test_conflicts_list import context
from tests.test_pages import errors, run_page

PM, LEAD, LODGE = "Program manager", "Leadership", "Lodge & operations"


def _sentences(at) -> list[str]:
    return [m.value for m in at.markdown if "rb-rs-sentence" in m.value]


def _previews(at) -> list[str]:
    return [re.sub(r"<[^>]+>", "", m.value).replace("\u00a0", " ") for m in at.markdown if "rb-rs-preview" in m.value]


def _said(at) -> list[str]:
    """Every markdown as a person reads it: entities undone, no-break spaces as spaces."""
    return [html.unescape(m.value).replace("\u00a0", " ") for m in at.markdown]


def _buttons(at, key: str) -> list:
    return [b for b in at.button if b.key == key]


# ---------------------------------------------------------------------------
# a. The catalog's sentence, in parts
# ---------------------------------------------------------------------------
def test_weekly_hours_reads_as_a_sentence_with_one_setting_between_its_words():
    parts = catalog.sentence("weekly_hours")
    assert [p.kind for p in parts] == ["text", "setting", "text"]
    assert parts[1].value == "hourly_max" and "hourly_max" in catalog.rule("weekly_hours").settings
    assert "".join(p.value if p.kind == "text" else "41" for p in parts) == \
        "Flag hourly staff booked more than 41 hours in a week."
    # A rule with nothing to set reads as its description, with no box in it.
    assert catalog.sentence("vehicle_double_booked") == [catalog.Part("text", catalog.rule("vehicle_double_booked")
                                                                      .description)]
    assert catalog.sentence("no_such_rule") == []


def test_a_sentence_in_words_says_one_day_not_one_days():
    assert rulesettings.sentence_words("days_off", {"min_per_week": 1}) == "Flag staff with fewer than 1 day off in a week."
    assert rulesettings.sentence_words("days_off") == "Flag staff with fewer than 2 days off in a week."
    assert rulesettings.sentence_words("specialist_hours") == \
        "Flag a program specialist booked outside 30 to 40 hours a week."
    assert rulesettings.sentence_words("lodge_turnover").endswith("in the 6 hours before the 4:00 PM check-in.")
    assert rulesettings.sentence_words("bike_sharing").startswith("Flag Cycling and Mountain Biking booked")


def test_who_changes_each_rule_in_words():
    assert rulesettings.change_words("weekly_hours") == "Leadership changes this"
    assert rulesettings.change_words("staff_double_booked") == "Program managers change this"
    assert rulesettings.change_words("horse_work_limit") == "Program managers for Equestrian change this"
    assert rulesettings.change_words("lodge_turnover") == "Lodge & operations changes this"
    assert rulesettings.change_words("volunteer_unfilled") == "The volunteer team changes this"
    assert rulesettings.change_words("export_stale") == ""  # Prepare files enforces it: FIXED says so


# ---------------------------------------------------------------------------
# b. A box for a role that may change the rule; the number as text for one that may not
# ---------------------------------------------------------------------------
def test_the_rules_tab_puts_a_box_in_the_sentence_only_for_a_role_that_may_change_it(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "equestrian"})
    assert errors(at) == []
    # Equestrian's own rule: a box for each number, its label the sentence (hidden, read out).
    daily = at.number_input(key="rs-horse_work_limit-daily")
    weekly = at.number_input(key="rs-horse_work_limit-weekly")
    assert not daily.disabled and daily.value == 3 and weekly.value == 12
    assert daily.label == ("Lessons a horse may work in a day: Flag a horse working more than … lessons in a day or "
                           "… lessons in a week.")
    assert daily.proto.label_visibility.value == daily.proto.label_visibility.COLLAPSED
    # Leadership's rule: the sentence as text, its number in bold, and no box at all.
    assert not [n for n in at.number_input if n.key == "rs-weekly_hours-hourly_max"]
    assert "<p class='rb-rs-sentence'>Flag hourly staff booked more than <strong>41</strong> hours in a week.</p>" \
        in _sentences(at)
    meta = [m.value for m in at.markdown if "rb-rs-meta" in m.value]
    assert any("Leadership changes this" in m and "To confirm" in m for m in meta)
    assert any("Program managers for Equestrian change this" in m for m in meta)
    # A ski rule's label, small, after its words (never inside them).
    sky = next(s for s in _sentences(at) if "SKI-PREF-01" in s)
    assert sky.index("in the next two weeks.") < sky.index("<span class='rb-rs-label'>")
    assert not [n for n in at.number_input if n.key.startswith("rs-ski_")]  # not Ski & Snowboard's manager here
    leader = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(leader) == []
    box = leader.number_input(key="rs-weekly_hours-hourly_max")
    assert box.value == 41 and not box.disabled
    # Nothing changed yet: a quiet Save (a number typed and Save clicked at once land in one run) and no Reset.
    assert [(b.key, b.proto.type) for b in leader.button if b.key.startswith("rs-weekly_hours-")] == [
        ("rs-weekly_hours-save", "tertiary")]
    assert not [b for b in at.button if b.key == "rs-weekly_hours-save"]  # never for a role that may not change it


def test_every_rule_on_the_tab_has_its_sentence_and_details(monkeypatch):
    at = run_page(monkeypatch, "conflicts", LODGE)
    assert errors(at) == []
    labels = [e.label for e in at.expander]
    text = " ".join(_sentences(at))
    boxes = {n.key for n in at.number_input}
    for ids in rulesettings.GROUPS.values():
        for rid in ids:
            assert any(x == f"Details · {rules.rule_name(rid)}" for x in labels), rid
            if rulesettings.may_change(LODGE, rid):
                assert any(k.startswith(f"rs-{rid}-") for k in boxes) or not catalog.rule(rid).settings, rid
            else:
                first = catalog.sentence(rid)[0].value
                assert first.split("{")[0][:20].replace("'", "&#x27;") in text, rid
    assert "rs-lodge_turnover-rooms" in boxes and "rs-lodge_turnover-window_hours" in boxes
    assert [t.key for t in at.time_input] == ["rs-lodge_turnover-check_in"]


# ---------------------------------------------------------------------------
# c. The preview: what the number in the box would flag this week, before anything is saved
# ---------------------------------------------------------------------------
def _people_over(ctx, most: int) -> int:
    """Hourly staff over `most` hours this week on the sample, worked out here from the check itself."""
    monday = rules.week_start(C.SAMPLE_ANCHOR_DATE)
    with catalog.using({"weekly_hours": {"enabled": True, "severity": "", "settings": {"hourly_max": most}}}):
        summary = rules.staff_week_summary(ctx.snap.events, ctx.snap.staff, [monday])
        return len({v.subject for v in rules.check_weekly_hours(ctx.snap.events, ctx.snap.staff, summary)
                    if v.date == monday})


def test_a_new_number_says_how_many_more_it_would_flag_this_week_and_saves_nothing(monkeypatch):
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == [] and _previews(at) == []
    ctx = context(at, LEAD)
    more = _people_over(ctx, 30) - _people_over(ctx, 41)
    assert more > 0  # the sample has people between 30 and 41 hours this week
    at.number_input(key="rs-weekly_hours-hourly_max").set_value(30).run()
    assert errors(at) == []
    assert _previews(at) == [f"ⓘ This would flag {more} more {'person' if more == 1 else 'people'} this week."]
    assert at.session_state["_rb_store_sample"].rows("rule_settings").empty  # nothing saves until Save
    assert at.button(key="rs-weekly_hours-save").proto.type == "primary"
    assert not _buttons(at, "rs-weekly_hours-reset")
    # Back to the saved number: no preview, and Save is quiet again.
    at.number_input(key="rs-weekly_hours-hourly_max").set_value(41).run()
    assert errors(at) == [] and _previews(at) == []
    assert at.button(key="rs-weekly_hours-save").proto.type == "tertiary"


def test_the_preview_counts_fewer_and_no_change_too():
    from roundup import data
    snap = data.load_snapshot("sample")
    day = C.SAMPLE_ANCHOR_DATE
    kw = dict(events=snap.events, staff=snap.staff, resources=snap.resources, today=day, ski_rows=snap.ski_rows,
              coverage=snap.ski_coverage)
    now = rulesettings.preview("weekly_hours", {"hourly_max": 41}, True, **kw)
    assert now.words() == "No change this week."
    off = rulesettings.preview("weekly_hours", {"hourly_max": 41}, False, **kw)
    assert off.then == 0 and (off.words() == "No change this week." if off.now == 0 else
                              off.words().startswith(f"This would flag {off.now} fewer "))
    assert rulesettings.Preview(4, 2, "booking", "bookings").words() == "This would flag 2 fewer bookings this week."
    assert rulesettings.Preview(0, 1, "person", "people").words() == "This would flag 1 more person this week."
    # A ski preference counts its own way, over its own window.
    pref = rulesettings.preview("ski_pref_01", {"max_instructors": 1}, True, **kw)
    assert pref is not None and pref.when == "in the next two weeks" and pref.then >= pref.now
    # The Deer Valley change needs the ski sheet's copies: Roundup can't count it ahead.
    assert rulesettings.preview("ski_dv_change", {"hours": 24}, True, **kw) is None
    # This week only: a hit on a booking after Sunday never counts.
    far = rulesettings._count("weekdays_only", [rules.Violation("weekdays_only", "x", day + timedelta(days=9),
                                                                ("e1",), "PS", "m")],
                              day, day + timedelta(days=6), "bookings", {"e1": day + timedelta(days=9)})
    assert far == 0


# ---------------------------------------------------------------------------
# d. Reset to NAC's number, only once a saved number differs
# ---------------------------------------------------------------------------
def test_reset_shows_only_once_a_saved_number_differs_and_puts_it_back(monkeypatch):
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert not _buttons(at, "rs-weekly_hours-reset")
    at.number_input(key="rs-weekly_hours-hourly_max").set_value(38).run()
    assert not _buttons(at, "rs-weekly_hours-reset")  # typed, not saved
    at.button(key="rs-weekly_hours-save").click().run()
    assert errors(at) == []
    [reset] = _buttons(at, "rs-weekly_hours-reset")
    assert reset.label == conflicts.RESET == "Reset to NAC's number"
    assert "NAC's number: 41 hours" in reset.help
    assert "<strong>38</strong>" not in " ".join(_sentences(at))  # Leadership's own: still a box, now 38
    assert at.number_input(key="rs-weekly_hours-hourly_max").value == 38
    assert any("Changed" in m.value and "by Leadership" in m.value for m in at.markdown if "rb-rs-meta" in m.value)
    reset.click().run()
    assert errors(at) == []
    assert not _buttons(at, "rs-weekly_hours-reset")
    assert at.number_input(key="rs-weekly_hours-hourly_max").value == 41
    assert set(at.session_state["_rb_store_sample"].rows("rule_settings")["status"]) == {"reset"}


# ---------------------------------------------------------------------------
# e. Does it match? left for each program's page
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", [PM, LEAD])
def test_no_does_it_match_tab_and_a_line_points_to_program_schedules(monkeypatch, role):
    at = run_page(monkeypatch, "conflicts", role)
    assert errors(at) == []
    labels = [re.sub(r" \(.*\)$", "", t.label) for t in at.tabs]
    assert labels == ["Conflicts", "Rules"]  # holds and requests are on Groups & holds (Wave 20)
    assert any(conflicts.MATCH_MOVED in m for m in _said(at))
    links = [p.proto for p in at.main.get("page_link") if p.proto.label == "Program schedules"]
    assert len(links) == 1 and links[0].page.endswith("programs")


def test_the_line_is_only_for_the_roles_that_compared_here(monkeypatch):
    at = run_page(monkeypatch, "conflicts", LODGE)
    assert errors(at) == []
    assert not any(conflicts.MATCH_MOVED in m for m in _said(at))
