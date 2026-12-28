"""Prepare files as a review (roundup/views/prepare.py, roundup/exports/common.py and hoc.py, roundup/todo.py).

Each role opens on its own file; the check says "Ready N · Needs a look M", one line per conflict with its day, its
rows and who decides, and "Leave Dec 29 out" builds the file again without that day; the preview reads like a
schedule (the lesson's name first, days and times in words, record numbers last); once made, one line says what was
made and what's next. Change requests show only My programs'. A conflict the volunteer file waits on is in its
decider's To do. Invented data only; the pages run on the sample with data/raw/ pointed at an empty folder.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, rules, todo
from roundup.exports import common, hoc
from roundup.rules import Violation, violations_frame
from roundup.views import prepare

from .conftest import ev, events, person, staff_df
from .test_exports import OPPS, TEMPLATE, eq_rows, occurrence
from .test_pages import errors, run_page
from .test_todo import context, fresh

PM, LEAD, TEAM = "Program manager", "Leadership", "Volunteer team"
TUE = date(2026, 12, 29)  # a Tuesday


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 9, 10, 0))  # never the real time of day


def _texts(at) -> str:
    words = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])
    return html.unescape(re.sub(r"<[^>]+>", " ", words)).replace("\u00a0", " ").replace("\u2060", "")


def _week() -> pd.DataFrame:
    """Five lessons from Mon Dec 28 to Wed Dec 30, three on Tue Dec 29 (rows 2 to 4 of the file)."""
    return eq_rows({"date": "2026-12-28", "row": 1},
                   {"date": "2026-12-29", "row": 2, "start": "10:00", "end": "10:50", "volunteer_start": "10:00",
                    "volunteer_end": "11:00"},
                   {"date": "2026-12-29", "row": 3, "start": "11:00", "end": "11:50", "volunteer_start": "11:00",
                    "volunteer_end": "12:00", "title": "Private lesson · B.K."},
                   {"date": "2026-12-29", "row": 4, "start": "13:00", "end": "13:50", "volunteer_start": "13:00",
                    "volunteer_end": "14:00", "title": "Private lesson · C.D."},
                   {"date": "2026-12-30", "row": 5})


def _ids(rows: pd.DataFrame) -> list[str]:
    from roundup.sources import equestrian
    return [equestrian.row_event_id(r) for r in rows.to_dict("records")]


def _bramble(ids: list[str]) -> pd.DataFrame:
    """One conflict over the three Tuesday lessons: Bramble on two lessons at once (a horse rule, the Equestrian
    program manager's)."""
    return violations_frame([Violation("horse_double_booked", "Horse double-booked", TUE, tuple(ids[1:4]), "Bramble",
                                       "Bramble is booked twice.", "Give one lesson another horse.")])


def _build(rows: pd.DataFrame, v: pd.DataFrame, leave=frozenset()):
    by_id = {i: {"event_id": i, "department": "Equestrian", "start": pd.Timestamp(f"{d} 10:00")}
             for i, d in zip(_ids(rows), rows["date"])}
    return hoc.build(rows, [occurrence()], TUE.replace(day=28), TUE.replace(day=31), TEMPLATE, v, {"Sheet": "x"},
                     OPPS, leave, events=by_id)


# ---------------------------------------------------------------------------
# a. Each role opens on its own file
# ---------------------------------------------------------------------------
def test_each_role_opens_on_its_own_file():
    every = list(prepare.TABS)
    assert prepare.first_tab(TEAM, (), ["Volunteer occurrences", "Files made"]) == "Volunteer occurrences"
    assert prepare.first_tab(PM, ["Equestrian"], every) == "GoMeddo schedule"
    assert prepare.first_tab(PM, ["Recreation"], every) == "Change requests"
    assert prepare.first_tab(PM, (), every) == "Change requests"
    assert prepare.first_tab(LEAD, (), ["Files made"]) == "Files made"
    # ?tab= wins, when it names one of the role's tabs.
    assert prepare.first_tab(PM, ["Equestrian"], every, "hoc") == "Volunteer occurrences"
    assert prepare.first_tab(PM, ["Equestrian"], every, "Files made") == "Files made"
    assert prepare.first_tab(TEAM, (), ["Volunteer occurrences", "Files made"], "gomeddo") == "Volunteer occurrences"


def test_the_page_opens_on_the_roles_own_file(monkeypatch):
    from .test_todo import _opens_on
    for role, depts, query, want in ((PM, None, None, "Change requests"),
                                     (PM, ["Equestrian"], None, "GoMeddo schedule"),
                                     (TEAM, None, None, "Volunteer occurrences"), (LEAD, None, None, "Files made"),
                                     (PM, ["Equestrian"], {"tab": "made"}, "Files made")):
        monkeypatch.setenv("ROUNDUP_TEST_PAGE", "prepare")
        from streamlit.testing.v1 import AppTest

        from .test_pages import RUNNER
        at = AppTest.from_file(RUNNER, default_timeout=120)
        at.session_state["view_role"] = role
        if depts:
            at.session_state["view_depts"] = depts
        for k, v in (query or {}).items():
            at.query_params[k] = v
        at.run()
        assert errors(at) == []
        assert _opens_on(at) == [want], (role, depts, query)


# ---------------------------------------------------------------------------
# b, c, d. One problem per hit, who decides, Leave the day out, the counts
# ---------------------------------------------------------------------------
def test_three_rows_blocked_by_one_hit_are_one_problem_with_its_day_rows_and_decider():
    ids = [f"eq:{n}" for n in range(30)]
    v = _bramble(ids[21:26])  # the hit is on the file's rows 23 to 25
    by_id = {i: {"event_id": i, "department": "Equestrian", "start": pd.Timestamp("2026-12-29 10:00")} for i in ids}
    found = common.conflict_problems([[i] for i in ids], v, days=[TUE] * 30, events=by_id)
    [p] = found
    assert p.level == common.STOP and p.rows == [23, 24, 25] and p.all_rows == [23, 24, 25] and p.day == TUE
    assert p.message == "Tue Dec 29: Bramble is on two lessons at once"
    assert p.decider == "the Equestrian program manager" and p.hit == v.iloc[0]["key"]
    assert common.rows_words(p.all_rows) == "rows 23 to 25"
    def line(told: bool) -> str:
        return html.unescape(re.sub(r"<[^>]+>", "", prepare._problem_line(p, told))).replace("\u00a0", " ")
    assert line(False) == ("⚠︎ Tue Dec 29: Bramble is on two lessons at once · the Equestrian program manager decides "
                           "(rows 23 to 25)")
    assert line(True).endswith("(rows 23 to 25)It's in their To do too.")
    assert prepare._in_their_todo(p, date(2026, 12, 27)) and not prepare._in_their_todo(p, date(2026, 12, 1))
    # A check never stops the file, and one row is still its `row`.
    assert common.conflict_problems([[ids[22]]], v)[0].row == 1


def test_leaving_the_day_out_takes_its_rows_and_problems_and_the_manifest_lists_it():
    rows = _week()
    v = _bramble(_ids(rows))
    built = _build(rows, v)
    assert len(built.rows) == 5 and not built.ok
    [p] = [p for p in built.stops if p.hit]
    assert p.day == TUE and p.rows == [2, 3, 4]
    assert common.review_counts(built) == (2, 3)

    out = _build(rows, v, {TUE})
    assert out.ok and len(out.rows) == 2 and out.left_out == [TUE]
    assert not out.rows["Start Date"].eq("2026-12-29").any() and not [p for p in out.problems if p.hit]
    assert common.review_counts(out) == (2, 0)
    meta = common.manifest(out, TEAM, datetime(2026, 12, 27, 9), "sample")
    assert meta["left_out"] == ["2026-12-29"] and meta["rows"] == 2
    # Put it back: the same file as before, byte for byte, and no left_out in its manifest.
    back = _build(rows, v, frozenset())
    assert back.sha256() == built.sha256() and "left_out" not in common.manifest(back, TEAM, datetime(2026, 12, 27),
                                                                                 "sample")
    assert _build(rows, v, {"2026-12-29"}).sha256() == out.sha256()  # an ISO day works as well as a date


def test_ready_and_needs_a_look_count_the_rows():
    rows = _week()
    built = _build(rows, _bramble(_ids(rows)))
    built.problems.append(common.Problem(common.STOP, "“Start Time” is empty.", 5))
    built.problems.append(common.Problem(common.STOP, "Sheet is 3 days old."))  # the whole file: no row
    ready, look = common.review_counts(built)
    assert (ready, look) == (1, 4) and ready + look == len(built.rows)


# ---------------------------------------------------------------------------
# e. The preview reads like a schedule; the file never changes
# ---------------------------------------------------------------------------
def test_the_preview_leads_with_the_lesson_and_says_times_in_words():
    rows = _week()
    built = _build(rows, pd.DataFrame())
    before = built.sha256()
    shown = prepare.preview_frame(built.rows, built.titles)
    assert built.sha256() == before and list(built.rows.columns) == TEMPLATE
    assert list(shown.columns[:3]) == ["Lesson", "When", "Until"]
    assert shown.iloc[1]["Lesson"] == "Private lesson · J.W." and shown.iloc[1]["When"] == "Tue Dec 29, 10:00 AM"
    assert shown.iloc[1]["Until"] == "11:00 AM" and shown.iloc[1]["Volunteer roles"] == "Leader"
    assert list(shown.columns[-5:]) == ["Occurrence ID", "Volunteer Opportunity ID", "Location ID", "Coordinator ID",
                                        "Roundup Key"]
    assert "Start Date" not in shown.columns and "End Date" not in shown.columns


def test_a_preview_too_wide_for_its_box_is_drawn_as_cards():
    """The table needs room for every column at its longest word; in a narrower box its rows are cards, so nothing
    is cut at the box's edge (tests/layout_check.py found IDs cut off at 1366 px)."""
    shown = prepare.preview_frame(_build(_week(), pd.DataFrame()).rows, _build(_week(), pd.DataFrame()).titles)
    wide = prepare.fit_rem(shown)
    assert wide > prepare.fit_rem(shown.iloc[:, :3]) and wide > 60  # nine columns with IDs won't fit beside the menu
    css = prepare.PREVIEW_CARD_CSS.format(rem=wide, cls=f"rb-prep-fit-{wide}")
    assert f"@container rb-bd (max-width: {wide}rem)" in css and "flex-wrap:wrap" in css
    assert "anywhere" not in css and "break-all" not in css
    # A time is kept whole, so its width counts as one word.
    assert prepare.fit_rem(pd.DataFrame({"When": ["Tue Dec 29, 10:00 AM"]})) >= prepare.fit_rem(
        pd.DataFrame({"When": ["10:00"]}))


# ---------------------------------------------------------------------------
# f. The made line
# ---------------------------------------------------------------------------
def test_the_made_line_says_what_was_made_and_whats_next():
    assert prepare.made_line("hoc", 22, (date(2026, 12, 28), date(2027, 1, 3)), [TUE]) == (
        "✓ Made: Volunteer occurrences, Dec 28 – Jan 3 · 22 rows · Dec 29 left out · Next: upload it to HandsOn "
        "Connect")
    assert prepare.made_line("gomeddo", 1, (TUE, TUE)) == (
        "✓ Made: GoMeddo schedule, Dec 29 · 1 row · Next: give it to Salesforce's admin to import")
    assert prepare.made_line("change_requests", 2) == ("✓ Made: Change requests · 2 rows · Next: send it to "
                                                       "Salesforce's admin")


def test_making_the_file_says_the_made_line(monkeypatch):
    from .test_change_requests_flow import _every  # every program: the seed's requests, whichever programs
    at = _every(monkeypatch)
    assert errors(at) == []
    at.button(key="cr-make").click().run()
    assert errors(at) == []
    n = at.session_state["_rb_made_cr"]["meta"]["rows"]
    rows = f"{n} row{'s' if n != 1 else ''}"
    assert f"✓ Made: Change requests · {rows} · Next: send it to Salesforce's admin" in _texts(at)


# ---------------------------------------------------------------------------
# g. Change requests: only My programs'
# ---------------------------------------------------------------------------
def test_a_program_manager_sees_only_my_programs_change_requests():
    evs = events(ev("EQ - Sample Session", event_id="eq", source="portal", source_id="a1WT00000000000001",
                    department="Equestrian"),
                 ev("AR - Sample Group", event_id="ar", source="portal", source_id="a1WT00000000000002"))
    reqs = pd.DataFrame([{"id": 1, "target_record_id": "a1WT00000000000001", "status": "Proposed"},
                         {"id": 2, "target_record_id": "a1WT00000000000002", "status": "Proposed"}])
    assert list(prepare.in_my_programs(reqs, evs, ["Equestrian"])["id"]) == [1]
    assert list(prepare.in_my_programs(reqs, evs, ["Recreation"])["id"]) == [2]
    assert list(prepare.in_my_programs(reqs, evs, [])["id"]) == [1, 2]  # none picked: every one


def test_the_change_requests_tab_lists_and_sends_only_my_programs(monkeypatch):
    at = run_page(monkeypatch, "prepare", PM)
    db = at.session_state["_rb_store_sample"]
    every = db.rows("change_requests")
    snap = data.load_snapshot("sample")
    dept = dict(zip(snap.events["source_id"], snap.events["department"]))
    depts = {dept.get(t) for t in every["target_record_id"]}
    assert len(depts) >= 2  # the seed's asks are on more than one program
    one = sorted(d for d in depts if d)[0]
    at.session_state["view_depts"] = [one]
    at.run()
    assert errors(at) == []
    withdraw = [b for b in at.button if b.label == "Withdraw"]
    assert len(withdraw) == sum(dept.get(t) == one for t in every["target_record_id"])
    at.button(key="cr-make").click().run()
    assert errors(at) == []
    sent = db.rows("change_requests")
    assert set(sent.loc[sent["target_record_id"].map(dept) == one, "status"]) == {"Requested"}
    assert set(sent.loc[sent["target_record_id"].map(dept) != one, "status"]) == {"Proposed"}  # another program's


# ---------------------------------------------------------------------------
# h. The decider's To do
# ---------------------------------------------------------------------------
def _eq_lessons() -> pd.DataFrame:
    return events(ev("Private lesson · J.W.", start="2026-12-29 10:00", end="2026-12-29 10:50", event_id="eq-a",
                     source="equestrian_schedule", department="Equestrian", event_type="lesson", program_code=""),
                  ev("Private lesson · B.K.", start="2026-12-29 10:30", end="2026-12-29 11:20", event_id="eq-b",
                     source="equestrian_schedule", department="Equestrian", event_type="lesson", program_code=""),
                  ev("AR - Sample Group", start="2026-12-29 09:00", end="2026-12-29 11:00", event_id="ar-1",
                     staff=["pat-ember"]),
                  ev("AR - Sample Too", start="2026-12-29 10:00", end="2026-12-29 12:00", event_id="ar-2",
                     staff=["pat-ember"]))


def _hits() -> pd.DataFrame:
    return violations_frame([
        Violation("horse_double_booked", "Horse double-booked", TUE, ("eq-a", "eq-b"), "Bramble",
                  "Bramble is booked twice.", "Give one lesson another horse."),
        Violation("staff_double_booked", "Staff double-booked", TUE, ("ar-1", "ar-2"), "Pat Ember",
                  "Pat is booked twice.", "Move one.")])


def test_the_equestrian_managers_to_do_settles_what_the_volunteer_file_waits_on():
    now = datetime(2026, 12, 28, 7, 0)  # a Monday: Dec 29 is this week and in the next 14 days
    crew = staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch",
                                                                  department="Equestrian"))
    found = todo.items(context(fresh(), PM, programs=["Equestrian"], violations=_hits(), evs=_eq_lessons(),
                               staff=crew), now=now)
    [item] = [t for t in found if t.title.startswith("Settle")]
    assert item.title == "Settle Tue Dec 29: Bramble is on two lessons at once"
    assert "the volunteer file waits on it" in item.detail.lower()
    assert item.page == "conflicts" and item.params == {"mine": "1", "from": "2026-12-29", "to": "2026-12-29"}
    assert not any(t.title.startswith("Decide") for t in found)  # Recreation's hit isn't theirs
    # Leadership decides both: the horse once, in its own row; "Decide 1 conflict" is the other one alone.
    lead = todo.items(context(fresh(), LEAD, violations=_hits(), evs=_eq_lessons(), staff=crew),
                      now=datetime(2026, 12, 28, 7, 0))
    assert [t.title for t in lead if t.title.startswith("Settle")] == [item.title]
    [decide] = [t for t in lead if t.title.startswith("Decide")]
    assert decide.title == "Decide 1 conflict this week" and decide.count == 1
    assert "eq-a" not in decide.event_ids
    # A Recreation manager gets no Settle row: the horse isn't theirs to decide.
    rec = todo.items(context(fresh(), PM, programs=["Recreation"], violations=_hits(), evs=_eq_lessons(),
                             staff=crew), now=datetime(2026, 12, 28, 7, 0))
    assert not [t for t in rec if t.title.startswith("Settle")]
    assert [t.title for t in rec if t.title.startswith("Decide")] == ["Decide 1 conflict this week"]


def test_a_conflict_past_the_next_14_days_waits_for_the_weekly_count():
    found = todo.items(context(fresh(), PM, programs=["Equestrian"], violations=_hits(), evs=_eq_lessons()),
                       now=datetime(2026, 12, 10, 7, 0))
    assert not [t for t in found if t.title.startswith("Settle")]
